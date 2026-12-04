# Implementation Plan: Lectura (Authoritative Spec)

> Single source of truth for **Lectura** (`lectura`) — a zero-Gemini-API, local-first
> lecture study compiler integrating **Android + Gemini App Task Mode + Google AI Studio**
> via **Google Drive** for **YouTube URLs**, **Google Drive videos**, and **Google Drive audio**.

---

## 1. Overview

**Lectura** decouples multimodal extraction from local study-artifact compilation so you can run **Gemini 4 Neon** (and optional **Gemini 4 Hydrogen** for audiovisual transcription) inside your existing Google AI Pro/Ultra subscription at **\$0 API cost**:

1. **Stage 1 — Cloud Capture, Studio/Task Kit, Drive Sync, Conflict Detection & Clinical Quarantine:**
   - `lectura init-studio` generates ready-to-upload **Gemini App Task Mode Skills** (`lecture-extractor.zip` with `SKILL.md` + `schema.json`, `lecture-transcriber.zip`), **Google AI Studio** saved templates (Neon, Hydrogen, Synthesis, plus `$ref`/`"const"`-free inlined Schema `1.0`), and packages a zero-API **Google Apps Script** (`src/lectura/assets/DriveAutomation.gs`) that normalizes manually pasted URLs, queues Drive videos & audio lectures with exact `duration_sec`, exports `queue.csv`, converts Docs in `inbox/` & `transcripts/`, and mirrors NotebookLM bundles to updatable Google Docs.
   - `lectura doctor` validates configuration, local Drive mounts, AnkiConnect connectivity/note-type field names, Obsidian vault paths, and optional `yt-dlp` before or between runs.
   - `lectura ingest` tracks YouTube URLs, Google Drive videos, Google Drive audio, `queue.csv`, `.md`/`.txt` notes, and local media files in `state/manifest.json`.
   - `lectura next` / `lectura grab` / `lectura sync` / `lectura watch` sync `queue.csv`, non-recursive `inbox/`, `mtime_ns`/`size`-cached extensionless `ai_studio_dir` chats (`chunkedPrompt.chunks`), Hydrogen AV transcripts (`transcripts/{source_id}_transcript.md`), and per-lecture mobile quarantine checklists (`review/{source_id}_quarantine.md`), validate strict Schema `1.0`, emit path-safe Turn-2 repair prompts, and maintain clinical quarantine & cross-lecture conflict logs (`review/conflicts.md`).
2. **Stage 2 — 100% Offline Compilers, Study Dashboard & Opt-In Loopback AnkiConnect:**
   - Reads strictly from `ManifestEntry.active_cache_path` + `state/approvals.yaml` + `lectura.toml` (with optional `--topic` filtering and `write_if_changed()` zero-churn writes) to emit:
     - **Anki FSRS** headerless 6-column CSVs (`_Quarantine` subdeck) **AND** high-performance opt-in loopback **AnkiConnect v6** (2-call prefetch, diff-skip, non-destructive tag diffing, `multi`/`addNotes` batching, offline outbox `state/anki_pending.json`) → **AnkiWeb → AnkiDroid**.
     - **RemNote** Markdown outlines via 4-step AST-first **single-pass compiled regex** sanitization (`>>1.`/`>-1.` protocols, `>>>` localizations, `{{ans}}{({hint})}`, `>-` quarantine & dup refs).
     - **Obsidian** per-lecture notes + `_index.md` MOC + vault-internal `_transcripts/` & `_synthesis/` mirrors + per-lecture `review/{source_id}_quarantine.md` + `review/conflicts.md`.
     - **NotebookLM** 400k-word clean-only topic bundles + `prompts.md` (mirrored to `notebooklm_docs/` Google Docs by `DriveAutomation.gs` for 1-click Drive refresh).
     - **Offline HTML Dashboard** (`lectura report` → `out/dashboard.html`) + zero-API cross-lecture synthesis helpers (`lectura synth-prompt` routed through `exporters/core.py` / `lectura grab-synth`).

---

## 2. Architecture Decisions & Engineering Hardening

- **Zero Gemini API in V1:** No `google-genai` dependency, no API keys, no background polling or Flex timeout machinery. Extraction uses sanctioned Google surfaces (**Gemini App Task Mode** `@Skills` + Schedules; **Google AI Studio** with **Agentic Video Understanding** + **Structured Outputs**).
- **4-Source First-Class Identity (`youtube_url`, `google_drive_video`, `google_drive_audio`, `local_file`):**
  - Case-preserving canonical `source_id`s (`yt_<11chars>`, `gdrive_<id>`, `local_<sha256_12>`) validated against strict `SOURCE_ID_RE` / `TOPIC_SLUG_RE` **before any filesystem path join**.
  - Drive video/audio links emit desktop-jumpable `?t={M}m{S}s` links while displaying `{filename} @ MM:SS` visibly for Android Drive app scrubbing. Supporting `google_drive_audio` unlocks Gemini App Task Mode Pro/Ultra's **3-hour** audio limit (vs. 1-hour Drive video limit).
