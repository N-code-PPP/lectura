#!/usr/bin/env bash
set -euo pipefail

# Lectura — 1-Tap Termux Sync, Export & Dashboard Runner (for Termux shell or Termux:Widget)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXPLICIT_DIR=""
SHARED_ROOT="${LECTURA_SHARED_DIR:-$HOME/storage/shared}"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dir)
      EXPLICIT_DIR="${2:?--dir requires a path}"
      shift 2
      ;;
    --shared)
      SHARED_ROOT="${2:?--shared requires a path}"
      shift 2
      ;;
    --help|-h)
      cat <<'USAGE'
Usage: termux_sync_and_export.sh [--dir <repo_path>] [--shared <shared_storage_root>]
USAGE
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [ -n "$EXPLICIT_DIR" ]; then
  REPO_DIR="$(cd "$EXPLICIT_DIR" && pwd)"
elif [ -f "$SCRIPT_DIR/../pyproject.toml" ]; then
  REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
else
  REPO_DIR="$(cd "${LECTURA_DIR:-$HOME/lectura}" && pwd)"
fi

VENV_DIR="${LECTURA_VENV:-$REPO_DIR/.venv}"
if [ -x "$VENV_DIR/bin/lectura" ]; then
  LECTURA_BIN="$VENV_DIR/bin/lectura"
elif command -v lectura >/dev/null 2>&1; then
  LECTURA_BIN="$(command -v lectura)"
else
  echo "ERROR: lectura CLI not found. Run scripts/install_termux.sh first." >&2
  exit 1
fi

echo "==> Syncing Lectura workspace ($REPO_DIR)..."
"$LECTURA_BIN" --root "$REPO_DIR" sync --immediate --no-export

echo "==> Exporting Anki, RemNote, Obsidian & NotebookLM..."
"$LECTURA_BIN" --root "$REPO_DIR" export --targets anki,remnote,obsidian,notebooklm

echo "==> Building offline HTML dashboard..."
"$LECTURA_BIN" --root "$REPO_DIR" report

EXPORT_BASE="$SHARED_ROOT/Lectura/exports"
if [ -d "$SHARED_ROOT/Lectura" ]; then
  mkdir -p "$EXPORT_BASE/anki" "$EXPORT_BASE/remnote"
  if [ -d "$REPO_DIR/out/anki" ]; then
    cp -f "$REPO_DIR/out/anki/"*.csv "$EXPORT_BASE/anki/" 2>/dev/null || true
  fi
  if [ -d "$REPO_DIR/out/remnote" ]; then
    cp -f "$REPO_DIR/out/remnote/"*.md "$EXPORT_BASE/remnote/" 2>/dev/null || true
  fi
  if [ -f "$REPO_DIR/out/dashboard.html" ]; then
    cp -f "$REPO_DIR/out/dashboard.html" "$EXPORT_BASE/dashboard.html"
  fi
  echo "==> Android shared exports updated at $EXPORT_BASE"
fi

if command -v termux-toast >/dev/null 2>&1; then
  termux-toast "Lectura sync & export complete" >/dev/null 2>&1 || true
fi
