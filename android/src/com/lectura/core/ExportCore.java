package com.lectura.core;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Shared ExportCore: Clean-Wins dedup, overrides, 4-source links, and Clinical Conflict detector. */
public final class ExportCore {
    private ExportCore() {}

    private static final Map<String, String> DRUG_SYNONYMS;
    private static final Pattern DRUG_DOSE_RE;
    private static final Pattern BP_TARGET_RE = Pattern.compile(
            "\\b(?:sbp|systolic\\s*bp|blood\\s*pressure|bp)\\b[^.;\\n]{0,20}?(\\d{2,3}/\\d{2,3})\\s*mmhg\\b",
            Pattern.CASE_INSENSITIVE
    );
    private static final Pattern THROMBOLYSIS_WINDOW_RE = Pattern.compile(
            "\\b(?:alteplase|tenecteplase|tnk|tpa|ivt|thrombolysis)\\b[^.;\\n]{0,40}?(\\d+(?:\\.\\d+)?)\\s*(?:h|hr|hrs|hour|hours)\\b",
            Pattern.CASE_INSENSITIVE
    );
    private static final Pattern ICP_THRESHOLD_RE = Pattern.compile(
            "\\b(?:icp|intracranial\\s+pressure)\\b[^.;\\n]{0,20}?(\\d+(?:\\.\\d+)?)\\s*mmhg\\b",
            Pattern.CASE_INSENSITIVE
    );

    static {
        Map<String, String> syn = new LinkedHashMap<>();
        syn.put("methylprednisolone", "methylprednisolone");
        syn.put("levetiracetam", "levetiracetam");
        syn.put("tenecteplase", "tenecteplase");
        syn.put("fosphenytoin", "fosphenytoin");
        syn.put("clopidogrel", "clopidogrel");
        syn.put("nimodipine", "nimodipine");
        syn.put("lorazepam", "lorazepam");
        syn.put("midazolam", "midazolam");
        syn.put("alteplase", "alteplase");
        syn.put("valproate", "valproate");
        syn.put("diazepam", "diazepam");
        syn.put("mannitol", "mannitol");
        syn.put("aspirin", "aspirin");
        syn.put("rtpa", "alteplase");
        syn.put("tnk", "tenecteplase");
        syn.put("tpa", "alteplase");
        DRUG_SYNONYMS = Collections.unmodifiableMap(syn);

        StringBuilder alt = new StringBuilder();
        boolean first = true;
        for (String key : syn.keySet()) {
            if (!first) alt.append('|');
            first = false;
            alt.append(Pattern.quote(key));
        }
        DRUG_DOSE_RE = Pattern.compile(
                "\\b(" + alt + ")[^.;\\n]{0,45}?\\b(\\d+(?:\\.\\d+)?)\\s*(mg/kg|g/kg|mcg/kg|mg|mcg|g)\\b",
                Pattern.CASE_INSENSITIVE
        );
    }

    public static String unwrapClozePlain(String rawCloze) {
        if (rawCloze == null) {
            return "";
        }
        try {
            List<Identity.ClozeNode> nodes = Identity.parseClozeAst(rawCloze, false);
            StringBuilder sb = new StringBuilder();
            for (Identity.ClozeNode node : nodes) {
                if (node instanceof Identity.ClozeSpan) {
                    sb.append(((Identity.ClozeSpan) node).answer);
                } else {
                    sb.append(((Identity.TextRun) node).text);
                }
            }
            return sb.toString();
        } catch (Identity.ClozeParseException ex) {
            return rawCloze;
        }
    }

