"""Obsidian vault mirrors, clinical conflicts, safe NotebookLM bundler, and offline dashboard."""

from __future__ import annotations

import html
import pathlib
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field

import yaml

from lectura.cache import write_if_changed
from lectura.config import LecturaConfig, WorkspacePaths
from lectura.exporters.core import ExportDataset, ResolvedLecture
from lectura.identity import (
    ClozeParseError,
    ClozeSpan,
    guard_windows_path_length,
    parse_cloze_ast,
    sanitize_item_tags,
    slugify_windows,
)
from lectura.schemas import LectureStatus, ManifestEntry

_PART_FILE_RE = re.compile(r"^.+_p\d{2,}\.md$")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)


@dataclass(slots=True)
class ObsidianExportResult:
    files_written: list[pathlib.Path] = field(default_factory=list)
    pruned_files: list[pathlib.Path] = field(default_factory=list)
    mirrored_transcripts: int = 0
    mirrored_syntheses: int = 0
    conflicts_path: pathlib.Path | None = None


@dataclass(slots=True)
class NotebookLMExportResult:
    files_written: list[pathlib.Path] = field(default_factory=list)
    pruned_files: list[pathlib.Path] = field(default_factory=list)
    word_counts: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class DashboardExportResult:
    html_path: pathlib.Path
    lecture_count: int
    conflict_count: int
    quarantine_count: int


def _unwrap_cloze_plain(raw_cloze: str) -> str:
    try:
        ast = parse_cloze_ast(raw_cloze, require_cloze=False)
    except ClozeParseError:
        return raw_cloze.strip()
    return "".join(
        node.answer if isinstance(node, ClozeSpan) else node.text for node in ast
    ).strip()


def _escape_table_cell(raw: str) -> str:
    return (
        raw.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "<br>")
        .replace("|", "\\|")
        .strip()
    )


def _format_markdown_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    all_rows = [headers, *rows]
    widths = [max(len(r[idx]) for r in all_rows) for idx in range(len(headers))]

    def _fmt_row(cells: list[str]) -> str:
        padded = [cells[idx].ljust(widths[idx]) for idx in range(len(headers))]
        return "| " + " | ".join(padded) + " |"

    sep = "| " + " | ".join("-" * widths[idx] for idx in range(len(headers))) + " |"
    return [_fmt_row(headers), sep, *(_fmt_row(r) for r in rows)]


def _is_quarantined(confidence: str, is_approved_override: bool) -> bool:
    return confidence != "high" and not is_approved_override


def _parse_frontmatter(path: pathlib.Path) -> dict[object, object] | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    match = _FRONTMATTER_RE.match(raw)
    if match is None:
        return None
    try:
        loaded = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    return loaded if isinstance(loaded, dict) else None


def _render_yaml_frontmatter(data: dict[str, object]) -> str:
    dumped = yaml.safe_dump(data, sort_keys=False, allow_unicode=True).rstrip()
    return f"---\n{dumped}\n---\n\n"


def _find_transcript_file(lec: ResolvedLecture, paths: WorkspacePaths) -> pathlib.Path | None:
    if lec.entry.transcript_path:
        explicit = pathlib.Path(lec.entry.transcript_path)
        if explicit.is_file():
            return explicit
    fallback = paths.transcripts_dir / f"{lec.entry.source_id}_transcript.md"
    if fallback.is_file():
        return fallback
    return None


def export_conflicts_report(
    dataset: ExportDataset,
    review_dir: pathlib.Path,
) -> pathlib.Path:
    """Write cross-lecture clinical conflicts report to review/conflicts.md."""
    review_dir.mkdir(parents=True, exist_ok=True)
    target = review_dir / "conflicts.md"
    lines: list[str] = [
        "# Lectura Cross-Lecture Clinical Conflicts",
        "",
    ]
    if not dataset.conflicts:
        lines.append("No cross-lecture clinical conflicts detected.")
    else:
        lines.append(
            f"Detected **{len(dataset.conflicts)}** cross-lecture clinical value discrepancy(ies):"
        )
        lines.append("")
        for conflict in dataset.conflicts:
            lines.append(
                f"## {conflict.entity_key} "
                f"(`{conflict.topic_bucket}`, unit: `{conflict.unit_kind}`)"
            )
            lines.append("")
            lines.append("- **Conflicting values:** " + ", ".join(conflict.distinct_values))
            lines.append("")
            rows = [
                [
                    _escape_table_cell(c.source_id),
                    _escape_table_cell(c.lecture_title),
                    _escape_table_cell(c.timestamp),
                    _escape_table_cell(c.value_text),
                    _escape_table_cell(c.context_quote),
                ]
                for c in conflict.citations
            ]
            lines.extend(
                _format_markdown_table(
                    ["Source ID", "Lecture", "Timestamp", "Value", "Context Quote"],
                    rows,
                )
            )
            lines.append("")
    write_if_changed(target, "\n".join(lines).rstrip() + "\n")
    return target


