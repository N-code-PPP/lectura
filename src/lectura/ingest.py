"""Universal offline ingestor for YouTube, Drive media, queue.csv, Markdown, and playlists."""

from __future__ import annotations

import csv
import datetime as dt
import json
import pathlib
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from lectura.cache import FileLock, ManifestStore
from lectura.config import WorkspacePaths
from lectura.identity import (
    canonical_drive_url,
    canonical_youtube_url,
    extract_drive_file_id,
    extract_youtube_id,
    make_drive_source_id,
    make_local_source_id,
    make_youtube_source_id,
    normalize_topic_bucket,
    validate_source_id,
)
from lectura.schemas import LectureStatus, ManifestEntry, SourceKind

_HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BARE_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
_PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{1,127}$")
_PLAYLIST_HOSTS: frozenset[str] = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
_SKIP_QUEUE_STATUSES: frozenset[str] = frozenset(
    {
        "UNSUPPORTED_FORMAT",
        "TOO_LARGE_GT_2GB",
        "TOO_LONG_GT_3H",
        "INVALID_URL",
        "DUPLICATE",
    }
)
_VALID_SOURCE_KINDS: dict[str, SourceKind] = {
    "youtube_url": "youtube_url",
    "google_drive_video": "google_drive_video",
    "google_drive_audio": "google_drive_audio",
    "local_file": "local_file",
}
_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac", ".weba"}
)


@dataclass(slots=True)
class IngestDraft:
    source_id: str
    source_kind: SourceKind
    canonical_url: str = ""
    drive_file_id: str = ""
    source_filename: str = ""
    local_path: str = ""
    label: str = ""
    section_tag: str = ""
    duration_sec: int | None = None


@dataclass(slots=True)
class IngestResult:
    added: list[ManifestEntry] = field(default_factory=list)
    updated: list[ManifestEntry] = field(default_factory=list)
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _unshield_sheet_cell(value: str | None) -> str:
    raw = (value or "").strip()
    if len(raw) >= 2 and raw[0] == "'" and raw[1] in "=+-@\t\r":
        return raw[1:].strip()
    return raw


def parse_playlist_url(raw_url: str, *, expand_watch_playlists: bool = False) -> str | None:
    """Validate and canonicalize a YouTube playlist URL; returns None if single-video watch."""
    parsed = urlsplit(raw_url.strip())
    host = (parsed.hostname or "").lower()
    query = parse_qs(parsed.query)

    is_playlist_path = parsed.path == "/playlist"
    has_list = "list" in query

    if is_playlist_path:
        if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None:
            raise ValueError(f"Rejected unsafe playlist scheme/userinfo: {raw_url!r}")
        if host not in _PLAYLIST_HOSTS:
            raise ValueError(f"Rejected non-YouTube playlist host: {host!r}")
        list_id = query.get("list", [""])[0].strip()
        if not list_id or not _PLAYLIST_ID_RE.fullmatch(list_id):
            raise ValueError(f"Rejected unsafe playlist id: {list_id!r}")
        return f"https://www.youtube.com/playlist?list={list_id}"

    if parsed.path == "/watch" and has_list and expand_watch_playlists:
        if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None:
            raise ValueError(f"Rejected unsafe watch-playlist scheme/userinfo: {raw_url!r}")
        if host not in _PLAYLIST_HOSTS:
            raise ValueError(f"Rejected non-YouTube host: {host!r}")
        list_id = query.get("list", [""])[0].strip()
        if not list_id or not _PLAYLIST_ID_RE.fullmatch(list_id):
            raise ValueError(f"Rejected unsafe playlist id: {list_id!r}")
        return f"https://www.youtube.com/playlist?list={list_id}"

    return None


