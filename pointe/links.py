"""Links in what Pointe says and shows: never read out, always tappable.

A web address read aloud is a minute of "h t t p s colon slash slash" and a hash said digit by digit. The voice says a
short name for it instead (`spoken`): the link's own markdown text, else the page's title when a session already gave
it one (`learn`, nothing is fetched), else "a link on <host>"; links side by side are counted ("two links on <host>").
The screens show the same text with each link tappable, shortened when long (`parts`, `shown`).

The page (ui.html `linkParts`) and the apps (PointeUI Links.swift) find links by these same rules, and the fixture
tests/fixtures/links.json holds all three to them:

- Only http and https are links, in any case; anything else stays text. An address is ASCII: a character outside it
  ends the link, so every surface counts its length the same. One that a letter, mark, digit or hidden character of
  another script follows directly ("exаmple.com" with a Cyrillic "а" after its scheme) is no link at all.
- A sentence's punctuation after an address, and a closing bracket it did not open, are not part of it.
- A markdown link's text is its name, unless it reads as another site's domain (the text "good.example" on an address
  at "evil.example"): then the address is shown and the host said.
- Shown without its own text, an address loses its scheme, a "www.", any "user@" before the host (it can pass for
  another host) and a trailing slash, and is cut to SHOWN_MAX characters.

Every scan is linear: a reply is checked on every line said and every screen drawn.
"""

import re
import unicodedata
from collections import OrderedDict

SHOWN_MAX = 40  # a link without its own text is shown as its address, cut to this many characters
TITLE_MAX = 80  # a longer text is no name to say: the host is said instead
TITLES_KEPT = 200
LEARN_MAX = 20_000  # characters of a session's message read for names

# What a web address may hold (RFC 3986's characters), ASCII only.
_URL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~:/?#[]@!$&'()*+,;=%")
_TRAILING = ".,;:!?'\"*_"  # a sentence's punctuation after an address, or markdown's emphasis around it
_LABEL_SPACE = " \t\r\n\f\v"  # what is trimmed from a markdown link's text, on every surface
_DOMAIN = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z][a-z0-9-]+")  # "good.example", not "v1.2"
_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
_NUMBERS_HE = ["", "", "שני", "שלושה", "ארבעה", "חמישה", "שישה", "שבעה", "שמונה", "תשעה", "עשרה"]
# Only spaces, commas, a bullet or an "and" between two links: they are one list, said once.
_BETWEEN = re.compile(r"(?:[\s,;&*•-]|\band\b|\bor\b|ו)*", re.I)
# What is left that a voice would still spell out: an address no screen links (another script, ftp, no scheme).
_LEFTOVER = re.compile(r"(?i)(?<![\w@/.])(?:(?:https?|ftps?)://|www\.)\S+")

TITLES: "OrderedDict[str, str]" = OrderedDict()  # address -> the name a session gave it, newest last


def _alnum(c: str) -> bool:
    return c.isascii() and c.isalnum()


def _foreign(c: str) -> bool:
    """A character outside ASCII that would carry an address on (a letter, a mark, a digit, a hidden character)."""
    return not c.isascii() and (unicodedata.category(c)[0] in "LMN" or unicodedata.category(c) == "Cf")


def _scheme_at(text: str, i: int) -> int:
    """The length of "http://" or "https://" at i, any case; 0 when neither starts there."""
    for scheme in ("https://", "http://"):
        if text[i:i + len(scheme)].lower() == scheme:
            return len(scheme)
    return 0


def _trimmed(url: str) -> str:
    """The address without what follows it in a sentence: a full stop, a closing bracket it did not open."""
    opens, closes = url.count("("), url.count(")")
    squares, unsquares = url.count("["), url.count("]")
    end = len(url)
    while end:
        last = url[end - 1]
        if last in _TRAILING:
            pass
        elif last == ")" and closes > opens:
            closes -= 1
        elif last == "]" and unsquares > squares:
            unsquares -= 1
        else:
            break
        end -= 1
    return url[:end]


def _valid(url: str) -> bool:
    n = _scheme_at(url, 0)
    return n > 0 and len(url) > n and _alnum(url[n])


def _scan(text: str, i: int) -> int:
    while i < len(text) and text[i] in _URL_CHARS:
        i += 1
    return i


def _markdown_end(text: str, i: int) -> int:
    """Where a markdown link's address ends: at its ")" (brackets inside it balanced), or -1. "[" and "]" end it."""
    depth = 0
    while i < len(text) and text[i] in _URL_CHARS and text[i] not in "[]":
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            if not depth:
                return i
            depth -= 1
        i += 1
    return -1


def _label(text: str, url: str) -> str | None:
    """A markdown link's text as its name: not when it is empty, an address, or another site's domain."""
    label = text.strip(_LABEL_SPACE)
    if not label or _scheme_at(label, 0):
        return None
    domain = label.lower().split("/", 1)[0]
    domain = domain[4:] if domain.startswith("www.") else domain
    if _DOMAIN.fullmatch(domain):
        h = host(url)
        if h != domain and not h.endswith("." + domain):
            return None
    return label