    public static Models.SourceLink formatSourceLink(Models.ManifestEntry entry, String timestamp) {
        int secs = 0;
        try {
            secs = Identity.parseTimestampSeconds(timestamp);
        } catch (IllegalArgumentException ignored) {
            secs = 0;
        }
        String tsLabel = Identity.formatTimestampMmss(secs);

        if ("youtube_url".equals(entry.sourceKind)) {
            String ytId = entry.sourceId.startsWith("yt_")
                    ? entry.sourceId.substring(3)
                    : Identity.extractYoutubeId(entry.canonicalUrl);
            String url = "";
            if (ytId != null) {
                try {
                    url = Identity.canonicalYoutubeUrl(ytId, Integer.valueOf(secs));
                } catch (IllegalArgumentException ignored) {
                    url = "";
                }
            }
            return new Models.SourceLink(
                    entry.sourceId, entry.sourceKind, url, "YouTube @ " + tsLabel, tsLabel, secs
            );
        }

        if ("google_drive_video".equals(entry.sourceKind) || "google_drive_audio".equals(entry.sourceKind)) {
            String driveId = !entry.driveFileId.isEmpty()
                    ? entry.driveFileId
                    : (entry.sourceId.startsWith("gdrive_") ? entry.sourceId.substring(7) : "");
            String fname = !entry.sourceFilename.isEmpty()
                    ? entry.sourceFilename
                    : (!entry.label.isEmpty() ? entry.label : entry.sourceId);
            String url = "";
            if (!driveId.isEmpty()) {
                try {
                    url = Identity.canonicalDriveUrl(driveId, Integer.valueOf(secs));
                } catch (IllegalArgumentException ignored) {
                    url = "";
                }
            }
            return new Models.SourceLink(
                    entry.sourceId, entry.sourceKind, url, fname + " @ " + tsLabel, tsLabel, secs
            );
        }

        String localName = !entry.localPath.isEmpty()
                ? basename(entry.localPath)
                : (!entry.sourceFilename.isEmpty() ? entry.sourceFilename : entry.sourceId);
        return new Models.SourceLink(
                entry.sourceId,
                "local_file",
                "",
                "[Local: " + localName + " @ " + tsLabel + "]",
                tsLabel,
                secs
        );
    }

    private static String basename(String path) {
        if (path == null) return "";
        int slash = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
        return slash >= 0 ? path.substring(slash + 1) : path;
    }