- **Single Identity Layer (`src/lectura/identity.py`):** Owns single-colon-safe Cloze AST parsing (rejects `{{0::` and `>3` `::` parts), canonical Cloze anchor normalization, 5-kind timestamp-free 16-char GUIDs, `M:SS`/`MM:SS`/`HH:MM:SS` timestamp parser, Windows-safe slugger (`CON`..`LPT9`, max 50 chars), and `MAX_PATH` length guard.
- **Locking, Atomic Commits & Immutable Content-Hashed Caches (`src/lectura/cache.py`):**
  - Exclusive `FileLock(state/.lectura.lock)` protects all state mutations across `watch`, `sync`, `ingest`, `grab`, `approve`, `export`, and `grab-synth`.
  - Caches live at `cache/{source_id}__{schema_version}__{engine_slug}__{sha8}.json` and are strictly immutable once created; re-extraction creates a new `{sha8}` file and updates `ManifestEntry.active_cache_path`. Late transcripts NEVER downgrade `VALIDATED`/`EXPORTED`.
  - Orthogonal flags on `ManifestEntry` (`needs_visual_review`, `visual_review_reason`, `pending_repair`) keep valid study cards exportable alongside pending repair/visual reviews.
- **Sync Bridge & Platform Realities (Windows 11 + Android):**
  - **Hands-free Android → PC Queue Loop:** `DriveAutomation.gs` normalizes URLs pasted in Android Sheets, scans `videos/` + `audio/` using Advanced **Drive API v3** (`videoMediaMetadata.durationMillis`, batching, `LockService`), keeps archives in `archive/` outside `inbox/`, converts Google Docs in `inbox/` AND `transcripts/` without self-collision, and mirrors `queue.csv` + `notebooklm_docs/`. `sync.py` auto-ingests `queue.csv` before scanning `inbox/` and extensionless `ai_studio_dir` chats (2-poll debounce + `WinError 32` retry + `stat` cache).
  - **Obsidian Mobile Sync Bridge:** Android Obsidian Mobile cannot directly mount Google Drive; users pair Android with **FolderSync**, **DriveSync**, **Syncthing**, or **Obsidian Sync**. When `obsidian_vault_dir` is set, Lectura copies linked transcripts (`_transcripts/`) and syntheses (`_synthesis/`) inside the vault so cross-drive (`C:` vs `G:`) relative links never break.
  - **NotebookLM 1-Click Refresh Bridge:** NotebookLM only 1-click refreshes native Google Docs/Slides, not `.md` files. `DriveAutomation.gs` mirrors `notebooklm/*.md` into `notebooklm_docs/` Google Docs preserving Doc IDs so NotebookLM refreshes in 1 click.
  - **Anki Primary Sync Guidance:** AnkiConnect `addNote` generates random internal Anki GUIDs (cannot set CSV Col-1 GUIDs). Both CSV and AnkiConnect embed `lectura_guid::{guid}` in tags, and AnkiConnect matches on `tag:lectura_guid::{guid}` — use **AnkiConnect as primary** when syncing live, or import CSVs first then AnkiConnect upserts seamlessly without duplicating.
- **High-Performance AnkiConnect & Offline Outbox:** Normalizes `localhost` → `127.0.0.1` (eliminating Windows IPv6 `::1` stalls), prefetches all existing `tag:lectura_guid::*` notes in **2 calls**, skips unchanged cards, preserves user tags (`marked`, `leech`) via `addTags`/`removeTags`, calls `changeDeck` on topic changes, batches ops via `addNotes`/`multi`, and queues failures into `state/anki_pending.json` without aborting file exports.
- **Clinical Grounding, Tag Safety & Conflict Guard:** Strips LLM-injected `lectura_guid::*`/`needs_review` tags; adds `ComparisonRow.evidence_quote`; auto-quarantines visual-modality cards when `needs_visual_review = true`; replaces shared checklists with per-lecture `review/{source_id}_quarantine.md` (with conflict-copy scanning & broken-Cloze mobile approval guard); surfaces contradictory clinical cutoffs/doses across lectures in `review/conflicts.md`; and keeps `notebooklm.include_transcripts = false` by default.

---

## 3. Target Repository Layout

