#!/usr/bin/env bash
set -euo pipefail

# Builds signed offline-first native Android APK using Android SDK 35 + JDK 11/21
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ANDROID_DIR="$ROOT_DIR/android"
BUILD_DIR="$ANDROID_DIR/build"

ANDROID_SDK="${ANDROID_HOME:-/opt/android-sdk}"
BUILD_TOOLS_VER="$(ls -1 "$ANDROID_SDK/build-tools" | sort -V | tail -n 1)"
BUILD_TOOLS="$ANDROID_SDK/build-tools/$BUILD_TOOLS_VER"
PLATFORM_JAR="$ANDROID_SDK/platforms/android-35/android.jar"
if [ ! -f "$PLATFORM_JAR" ]; then
  PLATFORM_JAR="$(ls -1 "$ANDROID_SDK"/platforms/android-*/android.jar | sort -V | tail -n 1)"
fi

AAPT2="$BUILD_TOOLS/aapt2"
D8="$BUILD_TOOLS/d8"
ZIPALIGN="$BUILD_TOOLS/zipalign"
APKSIGNER="$BUILD_TOOLS/apksigner"

LECTURA_CLI=""
if [ -x "$ROOT_DIR/.venv/bin/lectura" ]; then
  LECTURA_CLI="$ROOT_DIR/.venv/bin/lectura"
elif command -v lectura >/dev/null 2>&1; then
  LECTURA_CLI="$(command -v lectura)"
else
  echo "ERROR: lectura CLI not found (.venv/bin/lectura or PATH)" >&2
  exit 1
fi

rm -rf "$BUILD_DIR/gen" "$BUILD_DIR/classes" "$BUILD_DIR/dex" "$BUILD_DIR/merged_assets" \
       "$BUILD_DIR/res.zip" "$BUILD_DIR/unsigned.apk" "$BUILD_DIR/aligned.apk"
mkdir -p "$BUILD_DIR/gen" "$BUILD_DIR/classes" "$BUILD_DIR/dex" \
         "$BUILD_DIR/merged_assets/studio_kit" "$BUILD_DIR/merged_assets/ui"

echo "==> [1/6] Generating bundled Studio/Task kit & staging UI assets..."
"$LECTURA_CLI" --root "$ROOT_DIR" init-studio --out "$BUILD_DIR/merged_assets/studio_kit"
cp -f "$ANDROID_DIR/assets/ui/index.html" "$BUILD_DIR/merged_assets/ui/index.html"

echo "==> [2/6] Compiling & linking Android resources ($BUILD_TOOLS_VER)..."
"$AAPT2" compile --dir "$ANDROID_DIR/res" -o "$BUILD_DIR/res.zip"
"$AAPT2" link \
  -o "$BUILD_DIR/unsigned.apk" \
  -I "$PLATFORM_JAR" \
  --manifest "$ANDROID_DIR/AndroidManifest.xml" \
  -A "$BUILD_DIR/merged_assets" \
  --java "$BUILD_DIR/gen" \
  --min-sdk-version 26 \
  --target-sdk-version 35 \
  --version-code 2 \
  --version-name "0.1.1" \
  "$BUILD_DIR/res.zip"

echo "==> [3/6] Compiling Java core & Android app classes..."
mapfile -t JAVA_FILES < <(find "$ANDROID_DIR/src/com/lectura/core" "$ANDROID_DIR/src/com/lectura/app" "$BUILD_DIR/gen" -name "*.java" | sort)
javac -source 11 -target 11 -encoding UTF-8 -Xlint:all,-options \
  -classpath "$PLATFORM_JAR" \
  -d "$BUILD_DIR/classes" \
  "${JAVA_FILES[@]}"

echo "==> [4/6] Dexing bytecode via d8 (--min-api 26)..."
mapfile -t CLASS_FILES < <(find "$BUILD_DIR/classes" -name "*.class" | sort)
"$D8" --release --min-api 26 --lib "$PLATFORM_JAR" --output "$BUILD_DIR/dex" "${CLASS_FILES[@]}"

python3 - "$BUILD_DIR/unsigned.apk" "$BUILD_DIR/dex/classes.dex" <<'PY'
import sys, zipfile
apk_path, dex_path = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(apk_path, "a", compression=zipfile.ZIP_DEFLATED) as zf:
    zf.write(dex_path, "classes.dex")
PY

echo "==> [5/6] Aligning APK with zipalign..."
"$ZIPALIGN" -p -f 4 "$BUILD_DIR/unsigned.apk" "$BUILD_DIR/aligned.apk"

KEYSTORE="${KEYSTORE_PATH:-$BUILD_DIR/lectura-debug.jks}"
KS_PASS="${KEYSTORE_PASS:-lecturakey}"
KEY_ALIAS="${KEYSTORE_ALIAS:-lectura}"
if [ ! -f "$KEYSTORE" ]; then
  keytool -genkeypair -noprompt \
    -keystore "$KEYSTORE" \
    -storepass "$KS_PASS" \
    -keypass "$KS_PASS" \
    -alias "$KEY_ALIAS" \
    -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Lectura,O=Lectura,C=US"
fi

echo "==> [6/6] Signing & verifying final APK..."
OUT_APK="$BUILD_DIR/lectura-android.apk"
"$APKSIGNER" sign \
  --ks "$KEYSTORE" \
  --ks-pass "pass:$KS_PASS" \
  --ks-key-alias "$KEY_ALIAS" \
  --out "$OUT_APK" \
  "$BUILD_DIR/aligned.apk"

"$APKSIGNER" verify --verbose "$OUT_APK"
ls -lh "$OUT_APK"