def _render_obsidian_lecture_note(
    lec: ResolvedLecture,
    *,
    has_mirrored_transcript: bool,
    has_mirrored_synthesis: bool,
) -> str:
    tags_set: set[str] = {lec.topic_bucket}
    for cloze in lec.clozes:
        tags_set.update(sanitize_item_tags(cloze.tags))
    for vignette in lec.vignettes:
        tags_set.update(sanitize_item_tags(vignette.tags))
    for protocol in lec.protocols:
        tags_set.update(sanitize_item_tags(protocol.tags))
    for loc in lec.localizations:
        tags_set.update(sanitize_item_tags(loc.tags))

    frontmatter = _render_yaml_frontmatter(
        {
            "lectura_managed": True,
            "source_id": lec.entry.source_id,
            "source_kind": lec.entry.source_kind,
            "topic_bucket": lec.topic_bucket,
            "title": lec.pack.title or lec.entry.source_id,
            "speaker": lec.pack.speaker,
            "needs_visual_review": lec.pack.needs_visual_review,
            "free_text_gated": lec.free_text_gated,
            "tags": sorted(tags_set),
        }
    )

    lines: list[str] = [
        f"# {lec.pack.title or lec.entry.source_id}",
        "",
        f"- **Source ID:** `{lec.entry.source_id}` ({lec.entry.source_kind})",
    ]
    if lec.pack.speaker:
        lines.append(f"- **Speaker:** {lec.pack.speaker}")
    lines.append(f"- **Topic Bucket:** `{lec.topic_bucket}`")
    if lec.entry.canonical_url:
        lines.append(f"- **Source URL:** {lec.entry.canonical_url}")
    if has_mirrored_transcript:
        lines.append(
            f"- **Transcript:** [Transcript](../_transcripts/{lec.entry.source_id}_transcript.md)"
        )
    if has_mirrored_synthesis:
        lines.append(
            f"- **Topic Synthesis:** [Master Synthesis](../_synthesis/{lec.topic_bucket}_master.md)"
        )
    if lec.free_text_gated:
        reason = lec.pack.visual_review_reason or "Visual review pending"
        lines.extend(
            [
                "",
                f"> [!WARNING] Visual Review Pending ({reason}). "
                "Unverified executive summary, rules, and pearls are withheld.",
            ]
        )

    lines.extend(["", "## Executive Summary", ""])
    if lec.free_text_gated:
        lines.append("_Withheld until visual review is resolved._")
    else:
        lines.append(lec.pack.executive_summary or "_None_")

    if lec.pack.outline:
        lines.extend(["", "## Outline", ""])
        for sec in lec.pack.outline:
            lines.append(f"- **[{sec.timestamp}] {sec.heading}**")
            for kp in sec.key_points:
                lines.append(f"  - {kp}")

    lines.extend(["", "## Clinical Rules, Cutoffs & Trials", ""])
    if lec.free_text_gated:
        lines.append("_Withheld until visual review is resolved._")
    elif lec.pack.clinical_rules_cutoffs_and_trials:
        lines.extend(f"- {rule}" for rule in lec.pack.clinical_rules_cutoffs_and_trials)
    else:
        lines.append("_None_")

    if lec.localizations:
        lines.extend(["", "## Localization Chains", ""])
        for loc in lec.localizations:
            prefix = (
                "[NEEDS VERIFY] "
                if _is_quarantined(loc.confidence, loc.is_approved_override)
                else ""
            )
            dup = f"(Duplicate of {loc.duplicate_of_label}) " if loc.is_duplicate else ""
            lines.append(
                f"- **{prefix}{dup}{loc.syndrome_or_presentation}** "
                f"(`{loc.neuraxis_level}`) — {loc.affected_structures}. "
                f"Correlate: {loc.vascular_or_anatomic_correlate}. "
                f"Rule in/out: {loc.key_rule_in_out}. ({loc.source_link.markdown()})"
            )

    if lec.protocols:
        lines.extend(["", "## Ordered Protocols", ""])
        for proto in lec.protocols:
            prefix = (
                "[NEEDS VERIFY] "
                if _is_quarantined(proto.confidence, proto.is_approved_override)
                else ""
            )
            dup = f"(Duplicate of {proto.duplicate_of_label}) " if proto.is_duplicate else ""
            lines.append(
                f"### {prefix}{dup}{proto.title} ({proto.trigger_context}) "
                f"— {proto.source_link.markdown()}"
            )
            lines.append("")
            for idx, step in enumerate(proto.steps, start=1):
                lines.append(f"{idx}. {step}")
            lines.append("")

    if lec.comparisons:
        lines.extend(["", "## Comparison Tables", ""])
        rows = [
            [
                _escape_table_cell(row.table_group),
                _escape_table_cell(row.entity),
                _escape_table_cell(row.localization_or_mechanism),
                _escape_table_cell(row.hallmark_features),
                _escape_table_cell(row.workup_and_imaging),
                _escape_table_cell(row.management_and_pitfalls),
                "[NEEDS VERIFY]"
                if _is_quarantined(row.confidence, row.is_approved_override)
                else "Clean",
                _escape_table_cell(row.source_link.markdown()),
            ]
            for row in lec.comparisons
        ]
        lines.extend(
            _format_markdown_table(
                [
                    "Group",
                    "Entity",
                    "Mechanism",
                    "Hallmarks",
                    "Workup",
                    "Pitfalls",
                    "Status",
                    "Source",
                ],
                rows,
            )
        )

    if lec.pack.visual_anchors:
        lines.extend(["", "## Visual Anchors", ""])
        for anchor in lec.pack.visual_anchors:
            zoom = " `[NEEDS HIGH-RES ZOOM]`" if anchor.needs_highres_zoom else ""
            lines.append(
                f"- **[{anchor.timestamp}] ({anchor.visual_type}){zoom}:** {anchor.summary}"
            )

    lines.extend(["", "## Clinical Pearls & Pitfalls", ""])
    if lec.free_text_gated:
        lines.append("_Withheld until visual review is resolved._")
    elif lec.pack.clinical_pearls_and_pitfalls:
        lines.extend(f"- {pearl}" for pearl in lec.pack.clinical_pearls_and_pitfalls)
    else:
        lines.append("_None_")

    if lec.clozes:
        lines.extend(["", "## High-Yield Cloze Facts", ""])
        for cloze in lec.clozes:
            badge_parts: list[str] = []
            if _is_quarantined(cloze.confidence, cloze.is_approved_override):
                badge_parts.append("[NEEDS VERIFY]")
            if cloze.is_duplicate:
                badge_parts.append(f"[DUP of {cloze.duplicate_of_label}]")
            badge = (" ".join(badge_parts) + " ") if badge_parts else ""
            plain = _unwrap_cloze_plain(cloze.cloze_text)
            detail = f" — {cloze.extra_detail}" if cloze.extra_detail else ""
            lines.append(f"- {badge}{plain}{detail} ({cloze.source_link.markdown()})")

    if lec.vignettes:
        lines.extend(["", "## Clinical Vignettes", ""])
        for vig in lec.vignettes:
            prefix = (
                "[NEEDS VERIFY] "
                if _is_quarantined(vig.confidence, vig.is_approved_override)
                else ""
            )
            lines.append(
                f"- **{prefix}{vig.stem}** *Q: {vig.question}* → **A:** {vig.answer} "
                f"({vig.localization_and_rationale}) ({vig.source_link.markdown()})"
            )

    return frontmatter + "\n".join(lines).rstrip() + "\n"


