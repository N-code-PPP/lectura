package com.lectura.core;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;

/** Obsidian Vault mirrors, conflicts report, safe NotebookLM bundler, and offline HTML dashboard. */
public final class MarkdownExporter {
    private MarkdownExporter() {}

    public static String renderConflictsReport(Models.ExportDataset dataset) {
        List<String> lines = new ArrayList<>();
        lines.add("# Lectura Cross-Lecture Clinical Conflicts");
        lines.add("");
        if (dataset.conflicts.isEmpty()) {
            lines.add("No cross-lecture clinical conflicts detected.");
            return String.join("\n", lines) + "\n";
        }
        lines.add("Detected **" + dataset.conflicts.size() + "** cross-lecture clinical value discrepancy(ies):");
        lines.add("");
        for (Models.ClinicalConflict c : dataset.conflicts) {
            lines.add("## " + c.entityKey + " (`" + c.topicBucket + "`, unit: `" + c.unitKind + "`)");
            lines.add("");
            lines.add("- **Conflicting values:** " + String.join(", ", c.distinctValues));
            lines.add("");
            List<List<String>> rows = new ArrayList<>();
            for (Models.ConflictCitation cit : c.citations) {
                rows.add(Arrays.asList(
                        escapeTableCell(cit.sourceId),
                        escapeTableCell(cit.lectureTitle),
                        escapeTableCell(cit.timestamp),
                        escapeTableCell(cit.valueText),
                        escapeTableCell(cit.contextQuote)
                ));
            }
            lines.addAll(formatMarkdownTable(
                    Arrays.asList("Source ID", "Lecture", "Timestamp", "Value", "Context Quote"),
                    rows
            ));
            lines.add("");
        }
        return String.join("\n", lines).trim() + "\n";
    }

    public static String escapeTableCell(String raw) {
        if (raw == null) return "";
        return raw.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>").replace("|", "\\|").trim();
    }

    public static List<String> formatMarkdownTable(List<String> headers, List<List<String>> rows) {
        int cols = headers.size();
        int[] widths = new int[cols];
        for (int i = 0; i < cols; i++) {
            widths[i] = headers.get(i).length();
        }
        for (List<String> row : rows) {
            for (int i = 0; i < cols; i++) {
                widths[i] = Math.max(widths[i], row.get(i).length());
            }
        }
        List<String> out = new ArrayList<>();
        out.add(padRow(headers, widths));
        StringBuilder sep = new StringBuilder("| ");
        for (int i = 0; i < cols; i++) {
            if (i > 0) sep.append(" | ");
            for (int k = 0; k < widths[i]; k++) sep.append('-');
        }
        sep.append(" |");
        out.add(sep.toString());
        for (List<String> row : rows) {
            out.add(padRow(row, widths));
        }
        return out;
    }

    private static String padRow(List<String> cells, int[] widths) {
        StringBuilder sb = new StringBuilder("| ");
        for (int i = 0; i < widths.length; i++) {
            if (i > 0) sb.append(" | ");
            String cell = cells.get(i);
            sb.append(cell);
            for (int k = cell.length(); k < widths[i]; k++) sb.append(' ');
        }
        sb.append(" |");
        return sb.toString();
    }

