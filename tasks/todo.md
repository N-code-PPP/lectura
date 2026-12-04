# Execution Task List: Lectura (10 Right-Sized Tasks / 3 Checkpoints)

> Follow `AGENTS.md` and `tasks/plan.md` (single authoritative spec). Execute one task
> at a time unless marked `[PARALLEL]`. Every task touches `<= 5` files. Check off items
> ONLY after passing verification commands. Pause and report results at every Checkpoint.

---

## Phase 1: Foundation, Shared Identity & Universal Ingestion

### Task 1A: Scaffold Package, Strict 35-Key `LecturaConfig` & Flat Schema `1.0`
**Description:** Initialize `pyproject.toml` (`pydantic>=2.7`, `typer`, `rich`, `pyyaml>=6.0`;
dev: `pytest`, `ruff`, `mypy`, `types-PyYAML`; script entry `lectura = "lectura.cli:app"`;
package data for `src/lectura/assets/*`; ZERO `google-genai`, `pyperclip`, `yt-dlp`, or `ffmpeg`). Implement:
1. `src/lectura/config.py`: `tomllib` loader for optional `lectura.toml` into 6-section,
   35-key `LecturaConfig` (`ConfigDict(extra="forbid")`, `default_factory` on every sub-config,
   matching `lectura.toml.example` 1:1) with bounds checks (`watch_interval_sec >= 5`,
   `10_000 <= bundle_word_cap <= 500_000`, `ankiconnect_batch_size >= 1`,
   `ankiconnect_url` strictly `http` on loopback `127.0.0.1`, `localhost`, or `::1`).
2. `src/lectura/schemas.py`: Flat Schema `1.0` Gemini-facing models (`LectureStudyPack`
   with `source_kind` including `google_drive_audio`, `ComparisonRow.evidence_quote`,
   `needs_visual_review`, `visual_review_reason`, all properties in `required`, zero `X | None`
   on Gemini models), `inlined_study_pack_json_schema()` (zero `$defs`/`$ref`, **zero `"const"`** —
   rewritten to `"enum": ["1.0"]`, zero `title`/`default`), and local state models
   (`ManifestEntry` with orthogonal `needs_visual_review`/`pending_repair`, `ApprovalRecord`,
   `CacheEnvelope`, `SessionState`, `AnkiOutboxEntry`/`AnkiOutboxState`).

**Acceptance criteria:**
- [x] Loading `lectura.toml.example` into `LecturaConfig` passes 1:1 across all 6 sections and 35 keys; absent config returns valid defaults; unknown key, invalid bounds, or non-loopback `ankiconnect_url` raises `ValidationError`.
- [x] Automated `$ref`-dereferencing test proves `LectureStudyPack.model_json_schema()` and `inlined_study_pack_json_schema()` have zero `anyOf`/`oneOf`/`minItems`/`maxItems`, 100% required fields, object depth `<= 2`, and zero `$defs`/`$ref`/`"const"`/`title`/`default` in the inlined schema.

**Verification:**
- [x] `pip install -e ".[dev]"`
- [x] `pytest tests/test_config_and_schemas.py`
- [x] `ruff check src/lectura tests && mypy src/lectura`

**Dependencies:** None

**Files likely touched (5):** `pyproject.toml`, `src/lectura/__init__.py`, `src/lectura/config.py`, `src/lectura/schemas.py`, `tests/test_config_and_schemas.py`

---

### Task 1B: Shared `identity.py` (Path-Safe 4-Source IDs, Cloze AST, 5-Kind GUIDs) & Locked Atomic Stores
**Description:** Implement:
1. `src/lectura/identity.py`:
   - Case-preserving canonical 4-source IDs (`yt_<11chars>`, `gdrive_<id>`, `local_<sha256_12>`) + strict `SOURCE_ID_RE` / `TOPIC_SLUG_RE` path-traversal validators invoked before any filesystem path join.
   - Canonical single-colon-safe Cloze AST parser accepting `{{1::ans::hint}}` and `{{c1::ans::hint}}` split strictly on `::` (preserving `1:1000`, `3:1`, `08:42`; rejecting `{{0::...}}` and `>3` `::` segments).
   - Canonical Cloze anchor normalizer, `M:SS`/`MM:SS`/`HH:MM:SS` timestamp parser, timestamp-free 16-char GUIDs across all 5 `item_kind`s (`#2`/`#3` collision suffixes), and Windows-safe slugger (`CON`..`LPT9`, max 50 chars + `MAX_PATH` length guard).
