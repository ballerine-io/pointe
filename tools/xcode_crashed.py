"""Every UI test an xcodebuild log names as failing, for ui.yml to run once more, together. One failed an assertion (its
"Test Case ... failed" line), or the test runner crashed or was killed under it ("Test crashed with signal term",
"Restarting after unexpected exit, crash, or test timeout"): no "Test Case ... failed" line names that one, only
xcodebuild's own "Failing tests:".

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


def failing(log: str, target: str) -> list[str]:
    """Each failed test once, those xcodebuild listed first: "<target>/<Suite>/<test>", the form it selects a test by."""
    return [f"{target}/{name.replace('.', '/')}" for name in dict.fromkeys([*listed(log), *failed(log)])]


if __name__ == "__main__":
    for test in failing(Path(sys.argv[1]).read_text(errors="replace"), sys.argv[2]):
        print(test)
