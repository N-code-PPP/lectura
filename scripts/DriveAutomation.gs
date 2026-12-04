/**
 * Lectura — Zero-API Google Drive Automation Bridge
 *
 * Features:
 * - Auto-normalizes manually pasted YouTube & Google Drive URLs in "Lectura Queue"
 * - Auto-queues new Drive videos (videos/<topic>/) AND Drive audio lectures (audio/<topic>/)
 *   using exact videoMediaMetadata.durationMillis when Advanced Drive API v3 is enabled
 * - Mirrors "Lectura Queue" -> My Drive/Lectura/queue.csv (hash-checked, update-in-place)
 * - Auto-converts native Google Docs in inbox/ -> UTF-8 .txt and transcripts/ -> _transcript.md
 *   moving originals to archive/converted_docs/ (outside inbox/) with zero self-collision
 * - Mirrors notebooklm/*.md -> updatable Google Docs in notebooklm_docs/ for 1-click NotebookLM refresh
 *
 * Install once at https://script.google.com:
 *   1. Paste this file into a new Apps Script project.
 *   2. (Recommended) Click Services (+) -> add "Drive API" (v3) for exact video duration & fast scans.
 *   3. Run setupWorkspace() once.
 *   4. Run installTriggers() once (runs every 5 minutes).
 */

const CONFIG = {
  ROOT_FOLDER_NAME: 'Lectura',
  QUEUE_SHEET_NAME: 'Lectura Queue',
  QUEUE_CSV_NAME: 'queue.csv',
  SUBFOLDERS: {
    VIDEOS: 'videos',
    AUDIO: 'audio',
    INBOX: 'inbox',
    ARCHIVE: 'archive',
    ARCHIVE_PROCESSED: 'processed', // inside archive/
    ARCHIVE_CONVERTED_DOCS: 'converted_docs', // inside archive/
    TRANSCRIPTS: 'transcripts',
    REVIEW: 'review',
    NOTEBOOKLM: 'notebooklm',
    NOTEBOOKLM_DOCS: 'notebooklm_docs',
  },
  MAX_MEDIA_BYTES: 2000000000, // 2 GB decimal Gemini upload ceiling
  AI_STUDIO_SIZE_HINT_BYTES: 500000000, // Fallback when video duration is unavailable
  TASK_MODE_MAX_VIDEO_SEC: 3480, // 58 min safe margin below Gemini App 60-min Drive video limit
  MAX_AUDIO_SEC: 10800, // 3-hour Gemini App Pro/Ultra & AI Studio audio ceiling
  MAX_VIDEO_SEC: 10800, // 3-hour AI Studio video ceiling
  BATCH_SIZE: 25,
  MAX_RUNTIME_MS: 270000, // 4.5-minute soft ceiling before Apps Script 6-min cutoff
  VIDEO_MIMES: new Set([
    'video/mp4',
    'video/x-m4v',
    'video/mpeg',
    'video/mov',
    'video/quicktime',
    'video/avi',
    'video/x-msvideo',
    'video/x-flv',
    'video/mpg',
    'video/webm',
    'video/wmv',
    'video/x-ms-wmv',
    'video/3gpp',
  ]),
  UNSUPPORTED_VIDEO_EXT_RE: /\.(mkv|ts|m2ts|vob|ogv)$/i,
  VIDEO_EXT_RE: /\.(mp4|m4v|mov|webm|mkv|avi|mpeg|mpg|wmv|3gp|flv)$/i,
  AUDIO_MIMES: new Set([
    'audio/mpeg',
    'audio/mp3',
    'audio/mp4',
    'audio/x-m4a',
    'audio/m4a',
    'audio/wav',
    'audio/x-wav',
    'audio/aac',
    'audio/ogg',
    'audio/flac',
    'audio/webm',
  ]),
  AUDIO_EXT_RE: /\.(mp3|m4a|wav|aac|ogg|flac|weba)$/i,
};

const PROP_KEYS = {
  QUEUE_CSV_SHA256: 'LECTURA_QUEUE_CSV_SHA256',
  NLM_HASHES: 'LECTURA_NLM_DOC_HASHES',
  FOLDER_PREFIX: 'LECTURA_FOLDER_',
  QUEUE_SHEET_ID: 'LECTURA_QUEUE_SHEET_ID',
};

const QUEUE_HEADERS = [
  'url',
  'source_kind',
  'source_id',
  'filename',
  'section_tag',
  'duration_sec',
  'status',
  'recommended_engine',
  'notes',
];

