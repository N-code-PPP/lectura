"""Clinical grounding linter across 5 item kinds, tag sanitizer, and per-lecture checklists."""

from __future__ import annotations

import datetime as dt
import pathlib
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from lectura.cache import (
    ApprovalsStore,
    CacheStore,
    FileLock,
    ManifestStore,
    write_if_changed,
)
from lectura.config import LecturaConfig, WorkspacePaths
from lectura.identity import (
    ClozeParseError,
    ClozeSpan,
    LectureGuidIndex,
    assign_lecture_guids,
    canonical_drive_url,
    canonical_youtube_url,
    format_timestamp_mmss,
    normalize_topic_bucket,
    parse_cloze_ast,
    parse_timestamp_seconds,
    sanitize_item_tags,
    validate_source_id,
)
from lectura.schemas import (
    ApprovalRecord,
    ItemKind,
    LectureStatus,
    LectureStudyPack,
    ManifestEntry,
    SourceEngine,
)

_VISUAL_MODALITIES: frozenset[str] = frozenset(
    {"neuroimaging", "eeg_emg", "slide_text", "table_diagram"}
)
_CHECKBOX_RE = re.compile(
    r"^\s*-\s*\[([xX ])\]\s*(APPROVE|REJECT)\s+([0-9a-f]{16})\b",
    re.MULTILINE,
)


@dataclass(slots=True)
class LintResult:
    pack: LectureStudyPack
    guid_index: LectureGuidIndex
    quarantine_reasons: dict[str, list[str]] = field(default_factory=dict)
    previews: dict[str, str] = field(default_factory=dict)
    quotes: dict[str, str] = field(default_factory=dict)
    timestamps: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_topic_bucket(
    raw_topic: str,
    section_tag: str,
    config: LecturaConfig,
) -> tuple[str, str | None]:
    norm_pack = normalize_topic_bucket(raw_topic) if raw_topic.strip() else ""
    norm_section = normalize_topic_bucket(section_tag) if section_tag.strip() else ""

    if norm_pack and norm_pack != "general_neurology":
        candidate = norm_pack
    elif norm_section:
        candidate = norm_section
    else:
        candidate = "general_neurology"

    aliased = config.taxonomy.aliases.get(candidate, candidate)
    slug = normalize_topic_bucket(aliased)

    if config.taxonomy.strict and slug not in config.taxonomy.default_buckets:
        return (
            "general_neurology",
            f"Topic {slug!r} is outside strict default_buckets; mapped to 'general_neurology'.",
        )
    return slug, None


def _has_forbidden_llm_tag(tags: list[str]) -> bool:
    for raw in tags:
        norm = raw.strip().lower()
        if (
            norm.startswith("lectura_guid::")
            or norm == "needs_review"
            or norm.startswith("needs_review::")
        ):
            return True
    return False


