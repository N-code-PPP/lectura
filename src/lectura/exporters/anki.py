"""Anki headerless 6-column CSV exporter and batched loopback AnkiConnect v6 client."""

from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import pathlib
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from lectura.cache import AnkiOutboxStore, write_if_changed
from lectura.config import LecturaConfig, WorkspacePaths
from lectura.exporters.core import ExportDataset, SourceLink
from lectura.identity import (
    ClozeParseError,
    ClozeSpan,
    TextRun,
    parse_cloze_ast,
    sanitize_item_tags,
)
from lectura.schemas import AnkiOutboxState, ExportedAnkiNote

_DIRECTIVES: tuple[str, ...] = (
    "#separator:comma",
    "#html:true",
    "#guid column:1",
    "#notetype column:2",
    "#deck column:3",
    "#tags column:6",
)
_ALLOWED_LOOPBACK: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(slots=True)
class AnkiCsvResult:
    files_written: list[pathlib.Path] = field(default_factory=list)
    clean_count: int = 0
    quarantine_count: int = 0


@dataclass(slots=True)
class AnkiConnectResult:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    synced: bool = False
    dry_run: bool = False
    queued_to_outbox: bool = False
    error: str = ""
    planned_notes: list[ExportedAnkiNote] = field(default_factory=list)


@dataclass(slots=True)
class _ExistingAnkiNote:
    note_id: int
    model_name: str
    field0_val: str
    field1_val: str
    tags: set[str]
    card_ids: list[int]
    decks: set[str]


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _html_escape_lines(raw: str) -> str:
    return html.escape(raw, quote=True).replace("\r\n", "\n").replace("\n", "<br>")


def _format_anki_cloze_html(raw_cloze: str) -> str:
    """4-step Cloze/HTML escape: AST parse -> escape segments -> reassemble {{cN::...}}."""
    try:
        nodes = parse_cloze_ast(raw_cloze, require_cloze=True)
    except ClozeParseError:
        return _html_escape_lines(raw_cloze)

    parts: list[str] = []
    for node in nodes:
        if isinstance(node, TextRun):
            parts.append(_html_escape_lines(node.text))
        elif isinstance(node, ClozeSpan):
            ans = _html_escape_lines(node.answer)
            if node.hint:
                hint = _html_escape_lines(node.hint)
                parts.append(f"{{{{c{node.index}::{ans}::{hint}}}}}")
            else:
                parts.append(f"{{{{c{node.index}::{ans}}}}}")
    return "".join(parts)


def _format_link_html(link: SourceLink) -> str:
    escaped_label = html.escape(link.label, quote=True)
    if link.url and link.url.startswith("https://"):
        escaped_url = html.escape(link.url, quote=True)
        return f'<a href="{escaped_url}">{escaped_label}</a>'
    return escaped_label


def _build_footer_html(
    primary: SourceLink,
    secondary_links: Sequence[SourceLink],
    quote: str,
) -> str:
    chunks: list[str] = []
    if quote.strip():
        chunks.append(f"<i>Quote:</i> {_html_escape_lines(quote.strip())}")
    source_html = _format_link_html(primary)
    if secondary_links:
        also = ", ".join(_format_link_html(s) for s in secondary_links)
        source_html = f"{source_html} (also: {also})"
    chunks.append(source_html)
    return "<br><br>" + "<br>".join(chunks)


def _build_note_tags(raw_tags: Sequence[str], guid: str, *, quarantined: bool) -> list[str]:
    cleaned = sanitize_item_tags(raw_tags)
    cleaned.append(f"lectura_guid::{guid}")
    if quarantined:
        cleaned.append("needs_review")
    return cleaned


