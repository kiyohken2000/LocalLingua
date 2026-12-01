#!/bin/zsh
# Build LocalLingua.app (SwiftUI) and ll-ocr, and point the app at the engine venv.
#
#   app/build.sh              -> build/LocalLingua.app (development: uses engine/.venv)
#   app/build.sh --install    -> also copy to /Applications
#   app/build.sh --bundle     -> self-contained app: embeds build/python (see bundle-python.sh) and ll-ocr
#
# Development builds write the engine path into Info.plist (LLEnginePath); it can be changed in Settings.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$ROOT/build/LocalLingua.app"
ENGINE="${LL_ENGINE_PATH:-$ROOT/engine/.venv/bin/locallingua}"
SUPPORT="$HOME/Library/Application Support/LocalLingua"
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/engine/pyproject.toml")

echo "==> ll-ocr"
(cd "$ROOT/tools/ll-ocr" && swift build -c release --quiet)
mkdir -p "$SUPPORT/bin"
cp "$ROOT/tools/ll-ocr/.build/release/ll-ocr" "$SUPPORT/bin/ll-ocr"

echo "==> app"
(cd "$ROOT/app" && swift build -c release --quiet)
BIN="$(cd "$ROOT/app" && swift build -c release --show-bin-path)/LocalLingua"

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources"
cp "$BIN" "$APP_DIR/Contents/MacOS/LocalLingua"
cp "$ROOT/assets/icon/AppIcon.icns" "$APP_DIR/Contents/Resources/AppIcon.icns"
mkdir -p "$APP_DIR/Contents/Resources/bin"
install -m 755 "$ROOT/app/llctl" "$APP_DIR/Contents/Resources/bin/llctl"  # developer control client
cat > "$APP_DIR/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>LocalLingua</string>
  <key>CFBundleDisplayName</key><string>LocalLingua</string>
  <key>CFBundleIdentifier</key><string>io.github.kiyohken2000.LocalLingua</string>
  <key>CFBundleExecutable</key><string>LocalLingua</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>${VERSION}</string>
  <key>CFBundleVersion</key><string>${VERSION}</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>CFBundleDevelopmentRegion</key><string>ja</string>
  <key>LLEnginePath</key><string>${ENGINE}</string>
</dict>
</plist>
PLIST
if [[ " $* " == *" --bundle "* ]]; then
  [[ -x "$ROOT/build/python/bin/python3" ]] || { echo "run app/bundle-python.sh first"; exit 1; }
  echo "==> embedding Python runtime"
  ditto "$ROOT/build/python" "$APP_DIR/Contents/Resources/python"
  cp "$ROOT/tools/ll-ocr/.build/release/ll-ocr" "$APP_DIR/Contents/Resources/bin/ll-ocr"
  /usr/libexec/PlistBuddy -c "Delete :LLEnginePath" "$APP_DIR/Contents/Info.plist"
  cp "$ROOT/LICENSE" "$APP_DIR/Contents/Resources/LICENSE.txt"
  cp "$ROOT/app/THIRD_PARTY_NOTICES.md" "$APP_DIR/Contents/Resources/THIRD_PARTY_NOTICES.md"
  echo "built (self-contained): $APP_DIR ($(du -sh "$APP_DIR" | cut -f1))"
  exit 0  # signing is done by release.sh
fi

# ad-hoc signature so that notifications and Gatekeeper work locally
codesign --force --deep --sign - "$APP_DIR" >/dev/null
echo "built: $APP_DIR (engine: $ENGINE)"

if [[ "${1:-}" == "--install" ]]; then
  rm -rf /Applications/LocalLingua.app
  cp -R "$APP_DIR" /Applications/
  echo "installed: /Applications/LocalLingua.app"
fi
