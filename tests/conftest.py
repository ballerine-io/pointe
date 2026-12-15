"""Every test runs against a throwaway state dir: daemon.py reads CLAUDE_VOICE_STATE once, at import,
and a test that imports it first must never point it at the live ~/.claude-voice."""

import os
import tempfile
from pathlib import Path

_STATE = Path(tempfile.mkdtemp(prefix="cv-test-state-"))
# The token the `d` fixture (test_orchestrator.py) gives tests: the guard keeps the token of whichever state folder the
# first import read, and a module may import the daemon before that fixture does (test_brain_bench_context.py).
(_STATE / "token").write_text("secret")
(_STATE / "first-hello").write_text("")  # a Mac set up already: tests of the first call remove it (test_first_hello.py)
# and one that uses the Labs features (labs.py): tests of a new state folder make their own (test_labs.py)
(_STATE / "prefs.json").write_text('{"labs.meeting": true, "labs.people": true, "labs.challenge": true}')
os.environ["CLAUDE_VOICE_STATE"] = str(_STATE)
os.environ["POINTE_LINK_DIR"] = str(_STATE / "link")  # a daemon a test starts never rewrites ~/.local/bin/pointe
os.environ["POINTE_SYSTEM_APPLICATIONS"] = str(_STATE / "Applications")  # an uninstall a test runs never reaches /Applications
os.environ["CLAUDE_VOICE_SKIP_KEY_CHECK"] = "1"  # no test reaches a vendor with its synthetic keys (doctor.check_keys)
os.environ["POINTE_SKIP_RELEASE_CHECK"] = "1"  # nor github.com for the newest release (doctor.release_lines)
os.environ["POINTE_CERT_NAMES_HERE"] = "0"  # a certificate a test makes never names this machine's real Wi-Fi or Tailscale
# No test reaches a cluster or a cloud account through this machine's own configuration, even by accident: kubectl,
# helm and the cloud tools find no config (the fleet tests also stand in for them and fail if one runs: no_cluster_tools).
for _name in ("KUBECONFIG", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "CLOUDSDK_CONFIG"):
    os.environ[_name] = os.devnull

import faulthandler  # noqa: E402
import signal  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

import pytest  # noqa: E402

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import harnesses; import pointe.harnesses.claude_code  # noqa: E402

harnesses.claude_code.ROSTER = False  # a probe never runs the machine's real `claude agents --json`; tests that read it fake it

# Nor does a send read this machine's Claude Code settings: an empty account and no managed settings, unless a test says.
harnesses.claude_code.DEFAULT_HOME = _STATE / "claude-home"
harnesses.claude_code.MANAGED_SETTINGS = _STATE / "managed-settings.json"

from pointe import mac  # noqa: E402

mac.SYSTEM = False  # nor this Mac's idle time, power or sleep

from pointe import sinks  # noqa: E402

sinks.SYSTEM = False  # nor a sink's Keychain items, nor a real post to ntfy, Telegram or a webhook

from pointe import vendors  # noqa: E402

vendors.PRECONNECT = False  # nor a HEAD to a vendor's host when a test's voice starts or stops (vendors.preconnect)


def pytest_runtest_setup(item):
    """A conversational benchmark's tests run with its own harness importable (tests/conv_suite.py).

    And no test makes a device key or keeps a device token in this machine's Keychain: importing the daemon points the
    agent harnesses at it (agent_routes.install), so each test starts without them; a test that wants them gives its own
    (tests/test_openclaw_device.py, tests/test_openclaw_token.py)."""
    agent = sys.modules.get("pointe.harnesses.agent")
    if agent is not None:
        agent.DEVICE = lambda _agent: None
        agent.DEVICE_TOKEN = lambda _agent: None
        agent.KEEP_DEVICE_TOKEN = lambda _agent, _record: None
    key = getattr(getattr(item, "module", None), "CONV_SUITE", None)
    if key:
        import conv_suite

        conv_suite.enter(key)


def pytest_runtest_teardown(item):
    """vendors keeps a key read from the Keychain in memory, not in os.environ, so monkeypatch's restore of the
    environment does not reach it: one test's fake Keychain key must not answer the next test's lookup. memory keeps
    the owner's turns per call in the process, and every test without a call record has the same call id: one test's
    turns must not be the next one's."""
    vendors = sys.modules.get("pointe.vendors")
    if vendors is not None:
        vendors._found.clear()
    memory = sys.modules.get("pointe.memory")
    if memory is not None:
        memory._TURNS.clear()


@pytest.fixture(autouse=True)
def no_open_on_this_mac(monkeypatch):
    """No test runs macOS `open`: pair.show and pair.link open a QR picture in Preview, on the screen of the person
    working at this Mac. A test that checks what is opened replaces subprocess.run itself (tests/test_pair.py)."""
    import subprocess

    run = subprocess.run

    def run_without_open(args, *rest, **kwargs):
        if isinstance(args, (list, tuple)) and args and args[0] == "open":
            return subprocess.CompletedProcess(args, 0, "", "")
        return run(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "run", run_without_open)


