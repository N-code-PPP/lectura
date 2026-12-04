"""Tests for Lectura configuration loading and flat Schema 1.0 contracts."""

from __future__ import annotations

import pathlib
import tomllib
from typing import Any

import pytest
from pydantic import ValidationError

from lectura.config import LecturaConfig, WorkspacePaths, load_config, resolve_workspace_paths
from lectura.schemas import (
    SCHEMA_VERSION,
    AnkiOutboxState,
    ApprovalRecord,
    CacheEnvelope,
    ClozeItem,
    ComparisonRow,
    ExportedAnkiNote,
    LectureStatus,
    LectureStudyPack,
    LocalizationChain,
    ManifestEntry,
    OrderedProtocol,
    OutlineSection,
    SessionState,
    VignetteQA,
    VisualAnchor,
    inlined_study_pack_json_schema,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _make_sample_pack() -> LectureStudyPack:
    return LectureStudyPack(
        schema_version=SCHEMA_VERSION,
        source_kind="youtube_url",
        source_id="yt_AbCdEfGh123",
        source_filename="",
        title="Acute Ischemic Stroke Management",
        speaker="Dr. Jane Doe",
        topic_bucket="stroke_vascular",
        executive_summary="Rapid neuroimaging guides IV thrombolysis and thrombectomy.",
        needs_visual_review=False,
        visual_review_reason="",
        outline=[
            OutlineSection(
                timestamp="02:15",
                heading="Thrombolysis Window",
                key_points=["Standard 4.5-hour window for IV alteplase or tenecteplase"],
            )
        ],
        clinical_rules_cutoffs_and_trials=["EXTEND: perfusion mismatch up to 9h"],
        localization_chains=[
            LocalizationChain(
                syndrome_or_presentation="Right hemiparesis face > arm > leg",
                affected_structures="Left precentral gyrus",
                neuraxis_level="cerebral_cortex",
                vascular_or_anatomic_correlate="Left MCA superior division",
                key_rule_in_out=(
                    "Cortical gaze deviation toward lesion rules out subcortical lacune"
                ),
                evidence_quote="Face and arm weakness with aphasia points to left MCA cortex",
                timestamp="05:10",
                tags=["stroke"],
                confidence="high",
            )
        ],
        ordered_protocols=[
            OrderedProtocol(
                title="Acute Stroke Code Workflow",
                trigger_context="Suspected AIS < 4.5 hours",
                steps=["Obtain fingerstick glucose", "Perform non-contrast head CT"],
                evidence_quote="First check glucose then rush straight to non-contrast head CT",
                timestamp="08:42",
                tags=["protocol"],
                confidence="high",
            )
        ],
        comparison_table=[
            ComparisonRow(
                table_group="Thrombolytics",
                entity="Tenecteplase",
                localization_or_mechanism="Fibrin-specific plasminogen activator",
                hallmark_features="Single 5-second IV bolus",
                workup_and_imaging="Non-contrast CT excluding hemorrhage",
                management_and_pitfalls="0.25 mg/kg max 25 mg",
                evidence_quote="TNK is dosed at 0.25 mg/kg single bolus up to 25 mg max",
                source_modality="slide_text",
                timestamp="11:20",
                confidence="high",
            )
        ],
        visual_anchors=[
            VisualAnchor(
                timestamp="14:05",
                visual_type="neuroimaging",
                summary="Hyperdense left M1 sign on non-contrast CT",
                needs_highres_zoom=False,
            )
        ],
        clinical_pearls_and_pitfalls=["Never delay non-contrast CT for MRI in <4.5h candidates"],
        cloze_items=[
            ClozeItem(
                cloze_text=(
                    "Maximum single IV bolus dose of tenecteplase in AIS is "
                    "{{1::0.25 mg/kg::max 25 mg}}."
                ),
                extra_detail="Single 5-second bolus per AHA guidelines",
                evidence_quote="TNK dose is 0.25 mg/kg with a 25 mg ceiling",
                source_modality="narration",
                timestamp="11:30",
                linked_visual_timestamp="",
                tags=["pharmacology"],
                confidence="high",
            )
        ],
        vignette_qas=[
            VignetteQA(
                stem="68yo man with sudden right face/arm weakness 90 min ago, glucose 112 mg/dL.",
                question="What is the immediate first imaging step?",
                answer="Non-contrast head CT to exclude intracranial hemorrhage.",
                localization_and_rationale="Left MCA motor strip involvement.",
                evidence_quote="First image is always non-contrast CT to rule out bleed",
                source_modality="narration",
                timestamp="15:00",
                linked_visual_timestamp="",
                tags=["imaging"],
                confidence="high",
            )
        ],
    )


def _walk_dereferenced_schema(
    node: Any,
    defs: dict[str, Any],
    *,
    obj_depth: int = 0,
    forbid_const_and_meta: bool = False,
    seen_refs: tuple[str, ...] = (),
) -> int:
    """Recursively validate flattened Gemini schema invariants; returns max object depth."""
    max_depth = obj_depth
    if isinstance(node, dict):
        forbidden = {"anyOf", "oneOf", "minItems", "maxItems"}
        if forbid_const_and_meta:
            forbidden |= {"$defs", "$ref", "const", "title", "default", "additionalProperties"}
        for key in forbidden:
            assert key not in node, f"Forbidden schema key '{key}' found in node: {node}"

        if "$ref" in node:
            ref = node["$ref"]
            assert isinstance(ref, str) and ref.startswith("#/$defs/")
            ref_name = ref.split("#/$defs/", 1)[1]
            assert ref_name not in seen_refs, f"Cyclic $ref detected: {ref_name}"
            return _walk_dereferenced_schema(
                defs[ref_name],
                defs,
                obj_depth=obj_depth,
                forbid_const_and_meta=forbid_const_and_meta,
                seen_refs=(*seen_refs, ref_name),
            )

        if node.get("type") == "object":
            next_depth = obj_depth + 1
            max_depth = max(max_depth, next_depth)
            props = node.get("properties", {})
            req = set(node.get("required", []))
            assert req == set(props.keys()), (
                f"Required mismatch: req={req} vs props={set(props.keys())}"
            )
            for prop_val in props.values():
                child_depth = _walk_dereferenced_schema(
                    prop_val,
                    defs,
                    obj_depth=next_depth,
                    forbid_const_and_meta=forbid_const_and_meta,
                    seen_refs=seen_refs,
                )
                max_depth = max(max_depth, child_depth)
        elif node.get("type") == "array":
            child_depth = _walk_dereferenced_schema(
                node["items"],
                defs,
                obj_depth=obj_depth,
                forbid_const_and_meta=forbid_const_and_meta,
                seen_refs=seen_refs,
            )
            max_depth = max(max_depth, child_depth)
        else:
            for val in node.values():
                if isinstance(val, (dict, list)):
                    child_depth = _walk_dereferenced_schema(
                        val,
                        defs,
                        obj_depth=obj_depth,
                        forbid_const_and_meta=forbid_const_and_meta,
                        seen_refs=seen_refs,
                    )
                    max_depth = max(max_depth, child_depth)
    elif isinstance(node, list):
        for item in node:
            child_depth = _walk_dereferenced_schema(
                item,
                defs,
                obj_depth=obj_depth,
                forbid_const_and_meta=forbid_const_and_meta,
                seen_refs=seen_refs,
            )
            max_depth = max(max_depth, child_depth)
    return max_depth


def test_load_example_toml_one_to_one() -> None:
    example_path = REPO_ROOT / "lectura.toml.example"
    raw = tomllib.loads(example_path.read_text(encoding="utf-8"))
    cfg = load_config(example_path)

    assert len(raw) == 6
    assert sum(len(v) for v in raw.values()) == 35
    assert cfg.model_dump() == raw
    assert cfg.notebooklm.include_transcripts is False
    assert len(cfg.taxonomy.default_buckets) == 14
    assert cfg.anki.include_protocol_cards is True
    assert cfg.anki.ankiconnect_batch_size == 50


def test_load_config_defaults_and_missing_explicit_path(tmp_path: pathlib.Path) -> None:
    cfg = load_config(None, project_root=tmp_path)
    assert isinstance(cfg, LecturaConfig)
    assert cfg.workspace.watch_interval_sec == 30
    assert cfg.notebooklm.include_transcripts is False

    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "does_not_exist.toml")