```text
lectura/
├── AGENTS.md                       # Level-1 execution contract & security guardrails
├── START_HERE.md                   # Windows + Android + Drive setup & 3-session agent prompts
├── lectura.toml.example            # Exact 1:1 config template (extra="forbid", 6 sections, 35 keys)
├── pyproject.toml                  # pydantic>=2.7, typer, rich, pyyaml>=6.0 + assets package data
├── README.md                       # Complete residency runbook matching `lectura --help`
├── scripts/
│   ├── DriveAutomation.gs          # Copy/mirror of src/lectura/assets/DriveAutomation.gs
│   └── STUDIO_AND_TASK_PROMPTS.md  # Gemini Task SKILL.md prompts, AI Studio Neon/Hydrogen/Synth & Schema 1.0
├── tasks/
│   ├── plan.md                     # Authoritative specification (this document)
│   └── todo.md                     # 10 right-sized tasks (<=5 files each) across 3 checkpoints
├── src/lectura/
│   ├── __init__.py
│   ├── assets/
│   │   └── DriveAutomation.gs      # Packaged Google Apps Script loaded via importlib.resources
│   ├── config.py                   # LecturaConfig (tomllib, extra="forbid", 35 keys)
│   ├── schemas.py                  # Flat Schema 1.0 LectureStudyPack, const/ref-free JSON Schema, state models
│   ├── identity.py                 # 4-source IDs, SOURCE_ID_RE guard, Cloze AST, 5-kind GUIDs, Windows slugger
│   ├── cache.py                    # FileLock, os.replace(), write_if_changed(), Cache/Manifest/Approvals/Session/Outbox stores
│   ├── ingest.py                   # .md, .txt, queue.csv (duration_sec), Drive URLs, --section-tag, hardened yt-dlp
│   ├── studio_kit.py               # Gemini Task zips (SKILL.md + schema.json), AI Studio templates, DriveAutomation.gs
│   ├── sync.py                     # queue.csv auto-ingest, non-recursive inbox debounce, cached AI Studio chats, repair loop
│   ├── validator.py                # 5-kind clinical linter, tag sanitizer, per-lecture mobile checklists, kind-aware approve
│   ├── clipboard.py                # Stdlib ctypes CF_UNICODETEXT Win32 Unicode clipboard + cross-platform fallback
│   ├── doctor.py                   # `lectura doctor` preflight diagnostics (mounts, AnkiConnect, notetypes, yt-dlp)
│   ├── cli.py                      # Unified Typer CLI (init-studio, doctor, ingest, next, grab, sync, watch, approve, export, report, synth-prompt, grab-synth, status)
│   └── exporters/
│       ├── __init__.py
│       ├── core.py                 # active_cache_path, --topic filter, anchor-level approvals, Clean-Wins + secondary GUIDs, 4-source links, clinical conflict detector
│       ├── anki.py                 # Headerless 6-col CSVs (_Quarantine subdeck) + batched AnkiConnect v6 + offline outbox
│       ├── remnote.py              # Single-pass compiled regex AST-first sanitizer across all fields, >>1. / >-1., >>>, >>, >-
│       └── markdown.py             # Obsidian vault-mirrored notes + _index.md + conflicts.md + NotebookLM 400k + out/dashboard.html
└── tests/
    ├── fixtures/                   # sample_notes.md, sample_queue.csv, sample_aistudio_chat.json
    ├── test_config_and_schemas.py
    ├── test_identity_and_cache.py
    ├── test_ingest.py
    ├── test_studio_kit_and_sync.py
    ├── test_validator_and_approvals.py
    ├── test_export_core.py
    ├── test_anki_exporter.py
    ├── test_remnote_exporter.py
    ├── test_markdown_exporter.py
    └── test_cli_and_e2e.py
```

---

## 4. Configuration Contract (`src/lectura/config.py`)

Loaded via stdlib `tomllib` from optional `lectura.toml` (safe built-in defaults if absent) and merged with CLI flags. Every sub-model uses `model_config = ConfigDict(extra="forbid")`:

- **`WorkspaceConfig` (`[workspace]`, 12 keys):**
  `drive_root: str = ""`, `ai_studio_dir: str = ""`, `ai_studio_title_prefix: str = "[Lectura]"`, `inbox_dir: str = "inbox"`, `archive_dir: str = "archive"`, `transcripts_dir: str = "transcripts"`, `review_dir: str = "review"`, `notebooklm_dir: str = "notebooklm"`, `obsidian_vault_dir: str = ""`, `watch_interval_sec: int = 30` (`>= 5`), `auto_export_on_sync: bool = True`, `auto_sync_ankiconnect_on_watch: bool = False`.
- **`StudioConfig` (`[studio]`, 6 keys):**
  `default_extractor_model: str = "gemini-4-neon"`, `default_transcriber_model: str = "gemini-4-hydrogen"`, `thinking_level: Literal["low", "medium", "high", "xhigh"] = "high"`, `output_language: str = "English"`, `max_clozes_per_lecture: int = 35` (`>= 1`), `max_vignettes_per_lecture: int = 12` (`>= 1`).
- **`TaxonomyConfig` (`[taxonomy]`, 3 keys):**
  `strict: bool = False`, `default_buckets: list[str]` (14 Neurology defaults matching `lectura.toml.example`), `aliases: dict[str, str]`.
- **`AnkiConfig` (`[anki]`, 8 keys):**
  `deck_root: str = "Neurology"`, `cloze_notetype: str = "Cloze"`, `basic_notetype: str = "Basic"`, `include_localization_cards: bool = False`, `include_protocol_cards: bool = True`, `ankiconnect_url: str = "http://127.0.0.1:8765"` (`http` scheme + host strictly in `{"127.0.0.1", "localhost", "::1"}`), `ankiconnect_auto_sync: bool = False`, `ankiconnect_batch_size: int = 50` (`>= 1`).
