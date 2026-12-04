"""Tests for universal ingestion (YouTube, multi-account Drive, queue.csv, hardened yt-dlp)."""

from __future__ import annotations

import json
import pathlib
import subprocess
from unittest.mock import patch

import pytest

from lectura.cache import ManifestStore
from lectura.config import LecturaConfig, resolve_workspace_paths
from lectura.ingest import ingest_sources
from lectura.schemas import LectureStatus, ManifestEntry

FIXTURES_DIR = pathlib.Path(__file__).resolve().parent / "fixtures"


def test_ingest_markdown_headings_ignores_code_blocks_and_preserves_case(
    tmp_path: pathlib.Path,
) -> None:
    paths = resolve_workspace_paths(LecturaConfig(), project_root=tmp_path)
    result = ingest_sources(paths, input_files=[FIXTURES_DIR / "sample_notes.md"])

    assert len(result.added) == 7
    manifest = ManifestStore(paths.state_dir).load()
    assert "yt_IGNORED1234" not in manifest

    # Case preserved + section_tag inherited from # and ## headings outside fenced code blocks
    assert manifest["yt_AbCdEfGh123"].section_tag == "stroke_vascular"
    assert manifest["yt_AbCdEfGh123"].label == "TNK vs Alteplase Review"
    assert manifest["yt_XyZ987_65-4"].section_tag == "stroke_vascular"
    assert manifest["gdrive_1DriveStrokeVideoId99"].source_kind == "google_drive_video"
    assert manifest["gdrive_1DriveStrokeVideoId99"].section_tag == "stroke_vascular"

    assert manifest["yt_LiveId12345"].section_tag == "epilepsy_eeg"
    assert manifest["yt_Short_12345"].section_tag == "epilepsy_eeg"
    assert manifest["yt_EmbedId9999"].section_tag == "epilepsy_eeg"
    # Watch URL with &list= treated as single video by default
    assert manifest["yt_SingleVid11"].section_tag == "epilepsy_eeg"

    indices = [e.playlist_index for e in manifest.values()]
    assert indices == sorted(indices)
    assert len(set(indices)) == 7


def test_ingest_queue_csv_captures_audio_duration_and_skips_unsupported(
    tmp_path: pathlib.Path,
) -> None:
    paths = resolve_workspace_paths(LecturaConfig(), project_root=tmp_path)
    result = ingest_sources(paths, input_files=[FIXTURES_DIR / "sample_queue.csv"])

    assert len(result.added) == 3
    assert result.skipped >= 1
    assert any("UNSUPPORTED_FORMAT" in w for w in result.warnings)

    manifest = ManifestStore(paths.state_dir).load()
    assert "gdrive_1BadMkvFileId99" not in manifest

    yt_entry = manifest["yt_QueueYtId11"]
    assert yt_entry.duration_sec == 1800
    assert yt_entry.section_tag == "stroke_vascular"

    vid_entry = manifest["gdrive_1DriveLongVideoId"]
    assert vid_entry.source_kind == "google_drive_video"
    assert vid_entry.source_filename == "vascular_rounds.mp4"
    assert vid_entry.duration_sec == 4200

    aud_entry = manifest["gdrive_1DriveAudioLecId"]
    assert aud_entry.source_kind == "google_drive_audio"
    assert aud_entry.source_filename == "grand_rounds_audio.m4a"
    assert aud_entry.duration_sec == 5400


def test_ingest_positional_stdin_local_and_idempotent_preservation(
    tmp_path: pathlib.Path,
) -> None:
    paths = resolve_workspace_paths(LecturaConfig(), project_root=tmp_path)

    # Seed pre-validated entry to guarantee status is never downgraded
    mstore = ManifestStore(paths.state_dir)
    mstore.save(
        {
            "yt_AbCdEfGh123": ManifestEntry(
                source_id="yt_AbCdEfGh123",
                source_kind="youtube_url",
                canonical_url="https://www.youtube.com/watch?v=AbCdEfGh123",
                playlist_index=5,
                status=LectureStatus.VALIDATED,
            )
        }
    )

    local_audio = tmp_path / "ward_teaching.mp3"
    local_audio.write_bytes(b"fake audio bytes 12345")

    txt_file = tmp_path / "extra.txt"
    txt_file.write_text("https://drive.google.com/open?id=1OpenTxtFileId99\n", encoding="utf-8")

    result = ingest_sources(
        paths,
        input_files=[txt_file],
        positional=[
            "https://www.youtube.com/watch?v=AbCdEfGh123",
            "https://drive.google.com/file/d/1NewDriveId1234/view",
        ],
        stdin_text="https://youtu.be/StdinVid123\n",
        local_files=[local_audio],
        section_tag="Movement Disorders",
    )

    manifest = mstore.load()
    # Pre-validated entry keeps playlist_index=5 and VALIDATED status
    assert manifest["yt_AbCdEfGh123"].playlist_index == 5
    assert manifest["yt_AbCdEfGh123"].status == LectureStatus.VALIDATED

    new_entries = [
        manifest["gdrive_1OpenTxtFileId99"],
        manifest["gdrive_1NewDriveId1234"],
        manifest["yt_StdinVid123"],
    ]
    for e in new_entries:
        assert e.section_tag == "movement_disorders"
        assert e.playlist_index > 5

    local_entries = [e for e in manifest.values() if e.source_kind == "local_file"]
    assert len(local_entries) == 1
    assert local_entries[0].source_id.startswith("local_")
    assert local_entries[0].source_filename == "ward_teaching.mp3"
    assert len(result.added) == 4


