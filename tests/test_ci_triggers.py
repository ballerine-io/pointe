"""Which CI jobs a push starts (CONTRIBUTING.md, "How to test"). The offline suite and the supply-chain gate run on every
push; the macOS jobs (apps.yml, ui.yml) only when something they build or read changes, and on a release tag. A path
filter that misses a file the Swift tests read lets a daemon change break the apps unseen until the next apps push."""

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ci_shards  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
SWIFT_TESTS = ("apps/PointeKit/Tests", "apps/ios/PointeTests", "apps/macos/PointeMacTests")
# Literals in the Swift tests that name a repository path but are not read from the repository.
NOT_READ = {"bin/voice-daemon": "LocatorTests makes this file in a temporary folder"}


def triggers(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())[True]  # PyYAML reads the key `on` as True


def covered(path: str, patterns: list[str]) -> bool:
    return any(path.startswith(p[:-2]) if p.endswith("/**") else path == p for p in patterns)


def test_every_repository_file_a_swift_test_reads_starts_the_apps_jobs():
    paths = triggers("apps.yml")["push"]["paths"]
    read = set()
    for folder in SWIFT_TESTS:
        for swift in (ROOT / folder).rglob("*.swift"):
            for literal in re.findall(r'"([A-Za-z0-9_./-]+)"', swift.read_text()):
                path = re.sub(r"^(\.\./)+", "", literal)
                if path and path[0] not in "/." and not path.startswith("apps/") and path not in NOT_READ and (ROOT / path).is_file():
                    read.add(path)
    assert "pointe/ui.html" in read and "install.sh" in read  # the scan still finds what it is for
    missing = sorted(p for p in read if not covered(p, paths))
    assert not missing, f"read by a Swift test but missing from apps.yml's paths: {missing}"


def test_the_apps_and_ui_jobs_run_on_a_pull_request_by_the_same_paths_and_on_every_release_tag():
    for name in ("apps.yml", "ui.yml"):
        on = triggers(name)
        assert on["push"]["paths"] == on["pull_request"]["paths"], name
        assert covered(f".github/workflows/{name}", on["push"]["paths"]), f"{name}: its own edits must run it"
        assert on["push"]["tags"] == ["v*"], f"{name}: a release tag runs it whatever changed"


def test_the_offline_suite_the_page_and_the_supply_chain_gate_run_on_every_push_in_parallel_with_the_slow_tests():
    doc = yaml.safe_load((WORKFLOWS / "test.yml").read_text())
    assert doc[True] == ["push", "pull_request"], "no path filter: offline is a required check"
    assert {"offline", "page", "supply-chain"} <= doc["jobs"].keys()
    runs = {job: " ".join(step.get("run", "") for step in doc["jobs"][job]["steps"]) for job in ("offline", "page-shard")}
    assert all("-n auto" in run and "--runslow" in run for run in runs.values())
    assert '-m "not chrome and not serial"' in runs["offline"] and '-m "serial and not chrome"' in runs["offline"]
    assert '-m "chrome and not serial"' in runs["page-shard"] and '-m "chrome and serial"' in runs["page-shard"], "between them, every test"
    shard = doc["jobs"]["page-shard"]
    assert "tools/ci_shards.py page" in runs["page-shard"], "each shard its files (tests/test_ci_shards.py: every file once)"
    assert shard["strategy"]["matrix"]["shard"] == [1, 2, 3] and shard["env"]["SHARDS"] == "${{ strategy.job-total }}"
    serial = next(step for step in shard["steps"] if '-m "chrome and serial"' in step.get("run", ""))
    assert "matrix.shard == 1" in serial["if"] and " tests/ " in serial["run"], "the serial page tests once, from every file"
    page = doc["jobs"]["page"]
    assert page["needs"] == "page-shard" and '[ "$RESULT" = success ]' in page["steps"][0]["run"], "`page` is red when a shard is"


def test_the_keychain_tests_run_on_a_mac_on_every_push():
    """The tests marked keychain that need macOS's own `security` (tests/test_key_save.py) skip on Linux, where the other
    jobs run: a Mac job runs them, opted in by name rather than by CI alone."""
    job = yaml.safe_load((WORKFLOWS / "test.yml").read_text())["jobs"]["keychain-macos"]
    assert job["runs-on"].startswith("macos")
    tests = [step for step in job["steps"] if "pytest" in step.get("run", "")]
    assert len(tests) == 1 and "-m keychain" in tests[0]["run"] and "--runslow" in tests[0]["run"]
    assert tests[0]["env"]["POINTE_KEYCHAIN_TESTS"] == "1"


