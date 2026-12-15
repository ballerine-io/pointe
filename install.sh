#!/usr/bin/env bash
# Install Pointe without Claude Code: a voice layer for your coding agents (Claude Code, Codex, OpenCode).
# It fetches one pinned release from GitHub, checks it against the SHA-256 below before anything runs, unpacks it into
# ~/.pointe/<version>, installs uv the checked way bin/install-uv does, sets up Pointe's Python, and makes `pointe` a
# command (~/.local/bin/pointe). No sudo. It shows what it will do and asks first.
#
#   curl -fsSLO https://eng.ballerine.com/pointe/install.sh && bash install.sh
#
#   bash install.sh [--yes]                   the pinned release below
#   bash install.sh --hub | --node            on Linux: this machine holds the voice (hub), or only its sessions join
#                                             a hub on another machine (node); asked when not given
#   bash install.sh --join '<line>'           a node of the hub that printed the line (pointe add computer), joined at
#                                             once and kept running as a service (Linux or Mac)
#   bash install.sh --version X.Y.Z           another release, checked against the SHA-256 published with it
#   bash install.sh --no-claude-plugin        leave Claude Code as it is (by default its Pointe plugin is added when
#                                             Claude Code is here: /pointe:voice, sessions join by themselves, and
#                                             their permission prompts reach Pointe through a hook)
#   pointe update [--yes]                     (runs install.sh --update) the newest release, checked the same way
#   pointe uninstall                          removes it again
#
# --url and --sha256 name another tarball and its hash (tests use a file:// one). Nothing is ever installed unchecked.
set -euo pipefail

POINTE_VERSION="0.13.1"  # the release a new install gets; tools/release_tarball.py pin writes these two lines
POINTE_SHA256="a25174e8ff3eee714b9f67578a2e71c83c4866f4290f245dd2ae5d04482b3f4d"         # of pointe-$POINTE_VERSION.tar.gz as attached to its GitHub Release; empty: read the release's
REPO="https://github.com/ballerine-io/pointe"
POINTE_HOME="${POINTE_HOME:-$HOME/.pointe}"
STATE="${CLAUDE_VOICE_STATE:-$HOME/.claude-voice}"
# Inside a release, relative to its root: the one place a later layout change has to touch.
ENTRY="bin/pointe"; INSTALL_UV="bin/install-uv"; UV_SYNC="bin/uv-sync"; INSTALLS="bin/pointe-installs"
MANIFEST=".claude-plugin/plugin.json"; MARKER=".pointe-install"
ON_PATH=":$PATH:"  # before uv's folder is added below: whether a new terminal is needed to type `pointe`
PATH="$PATH:$HOME/.local/bin"

