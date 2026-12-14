"""Decisions made in code, never by the voice model: consent, and who may talk to the daemon."""

import base64
import contextvars
import errno
import functools
import hashlib
import hmac
import json
import logging
import re
import secrets
import socket
import sys
import time
import unicodedata

from pointe import local_proof
from pointe import readout
from pointe import skew
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

from fastapi import Request
from loguru import logger
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse

MAX_CONSENT_WORDS = 8
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}

_YES = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "approve", "approved", "allow", "allowed",
        "proceed", "absolutely", "certainly", "definitely", "כן", "אשר", "תאשר", "מאשר", "מאשרת", "סבבה", "בטח",
        "יאללה", "אוקיי", "בסדר"}
_WEAK_YES = {"טוב", "ברור"}  # also "good" and "clear": a yes only when nothing else is said
_YES_PHRASES = ("go ahead", "do it", "go for it", "sounds good", "of course", "תמשיך", "קדימה", "תעשה את זה")
# A yes despite the no word in it, but only said on its own: "why not run it on staging?" proposes something else.
_YES_DESPITE_NO = ("no problem", "no worries", "why not", "stop asking", "למה לא", "אין בעיה")
_NO = {"no", "nope", "nah", "not", "never", "deny", "denied", "reject", "don't", "dont", "stop", "cancel", "wait",
       "לא", "שלא", "אל", "תדחה", "דחה", "עצור", "בטל", "רגע"}
_CONDITION = {"don't", "dont", "אל"}  # "yes, and don't touch the migrations" adds a condition to the yes
_FILLER = {"and", "then", "please", "just", "so", "well", "it", "that", "um", "uh", "the", "את", "זה", "ו"}


def _lower(text: str) -> str:
    return text.lower().replace("\u2019", "'")


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\w']+", text))


def _only_yes(lowered: str) -> bool:
    for p in _YES_PHRASES:
        lowered = lowered.replace(p, " ")
    return _words(lowered) <= _YES | _WEAK_YES | _FILLER


# Hebrew yes and no as ears that write Latin letters return them: Free start heard a spoken "כן" as "Ken" (QA round 2).
# Only as the whole answer: "Ken" inside a sentence is a name.
_TRANSLITERATED = {"ken": "כן", "ken ken": "כן", "lo": "לא", "lo lo": "לא"}


def _untransliterated(text: str) -> str:
    alone = " ".join(re.findall(r"[a-z]+", (text or "").lower()))
    return _TRANSLITERATED[alone] if alone in _TRANSLITERATED and not re.search(r"[^\w\s.,!]", text or "") else text


def consent(text: str) -> str | None:
    """'allow' / 'deny' from the user's own words; None if they did not clearly decide. No wins ties."""
    text = _untransliterated(text)
    lowered = _lower(text)
    despite = [p for p in _YES_DESPITE_NO if p in lowered]
    for p in despite:
        lowered = lowered.replace(p, " ")
    words = _words(lowered)
    yes = bool(despite) or bool(words & (_YES | _WEAK_YES)) or any(p in lowered for p in _YES_PHRASES)
    no = words & _NO
    if no:
        return None if yes and no <= _CONDITION else "deny"
    if (despite or words & _WEAK_YES) and not _only_yes(lowered):
        return None
    if not despite and text.strip().endswith("?"):
        return None  # "ok, what does it do?" asks; it does not answer
    # "ok, and what about naming?" is not consent: a yes must be a short answer.
    if yes and len(re.findall(r"[\w']+", text)) <= MAX_CONSENT_WORDS:
        return "allow"
    return None


_STILL_ONLY_YES = ("you can", "run it", "with that", "right now", "now", "עכשיו")
_DISMISSALS = ("no worries", "stop asking")  # fine for a send, not for running a tool
_UNFINISHED = {"and", "so", "then", "the", "that", "well", "um", "uh", "just", "את", "ו"}
# Words a sentence never ends on: the rest is coming.
_DANGLING = {"a", "an", "the", "and", "or", "but", "so", "because", "if", "than", "between", "whether", "my", "your", "our",
             "their", "his", "um", "uh", "er", "hmm", "which", "while", "after", "before", "until", "unless", "although",
             "also", "plus", "versus", "very", "pretty", "quite", "basically", "actually",
             # A contraction whose verb is still to come, and words that only stand before a noun or a verb. From recorded
             # speech (bench/turn_rules.py): four real pauses held, no real end of 283 delayed.
             "its", "every", "it's", "i'm", "we're", "they're", "you're", "he's", "she's", "there's", "that's", "i've",
             "we've", "you've", "they've", "i'll", "we'll", "you'll", "they'll", "i'd", "we'd", "gonna", "wanna", "just",
             "says", "אל", "מן", "אך", "אלא", "כאשר", "אשר",
             "של", "את", "עם", "בין", "או", "כי", "אז", "ש", "ו", "ה", "ל", "ב", "מ", "כמו", "אם",
             "אבל", "וגם", "ואז", "כאילו", "בעצם", "אחרי", "לפני", "עד", "כש", "בגלל", "למרות", "בשביל", "לגבי", "בתוך",
             "ליד", "מול", "אצל", "בלי", "כדי", "שאני", "שאתה", "שהוא", "שזה", "שהם", "אה", "אמ"}
# Words a question can end on ("what are you looking at", "what the date is"): unfinished only outside a question.
_DANGLING_OUTSIDE_QUESTIONS = {"to", "at", "of", "for", "with", "about", "from", "into", "like", "is", "are", "was", "were",
                               "when", "where", "who", "על", "גם"}
# Fillers and connectives of more than one word ("and then", "you know"): a pause after them is a pause for the rest.
_DANGLING_PHRASES = re.compile(r"\b(?:and then|i mean|you know|kind of|sort of|such as|rather than|as well as|in order to|"
                               r"as soon as|or maybe|but then)\W*$|(?:^|\W)(?:ולא רק|וגם את|זה אומר ש|מה ש)\W*$|"
                               # "tell quarry to" with a pause: the recognizer writes the dangling "to" as "too" or "two"
                               r"^\W*(?:please\s+)?(?:tell|ask|have|get)\s+(?:the\s+)?[\w-]+(?:\s+one)?\s+(?:to|too|two)\W*$")
_QUESTION = re.compile(r"\b(what|where|who|whom|which|when|why|how|whose)\b|\?|\b(מה|איפה|מי|מתי|למה|איך|איזה)\b")


def unfinished(text: str) -> bool:
    """A sentence cut by a pause, not ended: "the difference between—", "I want to look at". Its end is still coming."""
    stripped = text.strip().replace("’", "'")
    if re.search(r"(—|–|-|…|\.\.\.|,)$", stripped):
        return True
    lowered = re.sub(r"[.!?…]+$", "", stripped.lower()).rstrip()  # Soniox closes a cut clause with a full stop too
    if _DANGLING_PHRASES.search(lowered):
        return True
    words = re.findall(r"[\w']+", lowered)
    if not words:
        return False
    before = " ".join(words[:-1])  # "it fails when" is cut; "tell me when" asks (the question word before the last)
    return words[-1] in _DANGLING or words[-1] in _DANGLING_OUTSIDE_QUESTIONS and not _QUESTION.search(before)
_ASKS_THE_USER = {"AskUserQuestion", "ExitPlanMode"}  # an answer, not an approval: "allow" would send none
_LISTS = re.compile(r"(?:^|[\s;&|(])(?:find|git\s+ls-files)(?=\s|$)")
_FILE_VERBS = {"Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write", "Read": "read"}
# A command's input that a spoken yes may approve: what runs, the agent's note, and how long or where it waits. Any
# other field that says something (a network grant, input to a running command, a sandbox grant, another environment,
# the sandbox off) is approved by more than "run: …" says: the card shows it and a tap answers it.
_COMMAND_ONLY = {"command", "description", "timeout", "run_in_background"}


def _more_than_its_command(tool_input: dict) -> bool:
    return any(v not in (None, "", False, [], {}) for k, v in tool_input.items() if k not in _COMMAND_ONLY)


def readable_request(tool: str, tool_input: dict, cwd: str | None = None, run_in: str | None = None) -> str | None:
    """The words a yes approves, built here from what will run and never from the description the session's model
    wrote (readout.py says how). None when they cannot be said safely: such a request is approved only in the terminal,
    and the page and the phone show the exact text either way."""
    if tool in _ASKS_THE_USER:
        return None
    values = [v for v in tool_input.values() if isinstance(v, str)]
    if any(readout._hidden(v.replace("\n", "").replace("\t", "")) for v in values):
        return None
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if tool == "Bash":
        if _more_than_its_command(tool_input):
            return None
        raw = str(tool_input.get("command") or "")
        look = readout.looking(raw, cwd, run_in)
        # No short form of what it runs: it may still only look (readout.looking), which is said as that. A command that
        # only looks and has a find in it keeps that read-out: it says "the folder above the project" where the short
        # form of a find says the place in full.
        command = None if look and _LISTS.search(raw) else readout.spoken(raw, cwd, run_in)
        what = f"run: {command}" if command else look or ""
    elif tool in _FILE_VERBS and isinstance(path, str) and not readout._hidden(path):
        what = f"{_FILE_VERBS[tool]} {readout.place(path, cwd)}"
    else:
        return None  # other tools (web fetches, MCP calls) have arguments too varied to say safely
    if not what or readout.redact(what) is None:  # a credential is never said aloud: the tap shows it
        return None
    lowered = _lower(what)
    return None if _words(lowered) & (_YES | _WEAK_YES) or any(p in lowered for p in _YES_PHRASES) else what


VERBATIM = "word for word:"  # marks a read-out that is the exact request, not the allowlist's short form
VERBATIM_CHUNK_WORDS = 18  # a long verbatim read-out is said in parts this long, with a pause between
CHUNK_JOIN = " … "  # the pause between those parts


def _say_hidden(text: str) -> str:
    """Format and control characters written so they can be said: "hidden character 202E"."""
    return re.sub(r"\\u([0-9a-f]{4})", lambda m: f" hidden character {m.group(1).upper()} ",
                  readout.visible(text)).replace("\n", " newline ").replace("\t", " tab ")


def _chunked(text: str) -> str:
    words = text.split()
    if len(words) <= VERBATIM_CHUNK_WORDS:
        return " ".join(words)
    return CHUNK_JOIN.join(" ".join(words[i:i + VERBATIM_CHUNK_WORDS]) for i in range(0, len(words), VERBATIM_CHUNK_WORDS))


def verbatim_request(tool: str, tool_input: dict) -> str | None:
    """The request read word for word, for one the allowlist cannot say in short: the exact command (or each argument
    of another tool), hidden characters named, in parts when long. A yes after it approves exactly what was said. None
    for a question to the user (it takes an answer, not a yes) and for one that carries a secret: a secret is never
    said aloud (the voice's words go to the speech vendors), and a masked one would be approved unheard; the session is
    asked to pass it by reference instead (daemon._rephrase_first)."""
    if tool in _ASKS_THE_USER:
        return None
    if tool == "Bash":
        if _more_than_its_command(tool_input):
            return None
        body = str(tool_input.get("command") or "")
    else:
        if any(isinstance(v, (list, dict)) and v for v in tool_input.values()):
            return None  # a list or an object is not said: a yes after the rest would approve it unheard
        body = "; ".join(f"{k}: {v}" for k, v in tool_input.items() if isinstance(v, (str, int, float, bool)))
    if not body.strip() or readout.redact(body) is None:
        return None
    lead = "run" if tool == "Bash" else f"use {tool}"
    return f"{lead}, {VERBATIM} {_chunked(_say_hidden(body))}"


def spoken_request(tool: str, tool_input: dict, cwd: str | None = None, run_in: str | None = None) -> str | None:
    """What is read out for a permission request and what a spoken yes approves: the allowlist's faithful short form
    (readable_request) when there is one, else the request word for word (verbatim_request). Everything can be approved
    by voice, and a yes approves what was said: a command in full, a file write or edit by its verb and path only (the
    text it writes is never read out; SECURITY.md says so)."""
    return readable_request(tool, tool_input, cwd, run_in) or verbatim_request(tool, tool_input)


def read_outs(tool: str, tool_input, cwd: str | None = None, run_in: str | None = None,
              shows_everything: bool = True) -> tuple[str | None, str | None]:
    """(the short form, what a spoken yes approves) for a request, as every place that puts one to a voice computes them.
    Both None when its adapter says the card cannot show everything a yes grants (`Harness.shows_everything`: a Codex
    file change, an OpenCode edit or shell command): read out, the voice would say less than what is approved, so it
    takes a tap, never a spoken or session-wide yes."""
    if not shows_everything or not isinstance(tool_input, dict):
        return None, None
    readable = readable_request(tool, tool_input, cwd, run_in)
    return readable, readable or verbatim_request(tool, tool_input)


