package com.lectura.app;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.webkit.JavascriptInterface;

import com.lectura.core.MiniJson;
import com.lectura.core.Models;
import com.lectura.core.WorkspaceEngine;

import java.util.LinkedHashMap;
import java.util.Map;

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
    public String ingestText(String text, String topicTag) {
        try {
            Map<String, Object> res = engine.ingestText(text, topicTag);
            res.put("ok", Boolean.TRUE);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String importPack(String rawText, String expectedSourceId, String engineTag) {
        try {
            Map<String, Object> res = engine.importPack(rawText, expectedSourceId, engineTag);
            res.put("ok", res.get("success"));
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String importTranscript(String sourceId, String markdown) {
        try {
            engine.importTranscript(sourceId, markdown);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("sourceId", sourceId);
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
    public String buildPromptStub(String sourceId) {
        try {
            String stub = engine.buildNextPromptStub(sourceId);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("prompt", stub);
            return MiniJson.stringify(res, false);
        } catch (Exception ex) {
            return errJson(ex.getMessage());
        }
    }

    @JavascriptInterface
    public String buildSynthPrompt(String topic) {
        try {
            String prompt = engine.buildSynthPrompt(topic);
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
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
            final String[] holder = new String[]{""};
            final Object lock = new Object();
            activity.runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    synchronized (lock) {
                        try {
                            ClipboardManager cm = (ClipboardManager) activity.getSystemService(Context.CLIPBOARD_SERVICE);
                            if (cm != null && cm.hasPrimaryClip() && cm.getPrimaryClip() != null
                                    && cm.getPrimaryClip().getItemCount() > 0) {
                                CharSequence cs = cm.getPrimaryClip().getItemAt(0).coerceToText(activity);
                                holder[0] = cs == null ? "" : cs.toString();
                            }
                        } finally {
                            lock.notifyAll();
                        }
                    }
                }
            });
            synchronized (lock) {
                lock.wait(1500);
            }
            Map<String, Object> res = new LinkedHashMap<>();
            res.put("ok", Boolean.TRUE);
            res.put("text", holder[0]);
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
    public void shareFile(final String relativePath, final String mimeType) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                Uri uri = LecturaFileProvider.uriForRelativePath(relativePath);
                String mime = (mimeType == null || mimeType.isEmpty())
                        ? SafSyncHelper.mimeForName(relativePath) : mimeType;
                Intent share = new Intent(Intent.ACTION_SEND);
                share.setType(mime);
                share.putExtra(Intent.EXTRA_STREAM, uri);
                share.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                activity.startActivity(Intent.createChooser(share, "Share " + relativePath));
            }
        });
    }

    @JavascriptInterface
    public void openExternalUrl(final String url) {
        if (url == null || (!url.startsWith("https://") && !url.startsWith("http://"))) {
            return;
        }
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                Intent view = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
                activity.startActivity(view);
            }
        });
    }

    private static String errJson(String msg) {
        Map<String, Object> err = new LinkedHashMap<>();
        err.put("ok", Boolean.FALSE);
        err.put("error", msg == null ? "Unknown error" : msg);
        return MiniJson.stringify(err, false);
    }
}
