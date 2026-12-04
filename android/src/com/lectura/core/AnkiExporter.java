package com.lectura.core;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Headerless 6-column UTF-8 no-BOM Anki CSV exporter matching src/lectura/exporters/anki.py. */
public final class AnkiExporter {
    private AnkiExporter() {}

    private static final List<String> DIRECTIVES = Arrays.asList(
            "#separator:comma",
            "#html:true",
            "#guid column:1",
            "#notetype column:2",
            "#deck column:3",
            "#tags column:6"
    );

    public static final class CsvNote {
        public final String guid;
        public final String notetype;
        public final String deck;
        public final String frontOrText;
        public final String backOrExtra;
        public final List<String> tags;

        public CsvNote(String guid, String notetype, String deck, String front, String back, List<String> tags) {
            this.guid = guid;
            this.notetype = notetype;
            this.deck = deck;
            this.frontOrText = front;
            this.backOrExtra = back;
            this.tags = tags;
        }
    }

    public static final class AnkiExportResult {
        public final Map<String, String> files = new LinkedHashMap<>();
        public int cleanCount = 0;
        public int quarantineCount = 0;
    }

    public static String escapeHtml(String raw) {
        if (raw == null || raw.isEmpty()) {
            return "";
        }
        StringBuilder sb = new StringBuilder(raw.length() + 16);
        for (int i = 0; i < raw.length(); i++) {
            char c = raw.charAt(i);
            switch (c) {
                case '&': sb.append("&amp;"); break;
                case '<': sb.append("&lt;"); break;
                case '>': sb.append("&gt;"); break;
                case '"': sb.append("&quot;"); break;
                case '\'': sb.append("&#x27;"); break;
                default: sb.append(c); break;
            }
        }
        return sb.toString();
    }

    public static String htmlEscapeLines(String raw) {
        return escapeHtml(raw).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>");
    }

    public static String formatAnkiClozeHtml(String rawCloze) {
        List<Identity.ClozeNode> nodes;
        try {
            nodes = Identity.parseClozeAst(rawCloze, true);
        } catch (Identity.ClozeParseException ex) {
            return htmlEscapeLines(rawCloze);
        }
        StringBuilder sb = new StringBuilder();
        for (Identity.ClozeNode node : nodes) {
            if (node instanceof Identity.TextRun) {
                sb.append(htmlEscapeLines(((Identity.TextRun) node).text));
            } else {
                Identity.ClozeSpan span = (Identity.ClozeSpan) node;
                String ans = htmlEscapeLines(span.answer);
                if (span.hint != null && !span.hint.isEmpty()) {
                    sb.append("{{c").append(span.index).append("::").append(ans).append("::")
                            .append(htmlEscapeLines(span.hint)).append("}}");
                } else {
                    sb.append("{{c").append(span.index).append("::").append(ans).append("}}");
                }
            }
        }
        return sb.toString();
    }

    private static String formatLinkHtml(Models.SourceLink link) {
        String escapedLabel = escapeHtml(link.label);
        if (link.url != null && link.url.startsWith("https://")) {
            return "<a href=\"" + escapeHtml(link.url) + "\">" + escapedLabel + "</a>";
        }
        return escapedLabel;
    }

    private static String buildFooterHtml(Models.SourceLink primary, List<Models.SourceLink> secondary, String quote) {
        List<String> chunks = new ArrayList<>();
        if (quote != null && !quote.trim().isEmpty()) {
            chunks.add("<i>Quote:</i> " + htmlEscapeLines(quote.trim()));
        }
        StringBuilder src = new StringBuilder(formatLinkHtml(primary));
        if (secondary != null && !secondary.isEmpty()) {
            src.append(" (also: ");
            for (int i = 0; i < secondary.size(); i++) {
                if (i > 0) src.append(", ");
                src.append(formatLinkHtml(secondary.get(i)));
            }
            src.append(')');
        }
        chunks.add(src.toString());
        return "<br><br>" + String.join("<br>", chunks);
    }

