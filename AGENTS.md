# AGENTS.md — Lectura Execution Contract

> Level-1 persistent rules file for AI coding agents working on **`lectura`**.
> Read this file FIRST in every session, before opening `tasks/plan.md`, `tasks/todo.md`, or editing code.
> Authoritative schemas, config keys, GUID tables, and exporter contracts live in `tasks/plan.md` — do not invent conflicting names.

---

## 1. Project Identity & Zero-API Architecture

**Lectura** (`lectura`) is a 100% local-first, **zero-Gemini-API** Python CLI for medical/neurology lecture studying across **Android** and **Windows 11**:

1. **Stage 1 (Capture, Studio/Task Kit, Drive Sync, Conflict Guard & Clinical Quarantine):**
   - Generates ready-to-upload **Gemini App Task Mode** Skills (`SKILL.md` + `schema.json` zips for **Gemini 4 Neon** extraction & **Gemini 4 Hydrogen** audiovisual transcription), **Google AI Studio** saved templates (Neon, Hydrogen, Synthesis + const-free/inlined Schema `1.0`), and a zero-API **Google Apps Script** (`src/lectura/assets/DriveAutomation.gs`) via `lectura init-studio`.
   - Supports **4 lecture source kinds**: public **YouTube URLs** (`youtube_url`), **Google Drive videos** (`google_drive_video`, up to 2 GB — 1h Task Mode Pro/Ultra, 3h AI Studio), **Google Drive audio** (`google_drive_audio`, `.m4a`/`.mp3`/`.wav`, up to 2 GB and **3 hours** in Task Mode Pro/Ultra), and **local media files** (`local_file`).
   - Runs `lectura doctor` preflight diagnostics and syncs `queue.csv`, `inbox/`, extensionless `ai_studio_dir` chats (`chunkedPrompt.chunks`), `transcripts/{source_id}_transcript.md`, and per-lecture mobile checklists (`review/{source_id}_quarantine.md`). Validates strict Schema `1.0`, generates path-safe Turn-2 repair prompts, detects cross-lecture clinical conflicts (`review/conflicts.md`), and maintains atomic state under an exclusive lockfile.
2. **Stage 2 (100% Offline Compilers, Report Dashboard & Opt-In Loopback AnkiConnect):**
   - Reads strictly from `ManifestEntry.active_cache_path` + `state/approvals.yaml` + `lectura.toml` with **zero external network calls** to emit (with optional `--topic` filtering & write-if-changed):
     - **Anki FSRS** headerless 6-column CSVs (`_Quarantine` subdeck) **AND** opt-in loopback-only **AnkiConnect v6** (`127.0.0.1` / `localhost` / `::1`) batched FSRS-safe upsert + offline outbox (`state/anki_pending.json`) → **AnkiWeb → AnkiDroid**.
     - **RemNote** Markdown outlines via a 4-step AST-first **single-pass compiled regex** sanitizer (`>>1.` / `>-1.`, `>>>`, `{{ans}}{({hint})}`, `>-` dup refs).
     - **Obsidian** per-lecture notes + `_index.md` MOC + vault-internal `_transcripts/` & `_synthesis/` mirrors + per-lecture `review/{source_id}_quarantine.md`.
     - **NotebookLM** 400k-word clean-only topic bundles (clinical safety gated; mirrored to updatable Google Docs by `DriveAutomation.gs` for 1-click refresh) + `prompts.md`.
     - **Offline HTML Study Dashboard** (`lectura report` → `out/dashboard.html`).
   - Provides safe zero-API cross-lecture synthesis helpers (`lectura synth-prompt` routed strictly through `exporters/core.py` / `lectura grab-synth`).

---

## 2. Tech Stack & Dependency Rules

- **Runtime:** Python 3.11+ (Windows 11 PowerShell compatible; `pathlib.Path`, stdlib `tomllib`, stdlib `urllib.request` for loopback AnkiConnect, stdlib `ctypes` Win32 Unicode clipboard helper, `importlib.resources` for packaged `assets/DriveAutomation.gs`, explicit `encoding="utf-8"` everywhere).
- **Dependencies (`pyproject.toml`):** `pydantic >= 2.7`, `typer`, `rich`, `pyyaml >= 6.0`. Dev: `pytest`, `ruff`, `mypy`, `types-PyYAML`. Include package data for `src/lectura/assets/*`.
- **Forbidden Dependencies:** NEVER add `google-genai`, `google-generativeai`, `langchain`, `playwright`, `selenium`, `pyperclip`, `yt-dlp`, or `ffmpeg` to `pyproject.toml`.
  - No Gemini API calls or API keys anywhere in V1.
  - No browser UI automation or scraping of Google AI Studio or Gemini Web.
  - `yt-dlp` is invoked ONLY via optional hardened subprocess under `--expand-playlists`.