say() { printf '%s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }
sha256() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1; else sha256sum "$1" | cut -d' ' -f1; fi; }
version_in() { grep -qs '"name": *"pointe"' "$1/$MANIFEST" && sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$1/$MANIFEST" | head -1; }
newer() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" = "$1" ]; }  # is $1 newer than $2
fetch() { curl -fsSL --proto '=https,file' --proto-redir '=https' --tlsv1.2 --retry 2 -o "$2" "$1"; }
pretty() { case "$1" in "$HOME"/*) printf '~/%s' "${1#"$HOME"/}" ;; *) printf '%s' "$1" ;; esac; }
# A release is unpacked with its marker saying "staged", and the marker says "standalone" only once it is set up and,
# where Pointe ran from an older folder, the restarted Pointe answers from it: a run that stopped half way leaves a
# folder that is not an installed version, and the next run sets it up again.
finished() { [ -f "$1/$MARKER" ] && ! grep -qs '^staged ' "$1/$MARKER"; }
standalone() {  # the folders an earlier run of this installer finished, newest first: version, tab, folder. With "any",
  # also those a run unpacked and never finished
  local dir
  for dir in "$POINTE_HOME"/*/; do
    [ -f "$dir$MARKER" ] || continue
    [ "${1:-}" = any ] || finished "$dir" || continue
    printf '%s\t%s\n' "$(version_in "$dir")" "${dir%/}"
  done | sort -t "$(printf '\t')" -k1,1Vr
  return 0
}
release() { [[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; }  # a release's number: it names a folder that a run replaces

YES=""; VERSION=""; URL=""; SHA=""; MODE=install; ROOT=""; ROLE="${POINTE_ROLE:-}"; CLAUDE_PLUGIN=add; JOIN=""
while [ $# -gt 0 ]; do
  case "$1" in
    -y|--yes)   YES=1 ;;
    --version)  VERSION="${2:?--version needs X.Y.Z}"; VERSION="${VERSION#v}"; shift
                release "$VERSION" || die "--version takes a release number such as 0.13.0, not $VERSION" ;;
    --url)      URL="${2:?--url needs a URL}"; shift ;;
    --sha256)   SHA="${2:?--sha256 needs a hash}"; shift ;;
    --update)   MODE=update ;;
    --hub)      ROLE=hub ;;
    --node)     ROLE=node ;;
    --join)     JOIN="${2:?--join needs the line pointe add computer printed}"; ROLE=node; shift ;;
    --no-claude-plugin) CLAUDE_PLUGIN=no ;;
    --activate) MODE=activate; ROOT="${2:?--activate needs a folder}"; shift ;;
    -h|--help)  sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)          die "no option $1 (bash install.sh --help lists them)" ;;
  esac
  shift
done

ask() {  # $1: the question. --yes answers yes; with no terminal to ask on, the answer is no.
  [ -n "$YES" ] && return 0
  local answer=""
  if [ -t 0 ]; then read -r -p "$1 [y/N] " answer
  elif { : </dev/tty; } 2>/dev/null; then read -r -p "$1 [y/N] " answer </dev/tty
  else say "$1 No terminal to answer on: run it in a terminal, or add --yes."; return 1; fi
  case "$answer" in y|Y|yes|Yes|YES) return 0 ;; *) return 1 ;; esac
}

# --activate: the second half, run from the release just unpacked, so each release finishes its own layout.
if [ "$MODE" = activate ]; then
  ROOT="$(cd "$ROOT" && pwd)"
  [ -f "$ROOT/$MARKER" ] || die "$ROOT was not unpacked by install.sh"
  "$ROOT/$INSTALL_UV"  # uv if missing, checked against its pinned SHA-256; then ~/.local/bin/pointe (bin/link-pointe)
  if [ "$ROLE" = node ]; then  # a node has no voice: pointe node join syncs its own small environment (no Pipecat)
    say "ok       no voice packages: a node needs none (pointe node join sets up what it runs)"
    mkdir -p "$STATE" && chmod 700 "$STATE"
    echo node >"$STATE/role"  # before pointe node join too: pointe doctor and join run as a node, not a hub
    # A node from before 0.12.3 did not write daemon.root, so the update that runs this cannot tell it runs from the
    # folder it is about to remove: move it to this copy now.
    if [ ! -f "$STATE/daemon.root" ] && [ -f "$STATE/daemon.pid" ] && kill -0 "$(cat "$STATE/daemon.pid")" 2>/dev/null; then
      "$ROOT/$ENTRY" restart >/dev/null && say "ok       the node restarted on $(version_in "$ROOT")" \
        || say "note     the node did not restart: pointe restart"
    fi
  else
    rm -f "$STATE/role"
    # The Python beside the version, linked: Claude Code copies a plugin's folder into its cache and leaves out links
    # that point outside it, so its copy holds the code, not 530 MB of packages.
    VENV="$(dirname "$ROOT")/.venvs/$(basename "$ROOT")"
    if [ ! -e "$ROOT/.venv" ]; then mkdir -p "$VENV" && ln -s "$VENV" "$ROOT/.venv"; fi
    say "Installing Pointe's Python packages (about 180 MB the first time)..."
    "$ROOT/$UV_SYNC" --quiet --project "$ROOT"
  fi
  say "ok       Pointe $(version_in "$ROOT") is set up in $(pretty "$ROOT")"
  exit 0
