"""tools/release_secrets.sh finds each signing identity in the keychain by its kind and the Apple team id, so the
script names no person. The lookup is a filter over the listing `security find-identity` prints; here it reads a
made-up listing on stdin, and nothing asks the keychain."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "release_secrets.sh"

IDENTITIES = """\
  1) 1111111111111111111111111111111111111111 "Apple Development: Jane Example (AAAAAAAAAA)"
  2) 2222222222222222222222222222222222222222 "Developer ID Application: Jane Example (TEAM000001)"
  3) 3333333333333333333333333333333333333333 "Apple Distribution: Jane Example (TEAM000001)"
  4) 4444444444444444444444444444444444444444 "Developer ID Application: Other Person (TEAM000002)"
     4 valid identities found
"""


def function(name: str) -> str:
    """One shell function of the script, as written there."""
    text = SCRIPT.read_text()
    found = re.search(rf"^{name}\(\) {{(?:[^\n]*}}$|.*?^}}$)", text, re.S | re.M)  # one line, or to its closing }
    assert found, f"{name}() is not in {SCRIPT.name}"
    return found.group(0)


def lookup(tmp_path: Path, kind: str, team: str, identities: str = IDENTITIES) -> subprocess.CompletedProcess:
    """identity_name, alone, on a made-up listing. PATH is an empty folder: the function runs no program at all."""
    empty = tmp_path / "bin"
    empty.mkdir(exist_ok=True)
    program = "\n".join([function("die"), function("identity_name"), f'identity_name "{kind}" "{team}"'])
    return subprocess.run(["/bin/bash", "-c", program], input=identities, env={"PATH": str(empty)}, capture_output=True,
                          text=True, timeout=10)


def test_the_script_names_no_person_in_a_signing_identity():
    text = SCRIPT.read_text()
    assert not re.search(r"(Developer ID Application|Apple Distribution): [A-Za-z]", text)
    for kind in ("Developer ID Application", "Apple Distribution"):
        assert f'security find-identity -v -p codesigning | identity_name "{kind}" "$TEAM")"' in text, kind
    assert "security" not in function("identity_name"), "the lookup itself asks nothing of the keychain"


@pytest.mark.parametrize("kind, name", [("Developer ID Application", "Developer ID Application: Jane Example (TEAM000001)"),
                                        ("Apple Distribution", "Apple Distribution: Jane Example (TEAM000001)")])
def test_the_identity_is_the_one_of_that_kind_for_the_team(tmp_path, kind, name):
    run = lookup(tmp_path, kind, "TEAM000001")
    assert run.returncode == 0, run.stderr
    assert run.stdout == name + "\n"


def test_no_identity_for_the_team_stops_the_script(tmp_path):
    run = lookup(tmp_path, "Apple Distribution", "TEAM000002")
    assert run.returncode == 1 and run.stdout == ""
    assert "no Apple Distribution identity for team TEAM000002" in run.stderr


def test_two_identities_of_one_kind_for_the_team_stop_the_script(tmp_path):
    two = IDENTITIES + '  5) 5555555555555555555555555555555555555555 "Developer ID Application: Jane Q Example (TEAM000001)"\n'
    run = lookup(tmp_path, "Developer ID Application", "TEAM000001", two)
    assert run.returncode == 1 and run.stdout == ""
    assert "two Developer ID Application identities for team TEAM000001" in run.stderr