def _collect_anki_notes(
    dataset: ExportDataset,
    config: LecturaConfig,
) -> tuple[
    list[ExportedAnkiNote],
    list[ExportedAnkiNote],
    list[ExportedAnkiNote],
    list[ExportedAnkiNote],
    list[ExportedAnkiNote],
    list[ExportedAnkiNote],
]:
    deck_root = config.anki.deck_root
    cloze_nt = config.anki.cloze_notetype
    basic_nt = config.anki.basic_notetype

    clean_clozes: list[ExportedAnkiNote] = []
    clean_vignettes: list[ExportedAnkiNote] = []
    clean_protocols: list[ExportedAnkiNote] = []
    clean_localizations: list[ExportedAnkiNote] = []
    quar_clozes: list[ExportedAnkiNote] = []
    quar_basic: list[ExportedAnkiNote] = []

    for lec in dataset.lectures:
        # 1. Clozes
        for c in lec.clozes:
            if c.is_duplicate:
                continue
            is_quar = c.confidence == "needs_verify"
            deck = (
                f"{deck_root}::_Quarantine::{c.topic_bucket}"
                if is_quar
                else f"{deck_root}::{c.topic_bucket}"
            )
            front = _format_anki_cloze_html(c.cloze_text)
            extra_main = _html_escape_lines(c.extra_detail) if c.extra_detail.strip() else ""
            back = extra_main + _build_footer_html(
                c.source_link, c.secondary_links, c.evidence_quote
            )
            note = ExportedAnkiNote(
                guid=c.guid,
                notetype=cloze_nt,
                deck=deck,
                front_or_text=front,
                back_or_extra=back,
                tags=_build_note_tags(c.tags, c.guid, quarantined=is_quar),
                secondary_guids=list(c.secondary_guids),
            )
            (quar_clozes if is_quar else clean_clozes).append(note)

        # 2. Vignettes
        for v in lec.vignettes:
            if v.is_duplicate:
                continue
            is_quar = v.confidence == "needs_verify"
            deck = (
                f"{deck_root}::_Quarantine::{v.topic_bucket}"
                if is_quar
                else f"{deck_root}::{v.topic_bucket}"
            )
            front = f"{_html_escape_lines(v.stem)}<br><br>{_html_escape_lines(v.question)}"
            back_body = _html_escape_lines(v.answer)
            if v.localization_and_rationale.strip():
                back_body += f"<br><br>{_html_escape_lines(v.localization_and_rationale)}"
            back = back_body + _build_footer_html(
                v.source_link, v.secondary_links, v.evidence_quote
            )
            note = ExportedAnkiNote(
                guid=v.guid,
                notetype=basic_nt,
                deck=deck,
                front_or_text=front,
                back_or_extra=back,
                tags=_build_note_tags(v.tags, v.guid, quarantined=is_quar),
                secondary_guids=list(v.secondary_guids),
            )
            (quar_basic if is_quar else clean_vignettes).append(note)

        # 3. Protocols
        if config.anki.include_protocol_cards:
            for p in lec.protocols:
                if p.is_duplicate:
                    continue
                is_quar = p.confidence == "needs_verify"
                deck = (
                    f"{deck_root}::_Quarantine::{p.topic_bucket}"
                    if is_quar
                    else f"{deck_root}::{p.topic_bucket}::Protocols"
                )
                front = (
                    f"{_html_escape_lines(p.title)}<br><br>{_html_escape_lines(p.trigger_context)}"
                )
                li_items = "".join(f"<li>{_html_escape_lines(st)}</li>" for st in p.steps)
                back = f"<ol>{li_items}</ol>" + _build_footer_html(
                    p.source_link, p.secondary_links, p.evidence_quote
                )
                note = ExportedAnkiNote(
                    guid=p.guid,
                    notetype=basic_nt,
                    deck=deck,
                    front_or_text=front,
                    back_or_extra=back,
                    tags=_build_note_tags(p.tags, p.guid, quarantined=is_quar),
                    secondary_guids=list(p.secondary_guids),
                )
                (quar_basic if is_quar else clean_protocols).append(note)

        # 4. Localizations
        if config.anki.include_localization_cards:
            for loc in lec.localizations:
                if loc.is_duplicate:
                    continue
                is_quar = loc.confidence == "needs_verify"
                deck = (
                    f"{deck_root}::_Quarantine::{loc.topic_bucket}"
                    if is_quar
                    else f"{deck_root}::{loc.topic_bucket}::Localization"
                )
                level_tag = loc.neuraxis_level.strip() or "unspecified_level"
                front = (
                    f"{_html_escape_lines(loc.syndrome_or_presentation)} "
                    f"[{_html_escape_lines(level_tag)}]"
                )
                parts = [f"<b>Structures:</b> {_html_escape_lines(loc.affected_structures)}"]
                parts.append(f"<b>Neuraxis:</b> {_html_escape_lines(loc.neuraxis_level)}")
                if loc.vascular_or_anatomic_correlate.strip():
                    correlate = _html_escape_lines(loc.vascular_or_anatomic_correlate)
                    parts.append(f"<b>Correlate:</b> {correlate}")
                if loc.key_rule_in_out.strip():
                    parts.append(f"<b>Rule-in/out:</b> {_html_escape_lines(loc.key_rule_in_out)}")
                back = "<br>".join(parts) + _build_footer_html(
                    loc.source_link, loc.secondary_links, loc.evidence_quote
                )
                note = ExportedAnkiNote(
                    guid=loc.guid,
                    notetype=basic_nt,
                    deck=deck,
                    front_or_text=front,
                    back_or_extra=back,
                    tags=_build_note_tags(loc.tags, loc.guid, quarantined=is_quar),
                    secondary_guids=list(loc.secondary_guids),
                )
                (quar_basic if is_quar else clean_localizations).append(note)

    return (
        clean_clozes,
        clean_vignettes,
        clean_protocols,
        clean_localizations,
        quar_clozes,
        quar_basic,
    )