fi

[ "$(id -u)" != 0 ] || die "run it as yourself, not with sudo: everything goes into your home folder"
for tool in curl tar; do command -v "$tool" >/dev/null 2>&1 || die "$tool is missing"; done
if [ -n "$JOIN" ]; then  # checked before anything changes: a line cut short installs nothing
  case "$JOIN" in "pointe://hub?"*) ;; *) die "--join takes the line pointe add computer printed (pointe://hub?...)" ;; esac
  # A computer that holds a voice stays one: joining would turn it into a node and leave its voice unreachable.
  # Its own files say so: a hub that ever started has page_key; one that answered, first-hello; one with a phone,
  # remote.json and phones.json. A node has none of them.
  if ! grep -qsx node "$STATE/role" && { [ -e "$STATE/page_key" ] || [ -e "$STATE/remote.json" ] \
       || [ -e "$STATE/phones.json" ] || [ -e "$STATE/first-hello" ]; }; then
    die "this computer runs Pointe with a voice (a hub): --join is for a computer that joins one. Nothing was changed. To make it a node instead: pointe uninstall (keep or remove its keys), then this line again."
  fi
elif [ "$(uname -s)" = Darwin ]; then
  # A Mac holds the voice, unless it is paired as a node (node.json names its hub; pointe node leave removes it, not the
  # role file): with no role asked for, an update of a node stays a node
  if [ -z "$ROLE" ] && grep -qs '"hub"' "$STATE/node.json"; then ROLE=node; else ROLE=hub; fi
elif [ -z "$ROLE" ] && [ "$MODE" = install ]; then  # an update keeps what is there: a node has a node.json
  say "On Linux, Pointe runs one of two ways (docs/linux.md):"
  say "  1. hub   this machine holds the voice. Its page, your phone, and your other machines connect to it."
  say "           Needs a model key (kept in your login keyring) or local models."
  say "  2. node  only this machine's sessions join a hub that runs on another machine. No voice, no keys, no models here."
  if [ -n "$YES" ]; then ROLE=hub; say "--yes: hub. For a node: bash install.sh --node"
  else
    answer=""
    if [ -t 0 ]; then read -r -p "Which one? [1 hub / 2 node] " answer
    elif { : </dev/tty; } 2>/dev/null; then read -r -p "Which one? [1 hub / 2 node] " answer </dev/tty
    else say "No terminal to answer on: run it in a terminal, or add --hub or --node."; exit 1; fi
    case "$answer" in 1|h|hub|Hub|HUB) ROLE=hub ;; 2|n|node|Node|NODE) ROLE=node ;;
      *) say "Nothing changed: answer 1 or 2, or run bash install.sh --hub or --node."; exit 1 ;; esac
  fi
fi
[ -z "$ROLE" ] && { grep -qs '"hub"' "$STATE/node.json" || grep -qsx node "$STATE/role"; } && ROLE=node  # an update of a node stays a node
[ -n "$ROLE" ] || ROLE=hub
export POINTE_ROLE="$ROLE"  # the release's own install.sh --activate reads it

if [ "$MODE" = update ]; then
  HAVE="$(standalone | awk -F '\t' 'NR == 1 { print $1 }')"
  [ -n "$HAVE" ] || die "no standalone install of Pointe in $(pretty "$POINTE_HOME") to update. Install it: bash install.sh"
  if [ -z "$VERSION" ]; then  # github.com answers /releases/latest with a redirect to the newest release's tag
    LATEST="$(curl -fsS --proto '=https' --tlsv1.2 -o /dev/null -w '%{redirect_url}' "$REPO/releases/latest")" \
      || die "could not reach github.com to find the newest release"
    VERSION="${LATEST##*/tag/v}"
    release "$VERSION" || die "github.com did not name a release ($LATEST)"
  fi
  if ! newer "$VERSION" "$HAVE"; then
    say "Pointe $HAVE is up to date: $VERSION is not newer."
    HERE_NOW="$(standalone | awk -F '\t' 'NR == 1 { print $2 }')"  # its Claude Code plugin may still be older
    if [ -x "$HERE_NOW/bin/pointe-claude-plugin" ] && [ "$("$HERE_NOW/bin/pointe-claude-plugin" status | cut -f1)" = stale ]; then
      if UPDATED="$("$HERE_NOW/bin/pointe-claude-plugin" update)"; then say "ok       $UPDATED"; else say "note     $UPDATED"; fi
    fi
    exit 0
  fi