    public static Models.ExportDataset buildExportDataset(
            Map<String, Models.ManifestEntry> manifest,
            Map<String, Models.StudyPack> packsBySourceId,
            Map<String, Models.ApprovalRecord> approvals,
            Map<String, String> transcriptsBySourceId,
            Map<String, String> synthesesByTopic,
            String topicFilter
    ) {
        Set<String> allowedTopics = new HashSet<>();
        if (topicFilter != null && !topicFilter.trim().isEmpty()) {
            for (String rawTok : topicFilter.split(",")) {
                String tok = rawTok.trim();
                if (!tok.isEmpty()) {
                    allowedTopics.add(Validator.resolveTopicBucket(tok, ""));
                }
            }
        }

        Set<String> rejectedAnchors = new HashSet<>();
        for (Models.ApprovalRecord rec : approvals.values()) {
            if ("rejected".equals(rec.decision)) {
                rejectedAnchors.add(rec.itemKind + "|" + rec.anchorKey);
            }
        }

        Models.ExportDataset dataset = new Models.ExportDataset();
        Map<String, String> titleBySid = new HashMap<>();

        List<Models.ResolvedCloze> allClozes = new ArrayList<>();
        List<Models.ResolvedVignette> allVignettes = new ArrayList<>();
        List<Models.ResolvedProtocol> allProtocols = new ArrayList<>();
        List<Models.ResolvedLocalization> allLocalizations = new ArrayList<>();
        List<Models.ResolvedComparison> allComparisons = new ArrayList<>();

        List<Models.ManifestEntry> ordered = new ArrayList<>(manifest.values());
        Collections.sort(ordered, new Comparator<Models.ManifestEntry>() {
            @Override
            public int compare(Models.ManifestEntry a, Models.ManifestEntry b) {
                int c = Integer.compare(a.playlistIndex, b.playlistIndex);
                return c != 0 ? c : a.sourceId.compareTo(b.sourceId);
            }
        });

        for (Models.ManifestEntry entry : ordered) {
            if (!"VALIDATED".equals(entry.status) && !"EXPORTED".equals(entry.status)) {
                continue;
            }
            Models.StudyPack rawPack = packsBySourceId.get(entry.sourceId);
            if (rawPack == null) {
                dataset.warnings.add("Missing study pack JSON for validated lecture: " + entry.sourceId);
                continue;
            }
            Models.StudyPack pack = rawPack.deepCopy();
            String topic = Validator.resolveTopicBucket(pack.topicBucket, entry.sectionTag);
            if (!allowedTopics.isEmpty() && !allowedTopics.contains(topic)) {
                continue;
            }

            Identity.LectureGuidIndex guidIdx = Identity.assignLectureGuids(pack);
            String title = !pack.title.isEmpty() ? pack.title : (!entry.label.isEmpty() ? entry.label : entry.sourceId);
            titleBySid.put(entry.sourceId, title);

            Models.ResolvedLecture lec = new Models.ResolvedLecture();
            lec.entry = entry;
            lec.pack = pack;
            lec.topicBucket = topic;
            lec.transcriptText = transcriptsBySourceId.getOrDefault(entry.sourceId, "");
            lec.masterSynthesisText = synthesesByTopic.getOrDefault(topic, "");

            int pendingQuar = 0;

            // Clozes
            for (int i = 0; i < pack.clozeItems.size(); i++) {
                Models.ClozeItem item = pack.clozeItems.get(i);
                Identity.ItemIdentity ident = guidIdx.cloze.get(i);
                Models.ApprovalRecord rec = findApproval("cloze", ident, approvals, rejectedAnchors);
                if (rec != null && "rejected".equals(rec.decision)) {
                    continue;
                }
                if (rejectedAnchors.contains("cloze|" + ident.anchorKey)) {
                    continue;
                }
                String conf = item.confidence;
                boolean isOverride = false;
                String clozeText = item.clozeText;
                String extraDetail = item.extraDetail;
                if (rec != null && "approved".equals(rec.decision)) {
                    conf = "high";
                    isOverride = true;
                    if (!rec.overrideText.trim().isEmpty()) {
                        clozeText = rec.overrideText.trim();
                    }
                    if (!rec.overrideExtra.trim().isEmpty()) {
                        extraDetail = rec.overrideExtra.trim();
                    }
                }
                if ("needs_verify".equals(conf)) {
                    pendingQuar++;
                }

                Models.ResolvedCloze rc = new Models.ResolvedCloze();
                rc.guid = ident.guid;
                rc.anchorKey = ident.anchorKey;
                rc.sourceId = entry.sourceId;
                rc.topicBucket = topic;
                rc.clozeText = clozeText;
                rc.extraDetail = extraDetail;
                rc.evidenceQuote = item.evidenceQuote;
                rc.sourceModality = item.sourceModality;
                rc.timestamp = item.timestamp;
                rc.linkedVisualTimestamp = item.linkedVisualTimestamp;
                rc.tags = Identity.sanitizeItemTags(item.tags);
                rc.confidence = conf;
                rc.isApprovedOverride = isOverride;
                rc.sourceLink = formatSourceLink(entry, item.timestamp);
                lec.clozes.add(rc);
                allClozes.add(rc);
            }

            // Vignettes
            for (int i = 0; i < pack.vignetteQas.size(); i++) {
                Models.VignetteQA item = pack.vignetteQas.get(i);
                Identity.ItemIdentity ident = guidIdx.vignette.get(i);
                Models.ApprovalRecord rec = findApproval("vignette", ident, approvals, rejectedAnchors);
                if (rec != null && "rejected".equals(rec.decision)) continue;
                if (rejectedAnchors.contains("vignette|" + ident.anchorKey)) continue;

                String conf = item.confidence;
                boolean isOverride = false;
                String answer = item.answer;
                String rationale = item.localizationAndRationale;
                if (rec != null && "approved".equals(rec.decision)) {
                    conf = "high";
                    isOverride = true;
                    if (!rec.overrideText.trim().isEmpty()) answer = rec.overrideText.trim();
                    if (!rec.overrideExtra.trim().isEmpty()) rationale = rec.overrideExtra.trim();
                }
                if ("needs_verify".equals(conf)) pendingQuar++;

                Models.ResolvedVignette rv = new Models.ResolvedVignette();
                rv.guid = ident.guid;
                rv.anchorKey = ident.anchorKey;
                rv.sourceId = entry.sourceId;
                rv.topicBucket = topic;
                rv.stem = item.stem;
                rv.question = item.question;
                rv.answer = answer;
                rv.localizationAndRationale = rationale;
                rv.evidenceQuote = item.evidenceQuote;
                rv.sourceModality = item.sourceModality;
                rv.timestamp = item.timestamp;
                rv.linkedVisualTimestamp = item.linkedVisualTimestamp;
                rv.tags = Identity.sanitizeItemTags(item.tags);
                rv.confidence = conf;
                rv.isApprovedOverride = isOverride;
                rv.sourceLink = formatSourceLink(entry, item.timestamp);
                lec.vignettes.add(rv);
                allVignettes.add(rv);
            }

            // Protocols
            for (int i = 0; i < pack.orderedProtocols.size(); i++) {
                Models.OrderedProtocol item = pack.orderedProtocols.get(i);
                Identity.ItemIdentity ident = guidIdx.protocol.get(i);
                Models.ApprovalRecord rec = findApproval("protocol", ident, approvals, rejectedAnchors);
                if (rec != null && "rejected".equals(rec.decision)) continue;
                if (rejectedAnchors.contains("protocol|" + ident.anchorKey)) continue;

                String conf = item.confidence;
                boolean isOverride = false;
                List<String> steps = new ArrayList<>(item.steps);
                if (rec != null && "approved".equals(rec.decision)) {
                    conf = "high";
                    isOverride = true;
                    if (!rec.overrideText.trim().isEmpty()) {
                        steps = new ArrayList<>();
                        String sep = rec.overrideText.contains("\n") ? "\\r?\\n" : "\\|";
                        for (String part : rec.overrideText.split(sep)) {
                            if (!part.trim().isEmpty()) steps.add(part.trim());
                        }
                    }
                }
                if ("needs_verify".equals(conf)) pendingQuar++;

                Models.ResolvedProtocol rp = new Models.ResolvedProtocol();
                rp.guid = ident.guid;
                rp.anchorKey = ident.anchorKey;
                rp.sourceId = entry.sourceId;
                rp.topicBucket = topic;
                rp.title = item.title;
                rp.triggerContext = item.triggerContext;
                rp.steps = steps;
                rp.evidenceQuote = item.evidenceQuote;
                rp.timestamp = item.timestamp;
                rp.tags = Identity.sanitizeItemTags(item.tags);
                rp.confidence = conf;
                rp.isApprovedOverride = isOverride;
                rp.sourceLink = formatSourceLink(entry, item.timestamp);
                lec.protocols.add(rp);
                allProtocols.add(rp);
            }

            // Localizations
            for (int i = 0; i < pack.localizationChains.size(); i++) {
                Models.LocalizationChain item = pack.localizationChains.get(i);
                Identity.ItemIdentity ident = guidIdx.localization.get(i);
                Models.ApprovalRecord rec = findApproval("localization", ident, approvals, rejectedAnchors);
                if (rec != null && "rejected".equals(rec.decision)) continue;
                if (rejectedAnchors.contains("localization|" + ident.anchorKey)) continue;

                String conf = item.confidence;
                boolean isOverride = false;
                String structures = item.affectedStructures;
                String ruleInOut = item.keyRuleInOut;
                if (rec != null && "approved".equals(rec.decision)) {
                    conf = "high";
                    isOverride = true;
                    if (!rec.overrideText.trim().isEmpty()) structures = rec.overrideText.trim();
                    if (!rec.overrideExtra.trim().isEmpty()) ruleInOut = rec.overrideExtra.trim();
                }
                if ("needs_verify".equals(conf)) pendingQuar++;

                Models.ResolvedLocalization rl = new Models.ResolvedLocalization();
                rl.guid = ident.guid;
                rl.anchorKey = ident.anchorKey;
                rl.sourceId = entry.sourceId;
                rl.topicBucket = topic;
                rl.syndromeOrPresentation = item.syndromeOrPresentation;
                rl.affectedStructures = structures;
                rl.neuraxisLevel = item.neuraxisLevel;
                rl.vascularOrAnatomicCorrelate = item.vascularOrAnatomicCorrelate;
                rl.keyRuleInOut = ruleInOut;
                rl.evidenceQuote = item.evidenceQuote;
                rl.timestamp = item.timestamp;
                rl.tags = Identity.sanitizeItemTags(item.tags);
                rl.confidence = conf;
                rl.isApprovedOverride = isOverride;
                rl.sourceLink = formatSourceLink(entry, item.timestamp);
                lec.localizations.add(rl);
                allLocalizations.add(rl);
            }

            // Comparisons
            for (int i = 0; i < pack.comparisonTable.size(); i++) {
                Models.ComparisonRow item = pack.comparisonTable.get(i);
                Identity.ItemIdentity ident = guidIdx.comparison.get(i);
                Models.ApprovalRecord rec = findApproval("comparison", ident, approvals, rejectedAnchors);
                if (rec != null && "rejected".equals(rec.decision)) continue;
                if (rejectedAnchors.contains("comparison|" + ident.anchorKey)) continue;

                String conf = item.confidence;
                boolean isOverride = false;
                String pitfalls = item.managementAndPitfalls;
                String hallmarks = item.hallmarkFeatures;
                if (rec != null && "approved".equals(rec.decision)) {
                    conf = "high";
                    isOverride = true;
                    if (!rec.overrideText.trim().isEmpty()) pitfalls = rec.overrideText.trim();
                    if (!rec.overrideExtra.trim().isEmpty()) hallmarks = rec.overrideExtra.trim();
                }
                if ("needs_verify".equals(conf)) pendingQuar++;

                Models.ResolvedComparison rcomp = new Models.ResolvedComparison();
                rcomp.guid = ident.guid;
                rcomp.anchorKey = ident.anchorKey;
                rcomp.sourceId = entry.sourceId;
                rcomp.topicBucket = topic;
                rcomp.tableGroup = item.tableGroup;
                rcomp.entity = item.entity;
                rcomp.localizationOrMechanism = item.localizationOrMechanism;
                rcomp.hallmarkFeatures = hallmarks;
                rcomp.workupAndImaging = item.workupAndImaging;
                rcomp.managementAndPitfalls = pitfalls;
                rcomp.evidenceQuote = item.evidenceQuote;
                rcomp.sourceModality = item.sourceModality;
                rcomp.timestamp = item.timestamp;
                rcomp.confidence = conf;
                rcomp.isApprovedOverride = isOverride;
                rcomp.sourceLink = formatSourceLink(entry, item.timestamp);
                lec.comparisons.add(rcomp);
                allComparisons.add(rcomp);
            }

            lec.pendingQuarantineCount = pendingQuar;
            lec.freeTextGated = pack.needsVisualReview && pendingQuar > 0;
            dataset.lectures.add(lec);
        }

        dedupClozes(allClozes, titleBySid);
        dedupVignettes(allVignettes, titleBySid);
        dedupProtocols(allProtocols, titleBySid);
        dedupLocalizations(allLocalizations, titleBySid);
        dedupComparisons(allComparisons, titleBySid);

        dataset.conflicts = detectClinicalConflicts(dataset.lectures);
        return dataset;
    }

