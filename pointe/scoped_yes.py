"""The scoped yes (docs/features/approvals-record.md, "Yes for this session"): "yes for this session" approves the request
read out, and approves again a later request of the same session that is exactly the same, until the session ends.

Decided here and in daemon.py, never by the voice model. The bounds:
- Exact only: the later request's tool, folder and input must equal the first one's, character for character
  (sessions.Session.permission_exact: the card's tool, folder and input, unmasked, hidden characters as they are, not
  the escapes the card writes for them, which a literal "\\u202e" also gives). Never a pattern, never the
  short form a read-out says: the full text is matched for every request, word-for-word read-outs included.
- One session: a scope belongs to the Session object it was given in. It ends when the session leaves the voice (or
  joins again as a new object), when the call ends (the next call may be anyone's), when the voice lock's level is not
  the one it was given under, and when the setting turns it off.
- The yes must pass every check a plain yes passes (read out in full, after the read-out, the voice lock, drive mode),
  so a yes the lock does not take creates nothing.
- Only the owner's own voice on this machine's sessions. A person's yes (guests.py) and a session on another machine
  approve one request at a time: the machine that runs the request re-checks every answer (node.recheck), and holds
  no scope.

The setting PREF ("Never approve for the whole session") is off by default: Pointe's rule is the lowest friction by
default, and a stricter choice always available.
"""

import re
import secrets
import time
import weakref
from dataclasses import dataclass, field

from pointe import guards

PREF = "approvals.never_for_session"
MAX_PER_SESSION = 20  # the oldest goes past this: each one is shown on the card

# The words on the page (ui.html SCOPED_COPY) and in both apps (ScopedYesCopy), word for word.
COPY = {
    "setting": "Never approve for the whole session",
    "hint": "Off: answer a request with “yes for this session”, and Pointe approves the exact same request again in that "
            "session, saying so each time, until the session ends, the call ends, or you say “stop approving that”. "
            "On: every request is asked.",
    "section": "Permissions",
    "card": "Approved again for this session",
    "uses": "Approved again {n} times",
    "unused": "Not needed again yet",
    "stop": "Stop approving",
    "failed": "Not stopped: try again.",
}

# What Pointe says. Never a whole yes, so its own line heard back cannot answer anything.
AGAIN = "Approved again for {name}: same {what}."
AGAIN_HE = "אושר שוב ל{name}: אותה בקשה."
GRANTED = "Approved. I'll approve the same again in this session."
GRANTED_HE = "אושר. אותה בקשה תאושר שוב עד סוף הסשן."
ONCE = "Approved, this one only: {why}"
ONCE_HE = "אושר, רק הפעם: {why}"
WHY = {"setting": ("your settings never approve for the whole session.", "בהגדרות לא מאשרים לכל הסשן."),
       "machine": ("requests on {machine} are asked each time.", "בקשות ב{machine} נשאלות כל פעם."),
       "risky": ("a command like this one asks each time.", "פקודה כזאת נשאלת כל פעם."),
       "person": ("a session somebody else started asks each time.", "סשן שמישהו אחר פתח שואל כל פעם.")}
REVOKED = "Stopped. {name} asks again for that one."
REVOKED_HE = "הפסקתי. {name} ישאל שוב."
NOTHING = "Nothing is approved for the whole session."
NOTHING_HE = "אין שום דבר שמאושר לכל הסשן."
NEVER_ON = "Never approving for the whole session: every request is asked."
NEVER_OFF = "A yes for this session now approves the same request again, until the session ends."
NOT_CHANGED = "Not changed: that was not clearly your voice. Change it in Settings."

# "for this session", "and the same for this session", "for the rest of the session"; Hebrew "לכל הסשן", "לסשן הזה",
# "ואותו דבר לכל הסשן". Only at the end, after nothing but a yes: never a question, never with more after it.
_SCOPE_EN = (r"(?:(?:and\s+)?(?:the\s+)?same\s+(?:again\s+)?)?"
             r"for\s+(?:this|the\s+whole|the\s+rest\s+of\s+(?:the|this))\s+session")
_SCOPE_HE = (r"(?<![֐-׿])(?:ו?(?:אותו\s+דבר|גם\s+להבא)\s+)?"
             r"(?:לכל\s+ה?סשן(?:\s+הזה)?|לסשן\s+הזה|בסשן\s+הזה|לכל\s+שאר\s+הסשן)")
_SCOPED = re.compile(rf"[\s,.;:!-]*(?:{_SCOPE_EN}|{_SCOPE_HE})[\s.!]*$", re.I)

