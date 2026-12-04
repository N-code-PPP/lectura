#!/usr/bin/env bash
set -euo pipefail

# Lectura — Zero-API 1-Command Android Termux Installer (Phone-Only or Termux + FolderSync)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_URL="${LECTURA_REPO_URL:-https://github.com/N-code-PPP/lectura.git}"

DO_PKG=1
DO_PIP=1
EXPLICIT_DIR=""
SHARED_ROOT="${LECTURA_SHARED_DIR:-$HOME/storage/shared}"
BIN_DIR="${PREFIX:-$HOME/.local}/bin"
SHORTCUTS_DIR="${TERMUX_SHORTCUTS_DIR:-$HOME/.shortcuts}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --skip-pkg)
      DO_PKG=0
      shift
      ;;
    --no-pip)
      DO_PIP=0
      shift
      ;;
    --dir)
      EXPLICIT_DIR="${2:?--dir requires a path}"
      shift 2
      ;;
    --shared)
      SHARED_ROOT="${2:?--shared requires a path}"
      shift 2
      ;;
    --bin-dir)
      BIN_DIR="${2:?--bin-dir requires a path}"
      shift 2
      ;;
    --help|-h)
      cat <<'USAGE'
Usage: install_termux.sh [OPTIONS]

Options:
  --dir <path>      Target directory for the lectura repository
  --shared <path>   Android shared storage root (default: ~/storage/shared)
  --bin-dir <path>  Directory for the global `lectura` wrapper command
  --skip-pkg        Skip Termux `pkg` package installation and storage setup
  --no-pip          Skip virtualenv creation and `pip install`
  -h, --help        Show this help message
USAGE
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

abs_target_path() {
  local raw="$1"
  local parent
  parent="$(dirname "$raw")"
  mkdir -p "$parent"
  echo "$(cd "$parent" && pwd)/$(basename "$raw")"
}

if [ -n "$EXPLICIT_DIR" ]; then
  REPO_DIR="$(abs_target_path "$EXPLICIT_DIR")"
elif [ -f "$SCRIPT_DIR/../pyproject.toml" ]; then
  REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
else
  REPO_DIR="$(abs_target_path "${LECTURA_DIR:-$HOME/lectura}")"
fi

SHARED_ROOT="$(abs_target_path "$SHARED_ROOT")"
BIN_DIR="$(abs_target_path "$BIN_DIR")"

echo "==> [1/7] Preparing environment in $REPO_DIR"

if [ "$DO_PKG" -eq 1 ]; then
  if command -v pkg >/dev/null 2>&1; then
    echo "==> Updating Termux packages and installing Python/Git/Termux:API toolchain..."
    pkg update -y
    pkg install -y python git termux-api libyaml clang make binutils
    # Install prebuilt Termux packages when available to avoid slow on-phone Rust builds
    pkg install -y python-pydantic python-pyyaml >/dev/null 2>&1 || true
    if ! python3 -c "import pydantic_core" >/dev/null 2>&1; then
      echo "==> Prebuilt python-pydantic not available; installing Rust for pydantic-core build..."
      pkg install -y rust
    fi
  else
    echo "==> 'pkg' not found; skipping Termux package install."
  fi

  if command -v termux-setup-storage >/dev/null 2>&1 && [ ! -d "$SHARED_ROOT" ]; then
    echo "==> Requesting Android shared storage permission (tap Allow if prompted)..."
    termux-setup-storage || true
    for _ in $(seq 1 10); do
      if [ -d "$SHARED_ROOT" ]; then
        break
      fi
      sleep 1
    done
  fi
fi

echo "==> [2/7] Checking Lectura repository..."
if [ ! -f "$REPO_DIR/pyproject.toml" ]; then
  git clone "$REPO_URL" "$REPO_DIR"
fi

VENV_DIR="${LECTURA_VENV:-$REPO_DIR/.venv}"

echo "==> [3/7] Setting up Python virtualenv ($VENV_DIR)..."
if [ "$DO_PIP" -eq 1 ]; then
  if python3 -c "import pydantic_core" >/dev/null 2>&1; then
    python3 -m venv --system-site-packages "$VENV_DIR"
  else
    python3 -m venv "$VENV_DIR"
  fi
  "$VENV_DIR/bin/python" -m pip install --upgrade pip
  "$VENV_DIR/bin/python" -m pip install -e "$REPO_DIR"
fi

