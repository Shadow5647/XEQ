#!/bin/zsh
# Build XEQ.app and install it in /Applications.
#   1. native helper + icon
#   2. py2app bundle, built OUTSIDE this folder: Documents is synced by iCloud, whose file-provider
#      attributes (com.apple.fileprovider.*, FinderInfo) come back on bundles and make codesign refuse
#   3. ad-hoc code signature (Apple Silicon needs one; macOS keys the Screen & System Audio Recording
#      permission on it, so every rebuild asks for that permission again)
#   4. copy to /Applications/XEQ.app (replacing an older one; quits a running XEQ first)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="$HOME/Library/Caches/XEQ-build"
scripts/build_native.sh
[ -f assets/XEQ.icns ] || .venv/bin/python scripts/make_icon.py
rm -rf "$OUT"
mkdir -p "$OUT"
.venv/bin/python setup.py py2app --dist-dir "$OUT/dist" --bdist-base "$OUT/build" > "$OUT/build.log" 2>&1 \
  || { tail -30 "$OUT/build.log"; exit 1; }
APP="$OUT/dist/XEQ.app"
xattr -cr "$APP"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP" && echo "signed (ad-hoc)"
pkill -f "XEQ.app/Contents/MacOS/XEQ" 2>/dev/null && sleep 1 || true
rm -rf /Applications/XEQ.app
ditto "$APP" /Applications/XEQ.app
codesign --verify --deep --strict /Applications/XEQ.app && echo "installed /Applications/XEQ.app ($(du -sh /Applications/XEQ.app | cut -f1))"
