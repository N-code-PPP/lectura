"""Typed TOML configuration and workspace path resolution for Lectura."""

from __future__ import annotations

import pathlib
import tomllib
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

_DEFAULT_BUCKETS: tuple[str, ...] = (
    "stroke_vascular",
    "epilepsy_eeg",
    "movement_disorders",
    "neuromuscular_emg",
    "neuroimmunology_ms",
    "neuroinfectious",
    "headache_pain",
    "dementia_cognitive",
    "neuro_oncology",
    "neurocritical_care",
    "neuro_ophthalmology",
    "pediatric_neurology",
    "neuroanatomy_localization",
    "general_neurology",
)

_DEFAULT_ALIASES: dict[str, str] = {
    "stroke": "stroke_vascular",
    "ais": "stroke_vascular",
    "seizure": "epilepsy_eeg",
    "epilepsy": "epilepsy_eeg",
    "ms": "neuroimmunology_ms",
    "emg": "neuromuscular_emg",
    "icu": "neurocritical_care",
}

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


class WorkspaceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drive_root: str = ""
    ai_studio_dir: str = ""
    ai_studio_title_prefix: str = "[Lectura]"
    inbox_dir: str = "inbox"
    archive_dir: str = "archive"
    transcripts_dir: str = "transcripts"
    review_dir: str = "review"
    notebooklm_dir: str = "notebooklm"
    obsidian_vault_dir: str = ""
    watch_interval_sec: int = Field(default=30, ge=5)
    auto_export_on_sync: bool = True
    auto_sync_ankiconnect_on_watch: bool = False


class StudioConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_extractor_model: str = "gemini-4-neon"
    default_transcriber_model: str = "gemini-4-hydrogen"
    thinking_level: Literal["low", "medium", "high", "xhigh"] = "high"
    output_language: str = "English"
    max_clozes_per_lecture: int = Field(default=35, ge=1)
    max_vignettes_per_lecture: int = Field(default=12, ge=1)


class TaxonomyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strict: bool = False
    default_buckets: list[str] = Field(default_factory=lambda: list(_DEFAULT_BUCKETS))
    aliases: dict[str, str] = Field(default_factory=lambda: dict(_DEFAULT_ALIASES))


class AnkiConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deck_root: str = "Neurology"
    cloze_notetype: str = "Cloze"
    basic_notetype: str = "Basic"
    include_localization_cards: bool = False
    include_protocol_cards: bool = True
    ankiconnect_url: str = "http://127.0.0.1:8765"
    ankiconnect_auto_sync: bool = False
    ankiconnect_batch_size: int = Field(default=50, ge=1, le=200)

    @field_validator("ankiconnect_url")
    @classmethod
    def _validate_loopback_url(cls, raw: str) -> str:
        url = raw.strip()
        parsed = urlsplit(url)
        if parsed.scheme != "http":
            raise ValueError("ankiconnect_url must use plain http:// on loopback")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("ankiconnect_url must not contain userinfo credentials")
        if parsed.query or parsed.fragment or parsed.path not in ("", "/"):
            raise ValueError("ankiconnect_url must not contain path, query, or fragment")
        # Force port parsing so invalid ports raise ValueError early
        _ = parsed.port
        host = (parsed.hostname or "").lower()
        if host not in _LOOPBACK_HOSTS:
            raise ValueError(
                f"ankiconnect_url host {host!r} rejected; "
                "strictly loopback (127.0.0.1/localhost/::1)"
            )
        return url


class RemNoteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use_extra_card_detail: bool = True
    per_lecture_files: bool = False


class NotebookLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bundle_word_cap: int = Field(default=400_000, ge=10_000, le=500_000)
    include_qa: bool = False
    include_transcripts: bool = False
    mirror_to_google_docs: bool = True


class LecturaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace: WorkspaceConfig = Field(default_factory=WorkspaceConfig)
    studio: StudioConfig = Field(default_factory=StudioConfig)
    taxonomy: TaxonomyConfig = Field(default_factory=TaxonomyConfig)
    anki: AnkiConfig = Field(default_factory=AnkiConfig)
    remnote: RemNoteConfig = Field(default_factory=RemNoteConfig)
    notebooklm: NotebookLMConfig = Field(default_factory=NotebookLMConfig)


@dataclass(frozen=True, slots=True)
class WorkspacePaths:
    root: pathlib.Path
    drive_root: pathlib.Path | None
    ai_studio_dir: pathlib.Path | None
    inbox_dir: pathlib.Path
    archive_dir: pathlib.Path
    processed_dir: pathlib.Path
    converted_docs_dir: pathlib.Path
    transcripts_dir: pathlib.Path
    review_dir: pathlib.Path
    repair_dir: pathlib.Path
    notebooklm_dir: pathlib.Path
    obsidian_vault_dir: pathlib.Path | None
    state_dir: pathlib.Path
    cache_dir: pathlib.Path
    out_dir: pathlib.Path


def _resolve_dir(raw: str, base: pathlib.Path) -> pathlib.Path:
    candidate = pathlib.Path(raw.strip()).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()
    return (base / candidate).resolve()


def resolve_workspace_paths(
    config: LecturaConfig,
    project_root: pathlib.Path | None = None,
) -> WorkspacePaths:
    root = (project_root or pathlib.Path.cwd()).resolve()
    ws = config.workspace

    drive_root = (
        pathlib.Path(ws.drive_root.strip()).expanduser().resolve()
        if ws.drive_root.strip()
        else None
    )
    shared_base = drive_root if drive_root is not None else root

    archive_dir = _resolve_dir(ws.archive_dir, shared_base)
    review_dir = _resolve_dir(ws.review_dir, shared_base)

    ai_studio_dir = (
        pathlib.Path(ws.ai_studio_dir.strip()).expanduser().resolve()
        if ws.ai_studio_dir.strip()
        else None
    )
    obsidian_vault_dir = (
        pathlib.Path(ws.obsidian_vault_dir.strip()).expanduser().resolve()
        if ws.obsidian_vault_dir.strip()
        else None
    )

    return WorkspacePaths(
        root=root,
        drive_root=drive_root,
        ai_studio_dir=ai_studio_dir,
        inbox_dir=_resolve_dir(ws.inbox_dir, shared_base),
        archive_dir=archive_dir,
        processed_dir=archive_dir / "processed",
        converted_docs_dir=archive_dir / "converted_docs",
        transcripts_dir=_resolve_dir(ws.transcripts_dir, shared_base),
        review_dir=review_dir,
        repair_dir=review_dir / "_repair",
        notebooklm_dir=_resolve_dir(ws.notebooklm_dir, shared_base),
        obsidian_vault_dir=obsidian_vault_dir,
        state_dir=root / "state",
        cache_dir=root / "cache",
        out_dir=root / "out",
    )


def load_config(
    config_path: pathlib.Path | None = None,
    project_root: pathlib.Path | None = None,
) -> LecturaConfig:
    root = (project_root or pathlib.Path.cwd()).resolve()
    if config_path is not None:
        if not config_path.is_file():
            raise FileNotFoundError(f"Config file not found: {config_path}")
        raw_text = config_path.read_text(encoding="utf-8")
        return LecturaConfig.model_validate(tomllib.loads(raw_text))

    default_path = root / "lectura.toml"
    if default_path.is_file():
        raw_text = default_path.read_text(encoding="utf-8")
        return LecturaConfig.model_validate(tomllib.loads(raw_text))
    return LecturaConfig()
