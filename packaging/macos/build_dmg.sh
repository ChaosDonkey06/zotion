#!/bin/bash
# Builds dist/zotion-<version>-macos-<arch>.dmg. Runs on a Mac (GitHub Actions or yours):
#   pip install pyinstaller . && packaging/macos/build_dmg.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
HERE=packaging/macos
VERSION=$(python -c "import zotion; print(zotion.__version__)")
ARCH=$(uname -m)
rm -rf build/dmg "dist/zotion" dist/*.dmg

# 1. zotion with its own Python, as one folder (starts faster than a single file)
pyinstaller --noconfirm --clean --log-level WARN --onedir --name zotion \
  --collect-data zotion --distpath dist --workpath build/pyinstaller --specpath build \
  "$HERE/entry.py"
dist/zotion/zotion --version

# 2. the two small apps, with the program and scripts inside
STAGE=build/dmg
mkdir -p "$STAGE"
osacompile -o "$STAGE/Install zotion.app" "$HERE/Install zotion.applescript"
osacompile -o "$STAGE/Uninstall zotion.app" "$HERE/Uninstall zotion.applescript"
cp -R dist/zotion "$STAGE/Install zotion.app/Contents/Resources/zotion"
cp "$HERE/install.sh" "$STAGE/Install zotion.app/Contents/Resources/"
cp "$HERE/uninstall.sh" "$STAGE/Uninstall zotion.app/Contents/Resources/"
# adding files changes the apps, so sign them again (ad hoc: no Apple developer ID)
codesign --force --deep --sign - "$STAGE/Install zotion.app"
codesign --force --deep --sign - "$STAGE/Uninstall zotion.app"

cat > "$STAGE/Read me.txt" <<TXT
zotion $VERSION: Zotero citations in Notion

1. Double-click "Install zotion". The first time, macOS may say it can't check the
   app for malicious software (it isn't signed with a paid Apple developer ID). Then:
   System Settings > Privacy & Security, scroll down, click "Open Anyway".
2. Enter your Zotero key, Zotero userID and Notion secret when asked.
3. Follow the last dialog to set up the citation shortcut.

To update, open a newer "Install zotion": your settings are kept.
To remove, double-click "Uninstall zotion".

Help and changes: https://github.com/ChaosDonkey06/zotion
TXT

# 3. the disk image
mkdir -p dist
hdiutil create -quiet -volname "zotion $VERSION" -srcfolder "$STAGE" -ov -format UDZO \
  "dist/zotion-$VERSION-macos-$ARCH.dmg"
echo "Built dist/zotion-$VERSION-macos-$ARCH.dmg"
