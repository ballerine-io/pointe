"""Which CI jobs a push starts (CONTRIBUTING.md, "How to test"). The offline suite and the supply-chain gate run on every
push; the macOS jobs (apps.yml, ui.yml) only when something they build or read changes, and on a release tag. A path
filter that misses a file the Swift tests read lets a daemon change break the apps unseen until the next apps push."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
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
    runs = {job: " ".join(step.get("run", "") for step in doc["jobs"][job]["steps"]) for job in ("offline", "page")}
    assert all("-n auto" in run and "--runslow" in run for run in runs.values())
    assert '-m "not chrome and not serial"' in runs["offline"] and '-m "serial and not chrome"' in runs["offline"]
    assert '-m "chrome and not serial"' in runs["page"] and '-m "chrome and serial"' in runs["page"], "between them, every test"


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
    ios = " ".join(step.get("run", "") for step in doc["jobs"]["ios-ui"]["steps"])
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
    suite alone took 72 minutes at 0.11.2 and 102 on 2026-11-30 (run 46345282180), and the next run timed out at 120."""
    job = yaml.safe_load((WORKFLOWS / "ui.yml").read_text())["jobs"]["ios-ui"]
    assert job["timeout-minutes"] >= 180


def _runs(workflow: Path) -> list[tuple[str, str]]:
    doc = yaml.safe_load(workflow.read_text())
    return [(f"{workflow.name}:{job}:{step.get('name', '')}", step.get("run", "")) for job, spec in doc["jobs"].items()
            for step in spec.get("steps", [])]


APT_INSTALL = ROOT / "tools" / "ci_apt_install.sh"


def test_every_apt_install_in_ci_goes_through_the_one_script():
    """linux-hub failed on and off with "Package 'gnome-keyring' has no installation candidate". One script holds the
    retries and the second mirror; a workflow that types apt-get install itself has neither."""
    found = []
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        for where, run in _runs(workflow):
            assert not re.search(r"apt-get [^\n]*\binstall\b", run), f"{where}: use tools/ci_apt_install.sh"
            found += [where for line in run.splitlines() if line.strip().startswith("tools/ci_apt_install.sh ")]
    assert any("linux-hub" in w for w in found), "the keyring step installs gnome-keyring through the script"


def _apt(tmp_path, apt_get: str, tries: str = "4"):
    """tools/ci_apt_install.sh with stand-ins: apt-get as given, an apt-cache and a sleep that do nothing, and a sudo
    that runs only those two and writes nothing else down but what it was asked."""
    import subprocess

    fake, calls = tmp_path / "fake", tmp_path / "calls"
    fake.mkdir()
    (fake / "apt-get").write_text(f'#!/bin/bash\necho "apt-get $*" >> {calls}\n{apt_get}\n')
    (fake / "apt-cache").write_text("#!/bin/sh\nexit 0\n")
    (fake / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (fake / "sudo").write_text(f'#!/bin/bash\ncase "$1" in apt-get|apt-cache) exec "$@" ;; esac\necho "sudo $*" >> {calls}\n')
    for f in fake.iterdir():
        f.chmod(0o755)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path), "UBUNTU_CODENAME": "noble", "APT_TRIES": tries}
    got = subprocess.run(["bash", str(APT_INSTALL), "gnome-keyring", "libsecret-tools", "dbus"], env=env,
                         capture_output=True, text=True, timeout=30)
    return got, calls.read_text().splitlines() if calls.exists() else []


# The runner's own sources hold no candidate (what linux-hub saw: update in under a second, then "Unable to locate
# package libsecret-tools" on every try); only a sources list of the script's own, passed by option, finds them.
NO_CANDIDATE_ON_THE_RUNNERS_MIRROR = ('case "$*" in *install*) [[ "$*" == *Dir::Etc::SourceList=* ]] && exit 0; '
                                      'echo "E: Unable to locate package libsecret-tools" >&2; exit 100 ;; esac; exit 0')


