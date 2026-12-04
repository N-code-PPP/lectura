"""Single identity source of truth: 4-source IDs, Cloze AST, 5-kind GUIDs, and Windows guards."""

from __future__ import annotations

import hashlib
import pathlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeAlias
from urllib.parse import parse_qs, urlsplit

from lectura.schemas import (
    ClozeItem,
    ComparisonRow,
    ItemKind,
    LectureStudyPack,
    LocalizationChain,
    OrderedProtocol,
    VignetteQA,
)

YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,64}$")
LOCAL_HASH_RE = re.compile(r"^[0-9a-f]{12}$")
SOURCE_ID_RE = re.compile(
    r"^(yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12})$"
)
TOPIC_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")

_YOUTUBE_HOSTS: frozenset[str] = frozenset(
    {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
)
_DRIVE_FILE_PATH_RE = re.compile(r"^/file/(?:u/\d+/)?d/([A-Za-z0-9_-]{10,64})(?:/.*)?$")
_CLOZE_INDEX_RE = re.compile(r"^(?:c)?([0-9]+)$")
_MULTI_WS_RE = re.compile(r"\s+")
_NON_SLUG_CHARS_RE = re.compile(r"[^a-z0-9_-]+")
_NON_TOPIC_CHARS_RE = re.compile(r"[^a-z0-9]+")
_EDGE_PUNCT = ".,;:!?\"'()[]{}-\u2013\u2014 \t\n\r"

_RESERVED_WINDOWS_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


class ClozeParseError(ValueError):
    """Raised when Cloze markup violates strict single-colon AST rules."""


@dataclass(frozen=True, slots=True)
class TextRun:
    text: str


@dataclass(frozen=True, slots=True)
class ClozeSpan:
    index: int
    answer: str
    hint: str = ""


ClozeNode: TypeAlias = TextRun | ClozeSpan


@dataclass(frozen=True, slots=True)
class ItemIdentity:
    guid: str
    item_kind: ItemKind
    anchor_key: str
    index: int


@dataclass(frozen=True, slots=True)
class LectureGuidIndex:
    cloze: list[ItemIdentity]
    vignette: list[ItemIdentity]
    protocol: list[ItemIdentity]
    localization: list[ItemIdentity]
    comparison: list[ItemIdentity]
    by_guid: dict[str, ItemIdentity]


# ---- Path-Safe IDs & Topic Validators ----


def validate_source_id(source_id: str) -> str:
    """Validate canonical source_id before using it in any filesystem path."""
    if not SOURCE_ID_RE.fullmatch(source_id):
        raise ValueError(f"Unsafe or invalid canonical source_id: {source_id!r}")
    return source_id


def validate_topic_slug(topic_slug: str) -> str:
    """Validate normalized topic slug before using it in any filesystem path."""
    if not TOPIC_SLUG_RE.fullmatch(topic_slug):
        raise ValueError(f"Unsafe or invalid topic_slug: {topic_slug!r}")
    return topic_slug


def normalize_topic_bucket(raw: str, *, default: str = "general_neurology") -> str:
    cleaned = _NON_TOPIC_CHARS_RE.sub("_", raw.strip().lower()).strip("_")
    if not cleaned:
        return default
    return cleaned[:64].rstrip("_") or default


# ---- 4-Source URL & File ID Extraction ----


def extract_youtube_id(url: str) -> str | None:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        return None

    candidate: str | None = None
    if host == "youtu.be":
        seg = parsed.path.lstrip("/").split("/", 1)[0]
        candidate = seg or None
    elif parsed.path == "/watch":
        vals = parse_qs(parsed.query).get("v")
        candidate = vals[0] if vals else None
    else:
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"live", "shorts", "embed"}:
            candidate = parts[1]

    if candidate and YOUTUBE_ID_RE.fullmatch(candidate):
        return candidate
    return None