def parts(text: str) -> list[tuple]:
    """The text as ("text", words) and ("link", address, its own text or None, as written) pieces, in order."""
    out: list[tuple] = []
    plain, i, n = [], 0, len(text)

    def flush():
        if plain:
            out.append(("text", "".join(plain)))
            plain.clear()

    while i < n:
        c = text[i]
        if c == "[":
            close = i + 1
            while close < n and text[close] not in "[]\n":
                close += 1
            if close + 1 < n and text[close] == "]" and text[close + 1] == "(":
                end = _markdown_end(text, close + 2)
                url = text[close + 2:end] if end >= 0 else ""
                if end >= 0 and _valid(url):
                    flush()
                    out.append(("link", url, _label(text[i + 1:close], url), text[i:end + 1]))
                    i = end + 1
                    continue
        if _scheme_at(text, i) and (i == 0 or not _alnum(text[i - 1])):
            end = _scan(text, i)
            url = _trimmed(text[i:end])
            if _valid(url) and not (end < n and _foreign(text[end])):
                flush()
                out.append(("link", url, None, url))
                i += len(url)
            else:
                plain.append(text[i:end])  # no link starts inside it either: each character is looked at once
                i = end
            continue
        plain.append(c)
        i += 1
    flush()
    return out


def host(url: str) -> str:
    rest = url[_scheme_at(url, 0):]
    for stop in "/?#":
        rest = rest.split(stop, 1)[0]
    rest = rest.rsplit("@", 1)[-1].split(":", 1)[0].lower()
    return rest[4:] if rest.startswith("www.") else rest


def shown(url: str, label: str | None = None) -> str:
    """What a screen shows for a link: its own text, else its address without the scheme, cut when long."""
    if label:
        return label
    s = url[_scheme_at(url, 0):]
    authority = re.split(r"[/?#]", s, maxsplit=1)[0]
    if "@" in authority:
        s = s[authority.rindex("@") + 1:]
    if s[:4].lower() == "www.":
        s = s[4:]
    s = s.rstrip("/") or url
    return s if len(s) <= SHOWN_MAX else s[:SHOWN_MAX - 1] + "…"


def learn(text: str) -> None:
    """The names a session gave its links ("[Release notes](https://…)"), kept so the voice can say them later when
    the same address comes back bare. Nothing is fetched."""
    if not text or "](" not in text:
        return
    for p in parts(text[:LEARN_MAX]):
        if p[0] == "link" and p[2] and len(p[2]) <= TITLE_MAX:
            TITLES.pop(p[1], None)
            TITLES[p[1]] = p[2]
            while len(TITLES) > TITLES_KEPT:
                TITLES.popitem(last=False)


def _links_said(hosts: list[str], he: bool) -> str:
    one = len(set(hosts)) == 1 and hosts[0]
    if len(hosts) == 1:
        return (f"קישור ב-{one}" if one else "קישור") if he else (f"a link on {one}" if one else "a link")
    n = len(hosts)
    if he:
        many = f"{_NUMBERS_HE[n] if n < len(_NUMBERS_HE) else n} קישורים"
        return f"{many} ב-{one}" if one else many
    many = f"{_NUMBERS[n] if n < len(_NUMBERS) else n} links"
    return f"{many} on {one}" if one else many


def _leftover(text: str, he: bool) -> str:
    def said(m):
        whole = m.group(0)
        address = _trimmed(whole)
        return ("קישור" if he else "a link") + whole[len(address):]
    return _LEFTOVER.sub(said, text)


def spoken(text: str, titles: dict | None = None) -> str:
    """The text as the voice says it: each link by its name, never its address."""
    if not text or ("://" not in text and "www." not in text.lower()):
        return text
    titles = TITLES if titles is None else titles
    he = bool(re.search(r"[֐-׿]", text))
    pieces = parts(text)
    out: list[str] = []
    run: list[str] = []  # hosts of the nameless links side by side

    def end_run():
        if run:
            out.append(_links_said(run, he))
            run.clear()

    for k, p in enumerate(pieces):
        if p[0] == "text":
            words = p[1]
            if k and pieces[k - 1][0] == "link" and words[:1] and not words[0].isascii() and not words[0].isspace():
                words = re.sub(r"^\S*", "", words)  # what hangs on an address in another script is part of it
            between = run and _BETWEEN.fullmatch(words) and k + 1 < len(pieces) and pieces[k + 1][0] == "link" \
                and not _name(pieces[k + 1], titles)
            if not between:
                end_run()
                out.append(_leftover(words, he))
            continue
        name = _name(p, titles)
        if name:
            end_run()
            out.append(name)
        else:
            run.append(host(p[1]))
    end_run()
    return "".join(out)


def _name(link: tuple, titles: dict) -> str | None:
    name = link[2] or titles.get(link[1])
    return name if name and len(name) <= TITLE_MAX else None


def shielded(text: str, change) -> str:
    """`change` applied to the text around its addresses, each address kept as written: a reply's markdown and file
    names are made speakable without breaking a link the screen will show."""
    if not text or "://" not in text:
        return change(text)
    text = text.replace("\x00", "")  # the marks below are the only NULs in what `change` is given
    kept: list[str] = []

    def keep(m):
        kept.append(m)
        return f"\x00{len(kept) - 1}\x00"

    def piece(p):
        if p[0] == "text":
            return p[1]
        if p[3] == p[1]:
            return keep(p[1])
        return p[3][:-len(p[1]) - 1] + keep(p[1]) + ")"  # a markdown link's text is words like the rest

    marked = "".join(piece(p) for p in parts(text))
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], change(marked))
