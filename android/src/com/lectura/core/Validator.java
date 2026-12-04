package com.lectura.core;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** JSON/AI Studio extraction, 5-kind clinical linter, taxonomy aliases, and checklists. */
public final class Validator {
    private Validator() {}

    public static final int MAX_CLOZES_SOFT = 35;
    public static final int MAX_VIGNETTES_SOFT = 12;

    private static final Set<String> VISUAL_MODALITIES = Collections.unmodifiableSet(
            new HashSet<>(Arrays.asList("neuroimaging", "eeg_emg", "slide_text", "table_diagram"))
    );

    private static final Map<String, String> ALIASES;
    static {
        Map<String, String> a = new HashMap<>();
        a.put("stroke", "stroke_vascular");
        a.put("ais", "stroke_vascular");
        a.put("seizure", "epilepsy_eeg");
        a.put("epilepsy", "epilepsy_eeg");
        a.put("ms", "neuroimmunology_ms");
        a.put("emg", "neuromuscular_emg");
        a.put("icu", "neurocritical_care");
        ALIASES = Collections.unmodifiableMap(a);
    }

    private static final Pattern FENCED_JSON_RE = Pattern.compile(
            "```(?:json)?\\s*\\n(.*?)\\n```", Pattern.DOTALL | Pattern.CASE_INSENSITIVE
    );
    private static final Pattern CHECKBOX_RE = Pattern.compile(
            "^\\s*-\\s*\\[([xX ])\\]\\s*(APPROVE|REJECT)\\s+([0-9a-f]{16})\\b",
            Pattern.MULTILINE
    );
    private static final Pattern EXPLICIT_SID_TOKEN_RE = Pattern.compile(
            "\\b(?:yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12})\\b"
    );
    private static final Pattern URL_TOKEN_RE = Pattern.compile("https?://[^\\s<>\"')\\]]+");

    public static final class LintResult {
        public Models.StudyPack pack;
        public Identity.LectureGuidIndex guidIndex;
        public final Map<String, List<String>> quarantineReasons = new LinkedHashMap<>();
        public final Map<String, String> previews = new LinkedHashMap<>();
        public final Map<String, String> quotes = new LinkedHashMap<>();
        public final Map<String, String> timestamps = new LinkedHashMap<>();
        public final Map<String, String> itemKinds = new LinkedHashMap<>();
        public final List<String> warnings = new ArrayList<>();
    }

    public static final class AiStudioExtraction {
        public final String modelText;
        public final String modelName;
        public final Set<String> hintSourceIds;

        public AiStudioExtraction(String modelText, String modelName, Set<String> hintSourceIds) {
            this.modelText = modelText;
            this.modelName = modelName;
            this.hintSourceIds = hintSourceIds;
        }
    }

    public static final class ChecklistDecision {
        public final String guid;
        public final String decision;

        public ChecklistDecision(String guid, String decision) {
            this.guid = guid;
            this.decision = decision;
        }
    }

    public static String resolveTopicBucket(String rawTopic, String sectionTag) {
        String normPack = (rawTopic != null && !rawTopic.trim().isEmpty())
                ? Identity.normalizeTopicBucket(rawTopic, "general_neurology") : "";
        String normSection = (sectionTag != null && !sectionTag.trim().isEmpty())
                ? Identity.normalizeTopicBucket(sectionTag, "general_neurology") : "";

        String candidate;
        if (!normPack.isEmpty() && !"general_neurology".equals(normPack)) {
            candidate = normPack;
        } else if (!normSection.isEmpty()) {
            candidate = normSection;
        } else {
            candidate = "general_neurology";
        }
        String aliased = ALIASES.getOrDefault(candidate, candidate);
        return Identity.normalizeTopicBucket(aliased, "general_neurology");
    }

