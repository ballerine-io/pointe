"""The Linux hub e2e (tests/e2e/linux_hub/driver.py) as CI runs it, and what docs/linux.md says it covers. The run
itself is CI's `linux-hub-e2e` job; this holds its shape: the release install.sh installed is what runs, on Ubuntu
24.04, and the fake hub can never start a keychain tool."""

import importlib.util
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT / "tests" / "e2e" / "linux_hub" / "hub.py"


def job() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "test.yml").read_text())["jobs"]["linux-hub-e2e"]


def test_the_job_runs_the_driver_on_ubuntu_24_04_against_the_installed_release():
    j = job()
    assert j["runs-on"] == "ubuntu-24.04"
    steps = "\n".join(str(s.get("run", "")) for s in j["steps"])
    assert "bash install.sh --hub --yes --version 9.9.9" in steps
    assert "tests/e2e/linux_hub/driver.py --tree ~/.pointe/9.9.9" in steps
    assert "--python ~/.pointe/9.9.9/.venv/bin/python" in steps
    assert 'exit "${PIPESTATUS[0]}"' in steps, "the driver's exit code fails the job, not tee's"
    uploads = [s for s in j["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
    assert uploads and uploads[0]["if"] == "${{ !cancelled() }}", "a failed run still leaves its logs and screenshots"


def test_the_linux_doc_names_what_ci_runs_and_claims_no_one_off_run():
    doc = (ROOT / "docs" / "linux.md").read_text()
    tested = " ".join(doc[doc.index("**What is tested on Linux.**"):doc.index("## Install")].split())
    for named in ("linux-hub-e2e", "tests/e2e/linux_hub/driver.py", "pointe node join", "yes for this session",
                  "drive mode", "keep shop quiet", "direct conversation", "quick-settings", "test_integration_join"):
        assert named in tested, named
    done, untested = tested.split("**Not tested on Linux:**")
    assert "real login keyring" in done and "real tmux" in untested, "fakes in CI are not the real thing"
    assert "What was tested on Linux" not in doc


def test_the_fake_hub_refuses_a_keychain_tool_before_it_starts():
    """Run in a child process: _refuse_keychains replaces subprocess.run and Popen in the process it runs in. The path
    does not exist, so an unguarded call would fail too, with another error."""
    code = ("import importlib.util, subprocess, sys; "
            "spec = importlib.util.spec_from_file_location('hub', sys.argv[1]); hub = importlib.util.module_from_spec(spec); "
            "spec.loader.exec_module(hub); hub._refuse_keychains()\n"
            "for tool in ('security', 'secret-tool'):\n"
            "    for start in (subprocess.run, subprocess.Popen):\n"
            "        try:\n"
            "            start(['/nonexistent/bin/' + tool, 'help'])\n"
            "        except OSError as e:\n"
            "            assert 'the e2e hub starts no ' + tool in str(e), e\n"
            "        else:\n"
            "            raise SystemExit('started ' + tool)\n"
            "print(subprocess.run(['true']).returncode)")
    done = subprocess.run([sys.executable, "-I", "-c", code, str(HUB)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stdout.strip() == "0", done.stderr[-1500:]


def test_the_fake_hub_imports_without_a_state_folder():
    spec = importlib.util.spec_from_file_location("linux_hub_fake", HUB)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # nothing runs at import: main() takes the tree and the port
    assert callable(module.main)


def test_the_hub_job_reads_a_key_from_a_real_keyring_after_a_control_without_one():
    hub = yaml.safe_load((ROOT / ".github" / "workflows" / "test.yml").read_text())["jobs"]["linux-hub"]
    steps = "\n".join(str(s.get("run", "")) for s in hub["steps"])
    assert "gnome-keyring-daemon --unlock" in steps and "dbus-run-session" in steps
    assert "tests/e2e/linux_hub/keyring.py ~/.pointe/9.9.9" in steps, "the installed release, not the checkout"
    script = (ROOT / "tests" / "e2e" / "linux_hub" / "keyring.py").read_text()
    assert script.index("(the control)") < script.index("save(ITEM, KEY) is None"), "the hub starts without a voice before the key is saved"
    assert 'os.environ.get("CI") == "true"' in script and 'sys.platform == "linux"' in script, "never on a person's keyring"


def _driver():
    spec = importlib.util.spec_from_file_location("linux_hub_driver", ROOT / "tests" / "e2e" / "linux_hub" / "driver.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _logged(at: float, what: str) -> str:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)) + f".{int(round(at % 1 * 1000)):03d}"
    return f"{stamp} | DEBUG    | pipecat.transports.base_output:_bot_x:751 - {what}\n"


def test_a_read_out_handed_to_the_mouth_before_its_start_is_logged_is_not_silence():
    """CI on 2026-11-30 (0.12.0): the read-out reached the mouth 12 ms before "Bot started speaking" was logged; the old check
    (the last stop after the last start) read the previous line's stop as silence, the test's "yes for this session"
    landed over the read-out, and the daemon rightly asked again."""
    quiet_now, t0 = _driver().quiet_now, 1_800_000_000.0
    log = _logged(t0 + 31.804, "Bot stopped speaking")  # "Sent to docs. Approved." ends
    said = [t0 + 32.225]  # the read-out is handed to the mouth
    assert log.rfind("Bot stopped speaking") > log.rfind("Bot started speaking"), "the old check: quiet"
    assert not quiet_now(log, said)
    log += _logged(t0 + 32.237, "Bot started speaking")
    assert not quiet_now(log, said)
    log += _logged(t0 + 34.542, "Bot stopped speaking")
    assert quiet_now(log, said)
    assert quiet_now("", []) and not quiet_now("", [t0])


def test_a_warm_up_the_voice_never_plays_is_not_a_line_waiting_to_be_said():
    """Local run 2026-11-30: "talk to wren" warmed "Sent to wren." and "Asking wren." (phrases.warm) right after the
    voice stopped; counted as speech, they kept the voice "about to speak" and the next wait for quiet timed out."""
    driver, t0 = _driver(), 1_800_000_000.0
    log = _logged(t0 + 12.830, "Bot stopped speaking")
    rows = [{"at": t0 + 9.824, "text": "wren. Say back to leave."},
            {"at": t0 + 12.953, "text": "Sent to wren.", "warm": True}, {"at": t0 + 12.954, "text": "Asking wren.", "warm": True}]
    assert not driver.quiet_now(log, [r["at"] for r in rows])
    assert driver.quiet_now(log, [r["at"] for r in driver.spoken(rows)])
    hub = (ROOT / "tests" / "e2e" / "linux_hub" / "hub.py").read_text()
    assert 'str(context_id).startswith("warm-")' in hub, "the fake mouth marks phrases.warm's context ids"
    assert 'context_id = f"warm-' in (ROOT / "pointe" / "phrases.py").read_text(), "phrases.warm still names them so"