def _render_headerless_csv(notes: Sequence[ExportedAnkiNote]) -> str:
    buf = io.StringIO()
    for d in _DIRECTIVES:
        buf.write(d + "\n")
    writer = csv.writer(buf, lineterminator="\n")
    for note in notes:
        writer.writerow(
            [
                note.guid,
                note.notetype,
                note.deck,
                note.front_or_text,
                note.back_or_extra,
                " ".join(note.tags),
            ]
        )
    return buf.getvalue()


def export_anki_csvs(
    dataset: ExportDataset,
    config: LecturaConfig,
    out_anki_dir: pathlib.Path,
) -> AnkiCsvResult:
    """Emit UTF-8 no-BOM headerless 6-column Anki CSVs via write_if_changed."""
    out_anki_dir.mkdir(parents=True, exist_ok=True)
    clozes, vignettes, protocols, localizations, quar_cloze, quar_basic = _collect_anki_notes(
        dataset, config
    )

    targets: list[tuple[str, list[ExportedAnkiNote]]] = [
        ("anki_cloze.csv", clozes),
        ("anki_vignettes.csv", vignettes),
        ("anki_quarantine_cloze.csv", quar_cloze),
        ("anki_quarantine_basic.csv", quar_basic),
    ]
    if config.anki.include_protocol_cards:
        targets.append(("anki_protocols.csv", protocols))
    if config.anki.include_localization_cards:
        targets.append(("anki_localizations.csv", localizations))

    files_written: list[pathlib.Path] = []
    for fname, notes in targets:
        target = out_anki_dir / fname
        content = _render_headerless_csv(notes)
        write_if_changed(target, content, encoding="utf-8")
        files_written.append(target)

    clean_total = len(clozes) + len(vignettes) + len(protocols) + len(localizations)
    quar_total = len(quar_cloze) + len(quar_basic)
    return AnkiCsvResult(
        files_written=files_written,
        clean_count=clean_total,
        quarantine_count=quar_total,
    )