    public static String extractJsonFromText(String rawText) {
        if (rawText == null) {
            return "";
        }
        String trimmed = rawText.trim();
        if (trimmed.startsWith("{") && trimmed.endsWith("}")) {
            try {
                Object parsed = MiniJson.parse(trimmed);
                Map<String, Object> obj = MiniJson.asMap(parsed);
                if (obj != null && obj.containsKey("chunkedPrompt")) {
                    AiStudioExtraction extracted = parseAiStudioChat(trimmed);
                    return extractJsonFromText(extracted.modelText);
                }
                if (obj != null) {
                    return trimmed;
                }
            } catch (Exception ignored) {
                // fall through
            }
        }

        List<String> fencedMatches = new ArrayList<>();
        Matcher fm = FENCED_JSON_RE.matcher(rawText);
        while (fm.find()) {
            fencedMatches.add(fm.group(1).trim());
        }
        for (int i = fencedMatches.size() - 1; i >= 0; i--) {
            String candidate = fencedMatches.get(i);
            try {
                MiniJson.parseObject(candidate);
                return candidate;
            } catch (Exception ignored) {
                // continue
            }
        }

        String balanced = extractBalancedJsonObject(rawText);
        return balanced != null ? balanced : trimmed;
    }

    private static String extractBalancedJsonObject(String text) {
        int start = text.indexOf('{');
        while (start != -1) {
            int depth = 0;
            boolean inStr = false;
            boolean escaped = false;
            for (int i = start; i < text.length(); i++) {
                char c = text.charAt(i);
                if (inStr) {
                    if (escaped) {
                        escaped = false;
                    } else if (c == '\\') {
                        escaped = true;
                    } else if (c == '"') {
                        inStr = false;
                    }
                    continue;
                }
                if (c == '"') {
                    inStr = true;
                } else if (c == '{') {
                    depth++;
                } else if (c == '}') {
                    depth--;
                    if (depth == 0) {
                        String candidate = text.substring(start, i + 1);
                        try {
                            MiniJson.parseObject(candidate);
                            return candidate;
                        } catch (Exception ex) {
                            break;
                        }
                    }
                }
            }
            start = text.indexOf('{', start + 1);
        }
        return null;
    }

    public static AiStudioExtraction parseAiStudioChat(String rawChatText) {
        Map<String, Object> data = MiniJson.parseObject(rawChatText);
        String modelName = "";
        Map<String, Object> runSettings = MiniJson.asMap(data.get("runSettings"));
        if (runSettings != null) {
            String rawModel = MiniJson.asString(runSettings.get("model"), "").trim();
            if (rawModel.startsWith("models/")) {
                modelName = rawModel.substring("models/".length());
            } else {
                modelName = rawModel;
            }
        }
        Map<String, Object> promptObj = MiniJson.asMap(data.get("chunkedPrompt"));
        if (promptObj == null) {
            throw new IllegalArgumentException("Missing chunkedPrompt in AI Studio file");
        }
        List<Object> chunks = MiniJson.asList(promptObj.get("chunks"));
        if (chunks == null) {
            throw new IllegalArgumentException("Missing chunkedPrompt.chunks array");
        }

        Set<String> hints = new LinkedHashSet<>();
        String finalModelText = "";
        for (Object chunkObj : chunks) {
            Map<String, Object> chunk = MiniJson.asMap(chunkObj);
            if (chunk == null) {
                continue;
            }
            String role = MiniJson.asString(chunk.get("role"), "").trim().toLowerCase(Locale.US);
            boolean isThought = MiniJson.asBool(chunk.get("isThought"), false);
            if ("user".equals(role)) {
                String txt = MiniJson.asStrictString(chunk.get("text"));
                if (txt != null) {
                    collectSourceHints(txt, hints);
                }
                Map<String, Object> driveDoc = MiniJson.asMap(chunk.get("driveDocument"));
                if (driveDoc != null && driveDoc.get("id") != null) {
                    try {
                        hints.add(Identity.makeDriveSourceId(MiniJson.asString(driveDoc.get("id"), "").trim()));
                    } catch (IllegalArgumentException ignored) {}
                }
                Map<String, Object> fileData = MiniJson.asMap(chunk.get("fileData"));
                if (fileData != null && fileData.get("fileUri") != null) {
                    collectSourceHints(MiniJson.asString(fileData.get("fileUri"), ""), hints);
                }
            } else if ("model".equals(role) && !isThought) {
                String txt = MiniJson.asStrictString(chunk.get("text"));
                if (txt != null && !txt.trim().isEmpty()) {
                    finalModelText = txt;
                }
            }
        }
        if (finalModelText.isEmpty()) {
            throw new IllegalArgumentException("AI Studio chat has no non-thought model response");
        }
        return new AiStudioExtraction(finalModelText, modelName, hints);
    }

