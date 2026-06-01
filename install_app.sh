#!/usr/bin/env bash
# Build (if needed) and install the Shush app onto a USB-connected phone via adb.
#   - uses your system adb/JDK if present, else the local toolchain in ~/.local/shush-toolchain
#   - enable "USB debugging" (and on Xiaomi/MIUI also "Install via USB") on the phone
set -e
cd "$(dirname "$0")/android"

TC="$HOME/.local/shush-toolchain"
APK="app/build/outputs/apk/debug/app-debug.apk"

# locate adb
ADB="$(command -v adb || true)"
[ -z "$ADB" ] && ADB="$TC/android-sdk/platform-tools/adb"
[ -x "$ADB" ] || { echo "adb not found. Install platform-tools or run setup."; exit 1; }

# build if the APK isn't there
if [ ! -f "$APK" ]; then
  echo "==> building debug APK"
  [ -z "$JAVA_HOME" ] && [ -d "$TC/jdk17" ] && export JAVA_HOME="$TC/jdk17"
  [ -d "$TC/android-sdk" ] && export ANDROID_HOME="$TC/android-sdk"
  ./gradlew assembleDebug --no-daemon
fi

echo "==> devices:"; "$ADB" devices -l
echo "==> installing"
"$ADB" install -r "$APK"
"$ADB" shell am start -n com.shush/.MainActivity >/dev/null 2>&1 || true
echo "Done. Open the app on the same Wi-Fi as the server — it auto-discovers + auto-pairs."
