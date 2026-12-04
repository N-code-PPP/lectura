"""Tests for Obsidian vault mirrors, conflicts report, NotebookLM bundler, and HTML dashboard."""

from __future__ import annotations

import pathlib

import yaml

from lectura.cache import CacheStore, ManifestStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.exporters.core import build_export_dataset
from lectura.exporters.markdown import (
    build_topic_cluster_markdown,
    export_conflicts_report,
    export_html_dashboard,
    export_notebooklm,
    export_obsidian,
    render_dashboard,
)
from lectura.schemas import (
    SCHEMA_VERSION,
    LectureStatus,
    LectureStudyPack,
    ManifestEntry,
)


def _make_md_pack(
    *,
    source_id: str = "yt_MdOne000001",
    source_kind: str = "youtube_url",
    source_filename: str = "",
    title: str = 'Stroke: Acute TPA & TNK #1 "Test"',
    speaker: str = "Dr. O'Neil: Vascular",
    topic_bucket: str = "stroke_vascular",
    needs_visual_review: bool = False,
    visual_review_reason: str = "",
    exec_summary: str = "Clean stroke executive summary.",
    rules: list[str] | None = None,
    pearls: list[str] | None = None,
    cloze_text: str = "Standard dose is {{1::tenecteplase 0.25 mg/kg}} IV.",
    cloze_conf: str = "high",
    comp_conf: str = "high",
    extra_clozes: list[dict[str, object]] | None = None,
) -> LectureStudyPack:
    clozes: list[dict[str, object]] = [
        {
            "cloze_text": cloze_text,
            "extra_detail": "Max 25 mg bolus.",
            "evidence_quote": "Give tenecteplase 0.25 mg/kg bolus.",
            "source_modality": "narration",
            "timestamp": "04:15",
            "linked_visual_timestamp": "",
            "tags": ["stroke", "tnk"],
            "confidence": cloze_conf,
        }
    ]
    if extra_clozes:
        clozes.extend(extra_clozes)

    return LectureStudyPack.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "source_kind": source_kind,
            "source_id": source_id,
            "source_filename": source_filename,
            "title": title,
            "speaker": speaker,
            "topic_bucket": topic_bucket,
            "executive_summary": exec_summary,
            "needs_visual_review": needs_visual_review,
            "visual_review_reason": visual_review_reason,
            "outline": [
                {
                    "timestamp": "00:30",
                    "heading": "Reperfusion Overview",
                    "key_points": ["Time is brain", "Check glucose first"],
                }
            ],
            "clinical_rules_cutoffs_and_trials": (
                rules if rules is not None else ["EXTEND-IA: TNK 0.25 mg/kg"]
            ),
            "localization_chains": [
                {
                    "syndrome_or_presentation": "Left MCA superior division",
                    "affected_structures": "Broca area + face/arm motor cortex",
                    "neuraxis_level": "cerebral_cortex",
                    "vascular_or_anatomic_correlate": "Left M2 superior branch",
                    "key_rule_in_out": "Nonfluent aphasia with spared comprehension",
                    "evidence_quote": "Superior division gives Broca aphasia",
                    "timestamp": "06:00",
                    "tags": ["stroke"],
                    "confidence": "high",
                }
            ],
            "ordered_protocols": [
                {
                    "title": "Code Stroke Triage",
                    "trigger_context": "Last known well < 4.5h",
                    "steps": ["Check fingerstick glucose", "Non-contrast head CT"],
                    "evidence_quote": "First rule out hypoglycemia and bleed",
                    "timestamp": "08:00",
                    "tags": ["protocol"],
                    "confidence": "high",
                }
            ],
            "comparison_table": [
                {
                    "table_group": "Thrombolytics",
                    "entity": "TNK | Tenecteplase",
                    "localization_or_mechanism": "Modified tPA\nfibrin-specific",
                    "hallmark_features": "Single bolus",
                    "workup_and_imaging": "CTA head/neck",
                    "management_and_pitfalls": "Single IV bolus pitfall",
                    "evidence_quote": "Single 5-second bolus",
                    "source_modality": "slide_text",
                    "timestamp": "09:10",
                    "confidence": comp_conf,
                }
            ],
            "visual_anchors": [
                {
                    "timestamp": "09:10",
                    "visual_type": "slide_table",
                    "summary": "Comparison of thrombolytics",
                    "needs_highres_zoom": needs_visual_review,
                }
            ],
            "clinical_pearls_and_pitfalls": (
                pearls if pearls is not None else ["Never delay CT for labs except glucose."]
            ),
            "cloze_items": clozes,
            "vignette_qas": [
                {
                    "stem": "68yo sudden right face weakness at 2h.",
                    "question": "First test to obtain?",
                    "answer": "Non-contrast CT head",
                    "localization_and_rationale": "VIGNETTE_MARKER Exclude hemorrhage first.",
                    "evidence_quote": "NCCT before lysis",
                    "source_modality": "narration",
                    "timestamp": "11:00",
                    "linked_visual_timestamp": "",
                    "tags": ["stroke"],
                    "confidence": "high",
                }
            ],
        }
    )


