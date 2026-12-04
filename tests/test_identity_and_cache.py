"""Tests for shared identity layer and locked atomic persistence stores."""

from __future__ import annotations

import json
import pathlib
import threading
import time

import pytest

from lectura.cache import (
    AnkiOutboxStore,
    ApprovalsStore,
    CacheStore,
    FileLock,
    ManifestStore,
    SessionStore,
    atomic_write_text,
    write_if_changed,
)
from lectura.identity import (
    ClozeParseError,
    ClozeSpan,
    TextRun,
    assign_lecture_guids,
    canonical_cloze_anchor,
    canonical_drive_url,
    canonical_youtube_url,
    compute_anchor_key,
    compute_item_guid,
    extract_drive_file_id,
    extract_youtube_id,
    format_drive_t_param,
    format_timestamp_mmss,
    guard_windows_path_length,
    make_local_source_id,
    normalize_anchor_text,
    normalize_topic_bucket,
    parse_cloze_ast,
    parse_timestamp_seconds,
    sanitize_item_tags,
    slugify_windows,
    validate_source_id,
    validate_topic_slug,
)
from lectura.schemas import (
    SCHEMA_VERSION,
    AnkiOutboxState,
    ApprovalRecord,
    ClozeItem,
    ComparisonRow,
    LectureStatus,
    LectureStudyPack,
    LocalizationChain,
    ManifestEntry,
    OrderedProtocol,
    SessionState,
    VignetteQA,
)


def _sample_pack(
    *,
    cloze_text: str = "First-line dose is {{1::1:1000 epinephrine::08:42}}.",
    timestamp: str = "08:42",
    rationale: str = "Original rationale",
) -> LectureStudyPack:
    return LectureStudyPack(
        schema_version=SCHEMA_VERSION,
        source_kind="youtube_url",
        source_id="yt_AbCdEfGh123",
        source_filename="",
        title="Anaphylaxis and Status",
        speaker="Dr. Smith",
        topic_bucket="neurocritical_care",
        executive_summary="Summary",
        needs_visual_review=False,
        visual_review_reason="",
        outline=[],
        clinical_rules_cutoffs_and_trials=[],
        localization_chains=[
            LocalizationChain(
                syndrome_or_presentation="Wallenberg syndrome",
                affected_structures="Lateral medulla",
                neuraxis_level="brainstem_medulla",
                vascular_or_anatomic_correlate="PICA / vertebral artery",
                key_rule_in_out="Crossed pain and temperature loss",
                evidence_quote="Lateral medulla gives crossed sensory deficits",
                timestamp=timestamp,
                tags=["brainstem"],
                confidence="high",
            )
        ],
        ordered_protocols=[
            OrderedProtocol(
                title="Status Epilepticus Stage 1",
                trigger_context="Seizure > 5 minutes",
                steps=["Lorazepam 4 mg IV", "Repeat once if ongoing"],
                evidence_quote="Give lorazepam 4 mg IV at 5 minutes",
                timestamp=timestamp,
                tags=["epilepsy"],
                confidence="high",
            )
        ],
        comparison_table=[
            ComparisonRow(
                table_group="Benzodiazepines",
                entity="Lorazepam",
                localization_or_mechanism="GABA-A potentiator",
                hallmark_features="Rapid CNS penetration",
                workup_and_imaging="Check airway",
                management_and_pitfalls="0.1 mg/kg up to 4 mg",
                evidence_quote="Lorazepam 0.1 mg/kg max 4 mg per dose",
                source_modality="narration",
                timestamp=timestamp,
                confidence="high",
            )
        ],
        visual_anchors=[],
        clinical_pearls_and_pitfalls=[],
        cloze_items=[
            ClozeItem(
                cloze_text=cloze_text,
                extra_detail="Extra detail",
                evidence_quote="Use 1:1000 concentration",
                source_modality="narration",
                timestamp=timestamp,
                linked_visual_timestamp="",
                tags=["emergency"],
                confidence="high",
            )
        ],
        vignette_qas=[
            VignetteQA(
                stem="55yo with vertigo, dysphagia, and ipsilateral Horner.",
                question="Which vessel is occluded?",
                answer="Vertebral artery / PICA",
                localization_and_rationale=rationale,
                evidence_quote="Classic lateral medullary PICA stroke",
                source_modality="narration",
                timestamp=timestamp,
                linked_visual_timestamp="",
                tags=["stroke"],
                confidence="high",
            )
        ],
    )


def test_source_id_validation_and_traversal_guards(tmp_path: pathlib.Path) -> None:
    assert validate_source_id("yt_AbCdEfGh123") == "yt_AbCdEfGh123"
    assert validate_source_id("gdrive_1AbCdEfGhIjKlMn") == "gdrive_1AbCdEfGhIjKlMn"

    sample_file = tmp_path / "lecture.mp4"
    sample_file.write_bytes(b"Lectura sample video bytes" * 100)
    local_id = make_local_source_id(sample_file, chunk_size=32)
    assert local_id.startswith("local_") and len(local_id) == 18
    assert validate_source_id(local_id) == local_id

    for bad_id in [
        "../etc/passwd",
        "yt_short",
        "yt_abc/def1234",
        "gdrive_abc..\\x",
        "local_UPPERCASE123",
        "yt_1234567890!",
        "",
    ]:
        with pytest.raises(ValueError):
            validate_source_id(bad_id)

    assert validate_topic_slug("stroke_vascular") == "stroke_vascular"
    with pytest.raises(ValueError):
        validate_topic_slug("../evil")
    assert normalize_topic_bucket("  Stroke / Vascular!! ") == "stroke_vascular"


