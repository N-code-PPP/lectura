package com.lectura.app;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.Locale;

/** Read-only scoped FileProvider exposing files strictly inside filesDir/out or filesDir/studio_kit. */
public final class LecturaFileProvider extends ContentProvider {
    public static final String AUTHORITY = "com.lectura.app.files";

    public static Uri uriForRelativePath(String relativePath) {
        String clean = relativePath == null ? "" : relativePath;
        while (clean.startsWith("/")) {
            clean = clean.substring(1);
        }
        return new Uri.Builder()
                .scheme("content")
                .authority(AUTHORITY)
                .appendEncodedPath(Uri.encode(clean, "/"))
                .build();
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    private File resolveScopedFile(Uri uri) throws FileNotFoundException {
        Context ctx = getContext();
        if (ctx == null || uri == null) {
            throw new FileNotFoundException("Missing provider context or URI");
        }
        String rel = uri.getPath();
        if (rel == null) {
            throw new FileNotFoundException("Empty URI path");
        }
        while (rel.startsWith("/")) {
            rel = rel.substring(1);
        }
        if (rel.isEmpty() || rel.contains("..")) {
            throw new FileNotFoundException("Invalid file path: " + rel);
        }
        File root = ctx.getFilesDir();
        try {
            File target = new File(root, rel).getCanonicalFile();
            String outPrefix = new File(root, "out").getCanonicalPath() + File.separator;
            String kitPrefix = new File(root, "studio_kit").getCanonicalPath() + File.separator;
            String tp = target.getCanonicalPath();
            if (!tp.startsWith(outPrefix) && !tp.startsWith(kitPrefix)) {
                throw new FileNotFoundException("Access denied outside scoped export directories");
            }
            if (!target.isFile()) {
                throw new FileNotFoundException("File not found: " + rel);
            }
            return target;
        } catch (IOException ex) {
            throw new FileNotFoundException(ex.getMessage());
        }
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (mode != null && (mode.contains("w") || mode.contains("t") || mode.contains("a"))) {
            throw new SecurityException("Read-only FileProvider rejects write mode: " + mode);
        }
        File target = resolveScopedFile(uri);
        return ParcelFileDescriptor.open(target, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public String getType(Uri uri) {
        String path = uri == null || uri.getPath() == null ? "" : uri.getPath().toLowerCase(Locale.US);
        if (path.endsWith(".csv")) return "text/csv";
        if (path.endsWith(".md")) return "text/markdown";
        if (path.endsWith(".html")) return "text/html";
        if (path.endsWith(".json")) return "application/json";
        if (path.endsWith(".zip")) return "application/zip";
        if (path.endsWith(".txt") || path.endsWith(".gs")) return "text/plain";
        return "application/octet-stream";
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        try {
            File f = resolveScopedFile(uri);
            String[] cols = projection != null ? projection
                    : new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
            MatrixCursor cursor = new MatrixCursor(cols, 1);
            Object[] row = new Object[cols.length];
            for (int i = 0; i < cols.length; i++) {
                if (OpenableColumns.DISPLAY_NAME.equals(cols[i])) {
                    row[i] = f.getName();
                } else if (OpenableColumns.SIZE.equals(cols[i])) {
                    row[i] = Long.valueOf(f.length());
                }
            }
            cursor.addRow(row);
            return cursor;
        } catch (FileNotFoundException ex) {
            return new MatrixCursor(new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE}, 0);
        }
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("Read-only");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("Read-only");
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("Read-only");
    }
}
