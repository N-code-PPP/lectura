package com.lectura.core;

import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Single identity source of truth: 4-source IDs, Cloze AST, 5-kind GUIDs, timestamps, tags. */
public final class Identity {
    private Identity() {}

    public static final Pattern YOUTUBE_ID_RE = Pattern.compile("^[A-Za-z0-9_-]{11}$");
    public static final Pattern DRIVE_ID_RE = Pattern.compile("^[A-Za-z0-9_-]{10,64}$");
    public static final Pattern LOCAL_HASH_RE = Pattern.compile("^[0-9a-f]{12}$");
    public static final Pattern SOURCE_ID_RE = Pattern.compile(
            "^(yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12})$"
    );
    public static final Pattern TOPIC_SLUG_RE = Pattern.compile("^[a-z0-9][a-z0-9_]{0,63}$");

    private static final Set<String> YOUTUBE_HOSTS = Collections.unmodifiableSet(
            new HashSet<>(Arrays.asList("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"))
    );
    private static final Pattern DRIVE_FILE_PATH_RE = Pattern.compile(
            "^/file/(?:u/\\d+/)?d/([A-Za-z0-9_-]{10,64})(?:/.*)?$"
    );
    private static final Pattern CLOZE_INDEX_RE = Pattern.compile("^(?:c)?([0-9]+)$");
    private static final Pattern MULTI_WS_RE = Pattern.compile("\\s+");
    private static final Pattern NON_SLUG_CHARS_RE = Pattern.compile("[^a-z0-9_-]+");
    private static final Pattern NON_TOPIC_CHARS_RE = Pattern.compile("[^a-z0-9]+");
    private static final String EDGE_PUNCT = ".,;:!?\"'()[]{}-\u2013\u2014 \t\n\r";
    private static final Set<String> RESERVED_WINDOWS_NAMES = Collections.unmodifiableSet(
            new HashSet<>(Arrays.asList(
                    "CON", "PRN", "AUX", "NUL",
                    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
                    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"
            ))
    );

    public static final class ClozeParseException extends RuntimeException {
        private static final long serialVersionUID = 1L;

        public ClozeParseException(String message) {
            super(message);
        }
    }

    public interface ClozeNode {}

    public static final class TextRun implements ClozeNode {
        public final String text;

        public TextRun(String text) {
            this.text = text;
        }
    }

    public static final class ClozeSpan implements ClozeNode {
        public final int index;
        public final String answer;
        public final String hint;

        public ClozeSpan(int index, String answer, String hint) {
            this.index = index;
            this.answer = answer;
            this.hint = hint;
        }
    }

    public static final class ItemIdentity {
        public final String guid;
        public final String itemKind;
        public final String anchorKey;
        public final int index;

        public ItemIdentity(String guid, String itemKind, String anchorKey, int index) {
            this.guid = guid;
            this.itemKind = itemKind;
            this.anchorKey = anchorKey;
            this.index = index;
        }
    }

    public static final class LectureGuidIndex {
        public final List<ItemIdentity> cloze = new ArrayList<>();
        public final List<ItemIdentity> vignette = new ArrayList<>();
        public final List<ItemIdentity> protocol = new ArrayList<>();
        public final List<ItemIdentity> localization = new ArrayList<>();
        public final List<ItemIdentity> comparison = new ArrayList<>();
        public final Map<String, ItemIdentity> byGuid = new LinkedHashMap<>();
    }

    public static String validateSourceId(String sourceId) {
        if (sourceId == null || !SOURCE_ID_RE.matcher(sourceId).matches()) {
            throw new IllegalArgumentException("Unsafe or invalid canonical source_id: " + sourceId);
        }
        return sourceId;
    }

    public static String validateTopicSlug(String topicSlug) {
        if (topicSlug == null || !TOPIC_SLUG_RE.matcher(topicSlug).matches()) {
            throw new IllegalArgumentException("Unsafe or invalid topic_slug: " + topicSlug);
        }
        return topicSlug;
    }

    public static String normalizeTopicBucket(String raw, String fallback) {
        if (raw == null) {
            return fallback;
        }
        String cleaned = NON_TOPIC_CHARS_RE.matcher(raw.trim().toLowerCase(Locale.US)).replaceAll("_");
        cleaned = stripChar(cleaned, '_');
        if (cleaned.isEmpty()) {
            return fallback;
        }
        if (cleaned.length() > 64) {
            cleaned = cleaned.substring(0, 64);
        }
        cleaned = stripEndChar(cleaned, '_');
        return cleaned.isEmpty() ? fallback : cleaned;
    }