/** Run ONCE to create My Drive/Lectura/ folders and the Lectura Queue Sheet. */
function setupWorkspace() {
  const dirs = ensureWorkspaceFolders_();
  getOrCreateQueueSheet_(dirs.root);
  Logger.log('Lectura workspace initialized in My Drive/' + CONFIG.ROOT_FOLDER_NAME);
}

/** Run ONCE to enable hands-free 5-minute automation. */
function installTriggers() {
  const existing = ScriptApp.getProjectTriggers();
  for (const t of existing) {
    if (t.getHandlerFunction() === 'runScheduledSync') {
      ScriptApp.deleteTrigger(t);
    }
  }
  ScriptApp.newTrigger('runScheduledSync').timeBased().everyMinutes(5).create();
  Logger.log('Installed 5-minute trigger for runScheduledSync().');
}

/** Combined scheduled entry point guarded by ScriptLock and runtime budget. */
function runScheduledSync() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) {
    Logger.log('Skipped runScheduledSync(): another invocation holds ScriptLock.');
    return;
  }

  const startMs = Date.now();
  try {
    const dirs = ensureWorkspaceFolders_();
    const sheet = getOrCreateQueueSheet_(dirs.root);
    const existingIds = loadExistingSourceIds_(sheet);

    normalizeManualQueueRows_(sheet, existingIds, startMs);
    if (!isTimeBudgetExceeded_(startMs)) {
      syncDriveMediaToQueue_(dirs, sheet, existingIds, startMs);
    }
    if (!isTimeBudgetExceeded_(startMs)) {
      exportQueueCsvMirror_(dirs.root, sheet);
    }
    if (!isTimeBudgetExceeded_(startMs)) {
      convertInboxGoogleDocsToTxt_(dirs, startMs);
    }
    if (!isTimeBudgetExceeded_(startMs)) {
      convertTranscriptsGoogleDocsToMd_(dirs, startMs);
    }
    if (!isTimeBudgetExceeded_(startMs)) {
      syncNotebookLmDocs_(dirs, startMs);
    }
  } finally {
    lock.releaseLock();
  }
}

/** Manual convenience helper: convert inbox Google Docs immediately. */
function convertInboxGoogleDocsToTxt() {
  const dirs = ensureWorkspaceFolders_();
  return convertInboxGoogleDocsToTxt_(dirs, Date.now());
}

/** Manual convenience helper: convert transcript Google Docs immediately. */
function convertTranscriptsGoogleDocsToMd() {
  const dirs = ensureWorkspaceFolders_();
  return convertTranscriptsGoogleDocsToMd_(dirs, Date.now());
}

/** Manual convenience helper: mirror notebooklm/*.md to Google Docs immediately. */
function syncNotebookLmDocs() {
  const dirs = ensureWorkspaceFolders_();
  return syncNotebookLmDocs_(dirs, Date.now());
}

/**
 * Normalizes rows manually pasted into Lectura Queue (e.g. from Android Sheets)
 * where `url` is present and `source_id` is empty.
 */
