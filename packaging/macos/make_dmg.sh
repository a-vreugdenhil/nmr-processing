#!/usr/bin/env bash
# Package dist/ExcaliNMR.app into a drag-to-Applications disk image.
# Usage (from the repository root): bash packaging/macos/make_dmg.sh VERSION ARCH SIGNED
#   ARCH is a label for the file name (arm64 or intel); SIGNED is "yes" or "no".
set -euo pipefail
VERSION="$1"
ARCH="$2"
SIGNED="${3:-no}"
STAGE="dist/dmg"
OUT="dist/installers/ExcaliNMR-${VERSION}-macos-${ARCH}.dmg"

rm -rf "$STAGE"
mkdir -p "$STAGE" dist/installers
cp -R dist/ExcaliNMR.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"
if [ "$SIGNED" != "yes" ]; then
  cp packaging/macos/first-launch.txt "$STAGE/Opening ExcaliNMR the first time.txt"
fi
hdiutil create -volname "ExcaliNMR ${VERSION}" -srcfolder "$STAGE" -ov -format UDZO "$OUT"
echo "Created $OUT"
