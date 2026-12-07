"""The UI tests an xcodebuild log lists under "Failing tests:" that never failed an assertion: the test runner crashed or
was killed under them ("Test crashed with signal term", "Restarting after unexpected exit, crash, or test timeout"), so
no "Test Case ... failed" line names them. ui.yml runs these once more, together; a test that failed an assertion is
never run again.

    python3 -I tools/xcode_crashed.py <xcodebuild.log> <test target>   one "<target>/<Suite>/<test>" per line

It reads a log and starts nothing: the workflow runs the tests it names.
"""

import re
import sys
from pathlib import Path

_LISTED = re.compile(r"^\t(\w+)\.(\w+)\(\)\s*$")
_FAILED = re.compile(r"^Test Case '-\[\w+\.(\w+) (\w+)\]' failed")


def listed(log: str) -> list[str]:
    """Each test under xcodebuild's own "Failing tests:", as "Suite.test"."""
    if "\nFailing tests:\n" not in log:
        return []
    block = log.split("\nFailing tests:\n", 1)[1]
    names = []
    for line in block.splitlines():
        m = _LISTED.match(line)
        if not m:
            break
        names.append(f"{m.group(1)}.{m.group(2)}")
    return names


def failed(log: str) -> list[str]:
    """Each test that failed an assertion, as "Suite.test"."""
    return sorted({f"{m.group(1)}.{m.group(2)}" for m in (_FAILED.match(line) for line in log.splitlines()) if m})


def crashed(log: str, target: str) -> list[str]:
    """The listed tests no assertion failed: "<target>/<Suite>/<test>", the form xcodebuild selects a test by."""
    asserted = set(failed(log))
    return [f"{target}/{name.replace('.', '/')}" for name in listed(log) if name not in asserted]


if __name__ == "__main__":
    for test in crashed(Path(sys.argv[1]).read_text(errors="replace"), sys.argv[2]):
        print(test)
