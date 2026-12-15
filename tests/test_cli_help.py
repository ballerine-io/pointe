"""`pointe <command> --help` says what the command does and runs nothing. From QA round 2: `pointe local --help` started
the 19 GB fully local install and switched the setup, `pointe stop --help` ended the call, `open --help` opened the page."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import local  # noqa: E402

COMMANDS = ["start", "attach", "open", "talk", "doctor", "footprint", "status", "log", "context", "stop", "restart", "uninstall",
            "hub", "people", "share", "labs", "machine", "machines", "agent", "agents", "mcp", "key", "setup", "join", "leave", "local", "apps",
            "inbox", "approve", "deny", "memory", "service", "watch", "since", "page-key", "node"]


@pytest.fixture
def pointe(tmp_path):
    """bin/pointe beside scripts that only write down that they ran, and a uv that does the same."""
    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    shutil.copy(ROOT / "bin" / "pointe", bin_ / "pointe")
    calls = tmp_path / "calls"
    recorder = f'#!/bin/bash\necho "$(basename "$0") $*" >> {calls}\nexit 0\n'
    fake = tmp_path / "fake"
    fake.mkdir()
    for name in [p.name for p in (ROOT / "bin").iterdir() if p.name != "pointe"]:
        (bin_ / name).write_text(recorder)
    (fake / "uv").write_text(recorder)
    (fake / "python3").write_text(recorder)
    for f in (*bin_.iterdir(), *fake.iterdir()):
        f.chmod(0o755)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path)}
    return bin_ / "pointe", calls, env


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_on_a_command_says_what_it_does_and_runs_nothing(pointe, command, flag):
    script, calls, env = pointe
    got = subprocess.run([str(script), command, flag], env=env, capture_output=True, text=True)
    assert got.returncode == 0, got.stderr
    assert got.stdout.startswith(f"pointe {command}"), got.stdout
    assert not calls.exists(), calls.read_text()


def test_help_after_a_subcommand_runs_nothing_either(pointe):
    script, calls, env = pointe
    got = subprocess.run([str(script), "local", "voice", "--help"], env=env, capture_output=True, text=True)
    assert got.returncode == 0 and "19 GB" in got.stdout and not calls.exists()


def test_node_help_names_every_node_command(pointe):
    """`pointe node --help` installed the node's Python packages (32 MB in the state folder) before it said anything."""
    import inspect
    import re

    from pointe import node_cli

    script, calls, env = pointe
    got = subprocess.run([str(script), "node", "--help"], env=env, capture_output=True, text=True)
    source = inspect.getsource(node_cli.main)
    words = re.findall(r'add_parser\("([a-z]+)"', source) + [f for f in re.findall(r'add_argument\("(--[a-z-]+)"', source)
                                                             if f != "--no-start"]  # hidden in node_cli's own help
    assert {"join", "status", "leave", "service", "--service"} <= set(words)
    assert not [w for w in words if w not in got.stdout], got.stdout


def test_pair_still_reads_its_own_help(pointe):
    script, calls, env = pointe
    subprocess.run([str(script), "pair", "--help"], env=env, capture_output=True, text=True)
    assert "pair.py --help" in calls.read_text()


def test_local_py_never_installs_on_a_flag(monkeypatch, capsys):
    ran = []
    monkeypatch.setattr(local, "install", lambda *a: ran.append(a) or 0)
    assert local.main(["--help"]) == 0 and local.main(["-h"]) == 0
    assert local.main(["--yes"]) == 2
    assert not ran and "pointe local status" in capsys.readouterr().out


def _people_subcommands() -> set[str]:
    """Every word `pointe people <word>` acts on, read from guests._people: the commands it compares against and the
    settings words. A new subcommand without a line in bin/pointe's help fails here."""
    import inspect
    import re

    from pointe import guests

    said = set(re.findall(r'command == "([a-z]+)"', inspect.getsource(guests._people)))
    return (said | set(guests._SETTING_WORDS)) - {"list"}  # bare `pointe people` lists


def test_people_help_lists_every_people_subcommand_the_cli_accepts(pointe):
    script, calls, env = pointe
    got = subprocess.run([str(script), "people", "--help"], env=env, capture_output=True, text=True)
    subcommands = _people_subcommands()
    assert {"invite", "grant", "remove", "approvals", "starts", "sessions", "window", "hold"} <= subcommands
    missing = sorted(w for w in subcommands if f"people {w} " not in got.stdout)
    assert not missing, got.stdout


def test_uninstall_counts_the_hooks_the_plugin_adds():
    """The plugin's hooks are what hooks/hooks.json registers; uninstall said "two hooks" when it added four."""
    import json
    import re

    from pointe import uninstall

    count = sum(len(group["hooks"]) for groups in json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"].values()
                for group in groups)
    word = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}[count]
    assert f"its {word} hooks" in uninstall.PLUGIN_BY_HAND
    assert set(re.findall(r"its (\w+) hooks", (ROOT / "pointe" / "uninstall.py").read_text())) == {word}