def test_a_newer_push_to_main_cancels_the_older_ui_run_and_nothing_cancels_a_tags_run():
    concurrency = yaml.safe_load((WORKFLOWS / "ui.yml").read_text())["concurrency"]
    group = concurrency["group"]
    assert "github.ref == 'refs/heads/main'" in group and "github.event_name == 'push'" in group, "main pushes share one group"
    assert "github.run_id" in group, "every other run, a tag's above all, has a group of its own"


FULL_WHEN = "github.event_name == 'schedule' || github.ref_type == 'tag' || (github.event_name == 'workflow_dispatch' && inputs.tier != 'fast')"


def test_a_push_runs_the_critical_ui_flows_and_the_nightly_a_tag_and_a_dispatch_run_every_ui_test():
    """CONTRIBUTING.md, "How to test": a push to main or a pull request runs the critical flows only (FAST_IOS, FAST_MAC);
    the nightly, a dispatch and a release tag run every UI test. tools/release waits for the tag's run and takes its
    screenshots from it, so a tag is always full. A name xcodebuild does not know runs nothing and passes: each named
    test must be in its suite's file."""
    doc = yaml.safe_load((WORKFLOWS / "ui.yml").read_text())
    assert doc[True]["schedule"] and "workflow_dispatch" in doc[True]
    assert doc["env"]["FULL"] == "${{ " + FULL_WHEN + " }}"
    assert FULL_WHEN in doc["jobs"]["mac-smoke"]["if"], "the Mac smoke runs in the full tier only"
    assert FULL_WHEN in doc["jobs"]["ios-ui-shard"]["strategy"]["matrix"]["shard"] and "inputs.only == ''" in \
        doc["jobs"]["ios-ui-shard"]["strategy"]["matrix"]["shard"], "the full tier with no `only` is the one in shards"
    ios = " ".join(step.get("run", "") for step in doc["jobs"]["ios-ui-shard"]["steps"])
    mac = " ".join(step.get("run", "") for step in doc["jobs"]["mac-xcuitest"]["steps"])
    assert "$FAST_IOS" in ios and "$FAST_MAC" in mac
    for var, folder in (("FAST_IOS", "apps/ios/PointeUITests"), ("FAST_MAC", "apps/macos/PointeMacUITests")):
        names = doc["env"][var].split()
        assert 4 <= len(names) <= 15, f"{var}: the critical flows, not a second full suite"
        for name in names:
            suite, test = name.split("/")
            files = [p for p in (ROOT / folder).glob("*.swift") if re.search(rf"\bclass {suite}\b", p.read_text())]
            assert len(files) == 1 and f"func {test}(" in files[0].read_text(), f"{var}: {name} is not a test in {folder}"


def test_the_iphone_ui_job_has_room_for_the_whole_suite():
    """The tag's ui run gates a release, and a job that times out is reported cancelled with no artifacts. The iPhone
    suite alone took 72 minutes at 0.11.2 and 102 on 2026-11-30 (run 46345282180), and the next run timed out at 120.
    The full tier splits it in four, but a dispatch's `only` can still name all of it in one shard."""
    job = yaml.safe_load((WORKFLOWS / "ui.yml").read_text())["jobs"]["ios-ui-shard"]
    assert job["timeout-minutes"] >= 180


def test_ios_ui_is_red_when_a_shard_is_and_each_shard_checks_it_ran_its_own_tests():
    """`ios-ui` keeps the job's name; tools/release downloads ios-ui-screenshots-*; a failed test's screen is in
    ios-ui-failures-<shard> (CONTRIBUTING.md)."""
    jobs = yaml.safe_load((WORKFLOWS / "ui.yml").read_text())["jobs"]
    gate = jobs["ios-ui"]
    assert gate["needs"] == "ios-ui-shard" and gate["if"] == "${{ !cancelled() }}"
    assert gate["steps"][0]["env"]["RESULT"] == "${{ needs.ios-ui-shard.result }}" and '[ "$RESULT" = success ]' in gate["steps"][0]["run"]
    shard = jobs["ios-ui-shard"]["steps"]
    names = {step["with"]["name"] for step in shard if "upload-artifact" in step.get("uses", "")}
    assert {f"ios-ui-{a}-${{{{ matrix.shard }}}}" for a in ("screenshots", "failures", "flaky", "xcresult")} == names
    check = next(step for step in shard if "check-ios-ui" in step.get("run", ""))
    assert check["if"] == "${{ !cancelled() }}", "every tier: the fast tier and `only` runs too"
    assert 'check-ios-ui "$OUT"' in check["run"] and "status=$?" in check["run"]


def _ios_ui_step(name: str = "PointeUITests, in the simulator", job: str = "ios-ui-shard") -> str:
    steps = yaml.safe_load((WORKFLOWS / "ui.yml").read_text())["jobs"][job]["steps"]
    return next(s["run"] for s in steps if s.get("name") == name)


