"""What a call says when it opens: nothing, unless something waits on the user (NEXT.md L10).

A greeting with nothing in it ("Connected to billing, it's idle") is the filler people hate in voice modes: the call is
up, the screen says so, and the user came to say something. So the call opens quietly, with three exceptions:

- the first call ever on this Mac keeps its hello check (daemon.FIRST_GREETING): it proves the microphone works;
- a permission a session holds opens the call with its read-out, which the daemon says itself (_ask_permission), so no
  greeting goes before it;
- a question waits: a session waits on the user (daemon._waiting_items), an item waits in the attention store
  (attention.py: an unheard agent reply, a conflict, a briefing), or the user waits on a session (an answer carried over
  a dropped call, a question still out). Then the greeting says it, as before.
"""

from collections.abc import Callable, Iterable

QUIET = ("[the call opened quietly: nothing waits on the user, so nothing was said. Do not greet them and do not say "
         "where things stand; answer what they say.]")


def quiet(first_call: bool, sessions: Iterable, held: Callable[[object], bool], waits: Callable[[object], list],
          awaited: bool) -> bool:
    """True when the call opens with nothing said. `held`: the session's permission will be read out on this call;
    `waits`: what the session waits on the user for; `awaited`: an item waits in the attention store, or the user waits
    for an answer."""
    if first_call:
        return False
    sessions = list(sessions)
    if any(held(s) for s in sessions):
        return True  # the read-out is the first thing said
    return not awaited and not any(waits(s) for s in sessions)
