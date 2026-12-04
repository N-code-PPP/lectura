"""Tests for shared ExportCore: active_cache_path, Clean-Wins, 4-source links, and conflicts."""

from __future__ import annotations

import json
import pathlib

from lectura.cache import ApprovalsStore, CacheStore, ManifestStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.exporters.core import (
    ClinicalConflict,
    SourceLink,
    build_export_dataset,
    detect_clinical_conflicts,
    format_source_link,
)
from lectura.identity import assign_lecture_guids
from lectura.schemas import (
    SCHEMA_VERSION,
    ApprovalRecord,
    ClozeItem,
    ComparisonRow,
    LectureStatus,
    LectureStudyPack,
    LocalizationChain,
    ManifestEntry,
    OrderedProtocol,
    OutlineSection,
    VignetteQA,
)


def _make_pack(
    *,
    source_kind: str = "youtube_url",
    source_id: str = "yt_LectureOne1",
    source_filename: str = "",
    topic_bucket: str = "stroke_vascular",
    needs_visual_review: bool = False,
    cloze_text: str = "Tenecteplase dose in AIS is {{1::0.25 mg/kg::max 25 mg}}.",
    cloze_conf: str = "high",
    cloze_quote: str = "Tenecteplase 0.25 mg/kg IV bolus",
    clinical_rule: str = "Keep SBP < 185/110 mmHg before IV tenecteplase",
) -> LectureStudyPack:
    return LectureStudyPack.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "source_kind": source_kind,
            "source_id": source_id,
            "source_filename": source_filename,
            "title": f"Lecture {source_id}",
            "speaker": "Dr. Neuro",
            "topic_bucket": topic_bucket,
            "executive_summary": "Key clinical rules.",
            "needs_visual_review": needs_visual_review,
            "visual_review_reason": "Blurry table" if needs_visual_review else "",
            "outline": [OutlineSection(timestamp="01:00", heading="Intro", key_points=["Point 1"])],
            "clinical_rules_cutoffs_and_trials": [clinical_rule] if clinical_rule else [],
            "localization_chains": [
                LocalizationChain(
                    syndrome_or_presentation="Lateral medullary syndrome",
                    affected_structures="Nucleus ambiguus and spinothalamic tract",
                    neuraxis_level="brainstem_medulla",
                    vascular_or_anatomic_correlate="PICA",
                    key_rule_in_out="Horner + dysphagia",
                    evidence_quote="Lateral medulla produces dysphagia and Horner",
                    timestamp="04:00",
                    tags=["brainstem"],
                    confidence="high",
                )
            ],
            "ordered_protocols": [
                OrderedProtocol(
                    title="Acute AIS IVT",
                    trigger_context="Onset < 4.5h",
                    steps=["Check glucose", "Non-contrast CT", "Give tenecteplase 0.25 mg/kg"],
                    evidence_quote="Give tenecteplase 0.25 mg/kg after CT rules out bleed",
                    timestamp="05:00",
                    tags=["stroke"],
                    confidence="high",
                )
            ],
            "comparison_table": [
                ComparisonRow(
                    table_group="Lytics",
                    entity="Tenecteplase",
                    localization_or_mechanism="Fibrin specific",
                    hallmark_features="Single bolus",
                    workup_and_imaging="Head CT",
                    management_and_pitfalls="0.25 mg/kg max 25 mg",
                    evidence_quote="Tenecteplase 0.25 mg/kg max 25 mg",
                    source_modality="slide_text",
                    timestamp="06:00",
                    confidence="high",
                )
            ],
            "visual_anchors": [],
            "clinical_pearls_and_pitfalls": [],
            "cloze_items": [
                ClozeItem(
                    cloze_text=cloze_text,
                    extra_detail="Single bolus",
                    evidence_quote=cloze_quote,
                    source_modality="narration",
                    timestamp="07:05",
                    linked_visual_timestamp="",
                    tags=["stroke"],
                    confidence=cloze_conf,
                )
            ],
            "vignette_qas": [
                VignetteQA(
                    stem="70yo acute aphasia onset 1h ago.",
                    question="First imaging?",
                    answer="Non-contrast head CT",
                    localization_and_rationale="Exclude hemorrhage rapidly.",
                    evidence_quote="Order stat non-contrast CT first",
                    source_modality="narration",
                    timestamp="08:00",
                    linked_visual_timestamp="",
                    tags=["imaging"],
                    confidence="high",
                )
            ],
        }
    )


