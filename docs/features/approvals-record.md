# Approvals record

Every answer to a permission request that went through Pointe is kept, and you can read it: when it was answered,
whether by voice or by a tap, the exact request, and for a spoken answer the voice lock's score of the voice that said
it. A spoken "yes" leaves no click behind; this is where it leaves a line.

The rules live in `pointe/approvals.py`; the daemon writes one line per answer (`daemon._apply_answer`) and serves the
record at `GET /voice/approvals`, behind the same lock as every other route.

## Use it

| Surface | Where |
|---|---|
| The page | Settings → Approvals record |
| iPhone | Settings (•••) → Approvals record |
| Mac | Settings → Approvals record |

It is read only: nothing in it answers a request. There is no phrase for it; ask Pointe "where is the approvals
record" and it tells you the path.

## What a row says

| Part | Example | Notes |
|---|---|---|
| The answer and how | Approved by voice · Denied by a tap · Approved from a notification · Approved by a scoped yes | "by a tap" is the card on the page, the iPhone or the Mac; "from a notification" is the action on an alert ([Alerts](alerts.md)); "by a scoped yes" is a request approved again after "yes for this session" (below), and its line names the request the yes answered (`first`) |
| When | 20 Nov, 09:14 | the Mac's own clock |
| The session | bluebell/dev · devbox | with its machine when it is not this Mac |
| The request | `Bash` then `git push --force-with-lease origin retry-fix` | word for word what the card showed: the tool, then its input. Secret-looking values are masked, as everywhere in the journal. Over 4,000 characters it is cut, and the row says so |
| The voice lock | Voice lock approvals: score 0.71 | only for a spoken answer. "The voice was not scored" when the lock could not tell (too short, no voiceprint for this device); "Voice lock off" when the lock was off. A tap has no voice, so no line |

The score is the one the [voice lock](voice-lock.md) took its decision on: the likeness of the voice to your
voiceprint, from 0 to 1. A spoken yes that the lock refused approved nothing, so it is not in the record.

## Yes for this session

Answer a request with **"yes for this session"** and Pointe approves it, then approves the exact same request again
each time that session asks for it, until the session or the call ends. Each time, it says one line ("Approved again
for shop: same command"), the record gets a row "Approved by a scoped yes", and the request is a line on the call with
**Stop approving**. The rules live in `pointe/scoped_yes.py` and `daemon._answer_permission` / `daemon._approved_again`.

| | |
|---|---|
| Say it | "Yes for this session", "yes, and the same for this session", "yes for the rest of the session"; Hebrew "כן לכל הסשן", "כן, ואותו דבר לכל הסשן", "כן לסשן הזה" |
| Stop one | "Stop approving that" ("תפסיק לאשר את זה"): the one used or given last. Or tap **Stop approving** on its line |
| Turn it off | Settings → Permissions → **Never approve for the whole session**, on the page, the iPhone and the Mac. By voice: "never approve for the whole session" (any voice) or "allow approving for the whole session" (your voice, when the voice lock is on). With it on, "yes for this session" approves the one request and says so |

It is on by default: Pointe's rule is the lowest friction by default, with a stricter choice always there. Its bounds
hold either way:

- **Exact only.** A later request counts only when its tool, its folder and its whole input are the same, character for
  character: what the card shows, unmasked, hidden characters included, as themselves and never as the `\uXXXX` the
  card writes for them (the six plain characters `\u202e` are another request than the real U+202E). Never a pattern, never a similar command, and
  never the short form a read-out says: a write to the same file with other content is asked. A request whose read-out
  was word for word is matched on its full text, as every request is. A shell command's note (its description) is not
  part of the request, so a new note does not make it another request; any other tool's `description` argument is
  input, and is.
- **One session, one call.** It ends when the session leaves the voice or registers again (a restart under the same
  id), when the call ends (the next call may be anyone's), and when the voice lock's level changes. Another session's
  identical request is asked.
- **The yes is a yes first.** It must pass every rule a plain yes passes ([SECURITY.md](../../SECURITY.md#what-a-spoken-word-can-do)):
  said after the full read-out, in the voice lock's owner voice when the lock is on, on the road only for a request
  drive mode can approve. A yes the lock refuses, a typed one, a quoted one or one with more after it creates nothing.
- **Only your own voice, on this Mac's sessions.** On a session another machine runs, or one a person started on this
  machine, "yes for this session" approves the one request and says so: that machine re-checks every answer, and keeps
  no scope. A person invited to this machine cannot give one.
- **Never in Pointe's absence.** No call, `approvals: terminal`, a night shift's session, a request that came cut short:
  nothing is approved again.

Tests: `tests/test_scoped_yes.py` (each rule through the daemon's real approval path), `tests/test_scoped_yes_ui.py`
(the words on every screen, the setting's key), the scoped families of `tests/test_approval_fuzz.py` (below),
`apps/PointeKit/Tests/PointeUIUnitTests/ScopedYesTests.swift`.

## What it holds, and for how long

- An answer that reached the session: approved or denied, by voice, by a tap, by a notification's action. An answer
  that did not arrive ("the answer did not reach billing") is not a row, nor one that came in the second after the
  request was answered in its terminal. An answer another machine did not confirm in time becomes a row if that
  machine later says it took it.
- Not an answer given in the session's own terminal: that never went through Pointe.
- Each answer is kept on its request's item in `~/.claude-voice/attention.jsonl` (and the one older file it moves to
  at 4 MB; `docs/design/attention-items.md`), and still written to the daemon's journal for one more release. The
  record is read back from both each time you open it, each answer once, the newest 200. Deleting the journal no
  longer empties it; deleting `attention.jsonl` and the journal does. Neither file leaves the Mac; the iPhone reads
  the record over the paired link.
- A request answered before this version has no row: the journal then held only the session's name and the answer.

## The tests

| What | Where |
|---|---|
| A scoped yes: 1,300 adversarial trials in six families (a near-identical command, a changed argument, another session, after a revoke, after the session or call ended, a scope never given) approve nothing again, and 300 positive controls are approved again; `uv run --locked --group test-tools python -I bench/approval_fuzz.py` prints the counts | `tests/test_approval_fuzz.py` |
| Every approval in a fixture journal is in the record, newest first; a tap and a spoken yes are written with the exact request and the score; a lost answer is not; the endpoint is locked like the rest | `tests/test_approvals.py` |
| The page: every approval is a row, each says when, how, the request and the score | `tests/test_approvals_page.py` |
| A tap answers the request's item, and the record still lists it after the journal is deleted | `tests/test_attention.py` |
| The apps decode what the daemon sends for the same journal; a row's words | `apps/PointeKit/Tests/PointeUIUnitTests/ApprovalsTests.swift` |
| iPhone: Settings opens it, every approval is a row, VoiceOver reads the whole row | `apps/ios/PointeUITests/ApprovalsUITests.swift` |
| Mac: the same, through the Accessibility API | `apps/macos/e2e/smoke.py` |
