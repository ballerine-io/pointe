"""Which build runs, beside the version: "" on a tagged release, "+g<commit>" in a checkout or in a plugin copy whose
install record names its commit, "+dev" otherwise. Every build said 0.12.6, the release, main and a branch alike, so
nobody could tell which one their call ran on."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import skew  # noqa: E402
from test_orchestrator import client_for, d  # noqa: E402,F401  (d is a fixture)

ROOT = Path(__file__).resolve().parents[1]
GIT = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "tag.gpgsign=false"]


def _repo(root: Path) -> str:
    (root / "pointe").mkdir(parents=True)
    subprocess.run([*GIT, "init", "-q", str(root)], check=True)
    (root / "README").write_text("x")
    subprocess.run([*GIT, "-C", str(root), "add", "README"], check=True)
    subprocess.run([*GIT, "-C", str(root), "commit", "-q", "-m", "one"], check=True)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def test_a_checkout_names_its_commit_and_a_tagged_one_nothing(tmp_path):
    sha = _repo(tmp_path)
    assert skew.build(tmp_path) == f"+g{sha}"
    subprocess.run([*GIT, "-C", str(tmp_path), "tag", "v9.9.9"], check=True)
    assert skew.build(tmp_path) == ""


def test_a_copy_with_no_history_is_dev(tmp_path):
    (tmp_path / "pointe").mkdir()
    assert skew.build(tmp_path) == "+dev"


@pytest.mark.parametrize("stamped, want", [("v0.12.6\n", ""), ("v0.12.6-4-gabcdef1\n", "+gabcdef1"),
                                           ("$Format:%(describe:tags=true,match=v*)$\n", "+dev")])
def test_a_release_archive_reads_the_stamp_git_wrote_into_it(tmp_path, stamped, want):
    """`git archive` writes `git describe` into pointe/BUILD (export-subst): a tag is a release; a file never stamped is
    a copy of the tree, not a release."""
    (tmp_path / "pointe").mkdir()
    (tmp_path / "pointe" / "BUILD").write_text(stamped)
    assert skew.build(tmp_path) == want


def test_the_status_carries_the_build(d):
    got = client_for(d).get("/voice/status").json()
    assert got["build"] == skew.build() and isinstance(got["build"], str)


SHA = "0123456789abcdef0123456789abcdef01234567"


def _marketplace_copy(tmp_path: Path, records=None, raw: str | None = None) -> Path:
    """A plugin copy as Claude Code makes it from a git marketplace: `<plugins root>/cache/<marketplace>/<plugin>/<version>`,
    no .git, pointe/BUILD as the repository holds it (a clone does not expand export-subst), and the install record
    `installed_plugins.json` in the plugins root. Invented paths only."""
    root = tmp_path / "plugins"
    copy = root / "cache" / "pointe" / "pointe" / "9.9.1"
    (copy / "pointe").mkdir(parents=True)
    shutil.copy(ROOT / "pointe" / "BUILD", copy / "pointe" / "BUILD")
    if raw is not None:
        (root / "installed_plugins.json").write_text(raw)
    elif records is not None:
        entries = [{"scope": "user", "installPath": str(copy) if path is None else path, "version": "9.9.1",
                    **({} if sha is None else {"gitCommitSha": sha})} for path, sha in records]
        (root / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"pointe@pointe": entries}}))
    return copy


def test_a_plugin_copy_from_a_git_marketplace_says_the_commit_claude_code_recorded(tmp_path):
    """The cache copy has no .git and an unexpanded stamp, so it said +dev. Claude Code records, beside the copy's
    installPath, the commit it copied (gitCommitSha): that commit is the build."""
    assert skew.build(_marketplace_copy(tmp_path, [(None, SHA)])) == "+g0123456"


def test_a_recorded_path_written_another_way_still_matches(tmp_path):
    copy = _marketplace_copy(tmp_path / "a", [(None, SHA)])
    record = json.loads((copy.parents[3] / "installed_plugins.json").read_text())
    record["plugins"]["pointe@pointe"][0]["installPath"] = str(copy) + "/"
    (copy.parents[3] / "installed_plugins.json").write_text(json.dumps(record))
    assert skew.build(copy) == "+g0123456"


@pytest.mark.parametrize("case", ["no record", "not json", "not the shape", "another copy", "no commit", "not hex",
                                  "short", "two commits"])
def test_a_plugin_copy_says_dev_when_the_record_cannot_tell(tmp_path, case):
    """Any record Pointe cannot read for this exact copy says +dev, never a commit that may be another copy's."""
    copy = {
        "no record": lambda: _marketplace_copy(tmp_path),
        "not json": lambda: _marketplace_copy(tmp_path, raw="{not json"),
        "not the shape": lambda: _marketplace_copy(tmp_path, raw=json.dumps({"version": 2, "plugins": [SHA]})),
        "another copy": lambda: _marketplace_copy(tmp_path, [(str(tmp_path / "plugins" / "cache" / "pointe" / "pointe"
                                                                   / "9.9.0"), SHA)]),
        "no commit": lambda: _marketplace_copy(tmp_path, [(None, None)]),
        "not hex": lambda: _marketplace_copy(tmp_path, [(None, "z" * 40)]),
        "short": lambda: _marketplace_copy(tmp_path, [(None, SHA[:7])]),
        "two commits": lambda: _marketplace_copy(tmp_path, [(None, SHA), (None, "f" * 40)]),
    }[case]()
    assert skew.build(copy) == "+dev"


def test_a_copy_outside_claude_codes_cache_says_dev(tmp_path):
    """A record next to a folder that is not `<root>/cache/<marketplace>/<plugin>/<version>` is not read."""
    copy = tmp_path / "projects" / "pointe" / "pointe" / "9.9.1"
    (copy / "pointe").mkdir(parents=True)
    shutil.copy(ROOT / "pointe" / "BUILD", copy / "pointe" / "BUILD")
    (tmp_path / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"pointe@pointe": [{"installPath": str(copy), "gitCommitSha": SHA}]}}))
    assert skew.build(copy) == "+dev"


def test_a_stamped_build_in_claude_codes_cache_keeps_its_stamp(tmp_path):
    """A release tarball's stamp is the build's own word: the install record never overrides it."""
    copy = _marketplace_copy(tmp_path, [(None, SHA)])
    (copy / "pointe" / "BUILD").write_text(f"v9.9.1 {'a' * 40}\n")
    assert skew.build(copy) == ""