def test_format_source_link_all_four_kinds(tmp_path: pathlib.Path) -> None:
    yt_entry = ManifestEntry(
        source_id="yt_AbCdEfGh123",
        source_kind="youtube_url",
        canonical_url="https://www.youtube.com/watch?v=AbCdEfGh123",
        playlist_index=1,
    )
    yt_link = format_source_link(yt_entry, "05:08")
    assert isinstance(yt_link, SourceLink)
    assert yt_link.url == "https://www.youtube.com/watch?v=AbCdEfGh123&t=308s"
    assert yt_link.label == "YouTube @ 05:08"

    vid_entry = ManifestEntry(
        source_id="gdrive_1DriveVideoId99",
        source_kind="google_drive_video",
        drive_file_id="1DriveVideoId99",
        source_filename="stroke_cases.mp4",
        playlist_index=2,
    )
    vid_link = format_source_link(vid_entry, "1:02:03")
    assert vid_link.url == "https://drive.google.com/file/d/1DriveVideoId99/view?t=1h2m3s"
    assert vid_link.label == "stroke_cases.mp4 @ 1:02:03"

    aud_entry = ManifestEntry(
        source_id="gdrive_1DriveAudioId88",
        source_kind="google_drive_audio",
        drive_file_id="1DriveAudioId88",
        source_filename="grand_rounds.m4a",
        playlist_index=3,
    )
    aud_link = format_source_link(aud_entry, "09:15")
    assert aud_link.url == "https://drive.google.com/file/d/1DriveAudioId88/view?t=9m15s"
    assert aud_link.label == "grand_rounds.m4a @ 09:15"

    local_entry = ManifestEntry(
        source_id="local_0123456789ab",
        source_kind="local_file",
        local_path=str(tmp_path / "ward_lecture.mp4"),
        source_filename="ward_lecture.mp4",
        playlist_index=4,
    )
    local_link = format_source_link(local_entry, "03:05")
    assert local_link.url == ""
    assert local_link.label == "[Local: ward_lecture.mp4 @ 03:05]"


