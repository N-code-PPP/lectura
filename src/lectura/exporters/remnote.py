"""RemNote Markdown exporter with single-pass full-delimiter AST sanitizer."""

from __future__ import annotations

import pathlib
import re
from collections import defaultdict
from dataclasses import dataclass, field

from lectura.cache import write_if_changed
from lectura.config import LecturaConfig
from lectura.exporters.core import (
    ExportDataset,
    ResolvedCloze,
    ResolvedComparison,
    ResolvedLecture,
    ResolvedLocalization,
    ResolvedProtocol,
    ResolvedVignette,
    SourceLink,
)
from lectura.identity import (
    ClozeParseError,
    ClozeSpan,
    guard_windows_path_length,
    parse_cloze_ast,
    slugify_windows,
)

# Exhaustive RemNote flashcard/card-syntax delimiters (longest-first).
# Single-character prose operators (`:`, `;`, `<`, `>`, `=`, `{`, `}`) are intentionally
# excluded so clinical values like `1:1000`, `< 4.5h`, `> 5m`, and `CPP = MAP - ICP` survive.
REMNOTE_DELIM_RE: re.Pattern[str] = re.compile(
    r"\{\(\{"
    r"|\}\)\}"
    r"|\{\{"
    r"|\}\}"
    r"|::>"
    r"|::<"
    r"|:>>"
    r"|:<<"
    r"|;;>"
    r"|;;<"
    r"|;>>"
    r"|;<<"
    r"|>>>"
    r"|<<<"
    r"|>>="
    r"|<><"
    r"|:{2,}"
    r"|;{2,}"
    r"|:[A-Za-z]>"
    r"|>>"
    r"|<<"
    r"|<>"
    r"|>-"
    r"|:>"
    r"|:<"
    r"|:-"
    r"|;>"
    r"|;<"
    r"|;-"
    r"|={2,}"
)

_SANITIZE_STEP_RE: re.Pattern[str] = re.compile(r"[\r\n]+|" + REMNOTE_DELIM_RE.pattern)

_DELIM_REPLACEMENTS: dict[str, str] = {
    "{({": "((",
    "})}": "))",
    "{{": "[[",
    "}}": "]]",
    "::>": " (rel) ",
    "::<": " (rel) ",
    ":>>": " (rel) ",
    ":<<": " (rel) ",
    ";;>": " (rel) ",
    ";;<": " (rel) ",
    ";>>": " (rel) ",
    ";<<": " (rel) ",
    ">>>": " (multi) ",
    "<<<": " (multi) ",
    ">>=": " (def) ",
    "<><": " (cmp) ",
    ">>": " (to) ",
    "<<": " (from) ",
    "<>": " (vs) ",
    ">-": " (disabled) ",
    ":>": " (fwd) ",
    ":<": " (rev) ",
    ":-": " (note) ",
    ";>": " (fwd) ",
    ";<": " (rev) ",
    ";-": " (note) ",
}


@dataclass(slots=True)
class RemNoteExportResult:
    files_written: list[pathlib.Path] = field(default_factory=list)
    card_count: int = 0
    quarantine_count: int = 0
    warnings: list[str] = field(default_factory=list)


def _replace_step_token(match: re.Match[str]) -> str:
    token = match.group(0)
    if "\n" in token or "\r" in token:
        return " "
    if token in _DELIM_REPLACEMENTS:
        return _DELIM_REPLACEMENTS[token]
    if token.startswith("::"):
        return " / "
    if token.startswith(";;"):
        return " , "
    if token.startswith("=="):
        return "="
    if token.startswith(":") and token.endswith(">"):
        return " (opt) "
    return " "


def _sanitize_inline_preserve_edges(raw: str) -> str:
    """Neutralize RemNote delimiters and newlines in a single pass while preserving edges."""
    if not raw:
        return ""
    replaced = _SANITIZE_STEP_RE.sub(_replace_step_token, raw)
    return re.sub(r"[ \t]{2,}", " ", replaced)