    private static String yamlQuote(String s) {
        String raw = s == null ? "" : s.replace("\r\n", " ").replace("\r", " ").replace("\n", " ");
        return "\"" + raw.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    public static Map<String, String> exportObsidian(Models.ExportDataset dataset) {
        Map<String, String> files = new LinkedHashMap<>();
        Set<String> mirroredTxSids = new TreeSet<>();
        Set<String> mirroredSynTopics = new TreeSet<>();

        for (Models.ResolvedLecture lec : dataset.lectures) {
            if (lec.transcriptText != null && !lec.transcriptText.trim().isEmpty()) {
                files.put("_transcripts/" + lec.entry.sourceId + "_transcript.md", lec.transcriptText);
                mirroredTxSids.add(lec.entry.sourceId);
            }
            if (lec.masterSynthesisText != null && !lec.masterSynthesisText.trim().isEmpty()) {
                files.put("_synthesis/" + lec.topicBucket + "_master.md", lec.masterSynthesisText);
                mirroredSynTopics.add(lec.topicBucket);
            }
        }

        Map<String, String> noteRelBySid = new LinkedHashMap<>();
        Map<String, List<Models.ResolvedLecture>> byTopic = new TreeMap<>();
        for (Models.ResolvedLecture lec : dataset.lectures) {
            byTopic.computeIfAbsent(lec.topicBucket, k -> new ArrayList<>()).add(lec);
            String topicSlug = Identity.slugifyWindows(lec.topicBucket, 50, "topic");
            String titleSlug = Identity.slugifyWindows(!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId, 45, "lecture");
            String relPath = topicSlug + "/" + lec.entry.sourceId + "_" + titleSlug + ".md";
            noteRelBySid.put(lec.entry.sourceId, relPath);
            files.put(relPath, renderObsidianLectureNote(
                    lec,
                    mirroredTxSids.contains(lec.entry.sourceId),
                    mirroredSynTopics.contains(lec.topicBucket)
            ));
        }

        // Write _index.md MOC
        List<String> moc = new ArrayList<>();
        moc.add("---");
        moc.add("lectura_managed: true");
        moc.add("title: \"Lectura Neurology MOC\"");
        moc.add("lecture_count: " + dataset.lectures.size());
        moc.add("conflict_count: " + dataset.conflicts.size());
        moc.add("---");
        moc.add("");
        moc.add("# Lectura Neurology Map of Content");
        moc.add("");
        moc.add("- **Total Lectures:** " + dataset.lectures.size());
        moc.add("- **Clinical Conflicts:** " + dataset.conflicts.size());
        moc.add("");
        for (Map.Entry<String, List<Models.ResolvedLecture>> e : byTopic.entrySet()) {
            String topic = e.getKey();
            moc.add("## " + RemNoteExporter.titleCaseTopic(topic) + " (`" + topic + "`)");
            moc.add("");
            if (mirroredSynTopics.contains(topic)) {
                moc.add("- [Master Synthesis](_synthesis/" + topic + "_master.md)");
            }
            for (Models.ResolvedLecture lec : e.getValue()) {
                String rel = noteRelBySid.get(lec.entry.sourceId);
                String title = !lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId;
                String vr = lec.freeTextGated ? " `[VISUAL REVIEW]`" : "";
                moc.add("- [" + title + "](" + rel + ") (`" + lec.entry.sourceId + "`)" + vr
                        + " — " + lec.clozes.size() + " clozes, " + lec.pendingQuarantineCount + " quarantined");
            }
            moc.add("");
        }
        moc.add("## Clinical Conflicts");
        moc.add("");
        if (dataset.conflicts.isEmpty()) {
            moc.add("- None detected.");
        } else {
            for (Models.ClinicalConflict c : dataset.conflicts) {
                moc.add("- **" + c.entityKey + "** (`" + c.topicBucket + "`): " + String.join(", ", c.distinctValues));
            }
        }
        files.put("_index.md", String.join("\n", moc).trim() + "\n");
        return files;
    }

    private static String renderObsidianLectureNote(Models.ResolvedLecture lec, boolean hasTx, boolean hasSyn) {
        Set<String> tags = new TreeSet<>();
        tags.add(lec.topicBucket);
        for (Models.ResolvedCloze c : lec.clozes) tags.addAll(Identity.sanitizeItemTags(c.tags));
        for (Models.ResolvedVignette v : lec.vignettes) tags.addAll(Identity.sanitizeItemTags(v.tags));
        for (Models.ResolvedProtocol p : lec.protocols) tags.addAll(Identity.sanitizeItemTags(p.tags));
        for (Models.ResolvedLocalization l : lec.localizations) tags.addAll(Identity.sanitizeItemTags(l.tags));

        List<String> lines = new ArrayList<>();
        lines.add("---");
        lines.add("lectura_managed: true");
        lines.add("source_id: " + yamlQuote(lec.entry.sourceId));
        lines.add("source_kind: " + yamlQuote(lec.entry.sourceKind));
        lines.add("topic_bucket: " + yamlQuote(lec.topicBucket));
        lines.add("title: " + yamlQuote(!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId));
        lines.add("speaker: " + yamlQuote(lec.pack.speaker));
        lines.add("needs_visual_review: " + (lec.pack.needsVisualReview ? "true" : "false"));
        lines.add("free_text_gated: " + (lec.freeTextGated ? "true" : "false"));
        lines.add("tags:");
        for (String t : tags) {
            lines.add("  - " + yamlQuote(t));
        }
        lines.add("---");
        lines.add("");
        lines.add("# " + (!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId));
        lines.add("");
        lines.add("- **Source ID:** `" + lec.entry.sourceId + "` (" + lec.entry.sourceKind + ")");
        if (!lec.pack.speaker.isEmpty()) lines.add("- **Speaker:** " + lec.pack.speaker);
        lines.add("- **Topic Bucket:** `" + lec.topicBucket + "`");
        if (!lec.entry.canonicalUrl.isEmpty()) lines.add("- **Source URL:** " + lec.entry.canonicalUrl);
        if (hasTx) lines.add("- **Transcript:** [Transcript](../_transcripts/" + lec.entry.sourceId + "_transcript.md)");
        if (hasSyn) lines.add("- **Topic Synthesis:** [Master Synthesis](../_synthesis/" + lec.topicBucket + "_master.md)");
        if (lec.freeTextGated) {
            String reason = !lec.pack.visualReviewReason.isEmpty() ? lec.pack.visualReviewReason : "Visual review pending";
            lines.add("");
            lines.add("> [!WARNING] Visual Review Pending (" + reason + "). Unverified executive summary, rules, and pearls are withheld.");
        }

        lines.add("");
        lines.add("## Executive Summary");
        lines.add("");
        lines.add(lec.freeTextGated ? "_Withheld until visual review is resolved._" : (!lec.pack.executiveSummary.isEmpty() ? lec.pack.executiveSummary : "_None_"));

        if (!lec.pack.outline.isEmpty()) {
            lines.add("");
            lines.add("## Outline");
            lines.add("");
            for (Models.OutlineSection sec : lec.pack.outline) {
                lines.add("- **[" + sec.timestamp + "] " + sec.heading + "**");
                for (String kp : sec.keyPoints) lines.add("  - " + kp);
            }
        }

        lines.add("");
        lines.add("## Clinical Rules, Cutoffs & Trials");
        lines.add("");
        if (lec.freeTextGated) {
            lines.add("_Withheld until visual review is resolved._");
        } else if (!lec.pack.clinicalRulesCutoffsAndTrials.isEmpty()) {
            for (String r : lec.pack.clinicalRulesCutoffsAndTrials) lines.add("- " + r);
        } else {
            lines.add("_None_");
        }

        if (!lec.localizations.isEmpty()) {
            lines.add("");
            lines.add("## Localization Chains");
            lines.add("");
            for (Models.ResolvedLocalization loc : lec.localizations) {
                String prefix = isQuar(loc.confidence, loc.isApprovedOverride) ? "[NEEDS VERIFY] " : "";
                String dup = loc.isDuplicate ? "(Duplicate of " + loc.duplicateOfLabel + ") " : "";
                lines.add("- **" + prefix + dup + loc.syndromeOrPresentation + "** (`" + loc.neuraxisLevel + "`) — " + loc.affectedStructures + ". Rule in/out: " + loc.keyRuleInOut + ". (" + loc.sourceLink.markdown() + ")");
            }
        }

        if (!lec.protocols.isEmpty()) {
            lines.add("");
            lines.add("## Ordered Protocols");
            lines.add("");
            for (Models.ResolvedProtocol p : lec.protocols) {
                String prefix = isQuar(p.confidence, p.isApprovedOverride) ? "[NEEDS VERIFY] " : "";
                String dup = p.isDuplicate ? "(Duplicate of " + p.duplicateOfLabel + ") " : "";
                lines.add("### " + prefix + dup + p.title + " (" + p.triggerContext + ") — " + p.sourceLink.markdown());
                lines.add("");
                for (int i = 0; i < p.steps.size(); i++) lines.add((i + 1) + ". " + p.steps.get(i));
                lines.add("");
            }
        }

        if (!lec.comparisons.isEmpty()) {
            lines.add("");
            lines.add("## Comparison Tables");
            lines.add("");
            List<List<String>> rows = new ArrayList<>();
            for (Models.ResolvedComparison row : lec.comparisons) {
                rows.add(Arrays.asList(
                        escapeTableCell(row.tableGroup),
                        escapeTableCell(row.entity),
                        escapeTableCell(row.localizationOrMechanism),
                        escapeTableCell(row.hallmarkFeatures),
                        escapeTableCell(row.workupAndImaging),
                        escapeTableCell(row.managementAndPitfalls),
                        isQuar(row.confidence, row.isApprovedOverride) ? "[NEEDS VERIFY]" : "Clean",
                        escapeTableCell(row.sourceLink.markdown())
                ));
            }
            lines.addAll(formatMarkdownTable(
                    Arrays.asList("Group", "Entity", "Mechanism", "Hallmarks", "Workup", "Pitfalls", "Status", "Source"),
                    rows
            ));
        }

        lines.add("");
        lines.add("## Clinical Pearls & Pitfalls");
        lines.add("");
        if (lec.freeTextGated) {
            lines.add("_Withheld until visual review is resolved._");
        } else if (!lec.pack.clinicalPearlsAndPitfalls.isEmpty()) {
            for (String p : lec.pack.clinicalPearlsAndPitfalls) lines.add("- " + p);
        } else {
            lines.add("_None_");
        }

        if (!lec.clozes.isEmpty()) {
            lines.add("");
            lines.add("## High-Yield Cloze Facts");
            lines.add("");
            for (Models.ResolvedCloze c : lec.clozes) {
                List<String> badges = new ArrayList<>();
                if (isQuar(c.confidence, c.isApprovedOverride)) badges.add("[NEEDS VERIFY]");
                if (c.isDuplicate) badges.add("[DUP of " + c.duplicateOfLabel + "]");
                String badge = badges.isEmpty() ? "" : String.join(" ", badges) + " ";
                String plain = ExportCore.unwrapClozePlain(c.clozeText);
                String det = c.extraDetail.isEmpty() ? "" : " — " + c.extraDetail;
                lines.add("- " + badge + plain + det + " (" + c.sourceLink.markdown() + ")");
            }
        }

        if (!lec.vignettes.isEmpty()) {
            lines.add("");
            lines.add("## Clinical Vignettes");
            lines.add("");
            for (Models.ResolvedVignette v : lec.vignettes) {
                String prefix = isQuar(v.confidence, v.isApprovedOverride) ? "[NEEDS VERIFY] " : "";
                lines.add("- **" + prefix + v.stem + "** *Q: " + v.question + "* → **A:** " + v.answer + " (" + v.localizationAndRationale + ") (" + v.sourceLink.markdown() + ")");
            }
        }

        return String.join("\n", lines).trim() + "\n";
    }

    private static boolean isQuar(String conf, boolean approvedOverride) {
        return !"high".equals(conf) && !approvedOverride;
    }

    public static Map<String, String> exportNotebooklm(Models.ExportDataset dataset, Models.ExportOptions opts) {
        Map<String, String> files = new LinkedHashMap<>();
        Map<String, List<Models.ResolvedLecture>> byTopic = new TreeMap<>();
        for (Models.ResolvedLecture lec : dataset.lectures) {
            byTopic.computeIfAbsent(lec.topicBucket, k -> new ArrayList<>()).add(lec);
        }
        int cap = Math.max(opts.notebooklmWordCap, 100);

        for (Map.Entry<String, List<Models.ResolvedLecture>> e : byTopic.entrySet()) {
            String topic = e.getKey();
            List<String> blocks = new ArrayList<>();
            for (Models.ResolvedLecture lec : e.getValue()) {
                blocks.addAll(buildLectureNotebookBlocks(lec, opts));
            }
            List<String> parts = packBlocksIntoParts(topic, blocks, cap);
            String topicSlug = Identity.slugifyWindows(topic, 45, "topic");
            for (int i = 0; i < parts.size(); i++) {
                files.put(String.format(Locale.US, "%s_p%02d.md", topicSlug, i + 1), parts.get(i));
            }
        }

        files.put("prompts.md",
                "# Lectura NotebookLM Prompt Library\n\n"
                        + "## Audio Overview Steering Prompt\n"
                        + "Focus on localization anatomy, acute emergency thresholds, drug dosing, and common exam pitfalls. "
                        + "Explicitly resolve any flagged clinical dose differences by citing exact timestamps.\n\n"
                        + "## Differential & Localization Matrix Prompt\n"
                        + "Build a structured differential table comparing presentation, neuraxis level, imaging/EEG/EMG findings, and contraindications.\n"
        );
        return files;
    }

    private static List<String> buildLectureNotebookBlocks(Models.ResolvedLecture lec, Models.ExportOptions opts) {
        List<String> blocks = new ArrayList<>();
        StringBuilder hdr = new StringBuilder();
        hdr.append("## ").append(!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId)
                .append(" [`").append(lec.entry.sourceId).append("`]\n");
        hdr.append("Source: ").append(lec.entry.sourceKind).append(" | Speaker: ")
                .append(!lec.pack.speaker.isEmpty() ? lec.pack.speaker : "Unknown");
        if (!lec.freeTextGated && !lec.pack.executiveSummary.isEmpty()) {
            hdr.append("\n\n**Executive Summary:** ").append(lec.pack.executiveSummary);
        }
        blocks.add(hdr.toString());

        if (!lec.freeTextGated && !lec.pack.clinicalRulesCutoffsAndTrials.isEmpty()) {
            StringBuilder rb = new StringBuilder("### Clinical Rules, Cutoffs & Trials");
            for (String r : lec.pack.clinicalRulesCutoffsAndTrials) rb.append("\n- ").append(r);
            blocks.add(rb.toString());
        }
        if (!lec.freeTextGated && !lec.pack.clinicalPearlsAndPitfalls.isEmpty()) {
            StringBuilder pb = new StringBuilder("### Clinical Pearls & Pitfalls");
            for (String p : lec.pack.clinicalPearlsAndPitfalls) pb.append("\n- ").append(p);
            blocks.add(pb.toString());
        }
        for (Models.ResolvedCloze c : lec.clozes) {
            if (c.isDuplicate || isQuar(c.confidence, c.isApprovedOverride)) continue;
            String plain = ExportCore.unwrapClozePlain(c.clozeText);
            String extra = c.extraDetail.isEmpty() ? "" : " (" + c.extraDetail + ")";
            String quote = c.evidenceQuote.isEmpty() ? "" : " Quote: \"" + c.evidenceQuote + "\"";
            blocks.add("- [Fact @ " + c.timestamp + "] " + plain + extra + "." + quote);
        }
        for (Models.ResolvedProtocol p : lec.protocols) {
            if (p.isDuplicate || isQuar(p.confidence, p.isApprovedOverride)) continue;
            StringBuilder st = new StringBuilder();
            for (int i = 0; i < p.steps.size(); i++) {
                if (i > 0) st.append(" -> ");
                st.append(i + 1).append(". ").append(p.steps.get(i));
            }
            blocks.add("- [Protocol @ " + p.timestamp + "] **" + p.title + "** (" + p.triggerContext + "): " + st);
        }
        for (Models.ResolvedLocalization l : lec.localizations) {
            if (l.isDuplicate || isQuar(l.confidence, l.isApprovedOverride)) continue;
            blocks.add("- [Localization @ " + l.timestamp + "] **" + l.syndromeOrPresentation + "** (" + l.neuraxisLevel + "): " + l.affectedStructures + ". " + l.keyRuleInOut);
        }
        for (Models.ResolvedComparison r : lec.comparisons) {
            if (r.isDuplicate || isQuar(r.confidence, r.isApprovedOverride)) continue;
            blocks.add("- [Comparison: " + r.tableGroup + " @ " + r.timestamp + "] **" + r.entity + "**: " + r.hallmarkFeatures + "; Pitfalls: " + r.managementAndPitfalls);
        }
        if (opts.notebooklmIncludeQa) {
            for (Models.ResolvedVignette v : lec.vignettes) {
                if (v.isDuplicate || isQuar(v.confidence, v.isApprovedOverride)) continue;
                blocks.add("- [Vignette @ " + v.timestamp + "] " + v.stem + " Q: " + v.question + " A: " + v.answer + " (" + v.localizationAndRationale + ")");
            }
        }
        if (opts.notebooklmIncludeTranscripts && lec.transcriptText != null && !lec.transcriptText.trim().isEmpty()) {
            blocks.add("### Transcript (`" + lec.entry.sourceId + "`)\n\n" + lec.transcriptText.trim());
        }
        return blocks;
    }

    private static List<String> packBlocksIntoParts(String topic, List<String> blocks, int cap) {
        String header = "# " + RemNoteExporter.titleCaseTopic(topic) + " — NotebookLM Curated Bundle";
        int effectiveCap = Math.max(cap - countWords(header) - 3, 50);
        List<String> normalized = new ArrayList<>();
        for (String b : blocks) {
            if (b != null && !b.trim().isEmpty()) {
                splitOversizedBlock(b.trim(), effectiveCap, normalized);
            }
        }
        if (normalized.isEmpty()) return Collections.emptyList();

        List<List<String>> parts = new ArrayList<>();
        List<String> cur = new ArrayList<>();
        int curWords = 0;
        for (String blk : normalized) {
            int w = countWords(blk);
            if (!cur.isEmpty() && curWords + w > effectiveCap) {
                parts.add(cur);
                cur = new ArrayList<>();
                curWords = 0;
            }
            cur.add(blk);
            curWords += w;
        }
        if (!cur.isEmpty()) parts.add(cur);

        List<String> out = new ArrayList<>();
        for (int i = 0; i < parts.size(); i++) {
            out.add(header + " (Part " + (i + 1) + "/" + parts.size() + ")\n\n" + String.join("\n\n", parts.get(i)) + "\n");
        }
        return out;
    }

    private static void splitOversizedBlock(String block, int limit, List<String> out) {
        if (countWords(block) <= limit) {
            out.add(block);
            return;
        }
        String[] paras = block.split("\\n\\n+");
        List<String> cur = new ArrayList<>();
        int curWords = 0;
        for (String p : paras) {
            String trimmed = p.trim();
            if (trimmed.isEmpty()) continue;
            String[] words = trimmed.split("\\s+");
            if (words.length > limit) {
                if (!cur.isEmpty()) {
                    out.add(String.join("\n\n", cur));
                    cur.clear();
                    curWords = 0;
                }
                for (int i = 0; i < words.length; i += limit) {
                    int end = Math.min(i + limit, words.length);
                    out.add(String.join(" ", Arrays.copyOfRange(words, i, end)));
                }
            } else if (!cur.isEmpty() && curWords + words.length > limit) {
                out.add(String.join("\n\n", cur));
                cur.clear();
                cur.add(trimmed);
                curWords = words.length;
            } else {
                cur.add(trimmed);
                curWords += words.length;
            }
        }
        if (!cur.isEmpty()) out.add(String.join("\n\n", cur));
    }

    private static int countWords(String s) {
        String t = s.trim();
        return t.isEmpty() ? 0 : t.split("\\s+").length;
    }

    public static String buildTopicClusterMarkdown(Models.ExportDataset dataset, String topicBucket) {
        List<Models.ResolvedLecture> matching = new ArrayList<>();
        for (Models.ResolvedLecture lec : dataset.lectures) {
            if (topicBucket == null || topicBucket.isEmpty() || topicBucket.equals(lec.topicBucket)) {
                matching.add(lec);
            }
        }
        if (matching.isEmpty()) {
            return "No validated lectures found for topic `" + topicBucket + "`.\n";
        }
        List<String> lines = new ArrayList<>();
        for (Models.ResolvedLecture lec : matching) {
            String sid = lec.entry.sourceId;
            lines.add("## " + (!lec.pack.title.isEmpty() ? lec.pack.title : sid) + " (`" + sid + "`)");
            lines.add("");
            if (!lec.freeTextGated) {
                if (!lec.pack.executiveSummary.isEmpty()) lines.add("- Summary [" + sid + " @ 00:00]: " + lec.pack.executiveSummary);
                for (String r : lec.pack.clinicalRulesCutoffsAndTrials) lines.add("- Rule/Trial [" + sid + " @ 00:00]: " + r);
                for (String p : lec.pack.clinicalPearlsAndPitfalls) lines.add("- Pearl [" + sid + " @ 00:00]: " + p);
            }
            for (Models.ResolvedCloze c : lec.clozes) {
                if (c.isDuplicate || isQuar(c.confidence, c.isApprovedOverride)) continue;
                lines.add("- Fact [" + sid + " @ " + c.timestamp + "]: " + ExportCore.unwrapClozePlain(c.clozeText));
            }
            for (Models.ResolvedLocalization l : lec.localizations) {
                if (l.isDuplicate || isQuar(l.confidence, l.isApprovedOverride)) continue;
                lines.add("- Localization [" + sid + " @ " + l.timestamp + "]: " + l.syndromeOrPresentation + " (" + l.neuraxisLevel + ") -> " + l.affectedStructures);
            }
            for (Models.ResolvedProtocol p : lec.protocols) {
                if (p.isDuplicate || isQuar(p.confidence, p.isApprovedOverride)) continue;
                lines.add("- Protocol [" + sid + " @ " + p.timestamp + "]: " + p.title + " (" + p.triggerContext + ") -> " + String.join(" | ", p.steps));
            }
            lines.add("");
        }
        return String.join("\n", lines).trim() + "\n";
    }

    public static String buildSynthesisPrompt(Models.ExportDataset dataset, String topicBucket) {
        String resolved = Validator.resolveTopicBucket(topicBucket, "");
        String cluster = buildTopicClusterMarkdown(dataset, resolved);
        return "# Lectura Topic Synthesis Request: " + resolved + "\n\n"
                + "Synthesize ONLY the verified clinical facts, doses, localizations, and protocols below.\n"
                + "Cite `[source_id @ MM:SS]` on clinical criteria and explicitly flag any contradictions.\n\n"
                + cluster;
    }

    public static String renderDashboardHtml(Models.ExportDataset dataset, Map<String, Models.ManifestEntry> manifest) {
        int totalManifest = manifest.size();
        int validated = dataset.lectures.size();
        int pending = 0;
        int repair = 0;
        for (Models.ManifestEntry e : manifest.values()) {
            if ("PENDING".equals(e.status) || "TRANSCRIBED".equals(e.status)) pending++;
            else if ("REPAIR_NEEDED".equals(e.status)) repair++;
        }

        Map<String, int[]> topicStats = new TreeMap<>();
        int totalClean = 0;
        int totalQuar = 0;
        StringBuilder vrRows = new StringBuilder();
        StringBuilder qRows = new StringBuilder();

        for (Models.ResolvedLecture lec : dataset.lectures) {
            int[] st = topicStats.computeIfAbsent(lec.topicBucket, k -> new int[3]);
            st[0]++;
            int clean = 0;
            for (Models.ResolvedCloze c : lec.clozes) if (!c.isDuplicate && !isQuar(c.confidence, c.isApprovedOverride)) clean++;
            for (Models.ResolvedVignette v : lec.vignettes) if (!v.isDuplicate && !isQuar(v.confidence, v.isApprovedOverride)) clean++;
            for (Models.ResolvedProtocol p : lec.protocols) if (!p.isDuplicate && !isQuar(p.confidence, p.isApprovedOverride)) clean++;
            for (Models.ResolvedLocalization l : lec.localizations) if (!l.isDuplicate && !isQuar(l.confidence, l.isApprovedOverride)) clean++;
            st[1] += clean;
            st[2] += lec.pendingQuarantineCount;
            totalClean += clean;
            totalQuar += lec.pendingQuarantineCount;

            String sSid = AnkiExporter.escapeHtml(lec.entry.sourceId);
            String sTitle = AnkiExporter.escapeHtml(!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId);
            String sTopic = AnkiExporter.escapeHtml(lec.topicBucket);
            if (lec.freeTextGated) {
                vrRows.append("<tr><td><code>").append(sSid).append("</code></td><td>").append(sTitle)
                        .append("</td><td>").append(sTopic).append("</td><td>")
                        .append(AnkiExporter.escapeHtml(!lec.pack.visualReviewReason.isEmpty() ? lec.pack.visualReviewReason : "Visual review pending"))
                        .append("</td></tr>");
            }
            if (lec.pendingQuarantineCount > 0) {
                qRows.append("<tr><td><code>").append(sSid).append("</code></td><td>").append(sTitle)
                        .append("</td><td>").append(sTopic).append("</td><td>").append(lec.pendingQuarantineCount).append("</td></tr>");
            }
        }

        StringBuilder covRows = new StringBuilder();
        for (Map.Entry<String, int[]> e : topicStats.entrySet()) {
            covRows.append("<tr><td><code>").append(AnkiExporter.escapeHtml(e.getKey())).append("</code></td><td>")
                    .append(e.getValue()[0]).append("</td><td>").append(e.getValue()[1]).append("</td><td>")
                    .append(e.getValue()[2]).append("</td></tr>");
        }
        StringBuilder confRows = new StringBuilder();
        for (Models.ClinicalConflict c : dataset.conflicts) {
            StringBuilder cits = new StringBuilder();
            for (int i = 0; i < c.citations.size(); i++) {
                if (i > 0) cits.append("; ");
                Models.ConflictCitation cit = c.citations.get(i);
                cits.append(cit.sourceId).append(" @ ").append(cit.timestamp);
            }
            confRows.append("<tr><td><strong>").append(AnkiExporter.escapeHtml(c.entityKey)).append("</strong></td><td><code>")
                    .append(AnkiExporter.escapeHtml(c.topicBucket)).append("</code></td><td>")
                    .append(AnkiExporter.escapeHtml(String.join(", ", c.distinctValues))).append("</td><td>")
                    .append(AnkiExporter.escapeHtml(cits.toString())).append("</td></tr>");
        }

        return "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
                + "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
                + "<title>Lectura Offline Study Dashboard</title>\n<style>\n"
                + "body{font-family:system-ui,-apple-system,sans-serif;margin:1.25rem;background:#f8fafc;color:#0f172a;line-height:1.5}\n"
                + ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:.75rem;margin:1rem 0}\n"
                + ".card{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:.85rem}\n"
                + ".num{font-size:1.5rem;font-weight:700;color:#1d4ed8}.label{font-size:.8rem;color:#475569}\n"
                + "table{width:100%;border-collapse:collapse;background:#fff;margin-top:.6rem;border:1px solid #cbd5e1}\n"
                + "th,td{text-align:left;padding:.5rem;border-bottom:1px solid #e2e8f0;font-size:.9rem}th{background:#f1f5f9}\n"
                + "code{background:#e2e8f0;padding:.1rem .3rem;border-radius:4px}\n</style>\n</head>\n<body>\n"
                + "<h1>Lectura Study Compiler Dashboard</h1>\n<div class=\"grid\">\n"
                + "<div class=\"card\"><div class=\"num\">" + validated + "/" + totalManifest + "</div><div class=\"label\">Validated Lectures</div></div>\n"
                + "<div class=\"card\"><div class=\"num\">" + totalClean + "</div><div class=\"label\">Clean Cards</div></div>\n"
                + "<div class=\"card\"><div class=\"num\">" + totalQuar + "</div><div class=\"label\">Quarantine Backlog</div></div>\n"
                + "<div class=\"card\"><div class=\"num\">" + dataset.conflicts.size() + "</div><div class=\"label\">Clinical Conflicts</div></div>\n"
                + "<div class=\"card\"><div class=\"num\">" + pending + "/" + repair + "</div><div class=\"label\">Pending / Repair</div></div>\n"
                + "</div>\n<h2>Subspecialty Coverage</h2>\n"
                + "<table><thead><tr><th>Topic</th><th>Lectures</th><th>Clean Cards</th><th>Quarantined</th></tr></thead><tbody>"
                + (covRows.length() > 0 ? covRows : "<tr><td colspan=\"4\">No validated lectures yet.</td></tr>")
                + "</tbody></table>\n<h2>Clinical Conflicts</h2>\n"
                + "<table><thead><tr><th>Entity</th><th>Topic</th><th>Values</th><th>Citations</th></tr></thead><tbody>"
                + (confRows.length() > 0 ? confRows : "<tr><td colspan=\"4\">No clinical conflicts detected.</td></tr>")
                + "</tbody></table>\n<h2>Visual Review Queue</h2>\n"
                + "<table><thead><tr><th>Source ID</th><th>Title</th><th>Topic</th><th>Reason</th></tr></thead><tbody>"
                + (vrRows.length() > 0 ? vrRows : "<tr><td colspan=\"4\">No visual reviews pending.</td></tr>")
                + "</tbody></table>\n<h2>Quarantine Backlog</h2>\n"
                + "<table><thead><tr><th>Source ID</th><th>Title</th><th>Topic</th><th>Items</th></tr></thead><tbody>"
                + (qRows.length() > 0 ? qRows : "<tr><td colspan=\"4\">No quarantined items pending.</td></tr>")
                + "</tbody></table>\n</body>\n</html>\n";
    }
}
