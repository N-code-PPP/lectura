"""Locked, atomic persistence stores for manifests, approvals, sessions, caches, and outbox."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import pathlib
import sys
import threading
import time
import uuid
from collections.abc import Mapping
from types import TracebackType
from typing import IO

import yaml
from pydantic import ValidationError

from lectura.identity import slugify_windows, validate_source_id
from lectura.schemas import (
    AnkiOutboxState,
    ApprovalRecord,
    CacheEnvelope,
    LectureStudyPack,
    ManifestEntry,
    SessionState,
    SourceEngine,
)

LOGGER = logging.getLogger(__name__)

_LOCKS_MUTEX = threading.Lock()
_HELD_LOCKS: dict[pathlib.Path, tuple[int, int, IO[bytes]]] = {}


def _try_os_lock(fh: IO[bytes]) -> bool:
    if sys.platform == "win32":
        import msvcrt

        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    else:
        import fcntl

        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False


def _release_os_lock(fh: IO[bytes]) -> None:
    if sys.platform == "win32":
        import msvcrt

        with contextlib.suppress(OSError):
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        with contextlib.suppress(OSError):
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


class FileLock:
    """Exclusive cross-process and cross-thread lock with same-thread reentrancy."""

    def __init__(self, lock_path: pathlib.Path, *, timeout_sec: float = 10.0) -> None:
        self.lock_path = lock_path.resolve()
        self.timeout_sec = timeout_sec
        self._acquired = False

    def __enter__(self) -> FileLock:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.release()

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        tid = threading.get_ident()
        deadline = time.monotonic() + self.timeout_sec

        while True:
            with _LOCKS_MUTEX:
                existing = _HELD_LOCKS.get(self.lock_path)
                if existing is not None:
                    owner_tid, depth, fh = existing
                    if owner_tid == tid:
                        _HELD_LOCKS[self.lock_path] = (tid, depth + 1, fh)
                        self._acquired = True
                        return
                else:
                    fh = self.lock_path.open("a+b")
                    if _try_os_lock(fh):
                        _HELD_LOCKS[self.lock_path] = (tid, 1, fh)
                        self._acquired = True
                        return
                    fh.close()

            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out acquiring lock: {self.lock_path}")
            time.sleep(0.02)

    def release(self) -> None:
        if not self._acquired:
            return
        tid = threading.get_ident()
        with _LOCKS_MUTEX:
            existing = _HELD_LOCKS.get(self.lock_path)
            if existing is not None:
                owner_tid, depth, fh = existing
                if owner_tid == tid:
                    if depth > 1:
                        _HELD_LOCKS[self.lock_path] = (tid, depth - 1, fh)
                    else:
                        del _HELD_LOCKS[self.lock_path]
                        try:
                            _release_os_lock(fh)
                        finally:
                            fh.close()
            self._acquired = False


def atomic_write_text(path: pathlib.Path, content: str, *, encoding: str = "utf-8") -> None:
    """Write text atomically via sibling temp file, fsync, and os.replace()."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    tmp_path = path.parent / tmp_name
    try:
        with tmp_path.open("w", encoding=encoding, newline="") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def write_if_changed(path: pathlib.Path, content: str, *, encoding: str = "utf-8") -> bool:
    """Write atomically ONLY when content differs from disk; avoids Drive sync churn."""
    if path.is_file():
        try:
            existing = path.read_text(encoding=encoding)
            if existing == content:
                return False
        except OSError:
            pass
    atomic_write_text(path, content, encoding=encoding)
    return True


