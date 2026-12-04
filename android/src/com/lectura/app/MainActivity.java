package com.lectura.app;

import android.app.Activity;
import android.content.Intent;
import android.content.res.AssetManager;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import com.lectura.core.MiniJson;
import com.lectura.core.WorkspaceEngine;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;

/** Single-activity offline shell hosting Lectura Material UI WebView, Share Sheet, and pickers. */
public final class MainActivity extends Activity {
    private static final int REQ_PICK_FILE = 1001;
    private static final int REQ_PICK_FOLDER = 1002;

    private WorkspaceEngine engine;
    private WebView webView;
    private String pendingPickMode = "import_pack";
    private boolean pageLoaded = false;
    private String pendingShareNotification = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        engine = new WorkspaceEngine(getFilesDir());
        unpackStudioKitAssets();

        webView = new WebView(this);
        setContentView(webView);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);

        webView.addJavascriptInterface(new LecturaBridge(this, engine), "AndroidBridge");
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request == null ? null : request.getUrl();
                if (uri != null && ("http".equalsIgnoreCase(uri.getScheme())
                        || "https".equalsIgnoreCase(uri.getScheme()))) {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                    return true;
                }
                return false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                pageLoaded = true;
                if (!pendingShareNotification.isEmpty()) {
                    dispatchEvent("onLecturaShareReceived", pendingShareNotification);
                    pendingShareNotification = "";
                }
            }
        });

        String html = readAssetUtf8("ui/index.html");
        webView.loadDataWithBaseURL("https://lectura.local/", html, "text/html", "UTF-8", null);
        handleShareIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleShareIntent(intent);
    }

    private void handleShareIntent(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) {
            return;
        }
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (text == null || text.trim().isEmpty()) {
            return;
        }
        try {
            Map<String, Object> res = engine.ingestText(text, "");
            String payload = MiniJson.stringify(res, false);
            if (pageLoaded) {
                dispatchEvent("onLecturaShareReceived", payload);
            } else {
                pendingShareNotification = payload;
            }
        } catch (IOException ignored) {
            // ignore cleanly
        }
    }

    public void launchFilePicker(String mode) {
        pendingPickMode = (mode == null || mode.isEmpty()) ? "import_pack" : mode;
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        i.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/json", "text/plain", "text/markdown", "text/csv", "*/*"});
        startActivityForResult(i, REQ_PICK_FILE);
    }

    public void launchFolderPicker() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(i, REQ_PICK_FOLDER);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (resultCode != RESULT_OK || data == null) {
            return;
        }
        Uri uri = data.getData();
        if (uri == null) {
            return;
        }

        if (requestCode == REQ_PICK_FOLDER) {
            final int flags = Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION;
            try {
                getContentResolver().takePersistableUriPermission(uri, flags);
            } catch (SecurityException ignored) {
                // ignore if provider refuses persistable flag
            }
            SafSyncHelper.saveTreeUri(this, uri);
            Map<String, Object> info = new LinkedHashMap<>();
            info.put("linked", Boolean.TRUE);
            info.put("folderLabel", SafSyncHelper.describeTreeUri(this));
            dispatchEvent("onLecturaFolderLinked", MiniJson.stringify(info, false));
            return;
        }

        if (requestCode == REQ_PICK_FILE) {
            try {
                String content = readUriUtf8(uri);
                Map<String, Object> payload = new LinkedHashMap<>();
                payload.put("mode", pendingPickMode);
                payload.put("content", content);
                dispatchEvent("onLecturaFilePicked", MiniJson.stringify(payload, false));
            } catch (IOException ignored) {
                // ignore cleanly
            }
        }
    }

    private void dispatchEvent(final String fnName, final String jsonPayload) {
        final String js = "window." + fnName + " && window." + fnName + "(" + quoteJsArg(jsonPayload) + ");";
        webView.post(new Runnable() {
            @Override
            public void run() {
                webView.evaluateJavascript(js, null);
            }
        });
    }

    private static String quoteJsArg(String rawJsonString) {
        return MiniJson.stringify(rawJsonString, false);
    }

    private String readUriUtf8(Uri uri) throws IOException {
        try (InputStream in = getContentResolver().openInputStream(uri);
                ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            if (in == null) return "";
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private String readAssetUtf8(String assetPath) {
        try (InputStream in = getAssets().open(assetPath);
                ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } catch (IOException ex) {
            return "<!DOCTYPE html><html><body><h2>Error loading UI: " + ex.getMessage() + "</h2></body></html>";
        }
    }

    private void unpackStudioKitAssets() {
        AssetManager am = getAssets();
        try {
            String[] files = am.list("studio_kit");
            if (files == null) return;
            File targetDir = new File(getFilesDir(), "studio_kit");
            targetDir.mkdirs();
            for (String fname : files) {
                File dest = new File(targetDir, fname);
                try (InputStream in = am.open("studio_kit/" + fname);
                        FileOutputStream out = new FileOutputStream(dest)) {
                    byte[] buf = new byte[8192];
                    int n;
                    while ((n = in.read(buf)) >= 0) {
                        if (n > 0) out.write(buf, 0, n);
                    }
                }
            }
        } catch (IOException ignored) {
            // ignore cleanly
        }
    }
}
