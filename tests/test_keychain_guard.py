"""No test reaches a person's keychain by default. A test that runs the system's keychain tool, or the code that
would (with a fake, a throwaway keychain file or a faked platform in between), is marked `keychain`, and that mark
runs only in CI or with POINTE_KEYCHAIN_TESTS=1 (tests/conftest.py). On 2026-11-29 a test run on the owner's Mac put
"Keychain Not Found: a keychain cannot be found to store ..." on his screen, with a default button that resets it."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import conftest  # noqa: E402

# What reaching a keychain looks like in a test's source: the tool by its path or as a command's first word, a
# keychain being made, and the calls of Pointe's own that store, read or delete an item.
REACHES = re.compile(r"""/usr/bin/security|\[\s*["']security["']\s*,|\bSECURITY\s*=|create-keychain|keys\.save\(|keys\.save_linux\(|"""
                     r"""from_keychain\(|from_store\(|from_secret_service\(|_in_keychain\(|uninstall\.remove\(|"""
                     r"""save_secret\(|delete_secret\(|read_secret\(|/ ["']security["']""")
# Files where those words are text, or where no child process can start: each says why.
ONLY_TEXT = {
    "tests/test_keychain_guard.py": "this file: the words it looks for",
    "tests/test_supply_chain.py": "greps the source for `security` named without its full path; runs nothing",
    "tests/test_no_keychain.py": "every child process is replaced before keys.save is called: the test fails if one starts",
    "tests/test_no_voice_recovery.py": "an autouse fixture refuses every child process; each read is given its answer",
    "tests/test_update_undo.py": "runs only install.sh and shell fakes of a synthetic release, none of which reads a key; "
                                 "the `security` it names is its own fake, first on PATH, that exits 44",
    "tests/test_no_keychain_outside_pytest.py": "its children run under tests/no_keychain, which refuses the tools before "
                                                "they start; the paths it names do not exist",
}


def _sources() -> list[Path]:
    return sorted(p for p in (ROOT / "tests").glob("*.py"))


def _collected(paths: list[str], *select: str) -> set[str]:
    """The test ids pytest collects from `paths` (with `-m ...` in `select`): the marks pytest sees, not the text. A
    second `pytestmark = ...` in a file replaces the first, so a file can say keychain and not carry it. Collecting
    imports the files and runs no test."""
    got = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *select,
                          *paths], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert got.returncode in (0, 5), got.stdout[-2000:] + got.stderr[-2000:]  # 5: every test deselected
    return {line for line in got.stdout.splitlines() if "::" in line}


def test_a_test_that_reaches_a_keychain_is_marked_keychain():
    reaching = [str(path.relative_to(ROOT)) for path in _sources()
                if str(path.relative_to(ROOT)) not in ONLY_TEXT and REACHES.search(path.read_text())]
    assert "tests/test_key_save.py" in reaching  # the scan still finds what it is for
    marked = {test.split("::")[0] for test in _collected(reaching, "-m", "keychain")}
    unmarked = [name for name in reaching if name not in marked]
    assert not unmarked, ("these tests run the keychain tool, or code that would, and pytest collects none of them marked "
                          "keychain (@pytest.mark.keychain, or pytestmark = pytest.mark.keychain): " + ", ".join(unmarked))
    whole = [name for name in reaching if re.search(r"^pytestmark = .*pytest\.mark\.keychain", (ROOT / name).read_text(), re.M)]
    left_out = sorted(_collected(whole, "-m", "not keychain"))
    assert not left_out, "these files mark every test keychain, yet pytest collects these without it: " + ", ".join(left_out)
    for name in ONLY_TEXT:
        assert (ROOT / name).exists(), f"{name} is gone: take it out of ONLY_TEXT"


def test_the_mark_runs_in_ci_or_when_asked_for_and_never_by_default():
    assert conftest.keychain_tests_run({"CI": "true"}) and conftest.keychain_tests_run({"CI": "1"})
    assert conftest.keychain_tests_run({"POINTE_KEYCHAIN_TESTS": "1"})
    for env in ({}, {"CI": ""}, {"CI": "false"}, {"POINTE_KEYCHAIN_TESTS": "0"}, {"POINTE_KEYCHAIN_TESTS": ""}):
        assert not conftest.keychain_tests_run(env), env


def test_ci_runs_them_github_sets_ci_and_no_workflow_takes_it_away():
    """GitHub Actions sets CI=true for every step. The workflows that run the tests must not unset it."""
    for workflow in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = workflow.read_text()
        assert not re.search(r"^\s*CI:\s*['\"]?(false|0|)['\"]?\s*$", text, re.M), f"{workflow.name} turns CI off"
        assert "unset CI" not in text and "env -u CI" not in text, workflow.name




def test_the_inner_loop_takes_ci_and_the_opt_in_out_of_its_environment():
    source = (ROOT / "tools" / "test-changed").read_text()
    assert 'if k not in ("CI", "POINTE_KEYCHAIN_TESTS")' in source and "env=INNER_LOOP_ENV" in source


@pytest.mark.parametrize("name", ["tests/test_key_save.py", "tests/test_uninstall.py", "tests/test_linux_keys.py"])
def test_the_files_known_to_reach_one_carry_the_mark(name):
    assert _collected([name], "-m", "keychain"), name


def test_where_keychain_tests_do_not_run_no_test_can_start_the_tools(tmp_path):
    """tests/conftest.py turns tests/no_keychain on in every worker and its Python children, so an unmarked test that
    reaches the Keychain (an in-process /voice/status) is refused before `security` runs. Off in CI, where the
    keychain tests need the real tool. The program named here does not exist: had it been let through, nothing ran."""
    nowhere = str(tmp_path / "security")
    if conftest.keychain_tests_run(os.environ):
        with pytest.raises(FileNotFoundError):
            subprocess.run([nowhere, "find-generic-password", "-s", "x"])
        return
    with pytest.raises(PermissionError):
        subprocess.run([nowhere, "find-generic-password", "-s", "x"])
    assert str(conftest.NO_KEYCHAIN) in os.environ["PYTHONPATH"].split(os.pathsep)
    child = subprocess.run([sys.executable, "-c", f"import subprocess; subprocess.run([{nowhere!r}])"],
                           capture_output=True, text=True, timeout=60)
    assert "PermissionError" in child.stderr, child.stderr[-2000:]