def _run_ios_ui_step(tmp_path, runs: list[tuple[str, int]], pictured: list[str] = (), **env):
    """The step as CI runs it (bash -e), with xcodebuild and xcrun stand-ins: the nth xcodebuild writes runs[n]'s log and
    exits with its status, and the first leaves a FailureShots picture for each name in `pictured`. Returns (the
    process, the job summary, each xcodebuild's arguments, the flaky list or None)."""
    import subprocess

    out, fake, summary = tmp_path / "out", tmp_path / "fake", tmp_path / "summary.md"
    fake.mkdir()
    for n, (log, status) in enumerate(runs, 1):
        (tmp_path / f"log{n}").write_text(log)
        (tmp_path / f"status{n}").write_text(str(status))
    shots = " ".join(f'"$OUT/failures/{n}.png"' for n in pictured)
    (fake / "xcodebuild").write_text(f'#!/bin/bash\nn=$(( $(cat "{tmp_path}/count" 2>/dev/null || echo 0) + 1 ))\n'
                                     f'echo "$n" > "{tmp_path}/count"\nprintf "%s\\n" "$@" > "{tmp_path}/args$n"\n'
                                     f'cat "{tmp_path}/log$n"\n[ "$n" != 1 ] || [ -z "{shots}" ] || touch {shots}\n'
                                     f'exit "$(cat "{tmp_path}/status$n")"\n')
    (fake / "xcrun").write_text("#!/bin/sh\nexit 0\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    base = {"PATH": f"{fake}:/usr/bin:/bin", "OUT": str(out), "DD": str(tmp_path / "dd"), "SIM": "SIM-ID", "FULL": "true",
            "FAST_IOS": "", "ONLY": "", "SHARD": "1", "SHARDS": "1", "GITHUB_STEP_SUMMARY": str(summary), "HOME": str(tmp_path)}
    got = subprocess.run(["bash", "-e", "-c", _ios_ui_step()], cwd=ROOT / "apps" / "ios", env={**base, **env},
                         capture_output=True, text=True, timeout=60)
    calls = [(tmp_path / f"args{n}").read_text().splitlines() for n in range(1, len(runs) + 1) if (tmp_path / f"args{n}").exists()]
    flaky = out / "flaky.txt"
    return got, summary.read_text() if summary.exists() else "", calls, flaky.read_text() if flaky.exists() else None


PASSED = ("Test Case '-[PointeUITests.MachinesUITests testATapMovesCalls]' passed (3.1 seconds).\n"
          "Executed 2 tests, with 0 failures (0 unexpected) in 9.0 seconds\n** TEST SUCCEEDED **\n")
FAILED_ONE = ("Test Case '-[PointeUITests.MachinesUITests testATapMovesCalls]' passed (3.1 seconds).\n"
              "Test Case '-[PointeUITests.SkipUITests testSkipEndsTheLine]' failed (8.0 seconds).\n"
              "Executed 2 tests, with 1 failure (0 unexpected) in 11.0 seconds\n\nFailing tests:\n"
              "\tSkipUITests.testSkipEndsTheLine()\n\n** TEST EXECUTE FAILED **\n")
AGAIN_PASSED = ("Test Case '-[PointeUITests.SkipUITests testSkipEndsTheLine]' passed (7.5 seconds).\n"
                "Executed 1 test, with 0 failures (0 unexpected) in 7.5 seconds\n** TEST EXECUTE SUCCEEDED **\n")
AGAIN_FAILED = ("Test Case '-[PointeUITests.SkipUITests testSkipEndsTheLine]' failed (7.5 seconds).\n"
                "Executed 1 test, with 1 failure (0 unexpected) in 7.5 seconds\n** TEST EXECUTE FAILED **\n")


def test_a_ui_test_that_failed_once_in_a_green_run_is_a_warning_in_the_summary(tmp_path):
    """A green run uploaded ios-ui-failures for two tests that failed and then passed, and its summary said nothing:
    a retried failure reads as a pass unless it is named."""
    got, summary, _, flaky = _run_ios_ui_step(tmp_path, [(PASSED, 0)], ["PointeUITests-MachinesUITests-testATapMovesCalls"])
    assert got.returncode == 0, got.stderr
    assert "Flaky: failed, then passed" in summary and "MachinesUITests testATapMovesCalls" in summary, summary
    assert "::warning" in got.stdout and "MachinesUITests testATapMovesCalls" in got.stdout, got.stdout
    assert flaky == "MachinesUITests testATapMovesCalls\n"
    (tmp_path / "clean").mkdir()
    got, summary, _, flaky = _run_ios_ui_step(tmp_path / "clean", [(PASSED, 0)])
    assert got.returncode == 0 and "Flaky" not in summary and "::warning" not in got.stdout and flaky is None, summary
    assert "Failed on the first run:\n- none" in summary, summary  # the list's own empty case