@pytest.mark.parametrize("grant", __import__("pointe.nodelink").nodelink.GRANTS)
def test_people_grant_says_the_grant_it_set(grant, monkeypatch, capsys):
    """`pointe people grant NAME mine` was accepted and printed "may now watch only": each grant in nodelink.GRANTS has
    its own line, and no other grant's."""
    from pointe import guests
    from pointe import hub_nodes

    posted = []
    monkeypatch.setattr(hub_nodes, "_daemon", lambda method, path, body=None: posted.append((path, body)) or {"ok": True})
    guests._people(["grant", "Dana", grant])
    said = capsys.readouterr().out
    assert posted == [("/voice/people/grant", {"name": "Dana", "grant": grant})]
    assert said.strip() == guests.GRANT_SAID[grant].format(name="Dana")
    assert set(guests.GRANT_SAID) == set(guests.GRANTS) and len(set(guests.GRANT_SAID.values())) == len(guests.GRANTS)


def test_people_help_offers_every_grant(pointe):
    from pointe import guests
    from pointe import nodelink

    script, calls, env = pointe
    got = subprocess.run([str(script), "people", "--help"], env=env, capture_output=True, text=True)
    grants = "|".join(nodelink.GRANTS)
    assert f"people grant NAME {grants} " in got.stdout, got.stdout
    assert f"pointe people grant <name> {grants} " in guests.__doc__


def test_a_virtual_env_the_user_has_active_does_not_reach_uv(pointe, tmp_path):
    """A user with a Python virtual environment active got uv's warning on each command ("`VIRTUAL_ENV=...` does not
    match the project environment path ... and will be ignored"): Pointe runs in its own environment, so the variable
    goes before uv runs (the clean-install job saw it on a Mac)."""
    script, calls, env = pointe
    (tmp_path / "fake" / "uv").write_text(f'#!/bin/bash\necho "uv VIRTUAL_ENV=${{VIRTUAL_ENV-unset}}" >> {calls}\nexit 0\n')
    subprocess.run([str(script), "labs"], env={**env, "VIRTUAL_ENV": str(tmp_path / "their-venv")}, capture_output=True, text=True, timeout=30)
    said = calls.read_text()
    assert "uv VIRTUAL_ENV=unset" in said and "their-venv" not in said, said


def test_help_names_watch_and_since(pointe):
    script, calls, env = pointe
    got = subprocess.run([str(script), "help"], env=env, capture_output=True, text=True)
    assert "pointe watch <session>" in got.stdout and "pointe since" in got.stdout, got.stdout
    assert "pointe when" not in got.stdout and "pointe handoffs" not in got.stdout, got.stdout


@pytest.mark.parametrize("argv", [["when", "billing"], ["when", "billing", "--tell-me"], ["when", "--help"], ["handoffs"],
                                  ["handoffs", "cancel", "billing"], ["handoffs", "--help"]])
def test_the_old_names_of_watch_are_no_commands(pointe, argv):
    """`pointe watch` is the one name: `when` and `handoffs` are not commands, and run nothing."""
    script, calls, env = pointe
    got = subprocess.run([str(script), *argv], env=env, capture_output=True, text=True)
    assert got.returncode == 2 and f"pointe: no command {argv[0]}." in got.stderr and got.stdout == "", got
    assert not calls.exists(), calls.read_text()


def test_watch_reaches_the_watch_command(pointe):
    script, calls, env = pointe
    subprocess.run([str(script), "watch", "billing"], env=env, capture_output=True, text=True)
    assert "handoffs_cli.py watch billing" in calls.read_text()


def test_no_usage_says_since_you_last_spoke(pointe):
    """"Since" is the later of the last call's end and the last look at a screen: one title, "since you were last here"."""
    script, calls, env = pointe
    for word in ("since", "help"):
        said = subprocess.run([str(script), word, "--help"] if word != "help" else [str(script), "help"], env=env,
                              capture_output=True, text=True).stdout
        assert "last spoke" not in said and "armed" not in said.lower(), said
    assert "since you were last here" in subprocess.run([str(script), "since", "--help"], env=env, capture_output=True,
                                                        text=True).stdout.lower()


@pytest.mark.parametrize("name", ["codex", "opencode"])
def test_join_with_a_harness_reaches_its_own_help(pointe, name):
    """`pointe join codex --help` printed only the generic line: --thread, --name, --session were nowhere."""
    script, calls, env = pointe
    subprocess.run([str(script), "join", name, "--help"], env=env, capture_output=True, text=True, timeout=30)
    assert f"join.py {name} --help" in calls.read_text()


def test_setup_help_names_the_restart_it_can_do(pointe):
    script, calls, env = pointe
    got = subprocess.run([str(script), "setup", "--help"], env=env, capture_output=True, text=True)
    assert "pointe setup <id> --restart [--during-call]" in got.stdout and not calls.exists(), got.stdout