def _dedup_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def lint_study_pack(
    pack: LectureStudyPack,
    config: LecturaConfig,
    *,
    section_tag: str = "",
    duration_sec: int | None = None,
) -> LintResult:
    """Validate grounding, tags, timestamps, Cloze AST, and visual review rules."""
    if not pack.cloze_items and not pack.vignette_qas and not pack.outline:
        raise ValueError("Empty study pack: zero cloze_items, vignette_qas, and outline sections.")

    vpack = pack.model_copy(deep=True)
    resolved_topic, topic_warn = resolve_topic_bucket(vpack.topic_bucket, section_tag, config)
    vpack.topic_bucket = resolved_topic

    guid_index = assign_lecture_guids(vpack)
    result = LintResult(pack=vpack, guid_index=guid_index)
    if topic_warn:
        result.warnings.append(topic_warn)

    def _lint_timestamp(ts: str, reasons: list[str]) -> None:
        try:
            secs = parse_timestamp_seconds(ts)
        except ValueError:
            reasons.append("invalid_timestamp")
            return
        if duration_sec is not None and secs > duration_sec + 5:
            reasons.append("timestamp_exceeds_duration")

    def _clean_tags(tags: list[str], kind: ItemKind, guid: str) -> list[str]:
        if _has_forbidden_llm_tag(tags):
            result.warnings.append(
                f"Stripped forbidden LLM tag(s) (lectura_guid::/needs_review) on {kind} [{guid}]"
            )
        return sanitize_item_tags(tags)

    # 1. Localization chains
    for idx, loc in enumerate(vpack.localization_chains):
        ident = guid_index.localization[idx]
        loc.tags = _clean_tags(loc.tags, "localization", ident.guid)
        reasons: list[str] = []
        _lint_timestamp(loc.timestamp, reasons)
        if (
            not loc.syndrome_or_presentation.strip()
            or not loc.neuraxis_level.strip()
            or not loc.affected_structures.strip()
        ):
            reasons.append("missing_neuraxis_or_anatomy")
        if not loc.evidence_quote.strip():
            reasons.append("missing_evidence_quote")
        if reasons or loc.confidence == "needs_verify":
            loc.confidence = "needs_verify"
            result.quarantine_reasons[ident.guid] = _dedup_preserve(reasons or ["model_uncertain"])
            result.previews[ident.guid] = (
                f"{loc.syndrome_or_presentation} -> {loc.affected_structures}"
            )
            result.quotes[ident.guid] = loc.evidence_quote
            result.timestamps[ident.guid] = loc.timestamp

    # 2. Ordered protocols
    for idx, proto in enumerate(vpack.ordered_protocols):
        ident = guid_index.protocol[idx]
        proto.tags = _clean_tags(proto.tags, "protocol", ident.guid)
        reasons = []
        _lint_timestamp(proto.timestamp, reasons)
        valid_steps = [s for s in proto.steps if s.strip()]
        if not proto.title.strip() or not proto.trigger_context.strip() or len(valid_steps) < 2:
            reasons.append("incomplete_protocol_steps")
        if not proto.evidence_quote.strip():
            reasons.append("missing_evidence_quote")
        if reasons or proto.confidence == "needs_verify":
            proto.confidence = "needs_verify"
            result.quarantine_reasons[ident.guid] = _dedup_preserve(reasons or ["model_uncertain"])
            result.previews[ident.guid] = f"{proto.title}: {proto.trigger_context}"
            result.quotes[ident.guid] = proto.evidence_quote
            result.timestamps[ident.guid] = proto.timestamp

    # 3. Comparison table rows
    for idx, row in enumerate(vpack.comparison_table):
        ident = guid_index.comparison[idx]
        reasons = []
        _lint_timestamp(row.timestamp, reasons)
        if vpack.needs_visual_review and row.source_modality in _VISUAL_MODALITIES:
            reasons.append("visual_review_required")
        if not row.table_group.strip() or not row.entity.strip():
            reasons.append("incomplete_comparison_entity")
        if not row.evidence_quote.strip():
            reasons.append("missing_evidence_quote")
        if reasons or row.confidence == "needs_verify":
            row.confidence = "needs_verify"
            result.quarantine_reasons[ident.guid] = _dedup_preserve(reasons or ["model_uncertain"])
            result.previews[ident.guid] = (
                f"[{row.table_group}] {row.entity}: {row.management_and_pitfalls}"
            )
            result.quotes[ident.guid] = row.evidence_quote
            result.timestamps[ident.guid] = row.timestamp

    # 4. Cloze items
    for idx, cloze in enumerate(vpack.cloze_items):
        ident = guid_index.cloze[idx]
        cloze.tags = _clean_tags(cloze.tags, "cloze", ident.guid)
        reasons = []
        _lint_timestamp(cloze.timestamp, reasons)
        if cloze.linked_visual_timestamp.strip():
            _lint_timestamp(cloze.linked_visual_timestamp, reasons)
        if vpack.needs_visual_review and cloze.source_modality in _VISUAL_MODALITIES:
            reasons.append("visual_review_required")
        if not cloze.evidence_quote.strip():
            reasons.append("missing_evidence_quote")
        if len(cloze.cloze_text) > 320:
            reasons.append("cloze_text_too_long")
        try:
            nodes = parse_cloze_ast(cloze.cloze_text, require_cloze=True)
            for node in nodes:
                if isinstance(node, ClozeSpan) and len(node.answer.split()) > 12:
                    reasons.append("cloze_blank_too_long")
                    break
        except ClozeParseError:
            reasons.append("broken_cloze_syntax")

        if reasons or cloze.confidence == "needs_verify":
            cloze.confidence = "needs_verify"
            result.quarantine_reasons[ident.guid] = _dedup_preserve(reasons or ["model_uncertain"])
            result.previews[ident.guid] = cloze.cloze_text
            result.quotes[ident.guid] = cloze.evidence_quote
            result.timestamps[ident.guid] = cloze.timestamp

    # 5. Vignette Q&As
    for idx, vig in enumerate(vpack.vignette_qas):
        ident = guid_index.vignette[idx]
        vig.tags = _clean_tags(vig.tags, "vignette", ident.guid)
        reasons = []
        _lint_timestamp(vig.timestamp, reasons)
        if vig.linked_visual_timestamp.strip():
            _lint_timestamp(vig.linked_visual_timestamp, reasons)
        if vpack.needs_visual_review and vig.source_modality in _VISUAL_MODALITIES:
            reasons.append("visual_review_required")
        if not vig.stem.strip() or not vig.question.strip() or not vig.answer.strip():
            reasons.append("incomplete_vignette")
        if not vig.evidence_quote.strip():
            reasons.append("missing_evidence_quote")
        if reasons or vig.confidence == "needs_verify":
            vig.confidence = "needs_verify"
            result.quarantine_reasons[ident.guid] = _dedup_preserve(reasons or ["model_uncertain"])
            result.previews[ident.guid] = f"{vig.stem} -> {vig.question} ({vig.answer})"
            result.quotes[ident.guid] = vig.evidence_quote
            result.timestamps[ident.guid] = vig.timestamp

    # Soft card-yield warnings (never auto-quarantine clean cards)
    if len(vpack.cloze_items) > config.studio.max_clozes_per_lecture:
        result.warnings.append(
            f"Soft cap notice: {len(vpack.cloze_items)} cloze_items exceed "
            f"max_clozes_per_lecture={config.studio.max_clozes_per_lecture}"
        )
    if len(vpack.vignette_qas) > config.studio.max_vignettes_per_lecture:
        result.warnings.append(
            f"Soft cap notice: {len(vpack.vignette_qas)} vignette_qas exceed "
            f"max_vignettes_per_lecture={config.studio.max_vignettes_per_lecture}"
        )

    return result