def test_obsidian_mirrors_frontmatter_pruning_conflicts_and_paths(
    tmp_path: pathlib.Path,
) -> None:
    vault_dir = tmp_path / "ExternalObsidianVault"
    cfg = LecturaConfig.model_validate({"workspace": {"obsidian_vault_dir": str(vault_dir)}})
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)

    p1 = _make_md_pack(
        source_id="yt_MdOne000001",
        title='Stroke: Acute TPA & TNK #1 "Test"',
        cloze_text="Tenecteplase dose is {{1::tenecteplase 0.25 mg/kg}}.",
        comp_conf="needs_verify",
    )
    # Lecture 2 creates clinical conflict on tenecteplase dose AND has unresolved visual review
    p2 = _make_md_pack(
        source_id="yt_MdTwo000002",
        title="Stroke: High Dose Debate <script>alert(1)</script>",
        needs_visual_review=True,
        visual_review_reason="Blurry CTA slide at 09:10",
        exec_summary="UNVERIFIED_GATED_EXEC_SUMMARY",
        rules=["UNVERIFIED_GATED_RULE"],
        pearls=["UNVERIFIED_GATED_PEARL"],
        cloze_text="Alternative dose cites {{1::tenecteplase 0.4 mg/kg}}.",
    )

    c1 = cstore.save(p1, source_engine="ai_studio", model="gemini-4-neon")
    c2 = cstore.save(p2, source_engine="gemini_task", model="gemini-4-neon")

    # Seed transcript & topic synthesis outside vault
    paths.transcripts_dir.mkdir(parents=True, exist_ok=True)
    tx1 = paths.transcripts_dir / "yt_MdOne000001_transcript.md"
    tx1.write_text("# Transcript\n\n[04:15] Give tenecteplase 0.25 mg/kg.\n", encoding="utf-8")

    synth_dir = paths.out_dir / "syntheses"
    synth_dir.mkdir(parents=True, exist_ok=True)
    (synth_dir / "stroke_vascular_master.md").write_text(
        "# Stroke Vascular Master Synthesis\n\nConsolidated pearls.\n",
        encoding="utf-8",
    )

    ManifestStore(paths.state_dir).save(
        {
            p1.source_id: ManifestEntry(
                source_id=p1.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=MdOne000001",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                transcript_path=str(tx1),
                active_cache_path=str(c1),
            ),
            p2.source_id: ManifestEntry(
                source_id=p2.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=MdTwo000002",
                playlist_index=2,
                status=LectureStatus.VALIDATED,
                needs_visual_review=True,
                visual_review_reason="Blurry CTA slide at 09:10",
                active_cache_path=str(c2),
            ),
        }
    )

    # Seed user-owned Obsidian notes + one stale Lectura-managed note
    vault_dir.mkdir(parents=True, exist_ok=True)
    user_root_note = vault_dir / "my_custom_note.md"
    user_root_note.write_text("# My Personal Residency Note\nDo not delete.\n", encoding="utf-8")
    (vault_dir / "stroke_vascular").mkdir(parents=True, exist_ok=True)
    user_topic_note = vault_dir / "stroke_vascular" / "user_case.md"
    user_topic_note.write_text(
        "---\ntags: [personal]\n---\n\nPersonal case summary.\n", encoding="utf-8"
    )
    stale_managed = vault_dir / "stroke_vascular" / "yt_OldStale001_old.md"
    stale_managed.write_text(
        "---\nlectura_managed: true\nsource_id: yt_OldStale001\n---\n\nOld note.\n",
        encoding="utf-8",
    )

    ds = build_export_dataset(cfg, paths)
    res = export_obsidian(ds, cfg, paths, prune_stale=True)

    assert res.mirrored_transcripts == 1
    assert res.mirrored_syntheses == 1
    assert stale_managed in res.pruned_files
    assert not stale_managed.exists()
    assert user_root_note.exists()
    assert user_topic_note.exists()

    # Check mirrored transcript & synthesis inside vault
    mirrored_tx = vault_dir / "_transcripts" / "yt_MdOne000001_transcript.md"
    mirrored_sy = vault_dir / "_synthesis" / "stroke_vascular_master.md"
    assert mirrored_tx.is_file()
    assert mirrored_sy.is_file()

    # Check lecture 1 note content & YAML frontmatter safety
    note1_candidates = list((vault_dir / "stroke_vascular").glob("yt_MdOne000001_*.md"))
    assert len(note1_candidates) == 1
    note1_text = note1_candidates[0].read_text(encoding="utf-8")
    _, fm_raw, body1 = note1_text.split("---\n", 2)
    fm = yaml.safe_load(fm_raw)
    assert fm["lectura_managed"] is True
    assert fm["title"] == 'Stroke: Acute TPA & TNK #1 "Test"'
    assert fm["speaker"] == "Dr. O'Neil: Vascular"
    assert "../_transcripts/yt_MdOne000001_transcript.md" in body1
    assert "../_synthesis/stroke_vascular_master.md" in body1
    assert "TNK \\| Tenecteplase" in body1
    assert "[NEEDS VERIFY]" in body1
    assert "Modified tPA<br>fibrin-specific" in body1

    # Visual-review free text withheld on Lecture 2
    note2_candidates = list((vault_dir / "stroke_vascular").glob("yt_MdTwo000002_*.md"))
    assert len(note2_candidates) == 1
    note2_text = note2_candidates[0].read_text(encoding="utf-8")
    assert "UNVERIFIED_GATED_EXEC_SUMMARY" not in note2_text
    assert "UNVERIFIED_GATED_RULE" not in note2_text
    assert "UNVERIFIED_GATED_PEARL" not in note2_text

    # Index MOC + clinical conflicts report
    index_text = (vault_dir / "_index.md").read_text(encoding="utf-8")
    assert "yt_MdOne000001" in index_text
    assert "Clinical Conflicts" in index_text

    conflicts_path = export_conflicts_report(ds, paths.review_dir)
    assert conflicts_path == paths.review_dir / "conflicts.md"
    conflicts_md = conflicts_path.read_text(encoding="utf-8")
    assert "tenecteplase" in conflicts_md.lower()
    assert "0.25 mg/kg" in conflicts_md
    assert "0.4 mg/kg" in conflicts_md