def test_url_extraction_preserves_case_and_formats() -> None:
    assert extract_youtube_id("https://www.youtube.com/watch?v=AbCdEfGh123&t=45s") == "AbCdEfGh123"
    assert extract_youtube_id("https://youtu.be/XyZ987_65-4?si=share123") == "XyZ987_65-4"
    assert (
        extract_youtube_id("https://m.youtube.com/live/LiveId12345?feature=share") == "LiveId12345"
    )
    assert extract_youtube_id("https://www.youtube.com/shorts/Short_12345") == "Short_12345"
    assert extract_youtube_id("https://www.youtube.com/embed/EmbedId9999") == "EmbedId9999"
    assert extract_youtube_id("https://evil.example.com/watch?v=AbCdEfGh123") is None

    assert (
        extract_drive_file_id("https://drive.google.com/file/d/1AbCdEfGhIjKlMn_99/view?usp=sharing")
        == "1AbCdEfGhIjKlMn_99"
    )
    assert (
        extract_drive_file_id("https://drive.google.com/file/u/1/d/1MultiAccountFileId9/view")
        == "1MultiAccountFileId9"
    )
    assert (
        extract_drive_file_id("https://drive.google.com/open?id=1OpenIdAbCdEfGh")
        == "1OpenIdAbCdEfGh"
    )
    assert (
        extract_drive_file_id("https://drive.google.com/uc?id=1UcIdAbCdEfGhIj") == "1UcIdAbCdEfGhIj"
    )
    assert extract_drive_file_id("https://evil.google.com/file/d/1234567890") is None

    assert (
        canonical_youtube_url("AbCdEfGh123", seconds=75)
        == "https://www.youtube.com/watch?v=AbCdEfGh123&t=75s"
    )
    assert (
        canonical_drive_url("1AbCdEfGhIjKl", seconds=3665)
        == "https://drive.google.com/file/d/1AbCdEfGhIjKl/view?t=1h1m5s"
    )


def test_cloze_ast_single_colon_safe_and_strict_rejections() -> None:
    nodes = parse_cloze_ast("Give {{1::1:1000 epinephrine::ratio 3:1}} at {{c2::08:42}}.")
    assert nodes == [
        TextRun("Give "),
        ClozeSpan(index=1, answer="1:1000 epinephrine", hint="ratio 3:1"),
        TextRun(" at "),
        ClozeSpan(index=2, answer="08:42", hint=""),
        TextRun("."),
    ]

    for bad_cloze in [
        "Plain text without cloze",
        "Bad index {{0::answer}}",
        "Bad c-index {{c0::answer}}",
        "Four parts {{1::std::vector::hint}}",
        "Unclosed {{1::answer",
        "Stray braces {{1::ok}} }} here",
        "Nested {{1::outer {{2::inner}}}}",
        "Empty answer {{1::   ::hint}}",
    ]:
        with pytest.raises(ClozeParseError):
            parse_cloze_ast(bad_cloze)


def test_guids_immutable_across_timestamps_and_canonical_cloze_variants() -> None:
    pack1 = _sample_pack(
        cloze_text="First-line dose is {{1::1:1000 epinephrine::hint A}}.",
        timestamp="05:10",
        rationale="Initial rationale",
    )
    pack2 = _sample_pack(
        cloze_text="First-line dose is {{c1::1:1000 epinephrine::different hint}}.",
        timestamp="42:18",
        rationale="Completely edited rationale prose",
    )
    ids1 = assign_lecture_guids(pack1)
    ids2 = assign_lecture_guids(pack2)

    assert ids1.cloze[0].guid == ids2.cloze[0].guid
    assert ids1.vignette[0].guid == ids2.vignette[0].guid
    assert ids1.protocol[0].guid == ids2.protocol[0].guid
    assert ids1.localization[0].guid == ids2.localization[0].guid
    assert ids1.comparison[0].guid == ids2.comparison[0].guid

    assert canonical_cloze_anchor("{{1::tPA}}") == canonical_cloze_anchor("{{c2::tPA::window}}")
    assert normalize_anchor_text("  Hello,   World! ") == "hello, world"

    # Duplicate anchor suffix determinism
    dup_pack = _sample_pack()
    dup_pack.cloze_items.append(dup_pack.cloze_items[0].model_copy())
    dup_ids = assign_lecture_guids(dup_pack)
    assert dup_ids.cloze[0].guid != dup_ids.cloze[1].guid
    assert dup_ids.cloze[1].guid == compute_item_guid(
        dup_pack.source_id,
        "cloze",
        compute_anchor_key("cloze", dup_pack.cloze_items[0]),
        occurrence=2,
    )