2. `src/lectura/cache.py`: Exclusive `FileLock(state/.lectura.lock)`, atomic `.tmp` + flush + `os.replace()`, `write_if_changed()` zero-churn helper, immutable content-hashed `CacheStore` (`cache/{source_id}__{schema_version}__{engine_slug}__{sha8}.json`), `ManifestStore`, `ApprovalsStore` (`yaml.safe_load`/`safe_dump`), `SessionStore`, and `AnkiOutboxStore`.

**Acceptance criteria:**
- [x] `identity.py` preserves mixed-case IDs, rejects `../` traversal via `SOURCE_ID_RE`, preserves single colons in `{{1::1:1000 epinephrine::dose}}`, rejects `{{0::...}}` and `>3` `::` parts, matches GUIDs across `{{1::...}}` vs `{{c1::...}}`, and guards `CON`/`NUL`/`COM1` + `MAX_PATH`.
- [x] All 5 stores commit atomically under `FileLock`, reuse `write_if_changed()`, preserve prior immutable `{sha8}` caches on re-extraction, and handle corrupt cache JSON gracefully.

**Verification:**
- [x] `pytest tests/test_identity_and_cache.py`
- [x] `ruff check src/lectura tests && mypy src/lectura`

**Dependencies:** Task 1A

**Files likely touched (3):** `src/lectura/identity.py`, `src/lectura/cache.py`, `tests/test_identity_and_cache.py`

---

### Task 2: Universal Ingestor (YouTube, Multi-Account Drive Video/Audio, `queue.csv` & Hardened `yt-dlp`)
**Description:** Implement `src/lectura/ingest.py`: accept repeatable `--input` (`.md`, `.txt`, `queue.csv`/`.tsv` parsing `duration_sec` and `google_drive_audio`), positional URLs/text with `--section-tag`, `--stdin`, and `--local-video`. In `.md` mode, ignore fenced code blocks and inherit nearest `^#{1,3}\s+` heading. Canonicalize all 5 YouTube formats (`watch?v=`, `youtu.be/`, `live/`, `shorts/`, `embed/`) AND Google Drive URLs (including `/file/u/\d+/d/<id>/`, `/file/d/<id>/`, `open?id=`, `uc?id=`) preserving exact case. Enforce hardened `--expand-playlists` (`urllib.parse` allowlist supporting `&si=`, canonical URL only to `yt-dlp`, `shell=False`, `--`, `timeout=60`; ignore `watch?v=...&list=...` unless `--expand-watch-playlists`).

**Acceptance criteria:**
- [x] Canonicalizes 5 YouTube formats, multi-account Drive video/audio links, `.md` headings outside code blocks, `--section-tag`, and `queue.csv` (with `duration_sec`) idempotently under `FileLock`.
- [x] `--expand-playlists` allows `/playlist?list=PL...&si=...`, rejects flag injection / unapproved hosts, ignores `watch?v=...&list=...` unless `--expand-watch-playlists`, and degrades gracefully when `yt-dlp` is absent.

**Verification:**
- [x] `pytest tests/test_ingest.py`
- [x] `ruff check src/lectura/ingest.py && mypy src/lectura/ingest.py`

**Dependencies:** Task 1B

**Files likely touched (4):** `src/lectura/ingest.py`, `tests/test_ingest.py`, `tests/fixtures/sample_notes.md`, `tests/fixtures/sample_queue.csv`

---

### Checkpoint 1: Foundation Verified (After Tasks 1A–2)
- [x] `pytest && ruff check . && mypy src/lectura` pass 100% offline
- [x] Mixed YouTube `.md`, Drive video/audio URLs, and 9-column `queue.csv` fixtures populate `state/manifest.json` idempotently
- [x] Pause and report Checkpoint 1 results before starting Task 3

---

## Phase 2: Studio/Task Kit, Drive Sync, Clinical Safety & Export Core

