package com.lectura.core;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** RemNote Markdown exporter with single-pass full-delimiter AST sanitizer matching Python. */
public final class RemNoteExporter {
    private RemNoteExporter() {}

    public static final Pattern REMNOTE_DELIM_RE = Pattern.compile(
            "\\{\\(\\{"
                    + "|\\}\\)\\}"
                    + "|\\{\\{"
                    + "|\\}\\}"
                    + "|::>"
                    + "|::<"
                    + "|:>>"
                    + "|:<<"
                    + "|;;>"
                    + "|;;<"
                    + "|;>>"
                    + "|;<<"
                    + "|>>>"
                    + "|<<<"
                    + "|>>="
                    + "|<><"
                    + "|:{2,}"
                    + "|;{2,}"
                    + "|:[A-Za-z]>"
                    + "|>>"
                    + "|<<"
                    + "|<>"
                    + "|>-"
                    + "|:>"
                    + "|:<"
                    + "|:-"
                    + "|;>"
                    + "|;<"
                    + "|;-"
                    + "|={2,}"
    );
    private static final Pattern SANITIZE_STEP_RE = Pattern.compile("[\\r\\n]+|" + REMNOTE_DELIM_RE.pattern());
    private static final Pattern MULTI_SPACES_RE = Pattern.compile("[ \\t]{2,}");

    private static final Map<String, String> DELIM_REPLACEMENTS;
    static {
        Map<String, String> d = new HashMap<>();
        d.put("{({", "((");
        d.put("})}", "))");
        d.put("{{", "[[");
        d.put("}}", "]]");
        d.put("::>", " (rel) ");
        d.put("::<", " (rel) ");
        d.put(":>>", " (rel) ");
        d.put(":<<", " (rel) ");
        d.put(";;>", " (rel) ");
        d.put(";;<", " (rel) ");
        d.put(";>>", " (rel) ");
        d.put(";<<", " (rel) ");
        d.put(">>>", " (multi) ");
        d.put("<<<", " (multi) ");
        d.put(">>=", " (def) ");
        d.put("<><", " (cmp) ");
        d.put(">>", " (to) ");
        d.put("<<", " (from) ");
        d.put("<>", " (vs) ");
        d.put(">-", " (disabled) ");
        d.put(":>", " (fwd) ");
        d.put(":<", " (rev) ");
        d.put(":-", " (note) ");
        d.put(";>", " (fwd) ");
        d.put(";<", " (rev) ");
        d.put(";-", " (note) ");
        DELIM_REPLACEMENTS = Collections.unmodifiableMap(d);
    }

    public static final class ClozeRender {
        public final String rendered;
        public final List<String> warnings;

        public ClozeRender(String rendered, List<String> warnings) {
            this.rendered = rendered;
            this.warnings = warnings;
        }
    }

    public static final class RemNoteExportResult {
        public final Map<String, String> files = new LinkedHashMap<>();
        public int cardCount = 0;
        public int quarantineCount = 0;
        public final List<String> warnings = new ArrayList<>();
    }

    private static String replacementFor(String token) {
        if (token.indexOf('\n') >= 0 || token.indexOf('\r') >= 0) {
            return " ";
        }
        String mapped = DELIM_REPLACEMENTS.get(token);
        if (mapped != null) {
            return mapped;
        }
        if (token.startsWith("::")) {
            return " / ";
        }
        if (token.startsWith(";;")) {
            return " , ";
        }
        if (token.startsWith("==")) {
            return "=";
        }
        if (token.startsWith(":") && token.endsWith(">")) {
            return " (opt) ";
        }
        return " ";
    }

    private static String sanitizeInlinePreserveEdges(String raw) {
        if (raw == null || raw.isEmpty()) {
            return "";
        }
        Matcher m = SANITIZE_STEP_RE.matcher(raw);
        StringBuilder sb = new StringBuilder(raw.length());
        int last = 0;
        while (m.find()) {
            sb.append(raw, last, m.start());
            sb.append(replacementFor(m.group(0)));
            last = m.end();
        }
        sb.append(raw, last, raw.length());
        return MULTI_SPACES_RE.matcher(sb.toString()).replaceAll(" ");
    }

