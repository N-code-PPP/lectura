package com.lectura.app;

import android.content.ContentResolver;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;

import com.lectura.core.Identity;
import com.lectura.core.MiniJson;
import com.lectura.core.WorkspaceEngine;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Zero-dependency Storage Access Framework (SAF) two-way sync helper for FolderSync/DriveSync/Obsidian. */
public final class SafSyncHelper {
    private static final String PREFS = "lectura_prefs";
    private static final String KEY_TREE_URI = "saf_tree_uri";
    private static final String DIR_MIME = DocumentsContract.Document.MIME_TYPE_DIR;

    private static final Pattern INBOX_SID_RE = Pattern.compile(
            "^((?:yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}?|local_[0-9a-f]{12}))(?:_pack)?\\."
    );
    private static final Pattern TRANSCRIPT_RE = Pattern.compile(
            "^((?:yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12}))_transcript\\.md$"
    );
    private static final Pattern AI_STUDIO_SID_RE = Pattern.compile(
            "\\b(yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12})\\b"
    );

    private SafSyncHelper() {}

    public static Uri getSavedTreeUri(Context ctx) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String raw = sp.getString(KEY_TREE_URI, "");
        if (raw == null || raw.isEmpty()) {
            return null;
        }
        return Uri.parse(raw);
    }

    public static void saveTreeUri(Context ctx, Uri uri) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        sp.edit().putString(KEY_TREE_URI, uri == null ? "" : uri.toString()).apply();
    }

    public static String describeTreeUri(Context ctx) {
        Uri uri = getSavedTreeUri(ctx);
        if (uri == null) return "";
        String docId = "";
        try {
            docId = DocumentsContract.getTreeDocumentId(uri);
        } catch (Exception ex) {
            docId = uri.getLastPathSegment();
        }
        return docId == null ? uri.toString() : docId;
    }

    private static final class DocItem {
        final String docId;
        final String name;
        final String mime;

        DocItem(String docId, String name, String mime) {
            this.docId = docId;
            this.name = name;
            this.mime = mime;
        }

        boolean isDir() {
            return DIR_MIME.equals(mime);
        }
    }

    private static List<DocItem> listChildren(ContentResolver resolver, Uri treeUri, String parentDocId) {
        List<DocItem> out = new ArrayList<>();
        Uri childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentDocId);
        String[] proj = new String[]{
                DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE
        };
        try (Cursor c = resolver.query(childrenUri, proj, null, null, null)) {
            if (c != null) {
                while (c.moveToNext()) {
                    String id = c.getString(0);
                    String name = c.getString(1);
                    String mime = c.getString(2);
                    if (id != null && name != null) {
                        out.add(new DocItem(id, name, mime == null ? "" : mime));
                    }
                }
            }
        } catch (Exception ignored) {
            // missing folder or revoked grant
        }
        return out;
    }

    private static DocItem findChild(ContentResolver resolver, Uri treeUri, String parentDocId, String exactName) {
        for (DocItem item : listChildren(resolver, treeUri, parentDocId)) {
            if (exactName.equals(item.name)) {
                return item;
            }
        }
        return null;
    }

    private static String ensureDir(ContentResolver resolver, Uri treeUri, String parentDocId, String dirName) throws Exception {
        DocItem existing = findChild(resolver, treeUri, parentDocId, dirName);
        if (existing != null && existing.isDir()) {
            return existing.docId;
        }
        Uri parentUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, parentDocId);
        Uri created = DocumentsContract.createDocument(resolver, parentUri, DIR_MIME, dirName);
        if (created == null) {
            throw new IOException("Unable to create folder in SAF: " + dirName);
        }
        return DocumentsContract.getDocumentId(created);
    }

    private static byte[] readDocBytes(ContentResolver resolver, Uri treeUri, String docId) throws IOException {
        Uri docUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, docId);
        try (InputStream in = resolver.openInputStream(docUri);
                ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            if (in == null) return new byte[0];
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) out.write(buf, 0, n);
            }
            return out.toByteArray();
        }
    }

    private static void writeDocBytes(
            ContentResolver resolver,
            Uri treeUri,
            String parentDocId,
            String filename,
            String mimeType,
            byte[] data
    ) throws Exception {
        DocItem existing = findChild(resolver, treeUri, parentDocId, filename);
        Uri targetUri;
        if (existing != null && !existing.isDir()) {
            targetUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, existing.docId);
        } else {
            Uri parentUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, parentDocId);
            targetUri = DocumentsContract.createDocument(resolver, parentUri, mimeType, filename);
            if (targetUri == null) {
                throw new IOException("Failed creating SAF document: " + filename);
            }
        }
        try (OutputStream out = openTruncatingStream(resolver, targetUri)) {
            out.write(data);
            out.flush();
        }
    }

    private static OutputStream openTruncatingStream(ContentResolver resolver, Uri uri) throws IOException {
        try {
            OutputStream os = resolver.openOutputStream(uri, "wt");
            if (os != null) return os;
        } catch (Exception ignored) {
            // fallback for strict providers
        }
        OutputStream os = resolver.openOutputStream(uri, "w");
        if (os == null) throw new IOException("Could not open SAF output stream");
        return os;
    }

    private static Map<String, String> loadSeenHashes(WorkspaceEngine engine) {
        File f = new File(engine.stateDir, "saf_seen.json");
        Map<String, String> seen = new LinkedHashMap<>();
        if (!f.isFile()) return seen;
        try {
            Map<String, Object> raw = MiniJson.parseObject(WorkspaceEngine.readUtf8(f));
            for (Map.Entry<String, Object> e : raw.entrySet()) {
                seen.put(e.getKey(), MiniJson.asString(e.getValue(), ""));
            }
        } catch (Exception ignored) {}
        return seen;
    }

    private static void saveSeenHashes(WorkspaceEngine engine, Map<String, String> seen) throws IOException {
        WorkspaceEngine.atomicWriteUtf8(
                new File(engine.stateDir, "saf_seen.json"),
                MiniJson.stringify(new LinkedHashMap<String, Object>(seen), true) + "\n"
        );
    }

    public static Map<String, Object> syncFromSaf(Context ctx, WorkspaceEngine engine) throws Exception {
        Uri treeUri = getSavedTreeUri(ctx);
        if (treeUri == null) {
            throw new IllegalStateException("No Android sync folder selected yet. Tap Choose Folder first.");
        }
        ContentResolver resolver = ctx.getContentResolver();
        String rootDocId = DocumentsContract.getTreeDocumentId(treeUri);

        int queueAdded = 0;
        int packsImported = 0;
        int transcriptsImported = 0;
        int approvalsFolded = 0;
        List<String> warnings = new ArrayList<>();
        Map<String, String> seen = loadSeenHashes(engine);

        // 1. queue.csv in root
        DocItem queueCsv = findChild(resolver, treeUri, rootDocId, "queue.csv");
        if (queueCsv != null && !queueCsv.isDir()) {
            String csvText = new String(readDocBytes(resolver, treeUri, queueCsv.docId), StandardCharsets.UTF_8);
            Map<String, Object> ing = engine.ingestText(csvText, "");
            List<?> added = MiniJson.asList(ing.get("added"));
            queueAdded += added == null ? 0 : added.size();
        }

        // 2. review/*_quarantine*.md (incl. *conflict* copies)
        DocItem reviewDir = findChild(resolver, treeUri, rootDocId, "review");
        if (reviewDir != null && reviewDir.isDir()) {
            for (DocItem item : listChildren(resolver, treeUri, reviewDir.docId)) {
                if (!item.isDir() && item.name.contains("_quarantine") && item.name.endsWith(".md")) {
                    String md = new String(readDocBytes(resolver, treeUri, item.docId), StandardCharsets.UTF_8);
                    approvalsFolded += engine.foldChecklistMarkdown(md);
                }
            }
        }

        // 3. inbox/*.txt, *.md, *.json
        DocItem inboxDir = findChild(resolver, treeUri, rootDocId, "inbox");
        if (inboxDir != null && inboxDir.isDir()) {
            for (DocItem item : listChildren(resolver, treeUri, inboxDir.docId)) {
                if (item.isDir() || item.name.startsWith(".")) continue;
                String lower = item.name.toLowerCase(Locale.US);
                if (lower.endsWith(".gdoc")) {
                    warnings.add("Found .gdoc shortcut in inbox/: " + item.name);
                    continue;
                }
                if (!lower.endsWith(".txt") && !lower.endsWith(".md") && !lower.endsWith(".json")) continue;

                String text = new String(readDocBytes(resolver, treeUri, item.docId), StandardCharsets.UTF_8);
                String hash = Identity.sha256Hex(text);
                if (hash.equals(seen.get("inbox:" + item.name))) continue;

                String expectedSid = "";
                Matcher m = INBOX_SID_RE.matcher(item.name);
                if (m.find()) expectedSid = m.group(1);

                Map<String, Object> imp = engine.importPack(text, expectedSid, "gemini_task");
                if (Boolean.TRUE.equals(imp.get("success"))) {
                    seen.put("inbox:" + item.name, hash);
                    packsImported++;
                } else {
                    warnings.add("Inbox pack failed (" + item.name + "): " + imp.get("error"));
                }
            }
        }

        // 4. [Lectura]* AI Studio files placed directly in selected folder (if user linked GoogleAIStudio/Lectura)
        for (DocItem item : listChildren(resolver, treeUri, rootDocId)) {
            if (item.isDir() || !item.name.startsWith("[Lectura]")) continue;
            String text = new String(readDocBytes(resolver, treeUri, item.docId), StandardCharsets.UTF_8);
            String hash = Identity.sha256Hex(text);
            if (hash.equals(seen.get("studio:" + item.name))) continue;

            String expectedSid = "";
            Matcher m = AI_STUDIO_SID_RE.matcher(item.name);
            if (m.find()) expectedSid = m.group(1);
            Map<String, Object> imp = engine.importPack(text, expectedSid, "ai_studio");
            if (Boolean.TRUE.equals(imp.get("success"))) {
                seen.put("studio:" + item.name, hash);
                packsImported++;
            } else {
                warnings.add("AI Studio chat failed (" + item.name + "): " + imp.get("error"));
            }
        }

        // 5. transcripts/*_transcript.md
        DocItem txDir = findChild(resolver, treeUri, rootDocId, "transcripts");
        if (txDir != null && txDir.isDir()) {
            for (DocItem item : listChildren(resolver, treeUri, txDir.docId)) {
                if (item.isDir()) continue;
                Matcher tm = TRANSCRIPT_RE.matcher(item.name);
                if (tm.matches()) {
                    String sid = tm.group(1);
                    String md = new String(readDocBytes(resolver, treeUri, item.docId), StandardCharsets.UTF_8);
                    String hash = Identity.sha256Hex(md);
                    if (hash.equals(seen.get("tx:" + item.name))) continue;
                    engine.importTranscript(sid, md);
                    seen.put("tx:" + item.name, hash);
                    transcriptsImported++;
                }
            }
        }

        saveSeenHashes(engine, seen);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("queueAdded", Integer.valueOf(queueAdded));
        out.put("packsImported", Integer.valueOf(packsImported));
        out.put("transcriptsImported", Integer.valueOf(transcriptsImported));
        out.put("approvalsFolded", Integer.valueOf(approvalsFolded));
        out.put("warnings", warnings);
        return out;
    }

    public static int exportToSaf(Context ctx, WorkspaceEngine engine, boolean includeStudioKit) throws Exception {
        Uri treeUri = getSavedTreeUri(ctx);
        if (treeUri == null) {
            return 0;
        }
        ContentResolver resolver = ctx.getContentResolver();
        String rootDocId = DocumentsContract.getTreeDocumentId(treeUri);
        int count = 0;

        File exportsDir = engine.outDir;
        String exportsRootId = ensureDir(resolver, treeUri, rootDocId, "exports");
        count += mirrorDirectory(resolver, treeUri, exportsRootId, exportsDir);

        File reviewLocal = new File(engine.outDir, "review");
        if (reviewLocal.isDirectory()) {
            String reviewSafId = ensureDir(resolver, treeUri, rootDocId, "review");
            count += mirrorDirectory(resolver, treeUri, reviewSafId, reviewLocal);
        }

        if (includeStudioKit && engine.studioKitDir.isDirectory()) {
            String kitSafId = ensureDir(resolver, treeUri, rootDocId, "studio_kit");
            count += mirrorDirectory(resolver, treeUri, kitSafId, engine.studioKitDir);
        }
        return count;
    }

    private static int mirrorDirectory(ContentResolver resolver, Uri treeUri, String safDirId, File localDir) throws Exception {
        File[] children = localDir.listFiles();
        if (children == null) return 0;
        int count = 0;
        for (File f : children) {
            if (f.getName().startsWith(".")) continue;
            if (f.isDirectory()) {
                String subId = ensureDir(resolver, treeUri, safDirId, f.getName());
                count += mirrorDirectory(resolver, treeUri, subId, f);
            } else if (f.isFile()) {
                byte[] data = readFileBytes(f);
                String mime = mimeForName(f.getName());
                writeDocBytes(resolver, treeUri, safDirId, f.getName(), mime, data);
                count++;
            }
        }
        return count;
    }

    private static byte[] readFileBytes(File f) throws IOException {
        try (FileInputStream in = new FileInputStream(f);
                ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) out.write(buf, 0, n);
            }
            return out.toByteArray();
        }
    }

    public static String mimeForName(String name) {
        String lower = name.toLowerCase(Locale.US);
        if (lower.endsWith(".csv")) return "text/csv";
        if (lower.endsWith(".md")) return "text/markdown";
        if (lower.endsWith(".html")) return "text/html";
        if (lower.endsWith(".json")) return "application/json";
        if (lower.endsWith(".zip")) return "application/zip";
        return "text/plain";
    }
}