    private static Models.ApprovalRecord findApproval(
            String kind,
            Identity.ItemIdentity ident,
            Map<String, Models.ApprovalRecord> approvals,
            Set<String> rejectedAnchors
    ) {
        Models.ApprovalRecord direct = approvals.get(ident.guid);
        if (direct != null) {
            return direct;
        }
        return null;
    }

    private static void dedupClozes(List<Models.ResolvedCloze> items, Map<String, String> titles) {
        Map<String, List<Models.ResolvedCloze>> grouped = new LinkedHashMap<>();
        for (Models.ResolvedCloze it : items) {
            grouped.computeIfAbsent(it.anchorKey, k -> new ArrayList<>()).add(it);
        }
        for (List<Models.ResolvedCloze> grp : grouped.values()) {
            if (grp.size() < 2) continue;
            int wIdx = 0;
            for (int i = 0; i < grp.size(); i++) {
                String c = grp.get(i).confidence;
                if ("high".equals(c) || "medium".equals(c)) {
                    wIdx = i;
                    break;
                }
            }
            Models.ResolvedCloze w = grp.get(wIdx);
            String wTitle = titles.getOrDefault(w.sourceId, w.sourceId);
            for (int i = 0; i < grp.size(); i++) {
                if (i == wIdx) continue;
                Models.ResolvedCloze o = grp.get(i);
                if (!w.secondaryGuids.contains(o.guid)) w.secondaryGuids.add(o.guid);
                w.secondaryLinks.add(o.sourceLink);
                o.isDuplicate = true;
                o.duplicateOfGuid = w.guid;
                o.duplicateOfLabel = wTitle + " (" + w.sourceId + ")";
            }
        }
    }

