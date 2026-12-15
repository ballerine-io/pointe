"""A first-time user's clean install, after the documented standalone install (docs/install.md, "The standalone
install"; README, Install): CI's nightly clean-install job runs it on fresh macOS and Ubuntu runners, with no key and no
vendor call. The workflow runs install.sh itself, exactly as a user would; this checks everything after it:

1. `pointe version` says the version installed.
2. `pointe setup` with no terminal and no key lists the setups and says which to start with, and `pointe start` with
   no Claude Code says it needs it and that `pointe open` starts Pointe, and starts nothing.
3. `pointe open` starts Pointe and opens the page. On Linux, `pointe open` with no browser to open (none installed, or
   no desktop) exits 0 and says where the page is, by a one-time code and without printing its key. The system's opener (`open` on a Mac, `xdg-open` on Linux) is a
   stand-in that writes down the address, so no window opens; the page goes to the browsers below instead.
4. The page, in headless Chrome (and Firefox through geckodriver on Linux, where it is often the default browser): the
   address a `pointe open` gave reaches the page (a code opens it once, and leaves the page key's cookie), it shows the first-run screen ("Add a voice"),
   and its first action works: elsewhere than a Mac it says the command to type; on a Mac it asks this Mac for the key
   window, and that request is answered here (the window is a system dialog nobody on a runner answers, and it would
   open the vendor's key page): the page says the window opened. In Chrome the page throws nothing and logs no error.
5. `pointe doctor` is clean but for the missing key, and says nothing of a Mac on Linux.
6. `pointe stop` stops it: `pointe status` says stopped, and nothing listens on its port.
7. `pointe uninstall --yes` leaves nothing: no folder, command, unit, login item, process or listening port of Pointe.
   The login Keychain is compared before and after by the workflow itself (as the keychain-macos job does).

    python -I tests/e2e/clean_install.py --version 9.9.9 [--browsers chrome,firefox] [--out DIR]

Prints one PASS or FAIL line per check, goes on after a FAIL where it can, and exits 1 if any failed."""

import argparse
import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[2]
sys.path[0:0] = [str(CHECKOUT / "tests")]

HOME = Path.home()
MAC = sys.platform == "darwin"
POINTE = HOME / ".local" / "bin" / "pointe"
ADD_A_VOICE = "Add a voice"
FAILED: list[str] = []


