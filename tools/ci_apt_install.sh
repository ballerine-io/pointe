#!/usr/bin/env bash
# CI only (.github/workflows): apt-get install the packages named, on a hosted Ubuntu runner whose own mirror can serve
# an index without them ("has no installation candidate", "Unable to locate package"), and whose apt-get update exits 0
# when an index file fails to download. Each try reads the index again with Error-Mode=any and fresh lists. Two tries
# on the runner's own sources, then the rest on the primary Ubuntu archive alone: a sources list of this script's own in
# $RUNNER_TEMP, passed by option, signed by the archive key the runner already has. No file under /etc changes.
#   tools/ci_apt_install.sh gnome-keyring libsecret-tools dbus
set -uo pipefail
[ $# -gt 0 ] || { echo "usage: tools/ci_apt_install.sh <package>..." >&2; exit 2; }
TMP="${RUNNER_TEMP:-/tmp}"
LOG="$TMP/apt.log"
OWN="$TMP/apt-archive.list"
NO_PARTS="$TMP/apt-no-parts"  # an empty folder in place of sources.list.d: the runner's other sources are left out too
TRIES="${APT_TRIES:-4}"
CODENAME="${UBUNTU_CODENAME:-$(. /etc/os-release && echo "${VERSION_CODENAME:-}")}"
ARCHIVE=http://archive.ubuntu.com/ubuntu  # apt checks each index against the archive key, as on the runner's mirror
mkdir -p "$NO_PARTS"
for suite in "$CODENAME" "$CODENAME-updates" "$CODENAME-security"; do
  echo "deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] $ARCHIVE $suite main universe"
done >"$OWN"
for attempt in $(seq 1 "$TRIES"); do
  OPTS=(-o Acquire::Retries=3 -o Acquire::http::No-Cache=true)
  FROM="the runner's mirror"
  if [ "$attempt" -gt 2 ]; then
    OPTS+=(-o "Dir::Etc::SourceList=$OWN" -o "Dir::Etc::SourceParts=$NO_PARTS")
    FROM="$ARCHIVE"
  fi
  if sudo apt-get "${OPTS[@]}" -o APT::Update::Error-Mode=any update -qq >"$LOG" 2>&1 \
     && sudo apt-get "${OPTS[@]}" install -y -qq --no-install-recommends "$@" >>"$LOG" 2>&1; then
    echo "apt-get installed $* (try $attempt of $TRIES, from $FROM)"
    exit 0
  fi
  echo "apt-get failed (try $attempt of $TRIES, from $FROM):"
  tail -5 "$LOG"
  echo "::group::what apt knows of them (try $attempt)"
  sudo apt-cache "${OPTS[@]}" policy "$@" 2>&1 | head -20
  echo "::endgroup::"
  sudo rm -rf /var/lib/apt/lists/*
  [ "$attempt" -lt "$TRIES" ] && sleep $((attempt * 20))
done
echo "apt-get failed $TRIES times"
exit 1