    public static String sanitizeRemnoteText(String raw) {
        return sanitizeInlinePreserveEdges(raw).trim();
    }

    public static boolean containsRemnoteDelimiter(String text) {
        return text != null && REMNOTE_DELIM_RE.matcher(text).find();
    }

    public static ClozeRender formatRemnoteCloze(String rawCloze) {
        List<String> warnings = new ArrayList<>();
        List<Identity.ClozeNode> ast;
        try {
            ast = Identity.parseClozeAst(rawCloze, true);
        } catch (Identity.ClozeParseException ex) {
            warnings.add("Invalid cloze syntax (" + ex.getMessage() + "); rendered sanitized plain text.");
            return new ClozeRender(sanitizeRemnoteText(rawCloze), warnings);
        }

        List<Identity.ClozeSpan> spans = new ArrayList<>();
        Map<Integer, Integer> indexCounts = new TreeMap<>();
        for (Identity.ClozeNode node : ast) {
            if (node instanceof Identity.ClozeSpan) {
                Identity.ClozeSpan span = (Identity.ClozeSpan) node;
                spans.add(span);
                Integer prev = indexCounts.get(Integer.valueOf(span.index));
                indexCounts.put(Integer.valueOf(span.index), Integer.valueOf(prev == null ? 1 : prev.intValue() + 1));
            }
        }
        if (spans.size() > 3) {
            warnings.add("Cloze has " + spans.size() + " blanks (>3); RemNote recommends <=3 blanks per card.");
        }
        List<Integer> grouped = new ArrayList<>();
        for (Map.Entry<Integer, Integer> e : indexCounts.entrySet()) {
            if (e.getValue().intValue() > 1) {
                grouped.add(e.getKey());
            }
        }
        if (!grouped.isEmpty()) {
            warnings.add("Cloze groups multiple blanks under index " + grouped + ".");
        }

        StringBuilder out = new StringBuilder();
        for (Identity.ClozeNode node : ast) {
            if (node instanceof Identity.ClozeSpan) {
                Identity.ClozeSpan span = (Identity.ClozeSpan) node;
                String ans = sanitizeRemnoteText(span.answer);
                if (ans.isEmpty()) {
                    ans = "[blank]";
                }
                String hint = sanitizeRemnoteText(span.hint);
                if (!hint.isEmpty()) {
                    out.append("{{").append(ans).append("}}{({").append(hint).append("})}");
                } else {
                    out.append("{{").append(ans).append("}}");
                }
            } else {
                out.append(sanitizeInlinePreserveEdges(((Identity.TextRun) node).text));
            }
        }
        String rendered = MULTI_SPACES_RE.matcher(out.toString()).replaceAll(" ").trim();
        return new ClozeRender(rendered, warnings);
    }

    private static String unwrapClozePlain(String rawCloze) {
        return sanitizeRemnoteText(ExportCore.unwrapClozePlain(rawCloze));
    }

    private static String formatSourceCitation(Models.SourceLink primary, List<Models.SourceLink> secondary) {
        List<Models.SourceLink> all = new ArrayList<>();
        all.add(primary);
        if (secondary != null) {
            all.addAll(secondary);
        }
        List<String> rendered = new ArrayList<>();
        for (Models.SourceLink link : all) {
            String safeLabel = sanitizeRemnoteText(link.label);
            if (link.url != null && !link.url.isEmpty()) {
                rendered.add("[" + safeLabel + "](" + link.url + ")");
            } else {
                rendered.add(safeLabel);
            }
        }
        return String.join("; ", rendered);
    }