def export_obsidian(
    dataset: ExportDataset,
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    out_dir: pathlib.Path | None = None,
    prune_stale: bool = False,
) -> ObsidianExportResult:
    """Export managed Obsidian Markdown vault with internal _transcripts/_synthesis mirrors."""
    target_root = (out_dir or paths.obsidian_vault_dir or (paths.out_dir / "notes")).resolve()
    target_root.mkdir(parents=True, exist_ok=True)
    transcripts_mirror = target_root / "_transcripts"
    syntheses_mirror = target_root / "_synthesis"
    transcripts_mirror.mkdir(parents=True, exist_ok=True)
    syntheses_mirror.mkdir(parents=True, exist_ok=True)

    result = ObsidianExportResult()
    expected_resolved: set[pathlib.Path] = set()
    mirrored_tx_sids: set[str] = set()
    mirrored_syn_topics: set[str] = set()

    for lec in dataset.lectures:
        tx_src = _find_transcript_file(lec, paths)
        if tx_src is not None:
            tx_dst = guard_windows_path_length(
                transcripts_mirror / f"{lec.entry.source_id}_transcript.md"
            )
            tx_content = tx_src.read_text(encoding="utf-8", errors="replace")
            write_if_changed(tx_dst, tx_content)
            mirrored_tx_sids.add(lec.entry.source_id)

        syn_src = paths.out_dir / "syntheses" / f"{lec.topic_bucket}_master.md"
        if syn_src.is_file():
            syn_dst = guard_windows_path_length(syntheses_mirror / f"{lec.topic_bucket}_master.md")
            syn_content = syn_src.read_text(encoding="utf-8", errors="replace")
            write_if_changed(syn_dst, syn_content)
            mirrored_syn_topics.add(lec.topic_bucket)

    result.mirrored_transcripts = len(mirrored_tx_sids)
    result.mirrored_syntheses = len(mirrored_syn_topics)

    note_rel_by_sid: dict[str, str] = {}
    for lec in dataset.lectures:
        topic_dir = target_root / slugify_windows(lec.topic_bucket, max_len=50)
        topic_dir.mkdir(parents=True, exist_ok=True)
        title_slug = slugify_windows(lec.pack.title or lec.entry.source_id, max_len=45)
        note_path = guard_windows_path_length(topic_dir / f"{lec.entry.source_id}_{title_slug}.md")
        content = _render_obsidian_lecture_note(
            lec,
            has_mirrored_transcript=lec.entry.source_id in mirrored_tx_sids,
            has_mirrored_synthesis=lec.topic_bucket in mirrored_syn_topics,
        )
        write_if_changed(note_path, content)
        result.files_written.append(note_path)
        expected_resolved.add(note_path.resolve())
        note_rel_by_sid[lec.entry.source_id] = note_path.relative_to(target_root).as_posix()

    # Write _index.md MOC
    index_path = target_root / "_index.md"
    by_topic: dict[str, list[ResolvedLecture]] = defaultdict(list)
    for lec in dataset.lectures:
        by_topic[lec.topic_bucket].append(lec)

    moc_lines: list[str] = [
        _render_yaml_frontmatter(
            {
                "lectura_managed": True,
                "title": "Lectura Neurology MOC",
                "lecture_count": len(dataset.lectures),
                "conflict_count": len(dataset.conflicts),
            }
        ).rstrip(),
        "",
        "# Lectura Neurology Map of Content",
        "",
        f"- **Total Lectures:** {len(dataset.lectures)}",
        f"- **Clinical Conflicts:** {len(dataset.conflicts)}",
        "",
    ]
    for topic in sorted(by_topic):
        moc_lines.append(f"## {topic.replace('_', ' ').title()} (`{topic}`)")
        moc_lines.append("")
        if topic in mirrored_syn_topics:
            moc_lines.append(f"- [Master Synthesis](_synthesis/{topic}_master.md)")
        for lec in by_topic[topic]:
            rel = note_rel_by_sid[lec.entry.source_id]
            title = lec.pack.title or lec.entry.source_id
            flags = " `[VISUAL REVIEW]`" if lec.free_text_gated else ""
            moc_lines.append(
                f"- [{title}]({rel}) (`{lec.entry.source_id}`){flags} "
                f"— {len(lec.clozes)} clozes, {lec.pending_quarantine_count} quarantined"
            )
        moc_lines.append("")

    moc_lines.extend(["## Clinical Conflicts", ""])
    if dataset.conflicts:
        for conflict in dataset.conflicts:
            moc_lines.append(
                f"- **{conflict.entity_key}** (`{conflict.topic_bucket}`): "
                + ", ".join(conflict.distinct_values)
            )
    else:
        moc_lines.append("- None detected.")

    write_if_changed(index_path, "\n".join(moc_lines).rstrip() + "\n")
    result.files_written.append(index_path)
    expected_resolved.add(index_path.resolve())

    result.conflicts_path = export_conflicts_report(dataset, paths.review_dir)

    if prune_stale:
        for candidate in sorted(target_root.rglob("*.md")):
            try:
                rel_parts = candidate.relative_to(target_root).parts
            except ValueError:
                continue
            if rel_parts and rel_parts[0] in {"_transcripts", "_synthesis"}:
                continue
            if candidate.resolve() in expected_resolved:
                continue
            fm = _parse_frontmatter(candidate)
            if fm is not None and fm.get("lectura_managed") is True:
                candidate.unlink(missing_ok=True)
                result.pruned_files.append(candidate)

    return result