    private static String stripChar(String s, char ch) {
        int start = 0;
        int end = s.length();
        while (start < end && s.charAt(start) == ch) {
            start++;
        }
        while (end > start && s.charAt(end - 1) == ch) {
            end--;
        }
        return s.substring(start, end);
    }

    private static String stripEndChar(String s, char ch) {
        int end = s.length();
        while (end > 0 && s.charAt(end - 1) == ch) {
            end--;
        }
        return s.substring(0, end);
    }

    public static String extractYoutubeId(String rawUrl) {
        if (rawUrl == null) {
            return null;
        }
        try {
            URI uri = new URI(rawUrl.trim());
            String scheme = uri.getScheme();
            if (scheme == null || (!scheme.equalsIgnoreCase("http") && !scheme.equalsIgnoreCase("https"))) {
                return null;
            }
            String host = uri.getHost();
            if (host == null) {
                return null;
            }
            host = host.toLowerCase(Locale.US);
            if (!YOUTUBE_HOSTS.contains(host)) {
                return null;
            }
            String path = uri.getPath() == null ? "" : uri.getPath();
            String candidate = null;
            if ("youtu.be".equals(host)) {
                String p = path.startsWith("/") ? path.substring(1) : path;
                int slash = p.indexOf('/');
                candidate = slash >= 0 ? p.substring(0, slash) : p;
                if (candidate.isEmpty()) {
                    candidate = null;
                }
            } else if ("/watch".equals(path)) {
                candidate = queryParam(uri.getRawQuery(), "v");
            } else {
                String[] rawParts = path.split("/");
                List<String> parts = new ArrayList<>();
                for (String rp : rawParts) {
                    if (!rp.isEmpty()) {
                        parts.add(rp);
                    }
                }
                if (parts.size() >= 2) {
                    String head = parts.get(0);
                    if ("live".equals(head) || "shorts".equals(head) || "embed".equals(head)) {
                        candidate = parts.get(1);
                    }
                }
            }
            if (candidate != null && YOUTUBE_ID_RE.matcher(candidate).matches()) {
                return candidate;
            }
            return null;
        } catch (Exception ex) {
            return null;
        }
    }

    public static String extractDriveFileId(String rawUrl) {
        if (rawUrl == null) {
            return null;
        }
        try {
            URI uri = new URI(rawUrl.trim());
            String scheme = uri.getScheme();
            if (scheme == null || (!scheme.equalsIgnoreCase("http") && !scheme.equalsIgnoreCase("https"))) {
                return null;
            }
            String host = uri.getHost();
            if (host == null || !"drive.google.com".equals(host.toLowerCase(Locale.US))) {
                return null;
            }
            String path = uri.getPath() == null ? "" : uri.getPath();
            Matcher m = DRIVE_FILE_PATH_RE.matcher(path);
            if (m.matches()) {
                return m.group(1);
            }
            if ("/open".equals(path) || "/uc".equals(path)) {
                String idVal = queryParam(uri.getRawQuery(), "id");
                if (idVal != null && DRIVE_ID_RE.matcher(idVal).matches()) {
                    return idVal;
                }
            }
            return null;
        } catch (Exception ex) {
            return null;
        }
    }

    public static String queryParam(String rawQuery, String key) {
        if (rawQuery == null || rawQuery.isEmpty()) {
            return null;
        }
        String[] pairs = rawQuery.split("&");
        for (String pair : pairs) {
            int eq = pair.indexOf('=');
            String k = eq >= 0 ? pair.substring(0, eq) : pair;
            String v = eq >= 0 ? pair.substring(eq + 1) : "";
            try {
                k = URLDecoder.decode(k, "UTF-8");
                v = URLDecoder.decode(v, "UTF-8");
            } catch (Exception ignored) {
                // fallback raw
            }
            if (key.equals(k)) {
                return v;
            }
        }
        return null;
    }

    public static String makeYoutubeSourceId(String ytId) {
        if (ytId == null || !YOUTUBE_ID_RE.matcher(ytId).matches()) {
            throw new IllegalArgumentException("Invalid YouTube video ID: " + ytId);
        }
        return "yt_" + ytId;
    }

    public static String makeDriveSourceId(String fileId) {
        if (fileId == null || !DRIVE_ID_RE.matcher(fileId).matches()) {
            throw new IllegalArgumentException("Invalid Google Drive file ID: " + fileId);
        }
        return "gdrive_" + fileId;
    }

