"""A short label for each session, so every message can say which session it is about (pure: no daemon).

`label` is for the screens, at most SCREEN_WORDS words: "unified api hardening" for a session Claude Code titled "Unified
API reports endpoints v2 hardening". `spoken_label` is what Pointe says, at most SPOKEN_WORDS: "hardening" when no
other live session has that word, else "unified hardening". The rules, in code:

- A name the user gave wins: the screens show it whole, and speech says its first two distinctive words.
- A session named by its folder keeps the folder's name.
- From a title: the distinctive words in order, without filler, version numbers, ticket ids and any yes or no word (a
  title is an agent's words, and a label Pointe says must never carry a word a prompt could take as an answer).
- Unique among the live sessions: a label another session shows is not given again, and a word said alone is one no
  other session's label has. The daemon keeps a label once given (Session.label): it is stable, and a newer session
  works around it.

Speech names a session only when it is not the one the previous spoken line was about (`Said`).
"""

import re
from dataclasses import dataclass

SCREEN_WORDS = 4
SPOKEN_WORDS = 2
FILLER = {"a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "with", "by", "from", "into", "at", "as", "is",
          "are", "be", "this", "that", "it", "its", "new", "add", "adding", "fix", "fixing", "update", "updating",
          "implement", "implementing", "make", "making", "work", "working", "task", "session", "claude", "code",
          "wip", "todo", "now", "some", "more", "via", "per", "do", "doing", "get", "set", "up", "use", "using"}
_VERSION = re.compile(r"^(?:v\d+[a-z]?|\d+|version|ver|rev|release\d+|phase\d*|part\d*|step\d*)$")
_TICKET = re.compile(r"\b[a-z]{2,6}-\d+\b|#\d+")


@dataclass(frozen=True)
class Label:
    label: str  # the screens
    spoken: str  # speech


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z֐-׿][a-z0-9֐-׿]*|\d+", text.lower())


def _answers(word: str) -> bool:
    from pointe.sessions import answers_a_prompt

    return answers_a_prompt(word)


def _kept(name: str) -> list[str]:
    from pointe.sessions import GENERIC_WORDS

    out = []
    for w in _words(_TICKET.sub(" ", name.lower())):
        if w in FILLER or w in GENERIC_WORDS or _VERSION.match(w) or _answers(w) or w in out:
            continue
        out.append(w)
    return out


def _taken_words(taken: list[Label]) -> list[set[str]]:
    return [set(_words(t.label)) | set(_words(t.spoken)) for t in taken]


def _pairs(words: list[str], name_first: bool) -> list[list[str]]:
    """The candidates for a spoken label, in the order tried: one word, then pairs. A user's or a folder's name is said
    from its start ("river lantern"); a title by its last distinctive word ("hardening"), then pairs."""
    if not words:
        return []
    ones = [] if name_first else [[words[-1]]]
    firsts = [words[:2]] if name_first else [[words[0], words[-1]], words[:2]]
    rest = [[a, b] for i, a in enumerate(words) for b in words[i + 1:]]
    return [c for c in [*ones, *firsts, *rest, [words[-1]], [words[0]]] if c]


def _spoken(words: list[str], taken: list[Label], name_first: bool = False) -> str | None:
    """At most SPOKEN_WORDS of the label's words, the first candidate (_pairs) whose words no other session's label or
    name holds all of; None when every one is."""
    if not words:
        return None
    others = _taken_words(taken)
    tries = _pairs(words, name_first)
    if len(words) <= SPOKEN_WORDS and not name_first:
        tries = [words, *tries]
    found = next((c for c in tries if not any(set(c) <= o for o in others)), None)
    return " ".join(found) if found else None


def derive(name: str, named_by: str, folder: str, taken: list[Label]) -> Label:
    """The label of a session called `name` (`named_by`: "user", "folder" or "title"), beside the live sessions'
    labels (`taken`, each other session's label, and its name as a label too). A title with no distinctive word
    ("Do it now") is not used: the folder's name stands in, as Pointe's own."""
    from pointe.sessions import GENERIC_WORDS

    shown = {t.label.lower() for t in taken}
    if named_by == "title" and not _kept(name):  # the folder's name, unless another session is already called that
        name, named_by = (folder, "folder") if folder and folder.lower() not in shown else (name, "user")
    if named_by in ("user", "folder") or not _kept(name):
        words = _words(name)
        plain = [w for w in words if not _answers(w)] or words  # the user's own words, never a yes or no
        kept = [w for w in plain if w not in GENERIC_WORDS] or plain
        # "shop/dev" beside "shop/main": the branch word, generic on its own, is what tells them apart
        spoken = _spoken(kept, taken, name_first=True) or _spoken(plain, taken, name_first=True) or ""
        return Label(" ".join(name.split()), spoken)  # no spoken label: Pointe says the name, as before labels
    words = _kept(name)
    extra = [w for w in _words(folder) if w not in words and w not in GENERIC_WORDS and not _answers(w)][:1]
    tries = ([words] if len(words) <= 3 else [[*words[:2], words[-1]], words[:3], [words[0], *words[-2:]],
                                               words[:SCREEN_WORDS]]) + ([[*words[:3], *extra]] if extra else [])
    label = next((c for c in tries if " ".join(c) not in shown), None)
    if label is None:  # every way is another session's: its name, which no other session has, is the label
        return Label(" ".join(name.split()), _spoken(words, taken) or "")
    return Label(" ".join(label), _spoken(label, taken) or "")


class Said:
    """Which session the previous spoken line was about: the label is said only when it changes."""

    def __init__(self) -> None:
        self.last: str | None = None

    def same(self, session_id: str) -> bool:
        return session_id == self.last

    def about(self, session_id: str | None) -> None:
        self.last = session_id

    def other(self) -> None:
        """A line about no session, or about several: the next line about one names it."""
        self.last = None