def _split_oversized_block(block: str, limit: int) -> list[str]:
    """Split a block exceeding `limit` words cleanly by paragraphs, lines, or words."""
    if len(block.split()) <= limit:
        return [block]

    chunks: list[str] = []
    paragraphs = [p for p in block.split("\n\n") if p.strip()]
    current: list[str] = []
    current_words = 0

    for para in paragraphs:
        p_words = para.split()
        if len(p_words) > limit:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_words = 0
            # Split extra-long paragraph strictly on word boundary
            for start in range(0, len(p_words), limit):
                chunks.append(" ".join(p_words[start : start + limit]))
        elif current_words + len(p_words) > limit and current:
            chunks.append("\n\n".join(current))
            current = [para]
            current_words = len(p_words)
        else:
            current.append(para)
            current_words += len(p_words)

    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _pack_blocks_into_parts(topic: str, blocks: list[str], cap: int) -> list[str]:
    title = topic.replace("_", " ").title()
    header = f"# {title} — NotebookLM Curated Bundle"
    header_words = len(header.split()) + 3
    effective_cap = max(cap - header_words, 50)

    normalized_blocks: list[str] = []
    for block in blocks:
        if block.strip():
            normalized_blocks.extend(_split_oversized_block(block.strip(), effective_cap))

    if not normalized_blocks:
        return []

    parts: list[list[str]] = []
    current: list[str] = []
    current_words = 0

    for block in normalized_blocks:
        w = len(block.split())
        if current and current_words + w > effective_cap:
            parts.append(current)
            current = [block]
            current_words = w
        else:
            current.append(block)
            current_words += w
    if current:
        parts.append(current)

    total_parts = len(parts)
    rendered: list[str] = []
    for idx, part_blocks in enumerate(parts, start=1):
        part_header = f"{header} (Part {idx}/{total_parts})\n"
        rendered.append(part_header + "\n" + "\n\n".join(part_blocks).strip() + "\n")
    return rendered


