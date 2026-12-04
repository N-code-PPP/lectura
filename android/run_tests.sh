#!/usr/bin/env bash
set -euo pipefail

ANDROID_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_CLASSES="$ANDROID_DIR/build/test-classes"

rm -rf "$OUT_CLASSES"
mkdir -p "$OUT_CLASSES"

javac --release 11 -encoding UTF-8 -Xlint:all \
  -d "$OUT_CLASSES" \
  "$ANDROID_DIR"/src/com/lectura/core/*.java \
  "$ANDROID_DIR"/src/com/lectura/test/CoreParityTests.java

java -cp "$OUT_CLASSES" com.lectura.test.CoreParityTests "$@"
