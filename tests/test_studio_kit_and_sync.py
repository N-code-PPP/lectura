"""Tests for Studio/Task kit generation and debounced Drive sync / repair loop."""

from __future__ import annotations

import json
import pathlib
import shutil
import zipfile
from unittest.mock import patch

import pytest

from lectura.cache import CacheStore, ManifestStore, SessionStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.schemas import SCHEMA_VERSION, LectureStatus, LectureStudyPack, ManifestEntry
from lectura.studio_kit import build_synthesis_prompt, init_studio_kit
from lectura.sync import import_pack_text, sync_workspace

FIXTURES_DIR = pathlib.Path(__file__).resolve().parent / "fixtures"
REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _minimal_pack_dict(
    *,
    source_kind: str = "youtube_url",
    source_id: str = "yt_TaskModeId1",
    source_filename: str = "",
) -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "source_kind": source_kind,
        "source_id": source_id,
        "source_filename": source_filename,
        "title": "Sample Task Lecture",
        "speaker": "Dr. Lee",
        "topic_bucket": "stroke_vascular",
        "executive_summary": "Overview of thrombolysis.",
        "needs_visual_review": False,
        "visual_review_reason": "",
        "outline": [
            {
                "timestamp": "01:10",
                "heading": "Window",
                "key_points": ["4.5h IV thrombolysis"],
            }
        ],
        "clinical_rules_cutoffs_and_trials": ["ECASS III 4.5h"],
        "localization_chains": [],
        "ordered_protocols": [],
        "comparison_table": [],
        "visual_anchors": [],
        "clinical_pearls_and_pitfalls": [],
        "cloze_items": [
            {
                "cloze_text": "IV thrombolysis window is {{1::4.5 hours::ECASS III}}.",
                "extra_detail": "Check hemorrhage on CT",
                "evidence_quote": "Standard window is 4.5 hours from LKW",
                "source_modality": "narration",
                "timestamp": "01:12",
                "linked_visual_timestamp": "",
                "tags": ["stroke"],
                "confidence": "high",
            }
        ],
        "vignette_qas": [],
    }