def _format_safe_source_ref(
    entry: ManifestEntry | None,
    pack: LectureStudyPack,
    timestamp: str,
) -> str:
    try:
        secs = parse_timestamp_seconds(timestamp)
    except ValueError:
        secs = 0
    ts_label = format_timestamp_mmss(secs)
    kind = entry.source_kind if entry else pack.source_kind

    if kind == "youtube_url" and pack.source_id.startswith("yt_"):
        yt_id = pack.source_id.removeprefix("yt_")
        try:
            url = canonical_youtube_url(yt_id, seconds=secs)
            return f"[YouTube @ {ts_label}]({url})"
        except ValueError:
            return f"@ {ts_label}"

    if kind in {"google_drive_video", "google_drive_audio"} and pack.source_id.startswith(
        "gdrive_"
    ):
        drive_id = pack.source_id.removeprefix("gdrive_")
        fname = (entry.source_filename if entry else pack.source_filename) or pack.source_id
        try:
            url = canonical_drive_url(drive_id, seconds=secs)
            return f"[{fname} @ {ts_label}]({url})"
        except ValueError:
            return f"[{fname} @ {ts_label}]"

    local_name = (
        pathlib.Path(entry.local_path).name
        if entry and entry.local_path
        else (entry.source_filename if entry else pack.source_filename) or pack.source_id
    )
    return f"[Local: {local_name} @ {ts_label}]"


def render_lecture_quarantine_checklist(
    entry: ManifestEntry | None,
    lint_res: LintResult,
    approvals: Mapping[str, ApprovalRecord],
) -> str:
    """Render per-lecture mobile checklist markdown for unresolved quarantined items."""
    sid = validate_source_id(lint_res.pack.source_id)
    pending_guids = [guid for guid in lint_res.quarantine_reasons if guid not in approvals]

    lines = [
        f"# Quarantine Review — {lint_res.pack.title or sid}",
        "",
        f"- **source_id:** `{sid}`",
        f"- **topic_bucket:** `{lint_res.pack.topic_bucket}`",
        f"- **needs_visual_review:** `{lint_res.pack.needs_visual_review}`",
        "",
    ]
    if lint_res.pack.visual_review_reason:
        lines.append(f"> Visual review note: {lint_res.pack.visual_review_reason}")
        lines.append("")

    if not pending_guids:
        lines.append(f"_All quarantined items resolved for {sid}._")
        lines.append("")
        return "\n".join(lines)

    for guid in pending_guids:
        ident = lint_res.guid_index.by_guid[guid]
        reasons = ", ".join(lint_res.quarantine_reasons[guid])
        preview = lint_res.previews.get(guid, "").replace("\n", " ").strip()
        quote = lint_res.quotes.get(guid, "").replace("\n", " ").strip()
        ts = lint_res.timestamps.get(guid, "00:00")
        ref = _format_safe_source_ref(entry, lint_res.pack, ts)

        lines.extend(
            [
                f"### [{guid}] ({ident.item_kind}) — {reasons}",
                "",
                f"- **Item:** {preview}",
                f"- **Quote:** {quote or '(missing)'}",
                f"- **Source:** {ref}",
                "",
                f"- [ ] APPROVE {guid}",
                f"- [ ] REJECT {guid}",
                "",
            ]
        )
    return "\n".join(lines)