def test_notebooklm_bundler_safety_splitting_pruning_and_topic_cluster(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig.model_validate(
        {
            "notebooklm": {
                "bundle_word_cap": 10_000,
                "include_qa": False,
                "include_transcripts": False,
            }
        }
    )
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)

    # Create a single large lecture (>10,000 words) with gated free text and a quarantined cloze
    many_clozes = [
        {
            "cloze_text": (
                f"Clinical pearl number {idx} covering cerebrovascular autoregulation, "
                f"penumbra collateral flow, and {{{{1::drug_{idx}}}}} infusion protocol details "
                "with bedside neurologic monitoring criteria across serial exams."
            ),
            "extra_detail": "Extended physiologic mechanism and hemodynamic monitoring guidance.",
            "evidence_quote": (
                "Serial clinical exams confirm hemodynamic and collateral reperfusion stability."
            ),
            "source_modality": "narration",
            "timestamp": "05:00",
            "linked_visual_timestamp": "",
            "tags": ["stroke"],
            "confidence": "high",
        }
        for idx in range(360)
    ]
    many_clozes.append(
        {
            "cloze_text": "Unsafe {{1::UNVERIFIED_CLOZE_ANS}} guess.",
            "extra_detail": "",
            "evidence_quote": "",
            "source_modality": "narration",
            "timestamp": "05:30",
            "linked_visual_timestamp": "",
            "tags": [],
            "confidence": "needs_verify",
        }
    )
    p1 = _make_md_pack(
        source_id="yt_NlmBig00001",
        needs_visual_review=True,
        visual_review_reason="Unreadable MRI slide at 02:00",
        exec_summary="UNVERIFIED_SECRET_SUMMARY",
        rules=["UNVERIFIED_SECRET_RULE"],
        pearls=["UNVERIFIED_SECRET_PEARL"],
        extra_clozes=many_clozes,
    )
    c1 = cstore.save(p1, source_engine="ai_studio", model="gemini-4-neon")

    paths.transcripts_dir.mkdir(parents=True, exist_ok=True)
    tx1 = paths.transcripts_dir / "yt_NlmBig00001_transcript.md"
    tx1.write_text("# Raw Transcript\n\nSECRET_RAW_TRANSCRIPT_MARKER\n", encoding="utf-8")

    ManifestStore(paths.state_dir).save(
        {
            p1.source_id: ManifestEntry(
                source_id=p1.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=NlmBig00001",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                needs_visual_review=True,
                visual_review_reason="Unreadable MRI slide at 02:00",
                transcript_path=str(tx1),
                active_cache_path=str(c1),
            )
        }
    )

    # Plant stale _p99.md part to verify pruning
    paths.notebooklm_dir.mkdir(parents=True, exist_ok=True)
    stale_part = paths.notebooklm_dir / "stroke_vascular_p99.md"
    stale_part.write_text("stale content", encoding="utf-8")

    ds = build_export_dataset(cfg, paths)
    res = export_notebooklm(ds, cfg, paths, prune_stale=True)

    assert stale_part in res.pruned_files
    assert not stale_part.exists()
    assert (paths.notebooklm_dir / "prompts.md").is_file()

    parts = sorted(p for p in res.files_written if p.name.startswith("stroke_vascular_p"))
    assert len(parts) >= 2  # Single >10k-word lecture split cleanly!
    combined = "\n".join(p.read_text(encoding="utf-8") for p in parts)
    for wc in res.word_counts.values():
        assert 0 < wc <= 10_000
    assert "UNVERIFIED_SECRET_SUMMARY" not in combined
    assert "UNVERIFIED_SECRET_RULE" not in combined
    assert "UNVERIFIED_SECRET_PEARL" not in combined
    assert "UNVERIFIED_CLOZE_ANS" not in combined
    assert "SECRET_RAW_TRANSCRIPT_MARKER" not in combined
    assert "VIGNETTE_MARKER" not in combined
    assert "drug_359" in combined  # Nothing dropped across split

    # Now enable include_qa=True and include_transcripts=True
    cfg_full = LecturaConfig.model_validate(
        {
            "notebooklm": {
                "bundle_word_cap": 10_000,
                "include_qa": True,
                "include_transcripts": True,
            }
        }
    )
    res_full = export_notebooklm(ds, cfg_full, paths, prune_stale=True)
    parts_full = sorted(p for p in res_full.files_written if p.name.startswith("stroke_vascular_p"))
    combined_full = "\n".join(p.read_text(encoding="utf-8") for p in parts_full)
    assert "VIGNETTE_MARKER" in combined_full
    assert "SECRET_RAW_TRANSCRIPT_MARKER" in combined_full
    assert "UNVERIFIED_SECRET_SUMMARY" not in combined_full  # Still gated!

    # Topic cluster builder for synth-prompt
    cluster_md = build_topic_cluster_markdown(ds, "stroke_vascular")
    assert "[yt_NlmBig00001 @" in cluster_md
    assert "UNVERIFIED_SECRET_RULE" not in cluster_md
    assert "UNVERIFIED_CLOZE_ANS" not in cluster_md


