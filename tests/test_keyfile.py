"""The key file (pointe/keyfile.py): a headless Linux hub's keys, read only when nobody else can read or change it.
No keyring is asked here: there is no session bus in these tests, so secret-tool is never run (and tests/conftest.py
refuses it). Every key is invented."""

import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import keyfile  # noqa: E402
from pointe import keys  # noqa: E402
from pointe import vendors  # noqa: E402

SECRET = "AIza-synthetic-file-0123456789"


@pytest.fixture
def linux(tmp_path, monkeypatch):
    """A HOME of its own, this process as if on Linux, no vendor key in the environment and no session bus."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    for name in ("XDG_CONFIG_HOME", "DBUS_SESSION_BUS_ADDRESS", *vendors.KEY_ENVS):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    for module in (vendors, keys):
        monkeypatch.setattr(module.sys, "platform", "linux")
    vendors._found.clear()
    vendors._refused_file.clear()
    yield tmp_path / "home"
    vendors._found.clear()


def test_the_file_is_where_xdg_says(linux, monkeypatch):
    assert keyfile.path() == linux / ".config" / "pointe" / "keys.env"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(linux / "xdg"))
    assert keyfile.path() == linux / "xdg" / "pointe" / "keys.env"


def test_a_save_is_0600_in_a_0700_folder_and_reads_back(linux):
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    assert stat.S_IMODE(keyfile.path().stat().st_mode) == 0o600
    assert stat.S_IMODE(keyfile.folder().stat().st_mode) == 0o700
    assert keyfile.read() == ({"GOOGLE_API_KEY": SECRET}, None)
    assert [p.name for p in keyfile.folder().iterdir()] == ["keys.env"]  # no temporary file left


def test_a_save_replaces_that_key_and_keeps_every_other_line(linux):
    keyfile.folder().mkdir(parents=True, mode=0o700)
    keyfile.path().write_text("# mine\nANTHROPIC_API_KEY=sk-ant-synthetic\nGOOGLE_API_KEY=old\n")
    keyfile.path().chmod(0o600)
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    text = keyfile.path().read_text()
    assert "# mine" in text and "ANTHROPIC_API_KEY=sk-ant-synthetic" in text and "old" not in text
    assert text.count("GOOGLE_API_KEY=") == 1


@pytest.mark.parametrize("secret", ["has space", 'quo"te', "line\nbreak", "naïve", "back\\slash", "hash#tag"])
def test_a_key_no_vendor_issues_is_refused_before_anything_is_written(linux, secret):
    said = keyfile.save("GOOGLE_API_KEY", secret)
    assert said is not None and secret not in said
    assert not keyfile.path().exists()


def test_only_key_variables_are_written_or_read(linux):
    assert keyfile.save("LD_PRELOAD", "/tmp/x.so") is not None
    assert keyfile.parse("LD_PRELOAD=/tmp/x.so\nPATH=/tmp\nGOOGLE_API_KEY=k1\n") == {"GOOGLE_API_KEY": "k1"}


def test_the_file_reads_as_an_environment_file_does():
    text = ("# a comment\n\nexport OPENAI_API_KEY=sk-1\nGOOGLE_API_KEY=\"AIza-2\"\nANTHROPIC_API_KEY='sk-ant-3'\n"
            "  SONIOX_API_KEY = sx-4  \nELEVENLABS_API_KEY=\nnot a line\n")
    assert keyfile.parse(text) == {"OPENAI_API_KEY": "sk-1", "GOOGLE_API_KEY": "AIza-2", "ANTHROPIC_API_KEY": "sk-ant-3",
                                   "SONIOX_API_KEY": "sx-4"}


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o620, 0o602])
def test_a_file_others_can_read_or_change_is_refused(linux, mode):
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    keyfile.path().chmod(mode)
    found, why = keyfile.read()
    assert found == {} and "others can read or change it" in why and "chmod 600" in why and SECRET not in why
    assert keyfile.save("GOOGLE_API_KEY", SECRET + "x") is not None  # nor written into while so


def test_a_folder_others_can_change_is_refused(linux):
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    keyfile.folder().chmod(0o777)
    assert keyfile.read() == ({}, f"others can change its folder: chmod 700 {keyfile.folder()}")


def test_a_link_is_refused_even_to_a_0600_file(linux, tmp_path):
    real = tmp_path / "elsewhere.env"
    real.write_text(f"GOOGLE_API_KEY={SECRET}\n")
    real.chmod(0o600)
    keyfile.folder().mkdir(parents=True, mode=0o700)
    keyfile.path().symlink_to(real)
    assert keyfile.read()[0] == {} and "link" in keyfile.read()[1]


def test_no_file_is_no_key_and_no_problem(linux):
    assert keyfile.read() == ({}, None) and keyfile.names() == []


def test_the_hub_reads_its_key_from_the_file_after_the_environment(linux, monkeypatch):
    assert vendors.key("gemini") is None
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    assert vendors.key("gemini") == SECRET and vendors.saved("gemini")
    assert SECRET in vendors.known_keys()  # so a log line that holds it is masked
    assert "GOOGLE_API_KEY" not in os.environ  # held in memory: nothing Pointe starts inherits it
    monkeypatch.setenv("GOOGLE_API_KEY", "from-the-environment")
    assert vendors.key("gemini") == "from-the-environment"


def test_googles_second_name_is_read_from_the_file_too(linux):
    keyfile.folder().mkdir(parents=True, mode=0o700)
    keyfile.path().write_text(f"GEMINI_API_KEY={SECRET}\n")
    keyfile.path().chmod(0o600)
    assert vendors.key("gemini") == SECRET


def test_a_refused_file_gives_no_key_and_is_said_once_in_the_log_without_its_content(linux):
    from loguru import logger

    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level="WARNING")
    try:
        assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
        keyfile.path().chmod(0o644)
        assert vendors.key("gemini") is None
        assert vendors.key("gemini") is None
    finally:
        logger.remove(sink)
    said = [line for line in lines if "keys.env" in line]
    assert len(said) == 1 and "chmod 600" in said[0] and SECRET not in said[0]


def test_on_a_mac_the_file_is_not_read(linux, monkeypatch):
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    monkeypatch.setattr(vendors.sys, "platform", "darwin")
    monkeypatch.setattr(vendors, "from_keychain", lambda name, keychain=None, timeout=5: None)
    assert vendors.key("gemini") is None


def test_pointe_key_file_asks_without_echo_checks_and_saves_to_the_file(linux, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(keys.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(keys.getpass, "getpass", lambda prompt: asked.append(prompt) or SECRET)
    monkeypatch.setattr(keys, "check", lambda vendor, secret=None: (True, "The gemini key works."))
    monkeypatch.setattr(keys, "running", lambda: False)
    monkeypatch.setattr(keys, "save", lambda *a, **k: pytest.fail("--file never writes to the keyring"))
    assert keys.main(["gemini", "--file", "--no-open"]) == 0
    assert asked and "hidden" in asked[0]
    assert keyfile.read()[0] == {"GOOGLE_API_KEY": SECRET}
    out = capsys.readouterr().out
    assert str(keyfile.path()) in out and "readable only by you" in out and SECRET not in out


def test_pointe_key_file_with_no_terminal_says_how_and_writes_nothing(linux, monkeypatch, capsys):
    monkeypatch.setattr(keys.sys.stdin, "isatty", lambda: False, raising=False)
    monkeypatch.setattr(keys.getpass, "getpass", lambda prompt: pytest.fail("nothing may wait for typing"))
    assert keys.main(["gemini", "--file", "--no-open"]) == 1
    assert "pointe key gemini" in capsys.readouterr().out and not keyfile.path().exists()


def test_pointe_key_file_on_a_mac_points_to_the_keychain(linux, monkeypatch, capsys):
    monkeypatch.setattr(keys.sys, "platform", "darwin")
    monkeypatch.setattr(keys.getpass, "getpass", lambda prompt: pytest.fail("nothing is asked"))
    assert keys.main(["gemini", "--file", "--no-open"]) == 2
    assert "Keychain" in capsys.readouterr().out and not keyfile.path().exists()


def _typing(monkeypatch, asked):
    monkeypatch.setattr(keys.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(keys.getpass, "getpass", lambda prompt: asked.append(prompt) or SECRET)
    monkeypatch.setattr(keys, "check", lambda vendor, secret=None: (True, "The gemini key works."))
    monkeypatch.setattr(keys, "running", lambda: False)


def test_pointe_key_file_refuses_where_a_usable_keyring_exists_before_asking(linux, monkeypatch, capsys):
    asked = []
    _typing(monkeypatch, asked)
    monkeypatch.setattr(keys, "keyring_usable", lambda: True)
    assert keys.main(["gemini", "--file", "--no-open"]) == 1
    assert "This machine has a keyring: run `pointe key gemini` to store it there." in capsys.readouterr().out
    assert not asked and not keyfile.path().exists()


def test_pointe_key_file_is_allowed_where_the_keyring_is_locked_or_absent(linux, monkeypatch):
    asked = []
    _typing(monkeypatch, asked)
    monkeypatch.setattr(keys, "keyring_usable", lambda: False)  # a bus with a locked keyring, or none at all
    assert keys.main(["gemini", "--file", "--no-open"]) == 0
    assert asked and keyfile.read()[0] == {"GOOGLE_API_KEY": SECRET}


def test_with_no_session_bus_the_keyring_is_not_usable_and_secret_tool_is_not_asked(linux, monkeypatch):
    monkeypatch.setattr(keys.vendors.shutil, "which", lambda name: "/fake/secret-tool")  # installed, but no bus
    monkeypatch.setattr(keys.subprocess, "run", lambda *a, **k: pytest.fail("no bus: nothing to ask"))
    assert keys.keyring_usable() is False


def test_pointe_key_without_file_never_runs_the_keyring_check(linux, monkeypatch, capsys):
    _typing(monkeypatch, [])
    monkeypatch.setattr(keys, "keyring_usable", lambda: pytest.fail("only --file asks"))
    monkeypatch.setattr(keys, "save", lambda item, secret, keychain=None: None)
    assert keys.main(["gemini", "--no-open"]) == 0
    assert "This machine has a keyring" not in capsys.readouterr().out
