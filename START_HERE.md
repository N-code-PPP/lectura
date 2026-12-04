# START HERE — Lectura Setup & AI Agent Launch Playbook

This archive contains the zero-API pre-implementation blueprint for **`Lectura`** (`lectura`) — designed for **Android + Windows 11** using **Gemini App Task Mode** (`@Skills` + Schedules), **Google AI Studio** (**Gemini 4 Neon** + optional **Gemini 4 Hydrogen**), and **Google Drive** sync for **YouTube URLs**, **Google Drive videos**, and **Google Drive audio lectures**.

---

## 1. Archive Contents

| Path | Role |
|---|---|
| `AGENTS.md` | Level-1 execution contract: zero-API boundaries, shared `identity.py`, batched AnkiConnect rules, single-pass RemNote AST-first pipeline, locking, clinical & security guardrails. |
| `tasks/plan.md` | **Single authoritative spec:** 35-key `LecturaConfig`, flat Schema `1.0` (`ComparisonRow.evidence_quote`, `google_drive_audio`), 4-source links, clinical conflict detector, headerless 6-column Anki + batched AnkiConnect v6 + outbox, per-lecture quarantine checklists, and algorithms. |
| `tasks/todo.md` | 10 right-sized tasks (`<= 5` files each) across 3 checkpoints (Tasks 5–7 parallelizable after Task 4B). |
| `lectura.toml.example` | Exact 1:1 config template (6 sections, 35 keys) validated by `LecturaConfig(extra="forbid")`. |
| `scripts/DriveAutomation.gs` | Ready-to-paste zero-API Google Apps Script (normalizes Android manual Sheet URLs, queues `videos/` + `audio/` with Drive API v3 duration, mirrors `queue.csv` & `notebooklm_docs/`, converts inbox/transcript Google Docs cleanly). |
| `scripts/STUDIO_AND_TASK_PROMPTS.md` | Complete Gemini Task Mode `SKILL.md` prompts (with inline Schema `1.0`), scheduled prompt, AI Studio Neon/Hydrogen/Synthesis templates, and const-free inlined JSON Schema. |
| `START_HERE.md` | Windows 11 + Android + Drive/Obsidian Mobile setup, 3 copy-paste agent launch prompts, and daily workflow. |

---

## 2. One-Time Setup (Windows 11 + Google Drive + Android)

### A. Local Repository (Windows 11 PowerShell)
```powershell
mkdir lectura
cd lectura
git init
# Extract lectura-blueprint.zip into this folder
python -m venv .venv
.\.venv\Scripts\Activate.ps1
Copy-Item lectura.toml.example lectura.toml
```
*(No Gemini API key required!)*

### B. Google Drive Automation (5 minutes, zero API)
1. Install **Google Drive for Desktop** on Windows and sign in.
2. Open `https://script.google.com` → **New Project** → paste `scripts/DriveAutomation.gs`:
   - *(Recommended)* Click **Services (+)** → add **Drive API** (`v3`) so Lectura reads exact video/audio durations (`videoMediaMetadata.durationMillis`) and routes `> 58 min` Drive videos cleanly to AI Studio while keeping `<= 3h` audio on Task Mode.
   - Run `setupWorkspace()` once (creates `My Drive/Lectura/{videos,audio,inbox,archive,transcripts,review,notebooklm,notebooklm_docs}` and `Lectura Queue` Sheet).
   - Run `installTriggers()` once (runs the locked 5-minute sync + `queue.csv` + Docs bridge + NotebookLM Docs mirror).
3. In Windows File Explorer, right-click `G:\My Drive\Lectura` (and `G:\My Drive\Google AI Studio`) → **Offline access → Available offline**, then set `drive_root` and `ai_studio_dir` in `lectura.toml`.
4. *(Android Mobile Setup)*:
   - **Obsidian Mobile:** Because Android Obsidian cannot directly mount Google Drive, pair `My Drive/Lectura/review` and your Obsidian vault folder via **FolderSync**, **DriveSync**, **Syncthing**, or **Obsidian Sync**. Point `obsidian_vault_dir` in `lectura.toml` to your synced vault folder so Lectura mirrors `_transcripts/` and `_synthesis/` safely inside the vault (avoiding cross-drive broken links).
   - **NotebookLM 1-Click Refresh:** Import files from `My Drive/Lectura/notebooklm_docs/` (updatable Google Docs maintained automatically by `DriveAutomation.gs`) instead of raw `.md` files so NotebookLM's 1-click Drive source refresh works seamlessly.
   - **Anki / AnkiDroid:** Use `--ankiconnect` as your primary live sync when Anki Desktop is running (matches on `tag:lectura_guid::{guid}`), or import CSVs first and push updates with AnkiConnect afterward.