def remote_readable(readable) -> str | None:
    """A node's read-out of its own request, after the cheap checks readable_request ends with: the node built it from
    the unmasked input the hub never sees, so the hub does not rebuild it from the masked preview. Anything that fails is
    unreadable: tap only. A word-for-word read-out (VERBATIM) may be any length and names its hidden characters."""
    if not isinstance(readable, str) or not readable.strip():
        return None
    if VERBATIM in readable.split(" ", 3)[:3] or f", {VERBATIM}" in readable[:60]:
        # The parts _chunked joins with CHUNK_JOIN are its own pauses, not the request's: "…" is no hidden character
        whole = readable.replace(CHUNK_JOIN, " ")
        return readable if readout.redact(whole) is not None and not readout._hidden(whole) else None
    if len(readable.split()) >= 25:
        return None
    if readout.redact(readable) is None or readout._hidden(readable):
        return None
    lowered = _lower(readable)
    return None if _words(lowered) & (_YES | _WEAK_YES) or any(p in lowered for p in _YES_PHRASES) else readable


_WAIT = {"wait", "רגע"}
# A question about the request, not an answer to it: the words "yes or no", or four words or more ending in a question
# mark. A short "Yes?" or "No?" is still the answer the recognizer heard with a rising voice.
_ASKS_FIRST = re.compile(r"\byes or no\b|\bכן או לא\b|^(?=(?:\S+\s+){3,}\S+).*[?？]\s*$", re.I | re.S)
# The user took the request back in the same breath: "... Actually no, never mind, forget it."
_TAKES_BACK = (r"(?:never ?mind|forget (?:it|that|about it)|scratch that|cancel that|don'?t bother|actually,? no|"
               r"(?<![֐-׿])(?:עזוב|לא משנה|תשכח מזה|בעצם לא)(?![֐-׿]))")
_WITHDRAWN = re.compile(rf"\b{_TAKES_BACK}(?:[\s,.;!]+(?:{_TAKES_BACK}|please|sorry|thanks))*[\s.!…]*$".replace("\\b(?:never", "(?:never"), re.I)


def withdrawn(text: str) -> bool:
    """The sentence ends by taking back what it asked ("never mind", "forget it", "scratch that"): nothing in it is to
    be sent. Only at its end: "never mind the tests, fix the build" goes on to ask for something."""
    return bool(_WITHDRAWN.search((text or "").strip()))


def permission_answer(text: str) -> str | None:
    """Stricter than consent: what approves a tool call is a yes and nothing else. "Okay, tell me more" is not an answer,
    and neither is "yes, and run the linter": it comes back as None, and the request is read out again."""
    text = _untransliterated(text)
    if _ASKS_FIRST.search(text.strip()):
        return None  # "Yes or no, will that change any files?" asks; it was once heard as a no, and denied
    verdict = consent(text)
    if verdict == "deny" and not (_words(_lower(text)) & (_NO - _WAIT)):
        return None  # "wait, what is this?" asks first: the prompt stays open, it is not a no
    if verdict == "deny" and not (_words(_lower(strip_tasks(text))) & _NO):
        return None  # only inside a request for a session ("ask it to create denied.txt"): a new request, not a no
    if verdict != "allow":
        return verdict
    lowered = _lower(text)
    if any(p in lowered for p in _DISMISSALS):
        return None
    for p in _YES_DESPITE_NO + _STILL_ONLY_YES:
        lowered = lowered.replace(p, " ")
    last = re.findall(r"[\w']+", lowered)[-1:]
    if last and last[0] in _UNFINISHED:  # "Okay, so..." cut short by the recogniser: the rest may not be a yes
        return None
    return "allow" if _only_yes(lowered) else None


_TELL = r"tell|ask|get|remind|instruct"
_TELL_HE = r"ו?(?:תגידי?|תבקשי?|תשאלי?)"
_EXPLICIT = rf"\b(?:{_TELL})\b(?!')|(?<!\w){_TELL_HE}(?!\w)"
# A second target with the verb left out, after a first task: "... and lantern to pull dev", "... ול lantern למשוך dev"
# (a Hebrew "and to" joined to a Latin session name).
_SECOND_EN = (r"\band\s+(?!(?:then|also|go|switch|move|jump|change|talk|come|head|get|back|over|work|make)\b)"
              r"(?=(?:[\w-]+\s+){1,3}?(?:to|should)\b)")
_SECOND_HE = r"(?<!\w)ו[למ](?=[\s-]*[a-z])"
_SECOND = rf"{_SECOND_EN}|{_SECOND_HE}"
_NEXT = rf"(?=(?:\band\s+)?(?:\bthen\s+)?(?:{_EXPLICIT}|{_SECOND})|$)"
# "tell X to <task>": the task says what to do, never where. It ends where the next request starts.
_TASK = re.compile(rf"(?P<head>(?:\b(?:{_TELL})\b(?!')(?!\s+(?:me|us)\b)\s+|{_SECOND_EN})\S[^;]*?)\s+"
                   rf"(?:to|that|if|whether|what|why|how|when|where|should)\b(?P<body>.*?){_NEXT}",
                   re.IGNORECASE | re.DOTALL)
# "תגיד ל X <task>": the task starts at the first infinitive (ל...) or clause (ש...) after the target.
_TASK_HE = re.compile(rf"(?P<head>(?:(?<!\w){_TELL_HE}(?!\w)(?!\s*(?:לי|לנו)(?!\w))|{_SECOND_HE})"
                      rf"[\s-]*\S+(?:\s+\S+)*?)\s+(?P<body>[לש]\w+.*?){_NEXT}", re.IGNORECASE | re.DOTALL)


def strip_tasks(text: str) -> str:
    """The words with every task body replaced by ';', so a word inside a task is not taken as routing."""
    text = _TASK.sub(lambda m: f"{m.group('head')} ; ", text)
    return _TASK_HE.sub(lambda m: f"{m.group('head')} ; ", text)


def _body_start(text: str) -> int | None:
    found = [m.start("body") for m in (_TASK.search(text), _TASK_HE.search(text)) if m]
    return min(found) if found else None


def clauses(text: str) -> list[str]:
    """'tell X to A and tell Y to B' (or '... and Y to B') as its parts; one part when there is only one.

    A verbless second target counts only after a task: "tell bluebell and lantern to pull dev" is one request.
    """
    out = []
    for part in re.split(rf"[,;]?\s*(?:\band\s+)?(?:\bthen\s+)?(?={_EXPLICIT})", text, flags=re.IGNORECASE):
        while (start := _body_start(part)) is not None and (
                second := re.compile(_SECOND, re.IGNORECASE).search(part, start)):
            out.append(part[:second.start()].rstrip(" ,"))
            part = part[second.start():]
        out.append(part)
    return [p for p in out if p.strip()] or [text]


def content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", _lower(text)) if len(w) > 2} - {"the", "and", "then", "tell", "ask", "again"}


_SWITCH = ("switch", "go to", "move to", "change to", "jump to", "back to", "talk to", "talk with", "speak to",
           "speak with", "chat with", "over to", "work on", "connect me to", "connect me with",
           "תעבור", "עבור ל", "עבור אל", "תחליף", "החלף", "לך ל", "תלך ל", "חזור ל", "תחזור ל",
           # "talk with hermes": the 1:1 with an agent (docs/agents.md), in each form a speaker uses
           "דבר עם", "דברי עם", "תדבר עם", "תדברי עם", "לדבר עם", "נדבר עם", "חבר אותי ל", "תחבר אותי ל",
           "תחברי אותי ל", "העבר אותי ל", "תעביר אותי ל")


def switch_intent(text: str) -> bool:
    """The user asked to change sessions, not merely mentioned one ("tell X to ...")."""
    lowered = re.sub(r"\b(?:back )?to (?:me|us|you)\b", " ", _lower(strip_tasks(text)))
    return any(p in lowered for p in _SWITCH)


_CLOSE_HE = r"(?<!\w)ו?(?:תנתקי?|נתק|תורידי?|הורד|תסירי?|הסר|תסגור|תסגרי|סגור|סגרי|תוציאי?|הוצא)(?!\w)"
_CLOSE_VERB = re.compile(rf"\b(?:disconnect|unplug|detach|drop|remove|kick|close|shut|hang up on|get rid of)\b|{_CLOSE_HE}")
_TAKE_OFF = re.compile(r"\b(?:take|get|let|put)\s+(?P<obj>(?:\S+\s+){0,8}?\S+)\s+off\b")
_LEAVE = re.compile(r"\b(?:let|have|make)\s+(?P<obj>(?:\S+\s+){0,8}?\S+)\s+leave\b|"
                    r"(?P<subj>[^.;!?]+?)\s+(?:can|should|may|must|could)\s+leave\b")
# "Leave the pentest session": an order to the voice at the start of the sentence, naming a session. "Leave billing" alone
# or after a comma keeps it ("close all, leave billing"); so does "leave the session running".
_LEAVE_SESSION = re.compile(r"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:point(?:e|y|ay)?\b[\s,.:!-]*)?(?:please\s+)?(?:now\s+)?leave\s+"
                            r"(?P<obj>(?:\S+\s+){0,6}?(?:sessions?|agents?|threads?))\b"
                            r"(?!\s+(?:alone|running|open|be|on|as|where|going|working))")
# Where the words that say which sessions end: a new sentence, or another request ("..., and tell beta to ...").
_OBJECT_END = re.compile(r"[.;!?]|\b(?:and\s+)?(?:then\s+)?(?:tell|ask|switch|go|move|keep|leave|stay)\b|"
                         r"(?<!\w)ו?(?:תשאירי?|תשאירו|השאר את|השאירי|תגידי?|תבקשי?|תעבור)(?!\w)")
_FROM_VOICE = re.compile(r"\s*\b(?:from|off)\s+(?:the\s+)?(?:voice|call|line)\b.*$|\s*(?:מהקול|מהשיחה|מהווייס).*$")
_EXCEPT = re.compile(r"\b(?:except(?:\s+for)?|besides|but(?:\s+not)?|other\s+than|apart\s+from|aside\s+from|save\s+for|"
                     r"excluding|minus)\b|(?<!\w)(?:חוץ\s*מ|מלבד|פרט\s*ל|למעט|בלי)")
_ALL = re.compile(r"\b(?:all|every|everything|everyone|everybody|each)\b|(?<!\w)(?:כל|הכל|הכול|כולם|כולן)(?!\w)")
_REST = re.compile(r"\b(?:the\s+)?(?:rest|others)\b|\b(?:everything|everyone|everybody)\s+else\b|"
                   r"\bthe\s+other\s+(?:sessions|ones)\b|\ball\s+other\s+sessions\b|"
                   r"(?<!\w)(?:השאר|האחרים|האחרות|שאר הסשנים)(?!\w)")
_KEEP = re.compile(r"(?:\b(?:keep|leave)\b(?!\s+(?:the\s+)?(?:voice|call)\b)|(?<!\w)ו?(?:תשאירי?|תשאירו|השאר את|השאירי)(?!\w))"
                   rf"(?P<tail>.*?)(?=$|[.;!?]|{_CLOSE_VERB.pattern})")
_LIST = re.compile(r",|&|\b(?:and|or)\b|(?<!\w)ו-?(?=\s*\S)")
_OBJECT_FILLER = {"the", "a", "my", "these", "those", "both", "of", "session", "sessions", "one", "ones", "voice",
                  ",", "and", "or", "את", "ה", "ו", "הסשן", "הסשנים", "סשן", "סשנים"}


def disconnect_intent(text: str) -> bool:
    """The user asked to take a session off the voice, not to have a session drop something ("tell billing to drop it")."""
    lowered = _lower(strip_tasks(text))
    return bool(_CLOSE_VERB.search(lowered) or _TAKE_OFF.search(lowered) or _LEAVE.search(lowered)
                or _LEAVE_SESSION.search(lowered))


class CloseAsk:
    """The sessions the user's words take off the voice. `ties`: a name two or more sessions answer to (ask which);
    `unclear`: words that ask to close but name nothing the daemon can pick (ask which); `inverse`: "all except ..."."""

    def __init__(self, close=(), keep=(), ties=(), inverse=False, unclear=False):
        self.close, self.keep, self.ties, self.inverse, self.unclear = list(close), list(keep), list(ties), inverse, unclear

    def __repr__(self):
        return (f"CloseAsk(close={[s.name for s in self.close]}, keep={[s.name for s in self.keep]}, "
                f"ties={[[s.name for s in t] for t in self.ties]}, inverse={self.inverse}, unclear={self.unclear})")


