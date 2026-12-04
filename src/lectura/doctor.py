"""Offline/loopback environment preflight diagnostics (`lectura doctor`)."""

from __future__ import annotations

import pathlib
import shutil
import urllib.error
from dataclasses import dataclass, field
from typing import Literal

from lectura.cache import AnkiOutboxStore
from lectura.config import LecturaConfig, WorkspacePaths
from lectura.exporters.anki import _invoke_ankiconnect, _normalize_loopback_ankiconnect_url

CheckStatus = Literal["ok", "warn", "fail"]


@dataclass(slots=True)
class DiagnosticCheck:
    name: str
    status: CheckStatus
    detail: str


@dataclass(slots=True)
class DoctorReport:
    checks: list[DiagnosticCheck] = field(default_factory=list)

    @property
    def has_failures(self) -> bool:
        return any(c.status == "fail" for c in self.checks)


def run_doctor(
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    config_path: pathlib.Path | None = None,
    check_ankiconnect: bool = True,
) -> DoctorReport:
    """Run local workspace, Drive, .gdoc, Obsidian, yt-dlp, and AnkiConnect checks."""
    report = DoctorReport()

    # 1. Config & loopback AnkiConnect URL
    cfg_source = str(config_path) if config_path else str(paths.root / "lectura.toml")
    if pathlib.Path(cfg_source).is_file():
        report.checks.append(DiagnosticCheck("Config", "ok", f"Loaded {cfg_source}"))
    else:
        report.checks.append(
            DiagnosticCheck(
                "Config",
                "warn",
                f"No {cfg_source} found; built-in defaults active.",
            )
        )

    # 2. Drive root & AI Studio directories
    if paths.drive_root is None:
        report.checks.append(
            DiagnosticCheck(
                "Drive Workspace",
                "warn",
                "workspace.drive_root not configured; using local workspace subdirs.",
            )
        )
    elif paths.drive_root.is_dir():
        report.checks.append(
            DiagnosticCheck("Drive Workspace", "ok", f"Mounted at {paths.drive_root}")
        )
    else:
        report.checks.append(
            DiagnosticCheck(
                "Drive Workspace",
                "fail",
                f"Configured drive_root missing or offline: {paths.drive_root}",
            )
        )

    if paths.ai_studio_dir is not None:
        if paths.ai_studio_dir.is_dir():
            report.checks.append(
                DiagnosticCheck("AI Studio Dir", "ok", f"Found {paths.ai_studio_dir}")
            )
        else:
            report.checks.append(
                DiagnosticCheck(
                    "AI Studio Dir",
                    "warn",
                    f"Configured ai_studio_dir does not exist yet: {paths.ai_studio_dir}",
                )
            )

    # 3. Stray .gdoc files in inbox/ or transcripts/
    stray_gdocs: list[pathlib.Path] = []
    for folder in (paths.inbox_dir, paths.transcripts_dir):
        if folder.is_dir():
            stray_gdocs.extend(sorted(folder.glob("*.gdoc")))
    if stray_gdocs:
        names = ", ".join(p.name for p in stray_gdocs[:5])
        report.checks.append(
            DiagnosticCheck(
                "Stray .gdoc Pointers",
                "warn",
                f"Found {len(stray_gdocs)} .gdoc file(s) ({names}); "
                "run DriveAutomation.gs convertInboxGoogleDocsToTxt or paste plain text.",
            )
        )
    else:
        report.checks.append(
            DiagnosticCheck("Stray .gdoc Pointers", "ok", "No unconverted .gdoc pointers found.")
        )

    # 4. Obsidian vault path
    if paths.obsidian_vault_dir is None:
        report.checks.append(
            DiagnosticCheck(
                "Obsidian Vault",
                "ok",
                f"Defaulting Obsidian export to {paths.out_dir / 'notes'}",
            )
        )
    elif paths.obsidian_vault_dir.is_dir():
        report.checks.append(
            DiagnosticCheck("Obsidian Vault", "ok", f"Found {paths.obsidian_vault_dir}")
        )
    else:
        report.checks.append(
            DiagnosticCheck(
                "Obsidian Vault",
                "warn",
                f"Obsidian vault dir does not exist yet: {paths.obsidian_vault_dir}",
            )
        )

    # 5. AnkiConnect loopback version + note types
    if not check_ankiconnect:
        report.checks.append(DiagnosticCheck("AnkiConnect", "ok", "Skipped (--no-ankiconnect)."))
    else:
        try:
            endpoint = _normalize_loopback_ankiconnect_url(config.anki.ankiconnect_url)
            ver = _invoke_ankiconnect(endpoint, "version", timeout=3.0)
            if not isinstance(ver, int) or ver < 6:
                report.checks.append(
                    DiagnosticCheck(
                        "AnkiConnect",
                        "fail",
                        f"AnkiConnect v6+ required, got {ver!r} at {endpoint}",
                    )
                )
            else:
                missing_fields: list[str] = []
                for nt in (config.anki.cloze_notetype, config.anki.basic_notetype):
                    fields = _invoke_ankiconnect(
                        endpoint, "modelFieldNames", {"modelName": nt}, timeout=3.0
                    )
                    if not isinstance(fields, list) or len(fields) < 2:
                        missing_fields.append(nt)
                if missing_fields:
                    report.checks.append(
                        DiagnosticCheck(
                            "AnkiConnect",
                            "fail",
                            f"Missing or <2-field note types: {', '.join(missing_fields)}",
                        )
                    )
                else:
                    report.checks.append(
                        DiagnosticCheck(
                            "AnkiConnect",
                            "ok",
                            f"v{ver} ready on {endpoint} "
                            f"({config.anki.cloze_notetype}, {config.anki.basic_notetype})",
                        )
                    )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            report.checks.append(
                DiagnosticCheck(
                    "AnkiConnect",
                    "warn",
                    f"Not reachable ({exc}); CSV export and anki_pending.json outbox still work.",
                )
            )
        except ValueError as exc:
            report.checks.append(DiagnosticCheck("AnkiConnect", "fail", str(exc)))

    # 6. yt-dlp binary check
    yt_dlp = shutil.which("yt-dlp")
    if yt_dlp:
        report.checks.append(DiagnosticCheck("yt-dlp", "ok", f"Available at {yt_dlp}"))
    else:
        report.checks.append(
            DiagnosticCheck(
                "yt-dlp",
                "warn",
                "Not found on PATH (only needed for `ingest --expand-playlists`).",
            )
        )

    # 7. Repair queue & Anki outbox status
    repairs = list(paths.repair_dir.glob("*_repair.txt")) if paths.repair_dir.is_dir() else []
    outbox = AnkiOutboxStore(paths.state_dir).load()
    if repairs or outbox.pending:
        report.checks.append(
            DiagnosticCheck(
                "Queues & Outbox",
                "warn",
                f"{len(repairs)} repair prompt(s), Anki outbox pending={outbox.pending}",
            )
        )
    else:
        report.checks.append(
            DiagnosticCheck("Queues & Outbox", "ok", "Zero pending repairs or Anki outbox items.")
        )

    return report