    private static void appendDetailLine(List<String> lines, String indent, boolean useEcd, List<String> parts) {
        List<String> cleaned = new ArrayList<>();
        for (String p : parts) {
            if (p != null && !p.isEmpty()) {
                cleaned.add(p);
            }
        }
        if (cleaned.isEmpty()) {
            return;
        }
        String body = String.join(" | ", cleaned);
        if (useEcd) {
            lines.add(indent + "- #[[Extra Card Detail]] " + body);
        } else {
            lines.add(indent + "- " + body);
        }
    }

    private static boolean isQuarantined(String conf, boolean approvedOverride) {
        return !"high".equals(conf) && !approvedOverride;
    }

    private static void renderLectureBlock(Models.ResolvedLecture lec, boolean useEcd, List<String> lines, RemNoteExportResult res) {
        String title = sanitizeRemnoteText(!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId);
        String speaker = sanitizeRemnoteText(lec.pack.speaker);
        String meta = !speaker.isEmpty() ? title + " (" + speaker + ")" : title;
        if (lec.freeTextGated) {
            meta += " [VISUAL REVIEW PENDING]";
        }
        lines.add("- " + meta + " [" + lec.entry.sourceId + "]");
        if (!lec.freeTextGated && !lec.pack.executiveSummary.isEmpty()) {
            lines.add("    - Summary: " + sanitizeRemnoteText(lec.pack.executiveSummary));
        }

        for (Models.ResolvedCloze c : lec.clozes) {
            if (c.isDuplicate) {
                String snippet = unwrapClozePlain(c.clozeText);
                if (snippet.length() > 80) snippet = snippet.substring(0, 80);
                String dupRef = sanitizeRemnoteText(!c.duplicateOfLabel.isEmpty() ? c.duplicateOfLabel : c.duplicateOfGuid);
                lines.add("    - Duplicate of " + dupRef + " >- " + snippet + " (" + formatSourceCitation(c.sourceLink, c.secondaryLinks) + ")");
                continue;
            }
            boolean quar = isQuarantined(c.confidence, c.isApprovedOverride);
            if (quar) {
                lines.add("    - [QUARANTINE] >- " + unwrapClozePlain(c.clozeText));
                res.quarantineCount++;
            } else {
                ClozeRender cr = formatRemnoteCloze(c.clozeText);
                for (String w : cr.warnings) {
                    res.warnings.add("[" + c.guid + "] " + w);
                }
                lines.add("    - " + cr.rendered);
                res.cardCount++;
            }
            appendDetailLine(lines, "        ", useEcd, Arrays.asList(
                    c.extraDetail.isEmpty() ? "" : sanitizeRemnoteText(c.extraDetail),
                    c.evidenceQuote.isEmpty() ? "" : "Quote: " + sanitizeRemnoteText(c.evidenceQuote),
                    "Source: " + formatSourceCitation(c.sourceLink, c.secondaryLinks)
            ));
        }

        for (Models.ResolvedVignette v : lec.vignettes) {
            if (v.isDuplicate) {
                String dupRef = sanitizeRemnoteText(!v.duplicateOfLabel.isEmpty() ? v.duplicateOfLabel : v.duplicateOfGuid);
                String stem = sanitizeRemnoteText(v.stem);
                if (stem.length() > 70) stem = stem.substring(0, 70);
                lines.add("    - Duplicate of " + dupRef + " >- " + stem + " (" + formatSourceCitation(v.sourceLink, v.secondaryLinks) + ")");
                continue;
            }
            boolean quar = isQuarantined(v.confidence, v.isApprovedOverride);
            String stem = sanitizeRemnoteText(v.stem);
            String q = sanitizeRemnoteText(v.question);
            String ans = sanitizeRemnoteText(v.answer);
            String front = (!stem.isEmpty() && !q.isEmpty()) ? stem + " \u2014 " + q : (!stem.isEmpty() ? stem : q);
            if (quar) {
                lines.add("    - [QUARANTINE] " + front + " >- " + ans);
                res.quarantineCount++;
            } else {
                lines.add("    - " + front + " >> " + ans);
                res.cardCount++;
            }
            appendDetailLine(lines, "        ", useEcd, Arrays.asList(
                    v.localizationAndRationale.isEmpty() ? "" : "Rationale: " + sanitizeRemnoteText(v.localizationAndRationale),
                    v.evidenceQuote.isEmpty() ? "" : "Quote: " + sanitizeRemnoteText(v.evidenceQuote),
                    "Source: " + formatSourceCitation(v.sourceLink, v.secondaryLinks)
            ));
        }

        for (Models.ResolvedProtocol p : lec.protocols) {
            if (p.isDuplicate) {
                String dupRef = sanitizeRemnoteText(!p.duplicateOfLabel.isEmpty() ? p.duplicateOfLabel : p.duplicateOfGuid);
                lines.add("    - Duplicate of " + dupRef + " >- " + sanitizeRemnoteText(p.title) + " (" + formatSourceCitation(p.sourceLink, p.secondaryLinks) + ")");
                continue;
            }
            boolean quar = isQuarantined(p.confidence, p.isApprovedOverride);
            String pTitle = sanitizeRemnoteText(p.title);
            String trig = sanitizeRemnoteText(p.triggerContext);
            String head = !trig.isEmpty() ? pTitle + " (" + trig + ")" : pTitle;
            if (quar) {
                lines.add("    - [QUARANTINE] " + head + " >-1.");
                res.quarantineCount++;
            } else {
                lines.add("    - " + head + " >>1.");
                res.cardCount++;
            }
            for (String step : p.steps) {
                String ss = sanitizeRemnoteText(step);
                if (!ss.isEmpty()) {
                    lines.add("        - " + ss);
                }
            }
            appendDetailLine(lines, "        ", useEcd, Arrays.asList(
                    p.evidenceQuote.isEmpty() ? "" : "Quote: " + sanitizeRemnoteText(p.evidenceQuote),
                    "Source: " + formatSourceCitation(p.sourceLink, p.secondaryLinks)
            ));
        }

        for (Models.ResolvedLocalization l : lec.localizations) {
            if (l.isDuplicate) {
                String dupRef = sanitizeRemnoteText(!l.duplicateOfLabel.isEmpty() ? l.duplicateOfLabel : l.duplicateOfGuid);
                lines.add("    - Duplicate of " + dupRef + " >- " + sanitizeRemnoteText(l.syndromeOrPresentation) + " (" + formatSourceCitation(l.sourceLink, l.secondaryLinks) + ")");
                continue;
            }
            boolean quar = isQuarantined(l.confidence, l.isApprovedOverride);
            String syn = sanitizeRemnoteText(l.syndromeOrPresentation);
            String lvl = sanitizeRemnoteText(l.neuraxisLevel);
            String head = !lvl.isEmpty() ? syn + " [" + lvl + "]" : syn;
            if (quar) {
                lines.add("    - [QUARANTINE] " + head + " >-");
                res.quarantineCount++;
            } else {
                lines.add("    - " + head + " >>>");
                res.cardCount++;
            }
            if (!l.affectedStructures.isEmpty()) {
                lines.add("        - Structures: " + sanitizeRemnoteText(l.affectedStructures));
            }
            if (!l.vascularOrAnatomicCorrelate.isEmpty()) {
                lines.add("        - Correlate: " + sanitizeRemnoteText(l.vascularOrAnatomicCorrelate));
            }
            if (!l.keyRuleInOut.isEmpty()) {
                lines.add("        - Rule in/out: " + sanitizeRemnoteText(l.keyRuleInOut));
            }
            appendDetailLine(lines, "        ", useEcd, Arrays.asList(
                    l.evidenceQuote.isEmpty() ? "" : "Quote: " + sanitizeRemnoteText(l.evidenceQuote),
                    "Source: " + formatSourceCitation(l.sourceLink, l.secondaryLinks)
            ));
        }

        for (Models.ResolvedComparison r : lec.comparisons) {
            if (r.isDuplicate) {
                String dupRef = sanitizeRemnoteText(!r.duplicateOfLabel.isEmpty() ? r.duplicateOfLabel : r.duplicateOfGuid);
                lines.add("    - Duplicate of " + dupRef + " >- " + sanitizeRemnoteText(r.entity) + " (" + formatSourceCitation(r.sourceLink, r.secondaryLinks) + ")");
                continue;
            }
            boolean quar = isQuarantined(r.confidence, r.isApprovedOverride);
            String entity = sanitizeRemnoteText(r.entity);
            String grp = sanitizeRemnoteText(r.tableGroup);
            String front = !grp.isEmpty() ? entity + " (" + grp + ")" : entity;
            List<String> bParts = new ArrayList<>();
            if (!r.localizationOrMechanism.isEmpty()) bParts.add("Mechanism: " + sanitizeRemnoteText(r.localizationOrMechanism));
            if (!r.hallmarkFeatures.isEmpty()) bParts.add("Hallmarks: " + sanitizeRemnoteText(r.hallmarkFeatures));
            if (!r.workupAndImaging.isEmpty()) bParts.add("Workup: " + sanitizeRemnoteText(r.workupAndImaging));
            if (!r.managementAndPitfalls.isEmpty()) bParts.add("Pitfalls: " + sanitizeRemnoteText(r.managementAndPitfalls));
            String back = String.join("; ", bParts);
            if (quar) {
                lines.add("    - [QUARANTINE] " + front + " >- " + back);
                res.quarantineCount++;
            } else {
                lines.add("    - " + front + " >> " + back);
                res.cardCount++;
            }
            appendDetailLine(lines, "        ", useEcd, Arrays.asList(
                    r.evidenceQuote.isEmpty() ? "" : "Quote: " + sanitizeRemnoteText(r.evidenceQuote),
                    "Source: " + formatSourceCitation(r.sourceLink, r.secondaryLinks)
            ));
        }
    }