- **`RemNoteConfig` (`[remnote]`, 2 keys):**
  `use_extra_card_detail: bool = True`, `per_lecture_files: bool = False`.
- **`NotebookLMConfig` (`[notebooklm]`, 4 keys):**
  `bundle_word_cap: int = 400000` (`10_000 <= cap <= 500_000`), `include_qa: bool = False`, `include_transcripts: bool = False`, `mirror_to_google_docs: bool = True`.
- **`LecturaConfig`:** nests all 6 sub-configs with `Field(default_factory=...)` (exact 35 keys total).

---

## 5. Canonical Data Contracts (`src/lectura/schemas.py`)

- **`SCHEMA_VERSION = "1.0"`**
- **Strict Gemini Flatness & Inlining Rules (verified in Task 1A):**
  1. Zero `anyOf`/`oneOf` (zero `X | None` fields), zero `minItems`/`maxItems`, 100% properties present in `required` across every Gemini-facing model.
  2. With `$ref` dereferenced, **max object nesting depth `<= 2`** (root object -> arrays of flat objects containing only primitives or `list[str]`).
  3. `inlined_study_pack_json_schema()` emits zero `$defs`, zero `$ref`, **zero `"const"`** (rewrites to `"enum": ["1.0"]`), and strips unsupported JSON Schema metadata (`title`, `default`, `additionalProperties`).

### Shared Literal Enums (Gemini-Facing)
- `SourceKind = Literal["youtube_url", "google_drive_video", "google_drive_audio", "local_file"]`
- `SourceModality = Literal["narration", "slide_text", "neuroimaging", "eeg_emg", "table_diagram", "combined"]`
- `VisualType = Literal["neuroimaging", "eeg_emg", "slide_table", "pathway_diagram", "algorithm"]`
- `ConfidenceLevel = Literal["high", "medium", "needs_verify"]`

### Gemini-Facing Models
*(No defaults on Gemini fields so Pydantic marks all fields `required`; document `""`/`[]` emptiness via `Field(description=...)`.)*
- **`OutlineSection`:** `timestamp: str`, `heading: str`, `key_points: list[str]`
- **`LocalizationChain`:** `syndrome_or_presentation: str`, `affected_structures: str`, `neuraxis_level: str`, `vascular_or_anatomic_correlate: str`, `key_rule_in_out: str`, `evidence_quote: str`, `timestamp: str`, `tags: list[str]`, `confidence: ConfidenceLevel`
- **`OrderedProtocol`:** `title: str`, `trigger_context: str`, `steps: list[str]`, `evidence_quote: str`, `timestamp: str`, `tags: list[str]`, `confidence: ConfidenceLevel`
- **`ComparisonRow`:** `table_group: str`, `entity: str`, `localization_or_mechanism: str`, `hallmark_features: str`, `workup_and_imaging: str`, `management_and_pitfalls: str`, `evidence_quote: str`, `source_modality: SourceModality`, `timestamp: str`, `confidence: ConfidenceLevel`
- **`VisualAnchor`:** `timestamp: str`, `visual_type: VisualType`, `summary: str`, `needs_highres_zoom: bool`
- **`ClozeItem`:** `cloze_text: str`, `extra_detail: str`, `evidence_quote: str`, `source_modality: SourceModality`, `timestamp: str`, `linked_visual_timestamp: str`, `tags: list[str]`, `confidence: ConfidenceLevel`
- **`VignetteQA`:** `stem: str`, `question: str`, `answer: str`, `localization_and_rationale: str`, `evidence_quote: str`, `source_modality: SourceModality`, `timestamp: str`, `linked_visual_timestamp: str`, `tags: list[str]`, `confidence: ConfidenceLevel`
- **`LectureStudyPack`:** `schema_version: Literal["1.0"]`, `source_kind: SourceKind`, `source_id: str`, `source_filename: str`, `title: str`, `speaker: str`, `topic_bucket: str`, `executive_summary: str`, `needs_visual_review: bool`, `visual_review_reason: str`, `outline: list[OutlineSection]`, `clinical_rules_cutoffs_and_trials: list[str]`, `localization_chains: list[LocalizationChain]`, `ordered_protocols: list[OrderedProtocol]`, `comparison_table: list[ComparisonRow]`, `visual_anchors: list[VisualAnchor]`, `clinical_pearls_and_pitfalls: list[str]`, `cloze_items: list[ClozeItem]`, `vignette_qas: list[VignetteQA]`

