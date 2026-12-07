# The `/voice/*` API, v0 (frozen)

The daemon's HTTP and WebSocket API under `/voice/` is what the iPhone app, the Mac app, the page, the `pointe`
command and the Claude Code hooks talk to. An app installed from the App Store keeps the version it was built with,
so a route it calls must keep working after the daemon updates. That set is frozen as v0.

[`voice-v0.json`](voice-v0.json) is the shape, written from the code by `tools/voice_v0.py`:

- every route: its method and path, its path parameters, the query and header parameters FastAPI declares (and whether
  each is required), and the keys it reads from a JSON body, each with whether a body without it fails (`body["k"]`
  is required unless the same key is also read with `.get` or tested with `in`), also inside a function of its module
  the body is handed to whole;
- the top-level keys of `GET /voice/status` for a daemon with nothing joined, no call and no phone, each with its JSON
  type (string, number, bool, list, object, null). Other keys appear only when something is so (an agent to disclose,
  a phone listener problem);
- the text messages the daemon sends on a call's socket (`/voice/call`, `/voice/phone`) by `"type"`, with the keys
  each carries: every dict literal with a constant `"type"` that goes into `json.dumps` in `daemon.py`, `calllink.py`
  or `phone.py`, with keys set on it before it is sent. `tests/test_voice_v0_contract.py` checks that every type and
  key the apps' `Wire.swift` decodes is among them.

It does not hold other response shapes, the values inside nested objects, keys a route reads in a way the reader cannot
follow (a body compared as a set, a body parsed by hand, a key held in a variable), or messages built another way.
Auth (the token, the page's cookie, a phone's key) is unchanged and described in [SECURITY.md](../../SECURITY.md).

## The rule

`tests/test_voice_v0_contract.py` compares the code with the file on every run:

- **Breaks v0, fails:** a route gone or renamed, a parameter gone, a parameter or a body key now required (a new
  required body key too), a body key no longer read, a status key gone or of another type (null becoming a value is
  only new), a call message no longer sent or a key gone from one. Keep the old shape and add a new route or an
  optional key instead.
- **New, fails until recorded:** a new route, an optional parameter or body key, a new status key, a new call message
  or key. Record it with `uv run --locked python tools/voice_v0.py --write` in the same change, and say why in its pull
  request. `--write` refuses while anything breaks v0; `--write --allow-break` records a break decided on purpose,
  which its pull request must explain.

The next API (v1: items, answers, sessions, one resumable event stream) is built beside it, not in place of it.
