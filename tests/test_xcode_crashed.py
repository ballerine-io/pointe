"""tools/xcode_crashed.py: every UI test xcodebuild names as failing, for ui.yml to run once more. Those the test runner
crashed or was killed under ("Test crashed with signal term", "Restarting after unexpected exit") failed no assertion:
a full UI run ended red on one, 156 tests ran with no failure, the summary said nothing, and only xcodebuild's own
"Failing tests:" named DirectUITests.testAChangeIsSavedAndTheBriefFollowsIt.

    uv run pytest -q tests/test_xcode_crashed.py
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import xcode_crashed  # noqa: E402

LOG = """\
Test Case '-[PointeUITests.DirectUITests testACaughtWordCanBeSentToHerAndStopLeavesTheRestToContinue]' passed (16.424 seconds).
Test Case '-[PointeUITests.DirectUITests testAChangeIsSavedAndTheBriefFollowsIt]' started.
PointeUITests-Runner[16676:167835] [XPCErrors] [C:2] Error received: Connection interrupted.

Restarting after unexpected exit, crash, or test timeout; summary will include totals from previous launches.

Test Case '-[PointeUITests.WhisperUITests testNotNowThenBackToNormal]' failed (24.846 seconds).
\t Executed 156 tests, with 1 failure (0 unexpected) in 4793.671 (4793.866) seconds

Test session results, code coverage, and logs:
\t/Users/runner/work/_temp/ios-ui/PointeUITests.xcresult

Failing tests:
\tDirectUITests.testAChangeIsSavedAndTheBriefFollowsIt()
\tWhisperUITests.testNotNowThenBackToNormal()

** TEST EXECUTE FAILED **
"""


def test_a_test_that_crashed_and_one_that_failed_an_assertion_are_both_named_once():
    assert xcode_crashed.failing(LOG, "PointeUITests") == ["PointeUITests/DirectUITests/testAChangeIsSavedAndTheBriefFollowsIt",
                                                         "PointeUITests/WhisperUITests/testNotNowThenBackToNormal"]
    assert xcode_crashed.failed(LOG) == ["WhisperUITests.testNotNowThenBackToNormal"]


def test_a_failed_test_the_log_cut_off_before_failing_tests_is_still_named():
    cut = LOG.split("Failing tests:")[0]
    assert xcode_crashed.failing(cut, "PointeUITests") == ["PointeUITests/WhisperUITests/testNotNowThenBackToNormal"]


def test_a_clean_run_names_nothing():
    clean = "Test Case '-[PointeUITests.A b]' passed (1.0 seconds).\n** TEST EXECUTE SUCCEEDED **\n"
    assert xcode_crashed.failing(clean, "PointeUITests") == [] and xcode_crashed.failed(clean) == []


def test_the_command_prints_one_test_per_line(tmp_path):
    log = tmp_path / "xcodebuild.log"
    log.write_text(LOG)
    got = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "xcode_crashed.py"), str(log), "PointeUITests"],
                         capture_output=True, text=True, timeout=30)
    assert got.returncode == 0 and got.stdout == ("PointeUITests/DirectUITests/testAChangeIsSavedAndTheBriefFollowsIt\n"
                                                  "PointeUITests/WhisperUITests/testNotNowThenBackToNormal\n")