def _index_validated_packs(
    config: LecturaConfig,
    paths: WorkspacePaths,
) -> tuple[
    dict[str, tuple[ItemKind, str, list[str]]],
    list[tuple[ManifestEntry, LintResult]],
]:
    manifest = ManifestStore(paths.state_dir).load()
    cache_store = CacheStore(paths.cache_dir)
    guid_meta: dict[str, tuple[ItemKind, str, list[str]]] = {}
    linted: list[tuple[ManifestEntry, LintResult]] = []

    for entry in sorted(manifest.values(), key=lambda e: (e.playlist_index, e.source_id)):
        if entry.status not in {LectureStatus.VALIDATED, LectureStatus.EXPORTED}:
            continue
        if not entry.active_cache_path:
            continue
        env = cache_store.load(pathlib.Path(entry.active_cache_path))
        if env is None:
            continue
        try:
            lres = lint_study_pack(
                env.pack,
                config,
                section_tag=entry.section_tag,
                duration_sec=entry.duration_sec,
            )
        except ValueError:
            continue
        linted.append((entry, lres))
        for guid, ident in lres.guid_index.by_guid.items():
            reasons = lres.quarantine_reasons.get(guid, [])
            guid_meta[guid] = (ident.item_kind, ident.anchor_key, reasons)
    return guid_meta, linted


def sync_mobile_checklists(
    config: LecturaConfig,
    paths: WorkspacePaths,
) -> tuple[bool, list[str]]:
    """Fold checked boxes across review/*_quarantine*.md (incl. conflict copies) safely."""
    warnings: list[str] = []
    astore = ApprovalsStore(paths.state_dir)

    with FileLock(astore.lock_path):
        before_digest = astore.digest()
        approvals = astore.load()
        guid_meta, linted = _index_validated_packs(config, paths)

        checked_decisions: dict[str, set[Literal["approved", "rejected"]]] = defaultdict(set)
        if paths.review_dir.is_dir():
            for chk_path in sorted(paths.review_dir.glob("*_quarantine*.md")):
                if not chk_path.is_file():
                    continue
                try:
                    content = chk_path.read_text(encoding="utf-8")
                except OSError as exc:
                    warnings.append(f"Could not read checklist {chk_path.name}: {exc}")
                    continue

                for match in _CHECKBOX_RE.finditer(content):
                    mark, verb, guid = match.group(1), match.group(2), match.group(3)
                    if mark.lower() != "x":
                        continue
                    dec: Literal["approved", "rejected"] = (
                        "approved" if verb == "APPROVE" else "rejected"
                    )
                    checked_decisions[guid].add(dec)

        updated = False
        now_iso = _utc_now_iso()
        for guid, decisions in sorted(checked_decisions.items()):
            if len(decisions) > 1:
                warnings.append(
                    f"Conflict in mobile checklists for {guid} (both APPROVE & REJECT checked); "
                    "leaving pending."
                )
                continue

            decision = next(iter(decisions))
            meta = guid_meta.get(guid)
            existing = approvals.get(guid)
            if meta is not None:
                item_kind, anchor_key, reasons = meta
            elif existing is not None:
                item_kind = existing.item_kind
                anchor_key = existing.anchor_key
                reasons = existing.quarantine_reasons
            else:
                warnings.append(f"Ignored checkbox for unknown GUID {guid}.")
                continue

            if (
                decision == "approved"
                and "broken_cloze_syntax" in reasons
                and not (existing and existing.override_text.strip())
            ):
                warnings.append(
                    f"Refused mobile APPROVE on broken_cloze_syntax item [{guid}]; "
                    "use `lectura approve <guid> --override-text` to supply valid Cloze syntax."
                )
                continue

            new_rec = ApprovalRecord(
                guid=guid,
                item_kind=item_kind,
                anchor_key=anchor_key,
                decision=decision,
                override_text=existing.override_text if existing else "",
                override_extra=existing.override_extra if existing else "",
                quarantine_reasons=list(reasons),
                source="mobile_checklist",
                reviewed_at=now_iso,
            )
            if existing is None or existing.decision != decision:
                approvals[guid] = new_rec
                updated = True

        if updated:
            astore.save(approvals)
        after_digest = astore.digest()

        # Refresh per-lecture checklists byte-efficiently via write_if_changed
        for entry, lres in linted:
            chk_file = paths.review_dir / f"{validate_source_id(entry.source_id)}_quarantine.md"
            if lres.quarantine_reasons or chk_file.is_file():
                rendered = render_lecture_quarantine_checklist(entry, lres, approvals)
                write_if_changed(chk_file, rendered)

    return before_digest != after_digest, warnings