5. After building Lectura, run `lectura doctor` and `lectura init-studio`, then upload:
   - `out/studio/lecture-extractor.zip` & `out/studio/lecture-transcriber.zip` to Gemini App (**Customize → Skills → Create → Upload**).
   - `out/studio/aistudio_neon_system.md` + `out/studio/neon_schema_inlined.json` into a saved **Google AI Studio** template (`gemini-4-neon`, Thinking `high`, Structured Output ON).

> **Clinical Privacy Reminder:** Never upload patient-identifiable recordings (faces, voices, EEG headers, PACS overlays) to consumer Gemini App or AI Studio. Use public educational lectures or fully de-identified media only.

---

## 3. Copy-Paste Agent Launch Prompts (3 Clean Sessions)

> **Context Tip:** Start a fresh agent session at each Checkpoint so resolved debug logs never dilute later tasks.

### Session 1 — Phase 1: Foundation, Shared Identity & Universal Ingest (Tasks 1A, 1B, 2 -> Checkpoint 1)
```text
Read AGENTS.md, tasks/plan.md, and tasks/todo.md carefully.
Execute Phase 1 (Tasks 1A, 1B, and 2) strictly in order, checking off items in
tasks/todo.md only after pytest, ruff, and mypy pass for each task.
In Task 1A, ensure pyproject.toml bundles src/lectura/assets/*, LecturaConfig enforces
extra="forbid" 1:1 with all 6 sections and 35 keys of lectura.toml.example (including
loopback 127.0.0.1|localhost|::1), and the $ref-dereferenced test proves Schema 1.0
LectureStudyPack has ComparisonRow.evidence_quote, google_drive_audio, zero anyOf/oneOf/
minItems/maxItems, 100% required fields, object depth <= 2, and zero $defs/$ref/"const"
in inlined_study_pack_json_schema().
In Task 1B, put case-preserving 4-source IDs + SOURCE_ID_RE path-traversal guards,
single-colon Cloze AST (rejecting {{0:: and >3 :: parts), canonical Cloze anchors,
5-kind GUIDs, and Windows slugger + MAX_PATH guard in identity.py, plus FileLock,
write_if_changed(), and content-hashed atomic stores (incl. AnkiOutboxStore) in cache.py.
In Task 2, support 5 YouTube formats, multi-account Drive video/audio URLs, .md headings
outside code blocks, --section-tag, 9-col queue.csv (duration_sec), and hardened yt-dlp.
STOP at Checkpoint 1 and report full pytest, ruff, and mypy output.
```

### Session 2 — Phase 2: Studio/Task Kit, Drive Sync, Clinical Quarantine & Export Core (Tasks 3, 4A, 4B -> Checkpoint 2)
```text
Read AGENTS.md, tasks/plan.md, tasks/todo.md, and check `git status` to verify
Checkpoint 1 state.
Execute Tasks 3, 4A, and 4B strictly in order:
- Task 3: Package src/lectura/assets/DriveAutomation.gs via importlib.resources, emit
  Gemini Task Mode Skill zips (embedding full Schema 1.0 + schema.json), AI Studio
  Neon/Hydrogen/Synthesis templates + const-free schema, and implement locked sync.py
  handling queue.csv auto-ingest, non-recursive inbox/ 2-poll debounce + WinError 32,
  mtime_ns/size-cached extensionless ai_studio_dir chats, {source_id}_transcript.md
  linking without downgrading VALIDATED/EXPORTED, .gdoc warnings, and path-safe repair
  prompts without overwriting valid caches.
- Task 4A: Implement validator.py importing identity.py, linting all 5 kinds (incl.
  ComparisonRow.evidence_quote and visual_review auto-quarantine), stripping spoofed
  lectura_guid::*/needs_review tags, writing per-lecture review/{source_id}_quarantine.md
  with conflict-copy folding, blocking mobile [x] APPROVE on broken_cloze_syntax without
  an override, and supporting kind-aware CLI --override-text.
- Task 4B: Implement exporters/core.py supporting active_cache_path loading, --topic
  filtering, anchor-level rejections, Clean-Wins + secondary GUID tracking, 4-source links,
  and deterministic cross-lecture Clinical Conflict detection.
STOP at Checkpoint 2 and report full pytest, ruff, and mypy output.
```

