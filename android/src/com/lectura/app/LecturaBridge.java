package com.lectura.app;

import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

import com.lectura.core.Identity;
import com.lectura.core.MiniJson;
import com.lectura.core.Models;
import com.lectura.core.WorkspaceEngine;

import java.io.File;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** WebView @JavascriptInterface exposing Lectura WorkspaceEngine and Android OS integrations. */
public final class LecturaBridge {
    private final MainActivity activity;
    private final WorkspaceEngine engine;

    public LecturaBridge(MainActivity activity, WorkspaceEngine engine) {
        this.activity = activity;
        this.engine = engine;
    }

    @JavascriptInterface
    public String getState() {
        try {
            return engine.getStateSnapshotJson();
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String getSafStatus() {
        Map<String, Object> out = new LinkedHashMap<>();
        String desc = SafSyncHelper.describeTreeUri(activity);
        out.put("linked", Boolean.valueOf(!desc.isEmpty()));
        out.put("folderLabel", desc);
        return MiniJson.stringify(out, false);
    }

    @JavascriptInterface
    public String ingestText(String text, String topicTag, String driveKindHint) {
        try {
            Map<String, Object> res = engine.ingestText(text, topicTag, driveKindHint);
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String setSourceKind(String sourceId, String sourceKind) {
        try {
            boolean updated = engine.setSourceKind(sourceId, sourceKind);
            if (!updated) {
                return errJson("Lecture not found: " + sourceId);
            }
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("sourceId", sourceId);
            res.put("sourceKind", sourceKind);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String importPack(
            String rawText,
            String expectedSourceId,
            String engineTag,
            boolean mergeExisting,
            String timestampShift
    ) {
        try {
            int offsetSec = 0;
            String cleanShift = timestampShift == null ? "" : timestampShift.trim();
            if (cleanShift.startsWith("+")) {
                cleanShift = cleanShift.substring(1).trim();
            }
            if (!cleanShift.isEmpty() && !"0".equals(cleanShift)) {
                offsetSec = Identity.parseTimestampSeconds(cleanShift);
            }
            Map<String, Object> res = engine.importPack(
                    rawText, expectedSourceId, engineTag, mergeExisting, offsetSec);
            res.put("ok", res.get("success"));
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String importTranscript(String sourceId, String markdown, boolean append) {
        try {
            engine.importTranscript(sourceId, markdown, append);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("sourceId", sourceId);
            res.put("appended", Boolean.valueOf(append));
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String approveItem(String guid, String decision, String overrideText, String overrideExtra) {
        try {
            Models.ApprovalRecord rec = engine.applyApproval(guid, decision, overrideText, overrideExtra);
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("ok", Boolean.TRUE);
            out.put("record", rec.toMap());
            return MiniJson.stringify(out, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String exportAll(String optionsJson) {
        try {
            Models.ExportOptions opts = new Models.ExportOptions();
            if (optionsJson != null && !optionsJson.trim().isEmpty()) {
                Map<String, Object> om = MiniJson.parseObject(optionsJson);
                opts.topicFilter = MiniJson.asString(om.get("topicFilter"), "");
                opts.includeProtocolCards = MiniJson.asBool(om.get("includeProtocolCards"), true);
                opts.includeLocalizationCards = MiniJson.asBool(om.get("includeLocalizationCards"), false);
                opts.remnoteUseEcd = MiniJson.asBool(om.get("remnoteUseEcd"), true);
                opts.remnotePerLecture = MiniJson.asBool(om.get("remnotePerLecture"), false);
                opts.notebooklmIncludeQa = MiniJson.asBool(om.get("notebooklmIncludeQa"), false);
                opts.notebooklmIncludeTranscripts = MiniJson.asBool(om.get("notebooklmIncludeTranscripts"), false);
            }
            Map<String, Object> res = engine.exportAll(opts);
            int safSynced = SafSyncHelper.exportToSaf(activity, engine, false);
            res.put("safMirrored", Integer.valueOf(safSynced));
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String syncSafFolder() {
        try {
            Map<String, Object> res = SafSyncHelper.syncFromSaf(activity, engine);
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String exportStudioKitToSaf() {
        try {
            if (SafSyncHelper.getSavedTreeUri(activity) == null) {
                return errJson("Choose a sync folder first.");
            }
            int mirrored = SafSyncHelper.exportToSaf(activity, engine, true);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("mirrored", Integer.valueOf(mirrored));
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String buildCustomPrompt(String optionsJson) {
        try {
            Map<String, Object> om = (optionsJson != null && !optionsJson.trim().isEmpty())
                    ? MiniJson.parseObject(optionsJson) : new LinkedHashMap<String, Object>();
            String sid = MiniJson.asString(om.get("sourceId"), "");
            String mode = MiniJson.asString(om.get("mode"), "audio_only");
            String startTs = MiniJson.asString(om.get("startTs"), "");
            String endTs = MiniJson.asString(om.get("endTs"), "");
            boolean clipStartsAtZero = MiniJson.asBool(om.get("clipStartsAtZero"), false);
            String slidePdfHint = MiniJson.asString(om.get("slidePdfHint"), "");
            String focusNote = MiniJson.asString(om.get("focusNote"), "");
            Map<String, Object> res = engine.buildCustomPrompt(
                    sid, mode, startTs, endTs, clipStartsAtZero, slidePdfHint, focusNote);
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String getRepairPrompt(String sourceId) {
        try {
            String prompt = engine.readRepairPrompt(sourceId);
            if (prompt.isEmpty()) {
                return errJson("No saved repair prompt found for " + sourceId);
            }
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("prompt", prompt);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String buildSynthPrompt(String topic) {
        try {
            String prompt = engine.buildSynthPrompt(topic);
            boolean hasLectures = engine.countValidatedForTopic(topic) > 0;
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("hasLectures", Boolean.valueOf(hasLectures));
            res.put("prompt", prompt);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String saveMasterSynthesis(String topic, String markdown) {
        try {
            engine.saveMasterSynthesis(topic, markdown);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String deleteEntry(String sourceId) {
        try {
            engine.deleteEntry(sourceId);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String readClipboard() {
        try {
            final AtomicReference<String> holder = new AtomicReference<>("");
            final CountDownLatch latch = new CountDownLatch(1);
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        ClipboardManager cm = (ClipboardManager) activity.getSystemService(Context.CLIPBOARD_SERVICE);
                        if (cm != null && cm.hasPrimaryClip() && cm.getPrimaryClip() != null
                                && cm.getPrimaryClip().getItemCount() > 0) {
                            CharSequence cs = cm.getPrimaryClip().getItemAt(0).coerceToText(activity);
                            holder.set(cs == null ? "" : cs.toString());
                        }
                    } finally {
                        latch.countDown();
                    }
                }
            });
            latch.await(1500, TimeUnit.MILLISECONDS);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("text", holder.get());
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String writeClipboard(final String text) {
        try {
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    ClipboardManager cm = (ClipboardManager) activity.getSystemService(Context.CLIPBOARD_SERVICE);
                    if (cm != null) {
                        cm.setPrimaryClip(ClipData.newPlainText("Lectura", text == null ? "" : text));
                    }
                }
            });
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public void pickFile(final String mode) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                activity.launchFilePicker(mode);
            }
        });
    }

    @JavascriptInterface
    public void pickSyncFolder() {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                activity.launchFolderPicker();
            }
        });
    }

    @JavascriptInterface
    public String shareFile(final String relativePath, final String mimeType) {
        try {
            String clean = relativePath == null ? "" : relativePath.trim();
            while (clean.startsWith("/")) {
                clean = clean.substring(1);
            }
            if (clean.isEmpty() || clean.contains("..")) {
                return errJson("Invalid file path.");
            }
            File target = new File(engine.rootDir, clean).getCanonicalFile();
            String tp = target.getCanonicalPath();
            String outPrefix = engine.outDir.getCanonicalPath() + File.separator;
            String kitPrefix = engine.studioKitDir.getCanonicalPath() + File.separator;
            if (!tp.startsWith(outPrefix) && !tp.startsWith(kitPrefix)) {
                return errJson("Access denied outside export and studio_kit folders.");
            }
            if (!target.isFile()) {
                return errJson(clean.startsWith("out/")
                        ? "File not generated yet. Run Export All first."
                        : "File not found: " + clean);
            }
            final String cleanRel = clean;
            final String fileName = target.getName();
            final String mime = (mimeType == null || mimeType.isEmpty())
                    ? SafSyncHelper.mimeForName(cleanRel) : mimeType;
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    Uri uri = LecturaFileProvider.uriForRelativePath(cleanRel);
                    Intent share = new Intent(Intent.ACTION_SEND);
                    share.setType(mime);
                    share.putExtra(Intent.EXTRA_STREAM, uri);
                    share.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    try {
                        activity.startActivity(Intent.createChooser(share, "Share " + fileName));
                    } catch (ActivityNotFoundException | SecurityException ex) {
                        Toast.makeText(activity, "No app available to share " + fileName, Toast.LENGTH_SHORT).show();
                    }
                }
            });
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String openExternalUrl(final String url) {
        if (url == null || (!url.startsWith("https://") && !url.startsWith("http://"))) {
            return errJson("Invalid URL");
        }
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    Intent view = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
                    activity.startActivity(view);
                } catch (ActivityNotFoundException ex) {
                    Toast.makeText(activity, "No browser app installed to open URL", Toast.LENGTH_SHORT).show();
                }
            }
        });
        Map<String, Object> res = new LinkedHashMap<>();
        res.put("ok", Boolean.TRUE);
        return MiniJson.stringify(res, false);
    }

    private static String errJson(String msg) {
        Map<String, Object> err = new LinkedHashMap<>();
        err.put("ok", Boolean.FALSE);
        err.put("error", msg == null ? "Unknown error" : msg);
        return MiniJson.stringify(err, false);
    }
}
