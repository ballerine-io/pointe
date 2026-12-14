"""Which sessions are in focus: one rule on a set of sessions, pure (no daemon, no HTTP).

The set's size names the state: none is All sessions, one is One session (the pin, which follows the active session),
two to MAX is Some sessions. The wire `mode` stays "orchestrator" or "session" (`wire_mode`): an app that knows only
those two shows a set of several as All sessions with its held badge, which is true to what it can do.

This module reads the user's words that change the set (`intent`), works out the change with its cap (`change`), and
holds the fixed lines said after it. The daemon applies the change and holds what the focus leaves out (scope.py).
Every line is Pointe's own words; a session's name is the only thing put into them, cleaned (names.shown_name).
"""

import re
from dataclasses import dataclass, field

from pointe.names import shown_name

MAX = 6  # a larger set is All sessions with less noise, which Keep quiet already gives

ALL, ONE, SOME = "All sessions", "One session", "Some sessions"


def shown_as(size: int) -> str:
    return ALL if size <= 0 else ONE if size == 1 else SOME


def wire_mode(size: int) -> str:
    """The `mode` old apps read: only a focus of one is "session"."""
    return "session" if size == 1 else "orchestrator"


@dataclass(frozen=True)
class Ask:
    action: str  # set | add | remove | clear | ask
    words: str = ""  # the words that name the sessions; "" for set: the active session (session mode)


# The words people learnt before ("orchestrator mode") still clear the set; "tell all sessions to ..." is a broadcast.
_CLEAR = ("orchestrator", "orchestration", "route automatically", "all sessions mode", "all-sessions mode",
          "back to all sessions", "switch to all sessions", "go to all sessions", "אורקסטרטור", "אורקסטרייטור",
          "אורקסטרציה", "מתזמר")
# What may come before the user's own command: a wake word, a filler, a polite opening. Nothing that names who acts:
# "billing should also focus on docs" is a task for billing, not a change of the focus.
_LEAD = (r"^\W*(?:(?:ok|okay|so|now|then|and|hey|pointe|please|let'?s|can you|could you|אוקיי|אוקי|טוב|בבקשה)"
         r"(?:\W+|$))*")
_TAIL = r"\W*(?:please|בבקשה)?\W*$"
_CLEAR_WHOLE = re.compile(rf"{_LEAD}(?:all (?:the )?sessions|כל הסשנים)[^\w?]*(?:please|בבקשה)?[^\w?]*$")  # "all sessions?" asks
_SESSION_MODE = ("session mode", "direct mode", "focus mode", "one-session mode", "מצב סשן")
_FOCUS_ON = ("focus only on", "focus on", "only talk to", "talk only to", "pin to", "רק עם", "תתמקד ב")
_ALSO = re.compile(r"\balso\b|\b(?:too|as well)\b|(?<!\w)גם(?!\w)")  # "focus on docs too, for now": an add
# Where the names after "focus on" end beyond guards._OBJECT_END: another person's request ("and have shop ...").
_SPAN_END = re.compile(r"\b(?:and\s+)?(?:have|get|make|let|send|while|because|instead)\b")
_ASK = re.compile(r"^\W*(?:what|which)(?:\s+sessions?)?\s+(?:am i|are we|are|is)\s+"
                  r"(?:focus(?:s)?ed on|in (?:the |my )?focus)\W*$|^\W*what'?s\s+in\s+(?:the\s+|my\s+)?focus\W*$"
                  r"|^\W*(?:על מה|במה) אני (?:בפוקוס|מתמקד)\W*$|^\W*מה בפוקוס\W*$")
_FOCUS_END = rf"(?:the\s+|my\s+)?focus(?:\s+(?:too|as\s+well))?{_TAIL}"
# Adding and dropping are the user's own command, from the start of the words: "I want billing to drop shop from the
# focus" and "tell billing to add docs to the focus" are what an agent is told. Their names must be all that is said
# between the verb and "the focus" (_read).
_REMOVE = (re.compile(rf"{_LEAD}(?:drop|remove|take)\s+(?P<w>.+?)\s+(?:out\s+of|from|off)\s+{_FOCUS_END}"),
           re.compile(rf"{_LEAD}stop\s+focusing\s+on\s+(?P<w>.+?){_TAIL}"),
           re.compile(rf"{_LEAD}תוריד\s+את\s+(?P<w>.+?)\s+מה?פוקוס{_TAIL}"),
           re.compile(rf"{_LEAD}תפסיק\s+להתמקד\s+ב(?P<w>.+?){_TAIL}"))
