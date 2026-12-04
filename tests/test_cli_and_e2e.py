"""Tests for clipboard, doctor diagnostics, unified Typer CLI, and full offline E2E flow."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import urllib.request
from typing import Any

import pytest
from typer.testing import CliRunner

from lectura.cache import AnkiOutboxStore, ManifestStore
from lectura.cli import app
from lectura.clipboard import ClipboardUnavailableError, read_clipboard, write_clipboard
from lectura.config import LecturaConfig, load_config, resolve_workspace_paths
from lectura.doctor import run_doctor
from lectura.schemas import SCHEMA_VERSION, LectureStatus

runner = CliRunner()


def _pack_json(
    *,
    source_kind: str,
    source_id: str,
    source_filename: str = "",
    title: str = "Stroke E2E Lecture",
    topic_bucket: str = "stroke_vascular",
    cloze_text: str = "Give {{1::tenecteplase 0.25 mg/kg}} IV.",
    cloze_conf: str = "high",
    vignette_conf: str = "high",
    vignette_quote: str = "Obtain NCCT immediately",
) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "source_kind": source_kind,
        "source_id": source_id,
        "source_filename": source_filename,
        "title": title,
        "speaker": "Dr. Neural",
        "topic_bucket": topic_bucket,
        "executive_summary": f"Summary for {title}.",
        "needs_visual_review": False,
        "visual_review_reason": "",
        "outline": [{"timestamp": "01:00", "heading": "Core Concept", "key_points": ["Key"]}],
        "clinical_rules_cutoffs_and_trials": ["Door-to-needle < 60 min"],
        "localization_chains": [
            {
                "syndrome_or_presentation": f"Syndrome {source_id}",
                "affected_structures": "MCA stem",
                "neuraxis_level": "cerebral_cortex",
                "vascular_or_anatomic_correlate": "M1 occlusion",
                "key_rule_in_out": "Contralateral weakness",
                "evidence_quote": "M1 occlusion causes contralateral hemiparesis",
                "timestamp": "02:30",
                "tags": ["e2e"],
                "confidence": "high",
            }
        ],
        "ordered_protocols": [
            {
                "title": f"Protocol {source_id}",
                "trigger_context": "Acute deficit",
                "steps": ["Stabilize ABCs", "Check glucose"],
                "evidence_quote": "Check glucose before imaging",
                "timestamp": "03:00",
                "tags": ["protocol"],
                "confidence": "high",
            }
        ],
        "comparison_table": [],
        "visual_anchors": [],
        "clinical_pearls_and_pitfalls": ["Never omit fingerstick glucose."],
        "cloze_items": [
            {
                "cloze_text": cloze_text,
                "extra_detail": "Clinical bolus.",
                "evidence_quote": "Standard bolus dose given intravenously.",
                "source_modality": "narration",
                "timestamp": "04:00",
                "linked_visual_timestamp": "",
                "tags": ["neuro"],
                "confidence": cloze_conf,
            }
        ],
        "vignette_qas": [
            {
                "stem": f"Patient presents ({source_id}).",
                "question": "First imaging?",
                "answer": "Non-contrast head CT",
                "localization_and_rationale": "Exclude ICH rapidly.",
                "evidence_quote": vignette_quote,
                "source_modality": "narration",
                "timestamp": "05:00",
                "linked_visual_timestamp": "",
                "tags": ["imaging"],
                "confidence": vignette_conf,
            }
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


class _MockHttpResp:
    def __init__(self, obj: Any) -> None:
        self._bytes = json.dumps(obj).encode("utf-8")

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self) -> _MockHttpResp:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _install_fake_ankiconnect(
    monkeypatch: pytest.MonkeyPatch, *, version: int = 6, fail: bool = False
) -> list[str]:
    actions: list[str] = []

    def _fake_urlopen(req: urllib.request.Request, timeout: float = 10.0) -> _MockHttpResp:
        _ = timeout
        if fail:
            raise OSError("AnkiConnect offline")
        raw_data = req.data if isinstance(req.data, (bytes, bytearray)) else b"{}"
        body = json.loads(raw_data.decode("utf-8"))
        action = str(body.get("action", ""))
        params = body.get("params") or {}
        actions.append(action)
        if action == "version":
            return _MockHttpResp({"result": version, "error": None})
        if action == "modelFieldNames":
            mname = str(params.get("modelName", ""))
            if mname == "Cloze":
                return _MockHttpResp({"result": ["Text", "Back Extra"], "error": None})
            return _MockHttpResp({"result": ["Front", "Back"], "error": None})
        if action == "findNotes":
            return _MockHttpResp({"result": [], "error": None})
        if action == "addNotes":
            notes = params.get("notes") or []
            return _MockHttpResp({"result": [100 + i for i in range(len(notes))], "error": None})
        if action in {"createDeck", "notesInfo", "cardsInfo", "multi", "sync"}:
            return _MockHttpResp({"result": None, "error": None})
        return _MockHttpResp({"result": None, "error": None})

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    return actions


def test_clipboard_unicode_roundtrip_and_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    store: dict[str, str] = {"val": ""}

    def _fake_which(name: str) -> str | None:
        return f"/usr/bin/{name}" if name in {"xclip"} else None

    def _fake_run(
        cmd: list[str],
        *,
        input: str | None = None,
        text: bool = False,
        encoding: str | None = None,
        capture_output: bool = False,
        check: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        _ = (text, encoding, capture_output, check)
        if "-o" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=store["val"], stderr="")
        store["val"] = input or ""
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("shutil.which", _fake_which)
    monkeypatch.setattr("subprocess.run", _fake_run)

    clinical_text = "Dose 50 μg, ICP ≤ 20, CPP ≥ 60 → treat"
    write_clipboard(clinical_text)
    assert read_clipboard() == clinical_text

    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(ClipboardUnavailableError):
        read_clipboard()


def test_doctor_diagnostics_detects_gdoc_and_ankiconnect(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = LecturaConfig()
    paths = resolve_workspace_paths(cfg, project_root=tmp_path)
    paths.inbox_dir.mkdir(parents=True, exist_ok=True)
    (paths.inbox_dir / "yt_BadDoc12345_pack.gdoc").write_text("{}", encoding="utf-8")

    # Skip AnkiConnect when check_ankiconnect=False
    report_no_anki = run_doctor(cfg, paths, check_ankiconnect=False)
    gdoc_chk = [c for c in report_no_anki.checks if "gdoc" in c.name.lower()]
    assert len(gdoc_chk) == 1
    assert gdoc_chk[0].status == "warn"
    assert not report_no_anki.has_failures

    # Mock bad AnkiConnect version -> fail
    _install_fake_ankiconnect(monkeypatch, version=5, fail=False)
    report_old = run_doctor(cfg, paths, check_ankiconnect=True)
    assert report_old.has_failures

    # Mock healthy AnkiConnect v6 -> no failures
    _install_fake_ankiconnect(monkeypatch, version=6, fail=False)
    report_ok = run_doctor(cfg, paths, check_ankiconnect=True)
    assert not report_ok.has_failures


def test_full_offline_e2e_cli_workflow(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drive_dir = tmp_path / "DriveLectura"
    ai_dir = tmp_path / "AIStudio"
    vault_dir = tmp_path / "ObsidianVault"
    drive_dir.mkdir()
    ai_dir.mkdir()
    vault_dir.mkdir()

    (tmp_path / "lectura.toml").write_text(
        f"""
