package com.lectura.core;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.Date;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TimeZone;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Offline file-backed workspace engine managing manifest, packs, approvals, and exports. */
public final class WorkspaceEngine {
    private static final Pattern MD_LINK_RE = Pattern.compile("\\[([^\\]]+)\\]\\((https?://[^)\\s]+)\\)");
    private static final Pattern BARE_URL_RE = Pattern.compile("https?://[^\\s<>\"')\\]]+");
    private static final Pattern FENCE_RE = Pattern.compile("^\\s*(`{3,}|~{3,})");
    private static final Pattern HEADING_RE = Pattern.compile("^#{1,3}\\s+(.+?)\\s*#*\\s*$");
    private static final Pattern FRONTMATTER_RE = Pattern.compile("\\A---\\r?\\n.*?\\r?\\n---\\r?\\n*", Pattern.DOTALL);

    public final File rootDir;
    public final File stateDir;
    public final File cacheDir;
    public final File transcriptsDir;
    public final File synthesesDir;
    public final File outDir;
    public final File studioKitDir;

    public WorkspaceEngine(File rootDir) {
        this.rootDir = rootDir;
        this.stateDir = new File(rootDir, "state");
        this.cacheDir = new File(rootDir, "cache");
        this.transcriptsDir = new File(rootDir, "transcripts");
        this.synthesesDir = new File(rootDir, "syntheses");
        this.outDir = new File(rootDir, "out");
        this.studioKitDir = new File(rootDir, "studio_kit");
        ensureDirs();
    }

    private void ensureDirs() {
        rootDir.mkdirs();
        stateDir.mkdirs();
        cacheDir.mkdirs();
        transcriptsDir.mkdirs();
        synthesesDir.mkdirs();
        outDir.mkdirs();
        studioKitDir.mkdirs();
        new File(outDir, "anki").mkdirs();
        new File(outDir, "remnote").mkdirs();
        new File(outDir, "obsidian").mkdirs();
        new File(outDir, "notebooklm").mkdirs();
        new File(outDir, "review/_repair").mkdirs();
    }

    public static String readUtf8(File f) throws IOException {
        try (FileInputStream in = new FileInputStream(f);
                ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) {
                    out.write(buf, 0, n);
                }
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    public static void atomicWriteUtf8(File target, String content) throws IOException {
        File parent = target.getParentFile();
        if (parent != null) {
            parent.mkdirs();
        }
        File tmp = new File(target.getParentFile(), "." + target.getName() + ".tmp");
        byte[] bytes = (content == null ? "" : content).getBytes(StandardCharsets.UTF_8);
        try (FileOutputStream fos = new FileOutputStream(tmp)) {
            fos.write(bytes);
            fos.flush();
            try {
                fos.getFD().sync();
            } catch (Exception ignored) {
                // ignore if FD sync unsupported
            }
        }
        if (target.exists() && !target.delete()) {
            // fallback overwrite
        }
        if (!tmp.renameTo(target)) {
            try (FileOutputStream fos = new FileOutputStream(target)) {
                fos.write(bytes);
                fos.flush();
            }
            tmp.delete();
        }
    }

    public static boolean writeIfChanged(File target, String content) throws IOException {
        if (target.isFile()) {
            try {
                if (readUtf8(target).equals(content)) {
                    return false;
                }
            } catch (IOException ignored) {
                // rewrite
            }
        }
        atomicWriteUtf8(target, content);
        return true;
    }

    public static String utcNowIso() {
        SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US);
        sdf.setTimeZone(TimeZone.getTimeZone("UTC"));
        return sdf.format(new Date());
    }

    public synchronized Map<String, Models.ManifestEntry> loadManifest() {
        File f = new File(stateDir, "manifest.json");
        Map<String, Models.ManifestEntry> map = new LinkedHashMap<>();
        if (!f.isFile()) {
            return map;
        }
        try {
            List<Object> arr = MiniJson.parseArray(readUtf8(f));
            for (Object o : arr) {
                Map<String, Object> m = MiniJson.asMap(o);
                if (m != null) {
                    Models.ManifestEntry e = Models.ManifestEntry.fromMap(m);
                    if (!e.sourceId.isEmpty()) {
                        map.put(e.sourceId, e);
                    }
                }
            }
        } catch (Exception ignored) {
            // recover cleanly
        }
        return map;
    }

    public synchronized void saveManifest(Map<String, Models.ManifestEntry> map) throws IOException {
        List<Models.ManifestEntry> list = new ArrayList<>(map.values());
        Collections.sort(list, new Comparator<Models.ManifestEntry>() {
            @Override
            public int compare(Models.ManifestEntry a, Models.ManifestEntry b) {
                int c = Integer.compare(a.playlistIndex, b.playlistIndex);
                return c != 0 ? c : a.sourceId.compareTo(b.sourceId);
            }
        });
        List<Object> raw = new ArrayList<>();
        for (Models.ManifestEntry e : list) {
            raw.add(e.toMap());
        }
        atomicWriteUtf8(new File(stateDir, "manifest.json"), MiniJson.stringify(raw, true) + "\n");
    }

    public synchronized Map<String, Models.ApprovalRecord> loadApprovals() {
        File f = new File(stateDir, "approvals.json");
        Map<String, Models.ApprovalRecord> map = new LinkedHashMap<>();
        if (!f.isFile()) {
            return map;
        }
        try {
            Map<String, Object> obj = MiniJson.parseObject(readUtf8(f));
            for (Map.Entry<String, Object> e : obj.entrySet()) {
                Map<String, Object> rm = MiniJson.asMap(e.getValue());
                if (rm != null) {
                    Models.ApprovalRecord rec = Models.ApprovalRecord.fromMap(rm);
                    if (rec.guid.isEmpty()) rec.guid = e.getKey();
                    map.put(rec.guid, rec);
                }
            }
        } catch (Exception ignored) {
            // recover cleanly
        }
        return map;
    }

    public synchronized void saveApprovals(Map<String, Models.ApprovalRecord> approvals) throws IOException {
        TreeMap<String, Object> sorted = new TreeMap<>();
        for (Map.Entry<String, Models.ApprovalRecord> e : approvals.entrySet()) {
            sorted.put(e.getKey(), e.getValue().toMap());
        }
        atomicWriteUtf8(new File(stateDir, "approvals.json"), MiniJson.stringify(sorted, true) + "\n");
    }

    public synchronized Models.StudyPack loadPack(String sourceId) {
        try {
            Identity.validateSourceId(sourceId);
        } catch (IllegalArgumentException ex) {
            return null;
        }
        File f = new File(cacheDir, sourceId + ".json");
        if (!f.isFile()) {
            return null;
        }
        try {
            return Models.StudyPack.fromMap(MiniJson.parseObject(readUtf8(f)));
        } catch (Exception ex) {
            return null;
        }
    }

    public synchronized Map<String, Object> ingestText(String rawText, String sectionTagOverride) throws IOException {
        return ingestText(rawText, sectionTagOverride, "");
    }