def sanitize_remnote_text(raw: str) -> str:
    """Single-pass idempotent neutralizer for RemNote delimiters and line breaks."""
    return _sanitize_inline_preserve_edges(raw).strip()


def format_remnote_cloze(raw_cloze: str) -> tuple[str, list[str]]:
    """Parse cloze AST first, emit RemNote `{{answer}}{({hint})}`, and neutralize prose."""
    warnings: list[str] = []
    try:
        ast = parse_cloze_ast(raw_cloze, require_cloze=True)
    except ClozeParseError as exc:
        warnings.append(f"Invalid cloze syntax ({exc}); rendered sanitized plain text.")
        return sanitize_remnote_text(raw_cloze), warnings

    spans = [node for node in ast if isinstance(node, ClozeSpan)]
    if len(spans) > 3:
        warnings.append(
            f"Cloze has {len(spans)} blanks (>3); RemNote recommends <=3 blanks per card."
        )

    index_counts: dict[int, int] = defaultdict(int)
    for span in spans:
        index_counts[span.index] += 1
    grouped = sorted(idx for idx, count in index_counts.items() if count > 1)
    if grouped:
        warnings.append(
            f"Cloze groups multiple blanks under index {grouped}; "
            "RemNote evaluates each `{{...}}` independently."
        )

    parts: list[str] = []
    for node in ast:
        if isinstance(node, ClozeSpan):
            safe_answer = sanitize_remnote_text(node.answer) or "[blank]"
            safe_hint = sanitize_remnote_text(node.hint)
            if safe_hint:
                parts.append(f"{{{{{safe_answer}}}}}{{({{{safe_hint}}})}}")
            else:
                parts.append(f"{{{{{safe_answer}}}}}")
        else:
            parts.append(_sanitize_inline_preserve_edges(node.text))

    rendered = re.sub(r"[ \t]{2,}", " ", "".join(parts)).strip()
    return rendered, warnings


def _unwrap_cloze_plain(raw_cloze: str) -> str:
    """Strip cloze markers via AST before sanitizing quarantined/duplicate text."""
    try:
        ast = parse_cloze_ast(raw_cloze, require_cloze=False)
    except ClozeParseError:
        return sanitize_remnote_text(raw_cloze)
    raw_plain = "".join(node.answer if isinstance(node, ClozeSpan) else node.text for node in ast)
    return sanitize_remnote_text(raw_plain)


def _format_source_citation(primary: SourceLink, secondary: list[SourceLink]) -> str:
    links = [primary, *secondary]
    rendered_links: list[str] = []
    for link in links:
        safe_label = sanitize_remnote_text(link.label)
        if link.url:
            rendered_links.append(f"[{safe_label}]({link.url})")
        else:
            rendered_links.append(safe_label)
    return "; ".join(rendered_links)


def _append_detail_line(
    lines: list[str],
    *,
    indent: str,
    use_ecd: bool,
    parts: list[str],
) -> None:
    cleaned = [p for p in parts if p]
    if not cleaned:
        return
    body = " | ".join(cleaned)
    if use_ecd:
        lines.append(f"{indent}- #[[Extra Card Detail]] {body}")
    else:
        lines.append(f"{indent}- {body}")


def _is_quarantined(confidence: str, is_approved_override: bool) -> bool:
    return confidence != "high" and not is_approved_override


