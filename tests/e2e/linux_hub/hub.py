"""The hub of the Linux hub e2e (driver.py): daemon.py as it runs, from the tree it is given (an installed release in
CI), with fake vendors. Nothing leaves the machine and no keyring or Keychain is touched.

    python -I tests/e2e/linux_hub/hub.py <pointe tree> <port>     CLAUDE_VOICE_STATE etc. set by driver.py

- Ears: the daemon's own SonioxEars with no speech-to-text before it. `POST /e2e/heard {text}` gives it a final
  transcript, so the words take the path Soniox's do (a spoken yes, not a typed one). The page's microphone streams
  Chrome's fake device; nothing turns it into words.
- Brain: a few rules instead of a model (`step`): a session's finished turn is said as the daemon asks (as it is, or
  one line with its name), anything else gets a short line. "Tell shop to ..." needs no model: the daemon sends it as said.
- Mouth: audio of a length that grows with the line, so the page and the daemon see the voice start and stop as with a
  vendor. Every line is written to <state>/said.jsonl, a warm-up (phrases.py, made ahead and never played) marked so.
- Keys: made up, never sent. Any `security` or `secret-tool` the daemon would start is refused in this process.
"""

import json
import math
import os
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

LIVE_PORTS = {7860, 7443}
STATE = Path(os.environ.get("CLAUDE_VOICE_STATE", "/nonexistent"))
SAID = STATE / "said.jsonl"
AGENT_TOKEN = os.environ.get("POINTE_E2E_AGENT_TOKEN", "")  # the stand-in agent's made-up token (agent_fakes.TOKEN)


def _refuse_keychains() -> None:
    """A keyring or Keychain tool started from here fails before it runs: this process must never reach one."""
    real_run, real_popen = subprocess.run, subprocess.Popen

    def checked(argv):
        first = argv[0] if isinstance(argv, (list, tuple)) and argv else str(argv).split()[0] if argv else ""
        if Path(str(first)).name in ("security", "secret-tool"):
            raise OSError(f"the e2e hub starts no {Path(str(first)).name}")

    def run(argv, *a, **k):
        checked(argv)
        return real_run(argv, *a, **k)

    class Popen(real_popen):
        def __init__(self, argv, *a, **k):
            checked(argv)
            super().__init__(argv, *a, **k)

    subprocess.run, subprocess.Popen = run, Popen


def _brain():
    """vendors.step and vendors.text without a model."""
    from pointe import vendors

    # "[shop: claude-code finished its turn] Say this as it is:\n<report>", or "[shop finished its turn, not the active
    # session] Say one short line, starting with its name:\n<line>" (daemon.feed)
    report = re.compile(r"\[(?P<who>[\w-]+)(?::[^\]\n]*)? finished its turn[^\]\n]*\] (?P<how>[^\n]*)\n(?P<said>[^\n]+)")

    async def step(choice, system, messages, tools, heard=None):
        """What came since the brain last spoke: the user's words, a session's report, a tool's result."""
        since = next((i + 1 for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "assistant"), 0)
        new = messages[since:]
        with (STATE / "brain.jsonl").open("a") as f:  # what the brain was handed, for the run's evidence
            f.write(json.dumps({"at": time.time(), "new": new}, default=str) + "\n")
        said = "\n".join(str(m.get("content") or "") for m in new if m.get("role") == "user")

        def speak(text: str):
            return vendors.Step([{"id": f"speak-{len(messages)}", "name": "speak", "args": {"text": text}}],
                                usage={"context": 1, "reply": 1}, vendor="e2e")

        if new and new[-1].get("role") == "tool":
            return speak("Done.")
        if m := report.search(said):
            return speak(m["said"].strip() if "as it is" in m["how"] else f"{m['who']}: {m['said'].strip()}")
        return speak("Okay.")

    async def text(choice, prompt, system=None, json_reply=False, *args, **kw):
        return "{}" if json_reply else ""

    vendors.step, vendors.text = step, text
    vendors.warm = lambda choices: None
    vendors._stored = lambda vendor, keep=True: f"made-up-{vendor}-key"  # these keys reach nothing
    vendors.from_store = lambda name, timeout=5: None