def extract_drive_file_id(url: str) -> str | None:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if host != "drive.google.com":
        return None

    m = _DRIVE_FILE_PATH_RE.match(parsed.path)
    if m:
        return m.group(1)

    if parsed.path in {"/open", "/uc"}:
        vals = parse_qs(parsed.query).get("id")
        if vals and DRIVE_ID_RE.fullmatch(vals[0]):
            return vals[0]

    return None


def make_youtube_source_id(yt_id: str) -> str:
    if not YOUTUBE_ID_RE.fullmatch(yt_id):
        raise ValueError(f"Invalid YouTube video ID: {yt_id!r}")
    return f"yt_{yt_id}"


def make_drive_source_id(file_id: str) -> str:
    if not DRIVE_ID_RE.fullmatch(file_id):
        raise ValueError(f"Invalid Google Drive file ID: {file_id!r}")
    return f"gdrive_{file_id}"


def make_local_source_id(file_path: pathlib.Path, *, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return f"local_{h.hexdigest()[:12]}"


def canonical_youtube_url(yt_id: str, *, seconds: int | None = None) -> str:
    if not YOUTUBE_ID_RE.fullmatch(yt_id):
        raise ValueError(f"Invalid YouTube video ID: {yt_id!r}")
    base = f"https://www.youtube.com/watch?v={yt_id}"
    if seconds is not None and seconds >= 0:
        return f"{base}&t={seconds}s"
    return base


def canonical_drive_url(file_id: str, *, seconds: int | None = None) -> str:
    if not DRIVE_ID_RE.fullmatch(file_id):
        raise ValueError(f"Invalid Google Drive file ID: {file_id!r}")
    base = f"https://drive.google.com/file/d/{file_id}/view"
    if seconds is not None and seconds >= 0:
        return f"{base}?t={format_drive_t_param(seconds)}"
    return base


# ---- Single-Colon-Safe Cloze AST & Anchors ----


def parse_cloze_ast(text: str, *, require_cloze: bool = True) -> list[ClozeNode]:
    """Parse {{1::ans::hint}} and {{c1::ans::hint}} splitting strictly on '::'."""
    nodes: list[ClozeNode] = []
    pos = 0
    span_count = 0
    n = len(text)

    while pos < n:
        open_idx = text.find("{{", pos)
        close_orphan = text.find("}}", pos)

        if close_orphan != -1 and (open_idx == -1 or close_orphan < open_idx):
            raise ClozeParseError("Unmatched closing braces '}}' in cloze text")

        if open_idx == -1:
            tail = text[pos:]
            if tail:
                nodes.append(TextRun(tail))
            break

        if open_idx > pos:
            nodes.append(TextRun(text[pos:open_idx]))

        inner_start = open_idx + 2
        close_idx = text.find("}}", inner_start)
        if close_idx == -1:
            raise ClozeParseError("Unclosed '{{' in cloze text")

        nested_idx = text.find("{{", inner_start, close_idx)
        if nested_idx != -1:
            raise ClozeParseError("Nested '{{' inside cloze span is forbidden")

        inner = text[inner_start:close_idx]
        parts = inner.split("::")
        if len(parts) < 2 or len(parts) > 3:
            raise ClozeParseError(
                f"Cloze span must contain 2 or 3 '::' segments, got {len(parts)}: {inner!r}"
            )

        idx_match = _CLOZE_INDEX_RE.fullmatch(parts[0].strip())
        if not idx_match:
            raise ClozeParseError(f"Invalid cloze index: {parts[0]!r}")
        cloze_num = int(idx_match.group(1))
        if cloze_num < 1:
            raise ClozeParseError(f"Cloze index must be >= 1, got {cloze_num}")

        answer = parts[1]
        if not answer.strip():
            raise ClozeParseError("Cloze answer cannot be empty")
        hint = parts[2] if len(parts) == 3 else ""

        nodes.append(ClozeSpan(index=cloze_num, answer=answer, hint=hint))
        span_count += 1
        pos = close_idx + 2

    if require_cloze and span_count == 0:
        raise ClozeParseError("Cloze item contains no '{{N::answer}}' blanks")
    return nodes


def render_cloze_anki(nodes: Sequence[ClozeNode]) -> str:
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, TextRun):
            parts.append(node.text)
        elif node.hint:
            parts.append(f"{{{{c{node.index}::{node.answer}::{node.hint}}}}}")
        else:
            parts.append(f"{{{{c{node.index}::{node.answer}}}}}")
    return "".join(parts)