fi

VERSION="${VERSION:-$POINTE_VERSION}"
NEWEST="$(standalone | awk -F '\t' 'NR == 1 { print $1 }')"
if [ -n "$NEWEST" ] && newer "$NEWEST" "$VERSION"; then  # an older installer run again never takes a newer install away
  say "Pointe $NEWEST is installed already, newer than $VERSION: nothing changed. pointe update keeps it current."; exit 0
fi
URL="${URL:-$REPO/releases/download/v$VERSION/pointe-$VERSION.tar.gz}"
WHY="the SHA-256 pinned in this installer"
[ -z "$SHA" ] || WHY="the SHA-256 given with --sha256"
if [ -z "$SHA" ] && [ "$VERSION" = "$POINTE_VERSION" ] && [ -n "$POINTE_SHA256" ] && [ "$URL" = "$REPO/releases/download/v$VERSION/pointe-$VERSION.tar.gz" ]; then
  SHA="$POINTE_SHA256"
elif [ -z "$SHA" ]; then
  WHY="the SHA-256 published with the release"
fi
[ -z "$SHA" ] || [[ "$SHA" =~ ^[0-9a-f]{64}$ ]] || die "--sha256 must be 64 lowercase hex digits"

DEST="$POINTE_HOME/$VERSION"
OLD="$(standalone any | awk -F '\t' -v v="$VERSION" '$1 != v { print $2 }')"  # replaced once this one works
BACK="$(standalone | awk -F '\t' -v v="$VERSION" '$1 != v { print $2; exit }')"  # what stays installed if this one fails
RESTART=""; RAN=""  # the daemon runs from a folder this replaces: it starts again on the new one
if [ -f "$STATE/daemon.pid" ] && kill -0 "$(cat "$STATE/daemon.pid")" 2>/dev/null; then
  RAN="$(cd "$(cat "$STATE/daemon.root" 2>/dev/null)" 2>/dev/null && pwd -P || true)"
  while IFS= read -r dir; do
    [ -n "$dir" ] && [ -n "$RAN" ] && [ "$(cd "$dir" && pwd -P)" = "$RAN" ] && RESTART=1
  done <<<"$OLD"
  # this version's own folder, left unfinished by a run that stopped after its restart: started again, and checked
  [ -n "$RAN" ] && [ -d "$DEST" ] && ! finished "$DEST" && [ "$(cd "$DEST" && pwd -P)" = "$RAN" ] && RESTART=1
fi

say "Pointe $VERSION, a voice layer for your coding agents."
if [ "$MODE" = update ]; then say "This updates Pointe $HAVE to $VERSION:"; else say "This will:"; fi
say "  - download  $URL"
say "  - check     it against $WHY, and stop on any difference"
say "  - unpack    it into $(pretty "$DEST")"
say "  - install   uv into ~/.local/bin if it is missing (one pinned version, its installer checked against a SHA-256)"
if [ "$ROLE" = node ]; then
  say "  - skip      the voice packages: a node needs none"
  [ -z "$JOIN" ] || say "  - join      the hub that printed the line, and keep this node running as a service"
else
  say "  - install   Pointe's Python packages into $(pretty "$POINTE_HOME")/.venvs/$VERSION (about 180 MB to download, 530 MB on disk)"
