"""Links in what Pointe says and shows: never read out, always tappable.

A web address read aloud is a minute of "h t t p s colon slash slash" and a hash said digit by digit. The voice says a
short name for it instead (`spoken`): the link's own markdown text, else the page's title when a session already gave
it one (`learn`, nothing is fetched), else "a link on <host>"; links side by side are counted ("two links on <host>").
The screens show the same text with each link tappable, shortened when long (`parts`, `shown`).

The page (ui.html `linkParts`) and the apps (PointeKit Links.swift) find links by these same rules, and the fixture
tests/fixtures/links.json holds all three to them. Only http and https are links; anything else stays text. A web
address is ASCII here: a character outside it ends the link, so every surface counts its length the same.
"""

import re
from collections import OrderedDict

SHOWN_MAX = 40  # a link without its own text is shown as its address, cut to this many characters
TITLE_MAX = 80  # a longer text is no name to say: the host is said instead
TITLES_KEPT = 200

# What a web address may hold (RFC 3986's characters), ASCII only.
_URL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~:/?#[]@!$&'()*+,;=%")
_TRAILING = ".,;:!?'\"*_"  # a sentence's punctuation after an address, or markdown's emphasis around it
_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
# Only spaces, commas, a bullet or an "and" between two links: they are one list, said once.
_BETWEEN = re.compile(r"(?:[\s,;&*•-]|\band\b|\bor\b)*", re.I)

TITLES: "OrderedDict[str, str]" = OrderedDict()  # address -> the name a session gave it, newest last


def _alnum(c: str) -> bool:
    return c.isascii() and c.isalnum()


def _scheme_at(text: str, i: int) -> int:
    """The length of "http://" or "https://" at i, any case; 0 when neither starts there."""
    for scheme in ("https://", "http://"):
        if text[i:i + len(scheme)].lower() == scheme:
            return len(scheme)
    return 0


def _trimmed(url: str) -> str:
    """The address without what follows it in a sentence: a full stop, a closing bracket it did not open."""
    while url:
        last = url[-1]
        if last in _TRAILING or (last == ")" and url.count(")") > url.count("(")) or (last == "]" and url.count("]") > url.count("[")):
            url = url[:-1]
        else:
            break
    return url


def _valid(url: str) -> bool:
    n = _scheme_at(url, 0)
    return n > 0 and len(url) > n and _alnum(url[n])


def _scan(text: str, i: int, stop: str = "") -> int:
    while i < len(text) and text[i] in _URL_CHARS and text[i] not in stop:
        i += 1
    return i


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
            if close < n and text[close] == "]" and close + 1 < n and text[close + 1] == "(":
                start = close + 2
                end = _scan(text, start, "()")
                url = text[start:end]
                if end < n and text[end] == ")" and _valid(url):
                    label = text[i + 1:close].strip()
                    flush()
                    out.append(("link", url, label if label and not _scheme_at(label, 0) else None, text[i:end + 1]))
                    i = end + 1
                    continue
        if _scheme_at(text, i) and (i == 0 or not _alnum(text[i - 1])):
            url = _trimmed(text[i:_scan(text, i)])
            if _valid(url):
                flush()
                out.append(("link", url, None, url))
                i += len(url)
                continue
        plain.append(c)
        i += 1
    flush()
    return out


def host(url: str) -> str:
    rest = url[_scheme_at(url, 0):]
    for stop in "/?#":
        rest = rest.split(stop, 1)[0]
    rest = rest.rsplit("@", 1)[-1]
    if not rest.startswith("["):
        rest = rest.split(":", 1)[0]
    rest = rest.lower()
    return rest[4:] if rest.startswith("www.") else rest


def shown(url: str, label: str | None = None) -> str:
    """What a screen shows for a link: its own text, else its address without the scheme, cut when long."""
    if label:
        return label
    s = url[_scheme_at(url, 0):]
    if s[:4].lower() == "www.":
        s = s[4:]
    s = s.rstrip("/")
    return s if len(s) <= SHOWN_MAX else s[:SHOWN_MAX - 1] + "…"


def learn(text: str) -> None:
    """The names a session gave its links ("[Release notes](https://…)"), kept so the voice can say them later when
    the same address comes back bare. Nothing is fetched."""
    if not text or "](" not in text:
        return
    for p in parts(text):
        if p[0] == "link" and p[2] and len(p[2]) <= TITLE_MAX:
            TITLES.pop(p[1], None)
            TITLES[p[1]] = p[2]
            while len(TITLES) > TITLES_KEPT:
                TITLES.popitem(last=False)


def _count(n: int) -> str:
    return _NUMBERS[n] if n < len(_NUMBERS) else str(n)


def spoken(text: str, titles: dict | None = None) -> str:
    """The text as the voice says it: each link by its name, never its address."""
    if not text or "://" not in text:
        return text
    titles = TITLES if titles is None else titles
    pieces = parts(text)
    out: list[str] = []
    run: list[str] = []  # hosts of the nameless links side by side

    def end_run():
        if not run:
            return
        if len(run) == 1:
            out.append(f"a link on {run[0]}")
        else:
            out.append(f"{_count(len(run))} links" + (f" on {run[0]}" if len(set(run)) == 1 else ""))
        run.clear()

    for k, p in enumerate(pieces):
        if p[0] == "text":
            between = run and _BETWEEN.fullmatch(p[1]) and k + 1 < len(pieces) and pieces[k + 1][0] == "link" \
                and not _name(pieces[k + 1], titles)
            if not between:
                end_run()
                out.append(p[1])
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