def _mouth():
    """vendors.build_mouth: a voice that is a quiet tone, 0.3 s plus 40 ms a word, at most 2 s."""
    from pointe import vendors
    from pipecat.frames.frames import TTSAudioRawFrame
    from pipecat.services.settings import TTSSettings
    from pipecat.services.tts_service import TTSService

    class Mouth(TTSService):
        def __init__(self, rate: int):
            super().__init__(sample_rate=rate, settings=TTSSettings(model="e2e-tone", voice="e2e", language=None))

        async def run_tts(self, text: str, context_id: str):
            with SAID.open("a") as f:  # a warm-up (phrases.warm) is made ahead and kept, never played
                f.write(json.dumps({"at": time.time(), "text": text,
                                    **({"warm": True} if str(context_id).startswith("warm-") else {})}) + "\n")
            secs = min(2.0, 0.3 + 0.04 * len(text.split()))
            rate = self.sample_rate or 24000
            n = int(rate * secs)
            pcm = b"".join(struct.pack("<h", int(800 * math.sin(2 * math.pi * 220 * i / rate))) for i in range(n))
            chunk = rate // 10 * 2  # 100 ms
            for i in range(0, len(pcm), chunk):
                yield TTSAudioRawFrame(pcm[i:i + chunk], rate, 1, context_id=context_id)

    def build_mouth(choice, rate, http, speed=1.0):
        return Mouth(rate)

    vendors.build_mouth = build_mouth


def _keys() -> None:
    from pointe import agents
    from pointe import keys
    from pointe.harnesses import agent as agent_harness

    keys.save = lambda item, secret, keychain=None: None  # "saved": kept nowhere; the stand-in agent's token is below
    agents._absent = lambda item: True
    agents.delete_secret = lambda agent: None
    agent_harness.SECRET = lambda agent: AGENT_TOKEN or None
    agent_harness.DEVICE = lambda agent: None
    agent_harness.DEVICE_TOKEN = lambda agent: None
    agent_harness.KEEP_DEVICE_TOKEN = lambda agent, record: None


def _heard_route(daemon) -> None:
    """The call's ears are daemon.SonioxEars with no speech-to-text before it: it still sees the voice start and stop
    (the echo guard's clock, which times a yes), and `POST /e2e/heard {text}` hands it a final transcript, which it
    takes as Soniox's: the echo guard, the owner gate, the wait for the end of the turn, every phrase caught in code
    ("drive mode", "yes for this session", "talk to wren"), then the brain."""
    from fastapi import Request
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.processors.frame_processor import FrameDirection

    ears: list = []

    def call_ears(terms=None):
        ears[:] = [daemon.SonioxEars()]
        return list(ears), [], None

    daemon._call_ears = call_ears

    @daemon.app.post("/e2e/heard")
    async def heard(request: Request):
        said = str((await request.json()).get("text") or "").strip()
        if not said or daemon.state.conn is None or not ears:
            return {"ok": False, "why": "no call"}
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        await ears[0].queue_frame(TranscriptionFrame(said, "e2e", stamp, finalized=True), FrameDirection.DOWNSTREAM)
        return {"ok": True}


def main(tree: Path, port: str) -> None:
    assert "CLAUDE_VOICE_STATE" in os.environ and ".claude-voice" not in str(STATE) and int(port) not in LIVE_PORTS \
        and int(os.environ["CLAUDE_VOICE_TLS_PORT"]) not in LIVE_PORTS, "never the live daemon"
    sys.path[0:0] = [str(tree)]
    _refuse_keychains()
    _brain()
    _mouth()
    from pointe import harnesses; import pointe.harnesses.claude_code
    from pointe import mac

    harnesses.claude_code.ROSTER = False  # never this machine's real `claude agents --json`
    harnesses.claude_code.DEFAULT_HOME = STATE / "claude-home"
    harnesses.claude_code.MANAGED_SETTINGS = STATE / "managed-settings.json"
    mac.SYSTEM = False
    from pointe import daemon

    daemon.COPY_SESSIONS = False
    _keys()  # after daemon: its import points the agent harness at the Keychain
    _heard_route(daemon)
    sys.argv = ["daemon.py", "--port", port]
    daemon.main()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), sys.argv[2])