    public synchronized Map<String, Object> ingestText(
            String rawText, String sectionTagOverride, String driveKindHint
    ) throws IOException {
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        int maxIdx = 0;
        for (Models.ManifestEntry e : manifest.values()) {
            maxIdx = Math.max(maxIdx, e.playlistIndex);
        }

        List<String> added = new ArrayList<>();
        List<String> updated = new ArrayList<>();
        int skipped = 0;
        List<String> warnings = new ArrayList<>();

        String normOverride = (sectionTagOverride != null && !sectionTagOverride.trim().isEmpty())
                ? Identity.normalizeTopicBucket(sectionTagOverride, "general_neurology") : "";
        String cleanDriveKind = "google_drive_audio".equals(driveKindHint)
                ? "google_drive_audio" : "google_drive_video";

        String trimmed = rawText == null ? "" : rawText.trim();
        if (trimmed.isEmpty()) {
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("added", added);
            res.put("updated", updated);
            res.put("skipped", Integer.valueOf(0));
            res.put("warnings", warnings);
            return res;
        }

        String[] lines = trimmed.split("\\r?\\n");
        String headerLower = lines[0].toLowerCase(Locale.US);
        boolean isCsv = (headerLower.contains("source_id") && headerLower.contains("source_kind"))
                || (headerLower.contains("url") && headerLower.contains("status"));

        List<Models.ManifestEntry> drafts = new ArrayList<>();
        if (isCsv) {
            parseQueueCsvLines(lines, normOverride, drafts, warnings);
        } else {
            String curSection = normOverride;
            boolean inFence = false;
            for (String line : lines) {
                if (FENCE_RE.matcher(line).find()) {
                    inFence = !inFence;
                    continue;
                }
                if (inFence) continue;
                Matcher hm = HEADING_RE.matcher(line);
                if (hm.matches() && normOverride.isEmpty()) {
                    curSection = Identity.normalizeTopicBucket(hm.group(1), "general_neurology");
                    continue;
                }
                List<int[]> occupied = new ArrayList<>();
                Matcher mdm = MD_LINK_RE.matcher(line);
                while (mdm.find()) {
                    occupied.add(new int[]{mdm.start(), mdm.end()});
                    Models.ManifestEntry d = draftFromUrl(mdm.group(2), mdm.group(1), curSection, cleanDriveKind);
                    if (d != null) drafts.add(d);
                }
                Matcher bm = BARE_URL_RE.matcher(line);
                while (bm.find()) {
                    int st = bm.start();
                    boolean insideMd = false;
                    for (int[] occ : occupied) {
                        if (st >= occ[0] && st < occ[1]) {
                            insideMd = true;
                            break;
                        }
                    }
                    if (!insideMd) {
                        Models.ManifestEntry d = draftFromUrl(bm.group(0), "", curSection, cleanDriveKind);
                        if (d != null) drafts.add(d);
                    }
                }
            }
        }

        Set<String> seenInBatch = new LinkedHashSet<>();
        for (Models.ManifestEntry d : drafts) {
            if (!seenInBatch.add(d.sourceId)) {
                skipped++;
                continue;
            }
            Models.ManifestEntry existing = manifest.get(d.sourceId);
            if (existing == null) {
                maxIdx++;
                d.playlistIndex = maxIdx;
                d.status = "PENDING";
                manifest.put(d.sourceId, d);
                added.add(d.sourceId);
            } else {
                boolean chg = false;
                if (existing.label.isEmpty() && !d.label.isEmpty()) {
                    existing.label = d.label;
                    chg = true;
                }
                if (existing.sectionTag.isEmpty() && !d.sectionTag.isEmpty()) {
                    existing.sectionTag = d.sectionTag;
                    chg = true;
                }
                if (existing.durationSec == null && d.durationSec != null) {
                    existing.durationSec = d.durationSec;
                    chg = true;
                }
                if (existing.sourceFilename.isEmpty() && !d.sourceFilename.isEmpty()) {
                    existing.sourceFilename = d.sourceFilename;
                    chg = true;
                }
                if (chg) updated.add(d.sourceId);
                else skipped++;
            }
        }
        saveManifest(manifest);

        Map<String, Object> res = new LinkedHashMap<>();
        res.put("added", added);
        res.put("updated", updated);
        res.put("skipped", Integer.valueOf(skipped));
        res.put("warnings", warnings);
        return res;
    }

    private static void parseQueueCsvLines(
            String[] lines,
            String sectionOverride,
            List<Models.ManifestEntry> drafts,
            List<String> warnings
    ) {
        if (lines.length < 2) return;
        List<String> headers = parseCsvRow(lines[0]);
        Map<String, Integer> colIdx = new HashMap<>();
        for (int i = 0; i < headers.size(); i++) {
            colIdx.put(headers.get(i).trim().toLowerCase(Locale.US), Integer.valueOf(i));
        }
        for (int r = 1; r < lines.length; r++) {
            if (lines[r].trim().isEmpty()) continue;
            List<String> cells = parseCsvRow(lines[r]);
            String status = unshieldCell(cellAt(cells, colIdx.get("status"))).toUpperCase(Locale.US);
            if ("UNSUPPORTED_FORMAT".equals(status) || "TOO_LARGE_GT_2GB".equals(status)
                    || "TOO_LONG_GT_3H".equals(status) || "INVALID_URL".equals(status)
                    || "DUPLICATE".equals(status)) {
                continue;
            }
            String url = unshieldCell(cellAt(cells, colIdx.get("url")));
            String sid = unshieldCell(cellAt(cells, colIdx.get("source_id")));
            String kind = unshieldCell(cellAt(cells, colIdx.get("source_kind")));
            String fname = unshieldCell(cellAt(cells, colIdx.get("filename")));
            String sect = unshieldCell(cellAt(cells, colIdx.get("section_tag")));
            String durStr = unshieldCell(cellAt(cells, colIdx.get("duration_sec")));

            Models.ManifestEntry inferred = !url.isEmpty() ? draftFromUrl(url, "", "") : null;
            String effectiveSid = !sid.isEmpty() ? sid : (inferred != null ? inferred.sourceId : "");
            if (effectiveSid.isEmpty()) continue;
            try {
                Identity.validateSourceId(effectiveSid);
            } catch (IllegalArgumentException ex) {
                warnings.add("Skipped CSV row " + (r + 1) + ": invalid source_id " + effectiveSid);
                continue;
            }
            Models.ManifestEntry e = new Models.ManifestEntry();
            e.sourceId = effectiveSid;
            if ("youtube_url".equals(kind) || "google_drive_video".equals(kind)
                    || "google_drive_audio".equals(kind) || "local_file".equals(kind)) {
                e.sourceKind = kind;
            } else if (effectiveSid.startsWith("yt_")) {
                e.sourceKind = "youtube_url";
            } else if (fname.toLowerCase(Locale.US).endsWith(".mp3")
                    || fname.toLowerCase(Locale.US).endsWith(".m4a")
                    || fname.toLowerCase(Locale.US).endsWith(".wav")
                    || fname.toLowerCase(Locale.US).endsWith(".aac")) {
                e.sourceKind = "google_drive_audio";
            } else {
                e.sourceKind = "google_drive_video";
            }
            if ("youtube_url".equals(e.sourceKind)) {
                e.canonicalUrl = Identity.canonicalYoutubeUrl(effectiveSid.substring(3), null);
            } else if (effectiveSid.startsWith("gdrive_")) {
                e.driveFileId = effectiveSid.substring(7);
                e.canonicalUrl = Identity.canonicalDriveUrl(e.driveFileId, null);
            }
            e.sourceFilename = fname;
            e.sectionTag = !sectionOverride.isEmpty() ? sectionOverride
                    : (!sect.isEmpty() ? Identity.normalizeTopicBucket(sect, "general_neurology") : "general_neurology");
            if (!durStr.isEmpty() && durStr.matches("\\d+")) {
                e.durationSec = Integer.valueOf(Integer.parseInt(durStr));
            }
            drafts.add(e);
        }
    }

    private static String cellAt(List<String> cells, Integer idx) {
        if (idx == null || idx.intValue() < 0 || idx.intValue() >= cells.size()) return "";
        return cells.get(idx.intValue());
    }

    private static String unshieldCell(String val) {
        if (val == null) return "";
        String t = val.trim();
        if (t.length() >= 2 && t.charAt(0) == '\''
                && (t.charAt(1) == '=' || t.charAt(1) == '+' || t.charAt(1) == '-' || t.charAt(1) == '@')) {
            return t.substring(1).trim();
        }
        return t;
    }

    private static List<String> parseCsvRow(String line) {
        List<String> out = new ArrayList<>();
        StringBuilder sb = new StringBuilder();
        boolean inQ = false;
        for (int i = 0; i < line.length(); i++) {
            char c = line.charAt(i);
            if (inQ) {
                if (c == '"' && i + 1 < line.length() && line.charAt(i + 1) == '"') {
                    sb.append('"');
                    i++;
                } else if (c == '"') {
                    inQ = false;
                } else {
                    sb.append(c);
                }
            } else if (c == '"') {
                inQ = true;
            } else if (c == ',') {
                out.add(sb.toString());
                sb.setLength(0);
            } else {
                sb.append(c);
            }
        }
        out.add(sb.toString());
        return out;
    }

    private static Models.ManifestEntry draftFromUrl(String rawUrl, String label, String sectionTag) {
        return draftFromUrl(rawUrl, label, sectionTag, "google_drive_video");
    }