def _render_cloze_lines(
    item: ResolvedCloze,
    *,
    use_ecd: bool,
    warnings: list[str],
) -> tuple[list[str], bool, bool]:
    lines: list[str] = []
    if item.is_duplicate:
        snippet = _unwrap_cloze_plain(item.cloze_text)[:80]
        dup_ref = sanitize_remnote_text(item.duplicate_of_label or item.duplicate_of_guid)
        cite = _format_source_citation(item.source_link, item.secondary_links)
        lines.append(f"    - Duplicate of {dup_ref} >- {snippet} ({cite})")
        return lines, False, False

    quarantined = _is_quarantined(item.confidence, item.is_approved_override)
    if quarantined:
        plain = _unwrap_cloze_plain(item.cloze_text)
        lines.append(f"    - [QUARANTINE] >- {plain}")
    else:
        rendered, item_warnings = format_remnote_cloze(item.cloze_text)
        warnings.extend(f"[{item.guid}] {w}" for w in item_warnings)
        lines.append(f"    - {rendered}")

    detail_parts = [
        sanitize_remnote_text(item.extra_detail) if item.extra_detail else "",
        (f"Quote: {sanitize_remnote_text(item.evidence_quote)}" if item.evidence_quote else ""),
        f"Source: {_format_source_citation(item.source_link, item.secondary_links)}",
    ]
    _append_detail_line(lines, indent="        ", use_ecd=use_ecd, parts=detail_parts)
    return lines, not quarantined, quarantined


def _render_vignette_lines(
    item: ResolvedVignette,
    *,
    use_ecd: bool,
) -> tuple[list[str], bool, bool]:
    lines: list[str] = []
    if item.is_duplicate:
        dup_ref = sanitize_remnote_text(item.duplicate_of_label or item.duplicate_of_guid)
        cite = _format_source_citation(item.source_link, item.secondary_links)
        stem = sanitize_remnote_text(item.stem)[:70]
        lines.append(f"    - Duplicate of {dup_ref} >- {stem} ({cite})")
        return lines, False, False

    quarantined = _is_quarantined(item.confidence, item.is_approved_override)
    stem = sanitize_remnote_text(item.stem)
    question = sanitize_remnote_text(item.question)
    answer = sanitize_remnote_text(item.answer)
    front = f"{stem} — {question}" if stem and question else (stem or question)

    if quarantined:
        lines.append(f"    - [QUARANTINE] {front} >- {answer}")
    else:
        lines.append(f"    - {front} >> {answer}")

    detail_parts = [
        (
            f"Rationale: {sanitize_remnote_text(item.localization_and_rationale)}"
            if item.localization_and_rationale
            else ""
        ),
        (f"Quote: {sanitize_remnote_text(item.evidence_quote)}" if item.evidence_quote else ""),
        f"Source: {_format_source_citation(item.source_link, item.secondary_links)}",
    ]
    _append_detail_line(lines, indent="        ", use_ecd=use_ecd, parts=detail_parts)
    return lines, not quarantined, quarantined


def _render_protocol_lines(
    item: ResolvedProtocol,
    *,
    use_ecd: bool,
) -> tuple[list[str], bool, bool]:
    lines: list[str] = []
    if item.is_duplicate:
        dup_ref = sanitize_remnote_text(item.duplicate_of_label or item.duplicate_of_guid)
        cite = _format_source_citation(item.source_link, item.secondary_links)
        title = sanitize_remnote_text(item.title)
        lines.append(f"    - Duplicate of {dup_ref} >- {title} ({cite})")
        return lines, False, False

    quarantined = _is_quarantined(item.confidence, item.is_approved_override)
    title = sanitize_remnote_text(item.title)
    trigger = sanitize_remnote_text(item.trigger_context)
    header = f"{title} ({trigger})" if trigger else title

    if quarantined:
        lines.append(f"    - [QUARANTINE] {header} >-1.")
    else:
        lines.append(f"    - {header} >>1.")

    for step in item.steps:
        safe_step = sanitize_remnote_text(step)
        if safe_step:
            lines.append(f"        - {safe_step}")

    detail_parts = [
        (f"Quote: {sanitize_remnote_text(item.evidence_quote)}" if item.evidence_quote else ""),
        f"Source: {_format_source_citation(item.source_link, item.secondary_links)}",
    ]
    _append_detail_line(lines, indent="        ", use_ecd=use_ecd, parts=detail_parts)
    return lines, not quarantined, quarantined