### Task 3: Studio/Task Kit Generator & Debounced Drive Sync / Repair Loop
**Description:** Implement:
1. `src/lectura/assets/DriveAutomation.gs`: packaged copy loaded by `studio_kit.py` via `importlib.resources` (so `init-studio` works from any CWD).
2. `src/lectura/studio_kit.py`: Generates `out/studio/`:
   - `lecture-extractor.zip` & `lecture-transcriber.zip` (`SKILL.md` + complete inlined `schema.json` bundled in the extractor zip; injects `[studio]`/`[taxonomy]` config settings).
   - AI Studio Neon, Hydrogen, and Synthesis System Instructions + `$ref`/`"const"`-free `neon_schema_inlined.json` + synced `DriveAutomation.gs`.
3. `src/lectura/sync.py`:
   - Locked sync pipeline: imports `queue.csv` first -> scans non-recursive `inbox/` (archives live in `archive_dir/`, 2-poll `(mtime_ns, size)` stability debounce, warns on `.gdoc`, rejects escaping symlinks, handles Windows `WinError 32` cleanly) -> scans `ai_studio_dir` (extensionless files matching `ai_studio_title_prefix` BEFORE reading, `mtime_ns`/`size`-cached in `SessionState`, skips `isThought=true`, verifies `source_id` against YouTube/`driveDocument.id`, never moves/deletes AI Studio files) -> links `transcripts/{source_id}_transcript.md` without downgrading `VALIDATED`/`EXPORTED`.
   - Auto-registers valid Task Mode packs safely when missing from manifest; validates `source_id` before writing path-safe Turn-2 repair prompts (`review/_repair/{source_id}_repair.txt`) preserving prior `VALIDATED` caches.

**Acceptance criteria:**
- [x] `init_studio_kit()` loads `assets/DriveAutomation.gs` outside repo root, emits valid Skill `.zip` files containing `SKILL.md` + `schema.json`, and emits `$ref`/`"const"`-free `neon_schema_inlined.json`.
- [x] `sync.py` auto-imports `queue.csv`, debounces `inbox/` files across 2 polls, reads extensionless AI Studio `chunkedPrompt.chunks` (caching stat metadata, ignoring thoughts, rejecting `source_id` mismatches), warns on `.gdoc`, links `_transcript.md` without status downgrade, and creates path-safe repair prompts without overwriting valid caches.

**Verification:**
- [x] `pytest tests/test_studio_kit_and_sync.py`
- [x] `ruff check src/lectura/studio_kit.py src/lectura/sync.py && mypy src/lectura`

**Dependencies:** Task 1B, Task 2

**Files likely touched (5):** `src/lectura/assets/DriveAutomation.gs`, `src/lectura/studio_kit.py`, `src/lectura/sync.py`, `tests/test_studio_kit_and_sync.py`, `tests/fixtures/sample_aistudio_chat.json`

---

### Task 4A: Clinical Grounding Linter, Tag Sanitizer & Per-Lecture Mobile Checklists
**Description:** Implement `src/lectura/validator.py` importing GUIDs, Cloze AST, tag cleaners, and path guards from **`identity.py`**:
- Inherit/normalize `topic_bucket`, reject empty packs (`REPAIR_NEEDED`, `pending_repair=True`), strip spoofed `lectura_guid::*`/`needs_review` tags on every item.
- Lint all 5 kinds (including `ComparisonRow.evidence_quote`, canonical Cloze AST `<= 12` words/blank & `<= 320` chars, timestamps `<= duration_sec`, non-empty `neuraxis_level`, yield warnings). When `needs_visual_review = True`, auto-quarantine visual-modality items (`neuroimaging`, `eeg_emg`, `slide_text`, `table_diagram`).
- Commit immutable content-hashed `CacheEnvelope`, set `status = VALIDATED` (keeping `needs_visual_review`/`visual_review_reason` orthogonal), and write per-lecture **`review/{source_id}_quarantine.md`** (skipping byte-identical writes, NEVER overwriting existing CLI `override_text`).
- Implement `sync_mobile_checklists()` (scans `review/*_quarantine.md` + `*conflict*.md` copies BEFORE regeneration, folds `[x] APPROVE`/`[x] REJECT` into `state/approvals.yaml`, refuses mobile `[x] APPROVE` on `broken_cloze_syntax` without a valid CLI override) and `apply_approval()` (kind-aware `override_text` validation).