def normalize_anchor_text(raw: str) -> str:
    collapsed = _MULTI_WS_RE.sub(" ", raw.strip().lower())
    return collapsed.strip(_EDGE_PUNCT)


def canonical_cloze_anchor(text: str) -> str:
    """Normalize Cloze text ignoring {{N:: vs {{cN:: prefixes and optional hints."""
    try:
        nodes = parse_cloze_ast(text, require_cloze=True)
    except ClozeParseError:
        return normalize_anchor_text(text)

    buf: list[str] = []
    for node in nodes:
        if isinstance(node, TextRun):
            buf.append(node.text)
        else:
            buf.append(f" __cloze_{normalize_anchor_text(node.answer)}__ ")
    return normalize_anchor_text("".join(buf))


AnchorItem: TypeAlias = ClozeItem | VignetteQA | OrderedProtocol | LocalizationChain | ComparisonRow


def compute_anchor_key(item_kind: ItemKind, item: AnchorItem) -> str:
    if item_kind == "cloze":
        assert isinstance(item, ClozeItem)
        return canonical_cloze_anchor(item.cloze_text)
    if item_kind == "vignette":
        assert isinstance(item, VignetteQA)
        return f"{normalize_anchor_text(item.stem)} || {normalize_anchor_text(item.question)}"
    if item_kind == "protocol":
        assert isinstance(item, OrderedProtocol)
        title = normalize_anchor_text(item.title)
        trigger = normalize_anchor_text(item.trigger_context)
        return f"{title} || {trigger}"
    if item_kind == "localization":
        assert isinstance(item, LocalizationChain)
        syn = normalize_anchor_text(item.syndrome_or_presentation)
        level = normalize_anchor_text(item.neuraxis_level)
        return f"{syn} || {level}"
    if item_kind == "comparison":
        assert isinstance(item, ComparisonRow)
        grp = normalize_anchor_text(item.table_group)
        ent = normalize_anchor_text(item.entity)
        return f"{grp} || {ent}"
    raise ValueError(f"Unsupported item_kind: {item_kind!r}")


def compute_item_guid(
    source_id: str,
    item_kind: ItemKind,
    anchor_key: str,
    *,
    occurrence: int = 1,
) -> str:
    validate_source_id(source_id)
    suffix = "" if occurrence <= 1 else f"#{occurrence}"
    payload = f"{source_id}|{item_kind}|{anchor_key}{suffix}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def assign_lecture_guids(pack: LectureStudyPack) -> LectureGuidIndex:
    validate_source_id(pack.source_id)
    counts: dict[tuple[ItemKind, str], int] = {}
    by_guid: dict[str, ItemIdentity] = {}

    def _assign_list(kind: ItemKind, items: Sequence[AnchorItem]) -> list[ItemIdentity]:
        result: list[ItemIdentity] = []
        for idx, item in enumerate(items):
            anchor = compute_anchor_key(kind, item)
            key = (kind, anchor)
            occ = counts.get(key, 0) + 1
            counts[key] = occ
            guid = compute_item_guid(pack.source_id, kind, anchor, occurrence=occ)
            ident = ItemIdentity(guid=guid, item_kind=kind, anchor_key=anchor, index=idx)
            result.append(ident)
            by_guid[guid] = ident
        return result

    return LectureGuidIndex(
        cloze=_assign_list("cloze", pack.cloze_items),
        vignette=_assign_list("vignette", pack.vignette_qas),
        protocol=_assign_list("protocol", pack.ordered_protocols),
        localization=_assign_list("localization", pack.localization_chains),
        comparison=_assign_list("comparison", pack.comparison_table),
        by_guid=by_guid,
    )