def _expand_playlist_with_ytdlp(
    canonical_playlist_url: str,
    *,
    section_tag: str,
) -> tuple[list[IngestDraft], list[str]]:
    cmd = [
        "yt-dlp",
        "--flat-playlist",
        "--dump-single-json",
        "--no-warnings",
        "--",
        canonical_playlist_url,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            shell=False,
            timeout=60,
            check=False,
        )
    except FileNotFoundError:
        return [], ["yt-dlp executable not found; skipping --expand-playlists expansion."]
    except subprocess.TimeoutExpired:
        return [], [f"yt-dlp timed out after 60s on playlist {canonical_playlist_url}"]

    if proc.returncode != 0:
        err = proc.stderr.strip() or f"exit code {proc.returncode}"
        return [], [f"yt-dlp failed expanding {canonical_playlist_url}: {err}"]

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return [], [f"Invalid JSON from yt-dlp for {canonical_playlist_url}: {exc}"]

    drafts: list[IngestDraft] = []
    entries = payload.get("entries") or []
    for item in entries:
        if not isinstance(item, dict):
            continue
        vid = str(item.get("id") or "").strip()
        if not vid and item.get("url"):
            vid = extract_youtube_id(str(item["url"])) or ""
        if not vid:
            continue
        try:
            sid = make_youtube_source_id(vid)
            c_url = canonical_youtube_url(vid)
        except ValueError:
            continue

        raw_dur = item.get("duration")
        duration_sec = int(raw_dur) if isinstance(raw_dur, (int, float)) and raw_dur >= 0 else None
        title = str(item.get("title") or "").strip()
        drafts.append(
            IngestDraft(
                source_id=sid,
                source_kind="youtube_url",
                canonical_url=c_url,
                label=title,
                section_tag=section_tag,
                duration_sec=duration_sec,
            )
        )
    return drafts, []


def _draft_from_url(
    raw_url: str,
    *,
    label: str = "",
    section_tag: str = "",
) -> IngestDraft | None:
    clean_url = raw_url.strip().rstrip(".,;:!?)'\"")
    yt_id = extract_youtube_id(clean_url)
    if yt_id is not None:
        return IngestDraft(
            source_id=make_youtube_source_id(yt_id),
            source_kind="youtube_url",
            canonical_url=canonical_youtube_url(yt_id),
            label=label.strip(),
            section_tag=section_tag,
        )

    drive_id = extract_drive_file_id(clean_url)
    if drive_id is not None:
        return IngestDraft(
            source_id=make_drive_source_id(drive_id),
            source_kind="google_drive_video",
            canonical_url=canonical_drive_url(drive_id),
            drive_file_id=drive_id,
            label=label.strip(),
            section_tag=section_tag,
        )
    return None


def _extract_drafts_from_text(
    text: str,
    *,
    is_markdown: bool,
    section_tag_override: str = "",
    expand_playlists: bool = False,
    expand_watch_playlists: bool = False,
) -> tuple[list[IngestDraft], list[str]]:
    drafts: list[IngestDraft] = []
    warnings: list[str] = []
    current_section = normalize_topic_bucket(section_tag_override) if section_tag_override else ""
    in_fence = False

    for line in text.splitlines():
        if is_markdown:
            if _FENCE_RE.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue

            heading_m = _HEADING_RE.match(line)
            if heading_m and not section_tag_override:
                current_section = normalize_topic_bucket(heading_m.group(1))
                continue

        occupied: list[tuple[int, int]] = []
        candidates: list[tuple[str, str]] = []

        if is_markdown:
            for md_m in _MD_LINK_RE.finditer(line):
                occupied.append((md_m.start(), md_m.end()))
                candidates.append((md_m.group(1), md_m.group(2)))

        for bare_m in _BARE_URL_RE.finditer(line):
            start = bare_m.start()
            if any(o_s <= start < o_e for o_s, o_e in occupied):
                continue
            candidates.append(("", bare_m.group(0)))

        for label, url_str in candidates:
            clean_url = url_str.strip().rstrip(".,;:!?)'\"")
            if expand_playlists:
                pl_url = parse_playlist_url(
                    clean_url, expand_watch_playlists=expand_watch_playlists
                )
                if pl_url is not None:
                    pl_drafts, pl_warnings = _expand_playlist_with_ytdlp(
                        pl_url, section_tag=current_section or "general_neurology"
                    )
                    drafts.extend(pl_drafts)
                    warnings.extend(pl_warnings)
                    continue

            draft = _draft_from_url(clean_url, label=label, section_tag=current_section)
            if draft is not None:
                drafts.append(draft)

    return drafts, warnings


