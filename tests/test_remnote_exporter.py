"""Tests for RemNote Markdown exporter and single-pass full-delimiter AST sanitizer."""

from __future__ import annotations

import pathlib

from lectura.cache import CacheStore, ManifestStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.exporters.core import build_export_dataset
from lectura.exporters.remnote import (
    REMNOTE_DELIM_RE,
    export_remnote,
    format_remnote_cloze,
    sanitize_remnote_text,
)
from lectura.schemas import (
    SCHEMA_VERSION,
    LectureStatus,
    LectureStudyPack,
    ManifestEntry,
)


def _make_remnote_pack(
    *,
    source_kind: str = "google_drive_audio",
    source_id: str = "gdrive_1RemAudio0001",
    source_filename: str = "epilepsy_rounds.m4a",
    cloze_text: str = "Dose is {{1::1:1000 epinephrine::CPP == MAP - ICP}}.",
    extra: str = "Note ;;>1. stray >>A) :: == >> :> {{bad}}",
    conf: str = "high",
    topic_bucket: str = "epilepsy_eeg",
    proto_conf: str = "high",
    proto_title: str = "Status Protocol >> Immediate",
) -> LectureStudyPack:
    return LectureStudyPack.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "source_kind": source_kind,
            "source_id": source_id,
            "source_filename": source_filename,
            "title": "RemNote Outline :: Pitfalls == Tests",
            "speaker": "Dr. Park",
            "topic_bucket": topic_bucket,
            "executive_summary": "Overview",
            "needs_visual_review": False,
            "visual_review_reason": "",
            "outline": [{"timestamp": "01:00", "heading": "H1 >> Test", "key_points": []}],
            "clinical_rules_cutoffs_and_trials": [],
            "localization_chains": [
                {
                    "syndrome_or_presentation": "Brown-Sequard :: C6",
                    "affected_structures": "Hemispinal cord == ipsilateral dorsal column",
                    "neuraxis_level": "spinal_cord",
                    "vascular_or_anatomic_correlate": "Trauma >> hemisection",
                    "key_rule_in_out": "Contralateral pain/temp loss <: 2 levels below",
                    "evidence_quote": "Hemisection causes crossed sensory findings",
                    "timestamp": "04:10",
                    "tags": ["cord"],
                    "confidence": "high",
                }
            ],
            "ordered_protocols": [
                {
                    "title": proto_title,
                    "trigger_context": "Seizure > 5m ;; check ABCs",
                    "steps": ["Step 1 :: Airway", "Step 2 == Lorazepam 4 mg IV"],
                    "evidence_quote": "Airway then lorazepam",
                    "timestamp": "06:00",
                    "tags": ["protocol"],
                    "confidence": proto_conf,
                }
            ],
            "comparison_table": [],
            "visual_anchors": [],
            "clinical_pearls_and_pitfalls": [],
            "cloze_items": [
                {
                    "cloze_text": cloze_text,
                    "extra_detail": extra,
                    "evidence_quote": "Quote :: with >> delimiters",
                    "source_modality": "narration",
                    "timestamp": "08:42",
                    "linked_visual_timestamp": "",
                    "tags": ["epilepsy"],
                    "confidence": conf,
                }
            ],
            "vignette_qas": [
                {
                    "stem": "30yo generalized seizure >> 10 min.",
                    "question": "First IV drug :: dosing?",
                    "answer": "Lorazepam == 4 mg IV",
                    "localization_and_rationale": "GABA-A agonist.",
                    "evidence_quote": "First line IV benzodiazepine",
                    "source_modality": "narration",
                    "timestamp": "10:00",
                    "linked_visual_timestamp": "",
                    "tags": ["seizure"],
                    "confidence": "high",
                }
            ],
        }
    )


def test_remnote_single_pass_sanitizer_idempotency_and_cloze_formatting() -> None:
    # Core todo.md acceptance test: single colon preserved, == neutralized inside hint!
    rendered, warnings = format_remnote_cloze(
        "Give {{1::1:1000 epinephrine::CPP == MAP - ICP}} now."
    )
    assert warnings == []
    assert rendered == "Give {{1:1000 epinephrine}}{({CPP = MAP - ICP})} now."

    # Empty hint omits {({})}
    no_hint, _ = format_remnote_cloze("Give {{c1::alteplase}} < 4.5h.")
    assert no_hint == "Give {{alteplase}} < 4.5h."
    assert "{({})}" not in no_hint

    # Warning emitted when >3 blanks or grouped same-number blanks
    multi_rendered, multi_warn = format_remnote_cloze(
        "{{1::a}} {{1::b}} {{2::c}} {{3::d}} {{4::e}}"
    )
    assert "{{a}}" in multi_rendered
    assert len(multi_warn) >= 1

    # Exhaustive delimiter & adversarial recombination idempotency check
    adversarial_inputs = [
        ";;>1. ;<<1. ;;<1. ;>>1. :<<1. :>>1. ::>1. ::<1.",
        ";;>A) ;>>A) ;;<A) ;<<A) :<<A) >>1. <<1. <>1. >-1. ::1. :>1. :<1. :-1. ;>1. ;<1. ;;1. ;-1.",
        ">>A) <<A) <>A) >-A) ::A) :A> :>A) :<A) :-A) ;>A) ;<A) ;;A) ;-A)",
        ">>> <<< >>= <>< ::: ;;; ;;> ;<< ;;< ;>> :<< == === >> << <> >- :: ;; :> :< :- ;> ;< ;-",
        "{{stray}} {({foo})} ::::>>>>===;;>1.>>A)::==>-",
        "Line 1\nLine 2\r\nLine 3",
    ]
    for raw in adversarial_inputs:
        once = sanitize_remnote_text(raw)
        twice = sanitize_remnote_text(once)
        assert once == twice, f"Not idempotent on {raw!r}: {once!r} != {twice!r}"
        assert REMNOTE_DELIM_RE.search(once) is None, f"Residual delimiter in {once!r}"
        assert "\n" not in once and "\r" not in once