    private static Models.ManifestEntry draftFromUrl(
            String rawUrl, String label, String sectionTag, String driveKind
    ) {
        String clean = Validator.stripTrailingUrlPunct(rawUrl.trim());
        String yt = Identity.extractYoutubeId(clean);
        if (yt != null) {
            Models.ManifestEntry e = new Models.ManifestEntry();
            e.sourceId = Identity.makeYoutubeSourceId(yt);
            e.sourceKind = "youtube_url";
            e.canonicalUrl = Identity.canonicalYoutubeUrl(yt, null);
            e.label = label == null ? "" : label.trim();
            e.sectionTag = sectionTag == null ? "" : sectionTag;
            return e;
        }
        String drv = Identity.extractDriveFileId(clean);
        if (drv != null) {
            Models.ManifestEntry e = new Models.ManifestEntry();
            e.sourceId = Identity.makeDriveSourceId(drv);
            e.sourceKind = "google_drive_audio".equals(driveKind) ? "google_drive_audio" : "google_drive_video";
            e.driveFileId = drv;
            e.canonicalUrl = Identity.canonicalDriveUrl(drv, null);
            e.label = label == null ? "" : label.trim();
            e.sectionTag = sectionTag == null ? "" : sectionTag;
            return e;
        }
        return null;
    }

    public synchronized boolean setSourceKind(String sourceId, String newSourceKind) throws IOException {
        Identity.validateSourceId(sourceId);
        if (!"google_drive_audio".equals(newSourceKind) && !"google_drive_video".equals(newSourceKind)) {
            throw new IllegalArgumentException("Source kind toggle supports google_drive_audio or google_drive_video");
        }
        if (!sourceId.startsWith("gdrive_")) {
            throw new IllegalArgumentException("Only Google Drive entries can switch between Drive Audio and Drive Video");
        }
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Models.ManifestEntry entry = manifest.get(sourceId);
        if (entry == null) {
            return false;
        }
        entry.sourceKind = newSourceKind;
        saveManifest(manifest);
        Models.StudyPack cached = loadPack(sourceId);
        if (cached != null) {
            cached.sourceKind = newSourceKind;
            atomicWriteUtf8(new File(cacheDir, sourceId + ".json"), MiniJson.stringify(cached.toMap(), true) + "\n");
        }
        return true;
    }

    public synchronized Map<String, Object> importPack(String rawText, String expectedSourceId, String engine) throws IOException {
        return importPack(rawText, expectedSourceId, engine, false, 0);
    }