_ADD = (re.compile(rf"{_LEAD}add\s+(?P<w>.+?)\s+to\s+{_FOCUS_END}"),
        re.compile(rf"{_LEAD}(?:also\s+focus|focus\s+also)\s+on\s+(?P<w>.+?)(?:\s+(?:too|as\s+well))?{_TAIL}"),
        re.compile(rf"{_LEAD}focus\s+on\s+(?P<w>.+?)\s+(?:too|as\s+well){_TAIL}"),
        re.compile(rf"{_LEAD}תוסיף\s+את\s+(?P<w>.+?)\s+ל-?\s*פוקוס{_TAIL}"),
        re.compile(rf"{_LEAD}תתמקד\s+גם\s+ב(?P<w>.+?){_TAIL}"))
# "only billing and shop", "pin billing and shop", "רק billing ו-shop": everyday speech ("only billing failed"), so
# these count only over the sessions on the voice, when each part names a session by its whole name and nothing else.
_ONLY = re.compile(rf"{_LEAD}(?:only|pin|רק)\s+(?P<w>.+?){_TAIL}")
_FILLER = {"the", "session", "sessions", "one", "please", "את", "בבקשה"}
_SPLIT = re.compile(r"\s*(?:,|&|\band\b|\bplus\b)\s*|\s+ו[בל]?-(?=\S)|\s+(?=ו[בל]?[\u0590-\u05ff])")


def _lower(text: str) -> str:
    return text.lower().replace("’", "'")


def _clean(words: str) -> str:
    return words.strip(" -.,!?;:")


def _read(words: str, sessions: list, whole: bool = False) -> tuple[list, list, bool]:
    """(the sessions named, in the order said; the sessions of a name that fits several; whether names are all that
    was said). Each part of a list ("billing, shop and docs") is read alone: name_groups reads a comma as the end of an
    address, and a name inside another ("docs" beside "billing docs") must not swallow it. `whole`: a session counts
    only when every distinctive word of its name was said."""
    from pointe.sessions import _distinctive, _hears, _name_words, name_groups

    picked, ties, only = [], [], True
    for chunk in (_clean(c) for c in _SPLIT.split(_clean(words))):
        if not chunk:
            continue
        groups = name_groups(chunk, sessions) or (name_groups(chunk[1:], sessions) if re.match(r"ו[\u0590-\u05ff]", chunk)
                                                  else [])  # "וחנות": "and" + a Hebrew name
        tokens = re.findall(r"[\w']+", chunk)
        heard = {w for g in groups for s in g for w in _name_words(s.name)}
        only = only and bool(groups) and all(t in _FILLER or any(_hears(w, t) for w in heard) for t in tokens)
        ties += [s for g in groups if len(g) > 1 for s in g]
        for s in sorted((g[0] for g in groups if len(g) == 1), key=lambda s: _first_at(chunk, s.name)):
            if whole and not all(any(_hears(w, t) for t in tokens) for w in _name_words(s.name) if _distinctive(w)):
                only = False
            if all(s.id != p.id for p in picked):
                picked.append(s)
    return picked, ties, only and bool(picked or ties)


def _first_at(text: str, name: str) -> int:
    from pointe.sessions import _name_words

    found = [m.start() for w in _name_words(name) for m in re.finditer(rf"(?<!\w){re.escape(w)}", text)]
    return min(found) if found else len(text)


def _listed_names(words: str, sessions, whole: bool = False) -> bool:
    """The words are a list of sessions on the voice and nothing else. With no sessions at hand, any words count."""
    if sessions is None:
        return bool(_clean(words))
    return _read(words, list(sessions), whole)[2]


def _span(words: str, sessions) -> str:
    """The words after "focus on" that can name sessions: up to the next sentence or the next request ("focus on
    billing and tell shop to ..."): what follows is said to somebody else. A session named with such a word ("go
    service", "keep alive") is read whole when the cut words name none."""
    from pointe.guards import _OBJECT_END

    ends = [m.start() for m in (_OBJECT_END.search(words), _SPAN_END.search(words)) if m]
    cut = words[:min(ends)] if ends else words
    if sessions is not None and cut != words and not _mentions(cut, sessions):
        return words
    return cut