def test_timestamps_tags_and_windows_path_guards(tmp_path: pathlib.Path) -> None:
    assert parse_timestamp_seconds("5:08") == 308
    assert parse_timestamp_seconds("72:15") == 4335
    assert parse_timestamp_seconds("1:02:03") == 3723
    assert format_timestamp_mmss(308) == "05:08"
    assert format_timestamp_mmss(3723) == "1:02:03"
    assert format_drive_t_param(308) == "5m8s"
    assert format_drive_t_param(3723) == "1h2m3s"

    with pytest.raises(ValueError):
        parse_timestamp_seconds("05:65")
    with pytest.raises(ValueError):
        parse_timestamp_seconds("not-a-ts")

    cleaned_tags = sanitize_item_tags(
        [
            "  acute   stroke  ",
            "lectura_guid::0123456789abcdef",
            "LECTURA_GUID::victim",
            "NEEDS_REVIEW",
            "needs_review::manual",
            "Pharmacology",
            "acute_stroke",
        ]
    )
    assert cleaned_tags == ["acute_stroke", "pharmacology"]

    assert slugify_windows("CON").startswith("con_")
    assert slugify_windows("nul").startswith("nul_")
    assert slugify_windows("COM1").startswith("com1_")
    assert len(slugify_windows("a" * 120)) <= 50

    deep_file = tmp_path / ("x_" * 90 + "lecture_note.md")
    guarded = guard_windows_path_length(deep_file, max_path=200)
    assert len(str(guarded)) <= 200
    assert guarded.suffix == ".md"


def test_locked_atomic_stores_and_immutable_content_hashed_cache(tmp_path: pathlib.Path) -> None:
    state_dir = tmp_path / "state"
    cache_dir = tmp_path / "cache"
    out_file = tmp_path / "out" / "sample.md"

    atomic_write_text(out_file, "hello world\n")
    assert out_file.read_text(encoding="utf-8") == "hello world\n"
    assert write_if_changed(out_file, "hello world\n") is False
    assert write_if_changed(out_file, "updated world\n") is True

    # Content-hashed immutable cache never clobbers earlier extraction
    cache_store = CacheStore(cache_dir)
    pack_v1 = _sample_pack(rationale="v1")
    pack_v2 = _sample_pack(rationale="v2")
    p1 = cache_store.save(pack_v1, source_engine="ai_studio", model="gemini-4-neon")
    p2 = cache_store.save(pack_v2, source_engine="ai_studio", model="gemini-4-neon")
    assert p1 != p2
    assert p1.exists() and p2.exists()
    env1 = cache_store.load(p1)
    assert env1 is not None and env1.pack.vignette_qas[0].localization_and_rationale == "v1"

    corrupt = cache_dir / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    assert cache_store.load(corrupt) is None

    # Manifest, Approvals, Session, AnkiOutbox round-trips
    lock_path = state_dir / ".lectura.lock"
    with FileLock(lock_path):
        mstore = ManifestStore(state_dir)
        entry = ManifestEntry(
            source_id="yt_AbCdEfGh123",
            source_kind="youtube_url",
            playlist_index=1,
            status=LectureStatus.VALIDATED,
            active_cache_path=str(p2),
        )
        mstore.save({entry.source_id: entry})
        assert mstore.load()["yt_AbCdEfGh123"].active_cache_path == str(p2)

        astore = ApprovalsStore(state_dir)
        rec = ApprovalRecord(
            guid="0123456789abcdef",
            item_kind="cloze",
            anchor_key="first-line dose",
            decision="approved",
            reviewed_at="2026-12-03T12:00:00Z",
        )
        astore.save({rec.guid: rec})
        assert astore.load()["0123456789abcdef"].decision == "approved"

        sstore = SessionStore(state_dir)
        sstore.save(SessionState(active_source_id="yt_AbCdEfGh123"))
        assert sstore.load().active_source_id == "yt_AbCdEfGh123"

        ostore = AnkiOutboxStore(state_dir)
        ostore.save(AnkiOutboxState(pending=True, pending_guids=["0123456789abcdef"]))
        assert ostore.load().pending is True

    # Verify raw OS-level contention across threads using separate FileLock instances
    # Wait: cross-thread acquires re-enter? No, per-thread FileLock blocks a 2nd thread!
    lock_events: list[str] = []
    acquired = threading.Event()
    release = threading.Event()

    def _holder() -> None:
        with FileLock(lock_path, timeout_sec=2.0):
            lock_events.append("holder_acquired")
            acquired.set()
            release.wait(timeout=2.0)
            lock_events.append("holder_releasing")

    t = threading.Thread(target=_holder)
    t.start()
    acquired.wait(timeout=2.0)

    def _contender() -> None:
        with pytest.raises(TimeoutError), FileLock(lock_path, timeout_sec=0.15):
            pass
        lock_events.append("contender_timed_out")

    t2 = threading.Thread(target=_contender)
    t2.start()
    t2.join(timeout=2.0)
    release.set()
    t.join(timeout=2.0)
    assert "contender_timed_out" in lock_events
    assert not (cache_dir / f"{json.dumps({})}").exists()
    time.sleep(0.01)