    private static void dedupVignettes(List<Models.ResolvedVignette> items, Map<String, String> titles) {
        Map<String, List<Models.ResolvedVignette>> grouped = new LinkedHashMap<>();
        for (Models.ResolvedVignette it : items) {
            grouped.computeIfAbsent(it.anchorKey, k -> new ArrayList<>()).add(it);
        }
        for (List<Models.ResolvedVignette> grp : grouped.values()) {
            if (grp.size() < 2) continue;
            int wIdx = 0;
            for (int i = 0; i < grp.size(); i++) {
                String c = grp.get(i).confidence;
                if ("high".equals(c) || "medium".equals(c)) { wIdx = i; break; }
            }
            Models.ResolvedVignette w = grp.get(wIdx);
            String wTitle = titles.getOrDefault(w.sourceId, w.sourceId);
            for (int i = 0; i < grp.size(); i++) {
                if (i == wIdx) continue;
                Models.ResolvedVignette o = grp.get(i);
                if (!w.secondaryGuids.contains(o.guid)) w.secondaryGuids.add(o.guid);
                w.secondaryLinks.add(o.sourceLink);
                o.isDuplicate = true;
                o.duplicateOfGuid = w.guid;
                o.duplicateOfLabel = wTitle + " (" + w.sourceId + ")";
            }
        }
    }