    public synchronized Map<String, Object> importPack(
            String rawText,
            String expectedSourceId,
            String engine,
            boolean mergeWithExisting,
            int timestampOffsetSec
    ) throws IOException {
        String candidateSid = expectedSourceId == null ? "" : expectedSourceId.trim();
        Map<String, Object> parsedObj;
        try {
            String jsonStr = Validator.extractJsonFromText(rawText);
            parsedObj = MiniJson.parseObject(jsonStr);
        } catch (Exception ex) {
            return recordFailure(candidateSid, "Invalid or truncated JSON: " + ex.getMessage(), rawText);
        }

        if (candidateSid.isEmpty() && parsedObj.get("source_id") instanceof String) {
            String rs = ((String) parsedObj.get("source_id")).trim();
            if (Identity.SOURCE_ID_RE.matcher(rs).matches()) {
                candidateSid = rs;
            }
        }

        Models.StudyPack pack;
        try {
            pack = Models.StudyPack.fromMap(parsedObj);
        } catch (Exception ex) {
            return recordFailure(candidateSid, "Schema/source_id validation failed: " + ex.getMessage(), rawText);
        }

        if (expectedSourceId != null && !expectedSourceId.trim().isEmpty()
                && !expectedSourceId.trim().equals(pack.sourceId)) {
            return recordFailure(
                    expectedSourceId.trim(),
                    "Source ID mismatch: expected '" + expectedSourceId.trim() + "', got '" + pack.sourceId + "'",
                    rawText
            );
        }

        int appliedShift = Math.max(0, timestampOffsetSec);
        if (appliedShift > 0) {
            shiftPackTimestamps(pack, appliedShift);
        }

        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Models.ManifestEntry entry = manifest.get(pack.sourceId);
        if (entry == null) {
            int nextIdx = 1;
            for (Models.ManifestEntry m : manifest.values()) {
                nextIdx = Math.max(nextIdx, m.playlistIndex + 1);
            }
            entry = new Models.ManifestEntry();
            entry.sourceId = pack.sourceId;
            entry.sourceKind = pack.sourceKind;
            entry.sourceFilename = pack.sourceFilename;
            entry.playlistIndex = nextIdx;
            entry.label = pack.title;
            entry.sectionTag = Identity.normalizeTopicBucket(pack.topicBucket, "general_neurology");
            if ("youtube_url".equals(pack.sourceKind) && pack.sourceId.startsWith("yt_")) {
                entry.canonicalUrl = Identity.canonicalYoutubeUrl(pack.sourceId.substring(3), null);
            } else if (pack.sourceId.startsWith("gdrive_")) {
                entry.driveFileId = pack.sourceId.substring(7);
                entry.canonicalUrl = Identity.canonicalDriveUrl(entry.driveFileId, null);
            }
            manifest.put(entry.sourceId, entry);
        }

        Validator.LintResult lres;
        try {
            lres = Validator.lintStudyPack(pack, entry.sectionTag, entry.durationSec);
        } catch (Exception ex) {
            return recordFailure(pack.sourceId, "Validation rejected empty/invalid pack: " + ex.getMessage(), rawText);
        }

        boolean didMerge = false;
        if (mergeWithExisting) {
            Models.StudyPack existing = loadPack(lres.pack.sourceId);
            if (existing != null) {
                Models.StudyPack merged = mergeStudyPacks(existing, lres.pack);
                lres = Validator.lintStudyPack(merged, entry.sectionTag, entry.durationSec);
                didMerge = true;
            }
        }

        File cacheFile = new File(cacheDir, lres.pack.sourceId + ".json");
        atomicWriteUtf8(cacheFile, MiniJson.stringify(lres.pack.toMap(), true) + "\n");

        entry.activeCachePath = cacheFile.getAbsolutePath();
        entry.activeEngine = (engine == null || engine.isEmpty()) ? "manual_json" : engine;
        entry.needsVisualReview = lres.pack.needsVisualReview;
        entry.visualReviewReason = lres.pack.visualReviewReason;
        entry.pendingRepair = false;
        entry.error = "";
        entry.validationWarnings = new ArrayList<>(lres.warnings);
        if (entry.label.isEmpty() && !lres.pack.title.isEmpty()) entry.label = lres.pack.title;
        if (entry.sectionTag.isEmpty()) entry.sectionTag = lres.pack.topicBucket;
        entry.status = "VALIDATED";
        saveManifest(manifest);

        Map<String, Models.ApprovalRecord> approvals = loadApprovals();
        File chkFile = new File(outDir, "review/" + lres.pack.sourceId + "_quarantine.md");
        if (!lres.quarantineReasons.isEmpty() || chkFile.isFile()) {
            writeIfChanged(chkFile, Validator.renderQuarantineChecklist(entry, lres, approvals));
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("success", Boolean.TRUE);
        out.put("sourceId", lres.pack.sourceId);
        out.put("merged", Boolean.valueOf(didMerge));
        out.put("shiftedBySec", Integer.valueOf(appliedShift));
        out.put("totalClozes", Integer.valueOf(lres.pack.clozeItems.size()));
        out.put("totalVignettes", Integer.valueOf(lres.pack.vignetteQas.size()));
        out.put("warnings", lres.warnings);
        out.put("quarantineCount", Integer.valueOf(lres.quarantineReasons.size()));
        return out;
    }

    private static String shiftTs(String ts, int offsetSec) {
        if (offsetSec <= 0 || ts == null || ts.trim().isEmpty()) {
            return ts;
        }
        try {
            int secs = Identity.parseTimestampSeconds(ts);
            return Identity.formatTimestampHms(secs + offsetSec);
        } catch (IllegalArgumentException ex) {
            return ts;
        }
    }

    private static void shiftPackTimestamps(Models.StudyPack pack, int offsetSec) {
        if (offsetSec <= 0) return;
        for (Models.OutlineSection s : pack.outline) {
            s.timestamp = shiftTs(s.timestamp, offsetSec);
        }
        for (Models.LocalizationChain l : pack.localizationChains) {
            l.timestamp = shiftTs(l.timestamp, offsetSec);
        }
        for (Models.OrderedProtocol p : pack.orderedProtocols) {
            p.timestamp = shiftTs(p.timestamp, offsetSec);
        }
        for (Models.ComparisonRow r : pack.comparisonTable) {
            r.timestamp = shiftTs(r.timestamp, offsetSec);
        }
        for (Models.VisualAnchor v : pack.visualAnchors) {
            v.timestamp = shiftTs(v.timestamp, offsetSec);
        }
        for (Models.ClozeItem c : pack.clozeItems) {
            c.timestamp = shiftTs(c.timestamp, offsetSec);
            if (c.linkedVisualTimestamp != null && !c.linkedVisualTimestamp.trim().isEmpty()) {
                c.linkedVisualTimestamp = shiftTs(c.linkedVisualTimestamp, offsetSec);
            }
        }
        for (Models.VignetteQA v : pack.vignetteQas) {
            v.timestamp = shiftTs(v.timestamp, offsetSec);
            if (v.linkedVisualTimestamp != null && !v.linkedVisualTimestamp.trim().isEmpty()) {
                v.linkedVisualTimestamp = shiftTs(v.linkedVisualTimestamp, offsetSec);
            }
        }
    }

    private static Models.StudyPack mergeStudyPacks(Models.StudyPack base, Models.StudyPack incoming) {
        Models.StudyPack merged = base.deepCopy();
        if (merged.title.isEmpty() && !incoming.title.isEmpty()) merged.title = incoming.title;
        if (merged.speaker.isEmpty() && !incoming.speaker.isEmpty()) merged.speaker = incoming.speaker;
        if (merged.sourceFilename.isEmpty() && !incoming.sourceFilename.isEmpty()) {
            merged.sourceFilename = incoming.sourceFilename;
        }
        if ("general_neurology".equals(merged.topicBucket) && !incoming.topicBucket.isEmpty()
                && !"general_neurology".equals(incoming.topicBucket)) {
            merged.topicBucket = incoming.topicBucket;
        }
        String incSum = incoming.executiveSummary == null ? "" : incoming.executiveSummary.trim();
        if (!incSum.isEmpty()) {
            if (merged.executiveSummary.trim().isEmpty()) {
                merged.executiveSummary = incSum;
            } else if (!merged.executiveSummary.contains(incSum)) {
                merged.executiveSummary = merged.executiveSummary.trim() + "\n\n" + incSum;
            }
        }
        merged.needsVisualReview = merged.needsVisualReview || incoming.needsVisualReview;
        String incVr = incoming.visualReviewReason == null ? "" : incoming.visualReviewReason.trim();
        if (!incVr.isEmpty()) {
            if (merged.visualReviewReason.trim().isEmpty()) {
                merged.visualReviewReason = incVr;
            } else if (!merged.visualReviewReason.contains(incVr)) {
                merged.visualReviewReason = merged.visualReviewReason.trim() + "; " + incVr;
            }
        }

        Set<String> seenOutline = new LinkedHashSet<>();
        for (Models.OutlineSection s : merged.outline) {
            seenOutline.add(s.timestamp.trim() + "|" + s.heading.trim().toLowerCase(Locale.US));
        }
        for (Models.OutlineSection s : incoming.outline) {
            String key = s.timestamp.trim() + "|" + s.heading.trim().toLowerCase(Locale.US);
            if (seenOutline.add(key)) {
                Models.OutlineSection copy = new Models.OutlineSection();
                copy.timestamp = s.timestamp;
                copy.heading = s.heading;
                copy.keyPoints = new ArrayList<>(s.keyPoints);
                merged.outline.add(copy);
            }
        }

        Set<String> seenRules = new LinkedHashSet<>();
        for (String r : merged.clinicalRulesCutoffsAndTrials) seenRules.add(r.trim().toLowerCase(Locale.US));
        for (String r : incoming.clinicalRulesCutoffsAndTrials) {
            if (!r.trim().isEmpty() && seenRules.add(r.trim().toLowerCase(Locale.US))) {
                merged.clinicalRulesCutoffsAndTrials.add(r);
            }
        }

        Set<String> seenPearls = new LinkedHashSet<>();
        for (String p : merged.clinicalPearlsAndPitfalls) seenPearls.add(p.trim().toLowerCase(Locale.US));
        for (String p : incoming.clinicalPearlsAndPitfalls) {
            if (!p.trim().isEmpty() && seenPearls.add(p.trim().toLowerCase(Locale.US))) {
                merged.clinicalPearlsAndPitfalls.add(p);
            }
        }

        Set<String> seenVisuals = new LinkedHashSet<>();
        for (Models.VisualAnchor va : merged.visualAnchors) {
            seenVisuals.add(va.timestamp.trim() + "|" + va.summary.trim().toLowerCase(Locale.US));
        }
        for (Models.VisualAnchor va : incoming.visualAnchors) {
            String key = va.timestamp.trim() + "|" + va.summary.trim().toLowerCase(Locale.US);
            if (seenVisuals.add(key)) {
                Models.VisualAnchor copy = new Models.VisualAnchor();
                copy.timestamp = va.timestamp;
                copy.visualType = va.visualType;
                copy.summary = va.summary;
                copy.needsHighresZoom = va.needsHighresZoom;
                merged.visualAnchors.add(copy);
            }
        }

        Set<String> seenLocs = new LinkedHashSet<>();
        for (Models.LocalizationChain l : merged.localizationChains) {
            seenLocs.add(Identity.normalizeAnchorText(l.syndromeOrPresentation)
                    + "||" + Identity.normalizeAnchorText(l.neuraxisLevel));
        }
        for (Models.LocalizationChain l : incoming.localizationChains) {
            String key = Identity.normalizeAnchorText(l.syndromeOrPresentation)
                    + "||" + Identity.normalizeAnchorText(l.neuraxisLevel);
            if (seenLocs.add(key)) merged.localizationChains.add(l.copy());
        }

        Set<String> seenProtos = new LinkedHashSet<>();
        for (Models.OrderedProtocol p : merged.orderedProtocols) {
            seenProtos.add(Identity.normalizeAnchorText(p.title)
                    + "||" + Identity.normalizeAnchorText(p.triggerContext));
        }
        for (Models.OrderedProtocol p : incoming.orderedProtocols) {
            String key = Identity.normalizeAnchorText(p.title)
                    + "||" + Identity.normalizeAnchorText(p.triggerContext);
            if (seenProtos.add(key)) merged.orderedProtocols.add(p.copy());
        }

        Set<String> seenComps = new LinkedHashSet<>();
        for (Models.ComparisonRow r : merged.comparisonTable) {
            seenComps.add(Identity.normalizeAnchorText(r.tableGroup)
                    + "||" + Identity.normalizeAnchorText(r.entity));
        }
        for (Models.ComparisonRow r : incoming.comparisonTable) {
            String key = Identity.normalizeAnchorText(r.tableGroup)
                    + "||" + Identity.normalizeAnchorText(r.entity);
            if (seenComps.add(key)) merged.comparisonTable.add(r.copy());
        }

        Set<String> seenClozes = new LinkedHashSet<>();
        for (Models.ClozeItem c : merged.clozeItems) {
            seenClozes.add(Identity.canonicalClozeAnchor(c.clozeText));
        }
        for (Models.ClozeItem c : incoming.clozeItems) {
            String key = Identity.canonicalClozeAnchor(c.clozeText);
            if (seenClozes.add(key)) merged.clozeItems.add(c.copy());
        }

        Set<String> seenVigs = new LinkedHashSet<>();
        for (Models.VignetteQA v : merged.vignetteQas) {
            seenVigs.add(Identity.normalizeAnchorText(v.stem)
                    + "||" + Identity.normalizeAnchorText(v.question));
        }
        for (Models.VignetteQA v : incoming.vignetteQas) {
            String key = Identity.normalizeAnchorText(v.stem)
                    + "||" + Identity.normalizeAnchorText(v.question);
            if (seenVigs.add(key)) merged.vignetteQas.add(v.copy());
        }

        return merged;
    }

    private Map<String, Object> recordFailure(String candidateSid, String err, String rawText) throws IOException {
        String repairPrompt = Validator.buildRepairPrompt(candidateSid, err, rawText);
        String fname = (candidateSid != null && Identity.SOURCE_ID_RE.matcher(candidateSid).matches())
                ? candidateSid + "_repair.txt"
                : "invalid_" + Identity.sha256Hex(rawText == null ? "" : rawText).substring(0, 8) + "_repair.txt";
        File rpFile = new File(outDir, "review/_repair/" + fname);
        atomicWriteUtf8(rpFile, repairPrompt);

        if (candidateSid != null && !candidateSid.isEmpty()) {
            Map<String, Models.ManifestEntry> manifest = loadManifest();
            Models.ManifestEntry entry = manifest.get(candidateSid);
            if (entry != null) {
                entry.pendingRepair = true;
                entry.error = err;
                if (!"VALIDATED".equals(entry.status) && !"EXPORTED".equals(entry.status)) {
                    entry.status = "REPAIR_NEEDED";
                }
                saveManifest(manifest);
            }
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("success", Boolean.FALSE);
        out.put("sourceId", candidateSid);
        out.put("error", err);
        out.put("repairPrompt", repairPrompt);
        return out;
    }

    public synchronized void importTranscript(String sourceId, String markdown) throws IOException {
        importTranscript(sourceId, markdown, false);
    }

    public synchronized void importTranscript(String sourceId, String markdown, boolean append) throws IOException {
        Identity.validateSourceId(sourceId);
        File f = new File(transcriptsDir, sourceId + "_transcript.md");
        String payload = markdown == null ? "" : markdown;
        if (append && f.isFile()) {
            String existing = readUtf8(f).trim();
            if (!existing.isEmpty()) {
                String stripped = FRONTMATTER_RE.matcher(payload).replaceFirst("").trim();
                payload = stripped.isEmpty() ? existing + "\n" : existing + "\n\n" + stripped + "\n";
            }
        }
        writeIfChanged(f, payload);
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Models.ManifestEntry entry = manifest.get(sourceId);
        if (entry != null) {
            entry.transcriptPath = f.getAbsolutePath();
            if ("PENDING".equals(entry.status)) {
                entry.status = "TRANSCRIBED";
            }
            saveManifest(manifest);
        }
    }

    public synchronized Models.ApprovalRecord applyApproval(
            String guid,
            String decision,
            String overrideText,
            String overrideExtra
    ) throws IOException {
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Map<String, Models.ApprovalRecord> approvals = loadApprovals();

        String foundKind = null;
        String foundAnchor = null;
        List<String> foundReasons = null;
        Models.ManifestEntry ownerEntry = null;
        Validator.LintResult ownerLint = null;

        for (Models.ManifestEntry entry : manifest.values()) {
            if (!"VALIDATED".equals(entry.status) && !"EXPORTED".equals(entry.status)) continue;
            Models.StudyPack pack = loadPack(entry.sourceId);
            if (pack == null) continue;
            Validator.LintResult lres = Validator.lintStudyPack(pack, entry.sectionTag, entry.durationSec);
            Identity.ItemIdentity ident = lres.guidIndex.byGuid.get(guid);
            if (ident != null) {
                foundKind = ident.itemKind;
                foundAnchor = ident.anchorKey;
                foundReasons = lres.quarantineReasons.getOrDefault(guid, new ArrayList<>());
                ownerEntry = entry;
                ownerLint = lres;
                break;
            }
        }

        if (foundKind == null) {
            Models.ApprovalRecord existing = approvals.get(guid);
            if (existing == null) {
                throw new IllegalArgumentException("Unknown item GUID: " + guid);
            }
            foundKind = existing.itemKind;
            foundAnchor = existing.anchorKey;
            foundReasons = existing.quarantineReasons;
        }

        String cleanOverride = overrideText == null ? "" : overrideText.trim();
        Models.ApprovalRecord existing = approvals.get(guid);
        if ("approved".equals(decision) && "cloze".equals(foundKind)) {
            boolean hadBroken = foundReasons.contains("broken_cloze_syntax");
            String prevOverride = existing == null ? "" : existing.overrideText.trim();
            if (hadBroken && cleanOverride.isEmpty() && prevOverride.isEmpty()) {
                throw new IllegalArgumentException(
                        "Broken cloze syntax requires a valid fix/override before approving (tap Fix / Override or pass --override-text).");
            }
            if (!cleanOverride.isEmpty()) {
                List<Identity.ClozeNode> nodes = Identity.parseClozeAst(cleanOverride, true);
                for (Identity.ClozeNode n : nodes) {
                    if (n instanceof Identity.ClozeSpan) {
                        String ans = ((Identity.ClozeSpan) n).answer.trim();
                        if (!ans.isEmpty() && ans.split("\\s+").length > 12) {
                            throw new IllegalArgumentException("Cloze blank exceeds 12 words");
                        }
                    }
                }
                if (cleanOverride.length() > 320) {
                    throw new IllegalArgumentException("Cloze override exceeds 320 characters");
                }
            }
        }

        Models.ApprovalRecord rec = new Models.ApprovalRecord();
        rec.guid = guid;
        rec.itemKind = foundKind;
        rec.anchorKey = foundAnchor;
        rec.decision = decision;
        rec.overrideText = !cleanOverride.isEmpty() ? cleanOverride : (existing != null ? existing.overrideText : "");
        rec.overrideExtra = (overrideExtra != null && !overrideExtra.trim().isEmpty())
                ? overrideExtra.trim() : (existing != null ? existing.overrideExtra : "");
        rec.quarantineReasons = new ArrayList<>(foundReasons);
        rec.source = "mobile_app";
        rec.reviewedAt = utcNowIso();
        approvals.put(guid, rec);
        saveApprovals(approvals);

        if (ownerEntry != null && ownerLint != null) {
            File chkFile = new File(outDir, "review/" + ownerEntry.sourceId + "_quarantine.md");
            if (!ownerLint.quarantineReasons.isEmpty() || chkFile.isFile()) {
                writeIfChanged(chkFile, Validator.renderQuarantineChecklist(ownerEntry, ownerLint, approvals));
            }
        }
        return rec;
    }

    public synchronized int foldChecklistMarkdown(String markdown) throws IOException {
        int folded = 0;
        for (Validator.ChecklistDecision cd : Validator.parseCheckedDecisions(markdown)) {
            try {
                applyApproval(cd.guid, cd.decision, "", "");
                folded++;
            } catch (IllegalArgumentException ignored) {
                // e.g. broken cloze without override stays blocked
            }
        }
        return folded;
    }

    public synchronized Models.ExportDataset buildDataset(String topicFilter) {
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Map<String, Models.ApprovalRecord> approvals = loadApprovals();
        Map<String, Models.StudyPack> packs = new LinkedHashMap<>();
        Map<String, String> transcripts = new LinkedHashMap<>();
        Map<String, String> syntheses = new LinkedHashMap<>();

        for (Models.ManifestEntry e : manifest.values()) {
            Models.StudyPack p = loadPack(e.sourceId);
            if (p != null) packs.put(e.sourceId, p);
            File tf = new File(transcriptsDir, e.sourceId + "_transcript.md");
            if (tf.isFile()) {
                try {
                    transcripts.put(e.sourceId, readUtf8(tf));
                } catch (IOException ignored) {}
            }
        }
        File[] synFiles = synthesesDir.listFiles();
        if (synFiles != null) {
            for (File sf : synFiles) {
                String n = sf.getName();
                if (n.endsWith("_master.md")) {
                    String topic = n.substring(0, n.length() - "_master.md".length());
                    try {
                        syntheses.put(topic, readUtf8(sf));
                    } catch (IOException ignored) {}
                }
            }
        }
        return ExportCore.buildExportDataset(manifest, packs, approvals, transcripts, syntheses, topicFilter);
    }

    public synchronized Map<String, Object> exportAll(Models.ExportOptions opts) throws IOException {
        Models.ExportDataset ds = buildDataset(opts.topicFilter);
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        boolean unfiltered = opts.topicFilter == null || opts.topicFilter.trim().isEmpty();

        List<String> writtenRelPaths = new ArrayList<>();

        // Anki CSVs
        AnkiExporter.AnkiExportResult ankiRes = AnkiExporter.exportAnkiCsvs(ds, opts);
        File ankiDir = new File(outDir, "anki");
        for (Map.Entry<String, String> e : ankiRes.files.entrySet()) {
            writeIfChanged(new File(ankiDir, e.getKey()), e.getValue());
            writtenRelPaths.add("out/anki/" + e.getKey());
        }

        // RemNote Markdown
        RemNoteExporter.RemNoteExportResult remRes = RemNoteExporter.exportRemnote(ds, opts);
        File remDir = new File(outDir, "remnote");
        if (unfiltered) cleanMdFiles(remDir, remRes.files.keySet());
        for (Map.Entry<String, String> e : remRes.files.entrySet()) {
            writeIfChanged(new File(remDir, e.getKey()), e.getValue());
            writtenRelPaths.add("out/remnote/" + e.getKey());
        }

        // Obsidian
        Map<String, String> obsFiles = MarkdownExporter.exportObsidian(ds);
        File obsDir = new File(outDir, "obsidian");
        for (Map.Entry<String, String> e : obsFiles.entrySet()) {
            writeIfChanged(new File(obsDir, e.getKey()), e.getValue());
            writtenRelPaths.add("out/obsidian/" + e.getKey());
        }

        // NotebookLM
        Map<String, String> nlmFiles = MarkdownExporter.exportNotebooklm(ds, opts);
        File nlmDir = new File(outDir, "notebooklm");
        if (unfiltered) cleanMdFiles(nlmDir, nlmFiles.keySet());
        for (Map.Entry<String, String> e : nlmFiles.entrySet()) {
            writeIfChanged(new File(nlmDir, e.getKey()), e.getValue());
            writtenRelPaths.add("out/notebooklm/" + e.getKey());
        }

        // Conflicts & Dashboard HTML
        writeIfChanged(new File(outDir, "review/conflicts.md"), MarkdownExporter.renderConflictsReport(ds));
        writtenRelPaths.add("out/review/conflicts.md");

        writeIfChanged(new File(outDir, "dashboard.html"), MarkdownExporter.renderDashboardHtml(ds, manifest));
        writtenRelPaths.add("out/dashboard.html");

        if (unfiltered && !ds.lectures.isEmpty()) {
            boolean chg = false;
            for (Models.ResolvedLecture lec : ds.lectures) {
                Models.ManifestEntry me = manifest.get(lec.entry.sourceId);
                if (me != null && "VALIDATED".equals(me.status)) {
                    me.status = "EXPORTED";
                    chg = true;
                }
            }
            if (chg) saveManifest(manifest);
        }

        Map<String, Object> summary = new LinkedHashMap<>();
        summary.put("lectureCount", Integer.valueOf(ds.lectures.size()));
        summary.put("ankiClean", Integer.valueOf(ankiRes.cleanCount));
        summary.put("ankiQuarantine", Integer.valueOf(ankiRes.quarantineCount));
        summary.put("remnoteCards", Integer.valueOf(remRes.cardCount));
        summary.put("conflicts", Integer.valueOf(ds.conflicts.size()));
        summary.put("files", writtenRelPaths);
        return summary;
    }

    private static void cleanMdFiles(File dir, Set<String> keepNames) {
        File[] files = dir.listFiles();
        if (files == null) return;
        for (File f : files) {
            if (f.isFile() && f.getName().endsWith(".md") && !keepNames.contains(f.getName())) {
                f.delete();
            }
        }
    }

    public synchronized String buildNextPromptStub(String sourceId) {
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Models.ManifestEntry target = (sourceId != null && !sourceId.isEmpty()) ? manifest.get(sourceId) : null;
        if (target == null) {
            List<Models.ManifestEntry> ordered = new ArrayList<>(manifest.values());
            Collections.sort(ordered, Comparator.comparingInt((Models.ManifestEntry a) -> a.playlistIndex)
                    .thenComparing(a -> a.sourceId));
            for (Models.ManifestEntry e : ordered) {
                if ("PENDING".equals(e.status) || "TRANSCRIBED".equals(e.status) || "REPAIR_NEEDED".equals(e.status)) {
                    target = e;
                    break;
                }
            }
        }
        if (target == null) {
            return "";
        }
        return "Analyze the lecture carefully and return ONLY valid Lectura Schema 1.0 JSON matching the exact identifiers below.\n"
                + "source_kind: " + target.sourceKind + "\n"
                + "source_id: " + target.sourceId + "\n"
                + "source_filename: " + target.sourceFilename + "\n"
                + "section_tag: " + target.sectionTag + "\n"
                + "url: " + target.canonicalUrl + "\n";
    }

    public synchronized Map<String, Object> buildCustomPrompt(
            String sourceId,
            String mode,
            String startTs,
            String endTs,
            boolean clipStartsAtZero,
            String slidePdfHint,
            String focusNote
    ) {
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Models.ManifestEntry target = (sourceId != null && !sourceId.isEmpty()) ? manifest.get(sourceId) : null;
        if (target == null) {
            throw new IllegalArgumentException("Unknown lecture source_id: " + sourceId);
        }

        String normMode = mode == null ? "audio_only" : mode.trim().toLowerCase(Locale.US);
        if (!"audio_only".equals(normMode)
                && !"audio_pdf".equals(normMode)
                && !"yt_low_res".equals(normMode)
                && !"hydrogen_tx".equals(normMode)) {
            normMode = "audio_only";
        }

        String rawStart = startTs == null ? "" : startTs.trim();
        String rawEnd = endTs == null ? "" : endTs.trim();
        Integer startSec = rawStart.isEmpty() ? null : Integer.valueOf(Identity.parseTimestampSeconds(rawStart));
        Integer endSec = rawEnd.isEmpty() ? null : Integer.valueOf(Identity.parseTimestampSeconds(rawEnd));

        if (startSec != null && endSec != null && endSec.intValue() <= startSec.intValue()) {
            throw new IllegalArgumentException("End timestamp must be after Start timestamp.");
        }
        if (startSec == null && endSec != null && endSec.intValue() <= 0) {
            throw new IllegalArgumentException("End timestamp must be greater than 00:00.");
        }

        boolean hasWindow = (startSec != null || endSec != null);
        int effectiveStartSec = startSec == null ? 0 : startSec.intValue();
        String startLabel = startSec != null
                ? Identity.formatTimestampFullHms(startSec.intValue())
                : (endSec != null ? "00:00:00" : "");
        String endLabel = endSec != null ? Identity.formatTimestampFullHms(endSec.intValue()) : "";

        Integer windowMinutes = null;
        if (endSec != null) {
            int spanSec = endSec.intValue() - effectiveStartSec;
            windowMinutes = Integer.valueOf(Math.max(1, (int) Math.round(spanSec / 60.0)));
        }

        String suggestedClozes;
        String suggestedVignettes;
        if (windowMinutes != null && windowMinutes.intValue() <= 35) {
            suggestedClozes = "8-15";
            suggestedVignettes = "2-4";
        } else if (windowMinutes != null && windowMinutes.intValue() <= 75) {
            suggestedClozes = "15-25";
            suggestedVignettes = "3-6";
        } else if (windowMinutes != null && windowMinutes.intValue() <= 135) {
            suggestedClozes = "25-35";
            suggestedVignettes = "6-9";
        } else {
            suggestedClozes = "35-45";
            suggestedVignettes = "8-12";
        }

        String jumpUrl = target.canonicalUrl;
        if (startSec != null && startSec.intValue() > 0) {
            if ("youtube_url".equals(target.sourceKind) && target.sourceId.startsWith("yt_")) {
                jumpUrl = Identity.canonicalYoutubeUrl(target.sourceId.substring(3), startSec);
            } else if (target.sourceId.startsWith("gdrive_")) {
                String did = !target.driveFileId.isEmpty() ? target.driveFileId : target.sourceId.substring(7);
                jumpUrl = Identity.canonicalDriveUrl(did, startSec);
            }
        }

        String cleanPdf = slidePdfHint == null ? "" : slidePdfHint.trim();
        String cleanFocus = focusNote == null ? "" : focusNote.trim();
        boolean isTranscriptMode = "hydrogen_tx".equals(normMode);
        StringBuilder sb = new StringBuilder();

        if (isTranscriptMode) {
            sb.append("Produce a clean, high-accuracy medical lecture Markdown transcript (Hydrogen mode, Structured Output OFF).\n");
            sb.append("source_kind: ").append(target.sourceKind).append("\n");
            sb.append("source_id: ").append(target.sourceId).append("\n");
            sb.append("source_filename: ").append(target.sourceFilename).append("\n");
            sb.append("section_tag: ").append(target.sectionTag).append("\n");
            sb.append("url: ").append(target.canonicalUrl).append("\n");
            if (!cleanPdf.isEmpty()) {
                sb.append("slide_pdf: ").append(cleanPdf).append("\n");
            }
            sb.append("\n");
            if (hasWindow) {
                String rangeDesc = !endLabel.isEmpty() ? (startLabel + " to " + endLabel) : (startLabel + " to end of lecture");
                sb.append("ANALYSIS WINDOW: ").append(rangeDesc);
                if (windowMinutes != null) {
                    sb.append(" (~").append(windowMinutes.intValue()).append(" min)");
                }
                sb.append(".\n");
                sb.append("- Transcribe ONLY the segment inside this timestamp period.\n");
                if (clipStartsAtZero && effectiveStartSec > 0) {
                    sb.append("- TRIMMED AUDIO OFFSET: The attached audio clip starts at 00:00 (= ").append(startLabel)
                            .append(" in the original lecture). Add +").append(startLabel)
                            .append(" to every [HH:MM:SS] marker so all timestamps reflect the original timeline.\n");
                } else {
                    sb.append("- Keep exact original lecture timestamps [HH:MM:SS] (if using AI Studio video/audio Start/End offset, set Start=")
                            .append(startLabel);
                    if (!endLabel.isEmpty()) {
                        sb.append(", End=").append(endLabel);
                    }
                    sb.append(").\n");
                }
                if (effectiveStartSec > 0) {
                    sb.append("- Because this is a continuation segment (Start > 00:00:00), omit YAML frontmatter so it appends cleanly.\n");
                }
            } else {
                sb.append("ANALYSIS WINDOW: Full lecture (cover evenly from start to end using [HH:MM:SS] timestamps).\n");
            }
            if (!cleanPdf.isEmpty()) {
                sb.append("- Align spoken narration with the attached Slide PDF (").append(cleanPdf)
                        .append("): tag slide transitions as [HH:MM:SS] [Slide N], capture table cutoffs/doses, and flag spoken corrections to slides.\n");
            } else {
                sb.append("- Audio-focused transcription: preserve exact drug names, doses, clinical trial acronyms, localization anatomy, and diagnostic cutoffs in English.\n");
            }
            sb.append("- Do NOT emit JSON or invent unstated numbers.\n");
        } else {
            sb.append("Analyze the lecture carefully and return ONLY valid Lectura Schema 1.0 JSON matching the exact identifiers below.\n");
            sb.append("source_kind: ").append(target.sourceKind).append("\n");
            sb.append("source_id: ").append(target.sourceId).append("\n");
            sb.append("source_filename: ").append(target.sourceFilename).append("\n");
            sb.append("section_tag: ").append(target.sectionTag).append("\n");
            sb.append("url: ").append(target.canonicalUrl).append("\n");
            if (!cleanPdf.isEmpty()) {
                sb.append("slide_pdf: ").append(cleanPdf).append("\n");
            }
            sb.append("\n");

            if ("audio_pdf".equals(normMode)) {
                sb.append("INPUT MODE: Lecture Audio + Slide PDF (minimal/no video).\n");
                sb.append("- Align spoken audio with the attached Slide PDF; keep source_id/source_kind above unchanged so playback links stay clickable.\n");
                sb.append("- Always put the AUDIO timestamp (MM:SS or HH:MM:SS) in `timestamp` — never a slide number.\n");
                sb.append("- Include `[Slide N]` in `extra_detail` (and in `evidence_quote` when citing a PDF table/cutoff).\n");
                sb.append("- If the speaker verbally updates or corrects an older slide, follow the speaker's spoken update and note the slide discrepancy in `extra_detail`.\n");
                sb.append("- Use `source_modality: \"slide_text\"` or `\"table_diagram\"` for PDF-only criteria and `\"narration\"` for spoken points; set `needs_visual_review: false` because the PDF is legible.\n");
            } else if ("yt_low_res".equals(normMode)) {
                sb.append("INPUT MODE: YouTube Lecture (AI Studio Media Resolution: Low, minimal slides).\n");
                sb.append("- Focus primarily on spoken clinical narration, drug doses, trials, localization, and protocols.\n");
                sb.append("- Set `needs_visual_review: false` unless a critical dose/number was shown silently on an unreadable slide (mark only that item `confidence: \"needs_verify\"`).\n");
            } else {
                sb.append("INPUT MODE: Audio-Only Narration (minimal/no slides).\n");
                sb.append("- Keep exact `source_kind` and `source_id` above unchanged so exported Anki/Obsidian links jump directly to the original lecture timestamp.\n");
                sb.append("- Prioritize spoken clinical facts, localization chains, acute management protocols, drug doses/units, diagnostic cutoffs, trials, and exam pitfalls.\n");
                sb.append("- Use `source_modality: \"narration\"` and set `needs_visual_review: false` unless the speaker refers silently to an unstated table/image (mark only that item `confidence: \"needs_verify\"`).\n");
            }

            if (hasWindow) {
                String rangeDesc = !endLabel.isEmpty() ? (startLabel + " to " + endLabel) : (startLabel + " to end of lecture");
                sb.append("\nANALYSIS WINDOW: ").append(rangeDesc);
                if (windowMinutes != null) {
                    sb.append(" (~").append(windowMinutes.intValue()).append(" min)");
                }
                sb.append(".\n");
                sb.append("- Extract ONLY facts, protocols, localizations, clozes, and vignettes from within this timestamp period (ignore content outside this window).\n");
                if (clipStartsAtZero && effectiveStartSec > 0) {
                    sb.append("- TRIMMED AUDIO OFFSET: The attached audio clip starts at 00:00, which corresponds to ")
                            .append(startLabel).append(" (+").append(effectiveStartSec).append("s) in the original lecture.\n");
                    sb.append("- Add +").append(startLabel).append(" to EVERY emitted `timestamp` so all timestamps match the original timeline (")
                            .append(startLabel).append(!endLabel.isEmpty() ? ("-" + endLabel) : "+").append(").\n");
                } else {
                    sb.append("- Emit exact original lecture timestamps (").append(startLabel)
                            .append(!endLabel.isEmpty() ? ("-" + endLabel) : "+")
                            .append(") in MM:SS or HH:MM:SS format");
                    if ("yt_low_res".equals(normMode)) {
                        sb.append(" (set AI Studio video Start=").append(startLabel);
                        if (!endLabel.isEmpty()) sb.append(", End=").append(endLabel);
                        sb.append(")");
                    }
                    sb.append(".\n");
                }
            } else {
                sb.append("\nANALYSIS WINDOW: Full lecture — cover the entire audio evenly from beginning to end using exact original [HH:MM:SS] timestamps.\n");
            }

            sb.append("- Target ").append(suggestedClozes).append(" high-yield `cloze_items` and ")
                    .append(suggestedVignettes).append(" `vignette_qas` (keep `evidence_quote` verbatim and <= 25 words to prevent JSON truncation).\n");
        }

        if (!cleanFocus.isEmpty()) {
            sb.append("\nEXTRA FOCUS: ").append(cleanFocus).append("\n");
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("prompt", sb.toString().trim());
        out.put("mode", normMode);
        out.put("startSec", startSec);
        out.put("endSec", endSec);
        out.put("startLabel", startLabel);
        out.put("endLabel", endLabel);
        out.put("windowMinutes", windowMinutes);
        out.put("suggestedClozes", suggestedClozes);
        out.put("suggestedVignettes", suggestedVignettes);
        out.put("jumpUrl", jumpUrl);
        out.put("isTranscriptMode", Boolean.valueOf(isTranscriptMode));
        return out;
    }

    public synchronized String readRepairPrompt(String sourceId) {
        try {
            Identity.validateSourceId(sourceId);
        } catch (IllegalArgumentException ex) {
            return "";
        }
        File f = new File(outDir, "review/_repair/" + sourceId + "_repair.txt");
        if (!f.isFile()) {
            return "";
        }
        try {
            return readUtf8(f);
        } catch (IOException ex) {
            return "";
        }
    }

    public synchronized int countValidatedForTopic(String topic) {
        String resolved = Validator.resolveTopicBucket(topic, "");
        return buildDataset(resolved).lectures.size();
    }

    public synchronized String buildSynthPrompt(String topic) {
        String resolved = Validator.resolveTopicBucket(topic, "");
        return MarkdownExporter.buildSynthesisPrompt(buildDataset(resolved), resolved);
    }

    public synchronized void saveMasterSynthesis(String topic, String markdown) throws IOException {
        String resolved = Validator.resolveTopicBucket(topic, "");
        Identity.validateTopicSlug(resolved);
        writeIfChanged(new File(synthesesDir, resolved + "_master.md"), (markdown == null ? "" : markdown).trim() + "\n");
    }

    public synchronized void deleteEntry(String sourceId) throws IOException {
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        if (manifest.remove(sourceId) != null) {
            saveManifest(manifest);
        }
        new File(cacheDir, sourceId + ".json").delete();
        new File(outDir, "review/" + sourceId + "_quarantine.md").delete();
    }

    public synchronized String getStateSnapshotJson() {
        Map<String, Models.ManifestEntry> manifest = loadManifest();
        Map<String, Models.ApprovalRecord> approvals = loadApprovals();
        Models.ExportDataset ds = buildDataset("");

        List<Object> manifestList = new ArrayList<>();
        int pendingCount = 0;
        int repairCount = 0;
        int validatedCount = 0;
        List<Models.ManifestEntry> ordered = new ArrayList<>(manifest.values());
        Collections.sort(ordered, Comparator.comparingInt((Models.ManifestEntry a) -> a.playlistIndex)
                .thenComparing(a -> a.sourceId));
        for (Models.ManifestEntry e : ordered) {
            Map<String, Object> m = e.toMap();
            Models.StudyPack cachedPack = loadPack(e.sourceId);
            m.put("cached_clozes", Integer.valueOf(cachedPack == null ? 0 : cachedPack.clozeItems.size()));
            m.put("cached_vignettes", Integer.valueOf(cachedPack == null ? 0 : cachedPack.vignetteQas.size()));
            boolean hasTx = new File(transcriptsDir, e.sourceId + "_transcript.md").isFile();
            m.put("has_transcript", Boolean.valueOf(hasTx));
            manifestList.add(m);
            if ("PENDING".equals(e.status) || "TRANSCRIBED".equals(e.status)) pendingCount++;
            else if ("REPAIR_NEEDED".equals(e.status)) repairCount++;
            else if ("VALIDATED".equals(e.status) || "EXPORTED".equals(e.status)) validatedCount++;
        }

        List<Object> quarantineList = new ArrayList<>();
        for (Models.ManifestEntry e : ordered) {
            if (!"VALIDATED".equals(e.status) && !"EXPORTED".equals(e.status)) continue;
            Models.StudyPack p = loadPack(e.sourceId);
            if (p == null) continue;
            Validator.LintResult lr = Validator.lintStudyPack(p, e.sectionTag, e.durationSec);
            for (Map.Entry<String, List<String>> qe : lr.quarantineReasons.entrySet()) {
                String guid = qe.getKey();
                if (approvals.containsKey(guid)) continue;
                Map<String, Object> qm = new LinkedHashMap<>();
                qm.put("guid", guid);
                qm.put("sourceId", e.sourceId);
                qm.put("lectureTitle", !p.title.isEmpty() ? p.title : e.sourceId);
                qm.put("topicBucket", lr.pack.topicBucket);
                qm.put("itemKind", lr.itemKinds.getOrDefault(guid, "item"));
                qm.put("reasons", new ArrayList<Object>(qe.getValue()));
                qm.put("preview", lr.previews.getOrDefault(guid, ""));
                qm.put("quote", lr.quotes.getOrDefault(guid, ""));
                qm.put("timestamp", lr.timestamps.getOrDefault(guid, "00:00"));
                quarantineList.add(qm);
            }
        }

        List<Object> conflictList = new ArrayList<>();
        for (Models.ClinicalConflict c : ds.conflicts) {
            Map<String, Object> cm = new LinkedHashMap<>();
            cm.put("entityKey", c.entityKey);
            cm.put("topicBucket", c.topicBucket);
            cm.put("unitKind", c.unitKind);
            cm.put("distinctValues", new ArrayList<Object>(c.distinctValues));
            List<Object> cits = new ArrayList<>();
            for (Models.ConflictCitation cit : c.citations) {
                Map<String, Object> citM = new LinkedHashMap<>();
                citM.put("sourceId", cit.sourceId);
                citM.put("lectureTitle", cit.lectureTitle);
                citM.put("valueText", cit.valueText);
                citM.put("timestamp", cit.timestamp);
                citM.put("contextQuote", cit.contextQuote);
                cits.add(citM);
            }
            cm.put("citations", cits);
            conflictList.add(cm);
        }

        Map<String, int[]> topicMap = new TreeMap<>();
        int totalCleanCards = 0;
        List<Object> visualReviewList = new ArrayList<>();
        for (Models.ResolvedLecture lec : ds.lectures) {
            int[] st = topicMap.computeIfAbsent(lec.topicBucket, k -> new int[3]);
            st[0]++;
            int clean = 0;
            for (Models.ResolvedCloze c : lec.clozes) if (!c.isDuplicate && ("high".equals(c.confidence) || c.isApprovedOverride)) clean++;
            for (Models.ResolvedVignette v : lec.vignettes) if (!v.isDuplicate && ("high".equals(v.confidence) || v.isApprovedOverride)) clean++;
            for (Models.ResolvedProtocol p : lec.protocols) if (!p.isDuplicate && ("high".equals(p.confidence) || p.isApprovedOverride)) clean++;
            for (Models.ResolvedLocalization l : lec.localizations) if (!l.isDuplicate && ("high".equals(l.confidence) || l.isApprovedOverride)) clean++;
            st[1] += clean;
            st[2] += lec.pendingQuarantineCount;
            totalCleanCards += clean;

            if (lec.freeTextGated) {
                Map<String, Object> vm = new LinkedHashMap<>();
                vm.put("sourceId", lec.entry.sourceId);
                vm.put("title", !lec.pack.title.isEmpty() ? lec.pack.title : lec.entry.sourceId);
                vm.put("topicBucket", lec.topicBucket);
                vm.put("reason", !lec.pack.visualReviewReason.isEmpty()
                        ? lec.pack.visualReviewReason : "Visual review pending");
                visualReviewList.add(vm);
            }
        }
        List<Object> topicsList = new ArrayList<>();
        for (Map.Entry<String, int[]> te : topicMap.entrySet()) {
            Map<String, Object> tm = new LinkedHashMap<>();
            tm.put("topic", te.getKey());
            tm.put("lectures", Integer.valueOf(te.getValue()[0]));
            tm.put("cleanCards", Integer.valueOf(te.getValue()[1]));
            tm.put("quarantined", Integer.valueOf(te.getValue()[2]));
            topicsList.add(tm);
        }

        List<String> exportedFiles = new ArrayList<>();
        collectRelFiles(outDir, "out", exportedFiles);
        Collections.sort(exportedFiles);

        List<String> kitFiles = new ArrayList<>();
        File[] sk = studioKitDir.listFiles();
        if (sk != null) {
            for (File f : sk) if (f.isFile()) kitFiles.add(f.getName());
            Collections.sort(kitFiles);
        }

        Map<String, Object> kpis = new LinkedHashMap<>();
        kpis.put("totalLectures", Integer.valueOf(manifest.size()));
        kpis.put("validatedLectures", Integer.valueOf(validatedCount));
        kpis.put("pendingLectures", Integer.valueOf(pendingCount));
        kpis.put("repairLectures", Integer.valueOf(repairCount));
        kpis.put("cleanCards", Integer.valueOf(totalCleanCards));
        kpis.put("quarantinedItems", Integer.valueOf(quarantineList.size()));
        kpis.put("conflicts", Integer.valueOf(conflictList.size()));
        kpis.put("visualReviewLectures", Integer.valueOf(visualReviewList.size()));

        Map<String, Object> snap = new LinkedHashMap<>();
        snap.put("kpis", kpis);
        snap.put("manifest", manifestList);
        snap.put("quarantineItems", quarantineList);
        snap.put("conflicts", conflictList);
        snap.put("visualReviewQueue", visualReviewList);
        snap.put("topics", topicsList);
        snap.put("exportedFiles", exportedFiles);
        snap.put("studioKitFiles", kitFiles);
        return MiniJson.stringify(snap, false);
    }

    private static void collectRelFiles(File dir, String prefix, List<String> out) {
        File[] list = dir.listFiles();
        if (list == null) return;
        for (File f : list) {
            if (f.getName().startsWith(".")) continue;
            String rel = prefix + "/" + f.getName();
            if (f.isDirectory()) collectRelFiles(f, rel, out);
            else out.add(rel);
        }
    }
}
