"""Tests for headerless 6-column Anki CSV exporter, batched AnkiConnect v6, and offline outbox."""

from __future__ import annotations

import csv
import io
import json
import pathlib
import re
import urllib.error
from typing import Any
from unittest.mock import patch

import pytest

from lectura.cache import AnkiOutboxStore, ApprovalsStore, CacheStore, ManifestStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.exporters.anki import (
    export_anki_csvs,
    flush_anki_outbox,
    push_to_ankiconnect,
)
from lectura.exporters.core import build_export_dataset
from lectura.identity import assign_lecture_guids
from lectura.schemas import (
    SCHEMA_VERSION,
    ApprovalRecord,
    LectureStatus,
    LectureStudyPack,
    ManifestEntry,
)


def _clean_pack(
    *,
    source_kind: Any = "youtube_url",
    source_id: str = "yt_AnkiOne0001",
    source_filename: str = "",
    cloze_conf: Any = "high",
    cloze_text: str = "Window <4.5h & age >=65 uses {{1::1:1000 epi & tPA::08:42}}.",
    quar_cloze_text: str = "Unverified threshold is {{1::160 mmHg}}.",
) -> LectureStudyPack:
    return LectureStudyPack.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "source_kind": source_kind,
            "source_id": source_id,
            "source_filename": source_filename,
            "title": "Anki Lecture",
            "speaker": "Dr. Kim",
            "topic_bucket": "stroke_vascular",
            "executive_summary": "Summary",
            "needs_visual_review": False,
            "visual_review_reason": "",
            "outline": [{"timestamp": "01:00", "heading": "Intro", "key_points": ["P1"]}],
            "clinical_rules_cutoffs_and_trials": [],
            "localization_chains": [
                {
                    "syndrome_or_presentation": "Pure motor hemiparesis",
                    "affected_structures": "Posterior limb of internal capsule",
                    "neuraxis_level": "subcortical_internal_capsule",
                    "vascular_or_anatomic_correlate": "Lenticulostriate arteries",
                    "key_rule_in_out": "No cortical signs",
                    "evidence_quote": "PLIC infarct causes pure motor lacune",
                    "timestamp": "02:30",
                    "tags": ["lacunar"],
                    "confidence": "high",
                }
            ],
            "ordered_protocols": [
                {
                    "title": "Status Epilepticus Stage 1",
                    "trigger_context": "Seizure >=5 min",
                    "steps": ["Secure airway <1 min", "Give lorazepam 4 mg IV"],
                    "evidence_quote": "First check airway then give lorazepam 4 mg IV",
                    "timestamp": "04:00",
                    "tags": ["epilepsy"],
                    "confidence": "high",
                }
            ],
            "comparison_table": [],
            "visual_anchors": [],
            "clinical_pearls_and_pitfalls": [],
            "cloze_items": [
                {
                    "cloze_text": cloze_text,
                    "extra_detail": "Check SBP <185/110 & labs",
                    "evidence_quote": "Window <4.5h uses 1:1000 epi & tPA",
                    "source_modality": "narration",
                    "timestamp": "05:08",
                    "linked_visual_timestamp": "",
                    "tags": ["lectura_guid::spoof", "needs_review", "stroke"],
                    "confidence": cloze_conf,
                },
                {
                    "cloze_text": quar_cloze_text,
                    "extra_detail": "Quarantined item",
                    "evidence_quote": "",
                    "source_modality": "narration",
                    "timestamp": "06:10",
                    "linked_visual_timestamp": "",
                    "tags": ["bp"],
                    "confidence": "needs_verify",
                },
            ],
            "vignette_qas": [
                {
                    "stem": "60yo sudden aphasia.",
                    "question": "Immediate imaging?",
                    "answer": "Non-contrast head CT",
                    "localization_and_rationale": "Exclude hemorrhage.",
                    "evidence_quote": "Non-contrast head CT first",
                    "source_modality": "narration",
                    "timestamp": "07:00",
                    "linked_visual_timestamp": "",
                    "tags": ["imaging"],
                    "confidence": "high",
                }
            ],
        }
    )


def _read_anki_csv(path: pathlib.Path) -> tuple[list[str], list[list[str]]]:
    raw_bytes = path.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in raw_bytes
    lines = raw_bytes.decode("utf-8").splitlines()
    directives = [ln for ln in lines if ln.startswith("#")]
    data_lines = [ln for ln in lines if ln and not ln.startswith("#")]
    rows = list(csv.reader(io.StringIO("\n".join(data_lines))))
    return directives, rows


