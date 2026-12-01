#!/bin/zsh
# Self-contained, signed and notarized release of LocalLingua.app.
#
#   app/release.sh                 -> build/release/LocalLingua-<version>-macos-arm64.zip
#   app/release.sh --publish       -> also create a GitHub release v<version> with the zip
#
# Needs (once per Mac):
#   * a "Developer ID Application" certificate in the keychain (Xcode > Settings > Accounts > Manage Certificates)
#   * notarytool credentials:  xcrun notarytool store-credentials LocalLingua
# Overrides: LL_SIGN_IDENTITY, LL_NOTARY_PROFILE, LL_SKIP_PYTHON=1 (reuse build/python),
#            LL_SKIP_NOTARIZE=1 (sign only, for testing)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/build/LocalLingua.app"
ENT="$ROOT/app/LocalLingua.entitlements"
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/engine/pyproject.toml")
PROFILE="${LL_NOTARY_PROFILE:-LocalLingua}"
IDENTITY="${LL_SIGN_IDENTITY:-$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)}"
[[ -n "$IDENTITY" ]] || { echo "ERROR: no 'Developer ID Application' certificate in the keychain"; exit 1; }
OUT="$ROOT/build/release"
ZIP="$OUT/LocalLingua-${VERSION}-macos-arm64.zip"
mkdir -p "$OUT"
echo "identity: $IDENTITY"

if [[ "${LL_SKIP_PYTHON:-0}" == "1" && -x "$ROOT/build/python/bin/python3" ]]; then
  # reuse the runtime but always ship the current engine code
  "$ROOT/build/python/bin/python3" -m pip install -q --no-deps --force-reinstall "$ROOT/engine"
  "$ROOT/build/python/bin/python3" -m compileall -q "$ROOT/build/python/lib/python3.13/site-packages/locallingua" >/dev/null
else
  "$ROOT/app/bundle-python.sh"
fi
"$ROOT/app/build.sh" --bundle

echo "==> signing nested code (inside-out)"
RES="$APP/Contents/Resources"
# every Mach-O file except the main executable
find "$RES" -type f \( -name "*.so" -o -name "*.dylib" -o -perm -u+x \) -print0 \
  | xargs -0 file --no-pad -F '|' | grep -v '(for architecture' | grep 'Mach-O' | cut -d'|' -f1 | sort -u > "$OUT/macho.txt"
echo "   $(wc -l < "$OUT/macho.txt" | tr -d ' ') files"
# libraries first, then executables
grep -E '\.(so|dylib)$' "$OUT/macho.txt" | tr '\n' '\0' | xargs -0 -P 8 -n 20 \
  codesign --force --timestamp --options runtime --sign "$IDENTITY" >/dev/null
grep -vE '\.(so|dylib)$' "$OUT/macho.txt" | tr '\n' '\0' | xargs -0 -n 1 \
  codesign --force --timestamp --options runtime --entitlements "$ENT" --sign "$IDENTITY" >/dev/null
echo "==> signing app"
codesign --force --timestamp --options runtime --entitlements "$ENT" --sign "$IDENTITY" "$APP"
codesign --verify --deep --strict --verbose=1 "$APP"

if [[ "${LL_SKIP_NOTARIZE:-0}" == "1" ]]; then echo "signed (not notarized): $APP"; exit 0; fi

echo "==> notarizing (this takes a few minutes)"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$OUT/notarize.zip"
xcrun notarytool submit "$OUT/notarize.zip" --keychain-profile "$PROFILE" --wait | tee "$OUT/notarize.log"
grep -q "status: Accepted" "$OUT/notarize.log" || { echo "ERROR: notarization failed (xcrun notarytool log <id> --keychain-profile $PROFILE)"; exit 1; }
xcrun stapler staple "$APP"
spctl --assess --type execute --verbose "$APP"
rm -f "$OUT/notarize.zip"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
SIZE=$(du -h "$ZIP" | cut -f1)
echo "release: $ZIP ($SIZE)"
[[ $(stat -f %z "$ZIP") -lt 2147483648 ]] || echo "WARNING: zip is larger than GitHub's 2 GB asset limit"

if [[ " $* " == *" --publish "* ]]; then
  echo "==> GitHub release v$VERSION"
  gh release create "v$VERSION" "$ZIP" --title "LocalLingua $VERSION" --notes-file "$ROOT/app/RELEASE_NOTES.md"
fi