**Acceptance criteria:**
- [x] All 5 item kinds (incl. `ComparisonRow.evidence_quote` and `needs_visual_review` visual cards) downgrade to `needs_verify` with exact `quarantine_reasons`, stripped `lectura_guid::*` tags, and per-lecture `review/{source_id}_quarantine.md` entries.
- [x] Mobile checklist sync reads conflict copies safely, refuses graduating `broken_cloze_syntax` via `[x] APPROVE` without override, rejects double-checked conflicts, validates kind-aware CLI `--override-text`, and never mutates `cache/*.json`.

**Verification:**
- [x] `pytest tests/test_validator_and_approvals.py`
- [x] `ruff check src/lectura/validator.py && mypy src/lectura/validator.py`

**Dependencies:** Task 1B, Task 3

**Files likely touched (2):** `src/lectura/validator.py`, `tests/test_validator_and_approvals.py`

---

### Task 4B: Shared Export Core (`--topic`, Anchor Approvals, Clean-Wins + Secondary GUIDs, 4-Source Links & Clinical Conflict Detector)
**Description:** Implement `src/lectura/exporters/core.py` importing Cloze AST, GUIDs, and path/slug guards from `identity.py`:
- Load `VALIDATED`/`EXPORTED` entries via `ManifestEntry.active_cache_path` sorted by `(playlist_index, source_id)`, supporting optional `--topic` filter.
- Apply `state/approvals.yaml` overlay (applying `override_text`/`override_extra` while tracking anchor-level rejections globally across all 4 targets). Clean-Wins dedup promotes clean Lecture 2 over quarantined Lecture 1 while retaining **`secondary_guids`** and extra source links.
- Implement 4-source link formatter (`youtube_url`, `google_drive_video`, `google_drive_audio`, `local_file`).
- Implement deterministic cross-lecture **Clinical Conflict Detector** comparing `(entity/drug, cutoff/dose + unit)` across lectures into `ClinicalConflict` records.

**Acceptance criteria:**
- [x] Exported GUIDs match `validator.py` across all 5 item kinds; Clean-Wins promotes clean Lecture 2 while preserving `secondary_guids`; anchor-level `rejected` drops matching duplicates everywhere; `--topic` filters cleanly.
- [x] All 4 source kinds produce verified safe links (`google_drive_audio` formats `?t=MmSs` with visible timestamp).
- [x] Clinical Conflict Detector flags contradictory drug doses/time cutoffs between Lecture 1 and Lecture 2 cleanly offline.

**Verification:**
- [x] `pytest tests/test_export_core.py`
- [x] `ruff check src/lectura/exporters/core.py && mypy src/lectura/exporters/core.py`

**Dependencies:** Task 4A

**Files likely touched (3):** `src/lectura/exporters/__init__.py`, `src/lectura/exporters/core.py`, `tests/test_export_core.py`

---

### Checkpoint 2: Sync, Clinical Quarantine & Export Core Verified (After Tasks 3–4B)
- [x] `pytest && ruff check . && mypy src/lectura` pass 100% offline
- [x] End-to-end fixture flow (`queue.csv` + debounced `inbox/` + `ai_studio_dir` -> validate -> per-lecture checklist approval -> `ExportCore` with conflict detection) passes
- [x] Pause and report Checkpoint 2 results before starting Phase 3

---

## Phase 3: Parallel Exporters, AnkiConnect, Diagnostics, Dashboard & Unified CLI

### Task 5 [PARALLEL]: Headerless Anki 6-Col CSVs + Batched AnkiConnect v6 + Offline Outbox
**Description:** Implement `src/lectura/exporters/anki.py` per `plan.md` Section 6.4:
1. **Headerless 6-Col CSVs (`write_if_changed()`):** UTF-8 **without BOM**, `lineterminator="\n"`, Anki metadata `#` headers ONLY (**no column header row**), strictly 6 columns (`guid, notetype, deck, front_or_text, back_or_extra, tags`), `_Quarantine` subdeck (`{deck_root}::_Quarantine::{topic_bucket}`), `[{neuraxis_level}]` localization front disambiguator, stripped spoofed `lectura_guid::`/`needs_review` tags + real `lectura_guid::{guid}`.
2. **High-Performance Loopback AnkiConnect v6 (`--ankiconnect`):** Enforce loopback (`127.0.0.1`, `localhost`, `::1`; normalize `localhost -> 127.0.0.1`), global 2-call prefetch (`findNotes("tag:lectura_guid::*")` + `notesInfo`), local diff-skip, non-destructive `addTags`/`removeTags` preserving user Anki tags (`marked`, `leech`) + `changeDeck`, secondary-GUID dedup lookup, `addNotes`/`multi` batching (`ankiconnect_batch_size`), dry-run summary, optional `sync`, and offline retry outbox (`state/anki_pending.json`).

