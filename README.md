# Lectura

**Zero-Gemini-API local-first lecture study compiler for Windows 11 and Android.**

Lectura turns neurology and medical residency lectures (YouTube URLs, Google Drive videos, Google Drive audio recordings, and local media) into grounded **Schema `1.0`** structured study packs extracted manually or via Google AI Studio (**Neon** / **Hydrogen**) and Gemini App **Task Mode** Skills — with zero Gemini API keys or paid API calls in Python.

From one immutable local cache, Lectura compiles synchronized, citation-linked study outputs across:
- **Anki Desktop & AnkiDroid** (headerless 6-column CSVs + batched loopback **AnkiConnect v6** upsert with offline `state/anki_pending.json` outbox and automatic `_Quarantine` routing)
- **RemNote** (single-pass full-delimiter sanitizer + Cloze AST formatter supporting `>>1.`, `>-1.`, `>>>`, `>> `, duplicate `>-` references, and `#[[Extra Card Detail]]`)
- **Obsidian Desktop & Mobile** (vault-internal `_transcripts/` and `_synthesis/` mirrors for cross-drive & Android safety, `yaml.safe_dump()` managed pruning, `_index.md` MOC, and `review/conflicts.md` clinical conflict detector)
- **NotebookLM** (`<= 400k`-word curated topic bundles defaulting to `include_transcripts = false`, withholding unverified visual-review free text, plus `prompts.md`)
- **Offline HTML Dashboard** (`out/dashboard.html`, zero external network/CDN calls)

---

## Quickstart

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"

