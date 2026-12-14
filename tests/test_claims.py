"""What the public words may say: no banned word without its condition, every claim on the first screen backed by a
fact, and every README link landing.

Banned words: "orchestrator" (gone from every surface: the modes are "All
sessions" and "One session"), "from anywhere" (the phone reaches your computer only over a network you set up), a
phone "push" (Pointe runs no push server: alerts come from the apps while they run, or from ntfy, Telegram or a
webhook) and "wrist" (an iPhone notification that iOS mirrors to a watch). Each may appear only in a sentence that
also states its condition; "orchestrator" has none.

Claims: the README's first screen (up to `<!-- first screen ends -->`) and the site's hero carry a
`<!-- fact: F12 F29 -->` marker on each block that claims something. Each id is in tests/fixtures/facts.json with the
file in this repository that says it and the words it says there; the test fails when those words leave that file, so
a claim cannot outlive its source.
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
FACTS = json.loads((ROOT / "tests" / "fixtures" / "facts.json").read_text())
FACT = re.compile(r"<!-- fact: ((?:F\d+ ?)+)-->")

# Text a person reads: the docs (not design notes, dated review findings or benchmark rows, which quote their time),
# the site's own pages (the docs pages are built from docs/), and the root files.
DOCS = sorted(p for p in [ROOT / n for n in ("README.md", "SECURITY.md", "PRIVACY.md", "ROADMAP.md", "CONTRIBUTING.md")]
              + list((ROOT / "docs").rglob("*.md")) + list((ROOT / "plugin" / "commands").glob("*.md"))
              if p.exists() and not any(part in p.relative_to(ROOT).parts[:2] for part in ("design", "reviews"))
              and "benchmarks" not in p.relative_to(ROOT).parts[:2])
SITE = sorted(p for p in (ROOT / "site" / "pointe").rglob("*.html") if "docs" not in p.relative_to(ROOT / "site" / "pointe").parts)
# Source files whose string literals are shown or said to a person.
CODE = sorted([*(ROOT / "pointe").glob("ui*.html"),
               *(ROOT / "apps" / "PointeKit" / "Sources").rglob("*.swift"),
               *(ROOT / "apps" / "macos").rglob("*.swift"), *(ROOT / "apps" / "ios" / "Pointe").rglob("*.swift"),
               *(ROOT / "apps" / "ios" / "PointeShared").rglob("*.swift"),
               *(ROOT / "apps" / "ios" / "PointeWidget").rglob("*.swift"),
               ROOT / "pointe" / "braindump.py", ROOT / "pointe" / "inbox.py", ROOT / "bin" / "pointe"])

# Where the phone reaches from is a network the person set up, never a relay of ours: "through our relay" is no condition.
NETWORK_SET_UP = re.compile(r"Tailscale|Twingate|Cloudflare Tunnel|VPN|network you set up|a network both reach|runs no relay"
                            r"|no relay|\b(?:never|not|nothing)\b[^.;:]{0,20}\banywhere\b", re.I)

CONDITIONS = {
    "orchestrator": (re.compile(r"\borchestrat\w*", re.I), None, None),
    "from anywhere": (re.compile(r"\bfrom anywhere\b(?! else)", re.I), None, NETWORK_SET_UP),
    # "anywhere" beside the phone, reaching or talking: the same claim in other words
    "anywhere": (re.compile(r"\b(?:phones?|iPhone|reach\w*|talk\w*)\b[^.;:]{0,40}\banywhere\b(?! else)"
                            r"|\banywhere\b(?! else)[^.;:]{0,40}\b(?:phones?|iPhone|reach\w*|talk\w*)\b", re.I), None,
                 NETWORK_SET_UP),
    "wrist": (re.compile(r"\bwrist\b", re.I), None,
              re.compile(r"mirrors?|while the (?:iPhone )?app|the app runs|app is (?:open|running)", re.I)),
    # "push" as a claim about a phone or a notification; push to talk and git's push are other words
    "push": (re.compile(r"\bpush(?:es|ed)?\s+(?:an?\s+)?(?:notifications?|alerts?)\b|\bpush notifications?\b"
                        r"|\bpush(?:es|ed)?\s+(?:it\s+)?(?:to|on)\s+(?:your\s+)?(?:phone|iPhone|watch|lock screen)\b"
                        r"|\b(?:phone|iPhone|mobile|native)\s+push\b|\bpush (?:server|gateway)\b", re.I), None,
             re.compile(r"ntfy|Telegram|webhook|\bno push\b|without Apple's push|Apple's push (?:keys|credentials)"
                        r"|while the app|the app runs|app is (?:open|running)", re.I)),
}


def _sentences(text: str) -> list[str]:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)  # code blocks are commands, not claims
    text = re.sub(r"`[^`\n]*`", "`code`", text)  # `git push`, `--orchestrator`: code, not words
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"\]\([^)]*\)", "]", text)  # a link's target is an address, not words
    blocks = re.split(r"\n\s*\n|\n(?=\s*(?:[-*|]|\d+\.) )", text)
    return [s for b in blocks for s in re.split(r"(?<=[.!?])\s+", " ".join(b.split())) if s]


def _literals(path: Path) -> list[str]:
    """What a person can see or hear in a source file: string literals and HTML text, comments left out. A literal
    that is a lower-case identifier ('orchestrator', the mode's value on the wire) is code, not words."""
    src = path.read_text()
    src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
    if path.suffix == ".py":  # only the words a screen shows (COPY); the rest is code and what the models read
        src = src[src.index("COPY = {"):]
        src = src[:src.index("\n}\n")]
    elif path.name == "pointe":
        src = re.sub(r"(?m)^\s*#.*$", "", src)
    else:
        src = re.sub(r"(?m)(^|[^:\"'\\])//.*$", r"\1", src)
        src = re.sub(r"\\\([^)]*\)", "", src)  # Swift's \(value): code inside the words
    found = re.findall(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\]|\\.)*)`|>([^<>{}]+)<", src)
    words = [next(g for g in groups if g) for groups in found if any(groups)]
    # no space and no capital: an identifier, a call or a JSON key, as in setMode('orchestrator') or \"orchestrator\"
    return [w for w in words if re.search(r"\s", w) or "Orchestrat" in w]


def _offences(units: list[str]) -> list[str]:
    bad = []
    for unit in units:
        for name, (word, about, condition) in CONDITIONS.items():
            if word.search(unit) and (about is None or about.search(unit)) and (condition is None or not condition.search(unit)):
                bad.append(f"{name}: {unit[:160]}")
    return bad


@pytest.mark.parametrize("path", DOCS + SITE, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_banned_word_without_its_condition_in_the_docs_and_the_site(path):
    text = path.read_text()
    if path.suffix == ".html":
        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", text, flags=re.S)
        text = re.sub(r"<[^>]+>", " ", text)
    assert not _offences(_sentences(text)), "\n".join(_offences(_sentences(text)))


@pytest.mark.parametrize("path", CODE, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_banned_word_without_its_condition_on_a_screen_or_in_help(path):
    assert not _offences(_literals(path)), "\n".join(_offences(_literals(path)))


def test_the_voice_never_explains_a_feature_with_a_banned_word():
    """What the voice says about Pointe itself (product_help.json, from tools/product_help.py). The phrases a person
    may say to find a topic ("ask") keep the old words: someone who learnt "orchestrator mode" is still understood."""
    topics = json.loads((ROOT / "pointe" / "product_help.json").read_text())
    topics = topics if isinstance(topics, list) else topics.get("topics", [])
    said = []
    for topic in topics:
        for key, value in topic.items():
            if key == "ask":
                continue
            said += [value] if isinstance(value, str) else [v for v in value if isinstance(v, str)] if isinstance(value, list) else []
    assert not _offences(said), "\n".join(_offences(said))


def test_the_check_catches_each_banned_word_and_lets_its_condition_through():
    """The rules themselves, so a loosened pattern shows here."""
    assert _offences(["Switch to Orchestrator mode."]) and _offences(["Reach your sessions from anywhere."])
    assert _offences(["Approve from the wrist."]) and _offences(["We push a notification to your phone."])
    assert not _offences(["From anywhere your Tailscale reaches, the app connects.", "It never takes a path from anywhere else."])
    assert _offences(["Reach your sessions from anywhere, through our relay."])
    assert _offences(["Talk to your agents anywhere."]) and _offences(["Your phone works anywhere."])
    assert not _offences(["Pointe runs no relay: the phone works anywhere your Tailscale reaches."])
    assert not _offences(["It is read on the phone, and never sent anywhere."])
    assert not _offences(["iOS mirrors it to a watch on your wrist while the iPhone is locked."])
    assert not _offences(["ntfy pushes a notification to your phone."])
    assert not _offences(["Hold the button: push to talk.", "It pushes the branch."])
    assert _literals_of('Text("Orchestrator")') == ["Orchestrator"]
    assert _literals_of('mode ?? "orchestrator"') == []


def _literals_of(swift: str, tmp=Path("/tmp")) -> list[str]:
    path = tmp / "pointe_claims_probe.swift"
    path.write_text(swift)
    try:
        return _literals(path)
    finally:
        path.unlink()


# ---------- every claim maps to a fact ----------

def _readme_first_screen() -> str:
    text = (ROOT / "README.md").read_text()
    assert "<!-- first screen ends -->" in text, "the README marks where its first screen ends"
    return text[:text.index("<!-- first screen ends -->")]


def _hero() -> str:
    """The hero's own words. The download block is left out: tools/apps_status.py writes it from site/pointe/apps.json,
    and its --check keeps it equal to what is published."""
    page = (ROOT / "site" / "pointe" / "index.html").read_text()
    start = page.index('<section class="hero"')
    hero = page[start:page.index("</section>", start)]
    return re.sub(r"<!-- hero-cta:begin.*?<!-- hero-cta:end -->", "", hero, flags=re.S)


def _claim_blocks(text: str) -> list[str]:
    """The blocks a reader takes as claims: paragraphs, list items and table rows with words in them. Headings,
    code, pictures, the links row and table rules say nothing of their own."""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"<picture>.*?</picture>|<svg.*?</svg>|<figure.*?</figure>", "", text, flags=re.S)
    text = re.sub(r"<!--(?! fact:).*?-->", "", text, flags=re.S)
    out = []
    for block in re.split(r"\n\s*\n|\n(?=[-|] )|\n(?=\s*<p)", text):
        words = re.sub(r"<!-- fact:[^>]*-->|<[^>]+>|\[([^\]]*)\]\([^)]*\)|`[^`]*`", r" \1 ", block)
        words = " ".join(words.split())
        if not re.search(r"[a-z]{3,}", words) or words.startswith("#") or re.fullmatch(r"[|:\- ]+", words):
            continue
        if re.fullmatch(r"(?:\s*\S[^·]*?·)+\s*\S.*", words) and len(words) < 160 and "." not in words.rstrip(".")[:-1]:
            continue  # the links row: Website · Download · Docs
        out.append(block)
    return out


@pytest.mark.parametrize("where", ["readme", "hero"])
def test_every_claim_on_the_first_screen_names_its_fact(where):
    blocks = _claim_blocks(_readme_first_screen() if where == "readme" else _hero())
    unbacked = [" ".join(b.split())[:140] for b in blocks if not FACT.search(b)]
    assert blocks and not unbacked, "a claim with no <!-- fact: ... --> marker:\n" + "\n".join(unbacked)


@pytest.mark.parametrize("where", ["readme", "hero"])
def test_every_fact_named_is_known(where):
    named = {f for m in FACT.findall(_readme_first_screen() if where == "readme" else _hero()) for f in m.split()}
    assert named and named <= set(FACTS), sorted(named - set(FACTS))


@pytest.mark.parametrize("fact", sorted(FACTS, key=lambda f: int(f[1:])))
def test_each_fact_is_still_said_where_it_points(fact):
    """A fact is a file in this repository and the words it says there (whitespace and Markdown emphasis aside)."""
    entry = FACTS[fact]
    path = ROOT / entry["source"]
    assert path.is_file(), f"{fact}: {entry['source']} is gone"
    flat = lambda s: " ".join(s.replace("**", "").replace("\\", "").split())  # noqa: E731
    assert flat(entry["says"]) in flat(path.read_text()), f"{fact}: {entry['source']} no longer says {entry['says']!r}"


# ---------- the README's links land ----------

def _anchors(path: Path) -> set[str]:
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    from build_docs import slug
    seen: dict[str, int] = {}
    text = re.sub(r"```.*?```", "", path.read_text(), flags=re.S)
    heads = re.findall(r"(?m)^#{1,6}\s+(.+?)\s*$", text)
    return {slug(h, seen) for h in heads} | set(re.findall(r'id="([^"]+)"', text))


@pytest.mark.parametrize("page", ["README.md", "SECURITY.md"])
def test_every_link_in_the_readme_lands(page):
    readme = (ROOT / page).read_text()
    broken = []
    for target in re.findall(r"\]\(([^)\s]+)\)|(?:src|href|srcset)=\"([^\"]+)\"", readme):
        link = next(t for t in target if t)
        parts = urlsplit(link)
        if parts.scheme or link.startswith("//"):
            continue
        path = (ROOT / unquote(parts.path)) if parts.path else ROOT / page
        if not path.exists():
            broken.append(f"{link} (no such file)")
        elif parts.fragment and path.suffix == ".md" and parts.fragment not in _anchors(path):
            broken.append(f"{link} (no #{parts.fragment} there)")
    assert not broken, "\n".join(broken)


def test_every_link_to_a_readme_section_lands():
    """A README heading renamed leaves links to it in the other pages dead: GitHub then opens the README's top."""
    readme = ROOT / "README.md"
    sections = _anchors(readme)
    broken = []
    for page in [ROOT / "THIRD_PARTY.md", *DOCS]:
        text = re.sub(r"```.*?```", "", page.read_text(), flags=re.S)
        for link in re.findall(r"\]\(([^)\s]+)\)", text):
            parts = urlsplit(link)
            if parts.scheme or not parts.fragment or not parts.path:
                continue
            if (page.parent / unquote(parts.path)).resolve() == readme and parts.fragment not in sections:
                broken.append(f"{page.relative_to(ROOT)}: {link}")
    assert not broken, "\n".join(broken)


def test_no_surface_says_pointe_runs_no_relay():
    """A relay the person runs exists (docs/relay.md, `pointe link on --relay`), so no page, screen or hint may say
    Pointe has none. What stays true, and may be said: Ballerine hosts no relay or server."""
    assert (ROOT / "docs" / "relay.md").is_file()
    # case counts: Herdr's own row in the comparison says "no relay and no account", and that is true of Herdr
    stale = re.compile(r"Pointe runs no relay|No relay and no account|No relay, no account")
    pages = [*DOCS, *SITE, *CODE, *(ROOT / "apps").rglob("*.swift"), ROOT / "pointe" / "phone_check.py",
             *(ROOT / "site" / "pointe" / "docs").rglob("*.html")]
    found = sorted({str(p.relative_to(ROOT)) for p in pages if stale.search(" ".join(p.read_text().split()))})
    assert not found, found


# ---------- the bypass page counts what the tests try ----------

def test_the_bypass_page_counts_its_rows_and_each_names_a_test_that_exists():
    """docs/security/bypasses.md: the number in its title is the number of rows, and each row names a test function or
    an approval-fuzz family that exists, so the page cannot claim a way the tests do not try."""
    page = (ROOT / "docs/security/bypasses.md").read_text()
    title = int(re.match(r"# (\d+) ways to trick a spoken yes", page).group(1))
    rows = re.findall(r"(?m)^\| (\d+) \|.*\| `(tests/[\w/]+\.py)(?:::(\w+))?`(?: family `([\w-]+)`)? \|$", page)
    assert [int(r[0]) for r in rows] == list(range(1, title + 1)), "rows are numbered 1 to the count in the title"
    for number, path, function, family in rows:
        source = (ROOT / path).read_text()
        assert function or family, f"row {number} names no test"
        if function:
            assert re.search(rf"(?m)^(?:async )?def {function}\(", source), f"row {number}: no {function} in {path}"
        if family:
            assert f'@_family("{family}")' in source, f"row {number}: no family {family} in {path}"
    fuzz = (ROOT / "tests" / "test_approval_fuzz.py").read_text()
    families = re.findall(r'@_family\("([\w-]+)"\)', fuzz)
    adversarial = [f for f in families if not f.endswith("controls")]
    named = {r[3] for r in rows if r[3]}
    assert named == set(adversarial), f"every adversarial family is a row, and only those: {sorted(set(adversarial) ^ named)}"
    assert f"in {len(adversarial)} families" in page
    sys.path.insert(0, str(ROOT / "tests"))
    import test_approval_fuzz as fuzz  # the trials as the fuzz generates them, from its fixed seed
    trials = {f: len(fuzz._trials(f)) for f in fuzz.FAMILIES}
    hostile, controls = sum(trials[f] for f in fuzz.ADVERSARIAL), sum(trials[f] for f in fuzz.CONTROLS)
    flat = " ".join(page.split())
    assert f"{hostile:,} adversarial trials" in flat and f"{controls:,} positive controls" in flat, (hostile, controls)
    for number, path, function, family in rows:
        if family:
            assert re.search(rf"(?m)^\| {number} \|.*\| {trials[family]} \| `", page), f"row {number}: {trials[family]} trials"
