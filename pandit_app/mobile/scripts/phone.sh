#!/bin/bash
# Build the debug app, install it on a connected phone or emulator, and open it.
# ECLIPTIQ_PORT picks the backend port on this computer (default 8899).
# With several devices connected, pass a serial from `adb devices`: npm run phone -- SERIAL
set -euo pipefail
cd "$(dirname "$0")/.."
export JAVA_HOME="${ECLIPTIQ_JAVA_HOME:-/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="$ANDROID_HOME/platform-tools/adb"
SERIAL="${1:-}"
if [ -z "$SERIAL" ]; then
  FOUND=$("$ADB" devices | awk '$2 == "device" {print $1}')
  [ "$(printf '%s' "$FOUND" | grep -c .)" = 1 ] || { "$ADB" devices -l; echo "Connect one device, or pass a serial." >&2; exit 1; }
  SERIAL="$FOUND"
fi
npx cap sync android
(cd android && ./gradlew --console=plain -q assembleDebug)
"$ADB" -s "$SERIAL" reverse tcp:8899 "tcp:${ECLIPTIQ_PORT:-8899}"
"$ADB" -s "$SERIAL" install -r --user 0 "$HOME/.ecliptiq-android-build/app/outputs/apk/debug/app-debug.apk"
"$ADB" -s "$SERIAL" shell am start -n app.ecliptiq.sidereal/com.vedicpandit.seva.MainActivity