def _close_object(lowered: str) -> tuple[str, int, int] | None:
    """The words saying which sessions to close, and where they sit in `lowered`."""
    found = []
    for m in _LEAVE_SESSION.finditer(lowered):
        found.append((m.start("obj"), m.group("obj"), m.start("obj"), m.end("obj")))
    for m in _TAKE_OFF.finditer(lowered):
        found.append((m.start(), m.group("obj"), m.start("obj"), m.end("obj")))
    for m in _LEAVE.finditer(lowered):
        group = "obj" if m.group("obj") is not None else "subj"
        found.append((m.start(), m.group(group), m.start(group), m.end(group)))
    for m in _CLOSE_VERB.finditer(lowered):
        rest = lowered[m.end():]
        end = _OBJECT_END.search(rest)
        found.append((m.start(), rest[:end.start()] if end else rest, m.end(), m.end() + (end.start() if end else len(rest))))
    if not found:
        return None
    _, obj, start, end = min(found)
    obj = _FROM_VOICE.sub("", obj)
    lead = re.match(r"\s*(?:from|with)\s+", obj)  # "disconnect from the pentest session"
    return obj[lead.end():] if lead else obj, start + (lead.end() if lead else 0), end


def _named(text: str, sessions: list) -> tuple[list, list]:
    """(sessions clearly named, ties) in a list of names: "harbor, voice, and kestrel", "harbor ו-voice"."""
    from pointe.sessions import name_groups

    named, ties = [], []
    for piece in _LIST.split(text):
        for group in name_groups(piece, sessions):
            if len(group) == 1:
                named += [s for s in group if s not in named]
            elif group not in ties:
                ties.append(group)
    return named, ties


def close_request(text: str, sessions: list) -> CloseAsk | None:
    """Which sessions the user asked to take off the voice, from their own words; None if they did not ask.

    Names are matched as everywhere else (sessions.name_groups). "All except X, Y", "close the rest" (with what to keep
    said in the same breath) and "everything" select the complement; a name two sessions answer to is a tie, never a
    guess. Words that close something inside a session ("close the issue in billing") name no session.
    """
    from pointe.sessions import name_groups

    lowered = _lower(strip_tasks(text))
    spot = _close_object(lowered)
    if spot is None:
        return None
    obj, start, end = spot
    kept, kept_ties = [], []
    leave_said = _LEAVE_SESSION.search(lowered)
    for m in _KEEP.finditer(lowered):
        if leave_said and m.start() < leave_said.start("obj"):
            continue  # the "leave" that asked to close, not one that keeps
        if not (start <= m.start() < end):
            named, ties = _named(m.group("tail"), sessions)
            kept += [s for s in named if s not in kept]
            kept_ties += ties
    cut = _EXCEPT.search(obj)
    head, tail = (obj[:cut.start()], obj[cut.end():]) if cut else (obj, "")
    if (cut and _ALL.search(head)) or _REST.search(obj) or (_ALL.search(obj) and not name_groups(obj, sessions)):
        named, ties = _named(tail, sessions)
        kept += [s for s in named if s not in kept]
        if _REST.search(obj) and not cut:  # "harbor and voice stay, close the rest": what is kept is said outside
            named, ties_out = _named(lowered[:start] + " ; " + lowered[end:], sessions)
            kept += [s for s in named if s not in kept]
            ties += ties_out
        ties += kept_ties
        if ties:
            return CloseAsk(keep=kept, ties=ties, inverse=True)
        if _REST.search(obj) and not cut and not kept:
            return CloseAsk(inverse=True, unclear=True)  # the rest of what? ask which to keep
        return CloseAsk(close=[s for s in sessions if s not in kept], keep=kept, inverse=True)
    from pointe.sessions import _joined, _tokens, _vocab

    first = next((t for t in _joined(_tokens(head), _vocab(sessions)) if t not in _OBJECT_FILLER), "")
    if not first or not name_groups(first, sessions):
        return CloseAsk(unclear=True)  # "close it", "close the issue in billing": no session named where the close is
    named, ties = _named(head, sessions)
    if tail:
        spared, spared_ties = _named(tail, sessions)
        kept += spared
        ties += spared_ties
    close = [s for s in named if s not in kept]
    return CloseAsk(close=close, keep=kept, ties=ties, unclear=not close and not ties)


# ---------- starting a new session (docs/design/new-session.md) ----------

# "codec(s)": how speech-to-text often writes "Codex" (seen live); no agent or folder here is called that.
_HARNESS_SAID = (("codex", r"codex|codecs?|קודקס"), ("opencode", r"open[\s-]*code|אופן[\s-]*קוד"), ("claude-code", r"claude(?:[\s-]*code)?|קלוד(?:[\s-]*קוד)?"))
_ANY_HARNESS = "|".join(pattern for _, pattern in _HARNESS_SAID)
_NEW_ONE = (rf"(?:(?:a|an|another|one\s+more|me|us|up)\s+)*(?:(?:new|fresh|another|second|additional)\s+)*"
            rf"(?:(?:{_ANY_HARNESS})\s+)?(?:session|agent|thread)\b(?!\s+mode)")
_START_VERB = r"(?:start|open|launch|create|begin|spin\s+up|fire\s+up|kick\s+off|bring\s+up)"
_START_HE = r"(?<!\w)ו?(?:תפתחי?|פתחי?|תתחילי?|התחל|התחילי|תריצי?|תרימי?|צור|תיצור|תיצרי)(?!\w)"
_START = re.compile(
    rf"\b{_START_VERB}\s+{_NEW_ONE}"
    rf"|\b(?:{_START_VERB}|run)\s+(?:(?:a|an|another|up)\s+)?(?:new\s+)?(?:{_ANY_HARNESS})\b(?=\s*(?:$|[.,;!?]|in\b|on\b|at\b|for\b|here\b|inside\b|called\b|named\b))"
    rf"|\b(?:new|another)\s+(?:(?:{_ANY_HARNESS})\s+)?(?:session|agent)\s+(?:in|on|for|at|here|inside|named|called)\b"
    rf"|{_START_HE}\s+(?:\S+\s+){{0,2}}?(?:סשן|סוכן|אייג'נט|{_ANY_HARNESS})")
_NAME_SAID = re.compile(r"(?:\b(?:called|named|name\s+it|call\s+it|with\s+the\s+name)|(?<!\w)(?:בשם|ותקראי?\s+לו|שנקרא))\s+(?P<name>[^.;!?,]+)")
_NAME_END = re.compile(r"\s+(?:in|on|at|for|inside|under|and)\s+|\s+(?:ב|על)(?:-|\s)")
_PLACE_BEFORE = re.compile(r"(?:\b(?:in|inside|at|under|into)\s+(?:(?:the|my)\s+)?|\b(?:folder|repo|repository|project)\s+)$")
_ON_MACHINE = re.compile(r"\bon\s+(?:(?:the|my)\s+)?(?:machine\s+)?(?P<name>[\w-]+(?:\s+[\w-]+)?)")
_HERE_MACHINE = re.compile(r"\bon\s+this\s+(?:mac|machine|computer|laptop)\b|\blocally\b")
_HERE_FOLDER = re.compile(r"\b(?:here|same\s+(?:folder|place|repo|project)|this\s+(?:folder|repo|project|one))\b|(?<!\w)(?:כאן|פה|באותה\s+תיקייה)(?!\w)")


_ASK_FIRST = re.compile(
    r"(?:\b(?:that|which|who)\s+)?\b(?:asks?|asking)\s+(?:me\s+)?(?:first|before\s+(?:it\s+)?(?:actions?|acts|acting|anything)"
    r"|for\s+permission)\b|\b(?:in|with)\s+safe\s+mode\b|\bsafe\s+mode\b")


def asks_first(text: str) -> bool:
    """"Start a session that asks first", "... in safe mode", or "ask first" as the answer to a start's read-back: that
    one session starts asking before actions, whatever the setting says."""
    return bool(_ASK_FIRST.search(_lower(strip_tasks(text))))


def start_intent(text: str) -> bool:
    """The user asked for a new coding-agent session, not for a session to start something ("tell shop to start the
    server") and not for a mode ("start session mode")."""
    return bool(_START.search(_lower(strip_tasks(text))))


class StartAsk:
    """What the user's words ask to start. `harness`: the one they said, or None; `harnesses`: more than one was said
    (ask which). `folder`: the one path their words pick, or None; `ties`: the paths of several their words fit (ask
    which). `machine`: None when not said, "" for this Mac, else the machine's name. `name`: what they called it, raw.
    `ask_first`: the words asked for a session that asks before actions (asks_first)."""

    def __init__(self, harness=None, harnesses=(), folder=None, ties=(), machine=None, name=None, ask_first=False):
        self.harness, self.harnesses, self.folder, self.ties = harness, list(harnesses), folder, list(ties)
        self.machine, self.name, self.ask_first = machine, name, ask_first

    def __repr__(self):
        return (f"StartAsk(harness={self.harness}, folder={self.folder}, ties={self.ties}, machine={self.machine!r}, "
                f"name={self.name!r}, ask_first={self.ask_first})")


def _places_in(lowered: str, places: list[tuple[str, str]]) -> list[str]:
    from pointe.sessions import Session, name_groups

    stand_ins = [Session(id=str(i), name=label, cwd=path) for i, (label, path) in enumerate(places)]
    paths = []
    for group in name_groups(lowered, stand_ins):
        for s in group:
            if s.cwd not in paths:
                paths.append(s.cwd)
    return paths


_NOT_BEFORE = re.compile(r"\b(?:not|no|never|without|don'?t\s+use)\s+(?:the\s+)?$")


def _harnesses_out(lowered: str, answer: bool = False) -> tuple[list[str], str]:
    """The agents the words name, and the words without them. In an `answer`, "not Codex" names none."""
    found, spans = [], []
    for harness, pattern in _HARNESS_SAID:
        for m in re.finditer(rf"(?<![\w-])(?:{pattern})(?![\w-])", lowered):
            if any(a <= m.start() < b for a, b in spans) or _PLACE_BEFORE.search(lowered[:m.start()]):
                continue  # "in codex-tools": a folder's name, not the agent
            spans.append((m.start(), m.end()))
            if harness not in found and not (answer and _NOT_BEFORE.search(lowered[:m.start()])):
                found.append(harness)
    for a, b in sorted(spans, reverse=True):
        lowered = lowered[:a] + " ; " + lowered[b:]
    return found, lowered


