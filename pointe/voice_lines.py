"""What a control that exists only by voice just did, and why, as one line on every screen.

"Keep tide quiet", "send it anyway", a request a busy session did not take, and the read-back before one session's
reply goes to another are all spoken and answered by voice. Said once, they were gone: the screen showed nothing, so a
person who looked away could not tell why a request was not sent or why a session went silent. Each of them now
leaves a line in the status (`voice_lines`), written here once and shown as it came by the page, the iPhone and the
Mac. A line is only a record: nothing on a screen acts on it, and no tap stands in for the spoken words.

The words are fixed, in code. A session's or an agent's name is the only thing put into them.
"""

import time
from dataclasses import dataclass, field

SHOWN_SECS = 45.0  # how long a line that needs nothing stays on the screens
KEPT = 4  # the newest lines shown at once

QUIET = "quiet"    # "keep tide quiet", and its undo
BUSY = "busy"      # a request not sent: the session works on another person's
ANYWAY = "anyway"  # "send it anyway"
RELAY = "relay"    # the read-back before a reply is passed on, and what became of it
SIDE_CHAT = "side_chat"  # a side chat's read-back, its start, a pause, and how it ended (sidechat.py)
KINDS = (QUIET, BUSY, ANYWAY, RELAY, SIDE_CHAT)

RELAY_SENT = "Sent {source}'s reply to {target}: you said yes to the read-back."
RELAY_SENT_CUT = "Sent the first part of {source}'s reply to {target}: you said yes to the read-back."
RELAY_NO = "Not sent to {target}: you said no to the read-back."
RELAY_NO_YES = "Not sent to {target}: Pointe heard no spoken yes to the read-back."
RELAY_ASK = "Read back, not sent yet: {line} Say yes to send it."
RELAY_OTHER_MACHINE = "Not sent: {name} is on {machine}, and relays to or from another machine aren't supported yet."
RELAY_CONSENT = "Not sent to {target}: {source}'s reply speaks for your yes, and Pointe never passes a yes on."
SIDE_CHAT_ASK = "Read back, not started yet: {line} Say yes to start it."
SIDE_CHAT_STARTED = "Side chat started: {a} and {b}, up to {messages} messages and {minutes} minutes."
SIDE_CHAT_STOPPED = "Side chat stopped: you said stop."
SIDE_CHAT_NOT_STARTED = "Side chat not started: you said no to the read-back."
SIDE_CHAT_NO_YES = "Side chat not started: Pointe heard no spoken yes to the read-back."
SIDE_CHAT_EXTENDED = "Side chat extended: up to {messages} messages and {minutes} minutes."
ANYWAY_SENT = "Sent to {name}: you said send it anyway."
ANYWAY_LOST = "Not sent to {name}, though you said send it anyway: {why}"
ANYWAY_GONE = "Not sent: you said send it anyway, and that session has left."


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def quiet(names: list[str], on: bool) -> str:
    """ "keep tide quiet": what it means for the session's reports, and the words that undo it."""
    who = _listed(names)
    if on:
        its = "Its" if len(names) == 1 else "Their"
        return (f"Keeping {who} quiet: you asked. {its} finished turns are not read aloud, and wait under "
                f"“updates from other sessions”. Say “stop keeping {names[0]} quiet” to hear it again.")
    return f"No longer keeping {who} quiet: you asked. Its reports are read aloud again." if len(names) == 1 else \
        f"No longer keeping {who} quiet: you asked. Their reports are read aloud again."


def quiet_in_focus(name: str) -> str:
    """A quiet session put in focus: what is in focus is heard."""
    return f"No longer keeping {name} quiet: you put it in focus."


def relay_ask(line: str, shown: str = "") -> str:
    """`shown`: the reply as it would go, when the read-back says only its first words."""
    return RELAY_ASK.format(line=line.strip()) + (f" What goes: {shown}" if shown.strip() else "")


def relay_done(source: str, target: str, cut: bool = False) -> str:
    return (RELAY_SENT_CUT if cut else RELAY_SENT).format(source=source, target=target)


def relay_refused(target: str, said_no: bool) -> str:
    return (RELAY_NO if said_no else RELAY_NO_YES).format(target=target)


def relay_other_machine(name: str, machine: str) -> str:
    """A relay to or from a session on another machine (daemon._relay_machine_refusal)."""
    return RELAY_OTHER_MACHINE.format(name=name, machine=machine)


def relay_consent(source: str, target: str) -> str:
    """The reply vouches for the user's yes (daemon.typed_approval_refusal, the rule every send to a session follows)."""
    return RELAY_CONSENT.format(source=source, target=target)


def side_chat_started(a: str, b: str, messages: int, minutes: int) -> str:
    return SIDE_CHAT_STARTED.format(a=a, b=b, messages=messages, minutes=minutes)


def side_chat_ask(line: str) -> str:
    return SIDE_CHAT_ASK.format(line=line.strip())


def anyway(name: str) -> str:
    return ANYWAY_SENT.format(name=name)


def anyway_lost(name: str, why: str) -> str:
    return ANYWAY_LOST.format(name=name, why=why.strip() or "it did not arrive.")


@dataclass
class Line:
    id: int
    kind: str
    line: str
    at: float
    until: float
    session_id: str = ""  # the one session the line is about, if one (its label is on every screen beside it)
    session_label: str = ""

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "line": self.line, "at": self.at,
                **({"session_id": self.session_id, "session_label": self.session_label} if self.session_id else {})}


@dataclass
class Lines:
    """The lines on screen now. One per kind: a newer one of the same kind replaces the older (a read-back, then what
    became of it; a refusal, then "sent anyway")."""
    clock: callable = time.time
    _lines: list[Line] = field(default_factory=list)
    _next: int = 1

    def add(self, kind: str, line: str, secs: float = SHOWN_SECS, session_id: str = "", session_label: str = "") -> None:
        if kind not in KINDS or not line.strip():
            return
        now = self.clock()
        self._lines = [x for x in self._lines if x.kind != kind]
        self._lines.append(Line(self._next, kind, " ".join(line.split()), now, now + secs, session_id, session_label))
        self._next += 1

    def clear(self, kind: str | None = None) -> None:
        self._lines = [x for x in self._lines if kind is not None and x.kind != kind]

    def view(self) -> list[dict]:
        now = self.clock()
        self._lines = [x for x in self._lines if x.until > now]
        return [x.view() for x in self._lines[-KEPT:]]