### Local State Models (NOT Sent to Gemini)
- **`LectureStatus` (Enum):** `PENDING`, `TRANSCRIBED`, `REPAIR_NEEDED`, `VALIDATED`, `EXPORTED`, `FAILED_PERMANENT`.
- **`ManifestEntry`:** `source_id: str`, `source_kind: SourceKind`, `canonical_url: str = ""`, `drive_file_id: str = ""`, `source_filename: str = ""`, `local_path: str = ""`, `playlist_index: int`, `label: str = ""`, `section_tag: str = ""`, `duration_sec: int | None = None`, `status: LectureStatus = LectureStatus.PENDING`, `needs_visual_review: bool = False`, `visual_review_reason: str = ""`, `pending_repair: bool = False`, `active_engine: Literal["", "ai_studio", "gemini_task", "manual_json"] = ""`, `active_model: str = ""`, `active_cache_path: str = ""`, `transcript_path: str = ""`, `repair_prompt_path: str = ""`, `error: str = ""`, `validation_warnings: list[str] = Field(default_factory=list)`, `imported_at: str = ""`, `last_exported_at: str = ""`.
- **`ApprovalRecord` (`state/approvals.yaml`):** `guid: str`, `item_kind: Literal["cloze", "vignette", "protocol", "localization", "comparison"]`, `anchor_key: str`, `decision: Literal["approved", "rejected"]`, `override_text: str = ""`, `override_extra: str = ""`, `quarantine_reasons: list[str] = Field(default_factory=list)`, `source: Literal["cli", "mobile_checklist"] = "cli"`, `reviewed_at: str`.
- **`CacheEnvelope`:** `schema_version: str`, `prompt_version: str`, `content_sha256: str`, `source_engine: Literal["ai_studio", "gemini_task", "manual_json"]`, `model: str`, `imported_at: str`, `origin_file: str = ""`, `pack: LectureStudyPack`.
- **`SessionState` (`state/session.json`):** `active_source_id: str = ""`, `last_sync_at: str = ""`, `processed_inbox_hashes: dict[str, str] = Field(default_factory=dict)`, `inbox_stat_candidates: dict[str, list[int]] = Field(default_factory=dict)`, `ai_studio_stat_cache: dict[str, str] = Field(default_factory=dict)`, `checklist_hashes: dict[str, str] = Field(default_factory=dict)`, `last_approvals_digest: str = ""`.
- **`AnkiOutboxEntry` & `AnkiOutboxState` (`state/anki_pending.json`):** `pending: bool = False`, `last_attempt_at: str = ""`, `last_error: str = ""`, `topic_filter: str = ""`, `pending_guids: list[str] = Field(default_factory=list)`, `auto_sync: bool = False` (plus serialized `ExportedAnkiNote` items needed for retry when Anki Desktop opens).

---

## 6. Identity, Links, Quarantine, Clinical Conflicts & Exporter Contracts

### 6.1 Deterministic Anchor GUIDs, Tag Hygiene & Per-Lecture Checklists (`identity.py`, `validator.py`)
Every GUID is `SHA-256(f"{source_id}|{item_kind}|{normalized_anchor_key}{collision_suffix}")[:16]`. `normalized_anchor_key` lowercases, collapses whitespace, trims punctuation edges, and NEVER includes timestamps or rationale prose. Duplicate anchors within the same lecture get `#2`, `#3` collision suffixes deterministically.

| `item_kind` | Source Model | `anchor_key` (Immutable) | Quarantine, Disambiguation & Override Support |
|---|---|---|---|
| `cloze` | `ClozeItem` | Canonical Cloze text (normalized answers/indices) | `anki_quarantine_cloze.csv`, RemNote `>-`, `{source_id}_quarantine.md`; Cloze-validated `--override-text` |
| `vignette` | `VignetteQA` | `f"{stem} \|\| {question}"` | `anki_quarantine_basic.csv`, RemNote `>-`, `{source_id}_quarantine.md`; `--override-text` -> `answer` |
| `protocol` | `OrderedProtocol` | `f"{title} \|\| {trigger_context}"` | `anki_quarantine_basic.csv`, RemNote `>-1.`, `{source_id}_quarantine.md`; `--override-text` -> joined steps |
| `localization` | `LocalizationChain` | `f"{syndrome_or_presentation} \|\| {neuraxis_level}"` | `anki_quarantine_basic.csv` (opt-in), RemNote `>-`, `{source_id}_quarantine.md` |
| `comparison` | `ComparisonRow` | `f"{table_group} \|\| {entity}"` | Flagged in Obsidian table, excluded from NotebookLM, `{source_id}_quarantine.md` |

- **Tag Sanitization:** Both `validator.py` and `anki.py` strip case-insensitive `lectura_guid::*` and `needs_review` tokens from LLM-generated `tags`.
- **Visual-Review Auto-Quarantine:** When `pack.needs_visual_review` is `true`, items with `source_modality in {"neuroimaging", "eeg_emg", "slide_text", "table_diagram"}` automatically downgrade to `confidence = "needs_verify"` (`visual_review_required`).
- **Per-Lecture Mobile Checklists:** Emit `review/{source_id}_quarantine.md` (not one shared global file). Before rewriting, fold checked `[x] APPROVE <guid>` / `[x] REJECT <guid>` boxes (including Drive/FolderSync `*conflict*` copies); block mobile `[x] APPROVE` on Clozes flagged `broken_cloze_syntax` unless a valid CLI `override_text` exists; preserve existing CLI overrides; skip byte-identical writes.