[workspace]
drive_root = "{drive_dir.as_posix()}"
ai_studio_dir = "{ai_dir.as_posix()}"
obsidian_vault_dir = "{vault_dir.as_posix()}"
auto_export_on_sync = true
""".strip()
        + "\n",
        encoding="utf-8",
    )

    root_arg = ["--root", str(tmp_path)]

    # 1. init-studio
    res_init = runner.invoke(app, [*root_arg, "init-studio"])
    assert res_init.exit_code == 0, res_init.output
    assert (tmp_path / "out" / "studio_kit" / "lecture-extractor.zip").is_file()
    assert (tmp_path / "out" / "studio_kit" / "DriveAutomation.gs").is_file()

    # 2. ingest YouTube + Drive audio via queue.csv + Drive video
    res_ing1 = runner.invoke(
        app,
        [
            *root_arg,
            "ingest",
            "https://www.youtube.com/watch?v=E2eStroke01",
            "--section-tag",
            "stroke",
        ],
    )
    assert res_ing1.exit_code == 0, res_ing1.output

    res_ing2 = runner.invoke(
        app,
        [
            *root_arg,
            "ingest",
            "https://www.youtube.com/watch?v=E2eStroke02",
            "--section-tag",
            "stroke_vascular",
        ],
    )
    assert res_ing2.exit_code == 0, res_ing2.output

    queue_csv = drive_dir / "queue.csv"
    queue_csv.write_text(
        "url,source_kind,source_id,filename,section_tag,duration_sec,status,notes\n"
        "https://drive.google.com/file/d/1E2eAudio0001/view,google_drive_audio,"
        "gdrive_1E2eAudio0001,epilepsy_rounds.m4a,epilepsy_eeg,1800,READY,\n",
        encoding="utf-8",
    )

    # 3. next + grab (including broken JSON repair test, valid pack, and stdin transcript)
    res_next = runner.invoke(app, [*root_arg, "next"])
    assert res_next.exit_code == 0, res_next.output
    assert "yt_E2eStroke01" in res_next.output

    bad_file = tmp_path / "bad.txt"
    bad_file.write_text("{broken json", encoding="utf-8")
    res_bad = runner.invoke(app, [*root_arg, "grab", "--file", str(bad_file)])
    assert res_bad.exit_code != 0
    assert (drive_dir / "review" / "_repair" / "yt_E2eStroke01_repair.txt").is_file()

    pack1_file = tmp_path / "p1.json"
    pack1_file.write_text(
        _pack_json(
            source_kind="youtube_url",
            source_id="yt_E2eStroke01",
            title="Stroke E2E Part 1",
            cloze_text="Standard dose is {{1::tenecteplase 0.25 mg/kg}}.",
            vignette_conf="needs_verify",
            vignette_quote="Obtain NCCT first",
        ),
        encoding="utf-8",
    )
    res_grab1 = runner.invoke(
        app, [*root_arg, "grab", "--file", str(pack1_file), "--engine", "ai_studio"]
    )
    assert res_grab1.exit_code == 0, res_grab1.output

    res_tx1 = runner.invoke(
        app,
        [*root_arg, "grab", "--source-id", "yt_E2eStroke01", "--stdin", "--transcript"],
        input="# E2E Transcript\n\n[04:00] Give tenecteplase 0.25 mg/kg.\n",
    )
    assert res_tx1.exit_code == 0, res_tx1.output

    # 4. Stage extensionless AI Studio file (p2, conflicting TNK 0.4 mg/kg + quarantined
    #    vignette) and inbox .txt pack (p3, Drive audio)
    (ai_dir / "[Lectura] yt_E2eStroke02").write_text(
        json.dumps(
            {
                "chunkedPrompt": {
                    "chunks": [
                        {
                            "role": "model",
                            "text": _pack_json(
                                source_kind="youtube_url",
                                source_id="yt_E2eStroke02",
                                title="Stroke E2E Part 2",
                                cloze_text="Alternative dose is {{1::tenecteplase 0.4 mg/kg}}.",
                                cloze_conf="high",
                                vignette_conf="needs_verify",
                                vignette_quote="Different quote",
                            ),
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    (drive_dir / "inbox").mkdir(parents=True, exist_ok=True)
    (drive_dir / "inbox" / "gdrive_1E2eAudio0001_pack.txt").write_text(
        _pack_json(
            source_kind="google_drive_audio",
            source_id="gdrive_1E2eAudio0001",
            source_filename="epilepsy_rounds.m4a",
            title="Epilepsy Audio Rounds",
            topic_bucket="epilepsy_eeg",
            cloze_text="First-line status seizure drug is {{1::lorazepam 4 mg}} IV.",
            cloze_conf="needs_verify",
        ),
        encoding="utf-8",
    )

    res_sync = runner.invoke(app, [*root_arg, "sync", "--immediate", "--no-export"])
    assert res_sync.exit_code == 0, res_sync.output

    manifest = ManifestStore(tmp_path / "state").load()
    assert manifest["yt_E2eStroke01"].status == LectureStatus.VALIDATED
    assert manifest["yt_E2eStroke02"].status == LectureStatus.VALIDATED
    assert manifest["gdrive_1E2eAudio0001"].status == LectureStatus.VALIDATED
    assert manifest["gdrive_1E2eAudio0001"].duration_sec == 1800

    # 5. Mobile checklist approval + CLI approval
    chk1 = drive_dir / "review" / "yt_E2eStroke01_quarantine.md"
    assert chk1.is_file()
    chk1_text = chk1.read_text(encoding="utf-8")
    chk1_updated = chk1_text.replace("- [ ] APPROVE ", "- [x] APPROVE ", 1)
    chk1.write_text(chk1_updated, encoding="utf-8")

    # Find quarantined cloze GUID in checklist 3 and approve via CLI
    chk3 = drive_dir / "review" / "gdrive_1E2eAudio0001_quarantine.md"
    assert chk3.is_file()
    guid3 = ""
    for line in chk3.read_text(encoding="utf-8").splitlines():
        if line.startswith("- [ ] APPROVE "):
            guid3 = line.removeprefix("- [ ] APPROVE ").strip()
            break
    assert guid3
    res_app = runner.invoke(app, [*root_arg, "approve", guid3, "--approve"])
    assert res_app.exit_code == 0, res_app.output

    # 6. Export with offline AnkiConnect -> queues outbox without breaking all 4 exporters!
    _install_fake_ankiconnect(monkeypatch, fail=True)
    res_exp = runner.invoke(
        app,
        [
            *root_arg,
            "export",
            "--targets",
            "anki,remnote,obsidian,notebooklm",
            "--ankiconnect",
            "--anki-sync",
        ],
    )
    assert res_exp.exit_code == 0, res_exp.output
    assert (tmp_path / "out" / "anki" / "anki_cloze.csv").is_file()
    assert (tmp_path / "out" / "remnote" / "stroke_vascular.md").is_file()
    assert (vault_dir / "_index.md").is_file()
    assert (drive_dir / "review" / "conflicts.md").is_file()
    assert (drive_dir / "notebooklm" / "prompts.md").is_file()

    cfg_loaded = LecturaConfig.model_validate(
        {
            "workspace": {
                "drive_root": str(drive_dir),
                "ai_studio_dir": str(ai_dir),
                "obsidian_vault_dir": str(vault_dir),
            }
        }
    )
    paths_loaded = resolve_workspace_paths(cfg_loaded, project_root=tmp_path)
    outbox = AnkiOutboxStore(paths_loaded.state_dir).load()
    assert outbox.pending is True

    # GUID stability across filtered / negated re-export
    first_csv = (tmp_path / "out" / "anki" / "anki_cloze.csv").read_text(encoding="utf-8")
    res_exp2 = runner.invoke(
        app,
        [
            *root_arg,
            "export",
            "--topic",
            "stroke,epilepsy",
            "--no-remnote-ecd",
            "--no-anki-protocols",
            "--notebooklm-transcripts",
        ],
    )
    assert res_exp2.exit_code == 0, res_exp2.output
    second_csv = (tmp_path / "out" / "anki" / "anki_cloze.csv").read_text(encoding="utf-8")
    assert first_csv == second_csv
    rem_epi = (tmp_path / "out" / "remnote" / "epilepsy_eeg.md").read_text(encoding="utf-8")
    assert "#[[Extra Card Detail]]" not in rem_epi

    # 7. watch --max-ticks 1 with AnkiConnect back online flushes outbox automatically!
    actions = _install_fake_ankiconnect(monkeypatch, fail=False)
    res_watch = runner.invoke(
        app, [*root_arg, "watch", "--max-ticks", "1", "--immediate", "--ankiconnect"]
    )
    assert res_watch.exit_code == 0, res_watch.output
    assert "addNotes" in actions
    assert AnkiOutboxStore(paths_loaded.state_dir).load().pending is False

    # 8. report, doctor, status, synth-prompt, grab-synth
    res_rep = runner.invoke(app, [*root_arg, "report"])
    assert res_rep.exit_code == 0, res_rep.output
    dash_html = (tmp_path / "out" / "dashboard.html").read_text(encoding="utf-8")
    assert "tenecteplase" in dash_html.lower()
    assert "https://" not in dash_html.lower()

    res_doc = runner.invoke(app, [*root_arg, "doctor"])
    assert res_doc.exit_code == 0, res_doc.output

    res_status = runner.invoke(app, [*root_arg, "status"])
    assert res_status.exit_code == 0, res_status.output
    assert "EXPORTED" in res_status.output or "VALIDATED" in res_status.output

    res_synth_prompt = runner.invoke(app, [*root_arg, "synth-prompt", "--topic", "stroke"])
    assert res_synth_prompt.exit_code == 0, res_synth_prompt.output
    assert "[yt_E2eStroke01 @" in res_synth_prompt.output

    res_grab_synth = runner.invoke(
        app,
        [*root_arg, "grab-synth", "--topic", "stroke", "--stdin"],
        input="# Stroke Vascular Synthesis\n\nTNK 0.25 mg/kg verified.\n",
    )
    assert res_grab_synth.exit_code == 0, res_grab_synth.output
    assert (tmp_path / "out" / "syntheses" / "stroke_vascular_master.md").is_file()
    assert (vault_dir / "_synthesis" / "stroke_vascular_master.md").is_file()


def test_clipboard_termux_backend_unicode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    store: dict[str, str] = {"val": ""}
    seen_cmds: list[list[str]] = []

    def _fake_which(name: str) -> str | None:
        if name in {"termux-clipboard-get", "termux-clipboard-set", "xclip"}:
            return f"/data/data/com.termux/files/usr/bin/{name}"
        return None

    def _fake_run(
        cmd: list[str],
        *,
        input: str | None = None,
        text: bool = False,
        encoding: str | None = None,
        capture_output: bool = False,
        check: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        _ = (text, encoding, capture_output, check)
        seen_cmds.append(cmd)
        if cmd[0] == "termux-clipboard-get":
            return subprocess.CompletedProcess(cmd, 0, stdout=store["val"], stderr="")
        if cmd[0] == "termux-clipboard-set":
            store["val"] = input or ""
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected clipboard backend invoked: {cmd}")

    monkeypatch.setattr("shutil.which", _fake_which)
    monkeypatch.setattr("subprocess.run", _fake_run)

    payload = "Alteplase 0.9 mg/kg, ICP ≤ 20, CPP ≥ 60, μg → IV"
    write_clipboard(payload)
    assert read_clipboard() == payload
    assert seen_cmds == [["termux-clipboard-set"], ["termux-clipboard-get"]]


def test_termux_installer_and_sync_export_script(tmp_path: pathlib.Path) -> None:
    project_root = pathlib.Path(__file__).resolve().parents[1]
    exe_venv = pathlib.Path(sys.executable).parent.parent
    venv_dir = exe_venv if (exe_venv / "bin" / "lectura").is_file() else (project_root / ".venv")

    tmp_repo = tmp_path / "lectura_termux"
    tmp_repo.mkdir()
    shutil.copy2(project_root / "pyproject.toml", tmp_repo / "pyproject.toml")
    shutil.copytree(project_root / "scripts", tmp_repo / "scripts")

    tmp_shared = tmp_path / "shared"
    tmp_bin = tmp_path / "bin"
    tmp_shortcuts = tmp_path / "shortcuts"

    env = os.environ.copy()
    env["LECTURA_VENV"] = str(venv_dir)
    env["TERMUX_SHORTCUTS_DIR"] = str(tmp_shortcuts)

    installer = tmp_repo / "scripts" / "install_termux.sh"
    res1 = subprocess.run(
        [
            "bash",
            str(installer),
            "--skip-pkg",
            "--no-pip",
            "--dir",
            str(tmp_repo),
            "--shared",
            str(tmp_shared),
            "--bin-dir",
            str(tmp_bin),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res1.returncode == 0, res1.stderr + res1.stdout

    # Config validates strictly via load_config and shared studio_kit exists
    cfg_path = tmp_repo / "lectura.toml"
    assert cfg_path.is_file()
    cfg = load_config(config_path=cfg_path, project_root=tmp_repo)
    assert cfg.workspace.drive_root == (tmp_shared / "Lectura").as_posix()
    assert (tmp_shared / "Lectura" / "studio_kit" / "lecture-extractor.zip").is_file()
    assert (tmp_shared / "Lectura" / "studio_kit" / "DriveAutomation.gs").is_file()

    # Global wrapper works from any working directory
    wrapper = tmp_bin / "lectura"
    assert wrapper.is_file()
    doc_proc = subprocess.run(
        [str(wrapper), "doctor", "--no-ankiconnect"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert doc_proc.returncode == 0, doc_proc.stderr + doc_proc.stdout

    # Re-running installer preserves existing customized lectura.toml (idempotent)
    cfg_text = cfg_path.read_text(encoding="utf-8") + "\n# user custom comment\n"
    cfg_path.write_text(cfg_text, encoding="utf-8")
    res2 = subprocess.run(
        [
            "bash",
            str(installer),
            "--skip-pkg",
            "--no-pip",
            "--dir",
            str(tmp_repo),
            "--shared",
            str(tmp_shared),
            "--bin-dir",
            str(tmp_bin),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res2.returncode == 0, res2.stderr + res2.stdout
    assert "# user custom comment" in cfg_path.read_text(encoding="utf-8")

    # Stage an inbox pack and run generated 1-tap Termux:Widget shortcut
    inbox_pack = tmp_shared / "Lectura" / "inbox" / "yt_TmxTermux01_pack.txt"
    inbox_pack.write_text(
        _pack_json(
            source_kind="youtube_url",
            source_id="yt_TmxTermux01",
            title="Termux Mobile Test Lecture",
        ),
        encoding="utf-8",
    )
    shortcut = tmp_shortcuts / "Lectura-Sync-Export.sh"
    assert shortcut.is_file()
    sync_proc = subprocess.run(
        ["bash", str(shortcut)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert sync_proc.returncode == 0, sync_proc.stderr + sync_proc.stdout
    assert (tmp_shared / "Lectura" / "exports" / "anki" / "anki_cloze.csv").is_file()
    assert (tmp_shared / "Lectura" / "exports" / "remnote" / "stroke_vascular.md").is_file()
    assert (tmp_shared / "Lectura" / "exports" / "dashboard.html").is_file()