def test_export_core_active_cache_topic_filter_clean_wins_and_rejections(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)
    mstore = ManifestStore(paths.state_dir)
    astore = ApprovalsStore(paths.state_dir)

    # Lecture 1 (playlist_index=1): quarantined cloze + vignette/protocol/localization/comparison
    p1 = _make_pack(
        source_id="yt_LectureOne1",
        topic_bucket="stroke_vascular",
        cloze_text="Shared anchor is {{1::aspirin 325 mg::initial}}.",
        cloze_conf="needs_verify",
        cloze_quote="Give aspirin 325 mg",
    )
    c1 = cstore.save(p1, source_engine="gemini_task", model="gemini-4-neon")

    # Stray unreferenced cache JSON that MUST NEVER be loaded!
    stray_pack = _make_pack(source_id="yt_StrayGhost1", topic_bucket="stroke_vascular")
    stray_file = paths.cache_dir / "yt_StrayGhost1__1.0__manual_json__00000000.json"
    stray_file.write_text(json.dumps(stray_pack.model_dump()), encoding="utf-8")

    # Lecture 2 (playlist_index=2): same anchor cloze but CLEAN -> Clean-Wins beats Lecture 1!
    p2 = _make_pack(
        source_kind="google_drive_audio",
        source_id="gdrive_1CleanLectTwo",
        source_filename="stroke_audio.m4a",
        topic_bucket="stroke_vascular",
        cloze_text="Shared anchor is {{c1::aspirin 325 mg::clean hint}}.",
        cloze_conf="high",
        cloze_quote="Loaded with aspirin 325 mg",
    )
    c2 = cstore.save(p2, source_engine="ai_studio", model="gemini-4-neon")

    # Lecture 3 (different topic: epilepsy_eeg, quarantined with needs_visual_review=True)
    p3 = _make_pack(
        source_id="yt_Epilepsy003",
        topic_bucket="epilepsy_eeg",
        needs_visual_review=True,
        cloze_text="First-line SE drug is {{1::lorazepam::4 mg IV}}.",
        cloze_conf="needs_verify",
    )
    c3 = cstore.save(p3, source_engine="gemini_task", model="gemini-4-neon")

    mstore.save(
        {
            p2.source_id: ManifestEntry(
                source_id=p2.source_id,
                source_kind="google_drive_audio",
                drive_file_id="1CleanLectTwo",
                source_filename="stroke_audio.m4a",
                playlist_index=2,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(c2),
            ),
            p1.source_id: ManifestEntry(
                source_id=p1.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=LectureOne1",
                playlist_index=1,
                status=LectureStatus.EXPORTED,
                active_cache_path=str(c1),
            ),
            p3.source_id: ManifestEntry(
                source_id=p3.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=Epilepsy003",
                playlist_index=3,
                status=LectureStatus.VALIDATED,
                needs_visual_review=True,
                visual_review_reason="EEG blurred",
                active_cache_path=str(c3),
            ),
        }
    )

    ids1 = assign_lecture_guids(p1)
    ids2 = assign_lecture_guids(p2)
    ids3 = assign_lecture_guids(p3)

    # Reject vignette of Lecture 1 -> drops BOTH Lecture 1 AND matching anchor vignette in Lecture 2
    astore.save(
        {
            ids1.vignette[0].guid: ApprovalRecord(
                guid=ids1.vignette[0].guid,
                item_kind="vignette",
                anchor_key=ids1.vignette[0].anchor_key,
                decision="rejected",
                reviewed_at="2026-12-03T12:00:00Z",
            ),
            ids3.cloze[0].guid: ApprovalRecord(
                guid=ids3.cloze[0].guid,
                item_kind="cloze",
                anchor_key=ids3.cloze[0].anchor_key,
                decision="approved",
                override_text="First-line SE drug is {{1::lorazepam 4 mg IV}}.",
                override_extra="Updated extra",
                reviewed_at="2026-12-03T12:01:00Z",
            ),
        }
    )

    ds_all = build_export_dataset(cfg, paths)
    assert [lec.entry.source_id for lec in ds_all.lectures] == [
        "yt_LectureOne1",
        "gdrive_1CleanLectTwo",
        "yt_Epilepsy003",
    ]
    assert "yt_StrayGhost1" not in {lec.entry.source_id for lec in ds_all.lectures}

    # Exact GUID parity with identity.py / validator.py across all 5 item kinds
    lec1, lec2, lec3 = ds_all.lectures
    assert lec1.protocols[0].guid == ids1.protocol[0].guid
    assert lec1.localizations[0].guid == ids1.localization[0].guid
    assert lec1.comparisons[0].guid == ids1.comparison[0].guid

    # Anchor-level rejection suppressed vignette in BOTH lec1 and lec2!
    assert lec1.vignettes == []
    assert lec2.vignettes == []

    # Clean-Wins: lec2's clean cloze wins; lec1's quarantined matching cloze becomes secondary dup!
    assert lec2.clozes[0].guid == ids2.cloze[0].guid
    assert lec2.clozes[0].is_duplicate is False
    assert ids1.cloze[0].guid in lec2.clozes[0].secondary_guids
    assert len(lec2.clozes[0].secondary_links) == 1
    assert lec1.clozes[0].is_duplicate is True
    assert lec1.clozes[0].duplicate_of_guid == ids2.cloze[0].guid

    # Approval override applied cleanly without mutating GUID or cache
    assert lec3.clozes[0].guid == ids3.cloze[0].guid
    assert lec3.clozes[0].confidence == "high"
    assert lec3.clozes[0].is_approved_override is True
    assert lec3.clozes[0].cloze_text == "First-line SE drug is {{1::lorazepam 4 mg IV}}."
    assert lec3.clozes[0].extra_detail == "Updated extra"
    assert lec3.free_text_gated is True
    assert lec1.free_text_gated is False

    # --topic alias filter ("stroke" -> "stroke_vascular")
    ds_stroke = build_export_dataset(cfg, paths, topic_filter="stroke")
    assert [lec.entry.source_id for lec in ds_stroke.lectures] == [
        "yt_LectureOne1",
        "gdrive_1CleanLectTwo",
    ]