**Acceptance criteria:**
- [x] CSVs have NO column header row, no BOM, `len(row) == 6`, quarantine rows use `{deck_root}::_Quarantine::...`, localization fronts disambiguate neuraxis level, and injected `lectura_guid::` tags are stripped.
- [x] Mocked AnkiConnect tests verify `localhost->127.0.0.1`, 2-call global prefetch + diff-skip + `multi`/`addNotes` batching, preservation of existing `marked` user tags, `changeDeck`, secondary-GUID dedup, and `state/anki_pending.json` fallback when Anki is closed.

**Verification:**
- [x] `pytest tests/test_anki_exporter.py`
- [x] `ruff check src/lectura/exporters/anki.py && mypy src/lectura/exporters/anki.py`

**Dependencies:** Task 4B

**Files likely touched (2):** `src/lectura/exporters/anki.py`, `tests/test_anki_exporter.py`

---

### Task 6 [PARALLEL]: RemNote Markdown Exporter (Single-Pass Full-Delimiter Sanitizer & Idempotency)
**Description:** Implement `src/lectura/exporters/remnote.py` per `plan.md` Section 6.5:
parse Cloze AST via `identity.py` FIRST -> run one **single-pass compiled regex** covering ALL official RemNote delimiters (including `;;>1.`, `:>>1.`, `::>1.`, `::<1.`, `;;>A)`, `::A)`, `;;;`, `:::`, `;>`, `==`, `>>`, `<<`, `<>`, `>-`, `::`, `;;`, stray `{{`/`}}`) with non-recombining ASCII tokens and newline flattening across ALL exported text fields -> omit `{({})}` when hint empty -> emit `>>>`, `>>1.`, `>>`, `>-` / `>-1.` multi-line quarantine, Lecture 2 dup refs, honoring `--topic`, `--per-lecture`, `--no-remnote-ecd`.

**Acceptance criteria:**
- [x] `{{1::1:1000 epinephrine::CPP == MAP - ICP}}` renders `{{1:1000 epinephrine}}{({CPP = MAP - ICP})}`, empty hint omits `{({})}`, ALL prose/extra/protocol delimiters neutralize in one idempotent pass (`sanitize(sanitize(x)) == sanitize(x)`), and quarantined multi-line protocols use `>-1.`.
- [x] Supports `>>>`, `>>1.`, `>>`, Lecture 2 `>-` dup refs, `google_drive_audio` links, and `--topic` filtering.

**Verification:**
- [x] `pytest tests/test_remnote_exporter.py`
- [x] `ruff check src/lectura/exporters/remnote.py && mypy src/lectura/exporters/remnote.py`

**Dependencies:** Task 4B

**Files likely touched (2):** `src/lectura/exporters/remnote.py`, `tests/test_remnote_exporter.py`

---

### Task 7 [PARALLEL]: Obsidian Vault Mirrors, Clinical Conflicts, Safe NotebookLM 400k Bundler & HTML Dashboard
**Description:** Implement `src/lectura/exporters/markdown.py` per `plan.md` Section 6.6:
1. **Obsidian:** `yaml.safe_dump()` frontmatter (`lectura_managed: true`), mirror transcripts/syntheses inside vault (`_transcripts/`, `_synthesis/`) for cross-drive & Android safety, prune ONLY managed notes on export, guard Windows `MAX_PATH`, pad/escape tables, emit `_index.md` MOC and **`review/conflicts.md`**.
2. **NotebookLM:** Clean + approved items only; respect `include_transcripts = false` default; withhold free-text `clinical_rules_cutoffs_and_trials`/`clinical_pearls_and_pitfalls`/`executive_summary` when `needs_visual_review = True`; handle single lectures exceeding `bundle_word_cap`; prune stale/empty `_pNN.md` parts; emit `prompts.md`.
3. **Offline HTML Dashboard:** Render self-contained `out/dashboard.html` (zero external network calls) showing subspecialty coverage, quarantine backlog, visual-review queue, clinical conflicts, and card yields. Uses `write_if_changed()` everywhere.

