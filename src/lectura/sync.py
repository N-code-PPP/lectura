"""Multi-format Drive/inbox/AI-Studio sync engine with debouncing, stat caching, and repair."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import pathlib
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from lectura.cache import (
    CacheStore,
    FileLock,
    ManifestStore,
    SessionStore,
    atomic_write_text,
    write_if_changed,
)
from lectura.config import LecturaConfig, WorkspacePaths
from lectura.identity import (
    SOURCE_ID_RE,
    extract_drive_file_id,
    extract_youtube_id,
    make_drive_source_id,
    make_youtube_source_id,
    normalize_topic_bucket,
    validate_source_id,
)
from lectura.ingest import ingest_sources
from lectura.schemas import (
    LectureStatus,
    LectureStudyPack,
    ManifestEntry,
    SourceEngine,
)

PackCommitCallback = Callable[
    [
        LectureStudyPack,
        LecturaConfig,
        WorkspacePaths,
        ManifestEntry,
        SourceEngine,
        str,
        str,
    ],
    tuple[pathlib.Path, list[str]],
]
ChecklistSyncCallback = Callable[[LecturaConfig, WorkspacePaths], tuple[bool, list[str]]]

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.DOTALL | re.IGNORECASE)
_INBOX_FILENAME_SID_RE = re.compile(
    r"^((?:yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12}))(?:_pack)?\."
)
_TITLE_PREFIX_SID_RE = re.compile(
    r"\b(yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12})\b"
)
_TRANSCRIPT_FILENAME_RE = re.compile(
    r"^((?:yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12}))_transcript\.md$"
)
_URL_TOKEN_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
_EXPLICIT_SID_TOKEN_RE = re.compile(
    r"\b(?:yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12})\b"
)
_INBOX_TEXT_SUFFIXES: frozenset[str] = frozenset({".txt", ".md", ".json"})


@dataclass(slots=True)
class PackImportOutcome:
    success: bool
    source_id: str = ""
    cache_path: pathlib.Path | None = None
    repair_prompt_path: pathlib.Path | None = None
    warnings: list[str] = field(default_factory=list)
    error: str = ""


@dataclass(slots=True)
class SyncReport:
    imported_packs: list[str] = field(default_factory=list)
    imported_transcripts: list[str] = field(default_factory=list)
    repair_prompts: list[pathlib.Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    queue_rows_added: int = 0
    approvals_changed: bool = False
    staged_inbox_count: int = 0


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_balanced_json_object(text: str) -> str | None:
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        escaped = False
        for idx in range(start, len(text)):
            ch = text[idx]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : idx + 1]
                    try:
                        json.loads(candidate)
                        return candidate
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None


def extract_json_from_text(raw_text: str) -> str:
    """Extract raw JSON object text from plain JSON, Markdown fences, or mixed wrapper prose."""
    stripped = raw_text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            json.loads(stripped)
            return stripped
        except json.JSONDecodeError:
            pass

    for match in reversed(list(_FENCED_JSON_RE.finditer(raw_text))):
        fenced = match.group(1).strip()
        try:
            json.loads(fenced)
            return fenced
        except json.JSONDecodeError:
            pass

    balanced = _extract_balanced_json_object(raw_text)
    if balanced is not None:
        return balanced

    return stripped


def _collect_source_hints_from_text(text: str, out: set[str]) -> None:
    for m in _EXPLICIT_SID_TOKEN_RE.finditer(text):
        out.add(m.group(0))
    for url_m in _URL_TOKEN_RE.finditer(text):
        clean_url = url_m.group(0).rstrip(".,;:!?)'\"")
        yt_id = extract_youtube_id(clean_url)
        if yt_id:
            out.add(make_youtube_source_id(yt_id))
        drive_id = extract_drive_file_id(clean_url)
        if drive_id:
            out.add(make_drive_source_id(drive_id))


def parse_aistudio_chat(raw_chat_text: str) -> tuple[str, str, set[str]]:
    """Parse AI Studio Drive chunkedPrompt.chunks JSON, skipping thoughts and capturing hints."""
    data = json.loads(raw_chat_text)
    if not isinstance(data, dict):
        raise ValueError("AI Studio file is not a JSON object")

    run_settings = data.get("runSettings") or {}
    model = ""
    if isinstance(run_settings, dict):
        raw_model = str(run_settings.get("model") or "").strip()
        model = raw_model.removeprefix("models/")

    prompt_obj = data.get("chunkedPrompt")
    if not isinstance(prompt_obj, dict):
        raise ValueError("Missing chunkedPrompt in AI Studio file")

    chunks = prompt_obj.get("chunks")
    if not isinstance(chunks, list):
        raise ValueError("Missing chunkedPrompt.chunks array in AI Studio file")

    hint_ids: set[str] = set()
    final_model_text = ""

    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        role = str(chunk.get("role") or "").strip().lower()
        is_thought = bool(chunk.get("isThought", False))

        if role == "user":
            text_val = chunk.get("text")
            if isinstance(text_val, str):
                _collect_source_hints_from_text(text_val, hint_ids)
            drive_doc = chunk.get("driveDocument")
            if isinstance(drive_doc, dict) and drive_doc.get("id"):
                doc_id = str(drive_doc["id"]).strip()
                with contextlib.suppress(ValueError):
                    hint_ids.add(make_drive_source_id(doc_id))
            file_data = chunk.get("fileData")
            if isinstance(file_data, dict) and file_data.get("fileUri"):
                _collect_source_hints_from_text(str(file_data["fileUri"]), hint_ids)
            continue

        if role == "model" and not is_thought:
            text_val = chunk.get("text")
            if isinstance(text_val, str) and text_val.strip():
                final_model_text = text_val

    if not final_model_text:
        raise ValueError("AI Studio chat has no non-thought model response chunk")

    return final_model_text, model, hint_ids


def _build_safe_repair_path(
    repair_dir: pathlib.Path,
    candidate_source_id: str,
    raw_payload: str,
) -> pathlib.Path:
    repair_dir.mkdir(parents=True, exist_ok=True)
    if candidate_source_id and SOURCE_ID_RE.fullmatch(candidate_source_id):
        filename = f"{candidate_source_id}_repair.txt"
    else:
        digest = hashlib.sha256(raw_payload.encode("utf-8", errors="replace")).hexdigest()[:8]
        filename = f"invalid_{digest}_repair.txt"

    target = (repair_dir / filename).resolve()
    if target.parent != repair_dir.resolve():
        raise ValueError(f"Repair prompt escaped repair_dir: {target}")
    return target


def build_repair_prompt(*, source_id: str, error_detail: str, broken_excerpt: str) -> str:
    excerpt = broken_excerpt.strip()[:1200]
    sid_note = source_id or "<preserve exact canonical source_id>"
    return (
        f"# Lectura Turn-2 JSON Repair Prompt ({sid_note})\n\n"
        "Your previous output failed strict Lectura Schema 1.0 validation:\n"
        f"ERROR: {error_detail}\n\n"
        "Instructions:\n"
        "1. Emit ONLY ONE valid UTF-8 JSON object matching Lectura Schema 1.0 "
        '(schema_version="1.0", all 19 top-level keys present, "" or [] instead of null).\n'
        f"2. Preserve exact source_id={sid_note!r}.\n"
        "3. Fix truncation, missing fields, or mismatched source metadata without "
        "inventing facts.\n\n"
        "--- EXCERPT ---\n"
        f"{excerpt}\n"
    )


def write_repair_prompt(
    paths: WorkspacePaths,
    *,
    source_id: str,
    error_detail: str,
    raw_payload: str,
) -> pathlib.Path:
    target = _build_safe_repair_path(paths.repair_dir, source_id, raw_payload)
    content = build_repair_prompt(
        source_id=source_id, error_detail=error_detail, broken_excerpt=raw_payload
    )
    atomic_write_text(target, content)
    return target


def _infer_entry_defaults(pack: LectureStudyPack, playlist_index: int) -> ManifestEntry:
    drive_id = ""
    canonical_url = ""
    if pack.source_kind == "youtube_url" and pack.source_id.startswith("yt_"):
        yt_id = pack.source_id.removeprefix("yt_")
        canonical_url = f"https://www.youtube.com/watch?v={yt_id}"
    elif pack.source_kind in {"google_drive_video", "google_drive_audio"} and (
        pack.source_id.startswith("gdrive_")
    ):
        drive_id = pack.source_id.removeprefix("gdrive_")
        canonical_url = f"https://drive.google.com/file/d/{drive_id}/view"

    return ManifestEntry(
        source_id=pack.source_id,
        source_kind=pack.source_kind,
        canonical_url=canonical_url,
        drive_file_id=drive_id,
        source_filename=pack.source_filename,
        playlist_index=playlist_index,
        label=pack.title,
        section_tag=normalize_topic_bucket(pack.topic_bucket),
        imported_at=_utc_now_iso(),
    )


def _default_commit_pack(
    pack: LectureStudyPack,
    config: LecturaConfig,
    paths: WorkspacePaths,
    entry: ManifestEntry,
    source_engine: SourceEngine,
    model_name: str,
    origin_file: str,
) -> tuple[pathlib.Path, list[str]]:
    del config, entry
    c_path = CacheStore(paths.cache_dir).save(
        pack,
        source_engine=source_engine,
        model=model_name or "gemini-4-neon",
        origin_file=origin_file,
    )
    return c_path, []


def _record_repair_in_manifest(
    paths: WorkspacePaths,
    *,
    candidate_sid: str,
    repair_path: pathlib.Path,
    error_detail: str,
) -> None:
    if not candidate_sid or not SOURCE_ID_RE.fullmatch(candidate_sid):
        return
    mstore = ManifestStore(paths.state_dir)
    with FileLock(mstore.lock_path):
        manifest = mstore.load()
        entry = manifest.get(candidate_sid)
        if entry is None:
            return
        entry.pending_repair = True
        entry.repair_prompt_path = str(repair_path)
        entry.error = error_detail
        if entry.status not in {LectureStatus.VALIDATED, LectureStatus.EXPORTED}:
            entry.status = LectureStatus.REPAIR_NEEDED
        mstore.save(manifest)


def import_pack_text(
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    raw_text: str,
    origin: str,
    source_engine: SourceEngine = "manual_json",
    expected_source_id: str = "",
    hint_source_ids: Sequence[str] | set[str] = (),
    model_name: str = "",
    on_commit_pack: PackCommitCallback | None = None,
) -> PackImportOutcome:
    """Parse, cross-check, validate, and commit one study pack or emit a safe repair prompt."""
    candidate_sid = expected_source_id
    warnings: list[str] = []

    try:
        json_str = extract_json_from_text(raw_text)
        parsed_obj: Any = json.loads(json_str)
    except (json.JSONDecodeError, ValueError) as exc:
        err = f"Invalid or truncated JSON from {origin}: {exc}"
        repair_path = write_repair_prompt(
            paths, source_id=candidate_sid, error_detail=err, raw_payload=raw_text
        )
        _record_repair_in_manifest(
            paths, candidate_sid=candidate_sid, repair_path=repair_path, error_detail=err
        )
        return PackImportOutcome(
            success=False,
            source_id=candidate_sid,
            repair_prompt_path=repair_path,
            warnings=[err],
            error=err,
        )

    if isinstance(parsed_obj, dict) and isinstance(parsed_obj.get("source_id"), str):
        raw_sid = parsed_obj["source_id"].strip()
        if not candidate_sid and SOURCE_ID_RE.fullmatch(raw_sid):
            candidate_sid = raw_sid

    try:
        pack = LectureStudyPack.model_validate(parsed_obj)
        validate_source_id(pack.source_id)
    except (ValidationError, ValueError) as exc:
        err = f"Schema/source_id validation failed for {origin}: {exc}"
        repair_path = write_repair_prompt(
            paths, source_id=candidate_sid, error_detail=err, raw_payload=raw_text
        )
        _record_repair_in_manifest(
            paths, candidate_sid=candidate_sid, repair_path=repair_path, error_detail=err
        )
        return PackImportOutcome(
            success=False,
            source_id=candidate_sid,
            repair_prompt_path=repair_path,
            warnings=[err],
            error=err,
        )

    if expected_source_id and pack.source_id != expected_source_id:
        err = (
            f"Source ID mismatch in {origin}: expected {expected_source_id!r}, "
            f"got {pack.source_id!r}"
        )
        repair_path = write_repair_prompt(
            paths, source_id=expected_source_id, error_detail=err, raw_payload=raw_text
        )
        _record_repair_in_manifest(
            paths, candidate_sid=expected_source_id, repair_path=repair_path, error_detail=err
        )
        return PackImportOutcome(
            success=False,
            source_id=expected_source_id,
            repair_prompt_path=repair_path,
            warnings=[err],
            error=err,
        )

    hint_set = set(hint_source_ids)
    if hint_set and pack.source_id not in hint_set:
        err = (
            f"Source ID mismatch against prompt/attachment hints {sorted(hint_set)}: "
            f"pack had {pack.source_id!r} ({origin})"
        )
        repair_sid = next(iter(sorted(hint_set))) if len(hint_set) == 1 else pack.source_id
        repair_path = write_repair_prompt(
            paths, source_id=repair_sid, error_detail=err, raw_payload=raw_text
        )
        _record_repair_in_manifest(
            paths, candidate_sid=repair_sid, repair_path=repair_path, error_detail=err
        )
        return PackImportOutcome(
            success=False,
            source_id=pack.source_id,
            repair_prompt_path=repair_path,
            warnings=[err],
            error=err,
        )

    commit_fn = on_commit_pack or _default_commit_pack
    mstore = ManifestStore(paths.state_dir)

    with FileLock(mstore.lock_path):
        manifest = mstore.load()
        entry = manifest.get(pack.source_id)
        if entry is None:
            next_idx = max((e.playlist_index for e in manifest.values()), default=0) + 1
            entry = _infer_entry_defaults(pack, next_idx)
            manifest[pack.source_id] = entry

        try:
            cache_path, commit_warnings = commit_fn(
                pack,
                config,
                paths,
                entry,
                source_engine,
                model_name or config.studio.default_extractor_model,
                origin,
            )
        except ValueError as exc:
            err = f"Validation rejected empty/invalid pack ({origin}): {exc}"
            repair_path = write_repair_prompt(
                paths, source_id=pack.source_id, error_detail=err, raw_payload=raw_text
            )
            entry.pending_repair = True
            entry.repair_prompt_path = str(repair_path)
            entry.error = err
            if entry.status not in {LectureStatus.VALIDATED, LectureStatus.EXPORTED}:
                entry.status = LectureStatus.REPAIR_NEEDED
            mstore.save(manifest)
            return PackImportOutcome(
                success=False,
                source_id=pack.source_id,
                repair_prompt_path=repair_path,
                warnings=[err],
                error=err,
            )

        warnings.extend(commit_warnings)
        entry.active_cache_path = str(cache_path)
        entry.active_engine = source_engine
        entry.active_model = model_name or config.studio.default_extractor_model
        entry.needs_visual_review = pack.needs_visual_review
        entry.visual_review_reason = pack.visual_review_reason
        entry.pending_repair = False
        entry.error = ""
        if not entry.label and pack.title:
            entry.label = pack.title
        if not entry.section_tag and pack.topic_bucket:
            entry.section_tag = normalize_topic_bucket(pack.topic_bucket)
        entry.status = LectureStatus.VALIDATED
        mstore.save(manifest)

    return PackImportOutcome(
        success=True,
        source_id=pack.source_id,
        cache_path=cache_path,
        warnings=warnings,
    )


def _link_transcript_file(
    paths: WorkspacePaths,
    *,
    source_id: str,
    transcript_file: pathlib.Path,
) -> bool:
    """Attach transcript_path on ManifestEntry without ever downgrading VALIDATED/EXPORTED."""
    validate_source_id(source_id)
    mstore = ManifestStore(paths.state_dir)
    with FileLock(mstore.lock_path):
        manifest = mstore.load()
        entry = manifest.get(source_id)
        if entry is None:
            return False
        resolved_str = str(transcript_file.resolve())
        changed = entry.transcript_path != resolved_str
        entry.transcript_path = resolved_str
        if entry.status == LectureStatus.PENDING:
            entry.status = LectureStatus.TRANSCRIBED
            changed = True
        if changed:
            mstore.save(manifest)
        return changed


def import_transcript_text(
    paths: WorkspacePaths,
    *,
    source_id: str,
    markdown_text: str,
) -> pathlib.Path:
    """Write {source_id}_transcript.md safely and attach it without status downgrade."""
    validate_source_id(source_id)
    paths.transcripts_dir.mkdir(parents=True, exist_ok=True)
    target = paths.transcripts_dir / f"{source_id}_transcript.md"
    write_if_changed(target, markdown_text)
    _link_transcript_file(paths, source_id=source_id, transcript_file=target)
    return target


def _archive_processed_file(item: pathlib.Path, processed_dir: pathlib.Path) -> pathlib.Path:
    processed_dir.mkdir(parents=True, exist_ok=True)
    dest = processed_dir / item.name
    if dest.exists():
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        dest = processed_dir / f"{item.stem}_{stamp}{item.suffix}"
    item.replace(dest)
    return dest


def _expected_sid_from_inbox_name(name: str) -> str:
    m = _INBOX_FILENAME_SID_RE.match(name)
    return m.group(1) if m else ""


def _expected_sid_from_aistudio_name(name: str, prefix: str) -> str:
    remainder = name[len(prefix) :].strip() if name.startswith(prefix) else name
    m = _TITLE_PREFIX_SID_RE.search(remainder)
    return m.group(1) if m else ""


def _is_within_root(target: pathlib.Path, root: pathlib.Path) -> bool:
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def sync_workspace(
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    immediate: bool = False,
    on_commit_pack: PackCommitCallback | None = None,
    on_sync_checklists: ChecklistSyncCallback | None = None,
) -> SyncReport:
    """Run locked sync across queue.csv, mobile checklists, inbox/, ai_studio_dir, transcripts/."""
    report = SyncReport()
    sstore = SessionStore(paths.state_dir)

    with FileLock(sstore.lock_path):
        session = sstore.load()

        # 1. Auto-ingest queue.csv from drive_root if present
        if paths.drive_root is not None:
            queue_csv = paths.drive_root / "queue.csv"
            if queue_csv.is_file():
                try:
                    q_res = ingest_sources(paths, input_files=[queue_csv])
                    report.queue_rows_added += len(q_res.added)
                    report.warnings.extend(q_res.warnings)
                except (OSError, UnicodeDecodeError, ValueError) as exc:
                    report.warnings.append(f"Failed importing queue.csv: {exc}")

        # 2. Fold mobile checklist approvals if wired
        if on_sync_checklists is not None:
            changed, chk_warnings = on_sync_checklists(config, paths)
            report.approvals_changed = report.approvals_changed or changed
            report.warnings.extend(chk_warnings)

        # 3. Scan inbox/ non-recursively with 2-poll stability debounce
        if paths.inbox_dir.is_dir():
            inbox_root = paths.inbox_dir.resolve()
            next_candidates: dict[str, list[int]] = {}
            for item in sorted(paths.inbox_dir.iterdir(), key=lambda p: p.name):
                if item.name.startswith("."):
                    continue
                if item.is_symlink() and not _is_within_root(item, inbox_root):
                    report.warnings.append(f"Rejected escaping symlink in inbox/: {item.name}")
                    continue
                if item.is_dir():
                    continue
                suffix = item.suffix.lower()
                if suffix == ".gdoc":
                    report.warnings.append(
                        f"Found Google Doc shortcut {item.name} in inbox/; "
                        "enable DriveAutomation.gs to convert it to UTF-8 .txt."
                    )
                    continue
                if suffix not in _INBOX_TEXT_SUFFIXES:
                    continue

                try:
                    st = item.stat()
                except (PermissionError, OSError) as exc:
                    report.warnings.append(f"Locked or unreadable inbox file {item.name}: {exc}")
                    continue

                sig = [int(st.st_mtime_ns), int(st.st_size)]
                if not immediate and session.inbox_stat_candidates.get(item.name) != sig:
                    next_candidates[item.name] = sig
                    report.staged_inbox_count += 1
                    continue

                try:
                    raw_text = item.read_text(encoding="utf-8")
                except (PermissionError, OSError, UnicodeDecodeError) as exc:
                    report.warnings.append(f"Locked or unreadable inbox file {item.name}: {exc}")
                    next_candidates[item.name] = sig
                    continue

                digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
                if session.processed_inbox_hashes.get(item.name) == digest:
                    try:
                        _archive_processed_file(item, paths.processed_dir)
                    except OSError as exc:
                        report.warnings.append(
                            f"Could not archive duplicate inbox file {item.name}: {exc}"
                        )
                    continue

                outcome = import_pack_text(
                    config,
                    paths,
                    raw_text=raw_text,
                    origin=item.name,
                    source_engine="gemini_task",
                    expected_source_id=_expected_sid_from_inbox_name(item.name),
                    on_commit_pack=on_commit_pack,
                )
                report.warnings.extend(outcome.warnings)
                if outcome.success:
                    report.imported_packs.append(outcome.source_id)
                    session.processed_inbox_hashes[item.name] = digest
                    try:
                        _archive_processed_file(item, paths.processed_dir)
                    except OSError as exc:
                        report.warnings.append(
                            f"Could not archive processed file {item.name}: {exc}"
                        )
                elif outcome.repair_prompt_path is not None:
                    report.repair_prompts.append(outcome.repair_prompt_path)

            session.inbox_stat_candidates = next_candidates

        # 4. Scan extensionless Google AI Studio Drive chats (read-only, stat-cached)
        if paths.ai_studio_dir is not None and paths.ai_studio_dir.is_dir():
            studio_root = paths.ai_studio_dir.resolve()
            prefix = config.workspace.ai_studio_title_prefix
            for item in sorted(paths.ai_studio_dir.iterdir(), key=lambda p: p.name):
                if item.name.startswith(".") or (prefix and not item.name.startswith(prefix)):
                    continue
                if item.is_symlink() and not _is_within_root(item, studio_root):
                    report.warnings.append(
                        f"Rejected escaping symlink in ai_studio_dir: {item.name}"
                    )
                    continue
                if item.is_dir():
                    continue
                try:
                    st = item.stat()
                except (PermissionError, OSError) as exc:
                    report.warnings.append(f"Unreadable AI Studio chat {item.name}: {exc}")
                    continue

                stat_token = f"{st.st_mtime_ns}:{st.st_size}"
                if session.ai_studio_stat_cache.get(item.name) == stat_token:
                    continue

                try:
                    raw_chat = item.read_text(encoding="utf-8")
                    model_text, model_name, hint_ids = parse_aistudio_chat(raw_chat)
                except (PermissionError, OSError, UnicodeDecodeError, ValueError) as exc:
                    report.warnings.append(f"AI Studio chat parse skipped ({item.name}): {exc}")
                    continue

                outcome = import_pack_text(
                    config,
                    paths,
                    raw_text=model_text,
                    origin=item.name,
                    source_engine="ai_studio",
                    expected_source_id=_expected_sid_from_aistudio_name(item.name, prefix),
                    hint_source_ids=hint_ids,
                    model_name=model_name or config.studio.default_extractor_model,
                    on_commit_pack=on_commit_pack,
                )
                report.warnings.extend(outcome.warnings)
                session.ai_studio_stat_cache[item.name] = stat_token
                if outcome.success:
                    report.imported_packs.append(outcome.source_id)
                elif outcome.repair_prompt_path is not None:
                    report.repair_prompts.append(outcome.repair_prompt_path)

        # 5. Link {source_id}_transcript.md without ever downgrading VALIDATED/EXPORTED
        if paths.transcripts_dir.is_dir():
            tx_root = paths.transcripts_dir.resolve()
            for item in sorted(paths.transcripts_dir.iterdir(), key=lambda p: p.name):
                if item.is_dir():
                    continue
                if item.is_symlink() and not _is_within_root(item, tx_root):
                    report.warnings.append(
                        f"Rejected escaping symlink in transcripts/: {item.name}"
                    )
                    continue
                if item.suffix.lower() == ".gdoc":
                    report.warnings.append(
                        f"Found Google Doc shortcut {item.name} in transcripts/; "
                        "enable DriveAutomation.gs to convert it to Markdown."
                    )
                    continue
                m = _TRANSCRIPT_FILENAME_RE.match(item.name)
                if m:
                    sid = m.group(1)
                    if _link_transcript_file(paths, source_id=sid, transcript_file=item):
                        report.imported_transcripts.append(sid)

        session.last_sync_at = _utc_now_iso()
        sstore.save(session)

    return report