def test_kind_specific_overrides_across_non_cloze_kinds(tmp_path: pathlib.Path) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    pack = _make_pack(source_id="yt_Override001")
    pack.vignette_qas[0].confidence = "needs_verify"
    pack.ordered_protocols[0].confidence = "needs_verify"
    pack.localization_chains[0].confidence = "needs_verify"
    pack.comparison_table[0].confidence = "needs_verify"
    cpath = CacheStore(paths.cache_dir).save(pack, source_engine="ai_studio", model="gemini-4-neon")
    ManifestStore(paths.state_dir).save(
        {
            pack.source_id: ManifestEntry(
                source_id=pack.source_id,
                source_kind="youtube_url",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(cpath),
            )
        }
    )
    ids = assign_lecture_guids(pack)
    ApprovalsStore(paths.state_dir).save(
        {
            ids.vignette[0].guid: ApprovalRecord(
                guid=ids.vignette[0].guid,
                item_kind="vignette",
                anchor_key=ids.vignette[0].anchor_key,
                decision="approved",
                override_text="Immediate CT head",
                override_extra="New rationale",
                reviewed_at="2026-12-03T12:00:00Z",
            ),
            ids.protocol[0].guid: ApprovalRecord(
                guid=ids.protocol[0].guid,
                item_kind="protocol",
                anchor_key=ids.protocol[0].anchor_key,
                decision="approved",
                override_text="Step A; Step B; Step C",
                override_extra="New trigger",
                reviewed_at="2026-12-03T12:00:00Z",
            ),
            ids.localization[0].guid: ApprovalRecord(
                guid=ids.localization[0].guid,
                item_kind="localization",
                anchor_key=ids.localization[0].anchor_key,
                decision="approved",
                override_text="Updated structures",
                override_extra="Updated rule-in",
                reviewed_at="2026-12-03T12:00:00Z",
            ),
            ids.comparison[0].guid: ApprovalRecord(
                guid=ids.comparison[0].guid,
                item_kind="comparison",
                anchor_key=ids.comparison[0].anchor_key,
                decision="approved",
                override_text="Updated pitfalls",
                override_extra="Updated hallmark",
                reviewed_at="2026-12-03T12:00:00Z",
            ),
        }
    )

    ds = build_export_dataset(cfg, paths)
    lec = ds.lectures[0]
    assert lec.vignettes[0].answer == "Immediate CT head"
    assert lec.vignettes[0].localization_and_rationale == "New rationale"
    assert lec.protocols[0].steps == ["Step A", "Step B", "Step C"]
    assert lec.protocols[0].trigger_context == "New trigger"
    assert lec.localizations[0].affected_structures == "Updated structures"
    assert lec.localizations[0].key_rule_in_out == "Updated rule-in"
    assert lec.comparisons[0].management_and_pitfalls == "Updated pitfalls"
    assert lec.comparisons[0].hallmark_features == "Updated hallmark"


def test_clinical_conflict_detector_flags_real_discrepancies_and_ignores_consistent_facts(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)
    mstore = ManifestStore(paths.state_dir)

    # Lecture 1: TNK 0.25 mg/kg, SBP < 185/110 mmHg, alteplase 4.5 hours
    p1 = _make_pack(
        source_id="yt_StrokeConf1",
        topic_bucket="stroke_vascular",
        cloze_text="Tenecteplase AIS dose is {{1::0.25 mg/kg}} IV.",
        clinical_rule="Keep SBP < 185/110 mmHg pre-thrombolysis and alteplase window 4.5 hours",
    )
    # Lecture 2: conflicting TNK 0.4 mg/kg + SBP < 180/105 mmHg, matching 4.5h window
    p2 = _make_pack(
        source_id="yt_StrokeConf2",
        topic_bucket="stroke_vascular",
        cloze_text="TNK optimal dose in AIS is {{1::0.4 mg/kg}} IV bolus.",
        clinical_rule="Target BP < 180/105 mmHg pre-thrombolysis; alteplase window 4.5 hours",
    )
    # Lecture 3: quarantined conflicting TNK 0.1 mg/kg -> MUST be excluded since unapproved!
    p3 = _make_pack(
        source_id="yt_StrokeQuar3",
        topic_bucket="stroke_vascular",
        cloze_text="Unverified tenecteplase dose {{1::0.1 mg/kg}}.",
        cloze_conf="needs_verify",
        clinical_rule="",
    )

    entries: dict[str, ManifestEntry] = {}
    for idx, p in enumerate([p1, p2, p3], start=1):
        cp = cstore.save(p, source_engine="ai_studio", model="gemini-4-neon")
        entries[p.source_id] = ManifestEntry(
            source_id=p.source_id,
            source_kind="youtube_url",
            canonical_url=f"https://www.youtube.com/watch?v={p.source_id[3:]}",
            playlist_index=idx,
            status=LectureStatus.VALIDATED,
            active_cache_path=str(cp),
        )
    mstore.save(entries)

    ds = build_export_dataset(cfg, paths)
    conflicts = ds.conflicts
    assert len(conflicts) >= 2
    assert all(isinstance(c, ClinicalConflict) for c in conflicts)

    entities = {c.entity_key for c in conflicts}
    assert "tenecteplase" in entities
    assert "blood_pressure_target" in entities

    tnk_conflict = next(c for c in conflicts if c.entity_key == "tenecteplase")
    assert {"0.25 mg/kg", "0.4 mg/kg"} <= set(tnk_conflict.distinct_values)
    # Quarantined Lecture 3 MUST NOT appear in conflict citations
    assert "yt_StrokeQuar3" not in {cit.source_id for cit in tnk_conflict.citations}

    # Consistent single-lecture or identical values produce zero conflicts
    ds_single = build_export_dataset(cfg, paths)
    assert detect_clinical_conflicts(ds_single.lectures[:1]) == []
