"""tools/ci_shards.py: how CI splits the iPhone UI tests and the page's tests over several runners. Between them the
shards run every test exactly once, whatever the record of seconds says, and the record keeps them about even.

    uv run pytest -q tests/test_ci_shards.py
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ci_shards  # noqa: E402

RECORD = json.loads((ROOT / "tools" / "ci_shards.json").read_text())


def suites() -> set[str]:
    return set(ci_shards.declared())


def ios_shards(weights: dict, shards: int) -> list[set[str]]:
    """The suites each shard runs, as xcodebuild reads the options: shard 1 is every suite but those it skips."""
    every = suites() | set(weights)
    return [{n.split("/")[0] for n in ci_shards.chosen(ci_shards.ios_ui(shard, shards, weights), {f"{s}/t" for s in every})}
            for shard in range(1, shards + 1)]


def test_each_iphone_ui_suite_runs_in_exactly_one_of_four_shards():
    got = ios_shards(RECORD["ios-ui"], 4)
    assert all(got), "every shard runs something"
    assert sum(len(s) for s in got) == len(suites()) and set().union(*got) == suites()


def test_a_suite_newer_than_the_record_runs_in_shard_1_and_a_gone_one_costs_nothing():
    weights = {**{s: 100 for s in suites() if s != "DemoUITests"}, "GoneUITests": 500}
    got = ios_shards(weights, 4)
    assert "DemoUITests" in got[0], "a suite the record does not name runs in shard 1"
    real = [s & suites() for s in got]
    assert sum(len(s) for s in real) == len(suites()) and set().union(*real) == suites(), "each real suite once"


def test_one_shard_runs_the_whole_target_and_the_whole_suite():
    assert ci_shards.ios_ui(1, 1, RECORD["ios-ui"]) == ["-only-testing:PointeUITests"]
    assert ci_shards.page(1, 1, RECORD["page"]) == ["tests/"]


def test_the_record_keeps_the_shards_within_a_tenth_of_each_other():
    for kind, shards in (("ios-ui", 4), ("page", 3)):
        weights = RECORD[kind]
        parts = ci_shards.split(weights, shards, ci_shards.FIRST[kind])
        load = [(ci_shards.FIRST[kind] if i == 0 else 0) + sum(weights[n] for n in p) for i, p in enumerate(parts)]
        assert max(load) <= 1.1 * min(load), (kind, load)


def test_the_split_is_the_longest_first_to_the_least_loaded_and_shard_1_starts_behind():
    assert ci_shards.split({"a": 5, "b": 4, "c": 3, "d": 2}, 2) == [["a", "d"], ["b", "c"]]
    assert ci_shards.split({"a": 5, "b": 4, "c": 3}, 2, first=10) == [[], ["a", "b", "c"]]
    assert ci_shards.split({"x": 1, "y": 1}, 2) == [["x"], ["y"]], "ties go to the lower shard, by name"


def test_a_shard_after_the_first_that_would_name_nothing_refuses():
    with pytest.raises(SystemExit, match="names nothing"):
        ci_shards.ios_ui(3, 3, {"OnlyUITests": 10})


def collected() -> set[str]:
    """The files pytest collects under tests/ in CI (test.yml passes --ignore=tests/e2e)."""
    return {p.relative_to(ROOT).as_posix() for pattern in ("test_*.py", "*_test.py") for p in (ROOT / "tests").rglob(pattern)
            if not p.relative_to(ROOT).as_posix().startswith("tests/e2e/")}


def page_shards(weights: dict, shards: int) -> list[set[str]]:
    out = []
    for shard in range(1, shards + 1):
        args = ci_shards.page(shard, shards, weights)
        ignored = {a.split("=", 1)[1] for a in args if a.startswith("--ignore=")}
        out.append(collected() - ignored if args[0] == "tests/" else set(args))
    return out


def test_each_test_file_runs_in_exactly_one_of_three_page_shards():
    got = page_shards(RECORD["page"], 3)
    assert all(got) and sum(len(s) for s in got) == len(collected()) and set().union(*got) == collected()


def test_a_page_file_the_record_names_that_is_gone_is_left_out_and_a_new_one_runs_in_shard_1():
    weights = {"tests/test_gone_page.py": 5000, "tests/test_page_a11y.py": 1400, "tests/test_page_blinks.py": 1400}
    got = page_shards(weights, 3)
    assert "tests/test_gone_page.py" not in set().union(*got), "pytest refuses a path that does not exist"
    assert sum(len(s) for s in got) == len(collected()) and set().union(*got) == collected()
    assert "tests/test_ci_shards.py" in got[0], "a file the record does not name runs in shard 1"


def test_between_them_the_four_shards_expect_each_declared_test_once():
    """What each shard checks after its run (check-ios-ui): together, every `func test...()` in apps/ios/PointeUITests."""
    mine = [ci_shards.expected(shard, 4, RECORD["ios-ui"]) for shard in range(1, 5)]
    declared = {f"{s}/{t}" for s, tests in ci_shards.declared().items() for t in tests}
    assert sum(len(m) for m in mine) == len(declared) == sum(len(t) for t in ci_shards.declared().values())
    assert set().union(*mine) == declared and len(declared) > 200


def test_the_source_parse_finds_the_suites_and_tests_ci_ran():
    """The record came from CI's logs: every suite it names is a class here, and the fast tier's tests are declared."""
    assert set(RECORD["ios-ui"]) <= suites()
    fast = (ROOT / ".github/workflows/ui.yml").read_text().split("FAST_IOS: >-")[1].split("FAST_MAC")[0].split()
    assert all(name.split("/")[1] in ci_shards.declared()[name.split("/")[0]] for name in fast)


def test_a_file_with_tests_and_two_test_classes_is_refused(tmp_path, monkeypatch):
    (tmp_path / "Two.swift").write_text("class A: XCTestCase {\n    func testOne() {}\n}\nclass B: XCTestCase {}\n")
    monkeypatch.setattr(ci_shards, "UI_TESTS", tmp_path)
    monkeypatch.setattr(ci_shards, "ROOT", tmp_path.parent)
    with pytest.raises(SystemExit, match="1 tests and 2 XCTestCase classes"):
        ci_shards.declared()


LOG = """\
Test Case '-[PointeUITests.DemoUITests testTryADemo]' passed (40.5 seconds).
Test Case '-[PointeUITests.DemoUITests testLeave]' skipped (0.2 seconds).
Test Case '-[PointeUITests.SkipUITests testSkip]' failed (12.0 seconds).
"""


def test_a_shard_that_ran_each_of_its_tests_passes_the_check_and_one_that_lost_or_gained_one_does_not(tmp_path):
    (tmp_path / "xcodebuild.log").write_text(LOG)
    (tmp_path / "xcodebuild-again.log").write_text("Test Case '-[PointeUITests.SkipUITests testCrash]' passed (9.0 seconds).\n")
    got = ci_shards.ran(tmp_path)
    assert got == {"DemoUITests/testTryADemo", "DemoUITests/testLeave", "SkipUITests/testSkip", "SkipUITests/testCrash"}, \
        "skipped and failed ones ran; the run once more counts: a crash has no outcome line before it"
    assert ci_shards.check(got, set(got)) == []
    problems = ci_shards.check(got - {"DemoUITests/testLeave"} | {"OtherUITests/testX"}, got)
    assert problems == ["1 of its tests did not run: DemoUITests/testLeave", "1 tests ran that are not its own: OtherUITests/testX"]


def test_the_options_choose_a_target_a_suite_or_one_test_and_a_skip_takes_a_suite_out():
    tests = {"A/t1", "A/t2", "B/t3", "C/t4"}
    assert ci_shards.chosen(["-only-testing:PointeUITests"], tests) == tests
    assert ci_shards.chosen(["-only-testing:PointeUITests", "-skip-testing:PointeUITests/A"], tests) == {"B/t3", "C/t4"}
    assert ci_shards.chosen(["-only-testing:PointeUITests/A/t2", "-only-testing:PointeUITests/C"], tests) == {"A/t2", "C/t4"}
    assert ci_shards.chosen([], tests) == set(), "no option chooses nothing here: xcodebuild would run every target"
    assert ci_shards.chosen(["-only-testing:PointeTests/A"], tests) == set(), "another target's names are not these"


def run_check(folder: Path, options: list[str], log: str, again: str | None = None):
    (folder / "options.txt").write_text("".join(f"{o}\n" for o in options))
    (folder / "xcodebuild.log").write_text(log)
    if again is not None:
        (folder / "xcodebuild-again.log").write_text(again)
    return subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "ci_shards.py"), "check-ios-ui", str(folder)],
                          capture_output=True, text=True, timeout=30)


def case(name: str, outcome: str = "passed") -> str:
    suite, test = name.split("/")
    return f"Test Case '-[PointeUITests.{suite} {test}]' {outcome} (1.0 seconds).\n"


def test_a_full_shard_passes_the_check_when_it_ran_its_own_tests_and_fails_when_one_is_missing(tmp_path):
    options = ci_shards.ios_ui(2, 4, RECORD["ios-ui"])
    mine = ci_shards.expected(2, 4, RECORD["ios-ui"])
    got = run_check(tmp_path, options, "".join(case(n) for n in sorted(mine)))
    assert got.returncode == 0 and f"{len(mine)} of its {len(mine)} tests ran" in got.stdout, got.stdout
    got = run_check(tmp_path, options, "".join(case(n) for n in sorted(mine)[1:]))
    assert got.returncode == 1 and f"did not run: {sorted(mine)[0]}" in got.stdout, got.stdout


def test_a_test_a_crash_cut_off_is_missing_even_when_the_one_that_failed_passed_when_run_again(tmp_path):
    """The fast tier: one test failed and passed when run again, but the runner died before the next one started. The
    run once more turned the job green; the check keeps it red."""
    fast = ["DemoUITests/testTryADemoFromThePairingScreenAndLeaveIt", "SkipUITests/testSkipSitsBesideMuteWhilePointeSpeaksAndEndsTheLine"]
    options = [f"-only-testing:PointeUITests/{n}" for n in fast]
    got = run_check(tmp_path, options, case(fast[0], "failed"), again=case(fast[0]))
    assert got.returncode == 1 and f"did not run: {fast[1]}" in got.stdout, got.stdout


def test_a_name_that_chooses_no_test_fails_the_check(tmp_path):
    """xcodebuild runs nothing for a name it does not know, and passes."""
    got = run_check(tmp_path, ["-only-testing:PointeUITests/DemoUITests/testNoSuchThing"], "")
    assert got.returncode == 1 and "chooses no test: -only-testing:PointeUITests/DemoUITests/testNoSuchThing" in got.stdout


def test_a_run_that_never_started_fails_the_check(tmp_path):
    got = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "ci_shards.py"), "check-ios-ui", str(tmp_path)],
                         capture_output=True, text=True, timeout=30)
    assert got.returncode == 1 and "no options.txt" in got.stdout


def test_recording_takes_each_tests_median_and_sums_a_suite(tmp_path):
    runs = []
    for i, secs in enumerate((10, 30, 20)):
        runs.append(tmp_path / f"run{i}.log")
        runs[-1].write_text(f"Test Case '-[PointeUITests.A t1]' passed ({secs}.0 seconds).\n"
                            "Test Case '-[PointeUITests.A t2]' passed (5.0 seconds).\n"
                            "Test Case '-[PointeUITests.B t3]' failed (1.0 seconds).\n"
                            "Test Case '-[PointeUITests.B t3]' passed (7.0 seconds).\n")
    assert ci_shards.record_ios_ui(runs) == {"A": 25, "B": 7}
    junit = tmp_path / "page.xml"
    junit.write_text('<testsuites><testsuite><testcase classname="tests.test_page_blinks" name="a" time="2.5"/>'
                     '<testcase classname="tests.test_page_blinks" name="b" time="1.5"/>'
                     '<testcase classname="tests.test_mute_page" name="c" time="3"/></testsuite></testsuites>')
    assert ci_shards.record_page([junit]) == {"tests/test_mute_page.py": 3, "tests/test_page_blinks.py": 4}


def test_the_command_prints_one_option_a_line():
    got = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "ci_shards.py"), "ios-ui", "2", "4"],
                         capture_output=True, text=True, timeout=30)
    assert got.returncode == 0 and got.stdout.splitlines() == ci_shards.ios_ui(2, 4, RECORD["ios-ui"])
    bad = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "ci_shards.py"), "page", "4", "3"],
                         capture_output=True, text=True, timeout=30)
    assert bad.returncode != 0 and "no shard 4 of 3" in bad.stderr
