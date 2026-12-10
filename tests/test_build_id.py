"""Which build runs, beside the version: "" on a tagged release, "+g<commit>" in a checkout, "+dev" otherwise. Every build
said 0.12.6, the release, main and a branch alike, so nobody could tell which one their call ran on."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import skew  # noqa: E402
from test_orchestrator import client_for, d  # noqa: E402,F401  (d is a fixture)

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