def test_expand_playlists_hardened_yt_dlp_and_missing_binary(tmp_path: pathlib.Path) -> None:
    paths = resolve_workspace_paths(LecturaConfig(), project_root=tmp_path)

    fake_payload = json.dumps(
        {
            "entries": [
                {"id": "PlVid000001", "title": "Lecture One", "duration": 1200},
                {"id": "PlVid000002", "title": "Lecture Two", "duration": 2400},
            ]
        }
    )

    calls: list[tuple[list[str], dict[str, object]]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout=fake_payload, stderr="")

    with patch("lectura.ingest.subprocess.run", side_effect=_fake_run):
        res = ingest_sources(
            paths,
            positional=[
                "https://www.youtube.com/playlist?list=PL_Neuro123&si=shareTokenXYZ",
                "https://www.youtube.com/watch?v=OnlySingle1&list=PL_IgnoredWatch",
            ],
            expand_playlists=True,
            expand_watch_playlists=False,
        )

    assert len(calls) == 1
    cmd, kwargs = calls[0]
    assert kwargs["shell"] is False
    assert kwargs["timeout"] == 60
    assert "--" in cmd
    assert cmd[-1] == "https://www.youtube.com/playlist?list=PL_Neuro123"
    assert len(res.added) == 3

    manifest = ManifestStore(paths.state_dir).load()
    assert manifest["yt_PlVid000001"].duration_sec == 1200
    assert manifest["yt_PlVid000001"].label == "Lecture One"
    assert "yt_OnlySingle1" in manifest

    # Reject non-YouTube host and flag injection
    with pytest.raises(ValueError):
        ingest_sources(
            paths,
            positional=["https://evil.example.com/playlist?list=PL_Bad"],
            expand_playlists=True,
        )
    with pytest.raises(ValueError):
        ingest_sources(
            paths,
            positional=["https://www.youtube.com/playlist?list=--exec=calc"],
            expand_playlists=True,
        )

    # Graceful warning when yt-dlp binary is missing
    with patch("lectura.ingest.subprocess.run", side_effect=FileNotFoundError("yt-dlp")):
        missing_res = ingest_sources(
            paths,
            positional=["https://www.youtube.com/playlist?list=PL_MissingBin"],
            expand_playlists=True,
        )
    assert any("yt-dlp" in w for w in missing_res.warnings)


def test_expand_watch_playlists_opt_in(tmp_path: pathlib.Path) -> None:
    paths = resolve_workspace_paths(LecturaConfig(), project_root=tmp_path)
    fake_payload = json.dumps({"entries": [{"id": "WatchPlVid1", "title": "Watch Entry"}]})

    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=fake_payload, stderr="")

    with patch("lectura.ingest.subprocess.run", side_effect=_fake_run):
        res = ingest_sources(
            paths,
            positional=["https://www.youtube.com/watch?v=OnlySingle1&list=PL_WatchOk"],
            expand_playlists=True,
            expand_watch_playlists=True,
        )

    assert len(calls) == 1
    assert calls[0][-1] == "https://www.youtube.com/playlist?list=PL_WatchOk"
    assert len(res.added) == 1
    assert ManifestStore(paths.state_dir).load()["yt_WatchPlVid1"].label == "Watch Entry"


def test_ingest_legacy_8_column_csv_infers_audio_by_extension(tmp_path: pathlib.Path) -> None:
    paths = resolve_workspace_paths(LecturaConfig(), project_root=tmp_path)
    legacy_csv = tmp_path / "legacy_queue.csv"
    legacy_csv.write_text(
        "\n".join(
            [
                "url,source_kind,source_id,filename,section_tag,status,recommended_engine,notes",
                (
                    "https://drive.google.com/file/d/1LegacyAudioId99/view,,"
                    "gdrive_1LegacyAudioId99,grand_rounds.m4a,stroke_vascular,"
                    "PENDING,gemini_task,Legacy sheet"
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    res = ingest_sources(paths, input_files=[legacy_csv])
    assert len(res.added) == 1
    entry = ManifestStore(paths.state_dir).load()["gdrive_1LegacyAudioId99"]
    assert entry.source_kind == "google_drive_audio"
    assert entry.duration_sec is None
    assert entry.source_filename == "grand_rounds.m4a"