def parse_queue_csv(
    csv_path: pathlib.Path,
    *,
    section_tag_override: str = "",
) -> tuple[list[IngestDraft], int, list[str]]:
    """Parse 9-column or legacy 8-column DriveAutomation.gs queue CSV/TSV."""
    delimiter = "\t" if csv_path.suffix.lower() == ".tsv" else ","
    raw_text = csv_path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(raw_text.splitlines(), delimiter=delimiter)

    drafts: list[IngestDraft] = []
    skipped = 0
    warnings: list[str] = []

    for row_num, row in enumerate(reader, start=2):
        status = _unshield_sheet_cell(row.get("status")).upper()
        raw_url = _unshield_sheet_cell(row.get("url"))
        raw_kind = _unshield_sheet_cell(row.get("source_kind"))
        raw_sid = _unshield_sheet_cell(row.get("source_id"))
        filename = _unshield_sheet_cell(row.get("filename"))
        raw_section = _unshield_sheet_cell(row.get("section_tag"))
        raw_dur = _unshield_sheet_cell(row.get("duration_sec"))

        if status in _SKIP_QUEUE_STATUSES:
            skipped += 1
            ident = raw_sid or filename or raw_url or f"row {row_num}"
            warnings.append(f"Skipped queue row {row_num} ({ident}): status={status}")
            continue

        if not raw_url and not raw_sid:
            continue

        inferred = _draft_from_url(raw_url) if raw_url else None
        sid = raw_sid or (inferred.source_id if inferred else "")
        if not sid:
            skipped += 1
            warnings.append(f"Skipped queue row {row_num}: missing valid url or source_id")
            continue

        try:
            validate_source_id(sid)
        except ValueError:
            skipped += 1
            warnings.append(f"Skipped queue row {row_num}: invalid source_id {sid!r}")
            continue

        explicit_kind = _VALID_SOURCE_KINDS.get(raw_kind)
        is_audio_ext = bool(filename and pathlib.Path(filename).suffix.lower() in _AUDIO_EXTENSIONS)
        source_kind: SourceKind
        if explicit_kind is not None:
            source_kind = explicit_kind
        elif sid.startswith("yt_"):
            source_kind = "youtube_url"
        elif is_audio_ext:
            source_kind = "google_drive_audio"
        elif inferred is not None:
            source_kind = inferred.source_kind
        else:
            source_kind = "google_drive_video"

        drive_id = ""
        canonical_url = ""
        if source_kind == "youtube_url":
            yt_id = sid.removeprefix("yt_")
            canonical_url = canonical_youtube_url(yt_id)
        elif source_kind in {"google_drive_video", "google_drive_audio"}:
            drive_id = sid.removeprefix("gdrive_")
            canonical_url = canonical_drive_url(drive_id)

        duration_sec: int | None = None
        if raw_dur and raw_dur.isdigit():
            parsed_dur = int(raw_dur)
            if parsed_dur >= 0:
                duration_sec = parsed_dur

        effective_section = (
            normalize_topic_bucket(section_tag_override)
            if section_tag_override
            else normalize_topic_bucket(raw_section)
            if raw_section
            else "general_neurology"
        )

        drafts.append(
            IngestDraft(
                source_id=sid,
                source_kind=source_kind,
                canonical_url=canonical_url,
                drive_file_id=drive_id,
                source_filename=filename,
                label=pathlib.Path(filename).stem if filename else "",
                section_tag=effective_section,
                duration_sec=duration_sec,
            )
        )

    return drafts, skipped, warnings


def _build_local_draft(
    file_path: pathlib.Path,
    *,
    section_tag: str = "",
) -> IngestDraft:
    resolved = file_path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Local media file not found: {file_path}")
    sid = make_local_source_id(resolved)
    return IngestDraft(
        source_id=sid,
        source_kind="local_file",
        source_filename=resolved.name,
        local_path=str(resolved),
        label=resolved.stem,
        section_tag=normalize_topic_bucket(section_tag) if section_tag else "general_neurology",
    )


