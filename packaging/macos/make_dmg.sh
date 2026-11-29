#!/usr/bin/env bash
# Package dist/nmrproc.app into a drag-to-Applications disk image.
# Usage (from the repository root): bash packaging/macos/make_dmg.sh VERSION ARCH SIGNED
#   ARCH is a label for the file name (arm64 or intel); SIGNED is "yes" or "no".
set -euo pipefail
VERSION="$1"
ARCH="$2"
SIGNED="${3:-no}"
STAGE="dist/dmg"
OUT="dist/installers/nmrproc-${VERSION}-macos-${ARCH}.dmg"

rm -rf "$STAGE"
mkdir -p "$STAGE" dist/installers
cp -R dist/nmrproc.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"
if [ "$SIGNED" != "yes" ]; then
  cp packaging/macos/first-launch.txt "$STAGE/Opening nmrproc the first time.txt"
fi
hdiutil create -volname "nmrproc ${VERSION}" -srcfolder "$STAGE" -ov -format UDZO "$OUT"
echo "Created $OUT"