    private static void collectSourceHints(String text, Set<String> out) {
        Matcher m = EXPLICIT_SID_TOKEN_RE.matcher(text);
        while (m.find()) {
            out.add(m.group(0));
        }
        Matcher um = URL_TOKEN_RE.matcher(text);
        while (um.find()) {
            String url = stripTrailingUrlPunct(um.group(0));
            String yt = Identity.extractYoutubeId(url);
            if (yt != null) {
                out.add(Identity.makeYoutubeSourceId(yt));
            }
            String drv = Identity.extractDriveFileId(url);
            if (drv != null) {
                out.add(Identity.makeDriveSourceId(drv));
            }
        }
    }

    public static String stripTrailingUrlPunct(String s) {
        String punct = ".,;:!?)'\"";
        int end = s.length();
        while (end > 0 && punct.indexOf(s.charAt(end - 1)) >= 0) {
            end--;
        }
        return s.substring(0, end);
    }

    public static LintResult lintStudyPack(Models.StudyPack pack, String sectionTag, Integer durationSec) {
        if (pack.clozeItems.isEmpty() && pack.vignetteQas.isEmpty() && pack.outline.isEmpty()) {
            throw new IllegalArgumentException(
                    "Empty study pack: zero cloze_items, vignette_qas, and outline sections."
            );
        }

        Models.StudyPack vpack = pack.deepCopy();
        vpack.topicBucket = resolveTopicBucket(vpack.topicBucket, sectionTag);

        Identity.LectureGuidIndex guidIdx = Identity.assignLectureGuids(vpack);
        LintResult result = new LintResult();
        result.pack = vpack;
        result.guidIndex = guidIdx;

        // 1. Localization chains
        for (int i = 0; i < vpack.localizationChains.size(); i++) {
            Models.LocalizationChain loc = vpack.localizationChains.get(i);
            Identity.ItemIdentity ident = guidIdx.localization.get(i);
            loc.tags = cleanTagsWithWarn(loc.tags, "localization", ident.guid, result);
            result.itemKinds.put(ident.guid, "localization");

            List<String> reasons = new ArrayList<>();
            lintTimestamp(loc.timestamp, durationSec, reasons);
            if (loc.syndromeOrPresentation.trim().isEmpty()
                    || loc.neuraxisLevel.trim().isEmpty()
                    || loc.affectedStructures.trim().isEmpty()) {
                reasons.add("missing_neuraxis_or_anatomy");
            }
            if (loc.evidenceQuote.trim().isEmpty()) {
                reasons.add("missing_evidence_quote");
            }
            if (!reasons.isEmpty() || "needs_verify".equals(loc.confidence)) {
                loc.confidence = "needs_verify";
                result.quarantineReasons.put(
                        ident.guid, dedup(reasons.isEmpty() ? Collections.singletonList("model_uncertain") : reasons)
                );
                result.previews.put(ident.guid, loc.syndromeOrPresentation + " -> " + loc.affectedStructures);
                result.quotes.put(ident.guid, loc.evidenceQuote);
                result.timestamps.put(ident.guid, loc.timestamp);
            }
        }

        // 2. Ordered protocols
        for (int i = 0; i < vpack.orderedProtocols.size(); i++) {
            Models.OrderedProtocol proto = vpack.orderedProtocols.get(i);
            Identity.ItemIdentity ident = guidIdx.protocol.get(i);
            proto.tags = cleanTagsWithWarn(proto.tags, "protocol", ident.guid, result);
            result.itemKinds.put(ident.guid, "protocol");

            List<String> reasons = new ArrayList<>();
            lintTimestamp(proto.timestamp, durationSec, reasons);
            int validSteps = 0;
            for (String s : proto.steps) {
                if (!s.trim().isEmpty()) {
                    validSteps++;
                }
            }
            if (proto.title.trim().isEmpty() || proto.triggerContext.trim().isEmpty() || validSteps < 2) {
                reasons.add("incomplete_protocol_steps");
            }
            if (proto.evidenceQuote.trim().isEmpty()) {
                reasons.add("missing_evidence_quote");
            }
            if (!reasons.isEmpty() || "needs_verify".equals(proto.confidence)) {
                proto.confidence = "needs_verify";
                result.quarantineReasons.put(
                        ident.guid, dedup(reasons.isEmpty() ? Collections.singletonList("model_uncertain") : reasons)
                );
                result.previews.put(ident.guid, proto.title + ": " + proto.triggerContext);
                result.quotes.put(ident.guid, proto.evidenceQuote);
                result.timestamps.put(ident.guid, proto.timestamp);
            }
        }

        // 3. Comparison table rows
        for (int i = 0; i < vpack.comparisonTable.size(); i++) {
            Models.ComparisonRow row = vpack.comparisonTable.get(i);
            Identity.ItemIdentity ident = guidIdx.comparison.get(i);
            result.itemKinds.put(ident.guid, "comparison");

            List<String> reasons = new ArrayList<>();
            lintTimestamp(row.timestamp, durationSec, reasons);
            if (vpack.needsVisualReview && VISUAL_MODALITIES.contains(row.sourceModality)) {
                reasons.add("visual_review_required");
            }
            if (row.tableGroup.trim().isEmpty() || row.entity.trim().isEmpty()) {
                reasons.add("incomplete_comparison_entity");
            }
            if (row.evidenceQuote.trim().isEmpty()) {
                reasons.add("missing_evidence_quote");
            }
            if (!reasons.isEmpty() || "needs_verify".equals(row.confidence)) {
                row.confidence = "needs_verify";
                result.quarantineReasons.put(
                        ident.guid, dedup(reasons.isEmpty() ? Collections.singletonList("model_uncertain") : reasons)
                );
                result.previews.put(ident.guid, "[" + row.tableGroup + "] " + row.entity + ": " + row.managementAndPitfalls);
                result.quotes.put(ident.guid, row.evidenceQuote);
                result.timestamps.put(ident.guid, row.timestamp);
            }
        }

        // 4. Cloze items
        for (int i = 0; i < vpack.clozeItems.size(); i++) {
            Models.ClozeItem cloze = vpack.clozeItems.get(i);
            Identity.ItemIdentity ident = guidIdx.cloze.get(i);
            cloze.tags = cleanTagsWithWarn(cloze.tags, "cloze", ident.guid, result);
            result.itemKinds.put(ident.guid, "cloze");

            List<String> reasons = new ArrayList<>();
            lintTimestamp(cloze.timestamp, durationSec, reasons);
            if (!cloze.linkedVisualTimestamp.trim().isEmpty()) {
                lintTimestamp(cloze.linkedVisualTimestamp, durationSec, reasons);
            }
            if (vpack.needsVisualReview && VISUAL_MODALITIES.contains(cloze.sourceModality)) {
                reasons.add("visual_review_required");
            }
            if (cloze.evidenceQuote.trim().isEmpty()) {
                reasons.add("missing_evidence_quote");
            }
            if (cloze.clozeText.length() > 320) {
                reasons.add("cloze_text_too_long");
            }
            try {
                List<Identity.ClozeNode> nodes = Identity.parseClozeAst(cloze.clozeText, true);
                for (Identity.ClozeNode node : nodes) {
                    if (node instanceof Identity.ClozeSpan) {
                        String ans = ((Identity.ClozeSpan) node).answer.trim();
                        if (!ans.isEmpty() && ans.split("\\s+").length > 12) {
                            reasons.add("cloze_blank_too_long");
                            break;
                        }
                    }
                }
            } catch (Identity.ClozeParseException ex) {
                reasons.add("broken_cloze_syntax");
            }
            if (!reasons.isEmpty() || "needs_verify".equals(cloze.confidence)) {
                cloze.confidence = "needs_verify";
                result.quarantineReasons.put(
                        ident.guid, dedup(reasons.isEmpty() ? Collections.singletonList("model_uncertain") : reasons)
                );
                result.previews.put(ident.guid, cloze.clozeText);
                result.quotes.put(ident.guid, cloze.evidenceQuote);
                result.timestamps.put(ident.guid, cloze.timestamp);
            }
        }

        // 5. Vignette Q&As
        for (int i = 0; i < vpack.vignetteQas.size(); i++) {
            Models.VignetteQA vig = vpack.vignetteQas.get(i);
            Identity.ItemIdentity ident = guidIdx.vignette.get(i);
            vig.tags = cleanTagsWithWarn(vig.tags, "vignette", ident.guid, result);
            result.itemKinds.put(ident.guid, "vignette");

            List<String> reasons = new ArrayList<>();
            lintTimestamp(vig.timestamp, durationSec, reasons);
            if (!vig.linkedVisualTimestamp.trim().isEmpty()) {
                lintTimestamp(vig.linkedVisualTimestamp, durationSec, reasons);
            }
            if (vpack.needsVisualReview && VISUAL_MODALITIES.contains(vig.sourceModality)) {
                reasons.add("visual_review_required");
            }
            if (vig.stem.trim().isEmpty() || vig.question.trim().isEmpty() || vig.answer.trim().isEmpty()) {
                reasons.add("incomplete_vignette");
            }
            if (vig.evidenceQuote.trim().isEmpty()) {
                reasons.add("missing_evidence_quote");
            }
            if (!reasons.isEmpty() || "needs_verify".equals(vig.confidence)) {
                vig.confidence = "needs_verify";
                result.quarantineReasons.put(
                        ident.guid, dedup(reasons.isEmpty() ? Collections.singletonList("model_uncertain") : reasons)
                );
                result.previews.put(ident.guid, vig.stem + " -> " + vig.question + " (" + vig.answer + ")");
                result.quotes.put(ident.guid, vig.evidenceQuote);
                result.timestamps.put(ident.guid, vig.timestamp);
            }
        }

        if (vpack.clozeItems.size() > MAX_CLOZES_SOFT) {
            result.warnings.add("Soft cap notice: " + vpack.clozeItems.size() + " cloze_items exceed " + MAX_CLOZES_SOFT);
        }
        if (vpack.vignetteQas.size() > MAX_VIGNETTES_SOFT) {
            result.warnings.add("Soft cap notice: " + vpack.vignetteQas.size() + " vignette_qas exceed " + MAX_VIGNETTES_SOFT);
        }

        return result;
    }

