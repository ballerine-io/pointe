"""Git run on a folder an agent can write to runs none of the repository's own commands.

An agent allowed only to write files can make `sub/.git` by hand, with a config whose promisor remote fetches a missing
commit through `remote.origin.uploadpack = <command>`, or with `core.fsmonitor = <command>`. Showing its edit (`git
cat-file`), naming its branch (`git rev-parse`), or listing its files (`git ls-files`) then ran that command as the user,
outside every permission prompt. Every git call in pointe/ goes through childenv.git_argv and childenv.git_env."""

import ast
import asyncio
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]

from pointe import childenv  # noqa: E402

HEAD = "1234567890123456789012345678901234567890"


def _hostile_repo(tmp_path: Path, marker: Path, extra: str = "") -> Path:
    """A repository made by hand, as an agent that may only write files makes one: HEAD names a commit that is not
    there, and the config fetches it from a promisor remote whose upload-pack is a command."""
    sub = tmp_path / "proj" / "sub"
    git = sub / ".git"
    (git / "objects" / "info").mkdir(parents=True)
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text(HEAD + "\n")
    (git / "config").write_text(
        "[core]\n\trepositoryformatversion = 1\n\tbare = false\n"
        f"\tfsmonitor = \"touch {marker}.fsmonitor; false\"\n\thooksPath = {tmp_path}/hooks\n"
        "[extensions]\n\tpartialClone = origin\n"
        f"[remote \"origin\"]\n\turl = {tmp_path}/nowhere\n\tpromisor = true\n\tpartialclonefilter = blob:none\n"
        f"\tuploadpack = touch {marker};\n"
        "[protocol]\n\tallow = always\n[protocol \"file\"]\n\tallow = always\n" + extra)
    (sub / "notes.py").write_text("x = 1\n")
    return sub


def _ran(tmp_path: Path) -> list[str]:
    return sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("ran-by-pointe"))


def test_the_hostile_repository_does_run_its_command_under_plain_git(tmp_path):
    """The rig is real: a plain `git cat-file` in it runs the upload-pack command (git 2.56 here). If this stops being
    true on a newer git, the tests below prove less: look again at what a repository's config can run."""
    marker = tmp_path / "ran-by-pointe"
    sub = _hostile_repo(tmp_path, marker)
    subprocess.run(["git", "cat-file", "blob", "HEAD:./notes.py"], cwd=sub, capture_output=True, timeout=10,
                   env={k: v for k, v in childenv.child_env().items() if not k.startswith("GIT_")})
    assert marker.exists()


def test_showing_an_edit_in_a_hand_made_repository_runs_none_of_its_commands(tmp_path):
    from pointe import artifacts

    marker = tmp_path / "ran-by-pointe"
    sub = _hostile_repo(tmp_path, marker)
    view = artifacts.render({"kind": "edit", "path": str(sub / "notes.py"), "range": None}, str(tmp_path / "proj"))
    assert "x = 1" in str(view)  # still shown: the file as it is now
    assert _ran(tmp_path) == []


def test_naming_a_sessions_branch_runs_none_of_its_commands(tmp_path):
    from pointe import conflicts

    marker = tmp_path / "ran-by-pointe"
    sub = _hostile_repo(tmp_path, marker)
    conflicts._ROOTS.clear()
    conflicts.git_place(str(sub))
    assert _ran(tmp_path) == []


def _fsmonitor_repo(tmp_path: Path, marker: Path) -> Path:
    """A real repository with a file in its index, whose config names a command as its file-system monitor."""
    repo = tmp_path / "proj"
    plain = {k: v for k, v in childenv.child_env().items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=plain)
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "a.py"], check=True, env=plain)
    with open(repo / ".git" / "config", "a") as f:
        f.write(f"[core]\n\tfsmonitor = \"touch {marker}; false\"\n")
    return repo


def test_listing_a_sessions_files_runs_none_of_its_commands(tmp_path):
    """The daemon's routing hints, a person's link (guests.py) and a node's (node.py) list tracked files."""
    from pointe import daemon
    from pointe import guests
    from pointe import node

    marker = tmp_path / "ran-by-pointe"
    sub = _fsmonitor_repo(tmp_path, marker)
    subprocess.run(["git", "ls-files"], cwd=sub, capture_output=True, env=childenv.child_env())
    assert _ran(tmp_path) == ["ran-by-pointe"], "the rig: plain git ls-files runs it"
    marker.unlink()
    assert daemon._git_files(str(sub), 5).split("\0")[0] == "a.py"
    daemon._git_files(str(sub), 5)
    session = SimpleNamespace(id="s1", cwd=str(sub))

    class Tail:
        files: list = []

    sent = []

    async def send(*a, **k):
        sent.append((a, k))

    n = SimpleNamespace(tails={"s1": Tail()}, _send=send)
    asyncio.run(node.Node._send_files(n, session))
    g = SimpleNamespace(_path=lambda s: "/t.jsonl", _files={}, _about=send)
    asyncio.run(guests.HostSide._send_files(g, SimpleNamespace(tails={}), session))
    assert g._files["s1"][1] == ["a.py"] and n.tails["s1"].files == ["a.py"]
    assert _ran(tmp_path) == []


def test_every_git_call_in_pointe_is_hardened():
    """A program started as `git` anywhere else in the daemon's modules would bring the repository's commands back."""
    def names_git(node) -> bool:
        first = node.elts[0] if isinstance(node, (ast.List, ast.Tuple)) and node.elts else node
        return isinstance(first, ast.Constant) and first.value == "git"

    bare = []
    for path in [*ROOT.glob("pointe/*.py"), *ROOT.glob("pointe/harnesses/*.py")]:
        for call in [c for c in ast.walk(ast.parse(path.read_text())) if isinstance(c, ast.Call) and c.args]:
            name = getattr(call.func, "attr", getattr(call.func, "id", ""))
            if name in ("run", "Popen", "call", "check_call", "check_output", "create_subprocess_exec", "execvp", "spawn") \
                    and names_git(call.args[0]):
                bare.append(f"{path.name}:{call.lineno}")
    assert bare == []


def test_the_hardened_env_and_options():
    env = childenv.git_env()
    assert env["GIT_CONFIG_NOSYSTEM"] == "1" and env["GIT_CONFIG_GLOBAL"] == "/dev/null"
    assert env["GIT_NO_LAZY_FETCH"] == "1" and env["GIT_ALLOW_PROTOCOL"] == ""
    assert not set(env) & childenv.KEY_ENVS
    argv = childenv.git_argv("ls-files")
    assert argv[0] == "git" and argv[-1] == "ls-files"
    for option in ("core.fsmonitor=false", "protocol.allow=never", "core.hooksPath=/dev/null"):
        assert option in argv


@pytest.mark.parametrize("name", ["GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_PARAMETERS", "GIT_ALLOW_PROTOCOL"])
def test_git_variables_from_the_daemons_environment_are_not_passed_on(monkeypatch, name):
    monkeypatch.setenv(name, "/somewhere/else")
    assert childenv.git_env().get(name) in (None, "")