def test_remnote_export_protocols_localizations_quarantine_dup_refs_and_ecd(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig.model_validate({"remnote": {"use_extra_card_detail": True}})
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)

    # Lec 1 (quarantined protocol >-1. + clean cloze)
    p1 = _make_remnote_pack(
        source_kind="google_drive_audio",
        source_id="gdrive_1RemAudio0001",
        source_filename="epilepsy_rounds.m4a",
        proto_conf="needs_verify",
        proto_title="Airway First Protocol >> Check",
        topic_bucket="epilepsy_eeg",
    )
    # Lec 2 (duplicate cloze anchor + clean protocol >>1.)
    p2 = _make_remnote_pack(
        source_kind="youtube_url",
        source_id="yt_RemTwo00002",
        source_filename="",
        cloze_text="Dose is {{c1::1:1000 epinephrine::different hint}}.",
        proto_conf="high",
        topic_bucket="epilepsy_eeg",
    )
    # Lec 3 (different topic for --topic filtering)
    p3 = _make_remnote_pack(
        source_kind="youtube_url",
        source_id="yt_RemStroke03",
        source_filename="",
        cloze_text="Stroke drug is {{1::tenecteplase}}.",
        topic_bucket="stroke_vascular",
    )

    c1 = cstore.save(p1, source_engine="gemini_task", model="gemini-4-neon")
    c2 = cstore.save(p2, source_engine="ai_studio", model="gemini-4-neon")
    c3 = cstore.save(p3, source_engine="ai_studio", model="gemini-4-neon")
    ManifestStore(paths.state_dir).save(
        {
            p1.source_id: ManifestEntry(
                source_id=p1.source_id,
                source_kind="google_drive_audio",
                drive_file_id="1RemAudio0001",
                source_filename="epilepsy_rounds.m4a",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(c1),
            ),
            p2.source_id: ManifestEntry(
                source_id=p2.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=RemTwo00002",
                playlist_index=2,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(c2),
            ),
            p3.source_id: ManifestEntry(
                source_id=p3.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=RemStroke03",
                playlist_index=3,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(c3),
            ),
        }
    )

    ds = build_export_dataset(cfg, paths)
    rem_dir = paths.out_dir / "remnote"
    res = export_remnote(ds, cfg, rem_dir)
    assert len(res.files_written) == 2

    epi_md = (rem_dir / "epilepsy_eeg.md").read_text(encoding="utf-8")
    assert ">>1." in epi_md
    assert ">-1." in epi_md  # Quarantined multi-line protocol disabled with >-1.!
    assert ">>>" in epi_md  # Localization multi-line concept
    assert ">> " in epi_md  # Vignette QA
    assert ">- " in epi_md  # Duplicate reference from Lecture 2
    assert "#[[Extra Card Detail]]" in epi_md
    assert "epilepsy_rounds.m4a @ 08:42" in epi_md
    assert "{{1:1000 epinephrine}}{({CPP = MAP - ICP})}" in epi_md
    # Intentional delimiters present ONLY on actual card lines; prose delimiters neutralized!
    assert ";;>1." not in epi_md
    assert ">>A)" not in epi_md
    assert "==" not in epi_md

    # Test --no-remnote-ecd and --per-lecture and --topic
    cfg_no_ecd = LecturaConfig.model_validate(
        {"remnote": {"use_extra_card_detail": False, "per_lecture_files": True}}
    )
    ds_stroke = build_export_dataset(cfg_no_ecd, paths, topic_filter="stroke_vascular")
    per_dir = tmp_path / "rem_per"
    res_per = export_remnote(ds_stroke, cfg_no_ecd, per_dir)
    assert len(res_per.files_written) == 1
    assert "yt_RemStroke03" in res_per.files_written[0].name
    per_text = res_per.files_written[0].read_text(encoding="utf-8")
    assert "#[[Extra Card Detail]]" not in per_text