    private static void lintTimestamp(String ts, Integer durationSec, List<String> reasons) {
        try {
            int secs = Identity.parseTimestampSeconds(ts);
            if (durationSec != null && secs > durationSec.intValue() + 5) {
                reasons.add("timestamp_exceeds_duration");
            }
        } catch (IllegalArgumentException ex) {
            reasons.add("invalid_timestamp");
        }
    }

    private static List<String> cleanTagsWithWarn(List<String> tags, String kind, String guid, LintResult res) {
        if (tags != null) {
            for (String raw : tags) {
                if (raw == null) continue;
                String norm = raw.trim().toLowerCase(Locale.US);
                if (norm.startsWith("lectura_guid::") || "needs_review".equals(norm) || norm.startsWith("needs_review::")) {
                    res.warnings.add("Stripped forbidden LLM tag(s) on " + kind + " [" + guid + "]");
                    break;
                }
            }
        }
        return Identity.sanitizeItemTags(tags);
    }

    private static List<String> dedup(List<String> list) {
        return new ArrayList<>(new LinkedHashSet<>(list));
    }

    public static String buildRepairPrompt(String sourceId, String errorDetail, String rawPayload) {
        String trimmed = rawPayload == null ? "" : rawPayload.trim();
        String excerpt = trimmed.length() > 1200 ? trimmed.substring(0, 1200) : trimmed;
        String sidNote = (sourceId != null && !sourceId.isEmpty()) ? sourceId : "<preserve exact canonical source_id>";
        return "# Lectura Turn-2 JSON Repair Prompt (" + sidNote + ")\n\n"
                + "Your previous output failed strict Lectura Schema 1.0 validation:\n"
                + "ERROR: " + errorDetail + "\n\n"
                + "Instructions:\n"
                + "1. Return ONLY one complete, valid raw JSON object matching Lectura Schema 1.0.\n"
                + "2. Preserve exact source_id=\"" + sidNote + "\".\n"
                + "3. Do NOT fabricate facts; omit or mark confidence=\"needs_verify\" on any unverified item.\n\n"
                + "Broken output excerpt:\n```text\n" + excerpt + "\n```\n";
    }