def test_headerless_6_col_csvs_escaping_quarantine_and_4_source_footers(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig.model_validate(
        {
            "anki": {
                "include_protocol_cards": True,
                "include_localization_cards": True,
                "cloze_notetype": "AnKingOverhaul",
            }
        }
    )
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)

    p_yt = _clean_pack(
        source_kind="youtube_url",
        source_id="yt_AnkiOne0001",
        quar_cloze_text="Unverified yt threshold {{1::160 mmHg}}.",
    )
    p_aud = _clean_pack(
        source_kind="google_drive_audio",
        source_id="gdrive_1DriveAud0001",
        source_filename="audio_rounds.m4a",
        cloze_text="Drive audio note is {{1::aspirin 325 mg}}.",
        quar_cloze_text="Unverified audio threshold {{1::170 mmHg}}.",
    )
    p_loc = _clean_pack(
        source_kind="local_file",
        source_id="local_abcdef012345",
        source_filename="ward.mp4",
        cloze_text="Local lecture rule is {{1::stat CT}}.",
        quar_cloze_text="Unverified local threshold {{1::180 mmHg}}.",
    )
    local_media = tmp_path / "ward.mp4"
    local_media.write_bytes(b"mp4")

    manifest: dict[str, ManifestEntry] = {}
    for idx, (p, loc) in enumerate([(p_yt, ""), (p_aud, ""), (p_loc, str(local_media))], start=1):
        cp = cstore.save(p, source_engine="ai_studio", model="gemini-4-neon")
        manifest[p.source_id] = ManifestEntry(
            source_id=p.source_id,
            source_kind=p.source_kind,
            canonical_url=(
                f"https://www.youtube.com/watch?v={p.source_id[3:]}"
                if p.source_kind == "youtube_url"
                else ""
            ),
            drive_file_id=p.source_id[7:] if p.source_id.startswith("gdrive_") else "",
            source_filename=p.source_filename,
            local_path=loc,
            playlist_index=idx,
            status=LectureStatus.VALIDATED,
            active_cache_path=str(cp),
        )
    ManifestStore(paths.state_dir).save(manifest)

    ds = build_export_dataset(cfg, paths)
    anki_dir = paths.out_dir / "anki"
    res = export_anki_csvs(ds, cfg, anki_dir)
    assert res.clean_count > 0
    assert res.quarantine_count == 3  # 1 needs_verify cloze per lecture

    cloze_dirs, cloze_rows = _read_anki_csv(anki_dir / "anki_cloze.csv")
    assert cloze_dirs == [
        "#separator:comma",
        "#html:true",
        "#guid column:1",
        "#notetype column:2",
        "#deck column:3",
        "#tags column:6",
    ]
    # Headerless check: first row is a 16-char hex GUID card, NOT column names
    assert re.fullmatch(r"[0-9a-f]{16}", cloze_rows[0][0])
    for row in cloze_rows:
        assert len(row) == 6
        assert row[1] == "AnKingOverhaul"
        assert row[2] == "Neurology::stroke_vascular"

    yt_row = cloze_rows[0]
    assert "&lt;4.5h &amp; age &gt;=65" in yt_row[3]
    assert "{{c1::1:1000 epi &amp; tPA::08:42}}" in yt_row[3]
    assert "&lt;a href" not in yt_row[4]
    assert '<a href="https://www.youtube.com/watch?v=AnkiOne0001&amp;t=308s">' in yt_row[4]
    assert "lectura_guid::spoof" not in yt_row[5]
    assert f"lectura_guid::{yt_row[0]}" in yt_row[5]
    assert "needs_review" not in yt_row[5].split()

    # Audio Drive footer & local zero-href footer
    aud_row = cloze_rows[1]
    assert "https://drive.google.com/file/d/1DriveAud0001/view?t=5m8s" in aud_row[4]
    assert "audio_rounds.m4a @ 05:08" in aud_row[4]

    loc_row = cloze_rows[2]
    assert "<a href" not in loc_row[4]
    assert "[Local: ward.mp4 @ 05:08]" in loc_row[4]

    # Quarantine CSVs isolate to _Quarantine subdeck
    _, q_cloze_rows = _read_anki_csv(anki_dir / "anki_quarantine_cloze.csv")
    assert len(q_cloze_rows) == 3
    for qr in q_cloze_rows:
        assert qr[2] == "Neurology::_Quarantine::stroke_vascular"
        assert "needs_review" in qr[5].split()

    # Protocols & Localizations separated cleanly
    _, proto_rows = _read_anki_csv(anki_dir / "anki_protocols.csv")
    assert proto_rows[0][2] == "Neurology::stroke_vascular::Protocols"
    assert (
        "<ol><li>Secure airway &lt;1 min</li><li>Give lorazepam 4 mg IV</li></ol>"
        in (proto_rows[0][4])
    )

    _, locz_rows = _read_anki_csv(anki_dir / "anki_localizations.csv")
    assert locz_rows[0][2] == "Neurology::stroke_vascular::Localization"
    assert "[subcortical_internal_capsule]" in locz_rows[0][3]

    _, vig_rows = _read_anki_csv(anki_dir / "anki_vignettes.csv")
    assert len(vig_rows) >= 1


