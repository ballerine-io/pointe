"""No test reaches a person's keychain by default. A test that runs the system's keychain tool, or the code that
would (with a fake, a throwaway keychain file or a faked platform in between), is marked `keychain`, and that mark
runs only in CI or with POINTE_KEYCHAIN_TESTS=1 (tests/conftest.py). On 2026-11-29 a test run on the owner's Mac put
"Keychain Not Found: a keychain cannot be found to store ..." on his screen, with a default button that resets it."""

import re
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
}


def _sources() -> list[Path]:
    return sorted(p for p in (ROOT / "tests").glob("*.py"))


def test_a_test_that_reaches_a_keychain_is_marked_keychain():
    unmarked = []
    for path in _sources():
        name = str(path.relative_to(ROOT))
        text = path.read_text()
        if name in ONLY_TEXT or not REACHES.search(text):
            continue
        if "pytest.mark.keychain" not in text:
            line = next(i for i, row in enumerate(text.split("\n"), 1) if REACHES.search(row))
            unmarked.append(f"{name}:{line}")
    assert not unmarked, ("these tests run the keychain tool, or code that would, without @pytest.mark.keychain "
                          "(or pytestmark = pytest.mark.keychain): " + ", ".join(unmarked))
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
    assert "pytest.mark.keychain" in (ROOT / name).read_text()