cp lectura.toml.example lectura.toml
lectura init-studio
lectura doctor --no-ankiconnect
```

Configure `lectura.toml` to point `workspace.drive_root` to your synced Google Drive folder (for example `G:/My Drive/Lectura` on Windows), `workspace.ai_studio_dir` to your synced `Google AI Studio` folder, and `workspace.obsidian_vault_dir` to your Obsidian vault.

---

## Android APK (Standalone Native App — Recommended on Phone)

Install **Lectura (`com.lectura.app`, Android 8.0+ / API 26–35)** directly on your Android phone with **zero `INTERNET` permission** and **no Python/Termux needed**:

- **Install on phone:** Download `lectura-android.apk` from [GitHub Releases](https://github.com/N-code-PPP/lectura/releases) or build locally from source with Android SDK 35:
  ```bash
  bash android/build_apk.sh   # outputs signed android/build/lectura-android.apk
  ```
- **Share Sheet ingest:** Share any YouTube or Google Drive lecture link from YouTube/Drive/Chrome straight into **Lectura** (`ACTION_SEND`).
- **Audio-First & Timestamp Period Prompt Builder:** Pick an extraction mode (`Audio Only`, `Audio + Slide PDF`, `YouTube Low-Res`, or `Hydrogen Transcript`), choose a start–end timestamp period (or 1-tap `Full` / `0–1h` / `1–2h` / `2–3h` / `0–45m` / `+Next` presets) with YouTube `@ Start` jump links, generate a tailored AI Studio prompt, and merge multi-segment imports (with optional `+HH:MM:SS` timestamp shift for trimmed audio clips).
- **Offline full compiler in Java core ([`android/`](android/)):**
  - Generates identical 5-kind SHA-256 GUIDs, single-pass RemNote exports, 6-col Anki CSVs, Obsidian vault notes, word-capped NotebookLM bundles, Clinical Conflicts detection, and offline `dashboard.html` (verified by cross-language parity tests in `tests/test_android_parity.py`).
  - Bundles all 8 `studio_kit/` files (`lecture-extractor.zip`, `lecture-transcriber.zip`, `neon_schema_inlined.json`, prompts, `DriveAutomation.gs`) inside the APK for 1-tap share or save.
  - Supports Android **Storage Access Framework (SAF)** folder linking (`Choose Folder`) for two-way sync with **FolderSync / DriveSync / Syncthing / Obsidian Mobile**.

---

## Android Termux (Phone-Only CLI Alternative)

Run the entire Lectura CLI (`sync`, `export`, `report`, `grab`, `next`) directly on Android inside [Termux (F-Droid)](https://f-droid.org/packages/com.termux/):

```bash
pkg update -y && pkg install -y git && git clone https://github.com/N-code-PPP/lectura.git ~/lectura && bash ~/lectura/scripts/install_termux.sh
```

> **Private Repository Auth:** When cloning your private repo from Android, authenticate once with a GitHub Personal Access Token (`git clone` password prompt) or install `gh` (`pkg install -y gh && gh auth login`).

What `scripts/install_termux.sh` sets up automatically:
- Installs Termux dependencies (`python`, `git`, `termux-api`, prebuilt `python-pydantic` / `python-pyyaml` when available, falling back to `rust` if needed) and creates `.venv` + global `lectura` wrapper in `$PREFIX/bin`.
- Creates Android shared storage folders under `Internal Storage/Lectura/`, `Internal Storage/GoogleAIStudio/`, and `Internal Storage/Documents/LecturaVault/` and writes `~/lectura/lectura.toml` (only if not already present).
- Generates Studio/Task artifacts and copies them to **`Internal Storage/Lectura/studio_kit/`** for easy Android uploads to Gemini App Skills & AI Studio.
- Enables native Android clipboard integration (`termux-clipboard-get` / `termux-clipboard-set` via **Termux:API**) so `lectura next --copy` and `lectura grab` work natively.
- Installs a 1-tap runner **`~/.shortcuts/Lectura-Sync-Export.sh`** (`scripts/termux_sync_and_export.sh`) for **Termux:Widget** that runs `sync --immediate`, `export`, `report`, and mirrors `anki/*.csv`, `remnote/*.md`, and `dashboard.html` into **`Internal Storage/Lectura/exports/`**.

---

## Zero-API Multi-Device Workflow (Windows 11 + Android)

### 1. Ingest Sources & Generate Kit (`init-studio`, `ingest`)
- Run `lectura init-studio` to build ready-to-upload artifacts in `out/studio_kit/`:
  - `lecture-extractor.zip` & `lecture-transcriber.zip` (upload to Gemini App **Skills**)
  - `daily_task_prompt.txt` (mobile Task Mode runner prompt)
  - `aistudio_neon_system.md`, `aistudio_hydrogen_system.md`, `aistudio_synthesis_system.md`
  - `neon_schema_inlined.json` (`$defs`/`$ref`/`const`-free Schema `1.0` JSON for AI Studio Structured Output)
  - `DriveAutomation.gs` (Google Apps Script for Drive queue scanning & Doc conversion)
- Register lectures offline via Markdown notes, `queue.csv`, positional URLs (`--section-tag stroke`), stdin, or local media files:
  ```bash
  lectura ingest "https://www.youtube.com/watch?v=..." --section-tag stroke
  lectura ingest --input lectures.md --expand-playlists
  ```

### 2. Google Drive Automation (`DriveAutomation.gs`)
Deploy `out/studio_kit/DriveAutomation.gs` in Google Apps Script attached to your Lectura Drive folder:
- Scans Drive video (`<= 2 GB`) and Drive audio (`<= 2 GB`, up to 3h supported cleanly in Task Mode) folders into `queue.csv` using Advanced Drive API `videoMediaMetadata.durationMillis`.
- Routes Drive videos **> 58 min** (`> 3480s`) directly to Google AI Studio (`NEEDS_AI_STUDIO`) while keeping Drive audio **<= 3h** and shorter videos on Task Mode.
- Converts Google Doc shortcuts saved into `inbox/` or `transcripts/` into plain `.txt` / `.md` without colliding with `notebooklm_docs/`.
- Mirrors NotebookLM bundles into `notebooklm_docs/` Google Docs (`notebooklm.mirror_to_google_docs = true`).

### 3. Extract via AI Studio or Gemini App Task Mode (`next`, `grab`, `sync`, `watch`)
- **Automated / Drive Sync:** Save raw JSON packs as `{source_id}_pack.txt` in `My Drive/Lectura/inbox/`, transcripts as `{source_id}_transcript.md` in `transcripts/`, or leave `[Lectura]` extensionless chats in `Google AI Studio/` — then run `lectura sync --immediate` or keep `lectura watch` running under `FileLock`.
- **Interactive Clipboard / Stdin:**
  ```bash
  lectura next --copy
  # Paste JSON into clipboard in Windows/macOS/Linux:
  lectura grab --engine ai_studio
  # Or read from file / stdin:
  lectura grab --source-id yt_... --file pack.json --engine gemini_task
  ```
- Truncated or schema-invalid outputs automatically generate safe repair prompts in `review/_repair/{source_id}_repair.txt` without overwriting cached valid outputs.

### 4. Android Two-Way Mobile Review (FolderSync / DriveSync / Syncthing + Obsidian Mobile)
- Sync `My Drive/Lectura/review/` and your Obsidian Vault to Android with **FolderSync**, **DriveSync**, or **Syncthing** (avoid mounting Obsidian directly over Drive's SAF provider).
- Lectura writes per-lecture checklists `review/{source_id}_quarantine.md`. Check `[x] APPROVE <guid>` or `[x] REJECT <guid>` on your phone (or run `lectura approve <guid> --approve/--reject --override-text ...` on desktop); `lectura sync` / `export` folds all checked decisions (including `*conflict*` sync copies) into `state/approvals.yaml`.
- Clozes flagged `broken_cloze_syntax` require a valid CLI `--override-text` before approval.

### 5. Export, AnkiConnect -> AnkiDroid, Conflicts & Topic Synthesis
```bash
# Export all 4 targets + push clean cards to Anki Desktop AnkiConnect & trigger AnkiWeb sync
lectura export --targets anki,remnote,obsidian,notebooklm --ankiconnect --anki-sync

# Filtered export with explicit negation overrides
lectura export --topic stroke,epilepsy --no-remnote-ecd --no-anki-protocols --notebooklm-transcripts

# Offline HTML dashboard (zero external requests)
lectura report

# Multi-lecture verified Neon synthesis workflow
lectura synth-prompt --topic stroke_vascular --copy
lectura grab-synth --topic stroke_vascular --file stroke_master.md
```
- **AnkiConnect v6 resilience:** Normalizes `localhost` -> `127.0.0.1`, globally prefetches `tag:lectura_guid::*` in 2 calls, preserves manual Anki user tags via `addTags`/`removeTags`, and batches new/changed notes. If Anki Desktop is closed, failed pushes queue into `state/anki_pending.json` (without aborting CSV/RemNote/Obsidian/NotebookLM exports) and flush automatically on the next `sync`/`watch`/`export`.

---

## CLI Reference (`lectura --help`)

```text
 Usage: lectura [OPTIONS] COMMAND [ARGS]...

 Lectura — Zero-Gemini-API local-first lecture study compiler.

╭─ Options ────────────────────────────────────────────────────────────────────────────────────────╮
│ --config              -c      <path>  Path to lectura.toml config file.                          │
│ --root                        <path>  Workspace root directory (defaults to CWD).                │
│ --install-completion          <bool>  Install completion for the current shell.                  │
│ --show-completion             <bool>  Show completion for the current shell, to copy it or       │
│                                       customize the installation.                                │
│ --help                        <bool>  Show this message and exit.                                │
╰──────────────────────────────────────────────────────────────────────────────────────────────────╯
╭─ Commands ───────────────────────────────────────────────────────────────────────────────────────╮
│ init-studio   Generate Task Mode skill zips, AI Studio templates, Schema 1.0 JSON, and Apps      │
│               Script.                                                                            │
│ doctor        Run local preflight checks (config, Drive dirs, .gdoc, Obsidian, AnkiConnect,      │
│               yt-dlp).                                                                           │
│ ingest        Ingest YouTube, Google Drive video/audio, queue.csv, Markdown, or local media.     │
│ next          Show the next pending lecture and update active session state.                     │
│ grab          Import a study pack JSON or transcript from --file, --stdin, or clipboard.         │
│ sync          Sync queue.csv, Drive inbox/, extensionless AI Studio chats, transcripts, &        │
│               checklists.                                                                        │
│ watch         Poll Drive inbox, AI Studio chats, checklists, and AnkiConnect outbox under        │
│               FileLock.                                                                          │
│ approve       Approve or reject a quarantined item with optional corrected text override.        │
│ export        Export validated study packs to Anki CSV/AnkiConnect, RemNote, Obsidian, &         │
│               NotebookLM.                                                                        │
│ report        Generate self-contained offline coverage, quarantine, conflict, and yield HTML     │
│               report.                                                                            │
│ synth-prompt  Build verified multi-lecture topic synthesis prompt for Google AI Studio Neon.     │
│ grab-synth    Save a Neon master topic synthesis Markdown and mirror into Obsidian if            │
│               configured.                                                                        │
│ status        Show manifest pipeline status, quarantine queue, conflicts, and outbox summary.    │
╰──────────────────────────────────────────────────────────────────────────────────────────────────╯
```

---

## Development & Verification

```bash
.venv/bin/pytest -v
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy src/lectura
```