### 6.2 4-Source Link Formatter (`exporters/core.py`)
- **`youtube_url`:** Validate `^[A-Za-z0-9_-]{11}$` → `https://www.youtube.com/watch?v={yt_id}&t={seconds}s`.
- **`google_drive_video` & `google_drive_audio`:** Validate `^[A-Za-z0-9_-]{10,64}$` → `https://drive.google.com/file/d/{file_id}/view?t={t_hms}` with visible `{filename} @ {MM:SS}` label (Android Drive ignores `?t=` but displays exact timestamp to scrub to).
- **`local_file`:** Plain text `[Local: {Path(local_path).name} @ {MM:SS}]` with zero `href`.

### 6.3 Cross-Lecture Clinical Conflict & Guideline Drift Detector (`exporters/core.py`, `markdown.py`)
- Deterministically extracts normalized `(entity/drug, numeric_value + unit)` pairs from clean + approved items across lectures (e.g., TNK `0.25 mg/kg` vs alteplase `0.9 mg/kg`, SBP `<185/110` vs `<180/105`, IV tPA `4.5 h` window).
- When two lectures cite differing numeric values or units for the same clinical drug/entity, emits structured `ClinicalConflict` records rendered in `review/conflicts.md` and surfaced on `_index.md` + `out/dashboard.html`.

### 6.4 Anki Headerless 6-Column CSV & Batched AnkiConnect v6 (`exporters/anki.py`)
- **CSV Format:** UTF-8 **without BOM**, `lineterminator="\n"`, Anki directives (`#separator:comma`, `#html:true`, `#guid column:1`, `#notetype column:2`, `#deck column:3`, `#tags column:6`), **NO column header row**, strictly 6 columns (`guid, notetype, deck, front_or_text, back_or_extra, tags`).
- **Decks & Safety:** Active clean/approved CSVs write to `{deck_root}::{topic_bucket}` (and `::Protocols` / `::Localization`); quarantined CSV cards route to **`{deck_root}::_Quarantine::{topic_bucket}`**. Localization fronts append `[{neuraxis_level}]` to prevent duplicate-front import rejections. Every row embeds `lectura_guid::{guid}`.
- **High-Performance AnkiConnect v6 + Outbox (`--ankiconnect`):**
  1. Normalize `localhost` → `127.0.0.1` (after validating loopback host `127.0.0.1`/`localhost`/`::1`).
  2. Global prefetch via **2 requests**: `findNotes("tag:lectura_guid::*")` + `notesInfo(noteIds)`. Map both primary `guid` and Clean-Wins `secondary_guids` to existing note IDs.
  3. Skip unchanged notes via content+tag+deck diffing. For changed existing notes, preserve non-Lectura user tags (`marked`, `leech`, etc.) via `addTags`/`removeTags`, call `changeDeck` if deck changed, and batch `updateNoteFields` inside `multi`. Batch new notes via `addNotes` (`ankiconnect_batch_size = 50`). Never push `needs_verify` cards; never delete notes.
  4. On connection failure, write `state/anki_pending.json` instead of crashing CSV/Obsidian/NotebookLM exports, and automatically retry/flush on subsequent `sync`/`watch`/`export --ankiconnect`.

### 6.5 RemNote 4-Step Single-Pass Full-Delimiter Pipeline (`exporters/remnote.py`)
1. Parse Cloze AST via `identity.parse_cloze_ast()` FIRST (never regex raw text).
2. Run ONE **single-pass precompiled regex** (`|`.join `re.escape` sorted descending by length) matching ALL official RemNote card delimiters:
   `;;>1.`, `;<<1.`, `;;<1.`, `;>>1.`, `:<<1.`, `:>>1.`, `::>1.`, `::<1.`, `;;>A)`, `;>>A)`, `;;<A)`, `;<<A)`, `:<<A)`, `>>1.`, `<<1.`, `<>1.`, `>-1.`, `::1.`, `:>1.`, `:<1.`, `:-1.`, `;>1.`, `;<1.`, `;;1.`, `;-1.`, `>>A)`, `<<A)`, `<>A)`, `>-A)`, `::A)`, `:A>`, `:>A)`, `:<A)`, `:-A)`, `;>A)`, `;<A)`, `;;A)`, `;-A)`, `>>>`, `<<<`, `>>=`, `<><`, `:::`, `;;;`, `;;>`, `;<<`, `;;<`, `;>>`, `:<<`, `==`, `>>`, `<<`, `<>`, `>-`, `::`, `;;`, `:>`, `:<`, `:-`, `;>`, `;<`, `;-`, plus stray `{{`, `}}`, `{({`, `})}`, mapping to **non-recombining ASCII tokens** (`=`, `->`, `<-`, `(gt)`, `(lt)`, `:`, `;`, etc.) and flattening newlines per segment. Apply across **ALL exported text fields**.
3. Reassemble Clozes, **omitting `{({})}` when hint is empty**.
4. Render strict 2-space outlines (`>>>`, `>>1.`, `>>`, `>-` / `>-1.` multi-line quarantine, Lecture 2 dup refs). Verify sanitizer idempotency in tests.