# ---- Timestamps, Tags & Windows Filesystem Guards ----


def parse_timestamp_seconds(ts: str) -> int:
    clean = ts.strip()
    if not clean:
        raise ValueError("Empty timestamp string")
    parts = clean.split(":")
    if len(parts) == 2:
        m_str, s_str = parts
        if not (m_str.isdigit() and s_str.isdigit()):
            raise ValueError(f"Invalid MM:SS timestamp: {ts!r}")
        minutes, secs = int(m_str), int(s_str)
        if secs > 59:
            raise ValueError(f"Seconds out of range 00-59 in timestamp: {ts!r}")
        return minutes * 60 + secs
    if len(parts) == 3:
        h_str, m_str, s_str = parts
        if not (h_str.isdigit() and m_str.isdigit() and s_str.isdigit()):
            raise ValueError(f"Invalid HH:MM:SS timestamp: {ts!r}")
        hours, minutes, secs = int(h_str), int(m_str), int(s_str)
        if minutes > 59 or secs > 59:
            raise ValueError(f"Minutes/seconds out of range 00-59 in timestamp: {ts!r}")
        return hours * 3600 + minutes * 60 + secs
    raise ValueError(f"Unsupported timestamp format: {ts!r}")


def format_timestamp_mmss(seconds: int) -> str:
    if seconds < 0:
        raise ValueError(f"Timestamp seconds must be >= 0, got {seconds}")
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_drive_t_param(seconds: int) -> str:
    if seconds < 0:
        raise ValueError(f"Timestamp seconds must be >= 0, got {seconds}")
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h{minutes}m{secs}s"
    return f"{minutes}m{secs}s"


def sanitize_item_tags(tags: Sequence[str]) -> list[str]:
    """Strip spoofed system tags and normalize whitespace for Anki/markdown consistency."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        norm = _MULTI_WS_RE.sub("_", raw.strip()).strip("_").lower()
        if not norm:
            continue
        if (
            norm.startswith("lectura_guid::")
            or norm == "needs_review"
            or norm.startswith("needs_review::")
        ):
            continue
        if norm not in seen:
            seen.add(norm)
            cleaned.append(norm)
    return cleaned


def slugify_windows(raw: str, *, max_len: int = 50, default: str = "item") -> str:
    slug = _NON_SLUG_CHARS_RE.sub("_", raw.strip().lower()).strip("._-")
    if not slug:
        slug = default
    if slug.upper() in _RESERVED_WINDOWS_NAMES:
        slug = f"{slug}_{default}"
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("._-") or default
        if slug.upper() in _RESERVED_WINDOWS_NAMES:
            slug = f"{slug[: max(1, max_len - len(default) - 1)]}_{default}"
    return slug


def guard_windows_path_length(path: pathlib.Path, *, max_path: int = 240) -> pathlib.Path:
    """Shorten long filenames keeping suffix and hash; reject impossible prefixes."""
    path_str = str(path)
    if len(path_str) <= max_path:
        return path

    parent_len = len(str(path.parent))
    suffix = path.suffix
    digest = hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:6]
    # Reserve separator + '_' + 6-char hash + suffix
    available_stem = max_path - parent_len - 1 - 1 - len(digest) - len(suffix)
    if available_stem < 4:
        raise ValueError(
            f"Directory prefix too long ({parent_len} chars) to fit within max_path={max_path}"
        )
    short_stem = path.stem[:available_stem].rstrip("._-") or "f"
    candidate = path.parent / f"{short_stem}_{digest}{suffix}"
    if len(str(candidate)) > max_path:
        raise ValueError(f"Compacted path still exceeds max_path={max_path}: {candidate}")
    return candidate
