"""Shared ExportCore: active_cache_path loader, Clean-Wins dedup, 4-source links, and conflicts."""

from __future__ import annotations

import pathlib
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from lectura.cache import ApprovalsStore, CacheStore, ManifestStore
from lectura.config import LecturaConfig, WorkspacePaths
from lectura.identity import (
    assign_lecture_guids,
    canonical_drive_url,
    canonical_youtube_url,
    extract_youtube_id,
    format_timestamp_mmss,
    parse_timestamp_seconds,
    sanitize_item_tags,
)
from lectura.schemas import (
    ApprovalRecord,
    ConfidenceLevel,
    ItemKind,
    LectureStatus,
    LectureStudyPack,
    ManifestEntry,
    SourceKind,
)
from lectura.validator import resolve_topic_bucket

_CLOZE_UNWRAP_RE = re.compile(r"\{\{(?:c?\d+::)?([^:}]+)(?:::[^}]*)?\}\}")
_DRUG_SYNONYMS: dict[str, str] = {
    "tenecteplase": "tenecteplase",
    "tnk": "tenecteplase",
    "alteplase": "alteplase",
    "rtpa": "alteplase",
    "tpa": "alteplase",
    "lorazepam": "lorazepam",
    "midazolam": "midazolam",
    "diazepam": "diazepam",
    "levetiracetam": "levetiracetam",
    "fosphenytoin": "fosphenytoin",
    "valproate": "valproate",
    "mannitol": "mannitol",
    "nimodipine": "nimodipine",
    "methylprednisolone": "methylprednisolone",
    "aspirin": "aspirin",
    "clopidogrel": "clopidogrel",
}
_DRUG_DOSE_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(_DRUG_SYNONYMS, key=len, reverse=True)) + r")"
    r"[^.;\n]{0,45}?\b(\d+(?:\.\d+)?)\s*(mg/kg|g/kg|mcg/kg|mg|mcg|g)\b",
    re.IGNORECASE,
)
_BP_TARGET_RE = re.compile(
    r"\b(?:sbp|systolic\s*bp|blood\s*pressure|bp)\b[^.;\n]{0,20}?"
    r"(\d{2,3}/\d{2,3})\s*mmhg\b",
    re.IGNORECASE,
)
_THROMBOLYSIS_WINDOW_RE = re.compile(
    r"\b(?:alteplase|tenecteplase|tnk|tpa|ivt|thrombolysis)\b"
    r"[^.;\n]{0,40}?\b(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b",
    re.IGNORECASE,
)
_ICP_THRESHOLD_RE = re.compile(
    r"\b(?:icp|intracranial\s+pressure)\b[^.;\n]{0,20}?(\d+(?:\.\d+)?)\s*mmhg\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class SourceLink:
    source_id: str
    source_kind: SourceKind
    url: str
    label: str
    timestamp: str
    seconds: int

    def markdown(self) -> str:
        return f"[{self.label}]({self.url})" if self.url else self.label


@dataclass(slots=True)
class ResolvedCloze:
    guid: str
    anchor_key: str
    source_id: str
    topic_bucket: str
    cloze_text: str
    extra_detail: str
    evidence_quote: str
    source_modality: str
    timestamp: str
    linked_visual_timestamp: str
    tags: list[str]
    confidence: ConfidenceLevel
    is_approved_override: bool
    source_link: SourceLink
    secondary_guids: list[str] = field(default_factory=list)
    secondary_links: list[SourceLink] = field(default_factory=list)
    is_duplicate: bool = False
    duplicate_of_guid: str = ""
    duplicate_of_label: str = ""


@dataclass(slots=True)
class ResolvedVignette:
    guid: str
    anchor_key: str
    source_id: str
    topic_bucket: str
    stem: str
    question: str
    answer: str
    localization_and_rationale: str
    evidence_quote: str
    source_modality: str
    timestamp: str
    linked_visual_timestamp: str
    tags: list[str]
    confidence: ConfidenceLevel
    is_approved_override: bool
    source_link: SourceLink
    secondary_guids: list[str] = field(default_factory=list)
    secondary_links: list[SourceLink] = field(default_factory=list)
    is_duplicate: bool = False
    duplicate_of_guid: str = ""
    duplicate_of_label: str = ""


@dataclass(slots=True)
class ResolvedProtocol:
    guid: str
    anchor_key: str
    source_id: str
    topic_bucket: str
    title: str
    trigger_context: str
    steps: list[str]
    evidence_quote: str
    timestamp: str
    tags: list[str]
    confidence: ConfidenceLevel
    is_approved_override: bool
    source_link: SourceLink
    secondary_guids: list[str] = field(default_factory=list)
    secondary_links: list[SourceLink] = field(default_factory=list)
    is_duplicate: bool = False
    duplicate_of_guid: str = ""
    duplicate_of_label: str = ""


@dataclass(slots=True)
class ResolvedLocalization:
    guid: str
    anchor_key: str
    source_id: str
    topic_bucket: str
    syndrome_or_presentation: str
    affected_structures: str
    neuraxis_level: str
    vascular_or_anatomic_correlate: str
    key_rule_in_out: str
    evidence_quote: str
    timestamp: str
    tags: list[str]
    confidence: ConfidenceLevel
    is_approved_override: bool
    source_link: SourceLink
    secondary_guids: list[str] = field(default_factory=list)
    secondary_links: list[SourceLink] = field(default_factory=list)
    is_duplicate: bool = False
    duplicate_of_guid: str = ""
    duplicate_of_label: str = ""


@dataclass(slots=True)
class ResolvedComparison:
    guid: str
    anchor_key: str
    source_id: str
    topic_bucket: str
    table_group: str
    entity: str
    localization_or_mechanism: str
    hallmark_features: str
    workup_and_imaging: str
    management_and_pitfalls: str
    evidence_quote: str
    source_modality: str
    timestamp: str
    confidence: ConfidenceLevel
    is_approved_override: bool
    source_link: SourceLink
    secondary_guids: list[str] = field(default_factory=list)
    secondary_links: list[SourceLink] = field(default_factory=list)
    is_duplicate: bool = False
    duplicate_of_guid: str = ""
    duplicate_of_label: str = ""


@dataclass(slots=True)
class ResolvedLecture:
    entry: ManifestEntry
    pack: LectureStudyPack
    topic_bucket: str
    free_text_gated: bool
    pending_quarantine_count: int
    clozes: list[ResolvedCloze] = field(default_factory=list)
    vignettes: list[ResolvedVignette] = field(default_factory=list)
    protocols: list[ResolvedProtocol] = field(default_factory=list)
    localizations: list[ResolvedLocalization] = field(default_factory=list)
    comparisons: list[ResolvedComparison] = field(default_factory=list)


@dataclass(slots=True)
class ConflictCitation:
    source_id: str
    lecture_title: str
    topic_bucket: str
    value_text: str
    context_quote: str
    timestamp: str


@dataclass(slots=True)
class ClinicalConflict:
    entity_key: str
    topic_bucket: str
    unit_kind: str
    distinct_values: list[str]
    citations: list[ConflictCitation]


@dataclass(slots=True)
class ExportDataset:
    lectures: list[ResolvedLecture] = field(default_factory=list)
    conflicts: list[ClinicalConflict] = field(default_factory=list)
    rejected_guids: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


def format_source_link(entry: ManifestEntry, timestamp: str) -> SourceLink:
    """Format verified, injection-safe timestamped links across all 4 source kinds."""
    try:
        secs = parse_timestamp_seconds(timestamp)
    except ValueError:
        secs = 0
    ts_label = format_timestamp_mmss(secs)

    if entry.source_kind == "youtube_url":
        yt_id = (
            entry.source_id.removeprefix("yt_")
            if entry.source_id.startswith("yt_")
            else (extract_youtube_id(entry.canonical_url) or "")
        )
        try:
            url = canonical_youtube_url(yt_id, seconds=secs)
        except ValueError:
            url = ""
        return SourceLink(
            source_id=entry.source_id,
            source_kind=entry.source_kind,
            url=url,
            label=f"YouTube @ {ts_label}",
            timestamp=ts_label,
            seconds=secs,
        )

    if entry.source_kind in {"google_drive_video", "google_drive_audio"}:
        drive_id = entry.drive_file_id or entry.source_id.removeprefix("gdrive_")
        fname = entry.source_filename or entry.label or entry.source_id
        try:
            url = canonical_drive_url(drive_id, seconds=secs)
        except ValueError:
            url = ""
        return SourceLink(
            source_id=entry.source_id,
            source_kind=entry.source_kind,
            url=url,
            label=f"{fname} @ {ts_label}",
            timestamp=ts_label,
            seconds=secs,
        )

    local_name = (
        pathlib.Path(entry.local_path).name
        if entry.local_path
        else (entry.source_filename or entry.source_id)
    )
    return SourceLink(
        source_id=entry.source_id,
        source_kind="local_file",
        url="",
        label=f"[Local: {local_name} @ {ts_label}]",
        timestamp=ts_label,
        seconds=secs,
    )


def _split_protocol_steps_override(raw: str) -> list[str]:
    sep = "\n" if "\n" in raw else ";"
    steps = [s.strip() for s in raw.split(sep) if s.strip()]
    return steps or [raw.strip()]


def _should_drop_item(
    guid: str,
    item_kind: ItemKind,
    anchor_key: str,
    approvals: dict[str, ApprovalRecord],
    rejected_anchors: set[tuple[ItemKind, str]],
) -> tuple[bool, ApprovalRecord | None]:
    rec = approvals.get(guid)
    if rec is not None:
        if rec.decision == "rejected":
            return True, rec
        return False, rec
    if (item_kind, anchor_key) in rejected_anchors:
        return True, None
    return False, None


def _dedup_item_list(
    items: Sequence[
        ResolvedCloze
        | ResolvedVignette
        | ResolvedProtocol
        | ResolvedLocalization
        | ResolvedComparison
    ],
    kind: ItemKind,
    title_by_sid: dict[str, str],
) -> None:
    grouped: dict[
        tuple[ItemKind, str],
        list[
            ResolvedCloze
            | ResolvedVignette
            | ResolvedProtocol
            | ResolvedLocalization
            | ResolvedComparison
        ],
    ] = defaultdict(list)
    for item in items:
        grouped[(kind, item.anchor_key)].append(item)

    for group in grouped.values():
        if len(group) < 2:
            continue
        # Clean-Wins precedence: first clean ("high"/"medium") beats earlier quarantined items
        winner_idx = 0
        for idx, candidate in enumerate(group):
            if candidate.confidence in {"high", "medium"}:
                winner_idx = idx
                break

        winner = group[winner_idx]
        winner_title = title_by_sid.get(winner.source_id, winner.source_id)
        for idx, other in enumerate(group):
            if idx == winner_idx:
                continue
            if other.guid not in winner.secondary_guids:
                winner.secondary_guids.append(other.guid)
            winner.secondary_links.append(other.source_link)
            other.is_duplicate = True
            other.duplicate_of_guid = winner.guid
            other.duplicate_of_label = f"{winner_title} ({winner.source_id})"


def _canonical_number(raw: str) -> str:
    try:
        val = float(raw)
    except ValueError:
        return raw.strip()
    if val.is_integer():
        return str(int(val))
    return f"{val:g}"


def _extract_clinical_assertions(text: str) -> list[tuple[str, str, str]]:
    """Return list of (entity_key, unit_kind, canonical_value_label) pairs from clinical prose."""
    hits: list[tuple[str, str, str]] = []
    for m in _DRUG_DOSE_RE.finditer(text):
        drug = _DRUG_SYNONYMS[m.group(1).lower()]
        num = _canonical_number(m.group(2))
        unit = m.group(3).lower()
        hits.append((drug, unit, f"{num} {unit}"))

    for m in _BP_TARGET_RE.finditer(text):
        bp = m.group(1)
        hits.append(("blood_pressure_target", "mmHg", f"{bp} mmHg"))

    for m in _THROMBOLYSIS_WINDOW_RE.finditer(text):
        hrs = _canonical_number(m.group(1))
        hits.append(("thrombolysis_window", "hours", f"{hrs} hours"))

    for m in _ICP_THRESHOLD_RE.finditer(text):
        val = _canonical_number(m.group(1))
        hits.append(("icp_threshold", "mmHg", f"{val} mmHg"))

    return hits


def detect_clinical_conflicts(lectures: Sequence[ResolvedLecture]) -> list[ClinicalConflict]:
    """Deterministically surface conflicting clinical doses/cutoffs across lectures."""
    if len(lectures) < 2:
        return []

    buckets: dict[tuple[str, str, str], list[ConflictCitation]] = defaultdict(list)

    for lec in lectures:
        sid = lec.entry.source_id
        title = lec.pack.title or lec.entry.label or sid
        topic = lec.topic_bucket
        candidate_texts: list[tuple[str, str]] = []

        for c in lec.clozes:
            if c.is_duplicate or c.confidence == "needs_verify":
                continue
            plain = _CLOZE_UNWRAP_RE.sub(r"\1", c.cloze_text)
            candidate_texts.append((c.timestamp, f"{plain} {c.evidence_quote}"))

        for p in lec.protocols:
            if p.is_duplicate or p.confidence == "needs_verify":
                continue
            candidate_texts.append(
                (p.timestamp, f"{p.title}: {p.trigger_context}. " + "; ".join(p.steps))
            )

        for row in lec.comparisons:
            if row.is_duplicate or row.confidence == "needs_verify":
                continue
            candidate_texts.append((row.timestamp, f"{row.entity}: {row.management_and_pitfalls}"))

        for v in lec.vignettes:
            if v.is_duplicate or v.confidence == "needs_verify":
                continue
            candidate_texts.append((v.timestamp, f"{v.question} {v.answer}"))

        if not lec.free_text_gated:
            for rule in lec.pack.clinical_rules_cutoffs_and_trials:
                candidate_texts.append(("00:00", rule))

        for ts, snippet in candidate_texts:
            for entity_key, unit_kind, canonical_val in _extract_clinical_assertions(snippet):
                buckets[(topic, entity_key, unit_kind)].append(
                    ConflictCitation(
                        source_id=sid,
                        lecture_title=title,
                        topic_bucket=topic,
                        value_text=canonical_val,
                        context_quote=snippet.strip()[:180],
                        timestamp=ts,
                    )
                )

    conflicts: list[ClinicalConflict] = []
    for (topic, entity_key, unit_kind), citations in sorted(buckets.items()):
        distinct_sids = {cit.source_id for cit in citations}
        distinct_vals = sorted({cit.value_text for cit in citations})
        if len(distinct_sids) >= 2 and len(distinct_vals) >= 2:
            # Keep one representative citation per (source_id, value_text)
            seen_pair: set[tuple[str, str]] = set()
            dedup_cits: list[ConflictCitation] = []
            for cit in citations:
                pair = (cit.source_id, cit.value_text)
                if pair not in seen_pair:
                    seen_pair.add(pair)
                    dedup_cits.append(cit)
            conflicts.append(
                ClinicalConflict(
                    entity_key=entity_key,
                    topic_bucket=topic,
                    unit_kind=unit_kind,
                    distinct_values=distinct_vals,
                    citations=dedup_cits,
                )
            )
    return conflicts


def build_export_dataset(
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    topic_filter: str = "",
) -> ExportDataset:
    """Load strictly via active_cache_path, apply approvals, dedup Clean-Wins, detect conflicts."""
    manifest = ManifestStore(paths.state_dir).load()
    approvals = ApprovalsStore(paths.state_dir).load()
    cache_store = CacheStore(paths.cache_dir)

    allowed_topics: set[str] = set()
    if topic_filter.strip():
        for raw_topic in topic_filter.split(","):
            tok = raw_topic.strip()
            if tok:
                resolved_tok, _ = resolve_topic_bucket(tok, "", config)
                allowed_topics.add(resolved_tok)

    rejected_anchors: set[tuple[ItemKind, str]] = {
        (rec.item_kind, rec.anchor_key) for rec in approvals.values() if rec.decision == "rejected"
    }
    rejected_guids: set[str] = {
        rec.guid for rec in approvals.values() if rec.decision == "rejected"
    }

    dataset = ExportDataset(rejected_guids=rejected_guids)
    title_by_sid: dict[str, str] = {}

    all_clozes: list[ResolvedCloze] = []
    all_vignettes: list[ResolvedVignette] = []
    all_protocols: list[ResolvedProtocol] = []
    all_localizations: list[ResolvedLocalization] = []
    all_comparisons: list[ResolvedComparison] = []

    ordered_entries = sorted(manifest.values(), key=lambda e: (e.playlist_index, e.source_id))
    for entry in ordered_entries:
        if entry.status not in {LectureStatus.VALIDATED, LectureStatus.EXPORTED}:
            continue
        if not entry.active_cache_path:
            dataset.warnings.append(
                f"Manifest entry {entry.source_id} is {entry.status} with empty active_cache_path."
            )
            continue

        env = cache_store.load(pathlib.Path(entry.active_cache_path))
        if env is None:
            dataset.warnings.append(
                f"Failed loading active_cache_path for {entry.source_id}: {entry.active_cache_path}"
            )
            continue

        pack = env.pack
        topic, _ = resolve_topic_bucket(pack.topic_bucket, entry.section_tag, config)
        if allowed_topics and topic not in allowed_topics:
            continue

        guid_idx = assign_lecture_guids(pack)
        title_by_sid[entry.source_id] = pack.title or entry.label or entry.source_id

        r_clozes: list[ResolvedCloze] = []
        r_vignettes: list[ResolvedVignette] = []
        r_protocols: list[ResolvedProtocol] = []
        r_localizations: list[ResolvedLocalization] = []
        r_comparisons: list[ResolvedComparison] = []

        structured_total = 0
        pending_quarantine = 0

        for idx, item in enumerate(pack.cloze_items):
            ident = guid_idx.cloze[idx]
            drop, rec = _should_drop_item(
                ident.guid, "cloze", ident.anchor_key, approvals, rejected_anchors
            )
            if drop:
                rejected_guids.add(ident.guid)
                continue
            structured_total += 1
            conf = item.confidence
            text = item.cloze_text
            extra = item.extra_detail
            is_override = False
            if rec is not None and rec.decision == "approved":
                conf = "high"
                if rec.override_text.strip():
                    text = rec.override_text.strip()
                    is_override = True
                if rec.override_extra.strip():
                    extra = rec.override_extra.strip()
                    is_override = True
            if conf == "needs_verify":
                pending_quarantine += 1
            rc = ResolvedCloze(
                guid=ident.guid,
                anchor_key=ident.anchor_key,
                source_id=entry.source_id,
                topic_bucket=topic,
                cloze_text=text,
                extra_detail=extra,
                evidence_quote=item.evidence_quote,
                source_modality=item.source_modality,
                timestamp=item.timestamp,
                linked_visual_timestamp=item.linked_visual_timestamp,
                tags=sanitize_item_tags(item.tags),
                confidence=conf,
                is_approved_override=is_override,
                source_link=format_source_link(entry, item.timestamp),
            )
            r_clozes.append(rc)
            all_clozes.append(rc)

        for idx, v_item in enumerate(pack.vignette_qas):
            ident = guid_idx.vignette[idx]
            drop, rec = _should_drop_item(
                ident.guid, "vignette", ident.anchor_key, approvals, rejected_anchors
            )
            if drop:
                rejected_guids.add(ident.guid)
                continue
            structured_total += 1
            conf = v_item.confidence
            answer = v_item.answer
            rationale = v_item.localization_and_rationale
            is_override = False
            if rec is not None and rec.decision == "approved":
                conf = "high"
                if rec.override_text.strip():
                    answer = rec.override_text.strip()
                    is_override = True
                if rec.override_extra.strip():
                    rationale = rec.override_extra.strip()
                    is_override = True
            if conf == "needs_verify":
                pending_quarantine += 1
            rv = ResolvedVignette(
                guid=ident.guid,
                anchor_key=ident.anchor_key,
                source_id=entry.source_id,
                topic_bucket=topic,
                stem=v_item.stem,
                question=v_item.question,
                answer=answer,
                localization_and_rationale=rationale,
                evidence_quote=v_item.evidence_quote,
                source_modality=v_item.source_modality,
                timestamp=v_item.timestamp,
                linked_visual_timestamp=v_item.linked_visual_timestamp,
                tags=sanitize_item_tags(v_item.tags),
                confidence=conf,
                is_approved_override=is_override,
                source_link=format_source_link(entry, v_item.timestamp),
            )
            r_vignettes.append(rv)
            all_vignettes.append(rv)

        for idx, p_item in enumerate(pack.ordered_protocols):
            ident = guid_idx.protocol[idx]
            drop, rec = _should_drop_item(
                ident.guid, "protocol", ident.anchor_key, approvals, rejected_anchors
            )
            if drop:
                rejected_guids.add(ident.guid)
                continue
            structured_total += 1
            conf = p_item.confidence
            steps = list(p_item.steps)
            trigger = p_item.trigger_context
            is_override = False
            if rec is not None and rec.decision == "approved":
                conf = "high"
                if rec.override_text.strip():
                    steps = _split_protocol_steps_override(rec.override_text)
                    is_override = True
                if rec.override_extra.strip():
                    trigger = rec.override_extra.strip()
                    is_override = True
            if conf == "needs_verify":
                pending_quarantine += 1
            rp = ResolvedProtocol(
                guid=ident.guid,
                anchor_key=ident.anchor_key,
                source_id=entry.source_id,
                topic_bucket=topic,
                title=p_item.title,
                trigger_context=trigger,
                steps=steps,
                evidence_quote=p_item.evidence_quote,
                timestamp=p_item.timestamp,
                tags=sanitize_item_tags(p_item.tags),
                confidence=conf,
                is_approved_override=is_override,
                source_link=format_source_link(entry, p_item.timestamp),
            )
            r_protocols.append(rp)
            all_protocols.append(rp)

        for idx, l_item in enumerate(pack.localization_chains):
            ident = guid_idx.localization[idx]
            drop, rec = _should_drop_item(
                ident.guid, "localization", ident.anchor_key, approvals, rejected_anchors
            )
            if drop:
                rejected_guids.add(ident.guid)
                continue
            structured_total += 1
            conf = l_item.confidence
            structures = l_item.affected_structures
            rule_in_out = l_item.key_rule_in_out
            is_override = False
            if rec is not None and rec.decision == "approved":
                conf = "high"
                if rec.override_text.strip():
                    structures = rec.override_text.strip()
                    is_override = True
                if rec.override_extra.strip():
                    rule_in_out = rec.override_extra.strip()
                    is_override = True
            if conf == "needs_verify":
                pending_quarantine += 1
            rl = ResolvedLocalization(
                guid=ident.guid,
                anchor_key=ident.anchor_key,
                source_id=entry.source_id,
                topic_bucket=topic,
                syndrome_or_presentation=l_item.syndrome_or_presentation,
                affected_structures=structures,
                neuraxis_level=l_item.neuraxis_level,
                vascular_or_anatomic_correlate=l_item.vascular_or_anatomic_correlate,
                key_rule_in_out=rule_in_out,
                evidence_quote=l_item.evidence_quote,
                timestamp=l_item.timestamp,
                tags=sanitize_item_tags(l_item.tags),
                confidence=conf,
                is_approved_override=is_override,
                source_link=format_source_link(entry, l_item.timestamp),
            )
            r_localizations.append(rl)
            all_localizations.append(rl)

        for idx, c_item in enumerate(pack.comparison_table):
            ident = guid_idx.comparison[idx]
            drop, rec = _should_drop_item(
                ident.guid, "comparison", ident.anchor_key, approvals, rejected_anchors
            )
            if drop:
                rejected_guids.add(ident.guid)
                continue
            structured_total += 1
            conf = c_item.confidence
            mgmt = c_item.management_and_pitfalls
            hallmark = c_item.hallmark_features
            is_override = False
            if rec is not None and rec.decision == "approved":
                conf = "high"
                if rec.override_text.strip():
                    mgmt = rec.override_text.strip()
                    is_override = True
                if rec.override_extra.strip():
                    hallmark = rec.override_extra.strip()
                    is_override = True
            if conf == "needs_verify":
                pending_quarantine += 1
            rcmp = ResolvedComparison(
                guid=ident.guid,
                anchor_key=ident.anchor_key,
                source_id=entry.source_id,
                topic_bucket=topic,
                table_group=c_item.table_group,
                entity=c_item.entity,
                localization_or_mechanism=c_item.localization_or_mechanism,
                hallmark_features=hallmark,
                workup_and_imaging=c_item.workup_and_imaging,
                management_and_pitfalls=mgmt,
                evidence_quote=c_item.evidence_quote,
                source_modality=c_item.source_modality,
                timestamp=c_item.timestamp,
                confidence=conf,
                is_approved_override=is_override,
                source_link=format_source_link(entry, c_item.timestamp),
            )
            r_comparisons.append(rcmp)
            all_comparisons.append(rcmp)

        needs_vis = entry.needs_visual_review or pack.needs_visual_review
        free_text_gated = bool(
            needs_vis or (structured_total > 0 and pending_quarantine * 2 > structured_total)
        )

        dataset.lectures.append(
            ResolvedLecture(
                entry=entry,
                pack=pack,
                topic_bucket=topic,
                free_text_gated=free_text_gated,
                pending_quarantine_count=pending_quarantine,
                clozes=r_clozes,
                vignettes=r_vignettes,
                protocols=r_protocols,
                localizations=r_localizations,
                comparisons=r_comparisons,
            )
        )

    _dedup_item_list(all_clozes, "cloze", title_by_sid)
    _dedup_item_list(all_vignettes, "vignette", title_by_sid)
    _dedup_item_list(all_protocols, "protocol", title_by_sid)
    _dedup_item_list(all_localizations, "localization", title_by_sid)
    _dedup_item_list(all_comparisons, "comparison", title_by_sid)

    dataset.conflicts = detect_clinical_conflicts(dataset.lectures)
    return dataset