    public static String canonicalYoutubeUrl(String ytId, Integer seconds) {
        if (ytId == null || !YOUTUBE_ID_RE.matcher(ytId).matches()) {
            throw new IllegalArgumentException("Invalid YouTube video ID: " + ytId);
        }
        String base = "https://www.youtube.com/watch?v=" + ytId;
        if (seconds != null && seconds.intValue() >= 0) {
            return base + "&t=" + seconds.intValue() + "s";
        }
        return base;
    }

    public static String formatDriveTParam(int seconds) {
        int clamped = Math.max(0, seconds);
        int hours = clamped / 3600;
        int rem = clamped % 3600;
        int mins = rem / 60;
        int secs = rem % 60;
        if (hours > 0) {
            return hours + "h" + mins + "m" + secs + "s";
        }
        if (mins > 0) {
            return mins + "m" + secs + "s";
        }
        return secs + "s";
    }

    public static String canonicalDriveUrl(String fileId, Integer seconds) {
        if (fileId == null || !DRIVE_ID_RE.matcher(fileId).matches()) {
            throw new IllegalArgumentException("Invalid Google Drive file ID: " + fileId);
        }
        String base = "https://drive.google.com/file/d/" + fileId + "/view";
        if (seconds != null && seconds.intValue() >= 0) {
            return base + "?t=" + formatDriveTParam(seconds.intValue());
        }
        return base;
    }

    public static List<ClozeNode> parseClozeAst(String text, boolean requireCloze) {
        List<ClozeNode> nodes = new ArrayList<>();
        int pos = 0;
        int spanCount = 0;
        int n = text.length();

        while (pos < n) {
            int openIdx = text.indexOf("{{", pos);
            int closeOrphan = text.indexOf("}}", pos);

            if (closeOrphan != -1 && (openIdx == -1 || closeOrphan < openIdx)) {
                throw new ClozeParseException("Unmatched closing braces '}}' in cloze text");
            }

            if (openIdx == -1) {
                String tail = text.substring(pos);
                if (!tail.isEmpty()) {
                    nodes.add(new TextRun(tail));
                }
                break;
            }

            if (openIdx > pos) {
                nodes.add(new TextRun(text.substring(pos, openIdx)));
            }

            int innerStart = openIdx + 2;
            int closeIdx = text.indexOf("}}", innerStart);
            if (closeIdx == -1) {
                throw new ClozeParseException("Unclosed '{{' in cloze text");
            }

            int nestedIdx = text.indexOf("{{", innerStart);
            if (nestedIdx != -1 && nestedIdx < closeIdx) {
                throw new ClozeParseException("Nested '{{' inside cloze span is forbidden");
            }

            String inner = text.substring(innerStart, closeIdx);
            List<String> parts = splitLiteral(inner, "::");
            if (parts.size() < 2 || parts.size() > 3) {
                throw new ClozeParseException(
                        "Cloze span must contain 2 or 3 '::' segments, got " + parts.size()
                );
            }

            Matcher idxMatch = CLOZE_INDEX_RE.matcher(parts.get(0).trim());
            if (!idxMatch.matches()) {
                throw new ClozeParseException("Invalid cloze index: " + parts.get(0));
            }
            int clozeNum = Integer.parseInt(idxMatch.group(1));
            if (clozeNum < 1) {
                throw new ClozeParseException("Cloze index must be >= 1, got " + clozeNum);
            }

            String answer = parts.get(1);
            if (answer.trim().isEmpty()) {
                throw new ClozeParseException("Cloze answer cannot be empty");
            }
            String hint = parts.size() == 3 ? parts.get(2) : "";

            nodes.add(new ClozeSpan(clozeNum, answer, hint));
            spanCount++;
            pos = closeIdx + 2;
        }

        if (requireCloze && spanCount == 0) {
            throw new ClozeParseException("Cloze item contains no '{{N::answer}}' blanks");
        }
        return nodes;
    }

    private static List<String> splitLiteral(String s, String delim) {
        List<String> out = new ArrayList<>();
        int start = 0;
        int dlen = delim.length();
        while (true) {
            int idx = s.indexOf(delim, start);
            if (idx == -1) {
                out.add(s.substring(start));
                return out;
            }
            out.add(s.substring(start, idx));
            start = idx + dlen;
        }
    }