@pytest.fixture
def on_a_mac(monkeypatch):
    """A test of the macOS Keychain path: keys.py, vendors.py and uninstall.py take the login keyring's path on Linux,
    where CI runs (tests/test_linux_keys.py tests that one)."""
    monkeypatch.setattr(sys, "platform", "darwin")


KEYCHAIN_OPT_IN = "POINTE_KEYCHAIN_TESTS"


def keychain_tests_run(env) -> bool:
    """Whether tests marked keychain run: in CI, or where a person asked for them (POINTE_KEYCHAIN_TESTS=1). Never by
    default on somebody's Mac: `security` asked to store an item in a keychain it cannot find puts a system dialog on
    their screen, whose default button resets their keychain (2026-11-29)."""
    return str(env.get("CI", "")).lower() in ("1", "true") or env.get(KEYCHAIN_OPT_IN) == "1"


NO_KEYCHAIN = Path(__file__).resolve().parent / "no_keychain"
if not keychain_tests_run(os.environ):
    # Where keychain tests do not run, nothing else reaches one either: the first /voice/status a worker asks read seven
    # Keychain items on the owner's Mac (vendors.has per vendor). tests/no_keychain refuses security, secret-tool and
    # osascript in this process and, through PYTHONPATH, in every Python child a test starts.
    import importlib.util  # noqa: E402

    _guard = importlib.util.spec_from_file_location("no_keychain_guard", NO_KEYCHAIN / "sitecustomize.py")
    _guard.loader.exec_module(importlib.util.module_from_spec(_guard))
    os.environ["PYTHONPATH"] = os.pathsep.join([str(NO_KEYCHAIN), *filter(None, [os.environ.get("PYTHONPATH")])])


def pytest_addoption(parser):
    parser.addoption("--runslow", action="store_true", help="run the tests marked slow too (CI and the release gate do)")


@pytest.hookimpl(tryfirst=True)  # before -m deselects, so `-m chrome` sees the marks added here
def pytest_collection_modifyitems(config, items):
    """A test marked slow (a real daemon, a long wait) runs in CI and at a release, not in the inner loop
    (tools/test-changed): without --runslow it is skipped and says why. Every test that skips without headless Chrome
    is marked chrome and slow (each starts a browser): CI runs those in a job of their own (test.yml, `page`)."""
    for item in items:
        if any("headless Chrome" in str(m.kwargs.get("reason", "")) for m in item.iter_markers("skipif")):
            item.add_marker(pytest.mark.chrome)
            item.add_marker(pytest.mark.slow)
    if not keychain_tests_run(os.environ):
        off = pytest.mark.skip(reason=f"keychain: runs in CI, or with {KEYCHAIN_OPT_IN}=1")
        for item in items:
            if "keychain" in item.keywords:
                item.add_marker(off)
    if config.getoption("--runslow"):
        return
    skip = pytest.mark.skip(reason="slow: runs in CI and at a release (--runslow)")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)


TEST_LIMIT_SECS = 300  # the slowest test takes about 100 s on CI's runner
REPORT_SECS = 240  # for pytest to write the ran-over failure: a deep asyncio traceback took over a minute in CI


class RanOver(BaseException):
    """A BaseException, so a test's own `except Exception` (a probe retried until it answers) cannot swallow it."""


_stderr = []


def _uncaptured_stderr(config):
    """The terminal's stderr, not the file pytest captures the test's into: that one is lost when faulthandler exits."""
    if not _stderr:
        capman = config.pluginmanager.getplugin("capturemanager")
        fd = getattr(getattr(getattr(capman, "_global_capturing", None), "err", None), "targetfd_save", None)
        _stderr.append(os.fdopen(os.dup(fd), "w") if isinstance(fd, int) else sys.__stderr__)
    return _stderr[0]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    """A test that waits forever fails instead: a hung link once held CI's offline job for six hours. The alarm fails
    the test with the stack it was in; a test stuck where the alarm cannot reach it (a task that swallows its cancel
    while asyncio.run shuts down) is ended REPORT_SECS later by faulthandler, which prints every thread's stack and exits
    the process: under xdist that is one worker, reported as crashed in this test, and replaced."""
    if not hasattr(signal, "SIGALRM") or threading.current_thread() is not threading.main_thread():
        return (yield)

    def ran_over(signum, frame):
        raise RanOver(f"{item.nodeid} ran over {TEST_LIMIT_SECS} s: something it waits on never comes")

    before = signal.signal(signal.SIGALRM, ran_over)
    signal.alarm(TEST_LIMIT_SECS)
    faulthandler.dump_traceback_later(TEST_LIMIT_SECS + REPORT_SECS, exit=True, file=_uncaptured_stderr(item.config))
    try:
        return (yield)
    finally:
        signal.alarm(0)
        faulthandler.cancel_dump_traceback_later()
        signal.signal(signal.SIGALRM, before)