def check(ok: bool, what: str, detail: str = "") -> bool:
    print(f"{'PASS' if ok else 'FAIL'} {what}" + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILED.append(what)
    return ok


def run(args: list[str], env: dict | None = None, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env or os.environ.copy())


def stand_ins(where: Path) -> tuple[dict, Path]:
    """`open` and `xdg-open` that write their arguments to a log and do nothing else."""
    where.mkdir(parents=True, exist_ok=True)
    log = where / "asked.log"
    for name in ("open", "xdg-open"):
        script = where / name
        script.write_text(f'#!/bin/sh\nprintf "%s %s\\n" "{name}" "$*" >> "{log}"\nexit 0\n')
        script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{where}:{env['PATH']}"
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    return env, log


# The page's address with the one-time code bin/voice-open asks the daemon for: 192 random bits, so 32 letters or more.
PAGE = re.compile(r"http://(?:localhost|127\.0\.0\.1):\d+/voice\?code=[\w-]{32,}(?![\w-])")


def page_address(log: Path) -> str:
    found = PAGE.findall(log.read_text() if log.exists() else "")
    return found[-1] if found else ""


def masked(said: str) -> str:
    """What a command said, as it may be printed and kept as evidence: the code still opens the page for a minute."""
    return re.sub(r"(voice\?(?:code|key)=)[\w-]+", r"\1(masked)", said)


# ---------- the page ----------

FIRST_RUN = """(() => { const t = document.getElementById('connect-title'), b = document.getElementById('connectbtn');
  const chain = []; for (let x = b; x; x = x.parentElement) { const cs = getComputedStyle(x);
    if (cs.visibility !== 'visible' || cs.display === 'none' || cs.opacity === '0') chain.push([x.id || x.tagName, cs.visibility, cs.display, cs.opacity]); }
  const r = b ? b.getBoundingClientRect() : {};
  return {title: t ? t.textContent : null, button: b ? b.textContent.trim() : null,
          shown: !!b && b.getClientRects().length > 0 && getComputedStyle(b).visibility === 'visible',
          needsKey: document.body.textContent.includes('Open this page with bin/voice-open'),
          why: chain, rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)], body: document.body.className,
          size: [innerWidth, innerHeight]}; })()"""
PROBLEM = "(document.getElementById('problem') || {}).textContent || ''"
EXPECT = ("A window opened on the Mac: paste the key there." if MAC
          else "In a terminal on this machine: pointe key gemini")


async def chrome(address: str, out: Path) -> dict:
    """The page in headless Chrome over its DevTools protocol (tests/page_rig.py), with the page's exceptions."""
    from websockets.asyncio.client import connect

    from page_rig import Browser, Chrome

    async with Browser() as browser:
        browser.port = await browser.listening()
        tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{browser.port}/json", timeout=5).read())
        target = next(t for t in tabs if t.get("type") == "page")
        browser.ws = await connect(target["webSocketDebuggerUrl"], max_size=None)
        page = Chrome(browser.ws)
        errors = []

        def on_error(msg):
            method, params = msg.get("method"), msg.get("params", {})
            if method == "Runtime.exceptionThrown":
                details = params["exceptionDetails"]
                errors.append(f"exception: {(details.get('exception') or {}).get('description') or details.get('text')}"[:300])
            elif method == "Runtime.consoleAPICalled" and params.get("type") in ("error", "assert"):
                errors.append("console." + params["type"] + ": " + " ".join(str(a.get("value", a.get("description", "")))
                                                                           for a in params.get("args", []))[:300])
            elif method == "Log.entryAdded" and params["entry"]["level"] == "error" and params["entry"].get("source") != "network":
                errors.append(f"log ({params['entry'].get('source')}): {params['entry'].get('text', '')}"[:300])
        page.on(on_error)
        await page.cdp("Page.enable")
        await page.cdp("Runtime.enable")
        await page.cdp("Log.enable")
        if MAC:  # the key window is a system dialog nobody on a runner answers, and its page is the vendor's: answered here
            await page.cdp("Fetch.enable", {"patterns": [{"urlPattern": "*/voice/key"}]})
            asked = []

            def on_paused(msg):
                if msg.get("method") != "Fetch.requestPaused":
                    return
                params = msg["params"]
                asked.append(params["request"].get("postData", ""))
                asyncio.ensure_future(page.cdp("Fetch.fulfillRequest", {"requestId": params["requestId"], "responseCode": 200,
                                                                       "responseHeaders": [{"name": "content-type", "value": "application/json"}],
                                                                       "body": "eyJvayI6IHRydWV9"}))  # {"ok": true}
            page.on(on_paused)
        await page.cdp("Page.navigate", {"url": address})
        got = await _first_run(lambda js: page.eval(js), lambda: page.eval("document.getElementById('connectbtn').click(); true"))
        shot = (await page.cdp("Page.captureScreenshot", {"format": "png"}))["data"]
        (out / "chrome-first-run.png").write_bytes(__import__("base64").b64decode(shot))
        if MAC:
            got["asked"] = asked
        got["errors"] = errors
        return got


async def _first_run(ev, click) -> dict:
    got = {}
    for _ in range(150):
        try:
            got = await ev(FIRST_RUN)
        except Exception:  # noqa: BLE001  the page between two loads (the key hop)
            got = {}
        if got and ((got.get("title") == ADD_A_VOICE and got.get("shown")) or got.get("needsKey")):
            break  # its words, and the page shown (it is drawn once its fonts are in, at most 1.5 s)
        await asyncio.sleep(0.1)
    if not got or got.get("title") != ADD_A_VOICE:
        return {"first": got, "after": ""}
    await asyncio.sleep(0.5)
    await click()
    said = ""
    for _ in range(100):
        said = await ev(PROBLEM)
        if said:
            break
        await asyncio.sleep(0.1)
    return {"first": got, "after": said}


class Gecko:
    """Firefox through geckodriver's W3C WebDriver (the runner's own), with nothing but the standard library."""

    def __init__(self, driver: str, out: Path):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.proc = subprocess.Popen([driver, "--port", str(self.port)], stdout=open(out / "geckodriver.log", "w"), stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/status", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        got = self.ask("POST", "/session", {"capabilities": {"alwaysMatch": {"browserName": "firefox",
                                                                             "moz:firefoxOptions": {"args": ["-headless"]}}}})
        self.session = got["value"]["sessionId"]

    def ask(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body or {}).encode() if method == "POST" else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=60).read() or b"{}")

    def eval(self, js: str):
        return self.ask("POST", f"/session/{self.session}/execute/sync", {"script": f"return {js};", "args": []})["value"]

    def close(self):
        try:
            self.ask("DELETE", f"/session/{self.session}")
        finally:
            self.proc.terminate()
            self.proc.wait(timeout=20)


async def firefox(address: str, out: Path) -> dict:
    driver = shutil.which("geckodriver") or (os.environ.get("GECKOWEBDRIVER", "") + "/geckodriver")
    gecko = Gecko(driver, out)
    try:
        gecko.ask("POST", f"/session/{gecko.session}/url", {"url": address})

        async def ev(js):
            return gecko.eval(js)

        async def click():
            gecko.eval("(document.getElementById('connectbtn').click(), true)")
        return await _first_run(ev, click)
    finally:
        gecko.close()