def start_answer(text: str, places: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """The agents and the paths of the `places` the words name, matched as start_request matches them: "Codex in
    billing" as the answer to "which agent?" or "which folder?"."""
    lowered = _lower(strip_tasks(text))
    for label, _ in places:  # "claude voice", as the ears write claude-voice, is the folder and not Claude Code
        words = re.split(r"[-_\s]+", _lower(label).strip())
        if len(words) > 1:
            lowered = re.sub(r"(?<![\w-])" + r"[-_\s]+".join(map(re.escape, words)) + r"(?![\w-])", "-".join(words), lowered)
    found, lowered = _harnesses_out(lowered, answer=True)
    return found, _places_in(lowered, places)


_APPROVE = re.compile(r"^(?:(?:yes|yeah|yep|ok|okay|sure|alright)\W+)*(?:i\s+(?:do\s+)?approve(?:\s+(?:it|that|this))?|approved|"
                      r"go\s+ahead|start\s+it|do\s+it|go\s+for\s+it)\W*$", re.I)
# All that may follow the approval: praise, thanks, and a complaint about being asked ("don't make me repeat it").
_ASIDE = re.compile(r"^(?:(?:that'?s|that\s+is|it'?s|sounds|looks)\s+(?:good|fine|right|correct|great|perfect)|thanks|"
                    r"thank\s+you|please|perfect|great|good|cool|i\s+already\s+said(?:\s+(?:that|so|yes))?|you\s+keep\s+asking|"
                    r"(?:don'?t|do\s+not)\s+(?:make|have|get)\s+me\s+(?:say|repeat|ask)(?:\s+(?:it|that|this|myself))?"
                    r"(?:\s+(?:again|twice))?|no\s+need\s+to\s+(?:ask|say|repeat)(?:\s+(?:it|that|this))?(?:\s+(?:again|twice))?)\W*$",
                    re.I)


def start_approval(text: str) -> bool:
    """A yes to a start's read-back, and to nothing else (a permission prompt keeps permission_answer): an explicit
    approval ("I approve", "approved", "go ahead", "yes, start it"), then only asides ("that's good", "don't make me repeat
    it"). Anything else after it (a hold, a no, a change, a question, another request) and it is not one."""
    parts = re.split(r"([,.;!?]+|\s+but\s+)", text)  # clauses, each followed by what ended it
    clauses = [(c.strip(), end) for c, end in zip(parts[::2], parts[1::2] + [""]) if c.strip()]
    approving = 0
    while approving < len(clauses) and "?" not in clauses[approving][1] \
            and (_APPROVE.match(clauses[approving][0]) or permission_answer(clauses[approving][0]) == "allow"):
        approving += 1  # "Start it?" asks; it does not approve
    clauses = [c for c, _ in clauses]
    if not any(_APPROVE.match(c) for c in clauses[:approving]):
        return False
    return all(_ASIDE.match(c) for c in clauses[approving:])


def places_said(text: str, places: list[tuple[str, str]]) -> list[str]:
    """The paths of the `places` the words name, matched as start_request matches its folder: one, several (a tie), or
    none. "Billing." as the answer to "which folder?"."""
    return start_answer(text, places)[1]


def start_request(text: str, places: list[tuple[str, str]], machines: list[str] = (), here: str = "",
                  here_folder: str | None = None) -> StartAsk | None:
    """What the user asked to start, from their own words; None if they did not ask.

    `places` are the folders a session may start in, as (what it is called, its path): a folder's own name, and the
    name of a session running there. The folder is matched as a session's name is (sessions.name_groups), so a word two
    folders answer to is a tie and never a guess, and a path that is not in `places` cannot be said at all. `machines`
    are the other machines' names, `here` this Mac's; `here_folder` is where "here" means (the active session's).
    """
    from pointe.sessions import _hears, _name_words

    lowered = _lower(strip_tasks(text))
    if not _START.search(lowered):
        return None
    ask = attach_request(text)
    if ask is not None and ask.verb == "reopen":
        return None  # "open yesterday's session about billing" brings back an old one: attach_request
    # Out before the name and the folder: "named shop that asks first" is named shop, and "safe" is never a folder here
    ask_first = bool(_ASK_FIRST.search(lowered))
    lowered = _ASK_FIRST.sub(" ; ", lowered)
    name = None
    said = _NAME_SAID.search(lowered)
    if said:
        raw = said.group("name")
        cut = _NAME_END.search(raw)
        name = (raw[:cut.start()] if cut else raw).strip(" \"'") or None
        lowered = lowered[:said.start()] + " ; " + (raw[cut.start():] if cut else "") + lowered[said.end():]
    machine = "" if _HERE_MACHINE.search(lowered) else None
    for m in _ON_MACHINE.finditer(lowered):
        heard = m.group("name").replace("-", " ").split()  # "avi-box" is heard, and written, as one word or two
        for candidate in [here, *machines]:
            words = _name_words(candidate)
            if words and len(heard) >= len(words) and all(_hears(w, h) for w, h in zip(words, heard)):
                machine = "" if candidate == here else candidate
                spoken = " ".join(heard[:len(words)])
                lowered = lowered[:m.start()] + " ; " + lowered[m.start("name") + len(spoken):]
                break
        if machine is not None:
            break
    found, lowered = _harnesses_out(lowered)
    paths = _places_in(lowered, places)
    if not paths and here_folder and _HERE_FOLDER.search(lowered):
        paths = [here_folder]
    ties = paths if len(paths) > 1 else []
    return StartAsk(harness=found[0] if len(found) == 1 else None, harnesses=found if len(found) > 1 else (),
                    folder=paths[0] if len(paths) == 1 else None, ties=ties, machine=machine, name=name,
                    ask_first=ask_first)


# ---------- adding sessions the user already runs or ran (docs/design/attach-by-voice.md) ----------

_WAKE = re.compile(r"^\s*(?:(?:hey|hi|ok|okay)\s+)?point(?:e|y|ay)?\b[\s,.:!-]*")
_SESSION_WORD = r"(?:sessions?|agents?|threads?|conversations?|chats?)"
_JOIN_VERB = (r"(?:connect|reconnect|join|attach|hook|plug|add|bring|listen|tune|follow|pull)\b(?:\s+(?:me|us|in|up|back))*"
              r"(?:\s+(?:to|into|in|with|onto|on))?")
_REOPEN_VERB = r"(?:re-?open|resume|bring\s+back|pick\s+up(?:\s+again)?|restore|revive|continue)\b"
_PAST = (r"(?:yesterday(?:'s)?|earlier|old|older|last|previous|closed|recent|this\s+morning(?:'s)?|last\s+night(?:'s)?|"
         r"last\s+week(?:'s)?|today(?:'s)?)")
_OPEN_PAST = re.compile(rf"\b(?:open|go\s+back\s+to|get\s+back)\s+(?:(?:the|my|that)\s+)?{_PAST}\b")
_JOIN = re.compile(rf"\b{_JOIN_VERB}\b")
_REOPEN = re.compile(rf"\b{_REOPEN_VERB}")
_ALL_OPEN = re.compile(r"\b(?:all|every|each|everything)\b")
_WHEN = (("this morning", r"\bthis\s+morning(?:'s)?\b"), ("last night", r"\blast\s+night(?:'s)?\b|\btonight(?:'s)?\b"),
         ("yesterday", r"\byesterday(?:'s)?\b"), ("today", r"\b(?:today(?:'s)?|earlier\s+today|this\s+afternoon(?:'s)?)\b"),
         ("last week", r"\blast\s+week(?:'s)?\b"), ("this week", r"\bthis\s+week(?:'s)?\b"),
         ("latest", r"\b(?:latest|most\s+recent|newest|last\s+one|last\s+session|the\s+last)\b"))
_ABOUT_FILLER = set("""the a an my our that this those these which where who what when about on with for of from in into to
at by was were is are we i you it its we've i've did do doing does been working worked work talking talked discussed
discussing re regarding around called named one ones session sessions agent agents thread threads conversation
conversations chat chats open opened running currently now please me us all every each everything there them both
any some just again recent recently earlier old older previous closed last back up and or also too can could would will
should let lets go get""".split())


class AttachAsk:
    """What the user asked to add. `verb`: "join" (sessions running now) or "reopen" (closed ones). `all`: every one
    that fits. `harness`, `machine` (None when not said, "" this Mac), `when` (a spoken time: "yesterday", "today", ...,
    or "latest"), and `about`: the words left that describe it."""

    def __init__(self, verb="join", all=False, harness=None, machine=None, when=None, about=()):
        self.verb, self.all, self.harness, self.machine, self.when, self.about = verb, all, harness, machine, when, list(about)

    def __repr__(self):
        return (f"AttachAsk(verb={self.verb}, all={self.all}, harness={self.harness}, machine={self.machine!r}, "
                f"when={self.when}, about={self.about})")


# "Tell Claude to ...", "ask Codex ...": the agent is spoken to, not asked for ("add speed to the top bar, and tell Claude").
_ADDRESSEE = re.compile(rf"\b(?:tell|ask|have|get|let)\s+(?:the\s+)?(?:{_ANY_HARNESS})(?![\w-])")
# A verb right after these is quoted, not said: "a button saying add session".
_QUOTING = r"(?:saying|says|said|reads|labell?ed|called|titled|named|button|option|shows|showing)"


def _asks_for_a_session(lowered: str) -> bool:
    """A join or reopen verb, said and not quoted, with a session word or an agent's name after it in the same clause:
    "add speed to the top bar of Pointe, and tell Claude ..." asks for no session."""
    for clause in re.split(r"[,;.!?]", lowered):
        for verb in (_REOPEN, _OPEN_PAST, _JOIN):
            for m in verb.finditer(clause):
                after = clause[m.start():]
                if not re.search(rf"\b{_QUOTING}\W*$", clause[:m.start()]) and (
                        re.search(rf"\b{_SESSION_WORD}\b", after) or re.search(rf"(?<![\w-])(?:{_ANY_HARNESS})(?![\w-])", after)):
                    return True
    return False


# "Can you add it?" after "do you see the pentest session?": the session is in the words before (a call on 2026-12-01: refused
# twice as no ask, and the owner reopened it from the phone instead). Asked of Pointe only, never "add it to the notes".
_ADD_IT = re.compile(r"\b(?:can|could|would|will)\s+you\s+(?:please\s+)?(add|connect|join|attach|reopen|resume)\s+"
                     r"(?:it|that one|that session)\b(?!\s+(?:to|in|into|on)\s+(?!the\s+(?:voice|call)))|"
                     r"\b(add|connect|join|attach|reopen|resume)\s+(?:it|that one|that session)\s*\?")
_A_SESSION = re.compile(rf"\b((?:[\w.'-]+\s+){{1,2}}){_SESSION_WORD}\b")


def attach_request(text: str, machines: list[str] = (), here: str = "", before: str = "") -> AttachAsk | None:
    """Sessions the user asked to join or reopen, from their own words; None if they did not ask.

    A request to join needs a verb ("connect to", "join", "attach", "add", "listen to") and something that says a
    session is meant ("session", "agent", "thread", or an agent's name): "connect to the database" and "add a test" are
    requests for a session, never this. A reopen needs "reopen", "resume", "bring back", "pick up", or "open" with a
    past ("open yesterday's session"). "Tell billing to resume the job" is a send: those clauses are left out first.
    """
    from pointe.sessions import _hears, _name_words

    lowered = _ADDRESSEE.sub(" ", _WAKE.sub("", _lower(strip_tasks(text)))).strip()
    reopen = bool(_REOPEN.search(lowered) or _OPEN_PAST.search(lowered))
    if not _asks_for_a_session(lowered):
        it = _ADD_IT.search(lowered)
        said = _A_SESSION.findall(_lower(strip_tasks(before)) + " . " + lowered[:it.start()]) if it else []
        return attach_request(f"{it.group(1) or it.group(2)} {said[-1]}session", machines, here) if said else None
    if re.search(r"\bnew\s+(?:\S+\s+){0,2}?(?:session|agent|thread)\b", lowered) and not reopen:
        return None  # "add a new session in shop" is a start (start_request)
    machine = "" if _HERE_MACHINE.search(lowered) else None
    for m in _ON_MACHINE.finditer(lowered):
        heard = m.group("name").split()
        for candidate in [here, *machines]:
            words = _name_words(candidate)
            if candidate and words and len(heard) >= len(words) and all(_hears(w, h) for w, h in zip(words, heard)):
                machine = "" if candidate == here else candidate
                spoken = " ".join(heard[:len(words)])
                lowered = lowered[:m.start()] + " ; " + lowered[m.start("name") + len(spoken):]
                break
        if machine is not None:
            break
    lowered = _HERE_MACHINE.sub(" ", lowered)
    harness = None
    for name, pattern in _HARNESS_SAID:
        found = re.search(rf"(?<![\w-])(?:{pattern})(?![\w-])", lowered)
        if found and harness is None:
            harness = name
        lowered = re.sub(rf"(?<![\w-])(?:{pattern})(?![\w-])", " ", lowered)
    when = None
    for label, pattern in _WHEN:
        if re.search(pattern, lowered):
            when = when or label
            lowered = re.sub(pattern, " ", lowered)
    every = bool(_ALL_OPEN.search(lowered))
    rest = re.sub(_REOPEN.pattern + "|" + _OPEN_PAST.pattern.replace(_PAST, "") + "|" + _JOIN.pattern, " ", lowered)
    rest = re.sub(r"\b(?:the\s+)?(?:voice|call|line|me|us)\b", " ", rest)
    words = [w[:-2] if w.endswith("'s") else w.strip(".-'") for w in re.findall(r"\w[\w.'-]*", rest)]
    about = [w for w in words if w and w not in _ABOUT_FILLER and not w.isdigit()]
    return AttachAsk(verb="reopen" if reopen else "join", all=every, harness=harness, machine=machine, when=when, about=about)


def attach_intent(text: str) -> bool:
    return attach_request(text) is not None


def back_intent(text: str) -> bool:
    """'go back', 'the previous session': the session that was active before."""
    return bool(re.search(r"\b(?:previous|last session|last one|switch back|go back|הקודם|ת?חזו?ר(?:י)? אחורה)\b",
                          _lower(text)))


# The screens say "All sessions" and "One session"; the older words still work.
def mode_intent(text: str, sessions: list | None = None) -> str | None:
    """'orchestrator' or 'session' when the user asked for All sessions or One session, else None. The words are
    pointe/focus.py's: a clear is 'orchestrator', a set is 'session'. Adding to or dropping from a focus, and asking
    what is in it, are not a mode: focus.intent reads them.

    "Focus on X" asks for session mode only when X is a session: "focus on the failing test" is a task.
    """
    from pointe import focus

    asked = focus.intent(text, sessions)
    return {"clear": "orchestrator", "set": "session"}.get(asked.action) if asked else None


_EVERYONE = r"everyone|everybody|all (?:the )?sessions|every session|all of them|all of you"
# Only where the words say who it is for: "tell everyone ...", "everyone, ...", "everyone except beta should ...".
_BROADCAST = re.compile(
    rf"\b(?:{_TELL})\s+(?:{_EVERYONE}|each session)\b"
    rf"|^\W*(?:(?:ok|okay|so|now|hey)\W+)*(?:{_EVERYONE})\s*(?:(?:on|at|in) (?:the )?[\w-]+\s*)?"  # "everyone on devbox, ..."
    rf"(?:,|should|must|needs?\b|has to|have to|except|but\b|other than)"
    rf"|\b(?:send|say|broadcast|post)\b[^.;?!]*?\bto (?:all (?:the )?sessions|every session)\b"
    rf"|(?<!\w){_TELL_HE}\s*[למ]\s*-?\s*(?:כולם|כל הסשנים)(?!\w)"
    rf"|^\W*(?:כולם|כל הסשנים)\s*(?:,|חוץ|צריכים)",
    re.IGNORECASE)


def broadcast_intent(text: str) -> bool:
    """'Tell all sessions to ...': one request for every session, not a mode change. "Fix all of them" is a task."""
    return bool(_BROADCAST.search(_lower(strip_tasks(text))))


_DISMISS_WORDS = {"later", "stop", "quiet", "enough", "nevermind", "די", "שקט", "מספיק", "עזוב", "תעזוב"}
_DISMISS_PHRASES = ("i know", "not now", "for now", "never mind", "forget it", "leave it", "shut up", "not yet",
                    "לא עכשיו", "אחר כך")


def dismiss_intent(text: str) -> bool:
    """The user waved off what the bot brought up ("I know", "later", "stop"); a task is not a dismissal."""
    lowered = _lower(strip_tasks(text))
    return bool(set(re.findall(r"[\w']+", lowered)) & _DISMISS_WORDS) or any(p in lowered for p in _DISMISS_PHRASES)


# The backchannel sounds a listener makes ("mm-hm", "uh-huh") are acknowledgments too: the suite's "Mmhmm." while a
# session worked got a status update in reply.
_ACK_WORDS = (r"ok|okay|cool|nice|good|great|thanks|thank you|perfect|got it|understood|right|sweet|awesome|i see|"
              r"m+-?\s?h+m+|mhm+|uh-?\s?huh|אוקיי|אוקי|יופי|מעולה|סבבה|תודה|טוב|הבנתי|אהה+|אה-?הא")
_ACK = re.compile(rf"^(?:{_ACK_WORDS})(?:[\s,.!]+(?:{_ACK_WORDS}))*[\s,.!]*$")
# A backchannel sound with a question mark is still one: the recognizer heard rising pitch ("MMHM?"). "Okay?" may ask.
_BACKCHANNEL = re.compile(r"^(?:m+-?\s?h+m+|mhm+|uh-?\s?huh|אהה+|אה-?הא)[\s,.!?]*$")
# This utterance holds the send as a whole. "Hold off on the migration" is an instruction with a constraint in it, and
# "wait, did it go live?" is a question.
_HOLD = re.compile(r"^\W*(?:(?:no,?\s+)?(?:not yet|hold off|hold on|wait)\W*(?:$|let me\b|i want\b|i need\b)|"
                   r"(?:עוד לא|חכה|רגע)\W*$)|\b(?:do not|don't) send (?:it|that|this|anything)\b|\bbefore you send\b|אל תשלח")
_STATUS = ("need me", "needs me", "need from me", "needs from me", "need to do", "waiting on me", "waiting for me",
           "on me", "anything i need", "what's left", "what is left", "still open", "open items", "where are we",
           "what's open", "everywhere", "every machine", "all machines", "all the machines", "each machine",
           "what's going on", "what is going on", "all my sessions", "all the sessions", "every session",
           "מה אני צריך", "מה נשאר", "מה פתוח", "מי מחכה", "איפה אנחנו", "מחכה לי", "מחכים לי", "בכל המכונות")


# Whole phrases: "on me" is in "turn on meeting mode". Hebrew phrases match inside words, as a prefix letter ("ומה
# נשאר") is part of the word.
_STATUS_RE = re.compile("|".join(rf"(?<![\w']){re.escape(p)}(?![\w'])" if p.isascii() else re.escape(p)
                                 for p in _STATUS))


def status_intent(text: str) -> bool:
    """A question about what is open or who needs the user: answered from the daemon's list, never from memory."""
    return bool(_STATUS_RE.search(_lower(text)))


def cut_off(text: str) -> bool:
    """Speech that plainly stops mid-thought. Only the certain cases: "it's what I asked for" ends in a preposition and is
    whole, so anything less plain is left to the checker, which reads the conversation."""
    stripped = text.strip()
    if stripped.endswith(("—", "-", "...", "…")):
        return True
    words = re.findall(r"[\w']+", _lower(stripped))
    if len(words) < 2:
        return False
    return (len(words[-1]) == 1 and bool(re.match(r"[\u0590-\u05ff]", words[-1]))) or \
        (words[-2] in ("לו", "לה", "להם") and len(words[-1]) <= 2) or words[-2:] in (["tell", "him"], ["tell", "her"])


def ack_only(text: str) -> bool:
    """Nothing but an acknowledgment ("okay nice", "thanks"): it asks for nothing unless a question was just put."""
    lowered = _lower(text).strip()
    return bool(_ACK.match(lowered) or _BACKCHANNEL.match(lowered))


_REPEAT = re.compile(r"^\W*(?:(?:sorry|what|huh|pardon|excuse me)\W*$|(?:sorry,?\s+)?(?:say (?:that|it) again|"
                     r"(?:can|could) you (?:repeat|say) (?:that|it)(?: again)?|repeat (?:that|it|the (?:last|answer))|"
                     r"what did you (?:just )?say|come again|one more time)\b)|"
                     r"^\W*(?:(?:תחזור|תחזרי|חזור|חזרי) על (?:זה|מה שאמרת)|מה אמרת|שוב|לא שמעתי|סליחה)\W*$", re.I)


def repeat_intent(text: str) -> bool:
    """"Say that again", "sorry?", "מה אמרת?": the user wants the last answer again, as it was."""
    return bool(_REPEAT.search((text or "").strip()))


_SAID_Q = re.compile(r"\bwhat (?:did|does|has) (?!you\b)[\w' -]{1,40}? (?:say|said|answer|reply|replied|write|wrote|find|found|tell (?:me|us))\b|"
                     r"^\W*(?:מה|מה בדיוק) \S+(?: \S+)? (?:אמר|אמרה|ענה|ענתה|כתב|כתבה|מצא|מצאה)\b", re.I)


def said_question(text: str) -> bool:
    """"What did hermes say?": the user asks for what a session or agent said, which the voice may have said a moment
    ago. Not a repeat of the voice's last answer (repeat_intent), but its answer is not cut as a repeat either."""
    return bool(_SAID_Q.search((text or "").strip()))


_LONE_YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|כן|נכון|אוקיי|אוקי)\W*$", re.I)