### Session 3 — Phase 3: Exporters, Batched AnkiConnect, Diagnostics, Dashboard & CLI (Tasks 5–8 -> Checkpoint 3)
*(Run Tasks 5, 6, and 7 sequentially OR across 3 parallel agent sessions, then run Task 8.)*
```text
Read AGENTS.md, tasks/plan.md, tasks/todo.md, and check `git status`.
Execute Tasks 5, 6, and 7:
- Task 5: Headerless 6-column UTF-8 (no BOM) Anki CSVs with _Quarantine subdeck,
  localization [neuraxis_level] fronts, spoofed-tag stripping, + high-performance batched
  AnkiConnect v6 (localhost->127.0.0.1, 2-call prefetch, diff-skip, non-destructive
  addTags/removeTags + changeDeck, secondary-GUID dedup, state/anki_pending.json outbox).
- Task 6: RemNote Markdown with 4-step single-pass compiled full-delimiter regex +
  idempotency test, empty-hint omission, >-1. multi-line quarantine, >>>, >>1., >>, >-
  dup refs, and --topic filtering.
- Task 7: Obsidian vault-internal _transcripts/ & _synthesis/ mirroring, managed-note
  cleanup, _index.md, review/conflicts.md, clinical-safe NotebookLM 400k bundler
  (include_transcripts=false default, visual-review gate), and offline HTML dashboard.
Then execute Task 8 (clipboard.py via Win32 ctypes CF_UNICODETEXT, doctor.py preflight,
unified Typer CLI including watch checklist/outbox hooks, export --topic & --no-* flags,
report, synth-prompt, E2E suite, and README.md matching `lectura --help`).
Verify `pytest && ruff check . && ruff format --check . && mypy src/lectura` with 0 errors,
check off Checkpoint 3, and summarize first-run Windows + Android commands.
```

---

## 4. Quick Daily Workflow Once Built (Android + Windows PC)

```powershell
# 0. Verify workspace paths, Drive folders, AnkiConnect & note-type fields anytime
lectura doctor

# 1. Generate Gemini Task Mode SKILL.md zips & AI Studio templates once
lectura init-studio

# 2. (Android) Drop Drive videos into My Drive/Lectura/videos/<topic>/ or recorded
#    audio lectures into My Drive/Lectura/audio/<topic>/ (<=3h works in Task Mode!),
#    OR paste YouTube URLs directly into "Lectura Queue" Sheet -> Apps Script normalizes
#    rows & Scheduled Gemini Task (Neon) extracts automatically!
#    For heavy MRI/EEG or >58-min Drive videos -> run saved AI Studio Neon template
#    & Save chat as "[Lectura] <source_id>".

# 3. (PC) Run automated Drive sync watcher (auto-queues CSV, folds mobile approvals,
#    flushes AnkiConnect outbox, and refreshes exports automatically)
lectura watch

#    Or run one-shot interactive clipboard workflow:
lectura next
lectura grab

# 4. (Android or PC) Review quarantined cards & cross-lecture conflicts:
#    - Android: tap [x] APPROVE / [x] REJECT in Obsidian Mobile on review/<source_id>_quarantine.md
#    - PC:      lectura approve --interactive
#    - Review drug/cutoff discrepancies across lectures in review/conflicts.md

# 5. Export offline (or filter to your current rotation) & push to AnkiConnect -> AnkiDroid
lectura export --targets anki,remnote,obsidian,notebooklm --topic stroke_vascular --ankiconnect --anki-sync

# 6. Check coverage, build offline HTML study dashboard & run Neon topic synthesis
lectura status
lectura report
lectura synth-prompt --topic stroke_vascular
lectura grab-synth --topic stroke_vascular
```