function normalizeManualQueueRows_(sheet, existingIds, startMs) {
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return;

  const range = sheet.getRange(2, 1, lastRow - 1, QUEUE_HEADERS.length);
  const rows = range.getValues();
  let updatedCount = 0;

  for (let i = 0; i < rows.length; i++) {
    if (isTimeBudgetExceeded_(startMs)) break;

    const row = rows[i];
    const rawUrl = String(row[0] || '').replace(/^'/, '').trim();
    const existingSid = String(row[2] || '').replace(/^'/, '').trim();
    if (!rawUrl || existingSid) continue;

    const parsed = parseSourceUrl_(rawUrl);
    if (!parsed) {
      row[6] = String(row[6] || '').trim() || 'INVALID_URL';
      row[8] = sanitizeCell_('Could not parse YouTube or Google Drive URL.');
      sheet.getRange(i + 2, 1, 1, QUEUE_HEADERS.length).setValues([row]);
      continue;
    }

    let sourceKind = parsed.sourceKind;
    let sourceId = parsed.sourceId;
    let canonicalUrl = parsed.canonicalUrl;
    let filename = String(row[3] || '').trim();
    let durationSec = row[5];
    let status = String(row[6] || '').trim() || 'PENDING';
    let engine = String(row[7] || '').trim();
    const notes = [];
    const existingNote = String(row[8] || '').trim();
    if (existingNote) notes.push(existingNote);

    if (sourceKind === 'google_drive_video' && parsed.driveFileId) {
      const meta = fetchDriveMediaMeta_(parsed.driveFileId);
      if (meta) {
        if (meta.targetId && meta.targetId !== parsed.driveFileId) {
          sourceId = 'gdrive_' + meta.targetId;
          canonicalUrl = 'https://drive.google.com/file/d/' + meta.targetId + '/view';
        }
        if (!filename && meta.name) filename = meta.name;
        const mime = (meta.mimeType || '').toLowerCase();
        if (CONFIG.AUDIO_MIMES.has(mime) || (!mime.startsWith('video/') && CONFIG.AUDIO_EXT_RE.test(meta.name || ''))) {
          sourceKind = 'google_drive_audio';
        }
        if ((durationSec === '' || durationSec == null) && meta.durationMillis > 0) {
          durationSec = Math.round(meta.durationMillis / 1000);
        }
        if (!engine) {
          const routed = evaluateMediaRouting_(sourceKind, mime, meta.name || '', meta.sizeBytes, durationSec);
          status = routed.status;
          engine = routed.engine;
          if (routed.note) notes.push(routed.note);
        }
      }
    }

    if (!engine) {
      if (sourceKind === 'google_drive_video' && Number(durationSec) > CONFIG.TASK_MODE_MAX_VIDEO_SEC) {
        engine = 'ai_studio';
      } else {
        engine = 'gemini_task';
      }
    }

    if (existingIds.has(sourceId)) {
      status = 'DUPLICATE';
      notes.push('Duplicate of existing queue entry.');
    } else {
      existingIds.add(sourceId);
    }

    const sectionTag = normalizeTag_(row[4] || 'general_neurology');
    const updatedRow = [
      sanitizeCell_(canonicalUrl),
      sourceKind,
      sanitizeCell_(sourceId),
      sanitizeCell_(filename),
      sanitizeCell_(sectionTag),
      durationSec === undefined || durationSec === null ? '' : durationSec,
      status,
      engine,
      sanitizeCell_(notes.join(' ').trim()),
    ];
    sheet.getRange(i + 2, 1, 1, QUEUE_HEADERS.length).setValues([updatedRow]);
    updatedCount++;
  }

  if (updatedCount > 0) {
    Logger.log('Normalized ' + updatedCount + ' manually pasted Queue row(s).');
  }
}

/**
 * Scans My Drive/Lectura/videos/ and My Drive/Lectura/audio/ and queues new media files.
 * Preserves top-level subfolder name as section_tag even across deeper nesting.
 */
function syncDriveMediaToQueue_(dirs, sheet, existingIds, startMs) {
  const pendingRows = [];
  const totalQueued = { count: 0 };

  scanMediaSubtree_(dirs.videos, null, 'video', sheet, existingIds, pendingRows, totalQueued, startMs);
  if (!isTimeBudgetExceeded_(startMs)) {
    scanMediaSubtree_(dirs.audio, null, 'audio', sheet, existingIds, pendingRows, totalQueued, startMs);
  }

  flushBatch_(sheet, pendingRows);
  if (totalQueued.count > 0) {
    Logger.log('Queued ' + totalQueued.count + ' new Drive media file(s).');
  }
}

function scanMediaSubtree_(folder, topSectionTag, mediaFamily, sheet, existingIds, pendingRows, totalQueued, startMs) {
  if (isTimeBudgetExceeded_(startMs)) return;

  const entries = listFolderEntries_(folder.getId(), folder);
  const effectiveTag = topSectionTag || 'general_neurology';

  for (const item of entries.files) {
    if (isTimeBudgetExceeded_(startMs)) break;

    let fileId = item.id;
    let name = item.name || '';
    let mime = (item.mimeType || '').toLowerCase();
    let sizeBytes = Number(item.sizeBytes || 0);
    let durationMillis = Number(item.durationMillis || 0);

    // Resolve Drive shortcuts transparently
    if (mime === 'application/vnd.google-apps.shortcut') {
      const targetMeta = fetchDriveMediaMeta_(item.targetId || fileId, true);
      if (!targetMeta || targetMeta.trashed) continue;
      fileId = targetMeta.id;
      name = targetMeta.name || name;
      mime = (targetMeta.mimeType || '').toLowerCase();
      sizeBytes = Number(targetMeta.sizeBytes || 0);
      durationMillis = Number(targetMeta.durationMillis || 0);
    }

    const isAudio =
      mediaFamily === 'audio' ||
      CONFIG.AUDIO_MIMES.has(mime) ||
      (mime === 'application/octet-stream' && CONFIG.AUDIO_EXT_RE.test(name));
    const isVideo =
      !isAudio &&
      (mime.startsWith('video/') ||
        ((mime === 'application/octet-stream' || !mime) && CONFIG.VIDEO_EXT_RE.test(name)));

    if (mediaFamily === 'video' && !isVideo && !isAudio) continue;
    if (mediaFamily === 'audio' && !isAudio) continue;

    const sourceKind = isAudio ? 'google_drive_audio' : 'google_drive_video';
    const sourceId = 'gdrive_' + fileId;
    if (existingIds.has(sourceId)) continue;

    const durationSec = durationMillis > 0 ? Math.round(durationMillis / 1000) : '';
    const routed = evaluateMediaRouting_(sourceKind, mime, name, sizeBytes, durationSec);
    const url = 'https://drive.google.com/file/d/' + fileId + '/view';

    pendingRows.push([
      sanitizeCell_(url),
      sourceKind,
      sanitizeCell_(sourceId),
      sanitizeCell_(name),
      sanitizeCell_(normalizeTag_(effectiveTag)),
      durationSec,
      routed.status,
      routed.engine,
      sanitizeCell_(routed.note),
    ]);
    existingIds.add(sourceId);
    totalQueued.count++;

    if (pendingRows.length >= CONFIG.BATCH_SIZE) {
      flushBatch_(sheet, pendingRows);
    }
  }

  for (const sub of entries.folders) {
    if (isTimeBudgetExceeded_(startMs)) break;
    // Inherit ONLY top-level folder under videos/ or audio/ so nested folders preserve the topic
    const childTopTag = topSectionTag === null ? sub.name : topSectionTag;
    const subFolder = DriveApp.getFolderById(sub.id);
    scanMediaSubtree_(subFolder, childTopTag, mediaFamily, sheet, existingIds, pendingRows, totalQueued, startMs);
  }
}

function evaluateMediaRouting_(sourceKind, mime, name, sizeBytes, durationSec) {
  const isAudio = sourceKind === 'google_drive_audio';
  const isValidVideoMime =
    (CONFIG.VIDEO_MIMES.has(mime) || (mime === 'application/octet-stream' && CONFIG.VIDEO_EXT_RE.test(name))) &&
    !CONFIG.UNSUPPORTED_VIDEO_EXT_RE.test(name);
  const isValidAudioMime =
    CONFIG.AUDIO_MIMES.has(mime) || (mime === 'application/octet-stream' && CONFIG.AUDIO_EXT_RE.test(name));

  if ((isAudio && !isValidAudioMime) || (!isAudio && !isValidVideoMime)) {
    return {
      status: 'UNSUPPORTED_FORMAT',
      engine: 'manual_remux',
      note: 'Unsupported media format (' + (mime || name) + '); remux to .mp4 or .m4a.',
    };
  }
  if (sizeBytes > CONFIG.MAX_MEDIA_BYTES) {
    return {
      status: 'TOO_LARGE_GT_2GB',
      engine: 'manual_split',
      note: 'Exceeds 2 GB Gemini limit (' + formatMb_(sizeBytes) + ' MB); compress or split.',
    };
  }

  const hasDuration = durationSec !== '' && durationSec !== null && !isNaN(Number(durationSec));
  const dur = hasDuration ? Number(durationSec) : 0;

  if (isAudio) {
    if (hasDuration && dur > CONFIG.MAX_AUDIO_SEC) {
      return {
        status: 'TOO_LONG_GT_3H',
        engine: 'manual_split',
        note: 'Audio exceeds 3-hour limit (' + dur + 's); split file before extraction.',
      };
    }
    return {
      status: 'PENDING',
      engine: 'gemini_task',
      note: 'Auto-queued audio (' + formatMb_(sizeBytes) + ' MB' + (hasDuration ? ', ' + dur + 's' : '') + '). Ensure de-identified.',
    };
  }

  // Video routing: exact duration preferred over byte heuristic
  if (hasDuration) {
    if (dur > CONFIG.MAX_VIDEO_SEC) {
      return {
        status: 'TOO_LONG_GT_3H',
        engine: 'manual_split',
        note: 'Video exceeds 3-hour AI Studio limit (' + dur + 's); split lecture.',
      };
    }
    if (dur > CONFIG.TASK_MODE_MAX_VIDEO_SEC) {
      return {
        status: 'PENDING',
        engine: 'ai_studio',
        note: 'Duration ' + dur + 's (>58m): routed to AI Studio (supports 3h + Agentic Video).',
      };
    }
    return {
      status: 'PENDING',
      engine: 'gemini_task',
      note: 'Auto-queued video (' + formatMb_(sizeBytes) + ' MB, ' + dur + 's). Ensure de-identified.',
    };
  }

  if (sizeBytes > CONFIG.AI_STUDIO_SIZE_HINT_BYTES) {
    return {
      status: 'PENDING',
      engine: 'ai_studio',
      note: 'Large file (' + formatMb_(sizeBytes) + ' MB, duration unknown): routed to AI Studio.',
    };
  }
  return {
    status: 'PENDING',
    engine: 'gemini_task',
    note: 'Auto-queued video (' + formatMb_(sizeBytes) + ' MB). Enable Drive API v3 for exact duration.',
  };
}

/**
 * Exports Lectura Queue Sheet -> My Drive/Lectura/queue.csv only when SHA-256 changes.
 */
function exportQueueCsvMirror_(rootFolder, sheet) {
  const values = sheet.getDataRange().getValues();
  if (!values || values.length === 0) return;

  const csvLines = values.map((row) =>
    row.slice(0, QUEUE_HEADERS.length).map((cell) => formatCsvCell_(cell)).join(',')
  );
  const csvContent = csvLines.join('\n') + '\n';
  const digest = sha256Hex_(csvContent);

  const props = PropertiesService.getScriptProperties();
  const prevDigest = props.getProperty(PROP_KEYS.QUEUE_CSV_SHA256);
  const existing = findNonTrashedFilesByName_(rootFolder, CONFIG.QUEUE_CSV_NAME);

  if (prevDigest === digest && existing.length === 1) {
    return;
  }

  if (existing.length > 0) {
    existing[0].setContent(csvContent);
    for (let i = 1; i < existing.length; i++) {
      existing[i].setTrashed(true);
    }
  } else {
    rootFolder.createFile(CONFIG.QUEUE_CSV_NAME, csvContent, MimeType.PLAIN_TEXT);
  }
  props.setProperty(PROP_KEYS.QUEUE_CSV_SHA256, digest);
  Logger.log('Updated My Drive/Lectura/' + CONFIG.QUEUE_CSV_NAME);
}

/**
 * Converts Google Docs in inbox/ -> UTF-8 .txt, moving source Docs to archive/converted_docs/
 * BEFORE collision checking so identically named Docs never self-collide.
 */
function convertInboxGoogleDocsToTxt_(dirs, startMs) {
  return convertFolderGoogleDocs_(dirs.inbox, dirs.archiveConvertedDocs, '.txt', '', startMs);
}

/**
 * Converts Google Docs in transcripts/ -> UTF-8 *_transcript.md, moving source Docs to archive/converted_docs/.
 */
function convertTranscriptsGoogleDocsToMd_(dirs, startMs) {
  return convertFolderGoogleDocs_(dirs.transcripts, dirs.archiveConvertedDocs, '.md', '_transcript.md', startMs);
}

function convertFolderGoogleDocs_(sourceFolder, convertedDir, targetExt, requiredSuffix, startMs) {
  const files = sourceFolder.getFilesByType(MimeType.GOOGLE_DOCS);
  let count = 0;

  while (files.hasNext()) {
    if (isTimeBudgetExceeded_(startMs)) break;
    const file = files.next();
    if (file.isTrashed()) continue;

    try {
      const docText = DocumentApp.openById(file.getId()).getBody().getText().trim();
      if (!docText) continue;

      const rawBase = file.getName().replace(/[^\w.-]+/g, '_').slice(0, 80);
      let outName;
      if (requiredSuffix) {
        const stem = rawBase.replace(/(_transcript)?(\.md|\.txt)?$/i, '') || 'lecture';
        outName = stem + requiredSuffix;
      } else {
        outName = rawBase.toLowerCase().endsWith(targetExt) ? rawBase : rawBase + targetExt;
      }

      // Move source Google Doc OUT of sourceFolder FIRST so outName never collides with itself
      file.moveTo(convertedDir);

      const finalName = hasOtherFileNamed_(sourceFolder, outName, file.getId())
        ? outName.replace(/(\.[^.]+)$/, '_' + Date.now() + '$1')
        : outName;

      sourceFolder.createFile(finalName, docText, MimeType.PLAIN_TEXT);
      count++;
    } catch (err) {
      Logger.log('Failed converting Google Doc ' + file.getName() + ' (' + file.getId() + '): ' + err);
    }
  }

  if (count > 0) {
    Logger.log('Converted ' + count + ' Google Doc(s) in ' + sourceFolder.getName() + ' -> ' + targetExt);
  }
  return count;
}

/**
 * Mirrors notebooklm/*.md (excluding prompts.md) -> updatable Google Docs in notebooklm_docs/
 * preserving Doc IDs so NotebookLM 1-click Drive source refresh works cleanly.
 */
function syncNotebookLmDocs_(dirs, startMs) {
  const props = PropertiesService.getScriptProperties();
  let hashMap = {};
  try {
    hashMap = JSON.parse(props.getProperty(PROP_KEYS.NLM_HASHES) || '{}');
  } catch (e) {
    hashMap = {};
  }

  const mdFiles = dirs.notebooklm.getFiles();
  let updated = 0;

  while (mdFiles.hasNext()) {
    if (isTimeBudgetExceeded_(startMs)) break;
    const file = mdFiles.next();
    if (file.isTrashed()) continue;

    const name = file.getName();
    if (!/\.md$/i.test(name) || name.toLowerCase() === 'prompts.md') continue;

    try {
      const content = file.getBlob().getDataAsString('UTF-8');
      const digest = sha256Hex_(content);
      const docTitle = name.replace(/\.md$/i, '');
      const record = hashMap[docTitle];

      if (record && record.sha256 === digest && record.docId) {
        continue;
      }

      let doc = null;
      if (record && record.docId) {
        try {
          const driveDoc = DriveApp.getFileById(record.docId);
          if (!driveDoc.isTrashed()) {
            doc = DocumentApp.openById(record.docId);
          }
        } catch (missingErr) {
          doc = null;
        }
      }

      if (!doc) {
        const existingDocs = findNonTrashedFilesByName_(dirs.notebooklmDocs, docTitle, MimeType.GOOGLE_DOCS);
        if (existingDocs.length > 0) {
          doc = DocumentApp.openById(existingDocs[0].getId());
        } else {
          doc = DocumentApp.create(docTitle);
          DriveApp.getFileById(doc.getId()).moveTo(dirs.notebooklmDocs);
        }
      }

      doc.getBody().setText(content);
      doc.saveAndClose();
      hashMap[docTitle] = { docId: doc.getId(), sha256: digest };
      updated++;
    } catch (err) {
      Logger.log('Failed syncing NotebookLM Doc for ' + name + ': ' + err);
    }
  }

  props.setProperty(PROP_KEYS.NLM_HASHES, JSON.stringify(hashMap));
  if (updated > 0) {
    Logger.log('Mirrored ' + updated + ' NotebookLM bundle(s) into notebooklm_docs/.');
  }
  return updated;
}

// ---- Drive & Folder Helpers ----

function ensureWorkspaceFolders_() {
  const root = getOrCreateCachedFolder_('ROOT', DriveApp.getRootFolder(), CONFIG.ROOT_FOLDER_NAME);
  const videos = getOrCreateCachedFolder_('VIDEOS', root, CONFIG.SUBFOLDERS.VIDEOS);
  const audio = getOrCreateCachedFolder_('AUDIO', root, CONFIG.SUBFOLDERS.AUDIO);
  const inbox = getOrCreateCachedFolder_('INBOX', root, CONFIG.SUBFOLDERS.INBOX);
  const archive = getOrCreateCachedFolder_('ARCHIVE', root, CONFIG.SUBFOLDERS.ARCHIVE);
  const archiveProcessed = getOrCreateCachedFolder_(
    'ARCHIVE_PROCESSED',
    archive,
    CONFIG.SUBFOLDERS.ARCHIVE_PROCESSED
  );
  const archiveConvertedDocs = getOrCreateCachedFolder_(
    'ARCHIVE_CONVERTED',
    archive,
    CONFIG.SUBFOLDERS.ARCHIVE_CONVERTED_DOCS
  );
  const transcripts = getOrCreateCachedFolder_('TRANSCRIPTS', root, CONFIG.SUBFOLDERS.TRANSCRIPTS);
  const review = getOrCreateCachedFolder_('REVIEW', root, CONFIG.SUBFOLDERS.REVIEW);
  const notebooklm = getOrCreateCachedFolder_('NOTEBOOKLM', root, CONFIG.SUBFOLDERS.NOTEBOOKLM);
  const notebooklmDocs = getOrCreateCachedFolder_('NOTEBOOKLM_DOCS', root, CONFIG.SUBFOLDERS.NOTEBOOKLM_DOCS);

  return {
    root,
    videos,
    audio,
    inbox,
    archive,
    archiveProcessed,
    archiveConvertedDocs,
    transcripts,
    review,
    notebooklm,
    notebooklmDocs,
  };
}

function getOrCreateCachedFolder_(cacheKey, parent, name) {
  const props = PropertiesService.getScriptProperties();
  const fullKey = PROP_KEYS.FOLDER_PREFIX + cacheKey;
  const cachedId = props.getProperty(fullKey);
  if (cachedId) {
    try {
      const folder = DriveApp.getFolderById(cachedId);
      if (!folder.isTrashed()) return folder;
    } catch (e) {
      // Fall through and recreate/relocate
    }
  }
  const it = parent.getFoldersByName(name);
  const folder = it.hasNext() ? it.next() : parent.createFolder(name);
  props.setProperty(fullKey, folder.getId());
  return folder;
}

function getOrCreateQueueSheet_(rootFolder) {
  const props = PropertiesService.getScriptProperties();
  const cachedId = props.getProperty(PROP_KEYS.QUEUE_SHEET_ID);
  let ss = null;

  if (cachedId) {
    try {
      const file = DriveApp.getFileById(cachedId);
      if (!file.isTrashed() && file.getMimeType() === MimeType.GOOGLE_SHEETS) {
        ss = SpreadsheetApp.openById(cachedId);
      }
    } catch (e) {
      ss = null;
    }
  }

  if (!ss) {
    const existing = findNonTrashedFilesByName_(rootFolder, CONFIG.QUEUE_SHEET_NAME, MimeType.GOOGLE_SHEETS);
    if (existing.length > 0) {
      ss = SpreadsheetApp.openById(existing[0].getId());
    } else {
      ss = SpreadsheetApp.create(CONFIG.QUEUE_SHEET_NAME);
      DriveApp.getFileById(ss.getId()).moveTo(rootFolder);
    }
    props.setProperty(PROP_KEYS.QUEUE_SHEET_ID, ss.getId());
  }

  const sheet = ss.getSheets()[0];
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(QUEUE_HEADERS);
    sheet.setFrozenRows(1);
  }
  return sheet;
}

function listFolderEntries_(folderId, folderObj) {
  if (typeof Drive !== 'undefined' && Drive.Files && typeof Drive.Files.list === 'function') {
    const files = [];
    const folders = [];
    let pageToken = null;
    do {
      const resp = Drive.Files.list({
        q: "'" + folderId + "' in parents and trashed = false",
        pageSize: 200,
        pageToken: pageToken || undefined,
        supportsAllDrives: true,
        includeItemsFromAllDrives: true,
        fields:
          'nextPageToken, files(id, name, mimeType, size, videoMediaMetadata/durationMillis, shortcutDetails/targetId)',
      });
      for (const f of resp.files || []) {
        if (f.mimeType === MimeType.FOLDER) {
          folders.push({ id: f.id, name: f.name });
        } else {
          files.push({
            id: f.id,
            name: f.name,
            mimeType: f.mimeType || '',
            sizeBytes: Number(f.size || 0),
            durationMillis:
              f.videoMediaMetadata && f.videoMediaMetadata.durationMillis
                ? Number(f.videoMediaMetadata.durationMillis)
                : 0,
            targetId: f.shortcutDetails ? f.shortcutDetails.targetId : null,
          });
        }
      }
      pageToken = resp.nextPageToken;
    } while (pageToken);
    return { files, folders };
  }

  // Fallback to DriveApp when Drive API v3 service is not enabled
  const files = [];
  const fIt = folderObj.getFiles();
  while (fIt.hasNext()) {
    const f = fIt.next();
    if (f.isTrashed()) continue;
    const mime = f.getMimeType() || '';
    files.push({
      id: f.getId(),
      name: f.getName(),
      mimeType: mime,
      sizeBytes: f.getSize(),
      durationMillis: 0,
      targetId: mime === MimeType.SHORTCUT && typeof f.getTargetId === 'function' ? f.getTargetId() : null,
    });
  }
  const folders = [];
  const dIt = folderObj.getFolders();
  while (dIt.hasNext()) {
    const d = dIt.next();
    if (d.isTrashed()) continue;
    folders.push({ id: d.getId(), name: d.getName() });
  }
  return { files, folders };
}

function fetchDriveMediaMeta_(fileId, checkShortcut) {
  if (!fileId) return null;
  try {
    if (typeof Drive !== 'undefined' && Drive.Files && typeof Drive.Files.get === 'function') {
      const f = Drive.Files.get(fileId, {
        supportsAllDrives: true,
        fields: 'id, name, mimeType, size, trashed, videoMediaMetadata/durationMillis, shortcutDetails/targetId',
      });
      if (f.trashed) return { trashed: true };
      if (!checkShortcut && f.mimeType === 'application/vnd.google-apps.shortcut' && f.shortcutDetails) {
        return fetchDriveMediaMeta_(f.shortcutDetails.targetId, true);
      }
      return {
        id: f.id,
        name: f.name || '',
        mimeType: f.mimeType || '',
        sizeBytes: Number(f.size || 0),
        durationMillis:
          f.videoMediaMetadata && f.videoMediaMetadata.durationMillis
            ? Number(f.videoMediaMetadata.durationMillis)
            : 0,
        targetId: f.id,
        trashed: false,
      };
    }

    const file = DriveApp.getFileById(fileId);
    if (file.isTrashed()) return { trashed: true };
    const mime = file.getMimeType() || '';
    if (!checkShortcut && mime === MimeType.SHORTCUT && typeof file.getTargetId === 'function') {
      const tid = file.getTargetId();
      if (tid) return fetchDriveMediaMeta_(tid, true);
    }
    return {
      id: file.getId(),
      name: file.getName(),
      mimeType: mime,
      sizeBytes: file.getSize(),
      durationMillis: 0,
      targetId: file.getId(),
      trashed: false,
    };
  } catch (err) {
    return null;
  }
}

// ---- URL Parsing, Sheet & Security Helpers ----

function parseSourceUrl_(rawUrl) {
  const s = String(rawUrl || '').trim();
  // Match YouTube formats preserving exact 11-char case
  const ytMatch = s.match(
    /^https?:\/\/(?:www\.|m\.)?(?:youtu\.be\/([A-Za-z0-9_-]{11})(?:[?&#/].*)?|youtube\.com\/(?:watch\?(?:[^#]*&)?v=([A-Za-z0-9_-]{11})|(?:live|shorts|embed)\/([A-Za-z0-9_-]{11}))(?:[?&#/].*)?)$/i
  );
  if (ytMatch) {
    const ytId = ytMatch[1] || ytMatch[2] || ytMatch[3];
    return {
      sourceKind: 'youtube_url',
      sourceId: 'yt_' + ytId,
      canonicalUrl: 'https://www.youtube.com/watch?v=' + ytId,
      driveFileId: null,
    };
  }

  // Match Google Drive formats including multi-account /file/u/N/d/<id>/
  const driveMatch = s.match(
    /^https?:\/\/drive\.google\.com\/(?:file\/(?:u\/\d+\/)?d\/([A-Za-z0-9_-]{10,64})|open\?(?:[^#]*&)?id=([A-Za-z0-9_-]{10,64})|uc\?(?:[^#]*&)?id=([A-Za-z0-9_-]{10,64}))(?:[?&#/].*)?$/i
  );
  if (driveMatch) {
    const fileId = driveMatch[1] || driveMatch[2] || driveMatch[3];
    return {
      sourceKind: 'google_drive_video',
      sourceId: 'gdrive_' + fileId,
      canonicalUrl: 'https://drive.google.com/file/d/' + fileId + '/view',
      driveFileId: fileId,
    };
  }

  return null;
}

function loadExistingSourceIds_(sheet) {
  const ids = new Set();
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return ids;
  const colIdx = QUEUE_HEADERS.indexOf('source_id') + 1;
  const values = sheet.getRange(2, colIdx, lastRow - 1, 1).getValues();
  for (const row of values) {
    const val = String(row[0] || '').replace(/^'/, '').trim();
    if (val) ids.add(val);
  }
  return ids;
}

function flushBatch_(sheet, pendingRows) {
  if (!pendingRows || pendingRows.length === 0) return;
  sheet.getRange(sheet.getLastRow() + 1, 1, pendingRows.length, QUEUE_HEADERS.length).setValues(pendingRows);
  pendingRows.length = 0;
}

function findNonTrashedFilesByName_(folder, name, requiredMime) {
  const out = [];
  const it = folder.getFilesByName(name);
  while (it.hasNext()) {
    const f = it.next();
    if (f.isTrashed()) continue;
    if (requiredMime && f.getMimeType() !== requiredMime) continue;
    out.push(f);
  }
  return out;
}

function hasOtherFileNamed_(folder, name, excludeId) {
  const it = folder.getFilesByName(name);
  while (it.hasNext()) {
    const f = it.next();
    if (!f.isTrashed() && f.getId() !== excludeId) return true;
  }
  return false;
}

function normalizeTag_(raw) {
  return (
    String(raw || 'general_neurology')
      .replace(/^'/, '')
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'general_neurology'
  );
}

function sanitizeCell_(value) {
  const s = String(value == null ? '' : value);
  return /^[=+\-@\t\r]/.test(s) ? "'" + s : s;
}

function formatCsvCell_(value) {
  const s = String(value == null ? '' : value).replace(/\r\n?/g, '\n');
  if (/[",\n]/.test(s)) {
    return '"' + s.replace(/"/g, '""') + '"';
  }
  return s;
}

function sha256Hex_(text) {
  const bytes = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, text, Utilities.Charset.UTF_8);
  return bytes.map((b) => ('0' + ((b + 256) % 256).toString(16)).slice(-2)).join('');
}

function formatMb_(bytes) {
  return Math.round(Number(bytes || 0) / 1000000);
}

function isTimeBudgetExceeded_(startMs) {
  return Date.now() - startMs >= CONFIG.MAX_RUNTIME_MS;
}