def apply_ingest_drafts(
    paths: WorkspacePaths,
    drafts: Sequence[IngestDraft],
    *,
    section_tag_explicit: bool = False,
) -> IngestResult:
    """Idempotently upsert IngestDraft records into manifest.json under FileLock."""
    result = IngestResult()
    if not drafts:
        return result

    store = ManifestStore(paths.state_dir)
    now_iso = _utc_now_iso()

    with FileLock(store.lock_path):
        manifest = store.load()
        next_idx = max((entry.playlist_index for entry in manifest.values()), default=0) + 1

        for draft in drafts:
            validate_source_id(draft.source_id)
            existing = manifest.get(draft.source_id)

            if existing is None:
                entry = ManifestEntry(
                    source_id=draft.source_id,
                    source_kind=draft.source_kind,
                    canonical_url=draft.canonical_url,
                    drive_file_id=draft.drive_file_id,
                    source_filename=draft.source_filename,
                    local_path=draft.local_path,
                    playlist_index=next_idx,
                    label=draft.label,
                    section_tag=draft.section_tag or "general_neurology",
                    duration_sec=draft.duration_sec,
                    status=LectureStatus.PENDING,
                    imported_at=now_iso,
                )
                manifest[entry.source_id] = entry
                result.added.append(entry)
                next_idx += 1
            else:
                changed = False
                if not existing.canonical_url and draft.canonical_url:
                    existing.canonical_url = draft.canonical_url
                    changed = True
                if not existing.drive_file_id and draft.drive_file_id:
                    existing.drive_file_id = draft.drive_file_id
                    changed = True
                if not existing.source_filename and draft.source_filename:
                    existing.source_filename = draft.source_filename
                    changed = True
                if not existing.local_path and draft.local_path:
                    existing.local_path = draft.local_path
                    changed = True
                if not existing.label and draft.label:
                    existing.label = draft.label
                    changed = True
                if existing.duration_sec is None and draft.duration_sec is not None:
                    existing.duration_sec = draft.duration_sec
                    changed = True
                if (
                    draft.source_kind == "google_drive_audio"
                    and existing.source_kind == "google_drive_video"
                ):
                    existing.source_kind = "google_drive_audio"
                    changed = True
                if (
                    draft.section_tag
                    and (
                        not existing.section_tag
                        or (section_tag_explicit and existing.status == LectureStatus.PENDING)
                    )
                    and existing.section_tag != draft.section_tag
                ):
                    existing.section_tag = draft.section_tag
                    changed = True

                if changed:
                    result.updated.append(existing)
                else:
                    result.skipped += 1

        store.save(manifest)

    return result


def ingest_sources(
    paths: WorkspacePaths,
    *,
    input_files: Sequence[pathlib.Path] = (),
    positional: Sequence[str] = (),
    stdin_text: str | None = None,
    local_files: Sequence[pathlib.Path] = (),
    section_tag: str = "",
    expand_playlists: bool = False,
    expand_watch_playlists: bool = False,
) -> IngestResult:
    """Ingest lectures from files (.md/.txt/queue.csv), positional URLs, stdin, and local files."""
    all_drafts: list[IngestDraft] = []
    total_skipped = 0
    all_warnings: list[str] = []

    for in_path in input_files:
        resolved = in_path.expanduser().resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Input file not found: {in_path}")
        suffix = resolved.suffix.lower()
        if suffix in {".csv", ".tsv"}:
            drafts, skipped, warnings = parse_queue_csv(resolved, section_tag_override=section_tag)
            all_drafts.extend(drafts)
            total_skipped += skipped
            all_warnings.extend(warnings)
        else:
            raw_text = resolved.read_text(encoding="utf-8")
            drafts, warnings = _extract_drafts_from_text(
                raw_text,
                is_markdown=(suffix == ".md"),
                section_tag_override=section_tag,
                expand_playlists=expand_playlists,
                expand_watch_playlists=expand_watch_playlists,
            )
            all_drafts.extend(drafts)
            all_warnings.extend(warnings)

    if positional:
        pos_drafts, pos_warnings = _extract_drafts_from_text(
            "\n".join(positional),
            is_markdown=False,
            section_tag_override=section_tag,
            expand_playlists=expand_playlists,
            expand_watch_playlists=expand_watch_playlists,
        )
        all_drafts.extend(pos_drafts)
        all_warnings.extend(pos_warnings)

    if stdin_text:
        stdin_drafts, stdin_warnings = _extract_drafts_from_text(
            stdin_text,
            is_markdown=False,
            section_tag_override=section_tag,
            expand_playlists=expand_playlists,
            expand_watch_playlists=expand_watch_playlists,
        )
        all_drafts.extend(stdin_drafts)
        all_warnings.extend(stdin_warnings)

    for lf in local_files:
        all_drafts.append(_build_local_draft(lf, section_tag=section_tag))

    applied = apply_ingest_drafts(
        paths,
        all_drafts,
        section_tag_explicit=bool(section_tag.strip()),
    )
    applied.skipped += total_skipped
    applied.warnings.extend(all_warnings)
    return applied