def apply_approval(
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    guid: str,
    decision: Literal["approved", "rejected"],
    override_text: str = "",
    override_extra: str = "",
) -> ApprovalRecord:
    """Apply CLI approval/rejection with kind-aware override validation without mutating cache."""
    astore = ApprovalsStore(paths.state_dir)
    with FileLock(astore.lock_path):
        approvals = astore.load()
        guid_meta, linted = _index_validated_packs(config, paths)
        meta = guid_meta.get(guid)
        existing = approvals.get(guid)
        if meta is not None:
            item_kind, anchor_key, reasons = meta
        elif existing is not None:
            item_kind = existing.item_kind
            anchor_key = existing.anchor_key
            reasons = existing.quarantine_reasons
        else:
            raise KeyError(f"Unknown item GUID: {guid!r}")

        clean_override = override_text.strip()
        if decision == "approved" and item_kind == "cloze":
            if (
                "broken_cloze_syntax" in reasons
                and not clean_override
                and not (existing and existing.override_text.strip())
            ):
                raise ValueError(
                    f"Item [{guid}] failed broken_cloze_syntax and requires valid --override-text"
                )
            if clean_override:
                nodes = parse_cloze_ast(clean_override, require_cloze=True)
                for node in nodes:
                    if isinstance(node, ClozeSpan) and len(node.answer.split()) > 12:
                        raise ValueError("Cloze blank in --override-text exceeds 12 words")
                if len(clean_override) > 320:
                    raise ValueError("Cloze --override-text exceeds 320 characters")

        record = ApprovalRecord(
            guid=guid,
            item_kind=item_kind,
            anchor_key=anchor_key,
            decision=decision,
            override_text=override_text
            if override_text != ""
            else (existing.override_text if existing else ""),
            override_extra=override_extra
            if override_extra != ""
            else (existing.override_extra if existing else ""),
            quarantine_reasons=list(reasons),
            source="cli",
            reviewed_at=_utc_now_iso(),
        )
        approvals[guid] = record
        astore.save(approvals)

        for entry, lres in linted:
            if guid in lres.guid_index.by_guid:
                chk_file = paths.review_dir / f"{validate_source_id(entry.source_id)}_quarantine.md"
                if lres.quarantine_reasons or chk_file.is_file():
                    rendered = render_lecture_quarantine_checklist(entry, lres, approvals)
                    write_if_changed(chk_file, rendered)

    return record


def validate_and_commit_pack(
    pack: LectureStudyPack,
    config: LecturaConfig,
    paths: WorkspacePaths,
    entry: ManifestEntry,
    source_engine: SourceEngine,
    model_name: str,
    origin_file: str,
) -> tuple[pathlib.Path, list[str]]:
    """Lint, fold any prior mobile decisions, commit immutable cache, and update checklist."""
    sync_mobile_checklists(config, paths)
    lres = lint_study_pack(
        pack,
        config,
        section_tag=entry.section_tag,
        duration_sec=entry.duration_sec,
    )
    cache_path = CacheStore(paths.cache_dir).save(
        lres.pack,
        source_engine=source_engine,
        model=model_name,
        origin_file=origin_file,
    )

    approvals = ApprovalsStore(paths.state_dir).load()
    chk_file = paths.review_dir / f"{validate_source_id(lres.pack.source_id)}_quarantine.md"
    if lres.quarantine_reasons or chk_file.is_file():
        rendered = render_lecture_quarantine_checklist(entry, lres, approvals)
        write_if_changed(chk_file, rendered)

    return cache_path, lres.warnings