def test_a_mirror_with_no_candidate_is_left_for_the_primary_archive(tmp_path):
    got, calls = _apt(tmp_path, NO_CANDIDATE_ON_THE_RUNNERS_MIRROR)
    assert got.returncode == 0, got.stdout + got.stderr
    installs = [c for c in calls if " install " in c]
    assert len(installs) == 3 and all("SourceList" not in c for c in installs[:2]) and "SourceList" in installs[2], calls
    own = re.search(r"Dir::Etc::SourceList=(\S+)", installs[2]).group(1)
    assert Path(own).read_text().splitlines() == [
        f"deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu {suite} main universe"
        for suite in ("noble", "noble-updates", "noble-security")]
    assert Path(own).parent == tmp_path, "no file under /etc changes"
    updates = [c for c in calls if " update" in c]
    assert len(updates) == 3 and all("APT::Update::Error-Mode=any" in c for c in updates), calls
    root = [c for c in calls if c.startswith("sudo ")]  # the glob is expanded where the lists exist (a Linux runner)
    assert len(root) == 2 and all(c.startswith("sudo rm -rf /var/lib/apt/lists/") for c in root), calls
    assert "Unable to locate package libsecret-tools" in got.stdout, "each failed try shows what apt said"


def test_a_partial_index_is_a_failed_try_and_the_next_one_reads_it_again(tmp_path):
    flaky = (f'case "$*" in *update*) [ -e {tmp_path}/once ] && exit 0; touch {tmp_path}/once; '
             'echo "E: Failed to fetch ... Hash Sum mismatch" >&2; exit 100 ;; esac; exit 0')
    got, calls = _apt(tmp_path, flaky)
    assert got.returncode == 0 and "SourceList" not in " ".join(calls), calls
    assert [c.split()[-1] for c in calls if c.startswith("apt-get") and " update" in c] == ["-qq", "-qq"], calls


def test_when_every_try_fails_the_step_fails(tmp_path):
    got, calls = _apt(tmp_path, 'case "$*" in *install*) exit 100 ;; esac; exit 0', tries="3")
    assert got.returncode == 1 and "apt-get failed 3 times" in got.stdout, got.stdout


def _ios_ui_step() -> str:
    steps = yaml.safe_load((WORKFLOWS / "ui.yml").read_text())["jobs"]["ios-ui"]["steps"]
    return next(s["run"] for s in steps if s.get("name") == "PointeUITests, in the simulator")


def _run_ios_ui_step(tmp_path, log: str, status: int, pictured: list[str]):
    """The step as CI runs it (bash -e), with xcodebuild and xcrun stand-ins: xcodebuild writes `log`, leaves a
    FailureShots picture for each name in `pictured`, and exits `status`. Returns (stdout, the job summary)."""
    import subprocess

    out, fake, summary = tmp_path / "out", tmp_path / "fake", tmp_path / "summary.md"
    fake.mkdir()
    (tmp_path / "log").write_text(log)
    shots = " ".join(f'"$OUT/failures/{n}.png"' for n in pictured)
    (fake / "xcodebuild").write_text(f'#!/bin/bash\nlog=""; for a in "$@"; do :; done\ncat "{tmp_path}/log"\n'
                                     f'[ -z "{shots}" ] || touch {shots}\nexit {status}\n')
    (fake / "xcrun").write_text("#!/bin/sh\nexit 0\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "OUT": str(out), "DD": str(tmp_path / "dd"), "SIM": "SIM-ID",
           "FULL": "true", "FAST_IOS": "", "ONLY": "", "GITHUB_STEP_SUMMARY": str(summary), "HOME": str(tmp_path)}
    got = subprocess.run(["bash", "-e", "-c", _ios_ui_step()], cwd=ROOT / "apps" / "ios", env=env, capture_output=True,
                         text=True, timeout=60)
    return got, summary.read_text() if summary.exists() else ""


def test_a_ui_test_that_failed_once_in_a_green_run_is_a_warning_in_the_summary(tmp_path):
    """A green run uploaded ios-ui-failures for two tests that failed and then passed, and its summary said nothing:
    a retried failure reads as a pass unless it is named."""
    passed = ("Test Case '-[PointeUITests.MachinesUITests testATapMovesCalls]' passed (3.1 seconds).\n"
              "Executed 2 tests, with 0 failures (0 unexpected) in 9.0 seconds\n** TEST SUCCEEDED **\n")
    got, summary = _run_ios_ui_step(tmp_path, passed, 0, ["PointeUITests-MachinesUITests-testATapMovesCalls"])
    assert got.returncode == 0, got.stderr
    assert "Failed once, then passed" in summary and "MachinesUITests testATapMovesCalls" in summary, summary
    assert "::warning" in got.stdout and "MachinesUITests testATapMovesCalls" in got.stdout, got.stdout
    (tmp_path / "clean").mkdir()
    got, summary = _run_ios_ui_step(tmp_path / "clean", passed, 0, [])
    assert got.returncode == 0 and "Failed once" not in summary and "::warning" not in got.stdout, summary
    assert "Failed:\n- none" in summary, summary  # the list's own empty case