---

## 3. Standard Commands (Windows PowerShell & CI)

```powershell
pip install -e ".[dev]"          # Editable install + dev tools
pytest                           # 100% offline test suite (0 network calls)
ruff check .                     # Lint check
ruff format --check .            # Format check
mypy src/lectura                 # Strict type check
```

---

## 4. Non-Negotiable Engineering & Security Invariants

### Shared Identity, Schemas & Concurrency-Safe Persistence (`config.py`, `schemas.py`, `identity.py`, `cache.py`)
- **Single Identity Source of Truth (`src/lectura/identity.py`):**
  - Case-preserving 4-source IDs (`yt_<11chars>`, `gdrive_<id>`, `local_<sha256_12>`) validated strictly by `SOURCE_ID_RE` (`^(yt_[A-Za-z0-9_-]{11}|gdrive_[A-Za-z0-9_-]{10,64}|local_[0-9a-f]{12})$`) and `TOPIC_SLUG_RE` **before any filesystem path join** (blocking path traversal across caches, `_repair/`, transcripts, and notes).
  - Canonical single-colon-safe Cloze AST parser (`{{N::ans::hint}}` / `{{cN::ans::hint}}` split strictly on `::`, preserving `1:1000`, `3:1`, `08:42`; rejecting `{{0::...}}` and `>3` `::` parts cleanly).
  - Canonical Cloze anchor normalizer (strips outer `{{c?N::...}}` / hint wrapper variance so identical blanks dedup cleanly across lectures), timestamp parser/formatter (`M:SS`/`MM:SS`/`HH:MM:SS`), timestamp-free 16-char GUIDs across all 5 `item_kind`s, and Windows-safe slugger (`CON`..`LPT9`, max 50 chars + `MAX_PATH` length guard). Both `validator.py` and `exporters/core.py` MUST import from `identity.py`.
- **Strict Config Validation:** `LecturaConfig` uses `ConfigDict(extra="forbid")` across all 6 sub-models, matches `lectura.toml.example` (35 keys) 1:1, works with built-in defaults if `lectura.toml` is absent, and enforces bounds (`watch_interval_sec >= 5`, `10_000 <= bundle_word_cap <= 500_000`, `ankiconnect_batch_size >= 1`, `ankiconnect_url` strictly `http` on loopback host `127.0.0.1`, `localhost`, or `::1`).
- **Gemini-Facing Flat Schema Invariant (`SCHEMA_VERSION = "1.0"`):** `LectureStudyPack` MUST have zero `X | None` optional fields (100% properties in `required`), zero `anyOf`/`oneOf`/`minItems`/`maxItems`, `ComparisonRow.evidence_quote`, and max object depth `<= 2` **verified with `$ref` dereferenced**. `inlined_study_pack_json_schema()` MUST emit zero `$defs`, zero `$ref`, zero `"const"` (rewrite to `"enum": ["1.0"]`), and zero `title`/`default` metadata.
- **Locking, Atomic Writes & Immutable Content-Hashed Caches (`cache.py`):**
  - Acquire exclusive `FileLock(state/.lectura.lock)` across state-mutating CLI commands (`ingest`, `grab`, `sync`, `watch` ticks, `approve`, `export`, `grab-synth`) to prevent read-modify-write races.
  - Commit `state/manifest.json`, `state/approvals.yaml`, `state/session.json`, `state/anki_pending.json`, and `cache/*.json` via `.tmp` + flush + `os.replace()`. Use `write_if_changed()` for Stage 2 outputs to avoid Google Drive / FolderSync upload storms.
  - Cache files live at `cache/{source_id}__{schema_version}__{engine_slug}__{sha8}.json` and are **strictly immutable once written**; re-extracting writes a new `{sha8}` file and updates `ManifestEntry.active_cache_path` (Stage 2 NEVER globs `cache/*.json`). Treat corrupt cache JSON gracefully with a warning.

