#!/usr/bin/env bash
# Builds the Mac app for this Mac (Debug) and prints where it is. Signed with the team in apps/ios/.team when that file is
# there (gitignored: one line, the Team ID), else ad hoc: an ad hoc build runs, but macOS asks for the microphone again
# after each rebuild. Not notarized: for your own Macs (docs/mac-app.md).
#   apps/macos/build.sh           build
#   apps/macos/build.sh --open    build, then open the app
set -euo pipefail
cd "$(dirname "$0")"
SIGN=(CODE_SIGN_IDENTITY=- DEVELOPMENT_TEAM=)
TEAM_FILE="${POINTE_TEAM_FILE:-../ios/.team}"
if [ -s "$TEAM_FILE" ]; then SIGN=(DEVELOPMENT_TEAM="$(tr -d '[:space:]' < "$TEAM_FILE")" "CODE_SIGN_IDENTITY=Apple Development" -allowProvisioningUpdates); fi
# The build number names the commit ("<n>.dev.<sha7>"), as pointe apps mac does; the version strings stay (apps.py).
NUMBER="$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import apps; print(apps.mac_build_number() or "")' ../../pointe)"
BUILD=(); [ -n "$NUMBER" ] && BUILD=("CURRENT_PROJECT_VERSION=$NUMBER")
xcodebuild build -project PointeMac.xcodeproj -scheme PointeMac -configuration Debug -derivedDataPath build/dd \
  -destination 'platform=macOS,arch=arm64' "${SIGN[@]}" ${BUILD[@]+"${BUILD[@]}"} -quiet
APP="$PWD/build/dd/Build/Products/Debug/Pointe.app"
echo "$APP"
if [ "${1:-}" = "--open" ]; then open "$APP"; fi