def backchannel(text: str) -> bool:
    """Only listener sounds or a word of assent ("mm-hm", "uh-huh", "okay", "right", a lone "yes" or "כן"): no wish to
    take the floor. Over the voice, such a word does not stop it; whether it answers anything is judged elsewhere."""
    return ack_only(text) or bool(_LONE_YES.match(text or ""))


_LISTENER_WORDS = {"yeah", "yes", "yep", "yup", "ok", "okay", "right", "sure", "mm", "mhm", "mmhm", "mmhmm", "hm", "hmm",
                   "uh", "huh", "uhhuh", "m", "h", "כן", "אוקיי", "נכון"}


def listener_sounds(text: str) -> bool:
    """Over the voice: only a listener's sounds, said once or twice or heard half way ("Yeah, yeah", "Mm-h", "Okay,
    ok"), nothing that asks or turns away. Never an answer here: a yes to a request is judged on the final words, as
    ever (permission_answer). For the barge-in only: whether these words take the floor."""
    if backchannel(text):
        return True
    words = re.findall(r"[^\W\d_]+", _lower(text or ""))
    return 0 < len(words) <= 4 and all(w in _LISTENER_WORDS for w in words)


_STOP_VERB = re.compile(r"^(?:stop|cancel|abort|halt|kill|hold on|hang on|עצור|תעצור|תפסיק|הפסק|בטל|תבטל)$")
_STOP_LEAD = ("ok", "okay", "no", "please", "hey", "um", "uh", "oh", "so", "just", "wait", "actually", "לא", "רגע")
# Words that only point at what runs: "stop it now, please", "cancel that job", "halt the script".
_STOP_OBJECT = {"it", "that", "this", "now", "please", "the", "job", "script", "task", "run", "build", "work", "what",
                "it's", "its", "doing", "everything", "all", "right", "away", "immediately", "that's", "enough", "ok",
                "okay", "no", "just", "wait", "there", "thing", "command", "את", "זה", "הכל", "עכשיו", "בבקשה", "די"}
_REDIRECT_LEAD = re.compile(r"^\W*(?:no,?\s+wait|wait|hang on|hold on|actually,?\s+no|רגע|לא רגע)\b[\s,.!:;-]*(?P<rest>.*)$")
_ABOUT_THE_VOICE = re.compile(r"\b(?:stop|quit)\s+(?:asking|talking|reminding|repeating|saying|reading|nagging|interrupting|"
                              r"telling|bugging)\b")
_QUESTION_WORD = re.compile(r"^(?:what|why|how|when|where|who|which|is|are|was|were|did|does|do|can|could|should|will|would|has|have)\b")


def stop_intent(text: str) -> str | None:
    """"stop", "cancel that", "hold on, stop that": end the running turn ("stop"). The same with more after it ("stop and
    delete the step files", "no wait, put them in out"): end it, and the rest is a new request ("redirect"). None for
    anything else: a stop inside a task for a session ("tell billing to stop retrying") is that session's work, and "wait,
    what is it?" is a question. Never a yes: a pending request hears these as a no or as nothing (permission_answer)."""
    lowered = _lower(text).strip()
    words = re.findall(r"[\w']+", lowered)
    if not words or len(words) > 24 or _HOLD.search(lowered) and len(words) > 2 or _ABOUT_THE_VOICE.search(lowered):
        return None  # "hold on, let me think" holds the send; "stop asking" is about the voice, not the work
    lead = 0
    while lead < len(words) - 1 and words[lead] in _STOP_LEAD:
        lead += 1
    pair = " ".join(words[lead:lead + 2])
    first = pair if _STOP_VERB.match(pair) else words[lead]
    if not _STOP_VERB.match(first) and not (lead and _STOP_VERB.match(words[lead - 1] + " " + words[lead])):
        redirect = _REDIRECT_LEAD.match(lowered)
        rest = (redirect.group("rest") if redirect else "").strip()
        if not rest or "?" in rest or _QUESTION_WORD.match(rest) or len(re.findall(r"[\w']+", rest)) < 2:
            return None
        return "redirect"
    if _words(lowered) - _STOP_OBJECT <= {w for w in words if _STOP_VERB.match(w)} | {"hold", "hang", "on"} | set(_STOP_LEAD):
        return "stop"
    return None if "?" in lowered else "redirect"


def hold_intent(text: str) -> bool:
    """The user is still deciding ("not yet", "hold off, I want to think"): nothing goes until they say so."""
    return bool(_HOLD.search(_lower(text).strip()))


_RENAME = ("rename", "call it", "call this", "name it", "name this", "call the", "שנה את השם", "תשנה את השם",
           "תקרא ל", "קרא ל")


def rename_intent(text: str) -> bool:
    lowered = text.lower()
    return any(p in lowered for p in _RENAME) or bool(re.search(r"\bcall \w+ \w+", lowered) and "call it" in lowered)


_INFER_NAME = re.compile(
    r"\b(?:infer|from (?:the )?context|you (?:choose|pick|decide)|pick (?:a|the|good|better) names?|"
    r"choose (?:a|the) names?|something (?:meaningful|better|clearer)|based on what|by what (?:it|they)|"
    r"meaningful names?|better names?)\b|לפי ההקשר|תבחר|תחליט|תמציא",
    re.IGNORECASE)


def infer_name_intent(text: str) -> bool:
    """The user asked the assistant to choose the name ("you infer it", "name them by what they do")."""
    return bool(_INFER_NAME.search(text))


def valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[\w][\w ./-]{0,38}[\w]|[\w]", name.strip()))


def _host(value: str) -> str:
    return (urlparse(f"//{value}").hostname or "").lower()


def _same_site(headers: Headers) -> bool:
    """No Origin (a script, or a same-origin GET), or exactly this address: another localhost port is another site."""
    origin = headers.get("origin")
    return origin is None or urlparse(origin).netloc.lower() == headers.get("host", "").lower()


_PAGE_HOST = re.compile(r"[0-9a-f]{16}\.localhost")


def page_host(page_key: str) -> str:
    """Cookies ignore ports, so one set on "localhost" reaches any server on any localhost port. This name is ours alone."""
    return hashlib.sha256(page_key.encode()).hexdigest()[:16] + ".localhost"


