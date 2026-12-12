"""Join a session of another harness to the voice, or take it off, from that session's folder.

    pointe join <harness> [harness options]      e.g. pointe join opencode [--session ses_...] [--name NAME]
    pointe leave <harness> [harness options]
Each harness's adapter reads its own options (Harness.join); this file only talks to the daemon.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pointe import skew  # noqa: E402

STATE = Path(os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice"))
PORT = os.environ.get("CLAUDE_VOICE_DAEMON_PORT", "7860")


def daemon(path: str, body: dict) -> dict:
    """The Pointe on this machine's JSON answer. Anything else ends the command with one sentence (skew.sentence); a
    404 that names its reason ("no such session") is a LookupError."""
    try:
        token = (STATE / "token").read_text().strip()
    except OSError:  # no Pointe has started here yet
        raise SystemExit(skew.sentence(0, b"", PORT))
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        skew.HEADER: skew.header("cli", skew.version())})
    try:
        with skew.local_open(request, timeout=30) as answer:  # never through http_proxy
            raw = answer.read()
    except urllib.error.HTTPError as e:
        said = e.read()
        try:
            detail = json.loads(said).get("detail")
        except (ValueError, AttributeError):
            detail = None
        if e.code == 404 and isinstance(detail, str) and detail not in ("", "Not Found"):
            raise LookupError(detail)
        raise SystemExit(skew.sentence(e.code, said, PORT))
    except OSError:  # nothing listening, or no answer in time (URLError is an OSError)
        raise SystemExit(skew.sentence(0, b"", PORT))
    try:
        return json.loads(raw)
    except ValueError:
        raise SystemExit(skew.sentence(200, raw, PORT))


def joinable() -> list[str]:
    """The harnesses `pointe join` reaches: those with a join of their own. Claude Code joins from inside the session
    (/pointe:voice); an agent framework is added (pointe agent add), not joined."""
    from pointe import harnesses
    from pointe.harnesses.base import Harness

    return [n for n in harnesses.names() if n != "claude-code" and type(harnesses.get(n)).join is not Harness.join]


def main(argv: list[str], leave: bool = False) -> None:
    from pointe import harnesses

    if not argv or argv[0] not in joinable():
        verb = "leave" if leave else "join"
        usage = (f"usage: pointe {verb} {'|'.join(joinable())} [options]; pointe {verb} codex --help lists its options. "
                 "Claude Code sessions use /pointe:voice and /pointe:leave; agents: pointe agent add")
        if argv and argv[0] in ("-h", "--help"):
            print(usage)
            raise SystemExit(0)
        raise SystemExit(usage)
    harness = harnesses.get(argv[0])
    body = harness.join(argv[1:])
    if not body:  # the adapter did something else (installed a command): nothing to send
        return
    if leave:
        try:
            daemon("/voice/disconnect", {"id": body["id"]})
            print(f"{harness.label} session {body['id']} left the voice.")
        except LookupError:
            print("That session was not on the voice.")
        return
    # Starts the daemon, which reads keys from the environment it is given: this one's (NEEDS_KEYS in test_child_env).
    started = subprocess.run([str(ROOT / "bin" / "voice-daemon"), "ensure"], capture_output=True, text=True)
    if started.returncode:  # the launcher's own last line, never a traceback
        lines = [line.strip() for line in f"{started.stdout or ''}\n{started.stderr or ''}".splitlines() if line.strip()]
        why = lines[-1].removeprefix("voice-daemon: ") if lines else "pointe doctor says why"
        raise SystemExit(f"Pointe {why}" if why.startswith("did not start") else f"Pointe did not start: {why}")
    joined = daemon("/voice/register", {**body, "harness": harness.name})
    print(f"{harness.label} session \"{body.get('harness_data', {}).get('title') or body['id']}\" is on the voice as {joined['name']}.")


if __name__ == "__main__":
    main(sys.argv[1:])