def test_a_test_that_fails_then_passes_when_run_once_more_passes_the_job_and_is_named_flaky(tmp_path):
    got, summary, calls, flaky = _run_ios_ui_step(tmp_path, [(FAILED_ONE, 65), (AGAIN_PASSED, 0)])
    assert got.returncode == 0, got.stdout + got.stderr
    assert "-only-testing:PointeUITests/SkipUITests/testSkipEndsTheLine" in calls[1], "the run once more is that test"
    assert not any("MachinesUITests" in a for a in calls[1]), "and only that test"
    assert flaky == "SkipUITests testSkipEndsTheLine\n"
    assert "::warning title=Flaky UI test::SkipUITests testSkipEndsTheLine" in got.stdout
    assert "Run once more (each passed)" in summary and "Flaky: failed, then passed" in summary, summary


def test_a_test_that_fails_again_keeps_the_job_red_and_is_not_flaky(tmp_path):
    got, summary, calls, flaky = _run_ios_ui_step(tmp_path, [(FAILED_ONE, 65), (AGAIN_FAILED, 65)])
    assert got.returncode != 0 and len(calls) == 2 and flaky is None
    assert "not each passed: the job stays red" in summary, summary


def test_a_run_once_more_that_ends_green_without_the_test_passing_keeps_the_job_red(tmp_path):
    skipped = ("Test Case '-[PointeUITests.SkipUITests testSkipEndsTheLine]' skipped (0.1 seconds).\n"
               "Executed 1 test, with 1 test skipped and 0 failures (0 unexpected) in 0.1 seconds\n** TEST EXECUTE SUCCEEDED **\n")
    got, _, _, flaky = _run_ios_ui_step(tmp_path, [(FAILED_ONE, 65), (skipped, 0)])
    assert got.returncode != 0 and flaky is None


def test_a_test_the_runner_crashed_under_runs_once_more_too(tmp_path):
    crashed = ("Test Case '-[PointeUITests.SkipUITests testSkipEndsTheLine]' started.\n"
               "Restarting after unexpected exit, crash, or test timeout; summary will include totals from previous launches.\n"
               "Executed 1 test, with 1 failure (0 unexpected) in 4.0 seconds\n\nFailing tests:\n"
               "\tSkipUITests.testSkipEndsTheLine()\n\n** TEST EXECUTE FAILED **\n")
    got, _, calls, flaky = _run_ios_ui_step(tmp_path, [(crashed, 65), (AGAIN_PASSED, 0)])
    assert got.returncode == 0 and len(calls) == 2 and flaky == "SkipUITests testSkipEndsTheLine\n", got.stdout


def test_a_red_run_that_names_no_failed_test_stays_red_and_is_not_run_again(tmp_path):
    broken = "xcodebuild: error: Failed to install or launch the test runner.\n** TEST EXECUTE FAILED **\n"
    got, _, calls, _ = _run_ios_ui_step(tmp_path, [(broken, 65), (AGAIN_PASSED, 0)])
    assert got.returncode != 0 and len(calls) == 1


def test_a_shard_of_the_full_tier_runs_only_its_suites_and_keeps_its_options_for_the_check(tmp_path):
    got, _, calls, _ = _run_ios_ui_step(tmp_path, [(PASSED, 0)], SHARD="3", SHARDS="4")
    assert got.returncode == 0, got.stderr
    chosen = [a for a in calls[0] if a.startswith(("-only-testing:", "-skip-testing:"))]
    assert chosen == ci_shards.ios_ui(3, 4, json.loads(ci_shards.RECORD.read_text())["ios-ui"])
    assert (tmp_path / "out" / "options.txt").read_text().split() == chosen
    (tmp_path / "fast").mkdir()
    got, _, calls, _ = _run_ios_ui_step(tmp_path / "fast", [(PASSED, 0)], FULL="false", FAST_IOS="DemoUITests/testA SkipUITests")
    assert [a for a in calls[0] if a.startswith("-only-testing:")] == ["-only-testing:PointeUITests/DemoUITests/testA",
                                                                      "-only-testing:PointeUITests/SkipUITests"]


def test_the_page_job_has_room_for_its_suite():
    """The page job's timeout is a backstop for a hang (a test that hangs fails by itself, tests/conftest.py). Its Chrome
    suite alone took 17 min 50 s on GitHub's runner on 2026-12-13 (run 49153329208), so a 20-minute backstop cancelled
    green runs. Each of the three page shards runs about a third of it, under the same backstop."""
    job = yaml.safe_load((WORKFLOWS / "test.yml").read_text())["jobs"]["page-shard"]
    assert job["timeout-minutes"] >= 30
