#!/usr/bin/env bash
# A first-time user's clean install on a bare Linux image (CI's clean-install job, the Debian 12 leg): no Python, no git,
# no procps (pgrep, ps), no Chrome: only what install.sh itself asks for (curl and CA certificates). install.sh runs as an
# ordinary user, as a user runs it; then a browser for the page check (the test's, not Pointe's: it comes after the install) and
# tests/e2e/clean_install.py, the same checks as on the runners.
#
#   tests/e2e/clean_install_container.sh <image> <release folder> <evidence folder>
#
# The release folder holds pointe-9.9.9.tar.gz and its .sha256 (tools/release_tarball.py worktree). Needs docker.
set -euo pipefail
IMAGE="$1" REL="$(cd "$2" && pwd)" OUT="$3"
CHECKOUT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
NAME="pointe-clean-install-$$"
mkdir -p "$OUT"
docker run -d --name "$NAME" --shm-size=1g -v "$CHECKOUT":/checkout:ro -v "$REL":/rel:ro "$IMAGE" sleep infinity >/dev/null
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT
as_root() { docker exec -e DEBIAN_FRONTEND=noninteractive "$NAME" bash -c "$1"; }
as_user() { docker exec -u ann -w /home/ann -e HOME=/home/ann "$NAME" bash -c "$1"; }

as_root 'apt-get update -qq && apt-get install -y -qq --no-install-recommends curl ca-certificates >/dev/null
  useradd -m -s /bin/bash ann
  mkdir /work && tar -C /checkout --exclude=./.venv --exclude=./.git -cf - . | tar -C /work -xf - && chown -R ann /work'
as_user 'cd /work && SHA="$(cut -d" " -f1 /rel/pointe-9.9.9.tar.gz.sha256)" &&
  bash install.sh --yes --version 9.9.9 --url file:///rel/pointe-9.9.9.tar.gz --sha256 "$SHA"' 2>&1 | tee "$OUT/install.log"
# Chrome for the page: Debian's Chromium, without its sandbox, which cannot start in a container. It brings procps
# (through dconf-service), which Chromium does not need to run: that goes again, so Pointe still runs without pgrep and ps.
as_root 'apt-get install -y -qq --no-install-recommends chromium >/dev/null
  printf "#!/bin/sh\nexec /usr/bin/chromium --no-sandbox \"\$@\"\n" > /usr/bin/google-chrome && chmod 755 /usr/bin/google-chrome
  dpkg --remove --force-depends procps >/dev/null 2>&1 || true
  if command -v pgrep || command -v ps; then echo "procps is still here: the check would not be of a machine without it"; exit 1; fi'
set +e
as_user 'cd /work && export PATH="$HOME/.local/bin:$PATH" &&
  uv run -q --locked --group test-tools python -I tests/e2e/clean_install.py --version 9.9.9 --browsers chrome --out /tmp/evidence' 2>&1 |
  tee "$OUT/clean-install.log"
rc="${PIPESTATUS[0]}"
docker cp "$NAME":/tmp/evidence/. "$OUT/" >/dev/null 2>&1 || true
exit "$rc"