def _normalize_loopback_ankiconnect_url(raw_url: str) -> str:
    url = raw_url.strip()
    parsed = urlsplit(url)
    if parsed.scheme != "http":
        raise ValueError(f"Non-http AnkiConnect scheme rejected: {url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("AnkiConnect URL must not contain credentials")
    if parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise ValueError("AnkiConnect URL must not contain path, query, or fragment")

    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_LOOPBACK:
        raise ValueError(f"Non-loopback AnkiConnect host rejected: {host!r}")
    # Rewrite localhost -> 127.0.0.1 to avoid Windows IPv6 ::1 fallback timeouts
    norm_host = "127.0.0.1" if host == "localhost" else ("[::1]" if host == "::1" else host)
    port = parsed.port or 8765
    return f"http://{norm_host}:{port}"


def _invoke_ankiconnect(
    endpoint: str,
    action: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 15.0,
) -> Any:
    body: dict[str, Any] = {"action": action, "version": 6}
    if params is not None:
        body["params"] = params
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Unexpected AnkiConnect response shape for {action}")
    if payload.get("error"):
        raise ValueError(f"AnkiConnect error in {action}: {payload['error']}")
    return payload.get("result")


def _push_notes_to_ankiconnect(
    notes: list[ExportedAnkiNote],
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    topic_filter: str = "",
    dry_run: bool = False,
    anki_sync: bool = False,
    queue_on_failure: bool = True,
    _skip_network_in_dry_run: bool = False,
) -> AnkiConnectResult:
    endpoint = _normalize_loopback_ankiconnect_url(config.anki.ankiconnect_url)

    if dry_run and _skip_network_in_dry_run:
        return AnkiConnectResult(
            dry_run=True,
            planned_notes=list(notes),
        )

    if not notes:
        return AnkiConnectResult(dry_run=dry_run)

    try:
        ver = _invoke_ankiconnect(endpoint, "version")
        if not isinstance(ver, int) or ver < 6:
            raise ValueError(f"AnkiConnect version >= 6 required, got {ver!r}")

        model_fields: dict[str, tuple[str, str]] = {}
        for nt in sorted({n.notetype for n in notes}):
            fields = _invoke_ankiconnect(endpoint, "modelFieldNames", {"modelName": nt})
            if not isinstance(fields, list) or len(fields) < 2:
                raise ValueError(f"Note type {nt!r} must have at least 2 fields, got {fields!r}")
            model_fields[nt] = (str(fields[0]), str(fields[1]))

        existing_note_ids = _invoke_ankiconnect(
            endpoint, "findNotes", {"query": "tag:lectura_guid::*"}
        )
        by_guid: dict[str, _ExistingAnkiNote] = {}

        if isinstance(existing_note_ids, list) and existing_note_ids:
            notes_raw = _invoke_ankiconnect(endpoint, "notesInfo", {"notes": existing_note_ids})
            all_card_ids: list[int] = []
            if isinstance(notes_raw, list):
                for n_obj in notes_raw:
                    if isinstance(n_obj, dict):
                        cids = n_obj.get("cards") or []
                        if isinstance(cids, list):
                            all_card_ids.extend(int(cid) for cid in cids)

            card_decks: dict[int, str] = {}
            if all_card_ids:
                cards_raw = _invoke_ankiconnect(endpoint, "cardsInfo", {"cards": all_card_ids})
                if isinstance(cards_raw, list):
                    for c_obj in cards_raw:
                        if isinstance(c_obj, dict) and "cardId" in c_obj and "deckName" in c_obj:
                            card_decks[int(c_obj["cardId"])] = str(c_obj["deckName"])

            if isinstance(notes_raw, list):
                for n_obj in notes_raw:
                    if not isinstance(n_obj, dict) or "noteId" not in n_obj:
                        continue
                    nid = int(n_obj["noteId"])
                    m_name = str(n_obj.get("modelName") or "")
                    f_dict = n_obj.get("fields") or {}
                    f0_name, f1_name = model_fields.get(m_name, ("", ""))
                    if not f0_name and isinstance(f_dict, dict) and len(f_dict) >= 2:
                        keys = list(f_dict.keys())
                        f0_name, f1_name = keys[0], keys[1]

                    f0_val = ""
                    f1_val = ""
                    if isinstance(f_dict, dict):
                        if f0_name in f_dict and isinstance(f_dict[f0_name], dict):
                            f0_val = str(f_dict[f0_name].get("value") or "")
                        if f1_name in f_dict and isinstance(f_dict[f1_name], dict):
                            f1_val = str(f_dict[f1_name].get("value") or "")

                    tags_raw = n_obj.get("tags") or []
                    tag_set = {str(t) for t in tags_raw}
                    cids = [int(cid) for cid in (n_obj.get("cards") or [])]
                    decks = {card_decks[cid] for cid in cids if cid in card_decks}

                    existing_rec = _ExistingAnkiNote(
                        note_id=nid,
                        model_name=m_name,
                        field0_val=f0_val,
                        field1_val=f1_val,
                        tags=tag_set,
                        card_ids=cids,
                        decks=decks,
                    )
                    for t in tag_set:
                        if t.startswith("lectura_guid::"):
                            g = t.removeprefix("lectura_guid::")
                            by_guid[g] = existing_rec

        to_add: list[dict[str, Any]] = []
        mutating_ops: list[dict[str, Any]] = []
        updated_count = 0
        unchanged_count = 0
        required_decks: set[str] = set()

        for note in notes:
            required_decks.add(note.deck)
            f0_name, f1_name = model_fields[note.notetype]

            matched: _ExistingAnkiNote | None = by_guid.get(note.guid)
            if matched is None:
                for sec_guid in note.secondary_guids:
                    if sec_guid in by_guid:
                        matched = by_guid[sec_guid]
                        break

            if matched is None:
                to_add.append(
                    {
                        "deckName": note.deck,
                        "modelName": note.notetype,
                        "fields": {
                            f0_name: note.front_or_text,
                            f1_name: note.back_or_extra,
                        },
                        "options": {"allowDuplicate": False},
                        "tags": list(note.tags),
                    }
                )
                continue

            fields_changed = (
                matched.field0_val != note.front_or_text or matched.field1_val != note.back_or_extra
            )
            tags_to_add = [t for t in note.tags if t not in matched.tags]
            needs_review_present = "needs_review" in matched.tags
            deck_changed = bool(matched.card_ids) and note.deck not in matched.decks

            if not (fields_changed or tags_to_add or needs_review_present or deck_changed):
                unchanged_count += 1
                continue

            updated_count += 1
            if fields_changed:
                mutating_ops.append(
                    {
                        "action": "updateNoteFields",
                        "params": {
                            "note": {
                                "id": matched.note_id,
                                "fields": {
                                    f0_name: note.front_or_text,
                                    f1_name: note.back_or_extra,
                                },
                            }
                        },
                    }
                )
            if tags_to_add:
                mutating_ops.append(
                    {
                        "action": "addTags",
                        "params": {"notes": [matched.note_id], "tags": " ".join(tags_to_add)},
                    }
                )
            if needs_review_present:
                mutating_ops.append(
                    {
                        "action": "removeTags",
                        "params": {"notes": [matched.note_id], "tags": "needs_review"},
                    }
                )
            if deck_changed:
                mutating_ops.append(
                    {
                        "action": "changeDeck",
                        "params": {"cards": matched.card_ids, "deck": note.deck},
                    }
                )

        if dry_run:
            return AnkiConnectResult(
                added=len(to_add),
                updated=updated_count,
                unchanged=unchanged_count,
                dry_run=True,
                planned_notes=list(notes),
            )

        batch_size = config.anki.ankiconnect_batch_size
        deck_ops = [{"action": "createDeck", "params": {"deck": d}} for d in sorted(required_decks)]
        for start in range(0, len(deck_ops), batch_size):
            _invoke_ankiconnect(
                endpoint, "multi", {"actions": deck_ops[start : start + batch_size]}
            )

        for start in range(0, len(mutating_ops), batch_size):
            _invoke_ankiconnect(
                endpoint, "multi", {"actions": mutating_ops[start : start + batch_size]}
            )

        added_count = 0
        for start in range(0, len(to_add), batch_size):
            batch = to_add[start : start + batch_size]
            res_ids = _invoke_ankiconnect(endpoint, "addNotes", {"notes": batch})
            if isinstance(res_ids, list):
                added_count += sum(1 for x in res_ids if x is not None)
            else:
                added_count += len(batch)

        did_sync = False
        if anki_sync or config.anki.ankiconnect_auto_sync:
            _invoke_ankiconnect(endpoint, "sync")
            did_sync = True

        return AnkiConnectResult(
            added=added_count,
            updated=updated_count,
            unchanged=unchanged_count,
            synced=did_sync,
            planned_notes=list(notes),
        )

    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if queue_on_failure:
            ostore = AnkiOutboxStore(paths.state_dir)
            ostore.save(
                AnkiOutboxState(
                    pending=True,
                    last_attempt_at=_utc_now_iso(),
                    last_error=str(exc),
                    topic_filter=topic_filter,
                    pending_guids=[n.guid for n in notes],
                    auto_sync=bool(anki_sync or config.anki.ankiconnect_auto_sync),
                    queued_notes=list(notes),
                )
            )
        return AnkiConnectResult(
            queued_to_outbox=queue_on_failure,
            error=str(exc),
            planned_notes=list(notes),
        )


def push_to_ankiconnect(
    dataset: ExportDataset,
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    topic_filter: str = "",
    dry_run: bool = False,
    anki_sync: bool = False,
    _skip_network_in_dry_run: bool = False,
) -> AnkiConnectResult:
    """Push ONLY clean + approved Anki notes via batched loopback AnkiConnect v6."""
    clozes, vignettes, protocols, localizations, _, _ = _collect_anki_notes(dataset, config)
    clean_notes = [*clozes, *vignettes, *protocols, *localizations]
    return _push_notes_to_ankiconnect(
        clean_notes,
        config,
        paths,
        topic_filter=topic_filter,
        dry_run=dry_run,
        anki_sync=anki_sync,
        queue_on_failure=True,
        _skip_network_in_dry_run=_skip_network_in_dry_run,
    )


def flush_anki_outbox(config: LecturaConfig, paths: WorkspacePaths) -> AnkiConnectResult | None:
    """Retry any queued AnkiConnect notes from state/anki_pending.json; clears on success."""
    ostore = AnkiOutboxStore(paths.state_dir)
    outbox = ostore.load()
    if not outbox.pending or not outbox.queued_notes:
        return None

    res = _push_notes_to_ankiconnect(
        list(outbox.queued_notes),
        config,
        paths,
        topic_filter=outbox.topic_filter,
        anki_sync=outbox.auto_sync,
        queue_on_failure=False,
    )
    if not res.error:
        ostore.save(AnkiOutboxState())
    else:
        outbox.last_attempt_at = _utc_now_iso()
        outbox.last_error = res.error
        ostore.save(outbox)
    return res