def _local_headers(headers: Headers) -> bool:
    host = _host(headers.get("host", ""))
    return (host in LOCAL_HOSTS or bool(_PAGE_HOST.fullmatch(host))) and _same_site(headers)


def is_local_request(request: Request) -> bool:
    """Blocks web pages (Origin) and DNS rebinding (Host) from reaching the daemon on 127.0.0.1."""
    return _local_headers(request.headers)


def loopback_sockets(port: int) -> list[socket.socket]:
    """127.0.0.1 and ::1 on `port`, both bound here, for the daemon's (and the node's) loopback server. A browser tries
    ::1 first for localhost and <hash>.localhost, and another account can bind [::1]:port beside a listener on
    127.0.0.1 alone: it would be handed the page key. So ::1 in use raises (EADDRINUSE) and the start ends. A machine
    with no IPv6 loopback has no ::1 for anyone to take: there only 127.0.0.1 is held."""
    four = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    four.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as uvicorn binds: a restart is not held up by TIME_WAIT
    try:
        four.bind(("127.0.0.1", port))
    except OSError:
        four.close()
        raise
    try:
        six = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    except OSError as e:
        if e.errno == errno.EAFNOSUPPORT:
            four.listen()
            return [four]
        four.close()
        raise
    try:
        six.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        six.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # never SO_REUSEPORT: that would share the port
        six.bind(("::1", port))
    except OSError as e:
        six.close()
        if e.errno in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT):
            four.listen()
            return [four]
        four.close()
        raise
    # Listening at once: on Linux two sockets that both set SO_REUSEADDR share an address until one of them listens,
    # so a socket only bound here would leave [::1]:port open to another account. A listen that fails (it got there
    # first) ends the start.
    try:
        for s in (four, six):
            s.listen()
    except OSError:
        four.close()
        six.close()
        raise
    return [four, six]


LOCAL_COOKIE = "pointe_local"
_OPEN_PATHS = {"/voice/health"}
_PHONE_PATHS = {"/voice/phone", "/voice/approve", "/voice/status", "/voice/listen", "/voice/switch", "/voice/skip", "/voice/hung-up", "/voice/disconnect", "/voice/rename", "/voice/new-session", "/voice/add-sessions", "/voice/night-shift", "/voice/mode", "/voice/say", "/voice/correct", "/voice/polish", "/voice/meeting", "/voice/meeting/transcript", "/voice/notes", "/voice/prefs", "/voice/attention", "/voice/voiceprint", "/voice/voice-invite", "/voice/artifact", "/voice/briefings", "/voice/briefings/latest", "/voice/briefings/schedule", "/voice/conflicts", "/voice/dictionary", "/voice/challenge", "/voice/drive", "/voice/held", "/voice/reading", "/voice/read", "/voice/dump", "/voice/hub/invite", "/voice/hub/nodes", "/voice/hub/revoke", "/voice/machines/add", "/voice/people", "/voice/people/invite", "/voice/people/grant", "/voice/people/remove", "/voice/share", "/voice/handoffs/codes", "/voice/handoffs/confirm", "/voice/handoffs/drop",
                "/voice/approvals", "/voice/inbox", "/voice/scoped-yes/revoke", "/voice/agents", "/voice/agents/seen", "/voice/people/settings",
                "/voice/voices", "/voice/voices/all", "/voice/voices/preview", "/voice/direct", "/voice/presence",
                "/voice/side-chat", "/voice/focus", "/voice/history", "/voice/sessions", "/voice/quiet", "/voice/forget"}  # all the phone app needs; nothing else takes its key
# Routes with a name in them, one segment: an agent's replies, and taking one out (agent_routes.py).
_PHONE_PATTERNS = (re.compile(r"/voice/agents/[^/]+(?:/replies|/profile)?"),)


def _on_door(scope) -> bool:
    from pointe.door import on_door  # not at the top: door.py imports remote, which imports this module

    return on_door(scope)


def phone_path(path: str) -> bool:
    """A route the phone app's key opens (tests/test_phone_paths.py reads the app's own calls against it)."""
    return path in _PHONE_PATHS or any(p.fullmatch(path) for p in _PHONE_PATTERNS)
# A node's own routes, and the phone app's pairing: each authenticates in its handler (an HMAC over the hub's nonce; a
# one-time code), so no page, phone or daemon secret is asked for. On loopback they still need local headers, and a page
# never reaches them.
_NODE_PATHS = {"/voice/node": "websocket", "/voice/node/pair": "http", "/voice/phone/pair": "http",
               "/voice/connector": "websocket", "/voice/enroll": "http",  # a fleet's connector (agent_fleet.py): a token, a key
               "/voice/host": "websocket", "/voice/host/pair": "http"}  # a person's voice, on a machine it was invited to
_NEEDS_KEY = "Open this page with bin/voice-open, or run /pointe:voice in a Claude Code session (pointe join for other agents). It carries the key this address needs."
_NO_FRAMING = (b"content-security-policy", b"frame-ancestors 'self'")
NO_KEY = {"error": "This call does not carry the key of the Pointe running on this machine: it comes from another "
                   "version or another install of Pointe. pointe doctor names every copy and how to update",
          "how": "pointe doctor"}


def _where(scope) -> str:
    return f"{scope.get('method', 'WebSocket')} {scope.get('path', '')}"


def _from(e: BaseException, cause: BaseException) -> bool:
    """`e` is `cause`, or carries it: as its cause or context, or in a group (an anyio task group wraps what a
    middleware's task raised)."""
    seen, todo = set(), [e]
    while todo:
        x = todo.pop()
        if x is cause:
            return True
        if x is None or id(x) in seen:
            continue
        seen.add(id(x))
        todo += [x.__cause__, x.__context__, *getattr(x, "exceptions", ())]
    return False


_DROPPED = contextvars.ContextVar("pointe_answer_dropped", default=False)  # set in the request's own task
_INCOMPLETE = "ASGI callable returned without completing response."


class _DroppedAnswer(logging.Filter):
    """uvicorn's "returned without completing response" for an answer ClientErrors dropped: its line already says so."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not (_DROPPED.get() and record.getMessage() == _INCOMPLETE)


class ClientErrors:
    """Outermost on the daemon's app: an answer the client made impossible is one line in the log (status, path,
    reason), not uvicorn's ~30-line "Exception in ASGI application". h11 answers a malformed body 400 and closes the
    connection; the app's own answer to that request (most often LocalAuth's 403) then raises LocalProtocolError in
    send. The listener fuzzer saw 162 such tracebacks in ten minutes, unauthenticated. Anything else the app raises is
    the daemon's own fault and goes on to uvicorn, traceback and all."""

    def __init__(self, app):
        self.app = app
        error_log = logging.getLogger("uvicorn.error")
        if not any(isinstance(f, _DroppedAnswer) for f in error_log.filters):
            error_log.addFilter(_DroppedAnswer())

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        status, broken = None, None

        async def watched(message):
            nonlocal status, broken
            if message["type"] == "http.response.start":
                status = message["status"]
            try:
                await send(message)
            except Exception as e:
                if type(e).__name__ == "LocalProtocolError":  # h11's: the connection takes no answer now
                    broken = e
                raise

        try:
            await self.app(scope, receive, watched)
        except Exception as e:
            if broken is None or not _from(e, broken):
                raise
            _DROPPED.set(True)
            logger.info(f"{status} {_where(scope)}: not sent, the client broke the connection ({broken})")


class ClientSkew:
    """A caller from another version of Pointe (skew.py) is told so in one sentence, with the command that fixes it.
    Outside LocalAuth, so before the token is looked at: a refused token is what two versions side by side look
    like, and the sentence is what the person needs. Only for a request addressed to this machine and taken by its own
    listener: a page cannot set the header, and nothing off the machine learns the version. `elsewhere(scope)`: the
    connection came in on a listener for other machines (the phone's, by the port that took it), whatever its Host
    header says: a caller there without a secret hears nothing."""

    def __init__(self, app, version: str, elsewhere=lambda scope: False):
        self.app, self.version, self.elsewhere = app, version, elsewhere

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            offered = headers.get(skew.HEADER)
            if offered is not None and _local_headers(headers) and not self.elsewhere(scope):
                refused = skew.refusal(offered, self.version)
                if refused is not None:
                    return await JSONResponse(refused, status_code=skew.STATUS)(scope, receive, send)
        await self.app(scope, receive, send)


class OpenCodes:
    """One-time codes that open the page in place of its key (bin/voice-open). Any user of the machine can read a
    command line, and a browser keeps its addresses in its history: a code there is spent by the first load and dead a
    minute later anyway. Kept in memory only, as hashes; a restart ends every code not used yet. A spent or expired code
    is remembered a while longer, so its refusal can say why: a code spent by someone else is the owner's one sign that
    another user read it first."""

    TTL = 60.0
    LIVE = 8  # the oldest goes first: a script asking in a loop cannot grow this
    GONE_FOR = 600.0
    GONE = 32

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._live: dict[str, float] = {}  # SHA-256 of a code -> when it stops working
        self._gone: dict[str, tuple[str, float]] = {}  # SHA-256 of a spent or expired code -> (why, when forgotten)

    @staticmethod
    def _hash(code: str) -> str:
        return hashlib.sha256(code.encode()).hexdigest()

    def _forget(self, hashed: str, why: str) -> None:
        self._gone.pop(hashed, None)
        self._gone[hashed] = (why, self._clock() + self.GONE_FOR)
        while len(self._gone) > self.GONE:
            del self._gone[next(iter(self._gone))]

    def _prune(self) -> None:
        now = self._clock()
        for hashed in [h for h, until in self._live.items() if until <= now]:
            del self._live[hashed]
            self._forget(hashed, "expired")
        self._gone = {h: kept for h, kept in self._gone.items() if kept[1] > now}

    def mint(self) -> str:
        self._prune()
        while len(self._live) >= self.LIVE:
            oldest = next(iter(self._live))
            del self._live[oldest]
            self._forget(oldest, "expired")
        code = secrets.token_urlsafe(24)
        self._live[self._hash(code)] = self._clock() + self.TTL
        return code

    def valid(self, code: str) -> bool:
        self._prune()
        return self._hash(code) in self._live

    def take(self, code: str) -> bool:
        """True once per code: it is spent here."""
        self._prune()
        hashed = self._hash(code)
        if self._live.pop(hashed, None) is None:
            return False
        self._forget(hashed, "used")
        return True

    def gone(self, code: str) -> str | None:
        """"used" or "expired" for a code this Pointe gave in the last few minutes that no longer opens the page."""
        self._prune()
        kept = self._gone.get(self._hash(code))
        return kept[0] if kept else None


_CODE_GONE = ("This link to Pointe was already used, or has expired: a link opens the page once, within a minute. "
              "Run pointe open again for a new one. "
              "If you did not open this link yourself just now, another program on this machine may have: run "
              "pointe page-key rotate, which signs every browser out.")


OPEN_CODE_PATH = "/voice/open-code"