fi
say "  - link      ~/.local/bin/pointe, so pointe is a command"
say "  - add       ~/.local/bin to a new terminal's PATH (uv tool update-shell: one line in your shell's startup file), if it lacks it"
[ "$MODE" = update ] || [ "$CLAUDE_PLUGIN" = no ] \
  || { say "  - add       Pointe to Claude Code, if it is here and lacks it (claude plugin install pointe@pointe, from this folder;"
       say "              --no-claude-plugin: not). New Claude Code sessions join the voice, and their permission prompts reach Pointe through a hook."; }
if [ -n "$RESTART" ] && [ -n "$YES" ]; then say "  - restart   Pointe on $VERSION, unless a call is live: then it runs on until pointe restart"
elif [ -n "$RESTART" ]; then say "  - restart   Pointe on $VERSION (a restart ends a call: if one is live, you are asked first)"; fi
while IFS= read -r dir; do [ -z "$dir" ] || say "  - remove    $(pretty "$dir") (Pointe $(version_in "$dir"))"; done <<<"$OLD"
if [ -n "$JOIN" ]; then
  say "Nothing needs sudo. The node starts at login, as a service (pointe node service remove stops that). pointe uninstall removes it all but uv and its PATH line, which other tools use."
else
  say "Nothing needs sudo, and nothing starts at login. pointe uninstall removes it all but uv and its PATH line, which other tools use."
fi
ask "Go ahead?" || { say "Nothing changed."; exit 1; }

