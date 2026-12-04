"""Canonical flat Schema 1.0 contracts and local persistence state models."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from lectura import SCHEMA_VERSION

SourceKind = Literal["youtube_url", "google_drive_video", "google_drive_audio", "local_file"]
SourceModality = Literal[
    "narration",
    "slide_text",
    "neuroimaging",
    "eeg_emg",
    "table_diagram",
    "combined",
]
VisualType = Literal["neuroimaging", "eeg_emg", "slide_table", "pathway_diagram", "algorithm"]
ConfidenceLevel = Literal["high", "medium", "needs_verify"]
ItemKind = Literal["cloze", "vignette", "protocol", "localization", "comparison"]
SourceEngine = Literal["ai_studio", "gemini_task", "manual_json"]


class LectureStatus(StrEnum):
    PENDING = "PENDING"
    TRANSCRIBED = "TRANSCRIBED"
    REPAIR_NEEDED = "REPAIR_NEEDED"
    VALIDATED = "VALIDATED"
    EXPORTED = "EXPORTED"
    FAILED_PERMANENT = "FAILED_PERMANENT"


# ---- Gemini-Facing Flat Schema 1.0 Models (Zero Defaults, All Properties Required) ----


class OutlineSection(BaseModel):
    timestamp: str = Field(description="MM:SS or HH:MM:SS timestamp where section starts.")
    heading: str = Field(description="Concise clinical section heading.")
    key_points: list[str] = Field(description="Key bullet takeaways; [] if none.")


class LocalizationChain(BaseModel):
    syndrome_or_presentation: str = Field(description="Clinical syndrome or exam presentation.")
    affected_structures: str = Field(description="Involved tracts, nuclei, or cortical areas.")
    neuraxis_level: str = Field(description="Neuraxis level (must be non-empty).")
    vascular_or_anatomic_correlate: str = Field(
        description="Vascular territory or anatomic compartment; '' if non-vascular."
    )
    key_rule_in_out: str = Field(description="Exam sign that rules this localization in or out.")
    evidence_quote: str = Field(description="Verbatim supporting quote from lecture.")
    timestamp: str = Field(description="MM:SS or HH:MM:SS timestamp.")
    tags: list[str] = Field(description="Clean clinical tags; [] if none.")
    confidence: ConfidenceLevel = Field(description="Grounding confidence level.")


class OrderedProtocol(BaseModel):
    title: str = Field(description="Protocol or diagnostic algorithm name.")
    trigger_context: str = Field(description="Clinical threshold/scenario initiating steps.")
    steps: list[str] = Field(description="Ordered sequential clinical action steps.")
    evidence_quote: str = Field(description="Verbatim supporting quote from lecture.")
    timestamp: str = Field(description="MM:SS or HH:MM:SS timestamp.")
    tags: list[str] = Field(description="Clean clinical tags; [] if none.")
    confidence: ConfidenceLevel = Field(description="Grounding confidence level.")


class ComparisonRow(BaseModel):
    table_group: str = Field(description="Comparison table topic title.")
    entity: str = Field(description="Disease, drug, syndrome, or diagnostic entity.")
    localization_or_mechanism: str = Field(description="Anatomic site or pathophysiology.")
    hallmark_features: str = Field(description="Distinguishing clinical signs/features.")
    workup_and_imaging: str = Field(description="Key labs, imaging, or electrophysiology.")
    management_and_pitfalls: str = Field(description="First-line management and high-yield traps.")
    evidence_quote: str = Field(description="Verbatim supporting quote from lecture or slide.")
    source_modality: SourceModality = Field(description="Evidence source modality.")
    timestamp: str = Field(description="MM:SS or HH:MM:SS timestamp.")
    confidence: ConfidenceLevel = Field(description="Grounding confidence level.")


class VisualAnchor(BaseModel):
    timestamp: str = Field(description="MM:SS or HH:MM:SS timestamp of visual frame.")
    visual_type: VisualType = Field(description="Category of visual teaching frame.")
    summary: str = Field(description="Concise clinical interpretation of the visual.")
    needs_highres_zoom: bool = Field(description="True if trace/scan is blurry or small.")


class ClozeItem(BaseModel):
    cloze_text: str = Field(description="Valid single-colon-safe Cloze string using {{1::ans}}.")
    extra_detail: str = Field(description="Brief pathophysiology or context; '' if none.")
    evidence_quote: str = Field(description="Verbatim quote supporting the cloze fact.")
    source_modality: SourceModality = Field(description="Evidence source modality.")
    timestamp: str = Field(description="MM:SS or HH:MM:SS timestamp.")
    linked_visual_timestamp: str = Field(description="Related visual frame timestamp or ''.")
    tags: list[str] = Field(description="Clean clinical tags; [] if none.")
    confidence: ConfidenceLevel = Field(description="Grounding confidence level.")


class VignetteQA(BaseModel):
    stem: str = Field(description="Short board-style clinical vignette.")
    question: str = Field(description="Focused diagnostic or management question.")
    answer: str = Field(description="Direct, precise answer.")
    localization_and_rationale: str = Field(description="Concise localization and explanation.")
    evidence_quote: str = Field(description="Verbatim quote supporting the answer.")
    source_modality: SourceModality = Field(description="Evidence source modality.")
    timestamp: str = Field(description="MM:SS or HH:MM:SS timestamp.")
    linked_visual_timestamp: str = Field(description="Related visual frame timestamp or ''.")
    tags: list[str] = Field(description="Clean clinical tags; [] if none.")
    confidence: ConfidenceLevel = Field(description="Grounding confidence level.")


class LectureStudyPack(BaseModel):
    schema_version: Literal["1.0"] = Field(description="Must be exact string '1.0'.")
    source_kind: SourceKind = Field(description="Origin media type.")
    source_id: str = Field(description="Canonical source_id echoed from input.")
    source_filename: str = Field(description="Exact Drive/local filename or '' for YouTube.")
    title: str = Field(description="Clean descriptive lecture title.")
    speaker: str = Field(description="Lecturer name or '' if unknown.")
    topic_bucket: str = Field(description="Snake_case neurology subspecialty bucket.")
    executive_summary: str = Field(description="Concise high-yield lecture overview.")
    needs_visual_review: bool = Field(
        description="True only when frames themselves were blurry/unreadable."
    )
    visual_review_reason: str = Field(description="Timestamps/reason if true, else ''.")
    outline: list[OutlineSection] = Field(description="Chronological lecture outline; [] if none.")
    clinical_rules_cutoffs_and_trials: list[str] = Field(
        description="Named clinical trials, scoring systems, and cutoffs; [] if none."
    )
    localization_chains: list[LocalizationChain] = Field(
        description="Structured neuroanatomy localization chains; [] if none."
    )
    ordered_protocols: list[OrderedProtocol] = Field(
        description="Sequential emergency/clinical algorithms; [] if none."
    )
    comparison_table: list[ComparisonRow] = Field(
        description="Structured differential/comparison rows; [] if none."
    )
    visual_anchors: list[VisualAnchor] = Field(
        description="Notable neuroimaging, EEG/EMG, and slide frames; [] if none."
    )
    clinical_pearls_and_pitfalls: list[str] = Field(
        description="High-yield board pearls and common errors; [] if none."
    )
    cloze_items: list[ClozeItem] = Field(description="Atomic Cloze flashcards; [] if none.")
    vignette_qas: list[VignetteQA] = Field(
        description="Board-style clinical vignettes; [] if none."
    )


_STRIP_META_KEYS: frozenset[str] = frozenset(
    {"$defs", "$schema", "title", "default", "additionalProperties"}
)


def _inline_schema_node(
    node: Any,
    defs: dict[str, Any],
    seen_refs: tuple[str, ...] = (),
) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            ref = node["$ref"]
            if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
                raise ValueError(f"Unsupported $ref format in schema: {ref!r}")
            ref_name = ref.split("#/$defs/", 1)[1]
            if ref_name in seen_refs:
                raise ValueError(f"Cyclic $ref detected while inlining schema: {ref_name!r}")
            resolved = _inline_schema_node(defs[ref_name], defs, (*seen_refs, ref_name))
            return resolved

        out: dict[str, Any] = {}
        for key, val in node.items():
            if key in _STRIP_META_KEYS:
                continue
            if key == "const":
                # AI Studio Structured Output rejects "const"; convert to single-value enum
                out["enum"] = [val]
                if "type" not in out and isinstance(val, str):
                    out["type"] = "string"
                continue
            if key == "properties" and isinstance(val, dict):
                out["properties"] = {
                    prop_name: _inline_schema_node(prop_schema, defs, seen_refs)
                    for prop_name, prop_schema in val.items()
                }
                continue
            out[key] = _inline_schema_node(val, defs, seen_refs)
        return out

    if isinstance(node, list):
        return [_inline_schema_node(item, defs, seen_refs) for item in node]

    return node


def inlined_study_pack_json_schema() -> dict[str, Any]:
    """Return a clean, $defs/$ref/const-free Schema 1.0 dict for Google AI Studio."""
    raw = LectureStudyPack.model_json_schema()
    defs = raw.pop("$defs", {})
    inlined = _inline_schema_node(raw, defs)
    if not isinstance(inlined, dict):
        raise TypeError("Expected root JSON Schema to be a JSON object")
    return inlined


# ---- Local State Models (NOT Sent to Gemini) ----


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    source_kind: SourceKind
    canonical_url: str = ""
    drive_file_id: str = ""
    source_filename: str = ""
    local_path: str = ""
    playlist_index: int
    label: str = ""
    section_tag: str = ""
    duration_sec: int | None = None
    status: LectureStatus = LectureStatus.PENDING
    needs_visual_review: bool = False
    visual_review_reason: str = ""
    pending_repair: bool = False
    active_engine: Literal["", "ai_studio", "gemini_task", "manual_json"] = ""
    active_model: str = ""
    active_cache_path: str = ""
    transcript_path: str = ""
    repair_prompt_path: str = ""
    error: str = ""
    validation_warnings: list[str] = Field(default_factory=list)
    imported_at: str = ""
    last_exported_at: str = ""


class ApprovalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guid: str
    item_kind: ItemKind
    anchor_key: str
    decision: Literal["approved", "rejected"]
    override_text: str = ""
    override_extra: str = ""
    quarantine_reasons: list[str] = Field(default_factory=list)
    source: Literal["cli", "mobile_checklist"] = "cli"
    reviewed_at: str


class CacheEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str
    prompt_version: str
    content_sha256: str
    source_engine: SourceEngine
    model: str
    imported_at: str
    origin_file: str = ""
    pack: LectureStudyPack


class SessionState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_source_id: str = ""
    last_sync_at: str = ""
    processed_inbox_hashes: dict[str, str] = Field(default_factory=dict)
    inbox_stat_candidates: dict[str, list[int]] = Field(default_factory=dict)
    ai_studio_stat_cache: dict[str, str] = Field(default_factory=dict)
    checklist_hashes: dict[str, str] = Field(default_factory=dict)
    last_approvals_digest: str = ""


class ExportedAnkiNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guid: str
    notetype: str
    deck: str
    front_or_text: str
    back_or_extra: str
    tags: list[str] = Field(default_factory=list)
    secondary_guids: list[str] = Field(default_factory=list)


class AnkiOutboxState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pending: bool = False
    last_attempt_at: str = ""
    last_error: str = ""
    topic_filter: str = ""
    pending_guids: list[str] = Field(default_factory=list)
    auto_sync: bool = False
    queued_notes: list[ExportedAnkiNote] = Field(default_factory=list)


__all__ = [
    "SCHEMA_VERSION",
    "AnkiOutboxState",
    "ApprovalRecord",
    "CacheEnvelope",
    "ClozeItem",
    "ComparisonRow",
    "ConfidenceLevel",
    "ExportedAnkiNote",
    "ItemKind",
    "LectureStatus",
    "LectureStudyPack",
    "LocalizationChain",
    "ManifestEntry",
    "OrderedProtocol",
    "OutlineSection",
    "SessionState",
    "SourceEngine",
    "SourceKind",
    "SourceModality",
    "VignetteQA",
    "VisualAnchor",
    "VisualType",
    "inlined_study_pack_json_schema",
]
