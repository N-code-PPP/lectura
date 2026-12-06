"""Cross-language parity tests ensuring Java Android core matches Python src/lectura."""

from __future__ import annotations

import csv
import io
import json
import pathlib
import re
import subprocess
import tempfile

from lectura.cache import CacheStore, ManifestStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.exporters.anki import export_anki_csvs
from lectura.exporters.core import build_export_dataset
from lectura.identity import assign_lecture_guids
from lectura.schemas import SCHEMA_VERSION, LectureStatus, LectureStudyPack, ManifestEntry


def _sample_pack(
    *,
    source_kind: str,
    source_id: str,
    source_filename: str = "",
    cloze_text: str = "Give {{1::tenecteplase 0.25 mg/kg::1:1000 check == 1}}.",
    comp_entity: str = "TNK | Tenecteplase",
) -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "source_kind": source_kind,
        "source_id": source_id,
        "source_filename": source_filename,
        "title": "Parity Check Stroke :: Test == 1",
        "speaker": "Dr. Park",
        "topic_bucket": "stroke_vascular",
        "executive_summary": "Parity executive summary.",
        "needs_visual_review": False,
        "visual_review_reason": "",
        "outline": [{"timestamp": "01:00", "heading": "H1", "key_points": ["p1"]}],
        "clinical_rules_cutoffs_and_trials": [],
        "localization_chains": [
            {
                "syndrome_or_presentation": "Left MCA superior :: Cortical",
                "affected_structures": "Broca area == inferior frontal",
                "neuraxis_level": "cerebral_cortex",
                "vascular_or_anatomic_correlate": "Left M2",
                "key_rule_in_out": "Nonfluent aphasia",
                "evidence_quote": "Superior M2 stroke hits Broca",
                "timestamp": "03:00",
                "tags": ["stroke"],
                "confidence": "high",
            }
        ],
        "ordered_protocols": [
            {
                "title": "Stroke Code >> Immediate",
                "trigger_context": "Last known well < 4.5h",
                "steps": ["Check fingerstick glucose", "Non-contrast head CT"],
                "evidence_quote": "Glucose and NCCT first",
                "timestamp": "04:00",
                "tags": ["protocol"],
                "confidence": "high",
            }
        ],
        "comparison_table": [
            {
                "table_group": "Lytics",
                "entity": comp_entity,
                "localization_or_mechanism": "Fibrin-specific",
                "hallmark_features": "Single bolus",
                "workup_and_imaging": "CTA",
                "management_and_pitfalls": "Avoid hypertension",
                "evidence_quote": "Single bolus IV",
                "source_modality": "narration",
                "timestamp": "05:00",
                "confidence": "high",
            }
        ],
        "visual_anchors": [],
        "clinical_pearls_and_pitfalls": [],
        "cloze_items": [
            {
                "cloze_text": cloze_text,
                "extra_detail": "Keep BP < 185/110",
                "evidence_quote": "Standard stroke bolus",
                "source_modality": "narration",
                "timestamp": "06:30",
                "linked_visual_timestamp": "",
                "tags": ["stroke", "lectura_guid::spoof", "needs_review"],
                "confidence": "high",
            }
        ],
        "vignette_qas": [
            {
                "stem": "65yo sudden aphasia.",
                "question": "Initial scan?",
                "answer": "Non-contrast head CT",
                "localization_and_rationale": "Exclude hemorrhage",
                "evidence_quote": "NCCT before thrombolysis",
                "source_modality": "narration",
                "timestamp": "07:00",
                "linked_visual_timestamp": "",
                "tags": ["stroke"],
                "confidence": "high",
            }
        ],
    }