def intent(text: str, sessions=None) -> Ask | None:
    """What the user asked of the focus, or None. `sessions`: the ones on the voice, to tell "focus on billing" (a
    change) from "focus on the failing test" (a task); without them a phrase that names something counts."""
    from pointe.guards import strip_tasks

    raw = _lower(text).strip()
    lowered = _lower(strip_tasks(text))
    if _ASK.match(raw):
        return Ask("ask")
    if any(p in lowered for p in _CLEAR) or _CLEAR_WHOLE.match(lowered):
        return Ask("clear")
    for rule, action in [(r, "remove") for r in _REMOVE] + [(r, "add") for r in _ADD]:
        m = rule.match(raw)
        if m and _listed_names(m.group("w"), sessions):
            return Ask(action, _clean(m.group("w")))
    if any(p in lowered for p in _SESSION_MODE):
        return Ask("set")
    for p in _FOCUS_ON:
        at = lowered.find(p)
        words = _span(lowered[at + len(p):], sessions) if at >= 0 else ""
        if at >= 0 and (bool(_clean(words)) if sessions is None else _mentions(words, sessions)):
            return Ask("add" if _ALSO.search(lowered) else "set", _clean(words))
    m = _ONLY.match(raw)
    if m and sessions is not None and _listed_names(m.group("w"), sessions, whole=True):
        return Ask("set", _clean(m.group("w")))
    return None


def _mentions(words: str, sessions) -> bool:
    from pointe.sessions import mentions

    return mentions(words, list(sessions))


def pick(words: str, sessions: list) -> tuple[list, list]:
    """(the sessions the words name, in the order said; the sessions of a name that fits several). With a tie nothing
    is picked: Pointe asks which, as for a switch."""
    picked, ties, _ = _read(words, list(sessions))
    return ([], ties) if ties else (picked, [])


def listed(names: list[str]) -> str:
    names = [n for n in (shown_name(n) for n in names) if n]
    if not names:
        return ""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _state(names: list[str]) -> str:
    if not names:
        return "All sessions: no session is in focus."
    return f"In focus: {listed(names)} only." if len(names) == 1 else f"In focus: {listed(names)}."


def _is(names: list[str]) -> str:
    return "is" if len(names) == 1 else "are"


@dataclass(frozen=True)
class Change:
    action: str
    focus: list[str]  # the ids in focus after it, in the order they were added
    added: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # asked to drop, not in focus
    refused: str = ""  # why nothing changed; the set is as it was

    def line(self, names: dict[str, str]) -> str:
        """The one fixed line said after it, from the ids' names now."""
        of = lambda ids: [names.get(i, "") for i in ids]  # noqa: E731
        if self.refused:
            return self.refused
        if self.action == "clear":
            return "Back to all sessions."
        now = _state(of(self.focus))
        if self.action == "add":
            return f"Added {listed(of(self.added))}. {now}" if self.added else now
        if self.action == "remove":
            gone = [n for n in of(self.missing) if shown_name(n)]
            missing = f"{listed(gone)} {_is(gone)} not in focus. " if gone else ""
            if self.dropped:
                return f"Dropped {listed(of(self.dropped))}. {missing}" + (now if self.focus else "Back to all sessions.")
            return f"{missing}{now}"
        return now


def change(current: list[str], action: str, asked: list[str]) -> Change:
    """The set after `action` with the ids `asked` ("set" replaces, "add" keeps the others, "remove", "clear"). Over
    MAX nothing changes, and the line says how many it would be."""
    if action not in ("set", "add", "remove", "clear"):
        raise ValueError(f"no such change of the focus: {action}")
    asked = list(dict.fromkeys(asked))
    if action == "clear":
        return Change(action, [], dropped=list(current))
    if action == "remove":
        dropped = [i for i in asked if i in current]
        return Change(action, [i for i in current if i not in asked], dropped=dropped,
                      missing=[i for i in asked if i not in current])
    after = current + [i for i in asked if i not in current] if action == "add" else asked
    if len(after) > MAX:
        return Change(action, current, refused=f"That would be {len(after)}. A focus holds {MAX}: drop one first.")
    return Change(action, after, added=[i for i in after if i not in current])


def ask_line(names: list[str]) -> str:
    """"What am I focused on?"."""
    return _state(names)


def left_line(name: str, now: list[str]) -> str:
    """A session in focus left the voice."""
    if not now:
        return "Session mode ended: back to all sessions."
    return f"{shown_name(name)} left. {_state(now)}"


def joined_line(name: str, now: list[str]) -> str:
    """A session the owner started, reopened or added joined the set (there was room)."""
    return f"{shown_name(name)} joined the focus. {_state(now)}"


def full_line(name: str) -> str:
    """The same, with no room: it stays out."""
    return f"{shown_name(name)} is not in focus: a focus holds {MAX}."