def test_batched_ankiconnect_prefetch_diff_skip_tag_preserve_and_secondary_guid(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig.model_validate(
        {
            "anki": {
                "ankiconnect_url": "http://localhost:8765",  # tests normalization -> 127.0.0.1
                "cloze_notetype": "AnKingOverhaul",
                "include_protocol_cards": False,
                "include_localization_cards": False,
                "ankiconnect_batch_size": 2,
            }
        }
    )
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)

    # Lec1 has matching quarantined cloze; Lec2 has clean matching cloze (Clean-Wins!)
    p1 = _clean_pack(
        source_id="yt_CleanWin001",
        cloze_conf="needs_verify",
        cloze_text="Shared bolus is {{1::0.25 mg/kg}}.",
    )
    p2 = _clean_pack(
        source_id="yt_CleanWin002",
        cloze_conf="high",
        cloze_text="Shared bolus is {{c1::0.25 mg/kg::TNK}}.",
    )
    cp1 = cstore.save(p1, source_engine="gemini_task", model="gemini-4-neon")
    cp2 = cstore.save(p2, source_engine="ai_studio", model="gemini-4-neon")
    ManifestStore(paths.state_dir).save(
        {
            p1.source_id: ManifestEntry(
                source_id=p1.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=CleanWin001",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(cp1),
            ),
            p2.source_id: ManifestEntry(
                source_id=p2.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=CleanWin002",
                playlist_index=2,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(cp2),
            ),
        }
    )
    ds = build_export_dataset(cfg, paths)
    p1_ids = assign_lecture_guids(p1)
    p2_ids = assign_lecture_guids(p2)
    old_sec_guid = p1_ids.cloze[0].guid
    win_guid = p2_ids.cloze[0].guid
    unchanged_vig_guid = p1_ids.vignette[0].guid

    # Pre-seed unchanged vignette note and secondary_guid note in mocked Anki DB
    export_anki_csvs(ds, cfg, paths.out_dir / "anki")
    # Build mock Anki state matching exact expected front/extra for unchanged_vig_guid
    vig_note = next(
        note
        for note in [
            # recompute via a dry push
            *push_to_ankiconnect(
                ds,
                cfg,
                paths,
                dry_run=True,
                _skip_network_in_dry_run=True,
            ).planned_notes
        ]
        if note.guid == unchanged_vig_guid
    )

    anki_requests: list[tuple[str, str, dict[str, Any]]] = []

    class _FakeResp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._data = json.dumps(body).encode("utf-8")

        def read(self) -> bytes:
            return self._data

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            pass

    def _dispatch_action(action: str, params: dict[str, Any]) -> Any:
        if action == "version":
            return 6
        if action == "modelFieldNames":
            if params["modelName"] == "AnKingOverhaul":
                return ["Text", "Extra"]
            return ["Front", "Back"]
        if action == "findNotes":
            return [101, 102]
        if action == "notesInfo":
            return [
                {
                    "noteId": 101,
                    "modelName": "Basic",
                    "tags": [*vig_note.tags, "marked"],  # User tag MUST stay!
                    "fields": {
                        "Front": {"value": vig_note.front_or_text},
                        "Back": {"value": vig_note.back_or_extra},
                    },
                    "cards": [1001],
                },
                {
                    "noteId": 102,
                    "modelName": "AnKingOverhaul",
                    "tags": [f"lectura_guid::{old_sec_guid}", "leech", "stale_tag"],
                    "fields": {"Text": {"value": "Old text"}, "Extra": {"value": "Old extra"}},
                    "cards": [1002],
                },
            ]
        if action == "cardsInfo":
            return [
                {"cardId": 1001, "deckName": vig_note.deck},
                {"cardId": 1002, "deckName": "Neurology::OldSubdeck"},
            ]
        if action == "createDeck":
            return 1
        if action == "addNotes":
            return [200 + i for i in range(len(params.get("notes", [])))]
        if action == "multi":
            results = []
            for sub in params.get("actions", []):
                results.append(
                    {
                        "result": _dispatch_action(sub["action"], sub.get("params", {})),
                        "error": None,
                    }
                )
            return results
        return None

    def _fake_urlopen(req: Any, timeout: float = 15.0) -> _FakeResp:
        del timeout
        payload = json.loads(req.data.decode("utf-8"))
        action = payload["action"]
        params = payload.get("params", {})
        anki_requests.append((req.full_url, action, params))
        return _FakeResp({"result": _dispatch_action(action, params), "error": None})

    with patch("lectura.exporters.anki.urllib.request.urlopen", side_effect=_fake_urlopen):
        res = push_to_ankiconnect(ds, cfg, paths, anki_sync=True)

    # All requests used normalized 127.0.0.1 instead of localhost
    assert all(url.startswith("http://127.0.0.1:8765") for url, _, _ in anki_requests)
    assert res.unchanged >= 1
    assert res.updated >= 1
    assert res.added == 0  # Clean-Wins matched note 102 via secondary_guid (no duplicate addNotes!)
    assert res.synced is True

    # Verify user tag 'marked' wasn't wiped & note 102 got updated without wiping 'leech'
    flattened_ops: list[tuple[str, dict[str, Any]]] = []
    for _, act, prm in anki_requests:
        if act == "multi":
            for sub in prm["actions"]:
                flattened_ops.append((sub["action"], sub["params"]))
        else:
            flattened_ops.append((act, prm))

    update_field_ids = [p["note"]["id"] for a, p in flattened_ops if a == "updateNoteFields"]
    assert 101 not in update_field_ids  # Diff-skipped unchanged note 101!
    assert 102 in update_field_ids
    assert any(
        a == "changeDeck" and p["deck"] == "Neurology::stroke_vascular" for a, p in flattened_ops
    )
    assert any(
        a == "addTags" and f"lectura_guid::{win_guid}" in p["tags"] for a, p in flattened_ops
    )
    assert not any(a == "removeTags" and "leech" in p["tags"] for a, p in flattened_ops)