# ---------- the footprint ----------

def processes() -> list[str]:
    """"<pid> <command>" for each process; from /proc where there is no ps (a Linux box without procps)."""
    if shutil.which("ps"):
        return run(["ps", "-axo", "pid=,command="]).stdout.splitlines()
    found = []
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            command = cmdline.read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            continue
        found.append(f"{cmdline.parent.name} {command}")
    return found


def leftovers() -> list[str]:
    """Pointe's own places, after `pointe uninstall --yes`. The checkout this runs from, uv's cache (kept: other tools
    use uv) and this run's own folders are not Pointe's."""
    left = []
    for p in [HOME / ".pointe", HOME / ".claude-voice", POINTE]:
        if p.exists() or p.is_symlink():
            left.append(str(p))
    units = ([HOME / "Library" / "LaunchAgents"] if MAC else [HOME / ".config" / "systemd" / "user", HOME / ".config" / "autostart"])
    for d in units:
        if d.is_dir():
            left += [str(f) for f in d.iterdir() if re.search(r"pointe|claude-voice", f.name, re.I)]
    if MAC:
        agents = run(["launchctl", "list"]).stdout
        left += [f"launchd job {line.split()[-1]}" for line in agents.splitlines() if re.search(r"pointe|claude-voice", line, re.I)]
    else:
        units_on = run(["systemctl", "--user", "list-unit-files", "--no-legend"]).stdout if shutil.which("systemctl") else ""
        left += [f"systemd unit {line.split()[0]}" for line in units_on.splitlines() if re.search(r"pointe|claude-voice", line, re.I)]
    me = os.getpid()
    for line in processes():
        pid, _, command = line.strip().partition(" ")
        if int(pid) != me and re.search(r"voice-daemon|pointe/daemon\.py|\.pointe/", command) and "clean_install.py" not in command:
            left.append(f"process {pid}: {command[:120]}")
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", 7860)) == 0:
            left.append("port 7860 still listens")
    skip = [CHECKOUT, HOME / ".cache" / "uv", Path(os.environ.get("RUNNER_TEMP", "/nonexistent")), Path(tempfile.gettempdir())]
    if os.environ.get("GITHUB_ACTIONS"):  # the runner's own: the checkout (named after the repository), its map, its tools
        skip += [HOME / "work", HOME / "actions-runner"]
    for root, dirs, files in os.walk(HOME):
        here = Path(root)
        if any(here == s or s in here.parents for s in skip):
            dirs[:] = []
            continue
        if here.name in ("Library",) and here.parent == HOME:  # the Mac's Library: only the places Pointe uses, above
            dirs[:] = [d for d in dirs if d in ("Application Support", "Preferences", "Logs", "Caches")]
        for name in dirs + files:
            if re.search(r"^(pointe|claude-voice)([._-]|$)|pointe\.(plist|log)$", name, re.I):  # not "pointer-policies.h"
                left.append(str(here / name))
    return left


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--browsers", default="chrome" if MAC else "chrome,firefox")
    ap.add_argument("--out", type=Path, default=Path(tempfile.mkdtemp(prefix="pointe-clean-install-")))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)

    shown = run([str(POINTE), "version"]).stdout.strip()
    check(f"Pointe {a.version}" in shown, "pointe version names the version installed", shown)

    setup = subprocess.run([str(POINTE), "setup"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    (a.out / "setup.log").write_text(setup.stdout + setup.stderr)
    check(setup.returncode == 0 and "Recommended to start: pointe setup free" in setup.stdout and "Traceback" not in setup.stderr,
          "pointe setup with no terminal and no key lists the setups and says which to start with",
          (setup.stdout + setup.stderr)[-400:])
    if shutil.which("claude") is None:
        start = subprocess.run([str(POINTE), "start"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        (a.out / "start.log").write_text(start.stdout + start.stderr)
        check(start.returncode == 1 and "Claude Code is not installed" in start.stderr and "pointe open" in start.stderr
              and run([str(POINTE), "status"]).stdout.startswith("stopped"),
              "pointe start with no Claude Code says it needs it, and how to start Pointe, and starts nothing",
              (start.stdout + start.stderr)[-400:])

    env, asked = stand_ins(Path(tempfile.mkdtemp(prefix="pointe-stand-ins-")))  # not the evidence folder: it logs the codes
    opened = run([str(POINTE), "open"], env=env, timeout=180)
    told = opened.stdout + opened.stderr
    (a.out / "pointe-open.log").write_text(masked(told))
    address = page_address(asked)
    check(bool(address), "pointe open starts Pointe and opens the page's address, with a one-time code", masked(told)[-400:])
    kept = HOME / ".claude-voice" / "page_key"
    key = kept.read_text().strip() if kept.exists() else ""
    check(bool(key) and key not in told + (asked.read_text() if asked.exists() else ""),
          "pointe open gives the page's key to no browser's command line and prints it nowhere")
    if not MAC:
        check("Mac window" not in told and "Keychain" not in told, "pointe open says nothing of a Mac on Linux",
              next((l for l in told.splitlines() if "Mac window" in l or "Keychain" in l), ""))
    # this runs under `uv run`, so a VIRTUAL_ENV is set, as for a user who has one active: Pointe's commands ignore it quietly
    check("VIRTUAL_ENV" not in told, "pointe open: no warning about the user's active virtual environment",
          next((l for l in told.splitlines() if "VIRTUAL_ENV" in l), ""))
    status = run([str(POINTE), "status"]).stdout
    check(status.startswith("running"), "pointe status: running", status)
    if not MAC:
        # A box with no browser to open: none installed (the bare Debian image), else an xdg-open that finds no desktop.
        headless = os.environ.copy()
        if shutil.which("xdg-open"):
            failing = a.out / "no-desktop"
            failing.mkdir(exist_ok=True)
            (failing / "xdg-open").write_text("#!/bin/sh\necho 'xdg-open: no method available' >&2\nexit 3\n")
            (failing / "xdg-open").chmod(0o755)
            headless["PATH"] = f"{failing}:{headless['PATH']}"
        again = run([str(POINTE), "open"], env=headless, timeout=180)
        said = again.stdout + again.stderr
        (a.out / "pointe-open-headless.log").write_text(masked(said))
        check(again.returncode == 0 and len(PAGE.findall(again.stdout)) == 1 and "within a minute" in again.stdout
              and bool(key) and key not in said,
              "pointe open with no browser to open says where the page is, by a one-time code and without its key, and exits 0",
              masked(said)[-400:])

    if address:
        for name in [b for b in a.browsers.split(",") if b]:
            asked.unlink(missing_ok=True)  # a code opens the page once, within a minute: each browser gets its own, never a spent one
            run([str(POINTE), "open"], env=env, timeout=180)
            address = page_address(asked)
            if not check(bool(address), f"{name}: pointe open gives a new address"):
                continue
            try:
                got = asyncio.run({"chrome": chrome, "firefox": firefox}[name](address, a.out))
            except Exception as e:  # noqa: BLE001
                got = {"first": {"error": repr(e)[:300]}, "after": ""}
            first = got["first"] or {}
            check(first.get("title") == ADD_A_VOICE and first.get("shown"), f"{name}: the address reaches the page's first run, {ADD_A_VOICE!r}",
                  json.dumps(first))
            check(EXPECT in got["after"], f"{name}: its first action, {ADD_A_VOICE!r}, does what it says", got["after"][:200])
            if name == "chrome":
                check(not got.get("errors"), "chrome: the page throws nothing and logs no error", "; ".join(got.get("errors") or []))
            if MAC and name == "chrome":
                check(got.get("asked") == ['{"vendor":"gemini"}'], "chrome: Add a voice asks this Mac for the Gemini key window",
                      json.dumps(got.get("asked")))


    doctor = run([str(POINTE), "doctor"], timeout=180)
    said = doctor.stdout + doctor.stderr
    (a.out / "doctor.log").write_text(said)
    problems = [l for l in said.splitlines() if re.match(r"(missing|FAIL|fail|error|warn)\b", l.strip(), re.I)
                and "(optional)" not in l]
    check("not ready to talk. Add a voice" in said and not problems, "pointe doctor: only the missing key",
          "; ".join(problems) or said[:300])
    if not MAC:
        mac = [l for l in said.splitlines() if re.search(r"Mac window|Keychain|turn it on: pointe local|not downloaded \(pointe local\)", l)]
        check(not mac, "pointe doctor says nothing of a Mac on Linux", "; ".join(mac))

    stopped = run([str(POINTE), "stop"], timeout=120)
    time.sleep(1)
    with socket.socket() as sock:
        listening = sock.connect_ex(("127.0.0.1", 7860)) == 0
    check(stopped.returncode == 0 and run([str(POINTE), "status"]).stdout.startswith("stopped") and not listening,
          "pointe stop stops it: status says stopped and nothing listens on 7860", (stopped.stdout + stopped.stderr)[-300:])

    gone = run([str(POINTE), "uninstall", "--yes"], timeout=300)
    (a.out / "uninstall.log").write_text(gone.stdout + gone.stderr)
    check(gone.returncode == 0 and "Pointe is removed" in gone.stdout, "pointe uninstall --yes", (gone.stdout + gone.stderr)[-300:])
    time.sleep(2)
    left = leftovers()
    check(not left, "nothing of Pointe is left", "; ".join(left))

    print("all checks passed" if not FAILED else f"{len(FAILED)} failed: {', '.join(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
