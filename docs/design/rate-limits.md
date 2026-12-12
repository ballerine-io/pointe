# Rate limits for old and new routes: design

Status: built in `pointe/ratelimit.py` (`tests/test_ratelimit.py`): the buckets, the three classes and the client key. Not built: a confirm code's own 5-wrong-codes rule (Invites), and enforcing the old routes' backstop (it only logs). [U] marks a number or claim not checked in code or by a run.

## What it must do

The goal: more than 30 writes in a minute from one client to any new route gets 429. Old routes keep working
for every caller they have today. An approval and the paths that stop things are never limited.

## What exists today (read from the code, 2026-12-06)

| Where | Limit | Key |
|---|---|---|
| `hub_nodes.Invites.check` (node pairing, `POST /voice/node/pair`; also people and phone pairing through the same class) | token bucket of `PAIR_BURST` = 5, refilled at (`PAIR_WRONG_PER_INVITE` 20 - 5 - 1) / invite life: 14 per 600 s for a node or person, 14 per 300 s for a phone (`PHONE_INVITE_SECS`). After 20 wrong codes from all addresses the invite ends. 429 "too many attempts: wait a minute". | peer address |
| `hub_nodes.serve`, `guests` socket | `MAX_WAITING_PER_ADDRESS` = 8 sockets waiting for a hello, `MAX_WAITING` = 32 in all; close 1013 before accept | peer address |
| `asks.py` | `MAX_OPEN` = 20 questions waiting from all agents, one question waiting per agent, `MAX_NOTICES` = 3 messages per agent; 429 (`Busy`) | the asker's name (self-declared) |
| `local_proof.Proofs` | each nonce once, within `WINDOW` = 120 s | the proof |

Nothing else is limited. On loopback every caller is 127.0.0.1, so the address is no key there.

## Where it sits

A new pure ASGI middleware, `RateLimit`, added in `daemon.py` right after `JsonPosts` and before `remote.install`.
The stack, outermost first, becomes: ClientSkew, LocalAuth, Remote.guard, **RateLimit**, JsonPosts, NoExit, routes.

- Inside both guards: a caller with no secret gets its 403 before any bucket is touched, so an unauthenticated flood
  never drains a real client's bucket. The pairing routes keep their own per-address bucket (above).
- Outside JsonPosts and the handlers: a 429 costs no body read and no handler work.
- WebSocket frames on an open call are not HTTP requests and are out of scope here.

## The key: one bucket per (client, route)

LocalAuth already knows which secret passed. It writes one more scope value, `pointe_client`, at each branch where it
lets a request in (one line each, in `guards.py`):

| Secret that passed | `pointe_client` |
|---|---|
| daemon token (`Authorization: Bearer`) | `token` |
| page cookie (`pointe_local`) | `page` |
| Mac app proof (`x-pointe-proof`) | `mac` |
| phone key | `phone:<phone id>` (`pointe_phone_id`, already set) |
| node route (handler checks the HMAC) | `node:<peer address>` until the handler knows the node id [U: whether the handler can pass the id back up] |
| paired browser on the TLS listener | `remote` |

Every script, hook and agent on the machine shares the daemon token, so `token` is one client. That is the honest key:
the daemon cannot tell one local agent from another (an asker's name or a session id in the body is self-declared).
So limits are per route, never global: one agent flooding `memory add` cannot block `register` or a hook.

## The bucket

Token bucket per (client, method + route template): capacity 30, refill 30 per 60 s (0.5 a second), writes only
(POST, PUT, PATCH, DELETE). The 31st write inside a minute gets `429` with `Retry-After` (seconds until a token) and
one sentence the CLI can print. Reads are not limited: the page polls `/voice/status` every 700 ms (`ui.html`
`setInterval(refresh, 700)`, about 86 a minute) and the phone every second or less (`phone_pairing.ONLINE_SECS`).
Buckets live in memory, at most 4096 keys (oldest dropped, as `hub_nodes._tell_refusal` does); a restart empties them.
A 429 is logged once per key per minute, never with the body.

## Which route gets which limit

| Class | Routes | Limit |
|---|---|---|
| New routes (memory, handoffs, the v1 API) | memory add, edit, forget, pause, keep; handoffs arm, tell, cancel; `/api/v1/*` writes | 30 writes a minute per client per route. A route that takes a confirm code (memory keep, arming from a terminal) also uses `hub_nodes.Invites`: 5 wrong codes, then the proposal ends. Tell's own rule stays on top: the 7th `pointe when --tell-me` in an hour is refused. |
| Never limited | `GET /voice/health`; `/voice/permission-hook`, `/voice/permission`, `/voice/approve`, `/voice/scoped-yes/revoke`; `/voice/hung-up`, `/voice/disconnect`, `/voice/skip`; the pairing routes (own bucket) | none. An approval under a call must never wait for a token, and a revoke or a hang-up must always work. |
| Old writes, everything else | `/voice/register`, `/voice/say`, `/voice/notes`, `/voice/prefs`, `/voice/ask`, `/voice/agents/*`, `/voice/sinks*`, ... | a backstop of 120 writes a minute per client per route, **logging only** for one release, then enforced if the log shows no real client near it. [U] the real peak rates of hooks and agents: no measurement exists. |

## How it is tested (tests first)

1. Unit, fake clock: 30 writes pass, the 31st is 429 with `Retry-After: 2`; 2 s later one more passes; a GET never
   counts; two clients (`phone:a`, `phone:b`) have separate buckets; the key table stays at 4096.
2. Through the real stack in process (as `tests/fuzz/test_listener_fuzz_seeded.py` builds it): 31 token POSTs to a stub
   new route give 30 answers then 429; right after, `/voice/approve` and `/voice/permission-hook` still answer; 100
   POSTs with no secret give 403 and leave the token's bucket full.
3. A route-table test, as `tests/test_phone_paths.py` does for the phone key: every write route in `daemon.app.routes`
   is in exactly one class above, so a new route cannot ship unclassified.
4. The listener fuzzer (`tests/fuzz/`) already treats 429 as a refusal; its acceptance run repeats with the limiter on.
5. Each test is seen red once against a deliberate break (capacity 31, the never-limited list without `/voice/approve`).

## Open

- [U] Whether `/voice/register` bursts past 30 a minute when many sessions start at once (a restart re-registers
  every session). If it can, it moves to "never limited".
- [U] The Mac app's request rate through `mac`.
- Per route or per route family for the 30: this design says per route (the acceptance names "any new route").