def test_java_core_unit_tests_and_python_parity(tmp_path: pathlib.Path) -> None:
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    run_tests = repo_root / "android" / "run_tests.sh"

    # 1. Run pure Java unit test suite
    res_unit = subprocess.run(["bash", str(run_tests)], capture_output=True, text=True, check=False)
    assert res_unit.returncode == 0, res_unit.stderr + res_unit.stdout
    assert "CoreParityTests: ALL PASSED" in res_unit.stdout

    # 2. Write two packs with a cross-lecture clinical conflict & run parity dump
    d1 = _sample_pack(
        source_kind="youtube_url",
        source_id="yt_Parity00001",
        cloze_text="Give {{1::tenecteplase 0.25 mg/kg::1:1000 check == 1}}.",
        comp_entity="TNK | Tenecteplase",
    )
    d2 = _sample_pack(
        source_kind="google_drive_audio",
        source_id="gdrive_1ParityAudio01",
        source_filename="stroke_audio.m4a",
        cloze_text="Alternative dose {{1::tenecteplase 0.4 mg/kg}}.",
        comp_entity="tPA | Alteplase",
    )
    f1 = tmp_path / "p1.json"
    f2 = tmp_path / "p2.json"
    f1.write_text(json.dumps(d1), encoding="utf-8")
    f2.write_text(json.dumps(d2), encoding="utf-8")

    res_dump = subprocess.run(
        ["bash", str(run_tests), "--dump-parity", str(f1), str(f2)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_dump.returncode == 0, res_dump.stderr + res_dump.stdout
    java_out = json.loads(res_dump.stdout)

    # 3. Run Python core on exact same packs
    cfg = LecturaConfig.model_validate({"anki": {"include_localization_cards": True}})
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    p1 = LectureStudyPack.model_validate(d1)
    p2 = LectureStudyPack.model_validate(d2)

    py_idx1 = assign_lecture_guids(p1)
    py_idx2 = assign_lecture_guids(p2)

    java_g1 = java_out["guids"][0]
    java_g2 = java_out["guids"][1]
    assert java_g1["cloze"] == [i.guid for i in py_idx1.cloze]
    assert java_g1["vignette"] == [i.guid for i in py_idx1.vignette]
    assert java_g1["protocol"] == [i.guid for i in py_idx1.protocol]
    assert java_g1["localization"] == [i.guid for i in py_idx1.localization]
    assert java_g1["comparison"] == [i.guid for i in py_idx1.comparison]
    assert java_g2["cloze"] == [i.guid for i in py_idx2.cloze]
    assert java_g2["comparison"] == [i.guid for i in py_idx2.comparison]

    cstore = CacheStore(paths.cache_dir)
    c1 = cstore.save(p1, source_engine="ai_studio", model="gemini-4-neon")
    c2 = cstore.save(p2, source_engine="gemini_task", model="gemini-4-neon")
    ManifestStore(paths.state_dir).save(
        {
            p1.source_id: ManifestEntry(
                source_id=p1.source_id,
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=Parity00001",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(c1),
            ),
            p2.source_id: ManifestEntry(
                source_id=p2.source_id,
                source_kind="google_drive_audio",
                drive_file_id="1ParityAudio01",
                source_filename="stroke_audio.m4a",
                canonical_url="https://drive.google.com/file/d/1ParityAudio01/view",
                playlist_index=2,
                status=LectureStatus.VALIDATED,
                active_cache_path=str(c2),
            ),
        }
    )

    py_ds = build_export_dataset(cfg, paths)
    anki_dir = paths.out_dir / "anki"
    export_anki_csvs(py_ds, cfg, anki_dir)

    # 4. Exact GUID + conflict + Anki CSV parity
    assert len(java_out["conflicts"]) == len(py_ds.conflicts) == 1
    assert java_out["conflicts"][0]["entity_key"] == py_ds.conflicts[0].entity_key == "tenecteplase"
    assert java_out["conflicts"][0]["distinct_values"] == py_ds.conflicts[0].distinct_values

    py_cloze_csv = (anki_dir / "anki_cloze.csv").read_text(encoding="utf-8")
    java_cloze_csv = java_out["anki"]["anki_cloze.csv"]
    py_rows = list(csv.reader(io.StringIO(py_cloze_csv)))
    java_rows = list(csv.reader(io.StringIO(java_cloze_csv)))
    assert len(py_rows) == len(java_rows)
    assert py_rows[:6] == java_rows[:6]  # Directives + cloze header match
    assert [r[0] for r in java_rows[6:]] == [r[0] for r in py_rows[6:]]

    # 5. RemNote delimiter safety + expected cloze rendering
    rem_stroke = java_out["remnote"]["stroke_vascular.md"]
    assert "{{tenecteplase 0.25 mg/kg}}{({1:1000 check = 1})}" in rem_stroke
    assert "==" not in rem_stroke


def test_android_ui_static_and_bridge_integrity() -> None:
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    ui_html = (repo_root / "android" / "assets" / "ui" / "index.html").read_text(encoding="utf-8")
    bridge_java = (
        repo_root / "android" / "src" / "com" / "lectura" / "app" / "LecturaBridge.java"
    ).read_text(encoding="utf-8")

    # 1. JS syntax check via Node
    script_match = re.search(r"<script>(.*?)</script>", ui_html, re.DOTALL)
    assert script_match is not None
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(script_match.group(1))
        tmp_js = pathlib.Path(tf.name)
    try:
        node_res = subprocess.run(
            ["node", "--check", str(tmp_js)], capture_output=True, text=True, check=False
        )
        assert node_res.returncode == 0, node_res.stderr + node_res.stdout
    finally:
        tmp_js.unlink(missing_ok=True)

    # 2. Exact 1-to-1 @JavascriptInterface <-> UI AndroidBridge call parity
    exposed = set(re.findall(r"@JavascriptInterface\s+public\s+\S+\s+(\w+)\s*\(", bridge_java))
    called = set(re.findall(r"AndroidBridge\.(\w+)\s*\(", ui_html))
    assert exposed == called, (
        f"missing={sorted(called - exposed)} unused={sorted(exposed - called)}"
    )

    # 3. Security, accessibility, and GUI regression invariants
    assert not re.search(r'onclick="[^"]*\$\{esc\(', ui_html)
    assert "user-scalable=no" not in ui_html
    assert "viewport-fit=cover" in ui_html
    for elem_id in (
        "confirmModal",
        "promptModal",
        "pmMode",
        "pmStart",
        "pmEnd",
        "impMerge",
        "impShift",
        "visualReviewTable",
        "safWarningsBox",
    ):
        assert f'id="{elem_id}"' in ui_html

    for mode_val in ("audio_only", "audio_pdf", "yt_low_res", "hydrogen_tx"):
        assert mode_val in ui_html

    for topic in LecturaConfig().taxonomy.default_buckets:
        assert topic in ui_html, f"Missing subspecialty topic in Android UI: {topic}"
