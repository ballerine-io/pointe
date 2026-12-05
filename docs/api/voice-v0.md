# The `/voice/*` API, v0 (frozen)

The daemon's HTTP and WebSocket API under `/voice/` is what the iPhone app, the Mac app, the page, the `pointe`
command and the Claude Code hooks talk to. An app installed from the App Store keeps the version it was built with,
so a route it calls must keep working after the daemon updates. That set is frozen as v0.

[`voice-v0.json`](voice-v0.json) is the shape, written from the code by `tools/voice_v0.py`:

- every route: its method and path, its path parameters, the query and header parameters FastAPI declares (and whether
  each is required), and the keys it reads from a JSON body (also inside a function of its module the body is handed
  to whole);
- the top-level keys of `GET /voice/status` for a daemon with nothing joined, no call and no phone. Other keys appear
  only when something is so (an agent to disclose, a phone listener problem).

It does not hold response shapes beyond those status keys, or keys a route reads in a way the reader cannot follow
(a body compared as a set, a body parsed by hand). Auth (the token, the page's cookie, a phone's key) is unchanged
and described in [SECURITY.md](../../SECURITY.md).

## The rule

`tests/test_voice_v0_contract.py` compares the code with the file on every run:

- **Breaks v0, fails:** a route gone or renamed, a parameter gone, a parameter now required, a body key no longer read,
  a status key gone. Keep the old shape and add a new route or an optional key instead.
- **New, fails until recorded:** a new route, an optional parameter, a new body key read, a new status key. Record it
  with `uv run --locked python tools/voice_v0.py --write` in the same change, and say why in its pull request.

The next API (v1: items, answers, sessions, one resumable event stream) is built beside it, not in place of it.