    private static void dedupProtocols(List<Models.ResolvedProtocol> items, Map<String, String> titles) {
        Map<String, List<Models.ResolvedProtocol>> grouped = new LinkedHashMap<>();
        for (Models.ResolvedProtocol it : items) {
            grouped.computeIfAbsent(it.anchorKey, k -> new ArrayList<>()).add(it);
        }
        for (List<Models.ResolvedProtocol> grp : grouped.values()) {
            if (grp.size() < 2) continue;
            int wIdx = 0;
            for (int i = 0; i < grp.size(); i++) {
                String c = grp.get(i).confidence;
                if ("high".equals(c) || "medium".equals(c)) { wIdx = i; break; }
            }
            Models.ResolvedProtocol w = grp.get(wIdx);
            String wTitle = titles.getOrDefault(w.sourceId, w.sourceId);
            for (int i = 0; i < grp.size(); i++) {
                if (i == wIdx) continue;
                Models.ResolvedProtocol o = grp.get(i);
                if (!w.secondaryGuids.contains(o.guid)) w.secondaryGuids.add(o.guid);
                w.secondaryLinks.add(o.sourceLink);
                o.isDuplicate = true;
                o.duplicateOfGuid = w.guid;
                o.duplicateOfLabel = wTitle + " (" + w.sourceId + ")";
            }
        }
    }