### 6.6 Obsidian Vault Mirroring, NotebookLM & Offline Dashboard (`exporters/markdown.py`)
- **Obsidian:** Serialize frontmatter via `yaml.safe_dump()`, copy linked transcripts & syntheses inside `obsidian_vault_dir` (`_transcripts/{source_id}_transcript.md`, `_synthesis/{topic}_master.md`) so cross-drive (`C:` vs `G:`) & Android mobile links resolve locally, prune ONLY Lectura-managed notes (`lectura_managed: true`), guard Windows `MAX_PATH`, and emit `_index.md` + `review/conflicts.md`.
- **NotebookLM:** Clean + approved items only; `include_transcripts = false` by default; omit unverified `clinical_rules_cutoffs_and_trials`/`clinical_pearls_and_pitfalls`/`executive_summary` when `needs_visual_review = true`; split lectures `> bundle_word_cap` without losing content; prune empty/stale `_pNN.md` parts; emit `prompts.md`.
- **Offline HTML Report (`lectura report`):** Self-contained `out/dashboard.html` (zero external CDN requests) showing coverage by neurology subspecialty, quarantine backlog, visual-review queue, clinical conflicts, and Anki/RemNote card yield.

---

## 7. End-to-End Execution Algorithm

```text
STAGE 1 — ZERO-API CAPTURE, STUDIO/TASK SYNC, CONFLICT GUARD & QUARANTINE
==============================================================================
STEP 1.1: SETUP & PREFLIGHT (`init-studio`, `doctor`)
  - `init-studio`: package `lecture-extractor.zip` (SKILL.md + schema.json), `lecture-transcriber.zip`,
    AI Studio Neon/Hydrogen/Synthesis prompts, const-free `neon_schema_inlined.json`, `DriveAutomation.gs`.
  - `doctor`: verify config, Drive folders, stray `.gdoc`, AnkiConnect loopback + note-type fields, `yt-dlp`.

STEP 1.2: UNIVERSAL INGEST (`ingest.py`)
  - Accept `--input` (.md outside code blocks, .txt, `queue.csv` with `duration_sec`), positional URLs
    (YouTube + multi-account Drive video/audio links) with `--section-tag`, `--stdin`, `--local-video`,
    and hardened `--expand-playlists`. Preserve exact case IDs & monotonic `playlist_index` under FileLock.

STEP 1.3: LOCKED SYNC & DEBOUNCED WATCH (`sync.py`, `cli.py`)
  - Interactive: `lectura next` (3-source/4-source aware) -> AI Studio / Task Mode -> `grab` (Win32 Unicode ctypes / --file / --stdin).
  - Automated Drive `sync` / `watch` (inside `FileLock(state/.lectura.lock)`):
      1) Fold `queue.csv` updates (creating entries + capturing `duration_sec`).
      2) Fold checked checkboxes from `review/{source_id}_quarantine.md` (+ `*conflict*` copies).
      3) Scan non-recursive `inbox/` (2-poll `(mtime_ns, size)` debounce, warn on `.gdoc`, handle `WinError 32`).
      4) Scan `ai_studio_dir` (extensionless files matching `ai_studio_title_prefix`, `mtime_ns`/`size`-cached, skip `isThought=true`).
      5) Link `transcripts/{source_id}_transcript.md` (never downgrading `VALIDATED`/`EXPORTED`).
      6) Validate incoming JSON packs via `validator.py` -> immutable content-hashed cache; on JSON/Pydantic failure,
         set `pending_repair=true` and write path-safe `review/_repair/{source_id}_repair.txt`.
      7) Auto-export when new packs validate, `approvals.yaml` digest changed, or `state/anki_pending.json` has queued items.

STEP 1.4: CLINICAL LINTER & QUARANTINE (`validator.py`)
  - Normalize `topic_bucket`, strip spoofed `lectura_guid::*`/`needs_review` tags, lint all 5 item kinds
    (incl. `ComparisonRow.evidence_quote`, canonical Cloze AST, `<= duration_sec`, `needs_visual_review` auto-quarantine).
  - Update per-lecture `review/{source_id}_quarantine.md` (write-if-changed, read-before-write).

STAGE 2 — OFFLINE EXPORTERS, BATCHED ANKICONNECT, DASHBOARD & SYNTHESIS
==============================================================================
STEP 2.1: SHARED EXPORT CORE (`exporters/core.py`)
  - Load `VALIDATED`/`EXPORTED` entries via `active_cache_path`, apply optional `--topic` filter.
  - Overlay `approvals.yaml` (preserving `secondary_guids` & anchor-level `rejected`), Clean-Wins dedup,
    4-source link formatter, and cross-lecture clinical conflict detector (`review/conflicts.md`).

STEP 2.2: PARALLEL EXPORTERS (`anki.py`, `remnote.py`, `markdown.py`)
  - Anki: headerless 6-col UTF-8 CSVs (`_Quarantine` subdeck) + batched AnkiConnect v6 + `state/anki_pending.json` outbox.
  - RemNote: 4-step single-pass full-delimiter outlines grouped by topic or `--per-lecture`.
  - Obsidian: vault-mirrored notes + `_index.md` MOC + `conflicts.md`; NotebookLM: 400k safe bundles + `prompts.md`.
  - Report & Synthesis: `lectura report` -> `out/dashboard.html`; `synth-prompt` (via `core.py`) -> `grab-synth`.
```