    public static String normalizeAnchorText(String raw) {
        if (raw == null) {
            return "";
        }
        String collapsed = MULTI_WS_RE.matcher(raw.trim().toLowerCase(Locale.US)).replaceAll(" ");
        int start = 0;
        int end = collapsed.length();
        while (start < end && EDGE_PUNCT.indexOf(collapsed.charAt(start)) >= 0) {
            start++;
        }
        while (end > start && EDGE_PUNCT.indexOf(collapsed.charAt(end - 1)) >= 0) {
            end--;
        }
        return collapsed.substring(start, end);
    }

    public static String canonicalClozeAnchor(String text) {
        try {
            List<ClozeNode> nodes = parseClozeAst(text, true);
            StringBuilder buf = new StringBuilder();
            for (ClozeNode node : nodes) {
                if (node instanceof TextRun) {
                    buf.append(((TextRun) node).text);
                } else {
                    ClozeSpan span = (ClozeSpan) node;
                    buf.append(" __cloze_").append(normalizeAnchorText(span.answer)).append("__ ");
                }
            }
            return normalizeAnchorText(buf.toString());
        } catch (ClozeParseException ex) {
            return normalizeAnchorText(text);
        }
    }

    public static String computeItemGuid(
            String sourceId, String itemKind, String anchorKey, int occurrence
    ) {
        validateSourceId(sourceId);
        String suffix = occurrence <= 1 ? "" : "#" + occurrence;
        String payload = sourceId + "|" + itemKind + "|" + anchorKey + suffix;
        return sha256Hex(payload).substring(0, 16);
    }

    public static String sha256Hex(String input) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(input.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(digest.length * 2);
            for (byte b : digest) {
                int v = b & 0xFF;
                if (v < 0x10) {
                    sb.append('0');
                }
                sb.append(Integer.toHexString(v));
            }
            return sb.toString();
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }

    public static LectureGuidIndex assignLectureGuids(Models.StudyPack pack) {
        validateSourceId(pack.sourceId);
        LectureGuidIndex index = new LectureGuidIndex();
        Map<String, Integer> counts = new HashMap<>();

        for (int i = 0; i < pack.clozeItems.size(); i++) {
            String anchor = canonicalClozeAnchor(pack.clozeItems.get(i).clozeText);
            ItemIdentity ident = registerIdentity(pack.sourceId, "cloze", anchor, i, counts, index);
            index.cloze.add(ident);
        }
        for (int i = 0; i < pack.vignetteQas.size(); i++) {
            Models.VignetteQA v = pack.vignetteQas.get(i);
            String anchor = normalizeAnchorText(v.stem) + " || " + normalizeAnchorText(v.question);
            ItemIdentity ident = registerIdentity(pack.sourceId, "vignette", anchor, i, counts, index);
            index.vignette.add(ident);
        }
        for (int i = 0; i < pack.orderedProtocols.size(); i++) {
            Models.OrderedProtocol p = pack.orderedProtocols.get(i);
            String anchor = normalizeAnchorText(p.title) + " || " + normalizeAnchorText(p.triggerContext);
            ItemIdentity ident = registerIdentity(pack.sourceId, "protocol", anchor, i, counts, index);
            index.protocol.add(ident);
        }
        for (int i = 0; i < pack.localizationChains.size(); i++) {
            Models.LocalizationChain l = pack.localizationChains.get(i);
            String anchor =
                    normalizeAnchorText(l.syndromeOrPresentation)
                            + " || "
                            + normalizeAnchorText(l.neuraxisLevel);
            ItemIdentity ident = registerIdentity(pack.sourceId, "localization", anchor, i, counts, index);
            index.localization.add(ident);
        }
        for (int i = 0; i < pack.comparisonTable.size(); i++) {
            Models.ComparisonRow r = pack.comparisonTable.get(i);
            String anchor = normalizeAnchorText(r.tableGroup) + " || " + normalizeAnchorText(r.entity);
            ItemIdentity ident = registerIdentity(pack.sourceId, "comparison", anchor, i, counts, index);
            index.comparison.add(ident);
        }
        return index;
    }

    private static ItemIdentity registerIdentity(
            String sourceId,
            String kind,
            String anchor,
            int itemIdx,
            Map<String, Integer> counts,
            LectureGuidIndex index
    ) {
        String key = kind + "|" + anchor;
        Integer prev = counts.get(key);
        int occ = prev == null ? 1 : prev.intValue() + 1;
        counts.put(key, Integer.valueOf(occ));
        String guid = computeItemGuid(sourceId, kind, anchor, occ);
        ItemIdentity ident = new ItemIdentity(guid, kind, anchor, itemIdx);
        index.byGuid.put(guid, ident);
        return ident;
    }

