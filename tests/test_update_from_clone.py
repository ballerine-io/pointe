"""pointe update run from a git clone (nothing installed): git pull updates it, unless the clone's history shares no
commit with its origin's (the repository's history was rewritten once). Then git pull stops with "divergent branches"
and pointe update says the command that moves the clone. A throwaway HOME and local repositories: no network, nothing
of the real Pointe or Claude Code."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, env={**os.environ, **GIT_ENV}, capture_output=True, text=True,
                          check=True).stdout


def commit_tree(repo: Path, message: str):
    """One commit with this tree's bin/ and plugin manifest, so the clone runs as Pointe from a folder."""
    for sub in ("bin", ".claude-plugin"):
        shutil.rmtree(repo / sub, ignore_errors=True)
        shutil.copytree(ROOT / sub, repo / sub, symlinks=True)
    (repo / "NOTE").write_text(message)
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", message, cwd=repo)


def setup(tmp_path):
    origin, work, clone, home = (tmp_path / n for n in ("origin.git", "work", "clone", "home"))
    home.mkdir()
    git("init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    git("init", "-q", "-b", "main", str(work), cwd=tmp_path)
    commit_tree(work, "first")
    git("push", "-q", str(origin), "main", cwd=work)
    git("clone", "-q", str(origin), str(clone), cwd=tmp_path)
    return origin, work, clone, home


def update(clone: Path, home: Path):
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C.UTF-8", **GIT_ENV}
    return subprocess.run([str(clone / "bin" / "pointe"), "update"], env=env, capture_output=True, text=True, timeout=60)


def test_a_clone_that_can_fast_forward_is_told_git_pull(tmp_path):
    origin, work, clone, home = setup(tmp_path)
    commit_tree(work, "second")
    git("push", "-q", str(origin), "main", cwd=work)
    got = update(clone, home)
    assert got.returncode == 0 and "update it with git pull." in got.stdout, got
    assert "reset" not in got.stdout


def test_a_clone_whose_history_shares_nothing_with_its_origin_is_told_how_to_move(tmp_path):
    origin, work, clone, home = setup(tmp_path)
    git("checkout", "-q", "--orphan", "new", cwd=work)  # the same files, a history with no commit in common
    commit_tree(work, "rewritten")
    git("push", "-q", "-f", str(origin), "new:main", cwd=work)
    head = git("rev-parse", "HEAD", cwd=clone)
    got = update(clone, home)
    assert got.returncode == 0, got
    assert "shares no commit" in got.stdout and "git pull cannot update it" in got.stdout, got
    assert f'git -C "{clone.resolve()}" fetch origin && git -C "{clone.resolve()}" reset --keep origin/main' in got.stdout
    assert git("rev-parse", "HEAD", cwd=clone) == head, "pointe update only says the command: the clone is not moved"
    subprocess.run(["sh", "-c", got.stdout.split("Run: ", 1)[1].split(" (", 1)[0]], env={**os.environ, **GIT_ENV},
                   check=True, capture_output=True)
    assert (clone / "NOTE").read_text() == "rewritten", "the command it says moves the clone to the new history"


def test_with_no_origin_to_reach_it_says_git_pull(tmp_path):
    origin, work, clone, home = setup(tmp_path)
    shutil.rmtree(origin)
    got = update(clone, home)
    assert got.returncode == 0 and "update it with git pull." in got.stdout, got