    private static List<String> buildNoteTags(List<String> rawTags, String guid, boolean quarantined) {
        List<String> cleaned = Identity.sanitizeItemTags(rawTags);
        cleaned.add("lectura_guid::" + guid);
        if (quarantined) {
            cleaned.add("needs_review");
        }
        return cleaned;
    }

    private static String csvField(String value) {
        String v = value == null ? "" : value;
        boolean needsQuotes = v.indexOf(',') >= 0 || v.indexOf('"') >= 0
                || v.indexOf('\n') >= 0 || v.indexOf('\r') >= 0;
        if (!needsQuotes) {
            return v;
        }
        return "\"" + v.replace("\"", "\"\"") + "\"";
    }

    private static String renderHeaderlessCsv(List<CsvNote> notes) {
        StringBuilder sb = new StringBuilder();
        for (String d : DIRECTIVES) {
            sb.append(d).append('\n');
        }
        for (CsvNote note : notes) {
            sb.append(csvField(note.guid)).append(',')
                    .append(csvField(note.notetype)).append(',')
                    .append(csvField(note.deck)).append(',')
                    .append(csvField(note.frontOrText)).append(',')
                    .append(csvField(note.backOrExtra)).append(',')
                    .append(csvField(String.join(" ", note.tags)))
                    .append('\n');
        }
        return sb.toString();
    }