    public static int parseTimestampSeconds(String ts) {
        if (ts == null) {
            throw new IllegalArgumentException("Empty timestamp string");
        }
        String clean = ts.trim();
        if (clean.isEmpty()) {
            throw new IllegalArgumentException("Empty timestamp string");
        }
        String[] parts = clean.split(":", -1);
        if (parts.length == 2) {
            if (!isDigits(parts[0]) || !isDigits(parts[1])) {
                throw new IllegalArgumentException("Invalid MM:SS timestamp: " + ts);
            }
            int mins = Integer.parseInt(parts[0]);
            int secs = Integer.parseInt(parts[1]);
            if (secs > 59) {
                throw new IllegalArgumentException("Seconds out of range 00-59: " + ts);
            }
            return mins * 60 + secs;
        }
        if (parts.length == 3) {
            if (!isDigits(parts[0]) || !isDigits(parts[1]) || !isDigits(parts[2])) {
                throw new IllegalArgumentException("Invalid HH:MM:SS timestamp: " + ts);
            }
            int hours = Integer.parseInt(parts[0]);
            int mins = Integer.parseInt(parts[1]);
            int secs = Integer.parseInt(parts[2]);
            if (mins > 59 || secs > 59) {
                throw new IllegalArgumentException("Minutes/seconds out of range 00-59: " + ts);
            }
            return hours * 3600 + mins * 60 + secs;
        }
        throw new IllegalArgumentException("Unsupported timestamp format: " + ts);
    }

    private static boolean isDigits(String s) {
        if (s.isEmpty()) {
            return false;
        }
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c < '0' || c > '9') {
                return false;
            }
        }
        return true;
    }

    public static String formatTimestampMmss(int seconds) {
        int clamped = Math.max(0, seconds);
        int mins = clamped / 60;
        int secs = clamped % 60;
        return String.format(Locale.US, "%02d:%02d", mins, secs);
    }

    public static String formatTimestampHms(int seconds) {
        int clamped = Math.max(0, seconds);
        int hours = clamped / 3600;
        int rem = clamped % 3600;
        int mins = rem / 60;
        int secs = rem % 60;
        if (hours > 0) {
            return String.format(Locale.US, "%02d:%02d:%02d", hours, mins, secs);
        }
        return String.format(Locale.US, "%02d:%02d", mins, secs);
    }

    public static String formatTimestampFullHms(int seconds) {
        int clamped = Math.max(0, seconds);
        int hours = clamped / 3600;
        int rem = clamped % 3600;
        int mins = rem / 60;
        int secs = rem % 60;
        return String.format(Locale.US, "%02d:%02d:%02d", hours, mins, secs);
    }

    public static List<String> sanitizeItemTags(List<String> tags) {
        List<String> cleaned = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        if (tags == null) {
            return cleaned;
        }
        for (String raw : tags) {
            if (raw == null) {
                continue;
            }
            String token = raw.trim();
            if (token.isEmpty()) {
                continue;
            }
            String lower = token.toLowerCase(Locale.US);
            if (lower.startsWith("lectura_guid::")
                    || "needs_review".equals(lower)
                    || lower.startsWith("needs_review::")) {
                continue;
            }
            String normalized = MULTI_WS_RE.matcher(token).replaceAll("_");
            if (seen.add(normalized)) {
                cleaned.add(normalized);
            }
        }
        return cleaned;
    }

    public static String slugifyWindows(String raw, int maxLen, String fallback) {
        String s = raw == null ? "" : NON_SLUG_CHARS_RE.matcher(raw.trim().toLowerCase(Locale.US)).replaceAll("_");
        while (!s.isEmpty() && (s.charAt(0) == '_' || s.charAt(0) == '.' || s.charAt(0) == ' ')) {
            s = s.substring(1);
        }
        while (!s.isEmpty()) {
            char last = s.charAt(s.length() - 1);
            if (last == '_' || last == '.' || last == ' ') {
                s = s.substring(0, s.length() - 1);
            } else {
                break;
            }
        }
        if (s.isEmpty()) {
            s = fallback;
        }
        if (s.length() > maxLen) {
            s = s.substring(0, maxLen);
            while (!s.isEmpty() && (s.charAt(s.length() - 1) == '_' || s.charAt(s.length() - 1) == '.')) {
                s = s.substring(0, s.length() - 1);
            }
        }
        if (s.isEmpty()) {
            s = fallback;
        }
        if (RESERVED_WINDOWS_NAMES.contains(s.toUpperCase(Locale.US))) {
            s = "n_" + s;
        }
        return s;
    }
}