def test_offline_html_dashboard_self_contained_and_escaped(tmp_path: pathlib.Path) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    cstore = CacheStore(paths.cache_dir)

    p1 = _make_md_pack(
        source_id="yt_DashOne0001",
        title="Stroke <script>alert('xss')</script>",
        cloze_text="Tenecteplase dose {{1::tenecteplase 0.25 mg/kg}}.",
        cloze_conf="needs_verify",
        needs_visual_review=True,
        visual_review_reason="Needs visual zoom",
    )
    p2 = _make_md_pack(
        source_id="yt_DashTwo0002",
        title="Stroke Guidelines Two",
        cloze_text="Tenecteplase alt dose {{1::tenecteplase 0.4 mg/kg}}.",
    )
    c1 = cstore.save(p1, source_engine="ai_studio", model="gemini-4-neon")
    c2 = cstore.save(p2, source_engine="ai_studio", model="gemini-4-neon")

    ManifestStore(paths.state_dir).save(
        {
            p1.source_id: ManifestEntry(
                source_id=p1.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=DashOne0001",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                needs_visual_review=True,
                visual_review_reason="Needs visual zoom",
                active_cache_path=str(c1),
            ),
            p2.source_id: ManifestEntry(
                source_id=p2.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=DashTwo0002",
                playlist_index=2,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(c2),
            ),
        }
    )

    ds = build_export_dataset(cfg, paths)
    manifest = ManifestStore(paths.state_dir).load()
    html_text = render_dashboard(ds, manifest)
    out_html = paths.out_dir / "dashboard.html"
    dash_res = export_html_dashboard(ds, manifest, out_html)

    assert dash_res.html_path == out_html
    assert out_html.is_file()
    assert dash_res.lecture_count == 2
    assert dash_res.quarantine_count >= 1
    assert "<script>alert('xss')</script>" not in html_text
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_text
    assert "<script src=" not in html_text.lower()
    assert "https://fonts." not in html_text.lower()
    assert "http://" not in html_text.lower()
    assert "https://" not in html_text.lower()
    assert "stroke_vascular" in html_text