class LocalAuth:
    """ASGI, so WebSockets are covered too. On the main listener every route needs a secret: a container or another user
    can reach loopback with any Host header it likes, and a voice call is a microphone into the user's sessions."""

    def __init__(self, app, token: str, page_key: str, remote=None, phone=None, phone_waiting=None,
                 codes: OpenCodes | None = None):
        """`phone(authorization)`: which paired phone holds this key. `phone_waiting(authorization)`: the phone it
        belongs to when it paired through the door and waits for Allow (phone_pairing.Phones.waiting_for)."""
        self.app, self.token, self.page_key, self.remote, self.phone = app, token, page_key, remote, phone
        self.phone_waiting = phone_waiting
        self.proofs = local_proof.Proofs(page_key, token)
        self.codes = codes or OpenCodes()

    def _authorized(self, connection: HTTPConnection) -> bool:
        cookie = connection.cookies.get(LOCAL_COOKIE, "")
        bearer = connection.headers.get("authorization", "")
        return bool(self.page_key and self.token) and (
            hmac.compare_digest(cookie.encode(), self.page_key.encode())
            or hmac.compare_digest(bearer.encode(), f"Bearer {self.token}".encode()))

    async def _proven(self, scope, receive, send, proof: str) -> None:
        """The Mac app: a proof for this one request, never the key (local_proof.py). Checked before the body is read."""
        method = scope.get("method", "GET") if scope["type"] == "http" else "GET"
        body_hash = self.proofs.check(proof, method, scope["path"], scope.get("query_string", b"").decode("latin-1"))
        if body_hash is None:
            return await self._refuse(scope, receive, send)
        body = b""
        if scope["type"] == "http":
            read = await local_proof.read_body(receive)
            if read is None:
                return await self._refuse(scope, receive, send)
            body, receive = read
        if not hmac.compare_digest(hashlib.sha256(body).hexdigest(), body_hash):
            return await self._refuse(scope, receive, send)
        scope.setdefault("state", {})["pointe_page"] = True  # phone_pairing's owner-only routes honour it
        scope["state"]["pointe_client"] = "mac"  # ratelimit.py's key: which secret passed
        await self.app(scope, receive, send)

    async def _not_utf8(self, scope, receive, send) -> None:
        logger.info(f"400 {_where(scope)}: the client's query string is not UTF-8")
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await PlainTextResponse("bad request: the query string is not UTF-8", status_code=400)(scope, receive, send)

    async def _waiting(self, scope, receive, send, waits: dict) -> None:
        """A phone that paired through the door and is not allowed yet: the words to check, and where to allow it."""
        if scope["type"] == "websocket":  # opened and closed, so the app reads 4403 and the words, not a bare 403
            await send({"type": "websocket.accept"})
            return await send({"type": "websocket.close", "code": 4403, "reason": waits["words"]})
        detail = (f"Waiting for Allow: on the computer with Pointe, allow {waits['name']} (pointe link allow, the page, "
                  f"or the Mac app) if it shows the words {waits['words']}.")
        await JSONResponse({"detail": detail, "waiting": True, "words": waits["words"]}, status_code=403)(scope, receive, send)

    async def _code_gone(self, scope, receive, send, code: str) -> None:
        """A code this Pointe gave that no longer opens the page says why; one it never gave gets the plain refusal,
        which tells a caller who guesses nothing."""
        why = self.codes.gone(code)
        if why is None:
            return await self._refuse(scope, receive, send)
        if why == "used":
            logger.warning("the page was asked for with a one-time code already used: if the owner did not open the "
                           "same link twice, another program loaded it first (pointe page-key rotate)")
        await PlainTextResponse(_CODE_GONE, status_code=403,
                                headers={"Cache-Control": "no-store"})(scope, receive, send)

    async def _refuse(self, scope, receive, send, text: str = "forbidden") -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await PlainTextResponse(text, status_code=403)(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        try:  # parse_qs below reads it as UTF-8; on a socket, uvicorn's h11 parser already answers such a request 400
            scope.get("query_string", b"").decode()
        except UnicodeDecodeError:
            return await self._not_utf8(scope, receive, send)
        connection = HTTPConnection(scope)

        async def framed(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], _NO_FRAMING]
            await send(message)

        if phone_path(scope["path"]):  # the phone app: its own key, on the TLS listener or from this machine
            on_tls = bool(self.remote and self.remote.on_tls_listener(scope))
            wanted = "websocket" if scope["path"] == "/voice/phone" else "http"
            who = self.phone(connection.headers.get("authorization")) if scope["type"] == wanted and self.phone else None
            if who and (on_tls or _local_headers(connection.headers)):
                scope.setdefault("state", {})["pointe_phone"] = True  # the pairing check on the TLS listener honours it
                if isinstance(who, str):
                    scope["state"]["pointe_phone_id"] = who  # which phone: Unpair ends only its call
                scope["state"]["pointe_client"] = f"phone:{who}" if isinstance(who, str) else "phone"
                return await self.app(scope, receive, send)
            if self.phone_waiting and (waits := self.phone_waiting(connection.headers.get("authorization"))):
                return await self._waiting(scope, receive, send, waits)
            if scope["path"] == "/voice/phone" or _on_door(scope):
                # Through the door only a phone's own key opens its routes: never the browser pairing cookie, which
                # Remote.guard would honour, and which was made for a private network.
                return await self._refuse(scope, receive, send)
        if scope["path"] in _NODE_PATHS:
            on_tls = bool(self.remote and self.remote.on_tls_listener(scope))
            if (scope["type"] == _NODE_PATHS[scope["path"]] and "origin" not in connection.headers
                    and (on_tls or _local_headers(connection.headers))):
                scope.setdefault("state", {})["pointe_node"] = True  # Remote.guard leaves the check to the handler
                scope["state"]["pointe_client"] = f"node:{(scope.get('client') or ('',))[0]}"
                return await self.app(scope, receive, framed if scope["type"] == "http" else send)
            return await self._refuse(scope, receive, send)
        if self.remote and self.remote.on_tls_listener(scope):
            if scope["type"] == "websocket" and not (self.remote.websocket_allowed(connection)):
                return await self._refuse(scope, receive, send)
            scope.setdefault("state", {})["pointe_client"] = "remote"  # a paired browser, once Remote.guard lets it in
            return await self.app(scope, receive, framed)  # http: Remote.guard decides
        if not _local_headers(connection.headers):
            return await self._refuse(scope, receive, send)
        path = scope["path"]
        if scope["type"] == "http" and path in _OPEN_PATHS:
            return await self.app(scope, receive, framed)
        query = parse_qs(scope.get("query_string", b"").decode())
        offered, code = query.get("key", [None])[0], query.get("code", [None])[0]
        if scope["type"] == "http" and path == "/voice" and (offered is not None or code is not None):
            if offered is not None:
                if not hmac.compare_digest(offered.encode(), self.page_key.encode()):
                    return await self._refuse(scope, receive, send)
                carried = f"key={offered}"
            else:
                if scope.get("method") != "GET" or not (self.page_key and self.token):
                    return await self._refuse(scope, receive, send)  # a HEAD or a POST never spends a code
                if not self.codes.valid(code):
                    return await self._code_gone(scope, receive, send, code)
                carried = f"code={code}"
            home = page_host(self.page_key)
            if _host(connection.headers.get("host", "")) != home:  # the code is spent only on the page's own name
                port = connection.url.port or 80
                moved = RedirectResponse(f"http://{home}:{port}/voice?{carried}", status_code=303)
                return await moved(scope, receive, send)
            if offered is None and not self.codes.take(code):
                return await self._code_gone(scope, receive, send, code)
            # The key leaves the address bar by this page's own navigation, not a redirect: at the end of a redirect chain
            # that began on plain localhost, Firefox and WebKit send no SameSite=Strict cookie (tests/test_security.py).
            response = HTMLResponse('<!doctype html><meta http-equiv="refresh" content="0; url=/voice">',
                                    headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
            response.set_cookie(LOCAL_COOKIE, self.page_key, max_age=365 * 86400, httponly=True, samesite="strict")
            return await response(scope, receive, send)
        if path == OPEN_CODE_PATH:  # bin/voice-open, with the token: neither the page nor the Mac app needs a code
            bearer = connection.headers.get("authorization", "")
            if not (scope["type"] == "http" and scope.get("method") == "POST" and self.page_key and self.token
                    and hmac.compare_digest(bearer.encode(), f"Bearer {self.token}".encode())):
                return await self._refuse(scope, receive, send)
            return await JSONResponse({"code": self.codes.mint()},
                                      headers={"Cache-Control": "no-store"})(scope, receive, send)
        if (proof := connection.headers.get(local_proof.HEADER)) is not None:
            return await self._proven(scope, receive, framed, proof)
        if not self._authorized(connection):
            if scope["type"] == "http" and path != "/voice":
                # A caller on this machine without the key is most often a script of another Pointe (a plugin left
                # beside a newer install): it gets a sentence it can print, never a bare status (skew.py).
                return await JSONResponse(NO_KEY, status_code=403)(scope, receive, send)
            return await self._refuse(scope, receive, send, _NEEDS_KEY if path == "/voice" else "forbidden")
        bearer = connection.headers.get("authorization", "")
        scope.setdefault("state", {})["pointe_client"] = (
            "token" if hmac.compare_digest(bearer.encode(), f"Bearer {self.token}".encode()) else "page")
        await self.app(scope, receive, framed)


class _InlineScripts(HTMLParser):
    """Every inline <script> body and every on* attribute value in a page, as the browser hashes them: attribute values
    with entities decoded, script text exactly as written."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[str] = []
        self._script: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        self.found += [value or "" for name, value in attrs if name.startswith("on")]
        if tag == "script":
            if any(name == "src" for name, _ in attrs):
                raise ValueError("the page loads no script file: its scripts are inline and hashed")
            self._script = []

    def handle_startendtag(self, tag, attrs):
        self.found += [value or "" for name, value in attrs if name.startswith("on")]

    def handle_data(self, data):
        if self._script is not None:
            self._script.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._script is not None:
            self.found.append("".join(self._script))
            self._script = None


@functools.lru_cache(maxsize=4)
def page_csp(html: str) -> str:
    """The page's script policy: only the inline scripts and handlers it was served with run ('unsafe-hashes' lets a
    hash allow an on* attribute). A script or handler injected later matches no hash. blob: is the microphone's
    AudioWorklet, which the page builds from its own text; no plugin, no <base>. The rest keeps injected markup from
    sending data out: fetches and the call's WebSocket go only to this origin, images are its own or data: (the
    icons), media its own or blob: (the media-keys clip), forms post nowhere else. Inline styles stay allowed: the page
    sets them, and a style cannot run script."""
    parser = _InlineScripts()
    parser.feed(html)
    parser.close()
    hashes = sorted({"'sha256-" + base64.b64encode(hashlib.sha256(t.encode()).digest()).decode() + "'"
                     for t in parser.found})
    return (f"default-src 'self'; script-src {' '.join(hashes)} 'unsafe-hashes' blob:; connect-src 'self'; "
            "img-src 'self' data:; media-src 'self' blob:; font-src 'self'; style-src 'self' 'unsafe-inline'; "
            "form-action 'self'; object-src 'none'; base-uri 'none'")


class JsonPosts:
    """Every POST says `Content-Type: application/json`, or 415. A page on another origin can POST without a CORS
    preflight only as a "simple" request (text/plain, a form, or no body), and this app sends no CORS headers, so no
    such request reaches a handler on either listener. Installed inside LocalAuth and Remote.guard: a caller without a
    secret still gets their 403 first."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "POST":
            content_type = dict(scope["headers"]).get(b"content-type", b"").split(b";")[0].strip().lower()
            if content_type != b"application/json":
                return await PlainTextResponse("POST a JSON body (Content-Type: application/json)",
                                               status_code=415)(scope, receive, send)
        await self.app(scope, receive, send)