def _canonical_pack_sha256(pack: LectureStudyPack) -> str:
    payload = json.dumps(pack.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class CacheStore:
    """Immutable content-hashed LectureStudyPack cache store."""

    def __init__(self, cache_dir: pathlib.Path) -> None:
        self.cache_dir = cache_dir

    def save(
        self,
        pack: LectureStudyPack,
        *,
        source_engine: SourceEngine,
        model: str,
        origin_file: str = "",
        prompt_version: str = "1.0",
        imported_at: str = "",
    ) -> pathlib.Path:
        validate_source_id(pack.source_id)
        digest = _canonical_pack_sha256(pack)
        sha8 = digest[:8]
        engine_slug = slugify_windows(source_engine)
        ver_slug = (
            pack.schema_version
            if pack.schema_version.replace(".", "").isdigit()
            else slugify_windows(pack.schema_version)
        )
        filename = f"{pack.source_id}__{ver_slug}__{engine_slug}__{sha8}.json"
        target = self.cache_dir / filename

        # Strictly immutable once written: return existing validated path on identical hash
        if target.is_file():
            existing = self.load(target)
            if existing is not None and existing.content_sha256 == digest:
                return target

        envelope = CacheEnvelope(
            schema_version=pack.schema_version,
            prompt_version=prompt_version,
            content_sha256=digest,
            source_engine=source_engine,
            model=model,
            imported_at=imported_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            origin_file=origin_file,
            pack=pack,
        )
        atomic_write_text(target, envelope.model_dump_json(indent=2) + "\n")
        return target

    def load(self, path: pathlib.Path) -> CacheEnvelope | None:
        if not path.is_file():
            LOGGER.warning("Cache file does not exist: %s", path)
            return None
        try:
            raw = path.read_text(encoding="utf-8")
            return CacheEnvelope.model_validate_json(raw)
        except (OSError, UnicodeDecodeError, ValueError, ValidationError) as exc:
            LOGGER.warning("Corrupt or unreadable cache file %s: %s", path, exc)
            return None


class ManifestStore:
    def __init__(self, state_dir: pathlib.Path) -> None:
        self.state_dir = state_dir
        self.path = state_dir / "manifest.json"
        self.lock_path = state_dir / ".lectura.lock"

    def load(self) -> dict[str, ManifestEntry]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            LOGGER.warning("Corrupt manifest.json at %s: %s", self.path, exc)
            return {}
        if not isinstance(raw, list):
            return {}
        entries: dict[str, ManifestEntry] = {}
        for item in raw:
            try:
                entry = ManifestEntry.model_validate(item)
                entries[entry.source_id] = entry
            except ValidationError as exc:
                LOGGER.warning("Skipping invalid manifest entry: %s", exc)
        return entries

    def save(self, entries: Mapping[str, ManifestEntry]) -> None:
        ordered = sorted(entries.values(), key=lambda e: (e.playlist_index, e.source_id))
        payload = json.dumps(
            [e.model_dump(mode="json") for e in ordered],
            indent=2,
            ensure_ascii=False,
        )
        with FileLock(self.lock_path):
            atomic_write_text(self.path, payload + "\n")


class ApprovalsStore:
    def __init__(self, state_dir: pathlib.Path) -> None:
        self.state_dir = state_dir
        self.path = state_dir / "approvals.yaml"
        self.lock_path = state_dir / ".lectura.lock"

    def load(self) -> dict[str, ApprovalRecord]:
        if not self.path.is_file():
            return {}
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            LOGGER.warning("Corrupt approvals.yaml at %s: %s", self.path, exc)
            return {}
        if not isinstance(raw, dict):
            return {}
        out: dict[str, ApprovalRecord] = {}
        for guid, val in raw.items():
            if isinstance(val, dict):
                merged = {"guid": str(guid), **val}
                try:
                    rec = ApprovalRecord.model_validate(merged)
                    out[rec.guid] = rec
                except ValidationError as exc:
                    LOGGER.warning("Skipping invalid approval record %s: %s", guid, exc)
        return out

    def save(self, records: Mapping[str, ApprovalRecord]) -> None:
        serialized: dict[str, dict[str, object]] = {}
        for guid in sorted(records.keys()):
            serialized[guid] = records[guid].model_dump(mode="json")
        dumped = yaml.safe_dump(serialized, sort_keys=True, allow_unicode=True)
        with FileLock(self.lock_path):
            atomic_write_text(self.path, dumped)

    def digest(self) -> str:
        if not self.path.is_file():
            return ""
        try:
            return hashlib.sha256(self.path.read_bytes()).hexdigest()
        except OSError:
            return ""


class SessionStore:
    def __init__(self, state_dir: pathlib.Path) -> None:
        self.state_dir = state_dir
        self.path = state_dir / "session.json"
        self.lock_path = state_dir / ".lectura.lock"

    def load(self) -> SessionState:
        if not self.path.is_file():
            return SessionState()
        try:
            return SessionState.model_validate_json(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValidationError) as exc:
            LOGGER.warning("Corrupt session.json at %s: %s", self.path, exc)
            return SessionState()

    def save(self, state: SessionState) -> None:
        with FileLock(self.lock_path):
            atomic_write_text(self.path, state.model_dump_json(indent=2) + "\n")


class AnkiOutboxStore:
    def __init__(self, state_dir: pathlib.Path) -> None:
        self.state_dir = state_dir
        self.path = state_dir / "anki_pending.json"
        self.lock_path = state_dir / ".lectura.lock"

    def load(self) -> AnkiOutboxState:
        if not self.path.is_file():
            return AnkiOutboxState()
        try:
            return AnkiOutboxState.model_validate_json(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValidationError) as exc:
            LOGGER.warning("Corrupt anki_pending.json at %s: %s", self.path, exc)
            return AnkiOutboxState()

    def save(self, state: AnkiOutboxState) -> None:
        with FileLock(self.lock_path):
            atomic_write_text(self.path, state.model_dump_json(indent=2) + "\n")