if [ ! -x "$VENV_DIR/bin/lectura" ]; then
  echo "ERROR: Expected CLI entrypoint not found at $VENV_DIR/bin/lectura" >&2
  exit 1
fi

echo "==> [4/7] Creating shared Android Lectura directories..."
mkdir -p "$SHARED_ROOT" 2>/dev/null || true
if [ -d "$SHARED_ROOT" ] && [ -w "$SHARED_ROOT" ]; then
  STORAGE_ROOT="$SHARED_ROOT"
else
  echo "WARN: Shared storage '$SHARED_ROOT' is not writable; using $REPO_DIR/android_shared" >&2
  STORAGE_ROOT="$REPO_DIR/android_shared"
  mkdir -p "$STORAGE_ROOT"
fi

DRIVE_BASE="$STORAGE_ROOT/Lectura"
AI_STUDIO_BASE="$STORAGE_ROOT/GoogleAIStudio"
VAULT_BASE="$STORAGE_ROOT/Documents/LecturaVault"

mkdir -p \
  "$DRIVE_BASE/videos" \
  "$DRIVE_BASE/audio" \
  "$DRIVE_BASE/inbox" \
  "$DRIVE_BASE/archive" \
  "$DRIVE_BASE/transcripts" \
  "$DRIVE_BASE/review" \
  "$DRIVE_BASE/notebooklm" \
  "$DRIVE_BASE/exports/anki" \
  "$DRIVE_BASE/exports/remnote" \
  "$DRIVE_BASE/studio_kit" \
  "$AI_STUDIO_BASE" \
  "$VAULT_BASE"

echo "==> [5/7] Checking configuration ($REPO_DIR/lectura.toml)..."
CONFIG_PATH="$REPO_DIR/lectura.toml"
if [ ! -f "$CONFIG_PATH" ]; then
  cat >"$CONFIG_PATH" <<EOF
[workspace]
drive_root = "$DRIVE_BASE"
ai_studio_dir = "$AI_STUDIO_BASE"
obsidian_vault_dir = "$VAULT_BASE"
auto_export_on_sync = true
auto_sync_ankiconnect_on_watch = false

[anki]
ankiconnect_auto_sync = false
EOF
  echo "    Created $CONFIG_PATH"
else
  echo "    Existing $CONFIG_PATH preserved"
fi

echo "==> [6/7] Installing 'lectura' command wrapper & Termux:Widget shortcut..."
mkdir -p "$BIN_DIR"
WRAPPER_PATH="$BIN_DIR/lectura"
cat >"$WRAPPER_PATH" <<EOF
#!/usr/bin/env bash
set -euo pipefail
exec "$VENV_DIR/bin/lectura" --root "$REPO_DIR" "\$@"
EOF
chmod +x "$WRAPPER_PATH"

mkdir -p "$SHORTCUTS_DIR"
SHORTCUT_PATH="$SHORTCUTS_DIR/Lectura-Sync-Export.sh"
cat >"$SHORTCUT_PATH" <<EOF
#!/usr/bin/env bash
set -euo pipefail
exec "$REPO_DIR/scripts/termux_sync_and_export.sh" --dir "$REPO_DIR" --shared "$STORAGE_ROOT"
EOF
chmod +x "$SHORTCUT_PATH"

echo "==> [7/7] Generating Studio/Task Kit & running preflight diagnostics..."
"$WRAPPER_PATH" init-studio
cp -f "$REPO_DIR/out/studio_kit/"* "$DRIVE_BASE/studio_kit/"
"$WRAPPER_PATH" doctor --no-ankiconnect

cat <<EOF

Lectura is ready on Android!
  Studio / Task Kit : $DRIVE_BASE/studio_kit/
  Shared Exports    : $DRIVE_BASE/exports/
  Obsidian Vault    : $VAULT_BASE/
  Config File       : $CONFIG_PATH
  1-Tap Sync Script : $SHORTCUT_PATH

Useful commands anywhere in Termux:
  lectura ingest "<youtube-or-drive-url>" --section-tag stroke
  lectura next --copy
  lectura grab --engine ai_studio
  lectura sync --immediate
  lectura export --targets anki,remnote,obsidian,notebooklm
  lectura report
EOF

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    echo "NOTE: Add $BIN_DIR to your PATH (export PATH=\"$BIN_DIR:\$PATH\") to run 'lectura' directly."
    ;;
esac
