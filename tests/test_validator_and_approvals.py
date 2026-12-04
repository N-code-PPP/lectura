"""Tests for 5-kind clinical grounding linter, tag sanitizer, and per-lecture mobile checklists."""

from __future__ import annotations

import pathlib

import pytest

from lectura.cache import ApprovalsStore, CacheStore, ManifestStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.identity import assign_lecture_guids
from lectura.schemas import (
    SCHEMA_VERSION,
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
from lectura.sync import sync_workspace
from lectura.validator import (
    apply_approval,
    lint_study_pack,
    sync_mobile_checklists,
    validate_and_commit_pack,
)


def _build_pack_with_defects() -> LectureStudyPack:
    return LectureStudyPack(
        schema_version=SCHEMA_VERSION,
        source_kind="google_drive_video",
        source_id="gdrive_1ValVideoId999",
        source_filename="eeg_imaging_lecture.mp4",
        title="Neuroimaging & EEG Cases",
        speaker="Dr. Rivera",
        topic_bucket="",  # inherits entry.section_tag -> alias
        executive_summary="Imaging and seizure triage.",
        needs_visual_review=True,
        visual_review_reason="EEG trace blurry at 12:10",
        outline=[OutlineSection(timestamp="01:00", heading="Intro", key_points=["Case 1"])],
        clinical_rules_cutoffs_and_trials=[],
        localization_chains=[
            LocalizationChain(
                syndrome_or_presentation="Internuclear ophthalmoplegia",
                affected_structures="MLF",
                neuraxis_level="",  # violation -> needs_verify
                vascular_or_anatomic_correlate="Pons",
                key_rule_in_out="Impaired adduction",
                evidence_quote="MLF lesion causes impaired adduction",
                timestamp="04:10",
                tags=["lectura_guid::spoofed_loc"],
                confidence="high",
            )
        ],
        ordered_protocols=[
            OrderedProtocol(
                title="Status Epilepticus",
                trigger_context="Seizure > 5m",
                steps=["Give lorazepam 4 mg IV"],  # <2 steps -> violation
                evidence_quote="Start with IV lorazepam",
                timestamp="06:00",
                tags=["NEEDS_REVIEW"],
                confidence="high",
            )
        ],
        comparison_table=[
            ComparisonRow(
                table_group="Demyelination",
                entity="NMOSD",
                localization_or_mechanism="AQP4 astrocytopathy",
                hallmark_features="LETM + area postrema",
                workup_and_imaging="MRI spine",
                management_and_pitfalls="Avoid fingolimod",
                evidence_quote="",  # violation on ComparisonRow -> needs_verify
                source_modality="narration",
                timestamp="09:00",
                confidence="high",
            )
        ],
        visual_anchors=[],
        clinical_pearls_and_pitfalls=[],
        cloze_items=[
            ClozeItem(
                cloze_text="Broken cloze {{0::bad index}}",  # broken syntax
                extra_detail="",
                evidence_quote="Valid quote",
                source_modality="narration",
                timestamp="02:00",
                linked_visual_timestamp="",
                tags=["lectura_guid::deadbeef", "eeg"],
                confidence="high",
            ),
            ClozeItem(
                cloze_text="Alpha rhythm frequency is {{1::8-13 Hz::normal awake posterior}}.",
                extra_detail="Seen over occipital leads",
                evidence_quote="Normal awake alpha rhythm is 8 to 13 Hz",
                source_modality="eeg_emg",  # auto-quarantined by needs_visual_review=True
                timestamp="12:10",
                linked_visual_timestamp="12:10",
                tags=["eeg"],
                confidence="high",
            ),
            ClozeItem(
                cloze_text="First-line acute rescue med is {{1::lorazepam::IV}}.",
                extra_detail="",
                evidence_quote="Lorazepam is first-line",
                source_modality="narration",
                timestamp="03:00",
                linked_visual_timestamp="",
                tags=["emergency", "needs_review::manual"],
                confidence="high",
            ),
        ],
        vignette_qas=[
            VignetteQA(
                stem="45yo with acute headache and diplopia.",
                question="Next step?",
                answer="",  # incomplete vignette -> violation
                localization_and_rationale="CN III palsy",
                evidence_quote="Order CTA urgently",
                source_modality="narration",
                timestamp="99:00",  # > duration_sec (900s) -> timestamp overflow
                linked_visual_timestamp="",
                tags=[],
                confidence="high",
            )
        ],
    )


def test_lint_all_five_kinds_tag_sanitizer_and_orthogonal_visual_review(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig.model_validate(
        {
            "taxonomy": {"strict": True},
            "studio": {"max_clozes_per_lecture": 2, "max_vignettes_per_lecture": 1},
        }
    )
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)

    # Reject empty packs
    empty_pack = LectureStudyPack(
        schema_version=SCHEMA_VERSION,
        source_kind="youtube_url",
        source_id="yt_EmptyPack11",
        source_filename="",
        title="Empty",
        speaker="",
        topic_bucket="",
        executive_summary="",
        needs_visual_review=False,
        visual_review_reason="",
        outline=[],
        clinical_rules_cutoffs_and_trials=[],
        localization_chains=[],
        ordered_protocols=[],
        comparison_table=[],
        visual_anchors=[],
        clinical_pearls_and_pitfalls=[],
        cloze_items=[],
        vignette_qas=[],
    )
    with pytest.raises(ValueError, match="Empty study pack"):
        lint_study_pack(empty_pack, cfg, section_tag="stroke", duration_sec=600)

    pack = _build_pack_with_defects()
    entry = ManifestEntry(
        source_id=pack.source_id,
        source_kind=pack.source_kind,
        drive_file_id="1ValVideoId999",
        source_filename="eeg_imaging_lecture.mp4",
        playlist_index=1,
        section_tag="stroke",  # alias -> stroke_vascular
        duration_sec=900,
    )
    ManifestStore(paths.state_dir).save({entry.source_id: entry})

    cache_path, warnings = validate_and_commit_pack(
        pack,
        cfg,
        paths,
        entry,
        "ai_studio",
        "gemini-4-neon",
        "origin.json",
    )
    assert cache_path.is_file()

    # Check validated cache envelope + stripped tags + exact 5-kind quarantine
    env = CacheStore(paths.cache_dir).load(cache_path)
    assert env is not None
    vpack = env.pack
    assert vpack.topic_bucket == "stroke_vascular"
    assert vpack.cloze_items[0].tags == ["eeg"]
    assert vpack.cloze_items[2].tags == ["emergency"]
    assert vpack.cloze_items[2].confidence == "high"  # Clean narration stays high!
    assert vpack.cloze_items[1].confidence == "needs_verify"  # Visual modality auto-quarantined!
    assert vpack.cloze_items[0].confidence == "needs_verify"
    assert vpack.localization_chains[0].confidence == "needs_verify"
    assert vpack.ordered_protocols[0].confidence == "needs_verify"
    assert vpack.comparison_table[0].confidence == "needs_verify"
    assert vpack.vignette_qas[0].confidence == "needs_verify"

    # Soft card yield warnings fired without failing validation
    assert any("max_clozes_per_lecture" in w for w in warnings)
    assert any("lectura_guid::" in w or "needs_review" in w for w in warnings)

    # Per-lecture quarantine checklist written with exact GUIDs and safe Drive link
    checklist = paths.review_dir / f"{pack.source_id}_quarantine.md"
    assert checklist.is_file()
    chk_text = checklist.read_text(encoding="utf-8")
    ids = assign_lecture_guids(vpack)
    for kind_list in [
        ids.cloze[:2],
        ids.vignette,
        ids.protocol,
        ids.localization,
        ids.comparison,
    ]:
        for ident in kind_list:
            assert ident.guid in chk_text
    assert ids.cloze[2].guid not in chk_text
    assert "drive.google.com/file/d/1ValVideoId999/view" in chk_text


def test_mobile_checklist_conflict_broken_cloze_guard_and_kind_aware_overrides(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    pack = _build_pack_with_defects()
    entry = ManifestEntry(
        source_id=pack.source_id,
        source_kind=pack.source_kind,
        drive_file_id="1ValVideoId999",
        source_filename="eeg_imaging_lecture.mp4",
        playlist_index=1,
        section_tag="stroke_vascular",
        duration_sec=900,
    )
    mstore = ManifestStore(paths.state_dir)
    mstore.save({entry.source_id: entry})

    cache_path, _ = validate_and_commit_pack(
        pack, cfg, paths, entry, "ai_studio", "gemini-4-neon", "origin.json"
    )
    entry.active_cache_path = str(cache_path)
    entry.status = LectureStatus.VALIDATED
    entry.needs_visual_review = pack.needs_visual_review
    entry.visual_review_reason = pack.visual_review_reason
    mstore.save({entry.source_id: entry})

    env = CacheStore(paths.cache_dir).load(cache_path)
    assert env is not None
    ids = assign_lecture_guids(env.pack)

    broken_cloze_guid = ids.cloze[0].guid
    visual_cloze_guid = ids.cloze[1].guid
    loc_guid = ids.localization[0].guid
    comp_guid = ids.comparison[0].guid

    # CLI override validation: broken cloze requires valid Cloze syntax on approve
    with pytest.raises(ValueError, match="broken_cloze_syntax"):
        apply_approval(cfg, paths, guid=broken_cloze_guid, decision="approved", override_text="")

    with pytest.raises(ValueError):
        apply_approval(
            cfg,
            paths,
            guid=broken_cloze_guid,
            decision="approved",
            override_text="Still invalid {{0::nope}}",
        )

    # Valid Cloze override succeeds and never mutates cache JSON
    raw_cache_before = cache_path.read_text(encoding="utf-8")
    rec_cloze = apply_approval(
        cfg,
        paths,
        guid=broken_cloze_guid,
        decision="approved",
        override_text="Fixed cloze {{1::good index}}.",
    )
    assert rec_cloze.override_text == "Fixed cloze {{1::good index}}."
    assert cache_path.read_text(encoding="utf-8") == raw_cache_before

    # Non-cloze kind allows plain-text override without Cloze AST syntax check
    rec_comp = apply_approval(
        cfg,
        paths,
        guid=comp_guid,
        decision="approved",
        override_text="Verified NMOSD slide table row",
    )
    assert rec_comp.override_text == "Verified NMOSD slide table row"

    # Mobile checklist tests:
    # 1) Conflict copy + primary checklist: double-checked conflict on loc_guid stays pending!
    # 2) Valid [x] APPROVE on visual_cloze_guid graduates cleanly without overwriting CLI overrides!
    # 3) Checking [x] APPROVE on an unfixed broken cloze is refused cleanly
    checklist_path = paths.review_dir / f"{pack.source_id}_quarantine.md"
    txt = checklist_path.read_text(encoding="utf-8")
    txt = txt.replace(f"- [ ] APPROVE {visual_cloze_guid}", f"- [x] APPROVE {visual_cloze_guid}")
    txt = txt.replace(f"- [ ] APPROVE {loc_guid}", f"- [x] APPROVE {loc_guid}")
    checklist_path.write_text(txt, encoding="utf-8")

    conflict_copy = paths.review_dir / f"{pack.source_id}_quarantine.conflict-mobile.md"
    conflict_copy.write_text(f"- [x] REJECT {loc_guid}\n", encoding="utf-8")

    changed, chk_warnings = sync_mobile_checklists(cfg, paths)
    assert changed is True
    assert any("conflict" in w.lower() for w in chk_warnings)

    approvals = ApprovalsStore(paths.state_dir).load()
    assert approvals[visual_cloze_guid].decision == "approved"
    assert approvals[visual_cloze_guid].source == "mobile_checklist"
    assert loc_guid not in approvals
    # CLI override preserved cleanly
    assert approvals[broken_cloze_guid].override_text == "Fixed cloze {{1::good index}}."

    # Verify sync_workspace integration flags broken cloze mobile approval if attempted unfixed
    pack2 = _build_pack_with_defects()
    pack2.source_id = "yt_BrokenMob11"
    pack2.source_kind = "youtube_url"
    pack2.source_filename = ""
    e2 = ManifestEntry(
        source_id=pack2.source_id,
        source_kind="youtube_url",
        canonical_url="https://www.youtube.com/watch?v=BrokenMob11",
        playlist_index=2,
        duration_sec=900,
    )
    m = mstore.load()
    m[e2.source_id] = e2
    mstore.save(m)
    cp2, _ = validate_and_commit_pack(
        pack2, cfg, paths, e2, "gemini_task", "gemini-4-neon", "mob.txt"
    )
    m = mstore.load()
    m[e2.source_id].active_cache_path = str(cp2)
    m[e2.source_id].status = LectureStatus.VALIDATED
    mstore.save(m)
    env2 = CacheStore(paths.cache_dir).load(cp2)
    assert env2 is not None
    broken2_guid = assign_lecture_guids(env2.pack).cloze[0].guid

    chk2 = paths.review_dir / f"{pack2.source_id}_quarantine.md"
    chk2.write_text(
        chk2.read_text(encoding="utf-8").replace(
            f"- [ ] APPROVE {broken2_guid}", f"- [x] APPROVE {broken2_guid}"
        ),
        encoding="utf-8",
    )
    rep = sync_workspace(cfg, paths, immediate=True)
    assert any("broken_cloze_syntax" in w for w in rep.warnings)
    assert broken2_guid not in ApprovalsStore(paths.state_dir).load()