---

## 8. Dependency Graph & 3-Checkpoint Parallelization Map

```text
Phase 1: Foundation, Shared Identity & Universal Ingestion
  Task 1A: Scaffold (with assets/) + Strict 35-Key LecturaConfig + Flat Schema 1.0 & Const-Free Inlining
    └─> Task 1B: Shared identity.py (Path-Safe 4-Source IDs, Cloze AST, 5-Kind GUIDs) + Locked Atomic Stores
          └─> Task 2:  Universal Ingestor (YouTube, Multi-Account Drive Video/Audio, queue.csv, Hardened yt-dlp)
                ── CHECKPOINT 1 ──

Phase 2: Studio/Task Kit, Drive Sync, Clinical Safety & Export Core
  Task 3:  Studio/Task Kit Generator (Zips + schema.json + DriveAutomation.gs) + Debounced Sync & Repair Loop
    └─> Task 4A: Clinical Grounding Linter (All 5 Kinds, Tag Guard) & Per-Lecture Mobile Quarantine Checklists
          └─> Task 4B: Shared Export Core (`--topic`, Anchor Approvals, Clean-Wins + Secondary GUIDs, Conflict Detector)
                ── CHECKPOINT 2 ──

Phase 3: Parallel Exporters, AnkiConnect, Diagnostics, Dashboard & Unified CLI
  ├── Task 5 [PARALLEL]: Headerless Anki 6-Col CSVs + Batched Loopback AnkiConnect v6 + Offline Outbox
  ├── Task 6 [PARALLEL]: RemNote Markdown Exporter (Single-Pass Full-Delimiter Sanitizer & Idempotency)
  └── Task 7 [PARALLEL]: Obsidian Vault Mirrors, Conflicts, Safe NotebookLM 400k Bundler & HTML Dashboard
        └─> Task 8:  Preflight `doctor.py`, Win32 `clipboard.py`, Unified Typer CLI, Full E2E Suite & `README.md`
              ── CHECKPOINT 3 (Complete) ──
```

---

## 9. Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Gemini Task Mode omits JSON keys or saves Google Doc pointer | High | Full Schema `1.0` contract embedded inside `lecture-extractor/SKILL.md` + `schema.json` in zip; `DriveAutomation.gs` converts inbox/transcript Docs without self-collision; `sync.py` detects `.gdoc` and emits repair prompts. |
| Apps Script 6-min timeout or >500 MB misrouting Drive videos | High | `LockService`, cached folder IDs, 25-row batch flush, 4.5-min time guard, and Advanced Drive API v3 `videoMediaMetadata.durationMillis` routing (>58 min video -> AI Studio; <=3h audio -> Task Mode). |
| Shared quarantine checklist merge conflicts / AnkiConnect offline crash | High | Per-lecture `review/{source_id}_quarantine.md` with `*conflict*` folding & write-if-changed; AnkiConnect failures write `state/anki_pending.json` outbox without failing CSV/Obsidian/NotebookLM exports. |
| LLM tags spoof `lectura_guid::` or AI Studio rejects `"const"` | Critical | Strip `lectura_guid::*`/`needs_review` on ingest/validate/export; `inlined_study_pack_json_schema()` strips `$defs`/`$ref`/`"const"` (`enum: ["1.0"]`). |
| Contradictory drug doses or unverified transcripts in NotebookLM | High | Deterministic `review/conflicts.md` detector across lectures; `notebooklm.include_transcripts = false` default + visual-review free-text safety gate. |
| Cross-drive Windows links (`C:` vs `G:`) or Android Obsidian Drive mounting | Medium | Mirror `_transcripts/` & `_synthesis/` inside `obsidian_vault_dir`; document Android FolderSync/DriveSync/Syncthing setup clearly. |
| Windows `localhost` IPv6 stall & AnkiConnect N+1 HTTP storm | Medium | Normalize `localhost -> 127.0.0.1`, 2-call global prefetch, diff-skip unchanged notes, preserve user tags via `addTags`/`removeTags`, batch with `addNotes`/`multi`. |

---

## 10. Out of Scope (Deferred — V2 Backlog)

- **Gemini Developer API / Interactions API batch runner** (optional future unattended API backend; zero changes needed to Stage 2 exporters).
- **Automated `ffmpeg` slide/MRI frame screenshot capture for Anki Image Occlusion** (keeps `ffmpeg` out of V1 runtime requirements).
- **Direct Google Drive OAuth client inside Python** (V1 keeps zero Google OAuth credentials in Python, relying on Google Drive for Desktop + zero-API `DriveAutomation.gs`).
- **Android Termux / native mobile CLI packaging** (Android workflow uses Gemini App + FolderSync/Obsidian Mobile + AnkiDroid + NotebookLM via Google Drive).