def _build_lecture_notebooklm_blocks(
    lec: ResolvedLecture,
    config: LecturaConfig,
    paths: WorkspacePaths,
) -> list[str]:
    blocks: list[str] = []
    header_lines = [
        f"## {lec.pack.title or lec.entry.source_id} [`{lec.entry.source_id}`]",
        f"Source: {lec.entry.source_kind} | Speaker: {lec.pack.speaker or 'Unknown'}",
    ]
    if not lec.free_text_gated and lec.pack.executive_summary:
        header_lines.append("")
        header_lines.append(f"**Executive Summary:** {lec.pack.executive_summary}")
    blocks.append("\n".join(header_lines))

    if not lec.free_text_gated and lec.pack.clinical_rules_cutoffs_and_trials:
        rule_lines = ["### Clinical Rules, Cutoffs & Trials"]
        rule_lines.extend(f"- {r}" for r in lec.pack.clinical_rules_cutoffs_and_trials)
        blocks.append("\n".join(rule_lines))

    if not lec.free_text_gated and lec.pack.clinical_pearls_and_pitfalls:
        pearl_lines = ["### Clinical Pearls & Pitfalls"]
        pearl_lines.extend(f"- {p}" for p in lec.pack.clinical_pearls_and_pitfalls)
        blocks.append("\n".join(pearl_lines))

    for cloze in lec.clozes:
        if cloze.is_duplicate or _is_quarantined(cloze.confidence, cloze.is_approved_override):
            continue
        plain = _unwrap_cloze_plain(cloze.cloze_text)
        extra = f" ({cloze.extra_detail})" if cloze.extra_detail else ""
        quote = f' Quote: "{cloze.evidence_quote}"' if cloze.evidence_quote else ""
        blocks.append(f"- [Fact @ {cloze.timestamp}] {plain}{extra}.{quote}")

    for proto in lec.protocols:
        if proto.is_duplicate or _is_quarantined(proto.confidence, proto.is_approved_override):
            continue
        steps_str = " -> ".join(f"{idx}. {s}" for idx, s in enumerate(proto.steps, start=1))
        blocks.append(
            f"- [Protocol @ {proto.timestamp}] **{proto.title}** ({proto.trigger_context}): "
            f"{steps_str}"
        )

    for loc in lec.localizations:
        if loc.is_duplicate or _is_quarantined(loc.confidence, loc.is_approved_override):
            continue
        blocks.append(
            f"- [Localization @ {loc.timestamp}] **{loc.syndrome_or_presentation}** "
            f"({loc.neuraxis_level}): {loc.affected_structures}. {loc.key_rule_in_out}"
        )

    for comp in lec.comparisons:
        if comp.is_duplicate or _is_quarantined(comp.confidence, comp.is_approved_override):
            continue
        blocks.append(
            f"- [Comparison: {comp.table_group} @ {comp.timestamp}] **{comp.entity}**: "
            f"{comp.hallmark_features}; Workup: {comp.workup_and_imaging}; "
            f"Pitfalls: {comp.management_and_pitfalls}"
        )

    if config.notebooklm.include_qa:
        for vig in lec.vignettes:
            if vig.is_duplicate or _is_quarantined(vig.confidence, vig.is_approved_override):
                continue
            blocks.append(
                f"- [Vignette @ {vig.timestamp}] {vig.stem} Q: {vig.question} "
                f"A: {vig.answer} ({vig.localization_and_rationale})"
            )

    if config.notebooklm.include_transcripts:
        tx_path = _find_transcript_file(lec, paths)
        if tx_path is not None:
            tx_text = tx_path.read_text(encoding="utf-8", errors="replace").strip()
            if tx_text:
                blocks.append(f"### Transcript (`{lec.entry.source_id}`)\n\n{tx_text}")

    return blocks