    private static void dedupLocalizations(List<Models.ResolvedLocalization> items, Map<String, String> titles) {
        Map<String, List<Models.ResolvedLocalization>> grouped = new LinkedHashMap<>();
        for (Models.ResolvedLocalization it : items) {
            grouped.computeIfAbsent(it.anchorKey, k -> new ArrayList<>()).add(it);
        }
        for (List<Models.ResolvedLocalization> grp : grouped.values()) {
            if (grp.size() < 2) continue;
            int wIdx = 0;
            for (int i = 0; i < grp.size(); i++) {
                String c = grp.get(i).confidence;
                if ("high".equals(c) || "medium".equals(c)) { wIdx = i; break; }
            }
            Models.ResolvedLocalization w = grp.get(wIdx);
            String wTitle = titles.getOrDefault(w.sourceId, w.sourceId);
            for (int i = 0; i < grp.size(); i++) {
                if (i == wIdx) continue;
                Models.ResolvedLocalization o = grp.get(i);
                if (!w.secondaryGuids.contains(o.guid)) w.secondaryGuids.add(o.guid);
                w.secondaryLinks.add(o.sourceLink);
                o.isDuplicate = true;
                o.duplicateOfGuid = w.guid;
                o.duplicateOfLabel = wTitle + " (" + w.sourceId + ")";
            }
        }
    }

    private static void dedupComparisons(List<Models.ResolvedComparison> items, Map<String, String> titles) {
        Map<String, List<Models.ResolvedComparison>> grouped = new LinkedHashMap<>();
        for (Models.ResolvedComparison it : items) {
            grouped.computeIfAbsent(it.anchorKey, k -> new ArrayList<>()).add(it);
        }
        for (List<Models.ResolvedComparison> grp : grouped.values()) {
            if (grp.size() < 2) continue;
            int wIdx = 0;
            for (int i = 0; i < grp.size(); i++) {
                String c = grp.get(i).confidence;
                if ("high".equals(c) || "medium".equals(c)) { wIdx = i; break; }
            }
            Models.ResolvedComparison w = grp.get(wIdx);
            String wTitle = titles.getOrDefault(w.sourceId, w.sourceId);
            for (int i = 0; i < grp.size(); i++) {
                if (i == wIdx) continue;
                Models.ResolvedComparison o = grp.get(i);
                if (!w.secondaryGuids.contains(o.guid)) w.secondaryGuids.add(o.guid);
                w.secondaryLinks.add(o.sourceLink);
                o.isDuplicate = true;
                o.duplicateOfGuid = w.guid;
                o.duplicateOfLabel = wTitle + " (" + w.sourceId + ")";
            }
        }
    }

    private static String canonicalNumber(String raw) {
        try {
            BigDecimal bd = new BigDecimal(raw.trim()).stripTrailingZeros();
            if (bd.scale() <= 0) {
                return bd.toPlainString();
            }
            return bd.toPlainString();
        } catch (NumberFormatException ex) {
            return raw.trim();
        }
    }

    public static List<String[]> extractClinicalAssertions(String text) {
        List<String[]> hits = new ArrayList<>();
        if (text == null || text.isEmpty()) return hits;

        Matcher m1 = DRUG_DOSE_RE.matcher(text);
        while (m1.find()) {
            String drug = DRUG_SYNONYMS.get(m1.group(1).toLowerCase(Locale.US));
            String num = canonicalNumber(m1.group(2));
            String unit = m1.group(3).toLowerCase(Locale.US);
            hits.add(new String[]{drug, unit, num + " " + unit});
        }
        Matcher m2 = BP_TARGET_RE.matcher(text);
        while (m2.find()) {
            hits.add(new String[]{"blood_pressure_target", "mmHg", m2.group(1) + " mmHg"});
        }
        Matcher m3 = THROMBOLYSIS_WINDOW_RE.matcher(text);
        while (m3.find()) {
            String hrs = canonicalNumber(m3.group(1));
            hits.add(new String[]{"thrombolysis_window", "hours", hrs + " hours"});
        }
        Matcher m4 = ICP_THRESHOLD_RE.matcher(text);
        while (m4.find()) {
            String val = canonicalNumber(m4.group(1));
            hits.add(new String[]{"icp_threshold", "mmHg", val + " mmHg"});
        }
        return hits;
    }