POINTE = Path(__file__).resolve().parents[1] / "pointe"


def _from_pointe(thread: threading.Thread) -> bool:
    run = getattr(thread, "_target", None) or type(thread).run
    code = getattr(run, "__code__", None)
    return code is not None and Path(code.co_filename).is_relative_to(POINTE)


def end_daemon_threads(before: set) -> list[str]:
    """The names of the threads running Pointe's own code (pointe/) started since `before` and still running, each
    stopped where it has a stop(). Worker threads of an executor run the standard library's code and are not counted."""
    left = [t for t in threading.enumerate() if t not in before and t.is_alive() and _from_pointe(t)]
    for thread in left:
        if callable(getattr(thread, "stop", None)):
            thread.stop()
            thread.join(2)
    return [t.name for t in left]


@pytest.fixture(autouse=True)
def _write_limits_start_empty():
    """The daemon's write buckets (ratelimit.py) are one per process: a test's writes never count against the next's."""
    limits = sys.modules.get("pointe.ratelimit")
    if limits is not None:
        limits.BUCKETS.clear()
    yield


@pytest.fixture(autouse=True)
def _daemon_threads_end_with_their_test():
    """A background thread of Pointe's own that a test started ends with it, and the test fails: one left running stays
    in the xdist worker for every later test. A loop watchdog left by the daemon's lifespan once spun beside a test that
    made time.sleep a no-op, and that test went from 3 s to over 300 s (tests/test_threads_left.py)."""
    before = set(threading.enumerate())
    yield
    left = end_daemon_threads(before)
    if left:
        pytest.fail(f"this test left Pointe's background threads running: {', '.join(left)}. Stop them where they "
                    "start (the daemon's lifespan stops its watchdog when it ends).", pytrace=False)


def no_sleep(monkeypatch, module) -> None:
    """time.sleep in `module` returns at once, and waits as before everywhere else. `monkeypatch.setattr(module.time,
    "sleep", ...)` replaces the shared time module's sleep, for every thread in the worker (tests/test_threads_left.py
    checks no test does)."""
    class Time:
        sleep = staticmethod(lambda secs: None)

        def __getattr__(self, name):
            return getattr(time, name)
    monkeypatch.setattr(module, "time", Time())


@pytest.fixture(autouse=True)
def _log_sinks_end_with_their_test():
    """A loguru sink a test added, directly or through the daemon (`_start_journal` adds its journal and problem sinks),
    is removed when the test ends, and the patcher put back. Loguru is one per process: three journal sinks left by
    tests/test_http.py wrote each line of tests/test_approvals.py's journal four times. A stderr sink stays: the daemon
    puts one in place of loguru's default when it is first imported, which may happen inside any test."""
    from loguru import logger

    core = logger._core
    before, patcher = set(core.handlers), core.patcher
    yield
    for sink_id, handler in list(core.handlers.items()):
        if sink_id not in before and "sink=<stderr>" not in repr(handler):
            logger.remove(sink_id)
    core.patcher = patcher


@pytest.fixture(autouse=True)
def _harness_host_ends_with_its_test():
    """A Node a test started wires the harness host (harnesses.base.HOST) to itself; Node.stop puts it back. A test
    that never stopped its node would leave it so, and a later test in the same worker would hand its requests to that
    dead node: put back here too."""
    yield
    from pointe.harnesses.base import HOST

    owner = getattr(HOST.hold_permission, "__self__", None)
    if type(owner).__name__ == "Node":
        owner.put_host_back()


CLUSTER_TOOLS = ("kubectl", "helm", "aws", "gcloud", "eksctl")
CLUSTER_TESTS = {"test_agent_fleet", "test_agent_fleet_proof", "test_add", "test_connector_image"}


@pytest.fixture(autouse=True)
def no_cluster_tools(request, tmp_path_factory, monkeypatch):
    """The fleet tests: kubectl, helm and the cloud tools first on PATH are stand-ins that record a call and fail, so a
    test that would reach a real cluster fails instead, here and in every program it starts."""
    if request.module.__name__.rsplit(".", 1)[-1] not in CLUSTER_TESTS:
        yield None
        return
    fake = tmp_path_factory.mktemp("no-cluster-tools")
    called = fake / "called"
    for tool in CLUSTER_TOOLS:
        (fake / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >> "{called}"\necho "{tool}: not in tests" >&2\nexit 97\n')
        (fake / tool).chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ.get('PATH', '')}")
    yield called
    assert not called.exists(), f"a test ran a cluster tool: {called.read_text()}"