    public static String renderQuarantineChecklist(
            Models.ManifestEntry entry,
            LintResult lintRes,
            Map<String, Models.ApprovalRecord> approvals
    ) {
        Models.StudyPack pack = lintRes.pack;
        StringBuilder sb = new StringBuilder();
        sb.append("# Lectura Quarantine Review: ").append(pack.title.isEmpty() ? pack.sourceId : pack.title).append('\n');
        sb.append("- **Source ID:** `").append(pack.sourceId).append("`\n");
        sb.append("- **Topic Bucket:** `").append(pack.topicBucket).append("`\n");
        sb.append("- **Visual Review Required:** ").append(pack.needsVisualReview ? "YES" : "NO").append('\n');
        sb.append("\nTap `[x]` beside `APPROVE <guid>` or `REJECT <guid>` in Obsidian Mobile.\n\n");

        if (lintRes.quarantineReasons.isEmpty()) {
            sb.append("No quarantined items remaining.\n");
            return sb.toString();
        }
        for (Map.Entry<String, List<String>> q : lintRes.quarantineReasons.entrySet()) {
            String guid = q.getKey();
            Models.ApprovalRecord rec = approvals.get(guid);
            if (rec != null) {
                continue;
            }
            String reasons = String.join(", ", q.getValue());
            String kind = lintRes.itemKinds.getOrDefault(guid, "item");
            String preview = lintRes.previews.getOrDefault(guid, "");
            String quote = lintRes.quotes.getOrDefault(guid, "");
            String ts = lintRes.timestamps.getOrDefault(guid, "00:00");
            sb.append("### [").append(guid).append("] (").append(kind).append(") — ").append(reasons).append("\n\n");
            sb.append("- **Item:** ").append(preview).append('\n');
            sb.append("- **Quote:** ").append(quote.isEmpty() ? "(missing)" : quote).append('\n');
            sb.append("- **Timestamp:** ").append(ts).append("\n\n");
            sb.append("- [ ] APPROVE ").append(guid).append('\n');
            sb.append("- [ ] REJECT ").append(guid).append("\n\n");
        }
        return sb.toString();
    }

    public static List<ChecklistDecision> parseCheckedDecisions(String markdown) {
        List<ChecklistDecision> out = new ArrayList<>();
        if (markdown == null || markdown.isEmpty()) {
            return out;
        }
        Matcher m = CHECKBOX_RE.matcher(markdown);
        while (m.find()) {
            if ("x".equalsIgnoreCase(m.group(1))) {
                String decision = "APPROVE".equalsIgnoreCase(m.group(2)) ? "approved" : "rejected";
                out.add(new ChecklistDecision(m.group(3), decision));
            }
        }
        return out;
    }
}