    public static AnkiExportResult exportAnkiCsvs(Models.ExportDataset dataset, Models.ExportOptions opts) {
        String deckRoot = opts.deckRoot;
        String clozeNt = opts.clozeNotetype;
        String basicNt = opts.basicNotetype;

        List<CsvNote> cleanClozes = new ArrayList<>();
        List<CsvNote> cleanVignettes = new ArrayList<>();
        List<CsvNote> cleanProtocols = new ArrayList<>();
        List<CsvNote> cleanLocalizations = new ArrayList<>();
        List<CsvNote> quarClozes = new ArrayList<>();
        List<CsvNote> quarBasic = new ArrayList<>();

        for (Models.ResolvedLecture lec : dataset.lectures) {
            for (Models.ResolvedCloze c : lec.clozes) {
                if (c.isDuplicate) continue;
                boolean isQuar = "needs_verify".equals(c.confidence);
                String deck = isQuar ? deckRoot + "::_Quarantine::" + c.topicBucket : deckRoot + "::" + c.topicBucket;
                String front = formatAnkiClozeHtml(c.clozeText);
                String extraMain = !c.extraDetail.trim().isEmpty() ? htmlEscapeLines(c.extraDetail) : "";
                String back = extraMain + buildFooterHtml(c.sourceLink, c.secondaryLinks, c.evidenceQuote);
                CsvNote note = new CsvNote(c.guid, clozeNt, deck, front, back, buildNoteTags(c.tags, c.guid, isQuar));
                (isQuar ? quarClozes : cleanClozes).add(note);
            }
            for (Models.ResolvedVignette v : lec.vignettes) {
                if (v.isDuplicate) continue;
                boolean isQuar = "needs_verify".equals(v.confidence);
                String deck = isQuar ? deckRoot + "::_Quarantine::" + v.topicBucket : deckRoot + "::" + v.topicBucket;
                String front = htmlEscapeLines(v.stem) + "<br><br>" + htmlEscapeLines(v.question);
                String backBody = htmlEscapeLines(v.answer);
                if (!v.localizationAndRationale.trim().isEmpty()) {
                    backBody += "<br><br>" + htmlEscapeLines(v.localizationAndRationale);
                }
                String back = backBody + buildFooterHtml(v.sourceLink, v.secondaryLinks, v.evidenceQuote);
                CsvNote note = new CsvNote(v.guid, basicNt, deck, front, back, buildNoteTags(v.tags, v.guid, isQuar));
                (isQuar ? quarBasic : cleanVignettes).add(note);
            }
            if (opts.includeProtocolCards) {
                for (Models.ResolvedProtocol p : lec.protocols) {
                    if (p.isDuplicate) continue;
                    boolean isQuar = "needs_verify".equals(p.confidence);
                    String deck = isQuar ? deckRoot + "::_Quarantine::" + p.topicBucket : deckRoot + "::" + p.topicBucket + "::Protocols";
                    String front = htmlEscapeLines(p.title) + "<br><br>" + htmlEscapeLines(p.triggerContext);
                    StringBuilder li = new StringBuilder();
                    for (String st : p.steps) {
                        li.append("<li>").append(htmlEscapeLines(st)).append("</li>");
                    }
                    String back = "<ol>" + li + "</ol>" + buildFooterHtml(p.sourceLink, p.secondaryLinks, p.evidenceQuote);
                    CsvNote note = new CsvNote(p.guid, basicNt, deck, front, back, buildNoteTags(p.tags, p.guid, isQuar));
                    (isQuar ? quarBasic : cleanProtocols).add(note);
                }
            }
            if (opts.includeLocalizationCards) {
                for (Models.ResolvedLocalization loc : lec.localizations) {
                    if (loc.isDuplicate) continue;
                    boolean isQuar = "needs_verify".equals(loc.confidence);
                    String deck = isQuar ? deckRoot + "::_Quarantine::" + loc.topicBucket : deckRoot + "::" + loc.topicBucket + "::Localization";
                    String levelTag = !loc.neuraxisLevel.trim().isEmpty() ? loc.neuraxisLevel.trim() : "unspecified_level";
                    String front = htmlEscapeLines(loc.syndromeOrPresentation) + " [" + htmlEscapeLines(levelTag) + "]";
                    List<String> parts = new ArrayList<>();
                    parts.add("<b>Structures:</b> " + htmlEscapeLines(loc.affectedStructures));
                    parts.add("<b>Neuraxis:</b> " + htmlEscapeLines(loc.neuraxisLevel));
                    if (!loc.vascularOrAnatomicCorrelate.trim().isEmpty()) {
                        parts.add("<b>Correlate:</b> " + htmlEscapeLines(loc.vascularOrAnatomicCorrelate));
                    }
                    if (!loc.keyRuleInOut.trim().isEmpty()) {
                        parts.add("<b>Rule-in/out:</b> " + htmlEscapeLines(loc.keyRuleInOut));
                    }
                    String back = String.join("<br>", parts) + buildFooterHtml(loc.sourceLink, loc.secondaryLinks, loc.evidenceQuote);
                    CsvNote note = new CsvNote(loc.guid, basicNt, deck, front, back, buildNoteTags(loc.tags, loc.guid, isQuar));
                    (isQuar ? quarBasic : cleanLocalizations).add(note);
                }
            }
        }

        AnkiExportResult res = new AnkiExportResult();
        res.files.put("anki_cloze.csv", renderHeaderlessCsv(cleanClozes));
        res.files.put("anki_vignettes.csv", renderHeaderlessCsv(cleanVignettes));
        res.files.put("anki_quarantine_cloze.csv", renderHeaderlessCsv(quarClozes));
        res.files.put("anki_quarantine_basic.csv", renderHeaderlessCsv(quarBasic));
        if (opts.includeProtocolCards) {
            res.files.put("anki_protocols.csv", renderHeaderlessCsv(cleanProtocols));
        }
        if (opts.includeLocalizationCards) {
            res.files.put("anki_localizations.csv", renderHeaderlessCsv(cleanLocalizations));
        }
        res.cleanCount = cleanClozes.size() + cleanVignettes.size() + cleanProtocols.size() + cleanLocalizations.size();
        res.quarantineCount = quarClozes.size() + quarBasic.size();
        return res;
    }
}
