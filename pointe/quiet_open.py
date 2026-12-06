"""What a call says when it opens: nothing, unless something waits on the user (NEXT.md L10).

A greeting with nothing in it ("Connected to billing, it's idle") is the filler people hate in voice modes: the call is
up, the screen says so, and the user came to say something. So the call opens quietly when nothing waits at all.

- The first call ever on this Mac keeps its hello check (daemon.FIRST_GREETING): it proves the microphone works.
- A permission the call will read out (daemon._read_out_at_open) opens the call with that read-out, in the daemon's own
  words, and no greeting goes before it. When something else waits too, the model is told to say it in one line when
  it next speaks.
- Anything else that waits is greeted, as before: a session waits on the user (daemon._waiting_items), an item is open
  in the attention store (attention.py: an unheard agent reply, a conflict, a briefing), or the user waits on a session
  (an answer carried over a dropped call, a question still out). An agent's question or message (asks.py) is named in
  the greeting, or in the line after a read-out: Asks.opening_note.
"""

QUIET = ("[the call opened quietly: nothing waits on the user, so nothing was said. Do not greet them and do not say "
         "where things stand; answer what they say.]")
READ_OUT = ("[the call opened on a permission request, which the daemon reads out in its own words. Do not greet them; "
            "nothing else waits on them.]")
READ_OUT_THEN = ("[the call opened on a permission request, which the daemon reads out in its own words. Do not greet "
                 "them. Other things wait on them too: when you next speak, say in one line what else waits.]")


def opening(first_call: bool, read_out: bool, others: bool) -> str | None:
    """The note for the model when the call opens with no greeting, or None: the call greets as before. `read_out`: a
    permission is read out first on this call; `others`: anything else waits on the user."""
    if first_call:
        return None
    if read_out:
        return READ_OUT_THEN if others else READ_OUT
    return None if others else QUIET
