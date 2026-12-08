"""dev/ holds what only people building Pointe use (dev/patches: a change's later hook into a file it may not edit yet,
applied when it lands). None of it ships: the release tarball that install.sh and `pointe update` install leaves it out
(.gitattributes, export-ignore, as for bench/, evals/ and site/), and nothing the Claude Code plugin loads names it.
The plugin itself is a clone of the repository, so dev/ is on disk there, unread, like bench/.

uv run pytest -q tests/test_dev_not_shipped.py
"""

import json
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import release_tarball  # noqa: E402


def _export_ignored(paths: list[str]) -> set[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "check-attr", "-z", "--stdin", "export-ignore"],
                         input="\0".join(paths).encode(), check=True, capture_output=True).stdout.decode().split("\0")
    return {out[i] for i in range(0, len(out) - 2, 3) if out[i + 2] == "set"}


def test_no_file_under_dev_is_in_the_release_tarball(tmp_path):
    archive = release_tarball.worktree(tmp_path, "9.9.9")
    with tarfile.open(archive) as tar:
        shipped = [m.name.split("/", 1)[1] for m in tar.getmembers() if "/" in m.name]
    assert (ROOT / "dev" / "patches").is_dir() and any((ROOT / "dev" / "patches").iterdir()), "dev/patches is empty"
    assert not [p for p in shipped if p.startswith("dev/")], [p for p in shipped if p.startswith("dev/")]
    assert "pointe/arbiter.py" in shipped  # the archive is the real one: the module ships, its patches do not


def test_a_new_file_under_dev_is_left_out_too():
    """The rule is the folder's, not a list of today's files."""
    assert _export_ignored(["dev/patches/a-new-track.patch", "dev/notes.md"]) == {"dev/patches/a-new-track.patch",
                                                                                  "dev/notes.md"}


def test_nothing_the_plugin_loads_names_dev():
    loaded = [ROOT / ".claude-plugin" / "plugin.json", ROOT / ".claude-plugin" / "marketplace.json",
              ROOT / "hooks" / "hooks.json"]
    for path in loaded:
        json.loads(path.read_text())  # still the plugin's own files, whole
        assert "dev/" not in path.read_text(), path
    assert not list((ROOT / "hooks").glob("*.patch")), "a patch belongs in dev/patches, not in the plugin's hooks/"