def export_notebooklm(
    dataset: ExportDataset,
    config: LecturaConfig,
    paths: WorkspacePaths,
    *,
    out_dir: pathlib.Path | None = None,
    prune_stale: bool = False,
) -> NotebookLMExportResult:
    """Bundle strictly curated, word-capped NotebookLM Markdown sources + prompts.md."""
    target_dir = (out_dir or paths.notebooklm_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    result = NotebookLMExportResult()
    cap = config.notebooklm.bundle_word_cap

    by_topic: dict[str, list[ResolvedLecture]] = defaultdict(list)
    for lec in dataset.lectures:
        by_topic[lec.topic_bucket].append(lec)

    expected_parts: set[pathlib.Path] = set()
    for topic in sorted(by_topic):
        topic_blocks: list[str] = []
        for lec in by_topic[topic]:
            topic_blocks.extend(_build_lecture_notebooklm_blocks(lec, config, paths))
        rendered_parts = _pack_blocks_into_parts(topic, topic_blocks, cap)
        topic_slug = slugify_windows(topic, max_len=45)
        for idx, part_content in enumerate(rendered_parts, start=1):
            part_path = guard_windows_path_length(target_dir / f"{topic_slug}_p{idx:02d}.md")
            write_if_changed(part_path, part_content)
            result.files_written.append(part_path)
            result.word_counts[part_path.name] = len(part_content.split())
            expected_parts.add(part_path.resolve())

    prompts_path = target_dir / "prompts.md"
    prompts_text = (
        "# Lectura NotebookLM Prompt Library\n\n"
        "## Audio Overview Steering Prompt\n"
        "Focus on localization anatomy, acute emergency thresholds, drug dosing, and common "
        "exam pitfalls. Explicitly resolve any flagged clinical dose differences by citing exact "
        "timestamps.\n\n"
        "## Differential & Localization Matrix Prompt\n"
        "Build a structured differential table comparing presentation, neuraxis level, "
        "pathognomonic imaging/EEG/EMG findings, and contraindications strictly from the uploaded "
        "verified sources.\n\n"
        "## Rapid Board Vignette Drill\n"
        "Generate 10 neurology board-style stems testing localization before diagnosis, naming "
        "the first diagnostic test and definitive acute management step.\n"
    )
    write_if_changed(prompts_path, prompts_text)
    result.files_written.append(prompts_path)

    if prune_stale:
        for existing in sorted(target_dir.glob("*.md")):
            if _PART_FILE_RE.match(existing.name) and existing.resolve() not in expected_parts:
                existing.unlink(missing_ok=True)
                result.pruned_files.append(existing)

    return result


def build_topic_cluster_markdown(dataset: ExportDataset, topic_bucket: str) -> str:
    """Build curated multi-lecture cluster Markdown for `lectura synth-prompt`."""
    matching = [
        lec for lec in dataset.lectures if not topic_bucket or lec.topic_bucket == topic_bucket
    ]
    if not matching:
        return f"No validated lectures found for topic `{topic_bucket}`.\n"

    lines: list[str] = []
    for lec in matching:
        sid = lec.entry.source_id
        title = lec.pack.title or sid
        lines.append(f"## {title} (`{sid}`)")
        lines.append("")
        if not lec.free_text_gated:
            if lec.pack.executive_summary:
                lines.append(f"- Summary [{sid} @ 00:00]: {lec.pack.executive_summary}")
            for rule in lec.pack.clinical_rules_cutoffs_and_trials:
                lines.append(f"- Rule/Trial [{sid} @ 00:00]: {rule}")
            for pearl in lec.pack.clinical_pearls_and_pitfalls:
                lines.append(f"- Pearl [{sid} @ 00:00]: {pearl}")

        for cloze in lec.clozes:
            if cloze.is_duplicate or _is_quarantined(cloze.confidence, cloze.is_approved_override):
                continue
            plain = _unwrap_cloze_plain(cloze.cloze_text)
            lines.append(f"- Fact [{sid} @ {cloze.timestamp}]: {plain}")

        for loc in lec.localizations:
            if loc.is_duplicate or _is_quarantined(loc.confidence, loc.is_approved_override):
                continue
            lines.append(
                f"- Localization [{sid} @ {loc.timestamp}]: {loc.syndrome_or_presentation} "
                f"({loc.neuraxis_level}) -> {loc.affected_structures}; {loc.key_rule_in_out}"
            )

        for proto in lec.protocols:
            if proto.is_duplicate or _is_quarantined(proto.confidence, proto.is_approved_override):
                continue
            lines.append(
                f"- Protocol [{sid} @ {proto.timestamp}]: {proto.title} "
                f"({proto.trigger_context}) -> {' | '.join(proto.steps)}"
            )

        for comp in lec.comparisons:
            if comp.is_duplicate or _is_quarantined(comp.confidence, comp.is_approved_override):
                continue
            lines.append(
                f"- Comparison [{sid} @ {comp.timestamp}] {comp.entity}: "
                f"{comp.hallmark_features}; Pitfalls: {comp.management_and_pitfalls}"
            )
        lines.append("")

    topic_conflicts = [
        c for c in dataset.conflicts if not topic_bucket or c.topic_bucket == topic_bucket
    ]
    if topic_conflicts:
        lines.append("## Detected Cross-Lecture Clinical Conflicts")
        lines.append("")
        for conflict in topic_conflicts:
            cites = ", ".join(
                f"{cit.source_id} @ {cit.timestamp} = {cit.value_text}"
                for cit in conflict.citations
            )
            lines.append(f"- **{conflict.entity_key}** ({conflict.unit_kind}): {cites}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_dashboard(
    dataset: ExportDataset,
    manifest: Mapping[str, ManifestEntry],
) -> str:
    """Render self-contained offline HTML5 coverage, quarantine, conflict, and yield dashboard."""
    total_manifest = len(manifest)
    validated_count = len(dataset.lectures)
    pending_count = sum(
        1
        for entry in manifest.values()
        if entry.status in {LectureStatus.PENDING, LectureStatus.TRANSCRIBED}
    )
    repair_count = sum(
        1 for entry in manifest.values() if entry.status == LectureStatus.REPAIR_NEEDED
    )

    topic_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"lectures": 0, "clean": 0, "quarantine": 0}
    )
    total_clean_cards = 0
    total_quarantine = 0
    visual_queue_rows: list[str] = []
    quarantine_rows: list[str] = []

    for lec in dataset.lectures:
        stats = topic_stats[lec.topic_bucket]
        stats["lectures"] += 1

        lec_clean = 0
        for cloze in lec.clozes:
            if not cloze.is_duplicate and not _is_quarantined(
                cloze.confidence, cloze.is_approved_override
            ):
                lec_clean += 1
        for vig in lec.vignettes:
            if not vig.is_duplicate and not _is_quarantined(
                vig.confidence, vig.is_approved_override
            ):
                lec_clean += 1
        for proto in lec.protocols:
            if not proto.is_duplicate and not _is_quarantined(
                proto.confidence, proto.is_approved_override
            ):
                lec_clean += 1
        for loc in lec.localizations:
            if not loc.is_duplicate and not _is_quarantined(
                loc.confidence, loc.is_approved_override
            ):
                lec_clean += 1

        stats["clean"] += lec_clean
        stats["quarantine"] += lec.pending_quarantine_count
        total_clean_cards += lec_clean
        total_quarantine += lec.pending_quarantine_count

        safe_sid = html.escape(lec.entry.source_id, quote=True)
        safe_title = html.escape(lec.pack.title or lec.entry.source_id, quote=True)
        safe_topic = html.escape(lec.topic_bucket, quote=True)
        if lec.free_text_gated:
            safe_reason = html.escape(
                lec.pack.visual_review_reason or "Visual review pending", quote=True
            )
            visual_queue_rows.append(
                f"<tr><td><code>{safe_sid}</code></td><td>{safe_title}</td>"
                f"<td>{safe_topic}</td><td>{safe_reason}</td></tr>"
            )
        if lec.pending_quarantine_count > 0:
            quarantine_rows.append(
                f"<tr><td><code>{safe_sid}</code></td><td>{safe_title}</td>"
                f"<td>{safe_topic}</td><td>{lec.pending_quarantine_count}</td></tr>"
            )

    coverage_rows = [
        (
            f"<tr><td><code>{html.escape(topic, quote=True)}</code></td>"
            f"<td>{vals['lectures']}</td><td>{vals['clean']}</td>"
            f"<td>{vals['quarantine']}</td></tr>"
        )
        for topic, vals in sorted(topic_stats.items())
    ]

    conflict_rows: list[str] = []
    for c in dataset.conflicts:
        cites_raw = "; ".join(f"{cit.source_id} @ {cit.timestamp}" for cit in c.citations)
        conflict_rows.append(
            f"<tr><td><strong>{html.escape(c.entity_key, quote=True)}</strong></td>"
            f"<td><code>{html.escape(c.topic_bucket, quote=True)}</code></td>"
            f"<td>{html.escape(', '.join(c.distinct_values), quote=True)}</td>"
            f"<td>{html.escape(cites_raw, quote=True)}</td></tr>"
        )

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>Lectura Offline Study Dashboard</title>\n"
        "<style>\n"
        "body { font-family: system-ui, -apple-system, sans-serif; margin: 2rem; "
        "background: #f8fafc; color: #0f172a; line-height: 1.5; }\n"
        "h1, h2 { color: #0f172a; margin-top: 1.75rem; }\n"
        ".grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); "
        "gap: 1rem; margin: 1.25rem 0; }\n"
        ".card { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; "
        "padding: 1rem; }\n"
        ".num { font-size: 1.75rem; font-weight: 700; color: #1d4ed8; }\n"
        ".label { font-size: 0.85rem; color: #475569; }\n"
        "table { width: 100%; border-collapse: collapse; background: #ffffff; "
        "margin-top: 0.75rem; border: 1px solid #cbd5e1; }\n"
        "th, td { text-align: left; padding: 0.6rem 0.75rem; border-bottom: 1px solid #e2e8f0; }\n"
        "th { background: #f1f5f9; font-weight: 600; }\n"
        "code { background: #e2e8f0; padding: 0.1rem 0.3rem; border-radius: 4px; }\n"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        "<h1>Lectura Study Compiler Dashboard</h1>\n"
        '<div class="grid">\n'
        f'  <div class="card"><div class="num">{validated_count}/{total_manifest}</div>'
        '<div class="label">Validated Lectures</div></div>\n'
        f'  <div class="card"><div class="num">{total_clean_cards}</div>'
        '<div class="label">Clean Cards (Anki/RemNote)</div></div>\n'
        f'  <div class="card"><div class="num">{total_quarantine}</div>'
        '<div class="label">Quarantine Backlog</div></div>\n'
        f'  <div class="card"><div class="num">{len(visual_queue_rows)}</div>'
        '<div class="label">Visual Review Queue</div></div>\n'
        f'  <div class="card"><div class="num">{len(dataset.conflicts)}</div>'
        '<div class="label">Clinical Conflicts</div></div>\n'
        f'  <div class="card"><div class="num">{pending_count}/{repair_count}</div>'
        '<div class="label">Pending / Repair Queue</div></div>\n'
        "</div>\n"
        "<h2>Subspecialty Coverage</h2>\n"
        "<table><thead><tr><th>Topic Bucket</th><th>Lectures</th>"
        "<th>Clean Cards</th><th>Quarantined</th></tr></thead><tbody>\n"
        + ("".join(coverage_rows) or '<tr><td colspan="4">No validated lectures yet.</td></tr>')
        + "\n</tbody></table>\n"
        "<h2>Clinical Conflicts</h2>\n"
        "<table><thead><tr><th>Entity</th><th>Topic</th>"
        "<th>Values</th><th>Citations</th></tr></thead><tbody>\n"
        + (
            "".join(conflict_rows)
            or '<tr><td colspan="4">No clinical conflicts detected.</td></tr>'
        )
        + "\n</tbody></table>\n"
        "<h2>Visual Review Queue</h2>\n"
        "<table><thead><tr><th>Source ID</th><th>Title</th>"
        "<th>Topic</th><th>Reason</th></tr></thead><tbody>\n"
        + ("".join(visual_queue_rows) or '<tr><td colspan="4">No visual reviews pending.</td></tr>')
        + "\n</tbody></table>\n"
        "<h2>Quarantine Backlog</h2>\n"
        "<table><thead><tr><th>Source ID</th><th>Title</th>"
        "<th>Topic</th><th>Items</th></tr></thead><tbody>\n"
        + (
            "".join(quarantine_rows)
            or '<tr><td colspan="4">No quarantined items pending.</td></tr>'
        )
        + "\n</tbody></table>\n"
        "</body>\n"
        "</html>\n"
    )


def export_html_dashboard(
    dataset: ExportDataset,
    manifest: Mapping[str, ManifestEntry],
    out_html: pathlib.Path,
) -> DashboardExportResult:
    """Write self-contained offline dashboard.html using write_if_changed."""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    html_text = render_dashboard(dataset, manifest)
    write_if_changed(out_html, html_text)
    quarantine_total = sum(lec.pending_quarantine_count for lec in dataset.lectures)
    return DashboardExportResult(
        html_path=out_html,
        lecture_count=len(dataset.lectures),
        conflict_count=len(dataset.conflicts),
        quarantine_count=quarantine_total,
    )