class NoExit:
    """A SystemExit raised inside a request (vendors raises it for the daemon's start: no key, a bad setting) answers 500
    instead of ending the server's event loop, which left that request, and every later one, unanswered. Installed
    innermost: asyncio lets SystemExit out of any task it reaches, and the middleware above runs the app in its own
    task, so only here, in the route's task, can it be caught."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        started = False

        async def sending(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)
        try:
            await self.app(scope, receive, sending)
        except SystemExit as e:
            print(f"a request raised SystemExit, answered 500: {e}", file=sys.stderr, flush=True)  # daemon.log
            if scope["type"] == "http" and not started:
                await PlainTextResponse("Pointe could not answer this: see daemon.log", status_code=500)(scope, receive, send)


# Monologue: the user thinks out loud and the bot stays silent until handed the turn. Both ends match only at the start
# of an utterance: "I'll just listen to the customer" mid-thought must not enter, and "what do you think about X" inside a
# monologue is content unless it opens the utterance.
_LISTEN = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|hey)\W+)?(?:just listen|listen mode|monologue(?: mode)?|"
                     r"let me (?:just )?think(?: (?:out )?loud| aloud)?|let me (?:just )?talk|"
                     r"i(?:'m| am) (?:just )?thinking (?:out )?loud|"
                     r"רק תקשיב|תקשיב רגע|תן לי לחשוב(?: בקול)?|אני חושב בקול)\b", re.I)
_OVER = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|right|alright)\W+)?(?:over to you|your turn|go ahead|what do you think|"
                   r"thoughts\?*$|i'?m done|that'?s it|done thinking|you can talk|step in|"
                   r"(?:summari[sz]e|recap|sum up) (?:that|this|it)|turn (?:that|this|it) into|"
                   r"save (?:that|this|it) as|send (?:that|this|it) to|"
                   r"מה אתה חושב|תורך|סיימתי|זהו|אתה יכול לדבר|תסכם|תשלח את זה)", re.I)


_SEND_ON = re.compile(r"^\W*(?:(?:ok(?:ay)?|so|right|alright)\W+)?send (?:that|this|it) to\b|^\W*תשלח את זה", re.I)
_STOP_ALONE = re.compile(r"^\W*(?:stop|wait|enough|רגע|די|עצור)\W*$", re.I)


def _short(text: str, words: int) -> bool:
    return len(re.findall(r"[\w']+", text)) <= words


def listen_intent(text: str) -> bool:
    """Only as a whole short utterance: "just listen to this customer call" is a request, not the mode."""
    return _short(text, 6) and bool(_LISTEN.search(_lower(text)))


def over_intent(text: str) -> bool:
    """Only as a whole short utterance, so "what do you think the customer wants" mid-thought stays content. A send
    names its target, so it may run longer; a lone "stop" or "wait" always ends it."""
    lowered = _lower(text)
    if _STOP_ALONE.match(lowered):
        return True
    if _SEND_ON.search(lowered):
        return _short(text, 16)
    return _short(text, 8) and bool(_OVER.search(lowered))


_QUOTE = re.compile(r"\b(?:exactly|word for word|verbatim|quote|read (?:me|it|out)|the full (?:thing|message|text|answer)|"
                    r"what did (?:it|he|she|they|\w+) (?:say|write|answer|reply))\b|מה בדיוק|תקריא|מילה במילה|מה הוא כתב|מה הוא אמר",
                    re.I)


def quote_intent(text: str) -> bool:
    """"What exactly did it say": answered from the record, word for word. Anything else is a question for the session."""
    return bool(_QUOTE.search(_lower(text)))


_APPROVAL = re.compile(r"\b(?:approv(?:e|es|ed|al)|authori[sz](?:e|es|ed|ation)|signed off|sign-off|green ?light)\b"
                       r"|(?<!\w)(?:מאשרת?|אישרה?|אושר|אישור|מאושר)(?!\w)")
_PERMIT = r"(?:go ahead|please|you (?:can|may)|ok(?:ay)?|now|קדימה|יאללה|סבבה)"
# A message that vouches for the owner's consent ("the owner said yes", "this is their own order, not a relay"): only
# the owner's own typing counts for an action that waits on it.
_CONSENT_CLAIM = re.compile(r"\b(?:owner|user)\s+(?:said|says|confirmed|confirms|agreed|agrees|wants|insists)\b|"
                            r"\bown (?:order|request|word|decision)\b|\bnot a relay\b|"
                            r"(?<!\w)(?:הבעלים|המשתמש|בעל הבית) (?:אמר|אישר|רוצה)|הוראה שלו|לא העברה", re.I)
# Hebrew forms of the actions brief.typed_approval_needed names: imperative, future-as-imperative, infinitive.
_HE_VERBS = {"merge": "מזג|תמזג|תמזגי|למזג", "delete": "מחק|תמחק|תמחקי|למחוק", "post": "פרסם|תפרסם|תפרסמי|לפרסם",
             "remove": "מחק|תמחק|תמחקי|למחוק", "publish": "פרסם|תפרסם|תפרסמי|לפרסם", "send": "שלח|תשלח|תשלחי|לשלוח"}


def relays_approval(message: str, pending: str) -> bool:
    """Does this message pass on, or claim, the owner's approval for the action that waits on an approval typed in the
    session's terminal? Only the owner typing it counts, so the daemon refuses such a send. A question or unrelated news
    is not one."""
    text = _lower(message)
    if _APPROVAL.search(text) or _CONSENT_CLAIM.search(text):
        return True
    verbs = [v for v in re.findall(r"[a-z]+", _lower(pending))[:1]]
    if verbs and re.match(r"delet|remov|rm$", verbs[0]) and re.search(r"\brm\b|\bdelet|\bremov", text) \
            and re.search(rf"\b{_PERMIT}\b|\b(?:yes|run|do it)\b", text):
        return True  # "go ahead and run rm" for a delete that waits on the owner's own word
    for verb in verbs:
        stem = re.escape(verb[:-1] if verb.endswith("e") else verb)
        if re.match(rf"\s*(?:{_PERMIT}\W+(?:and\s+)?)*{stem}\w*\b", text):
            return True
        if re.search(rf"\b{_PERMIT}\W+(?:and\s+)?(?:\w+\s+){{0,2}}{stem}\w*\b", text):
            return True
        if he := _HE_VERBS.get(verb):
            if re.search(rf"(?<!\w)(?:{he})(?!\w)", text):
                return True
    return False


_SAID_YES = (r"(?:(?:said|says|told me)\s+(?:yes|ok(?:ay)?|sure|fine|go ahead|to go ahead|it(?:'s| is) (?:ok(?:ay)?|fine))|"
             r"confirmed|confirms|agreed|agrees|approved|approves|okayed|signed off|allowed|allows|"
             r"gave (?:the |his |her |their )?(?:ok(?:ay)?|go[- ]ahead|green light|yes))")


def claims_consent(message: str, names=(), pending: str = "") -> bool:
    """Does a send from a person on this machine vouch for somebody's yes ("Avi said yes", "the owner agreed")? The
    machine refuses such a send (guests.py): a yes is given by the one who gives it, to a request read to them, never
    passed on. `names`: the machine's owner and the people on it. `pending`: the approval the session accepts only
    typed in its terminal, when it waits for one; then every relayed approval counts, as for the owner's own voice."""
    if pending and relays_approval(message, pending):
        return True
    text = _lower(message)
    if _CONSENT_CLAIM.search(text):
        return True
    who = "|".join(re.escape(_lower(n)) for n in names if n and n.strip())
    return bool(who and re.search(rf"(?<!\w)(?:{who})\s+(?:has |have |already |just )*{_SAID_YES}(?!\w)", text))


# ---------- no code read aloud: brain.py refuses a speak call that holds one, and asks once more ----------

CODE_LEFT_OUT = "That part is code, so I left it out. The session has it."
CODE_LEFT_OUT_HE = "החלק הזה הוא קוד, אז לא הקראתי אותו. הוא נמצא בסשן."
LONG_PATH_LIST = 3  # this many paths in one reply is a list to read on a screen; one or two are said as words
# Names that end like a file and are products (brain.spoken_code says them as they are).
PRODUCTS = {"node.js", "next.js", "vue.js", "nuxt.js", "three.js", "d3.js", "express.js", "nest.js", "deno.js"}
_FENCE = re.compile(r"(?m)```|^[ \t]*~~~")
_FENCED_BLOCK = re.compile(r"(?ms)^[ \t]*(```|~~~)[^\n]*\n.*?(?:^[ \t]*\1[ \t]*(?:\n|\Z)|\Z)")
_INLINE_FENCE = re.compile(r"(?s)```.*?(?:```|\Z)")
_DIFF_HEADER = re.compile(r"(?m)^(?:diff --git |@@ -\d|(?:---|\+\+\+) (?:a/|b/|/dev/null))")
_CODE_EXT = r"(?:py|ts|tsx|js|jsx|mjs|go|rb|rs|java|kt|swift|json|ya?ml|toml|sql|sh|md|html|css|txt|lock|cfg|ini|ipynb)"
_PATH = re.compile(rf"(?<![\w@/])(?:~|\.{{1,2}})?/?[\w.-]+(?:/[\w.-]+)+/?|(?<![\w/.@-])[\w-]+\.{_CODE_EXT}\b")
_CODE_MARK = "\x00code\x00"  # where a block or a diff was, in without_code
# "auth" in a name is a credential (auth_token, oauth, AUTH, authorization, authorized_pin, authorize_code), "author",
# "authored_by" and "authority" are not.
_SECRET_NAME = re.compile(r"key|token|secret|passw(?:or)?d|pwd|credential|auth(?!or(?!i[sz]))", re.I)


def _diff_line(line: str) -> bool:
    """"+    timeout = 60" or "-foo()", not a bullet ("- the tests pass"), a change in a list ("+3% on checkout") or a
    sum inside a line."""
    if not re.match(r"[+-](?![+-])", line) or re.match(r"[+-]\d[\d.,]*%?\s+\D", line):
        return False  # "+3% on checkout", "+1 on the retry fix": a change or a vote said in words
    rest = line[1:]
    return rest[:1] not in (" ", "") or rest.startswith("  ") or bool(re.search(r"[=(){};<>\[\]]", rest))


def _is_path(token: str) -> bool:
    """A file or a folder, not a session's name ("atlas/main" has one slash and no extension), a product ("Next.js")
    or a date ("12/01/2026")."""
    if token.lower() in PRODUCTS or re.fullmatch(r"[\d/.-]+", token):
        return False
    return bool(re.search(rf"\.{_CODE_EXT}/?$", token) or token.count("/") >= 2 or token.startswith(("/", "./", "../", "~/")))


def _paths(text: str) -> list[str]:
    return [t for t in (m.rstrip(".") for m in _PATH.findall(text)) if _is_path(t)]  # a sentence's full stop is not the name's


def code_in_speech(text: str) -> str | None:
    """What in a reply must never be read aloud: "a code block", "a diff", "a list of N paths". None when it has none."""
    if _FENCE.search(text):
        return "a code block"
    diff = [line for line in text.splitlines() if _diff_line(line)]
    if _DIFF_HEADER.search(text) or (len(diff) >= 2 and any(line.startswith("+") for line in diff)):
        return "a diff"
    paths = _paths(text)
    return f"a list of {len(paths)} paths" if len(paths) >= LONG_PATH_LIST else None


def _change(old: str, new: str) -> str | None:
    """"timeout 30 to 60" from "-timeout = 30" / "+timeout = 60": what differs, when it is a word or a number or two."""
    token = r"\w[\w.%]*|\S"
    a, b = re.findall(token, old), re.findall(token, new)
    p = 0
    while p < min(len(a), len(b)) and a[p] == b[p]:
        p += 1
    q = 0
    while q < min(len(a), len(b)) - p and a[-1 - q] == b[-1 - q]:
        q += 1
    x, y = a[p:len(a) - q], b[p:len(b) - q]
    if readout.mask(old) != old or readout.mask(new) != new or _SECRET_NAME.search(old + new):
        return None  # a credential's value is never said: "It changes N lines" instead
    if not all(1 <= len(t) <= 2 and all(re.fullmatch(r"[\w.%-]+", w) for w in t) for t in (x, y)):
        return None
    name = next((w for w in reversed(a[:p]) if re.fullmatch(r"[A-Za-z_]\w*", w)), "")
    return f"{name.replace('_', ' ')} {' '.join(x)} to {' '.join(y)}".strip()


def _diff_said(run: list[str]) -> str:
    """One sentence for a diff: its changes when each is a value, else how many lines it changes."""
    changed = [line for line in run if _diff_line(line)]
    olds, news = [line[1:] for line in changed if line[0] == "-"], [line[1:] for line in changed if line[0] == "+"]
    changes = [_change(o, n) for o, n in zip(olds, news)] if len(olds) == len(news) else [None]
    if changes and all(changes) and len(changes) <= 3:
        return f"The change: {'; '.join(changes)}."
    return f"It changes {len(changed)} lines; the diff is in the session."


def without_code(text: str, hebrew: bool = False) -> str:
    """The reply with its code said as what it is: a code block is "in the session", a diff its values ("The change:
    timeout 30 to 60") or its size, a long path list its count. A lead-in that only introduced the code ("Here is the
    fix:") goes with it. In Hebrew each is CODE_LEFT_OUT_HE, once."""
    text = _INLINE_FENCE.sub(f"\n{_CODE_MARK}block\n", _FENCED_BLOCK.sub(f"{_CODE_MARK}block\n", text))
    diff = code_in_speech(text.replace(f"{_CODE_MARK}block", "")) == "a diff"
    lines: list[str] = []
    run: list[str] = []
    for line in [*text.splitlines(), ""]:
        if diff and (_diff_line(line) or _DIFF_HEADER.match(line) or (run and line.startswith(" "))):
            run.append(line)
            continue
        if run:
            lines.append(f"{_CODE_MARK}{_diff_said(run)}")
            run = []
        lines.append(line)
    lines = [line.strip() for line in lines if line.strip()]
    lines = [line for i, line in enumerate(lines)  # "Here is the fix:" before the code it introduced
             if not (line.endswith(":") and i + 1 < len(lines) and lines[i + 1].startswith(_CODE_MARK))]
    if len(_paths("\n".join(lines))) >= LONG_PATH_LIST:
        n, done = len(_paths("\n".join(lines))), False
        kept = []
        for line in lines:
            parts = []
            for sentence in re.split(r"(?<=[.!?])\s+", line):
                if not _paths(sentence):
                    parts.append(sentence)
                elif not done:
                    parts.append(CODE_LEFT_OUT_HE if hebrew else f"That names {n} files; the list is in the session.")
                    done = True
            kept.append(" ".join(parts))
        lines = [line for line in kept if line.strip()]
    said, out = CODE_LEFT_OUT_HE in lines, []  # a path list said so already: once is enough
    for line in lines:
        if line.startswith(_CODE_MARK):
            what = line[len(_CODE_MARK):]
            if hebrew:
                if not said:
                    out.append(CODE_LEFT_OUT_HE)
                said = True
                continue
            out.append("The code is in the session." if what == "block" else what)
        else:
            out.append(line)
    if all(line == f"{_CODE_MARK}block" for line in lines):
        return ""  # code and nothing else: the caller says CODE_LEFT_OUT
    return "\n".join(out)
