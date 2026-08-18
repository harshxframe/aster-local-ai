#!/bin/bash
# Build Aster.app — a native macOS bundle wrapping the local engine + UI.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$ROOT/dist/Aster.app"
CONTENTS="$APP/Contents"

echo "==> Building the UI"
cd "$ROOT" && npm run build --silent

echo "==> Compiling the native shell"
rm -rf "$APP"
mkdir -p "$CONTENTS/MacOS" "$CONTENTS/Resources"
swiftc -O -whole-module-optimization \
  -target "$(uname -m)-apple-macos12.0" \
  -o "$CONTENTS/MacOS/Aster" "$ROOT/shell/main.swift"

echo "==> Writing Info.plist"
cat > "$CONTENTS/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Aster</string>
  <key>CFBundleDisplayName</key><string>Aster</string>
  <key>CFBundleIdentifier</key><string>com.aster.localai</string>
  <key>CFBundleVersion</key><string>1.0.0</string>
  <key>CFBundleShortVersionString</key><string>1.0.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>Aster</string>
  <key>CFBundleIconFile</key><string>Aster</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSSupportsAutomaticGraphicsSwitching</key><true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <!-- The UI is served from the loopback engine over plain HTTP. -->
    <key>NSAllowsLocalNetworking</key><true/>
  </dict>
</dict>
</plist>
PLIST

echo "==> Generating the icon"
ICONSET="$(mktemp -d)/Aster.iconset"; mkdir -p "$ICONSET"
SVG="$(mktemp).svg"
cat > "$SVG" <<'SVGDOC'
<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#1b1830"/><stop offset="1" stop-color="#0a0a12"/>
    </linearGradient>
    <linearGradient id="star" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#a79bff"/><stop offset="1" stop-color="#6c5ce7"/>
    </linearGradient>
  </defs>
  <rect width="1024" height="1024" rx="228" fill="url(#bg)"/>
  <g stroke="url(#star)" stroke-width="46" stroke-linecap="round" fill="none">
    <path d="M512 168v688M168 512h688"/>
    <g opacity="0.6"><path d="M269 269l486 486M755 269L269 755"/></g>
  </g>
  <circle cx="512" cy="512" r="132" fill="url(#star)"/>
  <circle cx="512" cy="512" r="226" stroke="url(#star)" stroke-width="26" fill="none" opacity="0.35"/>
</svg>
SVGDOC
if command -v rsvg-convert >/dev/null 2>&1; then
  RENDER() { rsvg-convert -w "$1" -h "$1" "$SVG" -o "$2"; }
else
  # qlmanage ships with macOS and renders SVG via QuickLook.
  RENDER() {
    qlmanage -t -s "$1" -o "$(dirname "$2")" "$SVG" >/dev/null 2>&1 || true
    local produced="$(dirname "$2")/$(basename "$SVG").png"
    [ -f "$produced" ] && mv "$produced" "$2" || sips -s format png --resampleWidth "$1" "$SVG" --out "$2" >/dev/null 2>&1 || true
  }
fi
for size in 16 32 64 128 256 512 1024; do
  RENDER "$size" "$ICONSET/icon_${size}x${size}.png"
done
cp "$ICONSET/icon_32x32.png"   "$ICONSET/icon_16x16@2x.png"   2>/dev/null || true
cp "$ICONSET/icon_64x64.png"   "$ICONSET/icon_32x32@2x.png"   2>/dev/null || true
cp "$ICONSET/icon_256x256.png" "$ICONSET/icon_128x128@2x.png" 2>/dev/null || true
cp "$ICONSET/icon_512x512.png" "$ICONSET/icon_256x256@2x.png" 2>/dev/null || true
cp "$ICONSET/icon_1024x1024.png" "$ICONSET/icon_512x512@2x.png" 2>/dev/null || true
rm -f "$ICONSET/icon_64x64.png" "$ICONSET/icon_1024x1024.png"
iconutil -c icns "$ICONSET" -o "$CONTENTS/Resources/Aster.icns" 2>/dev/null \
  || echo "    (icon generation skipped)"

echo "==> Staging the engine"
APPDIR="$CONTENTS/Resources/app"
mkdir -p "$APPDIR"
# Copy the runtime pieces the app needs. Model weights are never bundled.
cp -R "$ROOT/backend" "$APPDIR/backend"
cp -R "$ROOT/frontend/dist" "$APPDIR/frontend-dist"
mkdir -p "$APPDIR/frontend" && mv "$APPDIR/frontend-dist" "$APPDIR/frontend/dist"
cp -R "$ROOT/.venv" "$APPDIR/.venv"
find "$APPDIR" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true

# The venv's absolute paths must point inside the bundle.
OLD_VENV="$ROOT/.venv"
NEW_VENV="$APPDIR/.venv"
sed -i '' "s|$OLD_VENV|$NEW_VENV|g" "$NEW_VENV/pyvenv.cfg" 2>/dev/null || true
grep -rl "$OLD_VENV" "$NEW_VENV/bin" 2>/dev/null | while read -r f; do
  sed -i '' "s|$OLD_VENV|$NEW_VENV|g" "$f" 2>/dev/null || true
done

echo "==> Signing (ad-hoc)"
codesign --force --deep --sign - "$APP" 2>/dev/null || echo "    (unsigned)"

SIZE=$(du -sh "$APP" | cut -f1)
echo ""
echo "Built $APP  ($SIZE)"
echo "Run it with:  open '$APP'"