mkdir -p "$POINTE_HOME"
for venv in "$POINTE_HOME"/.venvs/*/; do  # a version's Python whose folder is gone (removed by hand, or an old run)
  if [ -d "$venv" ] && [ ! -d "$POINTE_HOME/$(basename "$venv")" ]; then rm -rf "$venv"; fi
done
WORK="$(mktemp -d "$POINTE_HOME/.download.XXXXXX")"
ARMED=""  # set once the new folder is in place: until it is finished, any end of this run undoes it (undo, below)
finish() { local rc=$?; trap - EXIT INT TERM HUP; rm -rf "$WORK"; [ -z "$ARMED" ] || undo "was stopped before it finished"; exit "$rc"; }
trap finish EXIT; trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP  # Ctrl-C, kill, a closed terminal
say "Downloading Pointe $VERSION..."
fetch "$URL" "$WORK/pointe.tar.gz" || die "could not download $URL"
if [ -z "$SHA" ]; then
  fetch "$URL.sha256" "$WORK/pointe.tar.gz.sha256" || die "the release publishes no SHA-256 ($URL.sha256): not installing"
  SHA="$(cut -d' ' -f1 "$WORK/pointe.tar.gz.sha256" | head -1)"
  [[ "$SHA" =~ ^[0-9a-f]{64}$ ]] || die "the release's SHA-256 file does not hold a SHA-256: not installing"
fi
GOT="$(sha256 "$WORK/pointe.tar.gz")"
[ "$GOT" = "$SHA" ] || die "the download does not match $WHY (expected $SHA, got $GOT): not installing, nothing changed"
say "ok       SHA-256 matches ($SHA)"

FRESH=""  # the folder was not an installed version before this run: it goes again if the release does not set up and run
if finished "$DEST" && [ "$(version_in "$DEST")" = "$VERSION" ]; then
  say "ok       Pointe $VERSION is already unpacked in $(pretty "$DEST")"
elif grep -qsx "staged $VERSION sha256 $SHA" "$DEST/$MARKER" && [ "$(version_in "$DEST")" = "$VERSION" ]; then
  FRESH=1  # unpacked whole by a run that stopped later (it got its marker before the move): set up again, not replaced
  say "ok       Pointe $VERSION is already unpacked in $(pretty "$DEST")"
else
  mkdir "$WORK/x"
  tar -xzf "$WORK/pointe.tar.gz" -C "$WORK/x" --no-same-owner
  TOP="$WORK/x/pointe-$VERSION"
  [ "$(version_in "$TOP")" = "$VERSION" ] || die "the archive does not hold Pointe $VERSION: not installing"
  [ -x "$TOP/$ENTRY" ] || die "the archive has no $ENTRY: not installing"
  printf 'staged %s sha256 %s\n' "$VERSION" "$SHA" >"$TOP/$MARKER"
  rm -rf "$DEST"  # left by a run that stopped half way: half unpacked, or never set up
  mv "$TOP" "$DEST"; FRESH=1
fi
DEST_REAL="$(cd "$DEST" && pwd -P)"
LINK="${POINTE_LINK_DIR:-$HOME/.local/bin}/pointe"
# What this run takes back on a failure: the new folder when it was not installed before, or when it replaces the folder
# Pointe ran from (an earlier run left it installed during a call); and the role, which --activate writes
REMOVE=""; { [ -n "$FRESH" ] || { [ -n "$RESTART" ] && [ -n "$BACK" ]; }; } && REMOVE=1
ROLE_WAS="$(cat "$STATE/role" 2>/dev/null || echo -)"

running() { [ -f "$STATE/daemon.pid" ] && kill -0 "$(cat "$STATE/daemon.pid")" 2>/dev/null; }
runs_from() {  # the folder the running Pointe started from (daemon.root), resolved; nothing when none runs
  local root; root="$(cat "$STATE/daemon.root" 2>/dev/null || true)"
  running && [ -n "$root" ] && (cd "$root" 2>/dev/null && pwd -P) || true
}
answers() {  # the restarted Pointe runs from the new folder and its own process answers, as $VERSION where it says one
  local body said
  for _ in 1 2 3 4 5; do
    if [ "$(runs_from)" = "$DEST_REAL" ] && body="$("$DEST/bin/voice-ask" cli /voice/status -m 3 2>/dev/null)"; then
      # every "version" with a string value in the status is the running version's (its changelog line repeats it)
      said="$(grep -o '"version": *"[^"]*"' <<<"$body" | head -1 | sed 's/.*"\([^"]*\)"$/\1/' || true)"
      { [ "$said" = "$VERSION" ] || { [ -z "$said" ] && [ "$ROLE" = node ]; }; } && return 0  # a node's names none
    fi
    sleep 1
  done
  return 1
}
undo() {  # $1: what went wrong. Puts back what this run replaced, says what is installed and runs now, exits 1.
  # A second Ctrl-C would leave it half done (the folder gone, nothing started). A handler, not '': an ignored signal is
  # inherited by the Pointe started below, which could then not be stopped with it.
  ARMED=""; trap ':' INT TERM HUP
  local now="" from
  [ "$(runs_from)" = "$DEST_REAL" ] && { "$DEST/bin/voice-daemon" stop >/dev/null 2>&1 || true; }  # never left running
  if [ "$ROLE_WAS" = - ]; then rm -f "$STATE/role"; else mkdir -p "$STATE" && printf '%s\n' "$ROLE_WAS" >"$STATE/role"; fi
  if [ -n "$REMOVE" ]; then
    rm -f "$DEST/$MARKER"  # first: a removal cut short must not leave a folder a later run takes as unpacked whole
    rm -rf "$DEST" "$POINTE_HOME/.venvs/$VERSION"
    if [ -n "$BACK" ] && [ "$(readlink "$POINTE_HOME/.claude-marketplace" 2>/dev/null)" = "$VERSION" ]; then
      ln -sfn "$(basename "$BACK")" "$POINTE_HOME/.claude-marketplace"  # an earlier run finished it during a call
      [ -x "$BACK/bin/pointe-claude-plugin" ] && { "$BACK/bin/pointe-claude-plugin" update >/dev/null 2>&1 || true; }
    fi
    if [ -n "$BACK" ]; then "$BACK/bin/link-pointe" --quiet || true
    elif grep -qsF "exec $(printf '%q' "$DEST_REAL/bin/pointe") " "$LINK"; then rm -f "$LINK"; fi
  fi
  if [ -n "$RESTART" ]; then  # Pointe ran before this run: it runs after it, from the folder it ran from where that stays
    if [ -z "$(runs_from)" ]; then
      from="$RAN"; [ -x "$from/bin/voice-daemon" ] || from="$BACK"
      [ -n "$from" ] && { "$from/bin/voice-daemon" ensure >/dev/null 2>&1 || true; }
    fi
    from="$(runs_from)"
    if [ -n "$from" ]; then now=", and Pointe $(version_in "$from" || true) runs"
    else now=". Pointe did not start again: pointe doctor says why"; fi
  fi
  if [ -z "$REMOVE" ]; then die "Pointe $VERSION $1; its folder is as it was before this run$now."
  elif [ -n "$BACK" ]; then die "Pointe $VERSION $1, so the update was undone: Pointe $(version_in "$BACK") is installed$now."
  else die "Pointe $VERSION $1, so it was not installed: run this again to retry$now."; fi
}

ARMED=1
"$DEST/install.sh" --activate "$DEST" || undo "could not be set up"

KEEP=""  # a call kept Pointe running from its old folder: that one stays
if [ -n "$RESTART" ]; then
  # A restart ends a live call: at a terminal bin/pointe asks; --yes is no one's answer to that, so with it the restart
  # has no terminal and is refused during a call (exit 3), and Pointe runs on from the old folder. pointe update
  # --during-call says the person chose to end it (POINTE_DURING_CALL).
  RC=0; DURING=(); [ -z "${POINTE_DURING_CALL:-}" ] || DURING=(--during-call)
  if [ -n "$YES" ]; then "$DEST/$ENTRY" restart ${DURING[@]+"${DURING[@]}"} </dev/null >/dev/null 2>"$WORK/restart.err" || RC=$?
  else "$DEST/$ENTRY" restart ${DURING[@]+"${DURING[@]}"} >/dev/null || RC=$?; fi
  if [ "$RC" = 0 ]; then
    answers || undo "did not answer from its own folder after the restart"
    say "ok       Pointe restarted on $VERSION"
  elif [ "$RC" = 3 ]; then say "note     a call is live: Pointe $(version_in "$RAN") runs on until it is over. Then: pointe restart"; KEEP="$RAN"
  else
    [ -s "$WORK/restart.err" ] && cat "$WORK/restart.err" >&2
    undo "did not start"
  fi
fi
printf 'standalone %s sha256 %s\n' "$VERSION" "$SHA" >"$DEST/$MARKER.new"  # set up, and running where Pointe ran
mv -f "$DEST/$MARKER.new" "$DEST/$MARKER"; ARMED=""
# Claude Code's marketplace for this install reads ~/.pointe/.claude-marketplace (bin/pointe-claude-plugin): moved to
# this version before any old one goes, plugin box ticked or not, so no Claude Code is left reading a removed folder.
ln -sfn "$VERSION" "$POINTE_HOME/.claude-marketplace"

# Claude Code reads the plugin's folder marketplace where it is: point it at the new folder before the old one goes.
# Its plugin to this version: an older one on update, and on any run a newer pointe@pointe left by a removed newer
# install (Claude Code's copy of it has no Python; claude plugin update follows the marketplace down too).
if [ -x "$DEST/bin/pointe-claude-plugin" ]; then
  IFS=$'\t' read -r PSTATE PVERSION PMARKET <<<"$("$DEST/bin/pointe-claude-plugin" status)"
  if { [ "$MODE" = update ] && [ "$PSTATE" = stale ]; } \
     || { [ "$PSTATE" = installed ] && [ "$PMARKET" = pointe ] && [ "$PVERSION" != "$VERSION" ]; }; then
    if UPDATED="$("$DEST/bin/pointe-claude-plugin" update)"; then say "ok       $UPDATED"; else say "note     $UPDATED"; fi
  fi
fi

read_by_claude() {  # a Claude Code config folder's marketplace still names this folder (an older Pointe pointed it there)
  local real
  real="$(cd "$1" && pwd -P)"
  # CLAUDE_CONFIG_DIR, ~/.claude, and another account's folder: its CLAUDE_CONFIG_DIR is set only in the shell that
  # starts that Claude Code, so any ~/.<name> or ~/.config/<name> that holds a marketplace list is read too
  grep -qsF -e "\"$1\"" -e "\"$real\"" ${CLAUDE_CONFIG_DIR:+"$CLAUDE_CONFIG_DIR/plugins/known_marketplaces.json"} \
    "$HOME"/.[!.]*/plugins/known_marketplaces.json "$HOME"/.config/*/plugins/known_marketplaces.json
}
while IFS= read -r dir; do
  [ -n "$dir" ] || continue
  if [ -n "$KEEP" ] && [ "$(cd "$dir" && pwd -P)" = "$KEEP" ]; then
    say "note     kept $(pretty "$dir"): Pointe still runs from it. After pointe restart, remove it: rm -rf $(pretty "$dir")"
  elif read_by_claude "$dir"; then
    say "note     kept $(pretty "$dir"): Claude Code's marketplace reads Pointe from it. Run $(pretty "$DEST")/bin/pointe-claude-plugin add"
    say "         with that Claude Code (its CLAUDE_CONFIG_DIR), then remove it: rm -rf $(pretty "$dir")"
  else rm -rf "$dir" "$POINTE_HOME/.venvs/$(basename "$dir")" && say "ok       removed $(pretty "$dir")"; fi
done <<<"$OLD"
"$DEST/$INSTALLS" advise 2>/dev/null | sed 's/^/note     /' || true  # an older Pointe plugin would break /pointe:voice
if [ "$MODE" = update ] && [ -n "$KEEP" ]; then  # installed, and the old one runs: exit 3, as pointe restart's own
  say "Pointe $VERSION is installed, and Pointe $(version_in "$KEEP") runs until the call is over. Then: pointe restart"; exit 3
fi
if [ "$MODE" = update ]; then say "Pointe is updated to $VERSION."; exit 0; fi
# Claude Code's sessions join and are approved by voice only through the plugin's command and hooks (bin/pointe-claude-plugin).
if [ "$CLAUDE_PLUGIN" = add ] && [ -x "$DEST/bin/pointe-claude-plugin" ]; then
  case "$("$DEST/bin/pointe-claude-plugin" status | cut -f1)" in missing|stale)
    say "Adding Pointe to Claude Code..."
    if ADDED="$("$DEST/bin/pointe-claude-plugin" add)"; then say "ok       $ADDED"
    else say "note     $ADDED"; say "         Later: $(pretty "$DEST")/bin/pointe-claude-plugin add"; fi ;;
  esac
fi

say ""
case "$ON_PATH" in *":$HOME/.local/bin:"*) CMD="pointe" ;; *) CMD="~/.local/bin/pointe" ;; esac
if [ "$ROLE" = node ] && [ -n "$JOIN" ]; then
  say "Joining the hub..."
  "$DEST/bin/pointe" node join "$JOIN" --service && exit 0
  say "Pointe is installed, and this machine did not join: on the hub, pointe add computer for a new line, then here:"
  say "  $CMD node join '<the line>' --service"
  exit 1
fi
if [ "$ROLE" = node ]; then
  say "Next, on the hub: pointe hub invite. Then here: $CMD node join '<the line it prints>'"
  say "  This machine's sessions then join the hub's voice: /pointe:voice in Claude Code, pointe join opencode or codex."
  exit 0
fi
say "Next: $CMD setup"
if [ "$(uname -s)" = Darwin ]; then
  say "  Four steps: this Mac, one question, your key (it goes to your Keychain, never a file), and your first call."
else
  say "  Four steps: this machine, one question, your key (typed hidden, kept in your login keyring through secret-tool,"
  say "  never a file), and your first call. Without a keyring: docs/linux.md, \"Keys\"."
fi
say "  It then sets up Codex (pointe join codex) and OpenCode (/voice), if you have them."
say "  In Claude Code, sessions join through Pointe's plugin (added above when Claude Code was found): /pointe:voice."