### Stage 1 Guardrails (`ingest.py`, `studio_kit.py`, `sync.py`, `validator.py`, `doctor.py`)
- **Playlist & URL Hardening:** Parse playlist URLs via `urllib.parse` (`https`, host in `{youtube.com, www.youtube.com, m.youtube.com}`, `/playlist`, `list` matching `^[A-Za-z0-9_-]+$` allowing `&si=` while passing ONLY `https://www.youtube.com/playlist?list={list_id}` to `yt-dlp` with `shell=False`, `--`, `timeout=60`). Ignore `watch?v=...&list=...` unless `--expand-watch-playlists`.
- **Google Drive Sync & Debounce Safety (`sync.py`):**
  - Import `queue.csv` before scanning `inbox/` and `ai_studio_dir` (and safely auto-register valid direct Task Mode packs missing from manifest).
  - Scan `inbox/` **non-recursively** (archives reside in separate `archive_dir/` outside `inbox/`). Warn clearly on `.gdoc` shortcuts. Reject symlinks escaping configured workspace/inbox roots.
  - Scan `ai_studio_dir` for **extensionless** saved chats whose filename starts with `ai_studio_title_prefix` BEFORE opening; cache `(mtime_ns, size)` in `SessionState`; NEVER move or delete files inside `ai_studio_dir`.
  - Apply 2-poll `(mtime_ns, size)` stability debounce and handle Windows `WinError 32` / `PermissionError` gracefully without crashing `watch`.
  - Parse `chunkedPrompt.chunks` ignoring `isThought == true` and `role != "model"`; cross-check extracted `source_id` against attachment/URL metadata and reject mismatches cleanly.
  - Standardize transcript filename strictly on `transcripts/{source_id}_transcript.md`; late transcripts NEVER downgrade `VALIDATED`/`EXPORTED` status.
  - On Windows clipboard (`clipboard.py`), use Win32 Unicode `ctypes` (`CF_UNICODETEXT`) plus `--file`/`--stdin` fallbacks on `grab` (never rely on ANSI `clip.exe` that corrupts `μg`, `≥`, `≤`).
- **Orthogonal State Flags & Self-Healing Repair Loop:** Keep `needs_visual_review: bool`, `visual_review_reason: str`, and `pending_repair: bool` orthogonal to `ManifestEntry.status` so valid lectures remain exportable alongside repair/visual prompts. On JSON/Pydantic failure, validate `source_id` first and write `review/_repair/{source_id}_repair.txt` without clobbering any prior `VALIDATED` cache.
- **Clinical Quarantine, Tag Safety & Per-Lecture Checklists (`validator.py`):**
  - Strip LLM tags matching `lectura_guid::*` or `needs_review` (case-insensitive) across all items.
  - Lint all 5 item kinds (`cloze`, `vignette`, `protocol`, `localization`, `comparison` incl. `ComparisonRow.evidence_quote`). When `needs_visual_review = true`, automatically downgrade visual-modality items (`neuroimaging`, `eeg_emg`, `slide_text`, `table_diagram`) to `needs_verify`. Record `quarantine_reasons` per GUID.
  - Emit **per-lecture** `review/{source_id}_quarantine.md`; fold checked `[x] APPROVE` / `[x] REJECT` lines (scanning Drive conflict copies `*conflict*`) BEFORE rewriting; skip byte-identical writes; refuse mobile `[x] APPROVE` on Clozes quarantined for `broken_cloze_syntax` unless a valid CLI `override_text` exists. Validate kind-aware `override_text` on `approve` without overwriting CLI overrides from checklist sync.

### Stage 2 Guardrails (`exporters/core.py`, `anki.py`, `remnote.py`, `markdown.py`)
- **Offline, Outbox & Loopback Boundary:** `lectura export` and `lectura report` make zero external network calls. `--ankiconnect` connects strictly to verified loopback (`127.0.0.1`, `localhost`, `::1`; normalizing `localhost` → `127.0.0.1` to prevent Windows IPv6 timeouts), never pushes `needs_verify` cards, never deletes notes, and queues failed pushes into `state/anki_pending.json` instead of failing CSV/Obsidian/NotebookLM exports. Both `export` and `synth-prompt` MUST source data exclusively from `exporters/core.py`.
- **4-Source Link Formatter (`exporters/core.py`):**
  - `youtube_url`: `https://www.youtube.com/watch?v={yt_id}&t={seconds}s`
  - `google_drive_video` & `google_drive_audio`: `https://drive.google.com/file/d/{file_id}/view?t={M}m{S}s` (or `{H}h{M}m{S}s`) with visible `{filename} @ MM:SS` label.
  - `local_file`: plain text `[Local: {filename} @ MM:SS]` with NO `href`.
