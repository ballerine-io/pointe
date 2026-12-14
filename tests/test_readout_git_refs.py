"""A git argument with a slash (origin/main, docs/rewrite) is said whole, never as its last part. And a git flag that
changes what runs (checkout -b, restore -s, rm --cached, a merge strategy) is said, even where the same letters only
change what a status prints. Before, "git reset --hard origin/main" was read out as "git reset --hard main", so a yes approved
a reset to another commit than the one said."""

import os

import pytest

from pointe.guards import readable_request


def said(command: str, cwd) -> str | None:
    return readable_request("Bash", {"command": command}, str(cwd))


@pytest.fixture
def project(tmp_path):
    """A project with folders named like common branch prefixes and remotes, and a folder that links out of it."""
    root = tmp_path / "project"
    for folder in ("docs", "src", "origin"):
        (root / folder).mkdir(parents=True)
    (root / "src" / "app.py").write_text("x = 1\n")
    (tmp_path / "outside").mkdir()
    os.symlink(tmp_path / "outside", root / "link")
    return root


@pytest.mark.parametrize("command,want", [
    ("git reset --hard origin/main", "run: git reset --hard origin/main"),
    ("git reset --hard docs/rewrite", "run: git reset --hard docs/rewrite"),
    ("git rebase origin/main", "run: git rebase origin/main"),
    ("git merge origin/release", "run: git merge origin/release"),
    ("git merge -s ours topic", "run: git merge -s ours topic"),
    ("git rebase -s ours origin/main", "run: git rebase -s ours origin/main"),
    ("git pull -s ours origin main", "run: git pull -s ours origin main"),
    ("git checkout -b fix origin/fix", "run: git checkout -b fix origin/fix"),
    ("git checkout -B docs/new", "run: git checkout -B docs/new"),
    ("git switch -c fix origin/fix", "run: git switch -c fix origin/fix"),
    ("git branch -D docs/old", "run: git branch -D docs/old"),
    ("git restore -s docs/v2 notes.txt", "run: git restore -s docs/v2 notes.txt"),
    ("git restore --staged notes.txt", "run: git restore --staged notes.txt"),
    ("git rm --cached notes.txt", "run: git rm --cached notes.txt"),
    ("git checkout -- src/app.py", "run: git checkout src/app.py"),
    ("git checkout -- notes.txt", "run: git checkout notes.txt"),
])
def test_what_runs_is_what_is_said(command, want, project):
    assert said(command, project) == want


def test_a_reset_to_a_remote_ref_is_never_said_like_a_reset_to_the_local_one(project):
    assert said("git reset --hard origin/main", project) != said("git reset --hard main", project)


def test_from_another_folder_the_ref_is_still_said_whole(project):
    assert said("cd src && git reset --hard origin/main", project).endswith("git reset --hard origin/main")


@pytest.mark.parametrize("command", ["git checkout -- link/keys", "git checkout -- x/../link/keys"])
def test_a_folder_that_links_out_of_the_project_still_says_where_it_goes(command, project):
    assert str(project.parent / "outside" / "keys") in said(command, project)


@pytest.mark.parametrize("command,want", [
    ("git status -s -b", "look around, read only: git status"),
    ("git diff --cached", "look around, read only: git diff"),
])
def test_flags_that_only_change_what_is_printed_stay_unsaid(command, want, project):
    got = said(command, project)
    assert got in (want, want.replace("look around, read only: ", "run: ")), got
