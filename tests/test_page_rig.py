"""The page tests' Chrome launch (tests/page_rig.py): a Chrome that never opens its debugging port in time is launched
once more, with a fresh profile and a port of its own, and the retry is said. Seen on a busy CI runner: "Chrome did not
listen within 30 s" failed three page tests before any of their steps.

uv run pytest -q tests/test_page_rig.py
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_rig  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _fake_chrome(tmp_path: Path, listens_from: int) -> Path:
    """A Chrome that writes its DevToolsActivePort only from launch `listens_from` on (0: never), and records each
    launch's profile folder."""
    fake = tmp_path / "chrome"
    fake.write_text(f"""#!/bin/sh
for a in "$@"; do case "$a" in --user-data-dir=*) dir="${{a#--user-data-dir=}}";; esac; done
n=$(cat "{tmp_path}/count" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "{tmp_path}/count"
echo "$dir" >> "{tmp_path}/profiles"
if [ {listens_from} -gt 0 ] && [ "$n" -ge {listens_from} ]; then
  mkdir -p "$dir"; printf '4242\\n/devtools/browser/fake\\n' > "$dir/DevToolsActivePort"
fi
exec sleep 30
""")
    fake.chmod(0o755)
    return fake


async def _listen(browser: page_rig.Browser):
    await browser.__aenter__()
    first = browser.proc
    try:
        return await browser.listening(), first
    finally:
        await browser.__aexit__(None, None, None)


def test_a_chrome_that_never_listens_is_launched_once_more_with_a_fresh_profile(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(page_rig, "CHROME", str(_fake_chrome(tmp_path, listens_from=2)))
    monkeypatch.setattr(page_rig, "LISTEN_SECS", 2.0)
    port, first = asyncio.run(_listen(page_rig.Browser()))
    profiles = (tmp_path / "profiles").read_text().split()
    assert port == 4242 and len(profiles) == 2 and profiles[0] != profiles[1]
    assert first.poll() is not None, "the Chrome that did not listen is stopped"
    assert "launching it once more" in capfd.readouterr().err


def test_a_chrome_that_does_not_listen_twice_fails_the_test_after_two_launches(tmp_path, monkeypatch):
    monkeypatch.setattr(page_rig, "CHROME", str(_fake_chrome(tmp_path, listens_from=0)))
    monkeypatch.setattr(page_rig, "LISTEN_SECS", 2.0)
    with pytest.raises(RuntimeError, match="did not listen"):
        asyncio.run(_listen(page_rig.Browser()))
    assert (tmp_path / "count").read_text().strip() == "2"


def test_a_chrome_that_listens_at_once_is_launched_once(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(page_rig, "CHROME", str(_fake_chrome(tmp_path, listens_from=1)))
    monkeypatch.setattr(page_rig, "LISTEN_SECS", 2.0)
    port, _ = asyncio.run(_listen(page_rig.Browser()))
    assert port == 4242 and (tmp_path / "count").read_text().strip() == "1"
    assert "once more" not in capfd.readouterr().err


def test_the_rig_fills_every_include_the_daemon_fills():
    """page_rig builds ui.html as the daemon serves it: an include the daemon fills and the rig does not ({{SINCE}} from
    the continuity hook) leaves its placeholder on every page test's screen and its script out."""
    import re

    include = re.compile(r'\.replace\("(\{\{[A-Z_]+\}\})"')
    daemon = set(include.findall((ROOT / "pointe" / "daemon.py").read_text()))
    rig = set(include.findall((ROOT / "tests" / "page_rig.py").read_text()))
    assert "{{SINCE}}" in daemon and daemon == rig


class _Navigating(page_rig.Chrome):
    """A page whose first probes land while its document is replaced, then that has drawn: the page key's hop, where
    /voice?key= answers with a page that moves itself to /voice (guards.LocalAuth)."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        self.probes = 0

    async def cdp(self, method, params=None):
        self.probes += 1
        if self.errors:
            raise RuntimeError(f"{method}: {{'code': -32000, 'message': '{self.errors.pop(0)}'}}")
        return {"result": {"value": True}}


@pytest.mark.parametrize("error", page_rig.REPLACED)
def test_a_probe_that_lands_on_the_document_being_replaced_waits_for_the_next_one(error, monkeypatch):
    """CI's linux-hub-e2e failed on the first probe with "Inspected target navigated or closed": that probe was sent
    while the key hop's meta refresh replaced the document. The page was still loading, so the wait goes on."""
    monkeypatch.setattr(page_rig.asyncio, "sleep", lambda s, nap=asyncio.sleep: nap(0))
    page = _Navigating([error, error])
    asyncio.run(page.wait_for_page())
    assert page.probes == 3


def test_any_other_devtools_error_still_fails_the_wait(monkeypatch):
    monkeypatch.setattr(page_rig.asyncio, "sleep", lambda s, nap=asyncio.sleep: nap(0))
    with pytest.raises(RuntimeError, match="Target closed"):
        asyncio.run(_Navigating(["Target closed"]).wait_for_page())
