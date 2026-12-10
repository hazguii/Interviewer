#!/bin/zsh
# Builds dist/Interviewer.app and installs it in ~/Applications.
#   scripts/build_app.sh               build + install
#   scripts/build_app.sh --no-install  build only
# Run it again after changing the code, after `pip install` of new dependencies,
# or after `brew upgrade python@3.13`.
set -euo pipefail

ROOT="${0:A:h:h}"
PY="$ROOT/.venv/bin/python"
[[ -x "$PY" ]] || { echo "Create the virtualenv first (see README)"; exit 1; }
VERSION=$("$PY" -c "import tomllib;print(tomllib.load(open('$ROOT/pyproject.toml','rb'))['project']['version'])")
BASE=$("$PY" -c "import sys;print(sys.base_prefix)")
PYVER=$("$PY" -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')")
APP="$ROOT/dist/Interviewer.app"

echo "Building Interviewer $VERSION"

# 1. native audio helper
mkdir -p "$ROOT/build"
swiftc -O -swift-version 5 -target arm64-apple-macos14.2 "$ROOT/native/audiotap.swift" -o "$ROOT/build/audiotap" 2>&1 \
  | grep -E "error" && exit 1 || true

# 2. icon
mkdir -p "$ROOT/assets"
"$PY" "$ROOT/scripts/make_icon.py" "$ROOT/assets/icon.png"
ICONSET="$ROOT/build/AppIcon.iconset"
rm -rf "${ICONSET:?}" && mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$ROOT/assets/icon.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$ROOT/assets/icon.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$ROOT/build/AppIcon.icns"

# 3. bundle — self-contained, so the app never needs access to ~/Documents (macOS protects it).
#    Code and libraries are copied inside the app as APFS clones (no extra disk space).
#    Your data lives in ~/Library/Application Support/Interviewer.
rm -rf "${APP:?}"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app"
cp "$ROOT/build/audiotap" "$APP/Contents/MacOS/audiotap"
cp "$ROOT/build/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
# A copy of the Python interpreter inside the bundle: macOS then shows "Interviewer" (name, Dock
# icon) and asks microphone / system-audio permission for Interviewer, not for "Python".
cp "$BASE/Resources/Python.app/Contents/MacOS/Python" "$APP/Contents/MacOS/Interviewer"
cp -cR "$ROOT/interviewer" "$ROOT/config" "$ROOT/templates" "$ROOT/assets" "$ROOT/pyproject.toml" \
  "$APP/Contents/Resources/app/"
find "$APP/Contents/Resources/app" -name "__pycache__" -type d -prune -exec rm -rf {} +
cp -cR "$ROOT/.venv/lib/python$PYVER/site-packages" "$APP/Contents/Resources/site-packages"
# drop the development (editable) install, which points back to this folder
rm -rf "$APP/Contents/Resources/site-packages/"__editable__* "$APP/Contents/Resources/site-packages/"interviewer-*.dist-info

cat > "$APP/Contents/MacOS/launcher" <<'LAUNCHER'
#!/bin/zsh
DIR="${0:A:h}"
RES="${DIR:h}/Resources"
DATA="$HOME/Library/Application Support/Interviewer"
mkdir -p "$DATA"
export INTERVIEWER_HELPER="$DIR/audiotap"
export INTERVIEWER_DATA="$DATA"
export PYTHONPATH="$RES/app:$RES/site-packages"
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
cd "$DATA"
exec "$DIR/Interviewer" -m interviewer.gui.app "$@" >> "$DATA/app.log" 2>&1
LAUNCHER
chmod +x "$APP/Contents/MacOS/launcher"

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Interviewer</string>
  <key>CFBundleDisplayName</key><string>Interviewer</string>
  <key>CFBundleIdentifier</key><string>local.interviewer.app</string>
  <key>CFBundleExecutable</key><string>launcher</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>14.2</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key>
  <string>Interviewer records your answers during job interviews to transcribe and grade them.</string>
  <key>NSAudioCaptureUsageDescription</key>
  <string>Interviewer records the recruiter's voice from your video call (Teams, WhatsApp, Meet…) to transcribe the interview.</string>
</dict>
</plist>
EOF
# Local (ad-hoc) signature: macOS refuses Keychain access to unsigned apps. Nothing is uploaded.
codesign --force --sign - --identifier local.interviewer.audiotap "$APP/Contents/MacOS/audiotap"
codesign --force --sign - --identifier local.interviewer.app "$APP/Contents/MacOS/Interviewer"
codesign --force --sign - "$APP"
echo "Built $APP"

if [[ "${1:-}" != "--no-install" ]]; then
  mkdir -p "$HOME/Applications"
  rm -rf "$HOME/Applications/Interviewer.app"
  cp -cR "$APP" "$HOME/Applications/"
  echo "Installed in ~/Applications/Interviewer.app (find it with Spotlight: Interviewer)"
fi