_LEAD = r"^\W*(?:(?:ok(?:ay)?|please|pointe|no|hey)\W+)*"
_REVOKE = re.compile(_LEAD + r"(?:stop|quit|don'?t\s+keep)\s+approving\s+(?:that|it|this)(?:\s+(?:one|command|request))?"
                     r"(?:\s+again)?(?:\W+please)?\W*$|"
                     r"^\W*(?:תפסיק|תפסיקי|די)\s+לאשר(?:\s+את\s+זה|\s+אותו)?(?:\s+שוב)?\W*$", re.I)
_NEVER = re.compile(_LEAD + r"(?:never\s+approve\s+for\s+(?:the\s+)?whole\s+session|turn\s+off\s+(?:the\s+)?scoped\s+yes)"
                    r"(?:\W+please)?\W*$|^\W*אף\s+פעם\s+לא\s+לאשר\s+לכל\s+ה?סשן\W*$", re.I)
_ALLOW = re.compile(_LEAD + r"(?:allow\s+approving\s+for\s+(?:the\s+)?whole\s+session|turn\s+on\s+(?:the\s+)?scoped\s+yes)"
                    r"(?:\W+please)?\W*$|^\W*מותר\s+לאשר\s+לכל\s+ה?סשן\W*$", re.I)


def scoped_answer(text: str) -> bool:
    """The words are a scoped yes: a clear yes (guards.permission_answer, the same strict rule as any yes) followed by
    "for this session", and nothing else."""
    found = _SCOPED.search(text or "")
    if not found:
        return False
    rest = text[:found.start()]
    return bool(re.search(r"\w", rest)) and guards.permission_answer(rest) == "allow"


def revoke_intent(text: str) -> bool:
    """"Stop approving that": the last scoped yes used (or given) ends."""
    return bool(_REVOKE.match((text or "").strip()))


def setting_intent(text: str) -> bool | None:
    """True: "never approve for the whole session" (the stricter choice); False: allow it again; None: neither."""
    text = (text or "").strip()
    if _NEVER.match(text):
        return True
    if _ALLOW.match(text):
        return False
    return None


@dataclass
class Scope:
    id: str
    session_id: str
    session: weakref.ref  # the Session it was given in: a session that joins again is a new object, with no scope
    request: str  # the request as its card showed it (Session.permission_full)
    exact: str  # what is matched (Session.permission_exact): a real hidden character and its written escape differ
    first: str  # the request id the yes answered
    lock: str  # the voice lock's level when it was given
    since: float = field(default_factory=time.time)
    uses: int = 0
    used_at: float = 0.0


class Scopes:
    def __init__(self) -> None:
        self.items: list[Scope] = []

    def grant(self, session, request: str, request_id: str, lock: str, exact: str = "") -> Scope:
        """A scope for this exact request in this session. The same request again replaces the older scope. `exact`:
        what later requests are matched on (the request itself when not given)."""
        exact = exact or request
        self.items = [s for s in self.items if not (s.session_id == session.id and s.exact == exact)]
        scope = Scope(secrets.token_hex(4), session.id, weakref.ref(session), request, exact, request_id, lock)
        self.items.append(scope)
        mine = [s for s in self.items if s.session_id == session.id]
        for old in mine[:-MAX_PER_SESSION]:
            self.items.remove(old)
        return scope

    def match(self, session, exact: str, lock: str) -> Scope | None:
        """The scope that approves this request now, or None. Exact text, the same Session object, the same lock."""
        if not exact:
            return None
        for scope in self.items:
            if scope.session_id == session.id and scope.session() is session and scope.exact == exact \
                    and scope.lock == lock:
                return scope
        return None

    def used(self, scope: Scope) -> None:
        scope.uses += 1
        scope.used_at = time.time()

    def revoke(self, scope_id: str) -> Scope | None:
        scope = next((s for s in self.items if s.id == scope_id), None)
        if scope is not None:
            self.items.remove(scope)
        return scope

    def last(self) -> Scope | None:
        """The one "stop approving that" means: the last used, else the last given."""
        if not self.items:
            return None
        return max(self.items, key=lambda s: (max(s.used_at, s.since), self.items.index(s)))

    def end_session(self, session_id: str) -> int:
        before = len(self.items)
        self.items = [s for s in self.items if s.session_id != session_id]
        return before - len(self.items)

    def clear(self) -> int:
        n, self.items = len(self.items), []
        return n

    def view(self, session) -> list[dict]:
        """What the card shows for one session: each exact request, how often it was approved again, and its id for
        the Stop button."""
        return [{"id": s.id, "request": s.request, "uses": s.uses} for s in self.items
                if s.session_id == session.id and s.session() is session]