def test_init_studio_kit_outside_repo_root_and_synthesis_prompt(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    cfg = LecturaConfig.model_validate(
        {"studio": {"output_language": "English", "max_clozes_per_lecture": 28}}
    )
    out_dir = tmp_path / "studio_bundle"
    generated = init_studio_kit(cfg, out_dir)

    expected_names = {
        "lecture-extractor.zip",
        "lecture-transcriber.zip",
        "daily_task_prompt.txt",
        "aistudio_neon_system.md",
        "aistudio_hydrogen_system.md",
        "aistudio_synthesis_system.md",
        "neon_schema_inlined.json",
        "DriveAutomation.gs",
    }
    assert {p.name for p in generated} >= expected_names

    # Extractor zip includes SKILL.md + complete inlined schema.json without const/$defs
    with zipfile.ZipFile(out_dir / "lecture-extractor.zip", "r") as zf:
        names = set(zf.namelist())
        assert "lecture-extractor/SKILL.md" in names
        assert "lecture-extractor/schema.json" in names
        skill_md = zf.read("lecture-extractor/SKILL.md").decode("utf-8")
        assert "google_drive_audio" in skill_md
        assert "comparison_table" in skill_md and "evidence_quote" in skill_md
        assert "28" in skill_md
        embedded_schema = json.loads(zf.read("lecture-extractor/schema.json").decode("utf-8"))
        assert "$defs" not in embedded_schema
        assert "const" not in json.dumps(embedded_schema)

    with zipfile.ZipFile(out_dir / "lecture-transcriber.zip", "r") as zf:
        assert "lecture-transcriber/SKILL.md" in set(zf.namelist())

    gs_bytes = (out_dir / "DriveAutomation.gs").read_bytes()
    assert gs_bytes == (REPO_ROOT / "scripts" / "DriveAutomation.gs").read_bytes()

    synth = build_synthesis_prompt(
        topic_bucket="stroke_vascular",
        cluster_markdown="## Lecture 1\n- TNK 0.25 mg/kg",
    )
    assert "stroke_vascular" in synth
    assert "TNK 0.25 mg/kg" in synth


def test_sync_workspace_queue_csv_debounce_gdoc_symlink_and_winerror32(
    tmp_path: pathlib.Path,
) -> None:
    drive_root = tmp_path / "DriveLectura"
    cfg = LecturaConfig.model_validate({"workspace": {"drive_root": str(drive_root)}})
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)

    paths.inbox_dir.mkdir(parents=True)
    paths.transcripts_dir.mkdir(parents=True)
    # Place queue.csv inside drive_root for automatic Stage-1 ingestion
    shutil.copyfile(FIXTURES_DIR / "sample_queue.csv", drive_root / "queue.csv")

    # Non-recursive guarantee: file inside inbox/nested/ MUST be ignored
    nested_dir = paths.inbox_dir / "nested"
    nested_dir.mkdir()
    (nested_dir / "ignored_pack.txt").write_text(
        json.dumps(_minimal_pack_dict(source_id="yt_NestedSkip1")),
        encoding="utf-8",
    )

    # .gdoc pointers warn cleanly without crashing
    (paths.inbox_dir / "unsynced.gdoc").write_text('{"doc_id": "123"}', encoding="utf-8")
    (paths.transcripts_dir / "tx.gdoc").write_text('{"doc_id": "456"}', encoding="utf-8")

    # Escaping symlink rejected cleanly
    outside_target = tmp_path / "outside_secret.txt"
    outside_target.write_text(
        json.dumps(_minimal_pack_dict(source_id="yt_EscapeSym1")),
        encoding="utf-8",
    )
    escape_link = paths.inbox_dir / "yt_EscapeSym1_pack.txt"
    escape_link.symlink_to(outside_target)

    # Fenced Task Mode pack (unmanifested auto-registration + 2-poll debounce)
    fenced_pack_path = paths.inbox_dir / "yt_TaskModeId1_pack.txt"
    fenced_pack_path.write_text(
        "Here is your extracted JSON:\n```json\n"
        + json.dumps(_minimal_pack_dict(source_id="yt_TaskModeId1"), indent=2)
        + "\n```\n",
        encoding="utf-8",
    )

    # Locked Windows file simulation on a second file
    locked_file = paths.inbox_dir / "yt_LockedFile1_pack.txt"
    locked_file.write_text("{}", encoding="utf-8")

    orig_read_text = pathlib.Path.read_text

    def _clean_read_text(
        self: pathlib.Path, encoding: str | None = None, errors: str | None = None
    ) -> str:
        if self.name == "yt_LockedFile1_pack.txt":
            raise PermissionError(32, "Sharing violation (WinError 32)")
        return orig_read_text(self, encoding=encoding, errors=errors)

    # First poll: immediate=False stages stable candidates without ingesting half-synced files
    with patch.object(pathlib.Path, "read_text", _clean_read_text):
        r1 = sync_workspace(cfg, paths, immediate=False)

    assert len(r1.imported_packs) == 0
    assert fenced_pack_path.exists()
    assert any(".gdoc" in w for w in r1.warnings)
    assert any("symlink" in w.lower() for w in r1.warnings)

    # Second poll: unchanged mtime_ns/size passes stability debounce -> ingests + archives
    # while PermissionError (WinError 32) on locked file warns gracefully without halting sync
    with patch.object(pathlib.Path, "read_text", _clean_read_text):
        r2 = sync_workspace(cfg, paths, immediate=False)

    assert any("locked" in w.lower() or "sharing" in w.lower() for w in r2.warnings)
    assert "yt_TaskModeId1" in r2.imported_packs
    assert not fenced_pack_path.exists()
    assert (paths.processed_dir / "yt_TaskModeId1_pack.txt").is_file()

    manifest = ManifestStore(paths.state_dir).load()
    # queue.csv was auto-ingested alongside the Task Mode pack
    assert "yt_QueueYtId11" in manifest
    assert manifest["yt_TaskModeId1"].status == LectureStatus.VALIDATED
    assert "yt_NestedSkip1" not in manifest
    assert "yt_EscapeSym1" not in manifest