def test_config_rejects_unknown_keys_and_invalid_bounds(tmp_path: pathlib.Path) -> None:
    bad_key_toml = tmp_path / "bad.toml"
    bad_key_toml.write_text('[workspace]\nunknown_setting = "oops"\n', encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(bad_key_toml)

    with pytest.raises(ValidationError):
        LecturaConfig(workspace={"watch_interval_sec": 4})  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        LecturaConfig(notebooklm={"bundle_word_cap": 9999})  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        LecturaConfig(notebooklm={"bundle_word_cap": 500001})  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        LecturaConfig(anki={"ankiconnect_batch_size": 0})  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        LecturaConfig(anki={"ankiconnect_batch_size": 201})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "valid_url",
    [
        "http://127.0.0.1:8765",
        "http://localhost:8765",
        "http://[::1]:8765",
        "http://127.0.0.1:9000/",
    ],
)
def test_ankiconnect_url_accepts_loopback(valid_url: str) -> None:
    cfg = LecturaConfig(anki={"ankiconnect_url": valid_url})  # type: ignore[arg-type]
    assert cfg.anki.ankiconnect_url == valid_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://127.0.0.1:8765",
        "http://192.168.1.10:8765",
        "http://0.0.0.0:8765",
        "http://localhost@evil.com:8765",
        "http://127.0.0.1:8765/?x=1",
        "http://127.0.0.1:8765/api",
        "ftp://localhost:8765",
    ],
)
def test_ankiconnect_url_rejects_non_loopback_or_malformed(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        LecturaConfig(anki={"ankiconnect_url": bad_url})  # type: ignore[arg-type]


def test_resolve_workspace_paths_with_and_without_drive_root(tmp_path: pathlib.Path) -> None:
    local_cfg = LecturaConfig()
    local_paths = resolve_workspace_paths(local_cfg, project_root=tmp_path)
    assert isinstance(local_paths, WorkspacePaths)
    assert local_paths.inbox_dir == tmp_path / "inbox"
    assert local_paths.archive_dir == tmp_path / "archive"
    assert local_paths.processed_dir == tmp_path / "archive" / "processed"
    assert local_paths.converted_docs_dir == tmp_path / "archive" / "converted_docs"
    assert local_paths.repair_dir == tmp_path / "review" / "_repair"
    assert local_paths.state_dir == tmp_path / "state"
    assert local_paths.cache_dir == tmp_path / "cache"
    assert local_paths.out_dir == tmp_path / "out"

    drive_root = tmp_path / "DriveLectura"
    drive_cfg = LecturaConfig(workspace={"drive_root": str(drive_root)})  # type: ignore[arg-type]
    drive_paths = resolve_workspace_paths(drive_cfg, project_root=tmp_path)
    assert drive_paths.inbox_dir == drive_root / "inbox"
    assert drive_paths.archive_dir == drive_root / "archive"
    assert drive_paths.notebooklm_dir == drive_root / "notebooklm"
    assert drive_paths.state_dir == tmp_path / "state"


def test_raw_and_inlined_study_pack_json_schemas() -> None:
    raw_schema = LectureStudyPack.model_json_schema()
    raw_defs = raw_schema.get("$defs", {})
    raw_depth = _walk_dereferenced_schema(raw_schema, raw_defs, forbid_const_and_meta=False)
    assert raw_depth <= 2

    inlined = inlined_study_pack_json_schema()
    inlined_depth = _walk_dereferenced_schema(inlined, {}, forbid_const_and_meta=True)
    assert inlined_depth <= 2
    assert len(inlined["required"]) == 19
    assert inlined["properties"]["schema_version"]["type"] == "string"
    assert inlined["properties"]["schema_version"]["enum"] == ["1.0"]
    assert "const" not in inlined["properties"]["schema_version"]
    assert set(inlined["properties"]["source_kind"]["enum"]) == {
        "youtube_url",
        "google_drive_video",
        "google_drive_audio",
        "local_file",
    }
    comp_item = inlined["properties"]["comparison_table"]["items"]
    assert "evidence_quote" in comp_item["required"]
    assert "evidence_quote" in comp_item["properties"]


def test_local_state_models_round_trip() -> None:
    pack = _make_sample_pack()
    pack_roundtrip = LectureStudyPack.model_validate_json(pack.model_dump_json())
    assert pack_roundtrip == pack

    entry = ManifestEntry(
        source_id="gdrive_1AbCdEfGhIjKl",
        source_kind="google_drive_audio",
        drive_file_id="1AbCdEfGhIjKl",
        source_filename="grand_rounds.m4a",
        playlist_index=1,
        status=LectureStatus.VALIDATED,
        needs_visual_review=True,
        visual_review_reason="EEG trace blurry at 12:10",
        pending_repair=False,
    )
    assert entry.status == LectureStatus.VALIDATED
    assert entry.needs_visual_review is True

    approval = ApprovalRecord(
        guid="0123456789abcdef",
        item_kind="cloze",
        anchor_key="max bolus tenecteplase",
        decision="approved",
        quarantine_reasons=["missing_evidence"],
        reviewed_at="2026-12-03T10:00:00Z",
    )
    assert approval.decision == "approved"

    envelope = CacheEnvelope(
        schema_version=SCHEMA_VERSION,
        prompt_version="1.0",
        content_sha256="a" * 64,
        source_engine="ai_studio",
        model="gemini-4-neon",
        imported_at="2026-12-03T10:00:00Z",
        origin_file="[Lectura] yt_AbCdEfGh123",
        pack=pack,
    )
    assert envelope.pack.source_id == "yt_AbCdEfGh123"

    session = SessionState()
    assert session.inbox_stat_candidates == {}

    outbox = AnkiOutboxState(
        pending=True,
        pending_guids=["0123456789abcdef"],
        queued_notes=[
            ExportedAnkiNote(
                guid="0123456789abcdef",
                notetype="Cloze",
                deck="Neurology::stroke_vascular",
                front_or_text="Text",
                back_or_extra="Extra",
                tags=["stroke", "lectura_guid::0123456789abcdef"],
            )
        ],
    )
    assert AnkiOutboxState.model_validate_json(outbox.model_dump_json()) == outbox