    public static RemNoteExportResult exportRemnote(Models.ExportDataset dataset, Models.ExportOptions opts) {
        RemNoteExportResult res = new RemNoteExportResult();
        boolean useEcd = opts.remnoteUseEcd;
        if (opts.remnotePerLecture) {
            for (Models.ResolvedLecture lec : dataset.lectures) {
                String titleSlug = Identity.slugifyWindows(!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId, 40, "lecture");
                String fname = lec.entry.sourceId + "_" + titleSlug + ".md";
                List<String> lines = new ArrayList<>();
                lines.add("# " + sanitizeRemnoteText(!lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId));
                lines.add("");
                renderLectureBlock(lec, useEcd, lines, res);
                res.files.put(fname, String.join("\n", lines).trim() + "\n");
            }
        } else {
            Map<String, List<Models.ResolvedLecture>> byTopic = new TreeMap<>();
            for (Models.ResolvedLecture lec : dataset.lectures) {
                byTopic.computeIfAbsent(lec.topicBucket, k -> new ArrayList<>()).add(lec);
            }
            for (Map.Entry<String, List<Models.ResolvedLecture>> entry : byTopic.entrySet()) {
                String topic = entry.getKey();
                String fname = Identity.slugifyWindows(topic, 60, "topic") + ".md";
                List<String> lines = new ArrayList<>();
                lines.add("# " + sanitizeRemnoteText(titleCaseTopic(topic)));
                lines.add("");
                for (Models.ResolvedLecture lec : entry.getValue()) {
                    renderLectureBlock(lec, useEcd, lines, res);
                    lines.add("");
                }
                res.files.put(fname, String.join("\n", lines).trim() + "\n");
            }
        }
        return res;
    }

    static String titleCaseTopic(String slug) {
        String[] words = slug.replace('_', ' ').split("\\s+");
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < words.length; i++) {
            String w = words[i];
            if (w.isEmpty()) continue;
            if (sb.length() > 0) sb.append(' ');
            sb.append(Character.toUpperCase(w.charAt(0))).append(w.substring(1).toLowerCase(Locale.US));
        }
        return sb.toString();
    }
}