    public static List<Models.ClinicalConflict> detectClinicalConflicts(List<Models.ResolvedLecture> lectures) {
        if (lectures.size() < 2) {
            return Collections.emptyList();
        }
        Map<String, List<Models.ConflictCitation>> buckets = new TreeMap<>();
        Map<String, String[]> bucketMeta = new HashMap<>();

        for (Models.ResolvedLecture lec : lectures) {
            String sid = lec.entry.sourceId;
            String title = !lec.pack.title.isEmpty() ? lec.pack.title : (!lec.entry.label.isEmpty() ? lec.entry.label : sid);
            String topic = lec.topicBucket;
            List<String[]> candidateTexts = new ArrayList<>();

            for (Models.ResolvedCloze c : lec.clozes) {
                if (c.isDuplicate || "needs_verify".equals(c.confidence)) continue;
                String plain = unwrapClozePlain(c.clozeText);
                candidateTexts.add(new String[]{c.timestamp, plain + " " + c.evidenceQuote});
            }
            for (Models.ResolvedProtocol p : lec.protocols) {
                if (p.isDuplicate || "needs_verify".equals(p.confidence)) continue;
                candidateTexts.add(new String[]{p.timestamp, p.title + ": " + p.triggerContext + ". " + String.join("; ", p.steps)});
            }
            for (Models.ResolvedComparison row : lec.comparisons) {
                if (row.isDuplicate || "needs_verify".equals(row.confidence)) continue;
                candidateTexts.add(new String[]{row.timestamp, row.entity + ": " + row.managementAndPitfalls});
            }
            for (Models.ResolvedVignette v : lec.vignettes) {
                if (v.isDuplicate || "needs_verify".equals(v.confidence)) continue;
                candidateTexts.add(new String[]{v.timestamp, v.question + " " + v.answer});
            }
            if (!lec.freeTextGated) {
                for (String rule : lec.pack.clinicalRulesCutoffsAndTrials) {
                    candidateTexts.add(new String[]{"00:00", rule});
                }
            }

            for (String[] cand : candidateTexts) {
                String ts = cand[0];
                String snippet = cand[1];
                String trimmedSnippet = snippet.trim();
                if (trimmedSnippet.length() > 180) trimmedSnippet = trimmedSnippet.substring(0, 180);
                for (String[] a : extractClinicalAssertions(snippet)) {
                    String entityKey = a[0];
                    String unitKind = a[1];
                    String canonicalVal = a[2];
                    String bKey = topic + "\u0000" + entityKey + "\u0000" + unitKind;
                    bucketMeta.put(bKey, new String[]{topic, entityKey, unitKind});
                    buckets.computeIfAbsent(bKey, k -> new ArrayList<>())
                            .add(new Models.ConflictCitation(sid, title, topic, canonicalVal, trimmedSnippet, ts));
                }
            }
        }

        List<Models.ClinicalConflict> conflicts = new ArrayList<>();
        for (Map.Entry<String, List<Models.ConflictCitation>> e : buckets.entrySet()) {
            List<Models.ConflictCitation> cits = e.getValue();
            Set<String> sids = new HashSet<>();
            TreeSet<String> vals = new TreeSet<>();
            for (Models.ConflictCitation c : cits) {
                sids.add(c.sourceId);
                vals.add(c.valueText);
            }
            if (sids.size() >= 2 && vals.size() >= 2) {
                String[] meta = bucketMeta.get(e.getKey());
                Set<String> seenPairs = new HashSet<>();
                List<Models.ConflictCitation> dedupCits = new ArrayList<>();
                for (Models.ConflictCitation c : cits) {
                    if (seenPairs.add(c.sourceId + "|" + c.valueText)) {
                        dedupCits.add(c);
                    }
                }
                Models.ClinicalConflict cc = new Models.ClinicalConflict();
                cc.topicBucket = meta[0];
                cc.entityKey = meta[1];
                cc.unitKind = meta[2];
                cc.distinctValues = new ArrayList<>(vals);
                cc.citations = dedupCits;
                conflicts.add(cc);
            }
        }
        return conflicts;
    }
}