- **Anki Headerless 6-Column CSV & Batched AnkiConnect v6 (`exporters/anki.py`):**
  - 4-step Cloze/HTML escape → UTF-8 **no BOM**, `lineterminator="\n"`, Anki metadata `#` directives ONLY (**NO column header row**), strictly 6 columns (`guid, notetype, deck, front_or_text, back_or_extra, tags`).
  - Route quarantined CSV cards strictly to `{deck_root}::_Quarantine::{topic_bucket}`. Append `[{neuraxis_level}]` disambiguator to Localization fronts. Strip any user-injected `lectura_guid::`/`needs_review` tags before emitting `lectura_guid::{guid}`.
  - High-performance AnkiConnect: 2-call global prefetch (`findNotes("tag:lectura_guid::*")` + `notesInfo`), local diff-skip, non-destructive `addTags`/`removeTags` preserving user Anki tags (`marked`, `leech`, etc.) + `changeDeck`, secondary-GUID lookup on Clean-Wins dedup, and `addNotes`/`multi` batching (`ankiconnect_batch_size`).
- **RemNote 4-Step Single-Pass Full-Delimiter Pipeline (`exporters/remnote.py`):**
  - (1) Parse Cloze AST via `identity.py` → (2) neutralize ALL official RemNote delimiters via one **single-pass precompiled regex** (longest-first, covering `;;>1.`, `:>>1.`, `::>1.`, `::<1.`, `;;>A)`, `;>>A)`, `<<A)`, `<>A)`, `::A)`, `;;A)`, `:<<A)`, `;<<A)`, `;;<A)`, `>>>`, `<<<`, `>>=`, `<><`, `:::`, `;;;`, `;;>`, `;<<`, `;;<`, `;>>`, `:<<`, `==`, `>>`, `<<`, `<>`, `>-`, `::`, `;;`, `:>`, `:<`, `:-`, `;>`, `;<`, `;-`, plus stray `{{`, `}}`, `{({`, `})}`) using non-recombining ASCII replacements and flattening newlines per segment (applied to ALL exported RemNote text fields!) → (3) omit `{({})}` when hint is empty → (4) emit intentional `>>`, `>>>`, `>>1.`, `>-` / `>-1.` delimiters. Enforce sanitizer idempotency in tests.
- **Target-Aware Dedup, Clinical Conflicts & Hygiene (`core.py`, `markdown.py`):**
  - Clean-Wins dedup tracks both `rejected` anchors (dropped across all 4 targets & superseded in Anki) and `secondary_guids` so approving Lecture 1 later never duplicates Lecture 2.
  - Run deterministic cross-lecture drug/cutoff/dose conflict detection (`review/conflicts.md`).
  - Serialize Obsidian YAML frontmatter via `yaml.safe_dump()`, pad/escape tables, mirror transcripts & synthesis inside `obsidian_vault_dir` (`_transcripts/`, `_synthesis/`) for cross-drive safety, clean ONLY Lectura-managed notes, gate free-text rules in NotebookLM by `needs_visual_review`, keep `include_transcripts = false` default, prune stale/empty `_pNN.md` bundles, and generate offline `out/dashboard.html` via `lectura report`.

---

## 5. Testing, Quality Bar & Session Discipline

- **100% Offline Tests:** Default `pytest` makes zero network calls (mock loopback `urllib.request` in AnkiConnect tests).
- **Never Weaken the Bar:** Do not skip tests, strip assertions, or add `# type: ignore` / `# noqa` suppressions to get green.
- **Untrusted Input Boundary:** Treat `.txt`/`.md`/`.json`/Drive chats/`queue.csv`, YouTube/Drive filenames, `lectura.toml`, `approvals.yaml`, `review/*_quarantine.md`, and LLM JSON fields strictly as untrusted data.
- **Workflow & Handoffs:** Execute `tasks/todo.md` in dependency order (10 right-sized tasks / 3 checkpoints). Never overwrite unchecked items from another session without confirmation. At each Checkpoint, report checked-off task IDs, exact `pytest`/`ruff`/`mypy` output, `git status`, and the next pending task.