def test_sync_ai_studio_extensionless_stat_cache_and_mismatch_guard(
    tmp_path: pathlib.Path,
) -> None:
    ai_dir = tmp_path / "Google AI Studio"
    ai_dir.mkdir()
    cfg = LecturaConfig.model_validate(
        {
            "workspace": {
                "ai_studio_dir": str(ai_dir),
                "ai_studio_title_prefix": "[Lectura]",
            }
        }
    )
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)

    # Extensionless AI Studio chat matching fixture + valid Drive ID hint
    studio_chat = ai_dir / "[Lectura] gdrive_1DriveStudioVid99"
    shutil.copyfile(FIXTURES_DIR / "sample_aistudio_chat.json", studio_chat)

    # Unrelated chat without [Lectura] prefix (invalid JSON proves it isn't opened!)
    (ai_dir / "Personal Brainstorm").write_text("{not opened", encoding="utf-8")

    # Source ID mismatch chat (attachment says drive id A, model JSON says yt_Different11)
    mismatch_chat = ai_dir / "[Lectura] mismatch_test"
    mismatch_chat.write_text(
        json.dumps(
            {
                "chunkedPrompt": {
                    "chunks": [
                        {
                            "role": "user",
                            "text": "Process",
                            "driveDocument": {"id": "1ExpectedDriveId99"},
                        },
                        {
                            "role": "model",
                            "isThought": False,
                            "text": json.dumps(_minimal_pack_dict(source_id="yt_Different11")),
                        },
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    rep1 = sync_workspace(cfg, paths, immediate=True)
    assert rep1.imported_packs == ["gdrive_1DriveStudioVid99"]
    assert any("mismatch" in w.lower() for w in rep1.warnings)
    # Never delete/move files inside Google AI Studio folder!
    assert studio_chat.exists()

    # Second sync hits mtime_ns:size stat cache without re-importing
    rep2 = sync_workspace(cfg, paths, immediate=True)
    assert rep2.imported_packs == []
    assert SessionStore(paths.state_dir).load().ai_studio_stat_cache


def test_transcript_preserves_validated_and_repair_preserves_cache_safely(
    tmp_path: pathlib.Path,
) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    paths.inbox_dir.mkdir(parents=True)
    paths.transcripts_dir.mkdir(parents=True)

    # Seed valid lecture in VALIDATED state
    pack = LectureStudyPack.model_validate(_minimal_pack_dict(source_id="yt_ValidId1234"))
    c_path = CacheStore(paths.cache_dir).save(
        pack, source_engine="gemini_task", model="gemini-4-neon"
    )
    mstore = ManifestStore(paths.state_dir)
    mstore.save(
        {
            "yt_ValidId1234": ManifestEntry(
                source_id="yt_ValidId1234",
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=ValidId1234",
                playlist_index=1,
                status=LectureStatus.VALIDATED,
                active_engine="gemini_task",
                active_cache_path=str(c_path),
            ),
            "yt_PendingLec1": ManifestEntry(
                source_id="yt_PendingLec1",
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=PendingLec1",
                playlist_index=2,
                status=LectureStatus.PENDING,
            ),
        }
    )

    # Late Hydrogen transcript on VALIDATED must keep VALIDATED; on PENDING becomes TRANSCRIBED
    tx1 = paths.transcripts_dir / "yt_ValidId1234_transcript.md"
    tx1.write_text("# Transcript 1\n[00:10] Intro\n", encoding="utf-8")
    tx2 = paths.transcripts_dir / "yt_PendingLec1_transcript.md"
    tx2.write_text("# Transcript 2\n[00:20] Details\n", encoding="utf-8")

    # Truncated JSON pack in inbox for yt_ValidId1234 MUST NOT overwrite existing cache!
    bad_pack = paths.inbox_dir / "yt_ValidId1234_pack.txt"
    bad_pack.write_text('{"schema_version": "1.0", "source_id": "yt_ValidId1234"', encoding="utf-8")

    rep = sync_workspace(cfg, paths, immediate=True)
    assert len(rep.repair_prompts) == 1

    manifest = mstore.load()
    assert manifest["yt_ValidId1234"].status == LectureStatus.VALIDATED
    assert manifest["yt_ValidId1234"].pending_repair is True
    assert manifest["yt_ValidId1234"].active_cache_path == str(c_path)
    assert manifest["yt_ValidId1234"].transcript_path == str(tx1)
    assert (paths.repair_dir / "yt_ValidId1234_repair.txt").is_file()

    assert manifest["yt_PendingLec1"].status == LectureStatus.TRANSCRIBED
    assert manifest["yt_PendingLec1"].transcript_path == str(tx2)

    # Traversal source_id in raw JSON NEVER escapes repair_dir
    evil_res = import_pack_text(
        cfg,
        paths,
        raw_text=json.dumps(_minimal_pack_dict(source_id="../../evil_escape")),
        origin="clipboard",
    )
    assert evil_res.repair_prompt_path is not None
    assert evil_res.repair_prompt_path.resolve().parent == paths.repair_dir.resolve()
    assert evil_res.repair_prompt_path.name.startswith("invalid_")