def _render_localization_lines(
    item: ResolvedLocalization,
    *,
    use_ecd: bool,
) -> tuple[list[str], bool, bool]:
    lines: list[str] = []
    if item.is_duplicate:
        dup_ref = sanitize_remnote_text(item.duplicate_of_label or item.duplicate_of_guid)
        cite = _format_source_citation(item.source_link, item.secondary_links)
        syndrome = sanitize_remnote_text(item.syndrome_or_presentation)
        lines.append(f"    - Duplicate of {dup_ref} >- {syndrome} ({cite})")
        return lines, False, False

    quarantined = _is_quarantined(item.confidence, item.is_approved_override)
    syndrome = sanitize_remnote_text(item.syndrome_or_presentation)
    level = sanitize_remnote_text(item.neuraxis_level)
    head = f"{syndrome} [{level}]" if level else syndrome

    if quarantined:
        lines.append(f"    - [QUARANTINE] {head} >-")
    else:
        lines.append(f"    - {head} >>>")

    if item.affected_structures:
        lines.append(f"        - Structures: {sanitize_remnote_text(item.affected_structures)}")
    if item.vascular_or_anatomic_correlate:
        lines.append(
            f"        - Correlate: {sanitize_remnote_text(item.vascular_or_anatomic_correlate)}"
        )
    if item.key_rule_in_out:
        lines.append(f"        - Rule in/out: {sanitize_remnote_text(item.key_rule_in_out)}")

    detail_parts = [
        (f"Quote: {sanitize_remnote_text(item.evidence_quote)}" if item.evidence_quote else ""),
        f"Source: {_format_source_citation(item.source_link, item.secondary_links)}",
    ]
    _append_detail_line(lines, indent="        ", use_ecd=use_ecd, parts=detail_parts)
    return lines, not quarantined, quarantined


def _render_comparison_lines(
    item: ResolvedComparison,
    *,
    use_ecd: bool,
) -> tuple[list[str], bool, bool]:
    lines: list[str] = []
    if item.is_duplicate:
        dup_ref = sanitize_remnote_text(item.duplicate_of_label or item.duplicate_of_guid)
        cite = _format_source_citation(item.source_link, item.secondary_links)
        entity = sanitize_remnote_text(item.entity)
        lines.append(f"    - Duplicate of {dup_ref} >- {entity} ({cite})")
        return lines, False, False

    quarantined = _is_quarantined(item.confidence, item.is_approved_override)
    entity = sanitize_remnote_text(item.entity)
    group = sanitize_remnote_text(item.table_group)
    front = f"{entity} ({group})" if group else entity
    back_parts = [
        (
            f"Mechanism: {sanitize_remnote_text(item.localization_or_mechanism)}"
            if item.localization_or_mechanism
            else ""
        ),
        (
            f"Hallmarks: {sanitize_remnote_text(item.hallmark_features)}"
            if item.hallmark_features
            else ""
        ),
        (
            f"Workup: {sanitize_remnote_text(item.workup_and_imaging)}"
            if item.workup_and_imaging
            else ""
        ),
        (
            f"Pitfalls: {sanitize_remnote_text(item.management_and_pitfalls)}"
            if item.management_and_pitfalls
            else ""
        ),
    ]
    back = "; ".join(p for p in back_parts if p)

    if quarantined:
        lines.append(f"    - [QUARANTINE] {front} >- {back}")
    else:
        lines.append(f"    - {front} >> {back}")

    detail_parts = [
        (f"Quote: {sanitize_remnote_text(item.evidence_quote)}" if item.evidence_quote else ""),
        f"Source: {_format_source_citation(item.source_link, item.secondary_links)}",
    ]
    _append_detail_line(lines, indent="        ", use_ecd=use_ecd, parts=detail_parts)
    return lines, not quarantined, quarantined