**Acceptance criteria:**
- [x] Vault-internal `_transcripts/` & `_synthesis/` mirroring resolves without cross-drive `ValueError`; pruning preserves user-created Obsidian notes; `review/conflicts.md` renders detected cross-lecture clinical conflicts.
- [x] NotebookLM excludes unverified visual-review free text and defaults `include_transcripts = false`, splits `> cap` cleanly, prunes stale parts, and `render_dashboard()` produces valid self-contained offline HTML.

**Verification:**
- [x] `pytest tests/test_markdown_exporter.py`
- [x] `ruff check src/lectura/exporters/markdown.py && mypy src/lectura/exporters/markdown.py`

**Dependencies:** Task 4B

**Files likely touched (2):** `src/lectura/exporters/markdown.py`, `tests/test_markdown_exporter.py`

---

### Task 8: Preflight `doctor.py`, Win32 `clipboard.py`, Unified CLI, Full E2E Suite & `README.md`
**Description:** Implement:
1. `src/lectura/clipboard.py`: stdlib `ctypes` Win32 `CF_UNICODETEXT` Unicode clipboard reader/writer (`μg`, `≥`, `≤`, `→` intact) with clean cross-platform fallback.
2. `src/lectura/doctor.py`: offline/local diagnostics for `lectura.toml`, Drive workspace/offline paths, stray `.gdoc` files, AnkiConnect version/note-type field names, Obsidian vault path, and `yt-dlp`.
3. `src/lectura/cli.py`: unified Typer CLI exposing `init-studio`, `doctor`, `ingest` (with `--section-tag`), `next`, `grab` (`--file`/`--stdin`/`--transcript`), `sync`, `watch` (locked polling triggering auto-export on new packs, checklist delta, or `anki_pending.json` outbox), `approve`, `export` (`--topic`, explicit `--no-*` negation flags, `--ankiconnect`, `--anki-sync`), `report`, `synth-prompt` (via `exporters/core.py`), `grab-synth`, and `status`.
4. `tests/test_cli_and_e2e.py` + `README.md` (matching `lectura --help` verbatim and covering Android FolderSync/DriveSync/Syncthing, Drive audio, NotebookLM Doc mirror, Anki/AnkiDroid, and RemNote).

**Acceptance criteria:**
- [x] Full offline E2E round-trip passes covering YouTube + Drive video + Drive audio + `queue.csv` -> cached AI Studio & Task Mode sync -> per-lecture mobile checklist approval -> clinical conflict detection -> all 4 exporters + mocked batched AnkiConnect upsert & offline outbox flush -> HTML `report` -> `doctor` -> `synth-prompt`/`grab-synth`.
- [x] `pytest && ruff check . && ruff format --check . && mypy src/lectura` pass with 0 errors and 0 network calls.

**Verification:**
- [x] `pytest && ruff check . && ruff format --check . && mypy src/lectura`
- [x] Manual CLI smoke check: `lectura --help`, `lectura doctor`, `lectura init-studio`, `lectura status`

**Dependencies:** Tasks 5, 6, 7

**Files likely touched (5):** `src/lectura/clipboard.py`, `src/lectura/doctor.py`, `src/lectura/cli.py`, `tests/test_cli_and_e2e.py`, `README.md`

---

### Checkpoint 3: Complete (After Task 8)
- [x] All 10 tasks checked off in `tasks/todo.md`
- [x] `pytest && ruff check . && ruff format --check . && mypy src/lectura` pass with 0 errors
- [ ] Verified `lectura init-studio` outputs upload cleanly to Gemini App Skills & Google AI Studio
- [ ] Verified test import in Anki Desktop (CSV + AnkiConnect → AnkiDroid), RemNote, Obsidian Mobile, and NotebookLM (`notebooklm_docs/`)