def test_ankiconnect_offline_outbox_fallback_and_flush(tmp_path: pathlib.Path) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    p = _clean_pack(source_id="yt_Outbox00001")
    cp = CacheStore(paths.cache_dir).save(p, source_engine="ai_studio", model="gemini-4-neon")
    ManifestStore(paths.state_dir).save(
        {
            p.source_id: ManifestEntry(
                source_id=p.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=Outbox00001",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(cp),
            )
        }
    )
    ApprovalsStore(paths.state_dir).save(
        {
            assign_lecture_guids(p).cloze[1].guid: ApprovalRecord(
                guid=assign_lecture_guids(p).cloze[1].guid,
                item_kind="cloze",
                anchor_key="x",
                decision="rejected",
                reviewed_at="2026-12-03T12:00:00Z",
            )
        }
    )
    ds = build_export_dataset(cfg, paths)

    with patch(
        "lectura.exporters.anki.urllib.request.urlopen",
        side_effect=urllib.error.URLError("Connection refused"),
    ):
        fail_res = push_to_ankiconnect(ds, cfg, paths, anki_sync=True)

    assert fail_res.queued_to_outbox is True
    outbox = AnkiOutboxStore(paths.state_dir).load()
    assert outbox.pending is True
    assert len(outbox.queued_notes) > 0

    # Now Anki Desktop opens -> flush_anki_outbox succeeds and clears outbox
    class _OkResp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._data = json.dumps(body).encode("utf-8")

        def read(self) -> bytes:
            return self._data

        def __enter__(self) -> _OkResp:
            return self

        def __exit__(self, *args: object) -> None:
            pass

    def _ok_urlopen(req: Any, timeout: float = 15.0) -> _OkResp:
        del timeout
        payload = json.loads(req.data.decode("utf-8"))
        action = payload["action"]
        params = payload.get("params", {})
        if action == "version":
            return _OkResp({"result": 6, "error": None})
        if action == "modelFieldNames":
            return _OkResp(
                {
                    "result": ["Text", "Back Extra"]
                    if params["modelName"] == "Cloze"
                    else ["Front", "Back"],
                    "error": None,
                }
            )
        if action in {"findNotes", "notesInfo", "cardsInfo"}:
            return _OkResp({"result": [], "error": None})
        if action == "addNotes":
            return _OkResp(
                {"result": [300 + i for i in range(len(params["notes"]))], "error": None}
            )
        return _OkResp({"result": None, "error": None})

    with patch("lectura.exporters.anki.urllib.request.urlopen", side_effect=_ok_urlopen):
        flush_res = flush_anki_outbox(cfg, paths)

    assert flush_res is not None
    assert flush_res.added == len(outbox.queued_notes)
    assert AnkiOutboxStore(paths.state_dir).load().pending is False

    # Defense-in-depth: push_to_ankiconnect independently rejects non-loopback hosts
    bad_cfg = cfg.model_copy(deep=True)
    bad_cfg.anki.ankiconnect_url = "http://evil.example.com:8765"
    with pytest.raises(ValueError, match="loopback"):
        push_to_ankiconnect(ds, bad_cfg, paths)