def _render_lecture_block(
    lec: ResolvedLecture,
    *,
    use_ecd: bool,
    warnings: list[str],
) -> tuple[list[str], int, int]:
    lines: list[str] = []
    title = sanitize_remnote_text(lec.pack.title) or lec.entry.source_id
    speaker = sanitize_remnote_text(lec.pack.speaker)
    meta = f"{title} ({speaker})" if speaker else title
    if lec.free_text_gated:
        meta += " [VISUAL REVIEW PENDING]"

    lines.append(f"- {meta} [{lec.entry.source_id}]")
    if not lec.free_text_gated and lec.pack.executive_summary:
        lines.append(f"    - Summary: {sanitize_remnote_text(lec.pack.executive_summary)}")

    cards = 0
    quarantined = 0

    for cloze in lec.clozes:
        item_lines, is_card, is_q = _render_cloze_lines(cloze, use_ecd=use_ecd, warnings=warnings)
        lines.extend(item_lines)
        cards += int(is_card)
        quarantined += int(is_q)

    for vignette in lec.vignettes:
        item_lines, is_card, is_q = _render_vignette_lines(vignette, use_ecd=use_ecd)
        lines.extend(item_lines)
        cards += int(is_card)
        quarantined += int(is_q)

    for protocol in lec.protocols:
        item_lines, is_card, is_q = _render_protocol_lines(protocol, use_ecd=use_ecd)
        lines.extend(item_lines)
        cards += int(is_card)
        quarantined += int(is_q)

    for localization in lec.localizations:
        item_lines, is_card, is_q = _render_localization_lines(localization, use_ecd=use_ecd)
        lines.extend(item_lines)
        cards += int(is_card)
        quarantined += int(is_q)

    for comparison in lec.comparisons:
        item_lines, is_card, is_q = _render_comparison_lines(comparison, use_ecd=use_ecd)
        lines.extend(item_lines)
        cards += int(is_card)
        quarantined += int(is_q)

    return lines, cards, quarantined


def export_remnote(
    dataset: ExportDataset,
    config: LecturaConfig,
    out_remnote_dir: pathlib.Path,
    *,
    prune_stale: bool = False,
) -> RemNoteExportResult:
    """Export curated RemNote Markdown files by topic or per lecture."""
    out_remnote_dir.mkdir(parents=True, exist_ok=True)
    result = RemNoteExportResult()
    use_ecd = config.remnote.use_extra_card_detail
    expected_paths: set[pathlib.Path] = set()

    if config.remnote.per_lecture_files:
        for lec in dataset.lectures:
            title_slug = slugify_windows(lec.pack.title or lec.entry.source_id, max_len=40)
            filename = f"{lec.entry.source_id}_{title_slug}.md"
            target = guard_windows_path_length(out_remnote_dir / filename)
            block_lines, cards, q_count = _render_lecture_block(
                lec, use_ecd=use_ecd, warnings=result.warnings
            )
            header = [f"# {sanitize_remnote_text(lec.pack.title) or lec.entry.source_id}", ""]
            content = "\n".join([*header, *block_lines]).rstrip() + "\n"
            write_if_changed(target, content)
            result.files_written.append(target)
            result.card_count += cards
            result.quarantine_count += q_count
            expected_paths.add(target)
    else:
        by_topic: dict[str, list[ResolvedLecture]] = defaultdict(list)
        for lec in dataset.lectures:
            by_topic[lec.topic_bucket].append(lec)

        for topic in sorted(by_topic):
            filename = f"{slugify_windows(topic, max_len=60)}.md"
            target = guard_windows_path_length(out_remnote_dir / filename)
            lines = [f"# {sanitize_remnote_text(topic.replace('_', ' ').title())}", ""]
            for lec in by_topic[topic]:
                block_lines, cards, q_count = _render_lecture_block(
                    lec, use_ecd=use_ecd, warnings=result.warnings
                )
                lines.extend(block_lines)
                lines.append("")
                result.card_count += cards
                result.quarantine_count += q_count
            content = "\n".join(lines).rstrip() + "\n"
            write_if_changed(target, content)
            result.files_written.append(target)
            expected_paths.add(target)

    if prune_stale:
        for existing in sorted(out_remnote_dir.glob("*.md")):
            if existing not in expected_paths:
                existing.unlink(missing_ok=True)

    return result
