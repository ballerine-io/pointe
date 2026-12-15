"""The site: its version text comes from the plugin manifest, and its pages are in English only."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"

spec = importlib.util.spec_from_file_location("site_version", ROOT / "tools" / "site_version.py")
site_version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site_version)


def test_every_version_on_the_site_is_the_manifest_version():
    assert site_version.stale() == [], "run python3 tools/site_version.py (tools/deploy_site.sh does, before a deploy)"
    for page in ("index.html", "pointe/index.html", "pointe/features/index.html"):
        assert site_version.SPAN.search((SITE / page).read_text()), f"{page}: its version is a <span data-version>"


def test_no_page_states_the_current_version_outside_a_generated_span():
    """A version typed by hand goes stale. Versions named for a past measurement ("since 1.14.5") are history."""
    for page in site_version.pages():
        text = site_version.SPAN.sub("", page.read_text())
        assert not re.search(r"\b[Vv]ersion\s+\d+\.\d+", text), f"{page.relative_to(ROOT)}: use <span data-version>"


def test_the_tool_writes_the_manifest_version_into_a_stale_page(tmp_path, monkeypatch):
    page = tmp_path / "site" / "x.html"
    page.parent.mkdir()
    page.write_text("<p>Version <span data-version>0.0.1</span>.</p>")
    monkeypatch.setattr(site_version, "ROOT", tmp_path)
    monkeypatch.setattr(site_version, "version", lambda: "9.9.9")
    assert site_version.stale() == [page]
    site_version.write()
    assert page.read_text() == "<p>Version <span data-version>9.9.9</span>.</p>" and site_version.stale() == []


def test_the_beta_label_follows_the_major_version(tmp_path, monkeypatch):
    """Major version 0 is the beta: each <span data-beta> says "Beta", and says nothing from 1.0.0 on."""
    page = tmp_path / "site" / "x.html"
    page.parent.mkdir()
    page.write_text('<span class="beta" data-beta></span><span data-version>0.0.1</span>')
    monkeypatch.setattr(site_version, "ROOT", tmp_path)
    monkeypatch.setattr(site_version, "version", lambda: "0.8.0")
    site_version.write()
    assert page.read_text() == '<span class="beta" data-beta>Beta</span><span data-version>0.8.0</span>'
    monkeypatch.setattr(site_version, "version", lambda: "1.0.0")
    assert site_version.stale() == [page]
    site_version.write()
    assert page.read_text() == '<span class="beta" data-beta></span><span data-version>1.0.0</span>'


def test_the_site_headers_carry_the_beta_label():
    for page in ("index.html", "pointe/index.html"):
        assert site_version.BETA_SPAN.search((SITE / page).read_text()), f"{page}: a <span data-beta> in its header"


def test_the_site_is_in_english_only():
    """No Hebrew in any page: not in the copy, and not in the words an image's alt text reads out of a screenshot.
    The screenshots come from the apps' `-demoEnglish` data and the page rig's English fixtures (docs/design/parity.md).

    One exception, and a narrow one: the documentation (site/pointe/docs/, rendered from docs/ by tools/build_docs.py)
    quotes the Hebrew phrases Pointe answers to, because they are what a reader must say. There, and only there, Hebrew
    may stand inside a `<span lang="he" dir="rtl">` that the generator writes around each run; any other Hebrew on a docs
    page still fails."""
    hebrew = re.compile(r"[֐-׿יִ-ﭏ]")
    marked = re.compile(r'<span lang="he" dir="rtl">[^<]*</span>')
    docs = SITE / "pointe" / "docs"
    for page in site_version.pages():
        text = page.read_text()
        if docs in page.parents:
            text = marked.sub("", text)
        found = hebrew.search(text)
        assert not found, f"{page.relative_to(ROOT)}: Hebrew text at offset {found.start()}"


def test_the_deploy_script_writes_the_version_first():
    script = (ROOT / "tools" / "deploy_site.sh").read_text()
    assert script.index("python3 tools/site_version.py") < script.index("exec npx")


SECTIONS = ["with", "install", "voice", "machines", "approvals", "how", "privacy", "evidence", "alternatives", "limits"]


def test_the_landing_leads_with_the_inbox_and_the_voice_comes_second():
    page = (SITE / "pointe" / "index.html").read_text()
    assert re.findall(r'<section id="([a-z-]+)"', page) == SECTIONS
    hero = page[page.index('<section class="hero"'):page.index("</section>")]
    words = " ".join(re.sub(r"<!--.*?-->|<[^>]+>", " ", hero, flags=re.S).split()).replace("&nbsp;", " ")
    assert words.startswith("Know which agent needs you. Answer from anywhere. One inbox for your Claude Code, Codex and OpenCode sessions.")
    assert "<video" not in page and "AI-generated" not in page, "the product, not a generated picture of it"
    for old in ("working-group", "partners", "founding-partners"):  # addresses given out before
        assert page.count(f'id="{old}"') == 1, old


def _size(jpg: Path) -> tuple[int, int]:
    from PIL import Image
    with Image.open(jpg) as picture:
        return picture.size


def test_each_picture_of_the_inbox_is_the_capture_at_its_own_size():
    """tools/site_shots.py takes them from the real page. Light and dark are the same size, so the theme moves nothing."""
    img = SITE / "pointe" / "img"
    for name in ("desktop", "phone"):
        assert _size(img / f"inbox-{name}-light.jpg") == _size(img / f"inbox-{name}-dark.jpg"), name
    shown = 0
    for page, folder in ((SITE / "pointe" / "index.html", SITE / "pointe"), (SITE / "index.html", SITE)):
        for tag in re.findall(r"<img [^>]*inbox-[^>]*>", page.read_text()):
            src, w, h = (re.search(rf'{a}="([^"]+)"', tag).group(1) for a in ("src", "width", "height"))
            assert _size(folder / src) == (int(w), int(h)), src
            assert re.search(r'alt="[^"]{40,}"', tag), src
            shown += 1
    assert shown >= 3, "the landing's two and the hub's one"
    assert "The real inbox, with sample sessions." in (SITE / "pointe" / "index.html").read_text()
    assert "site/pointe/img/inbox-desktop-light.jpg" in (ROOT / "README.md").read_text()


def test_the_command_line_sample_is_what_pointe_inbox_prints():
    """The landing's `pointe inbox` is the renderer's own output for the sessions in the pictures."""
    import html
    import sys
    from datetime import datetime
    sys.path.insert(0, str(ROOT))
    from pointe import inbox_cli
    at = lambda h, m: datetime(2026, 12, 15, h, m).timestamp()  # noqa: E731
    want = inbox_cli.render({
        "needs_you": [{"n": 1, "kind": "permission", "trust": "held", "session": "billing", "can_approve": True,
                       "request": 'Bash\n{"command": "git push --force-with-lease origin retry-fix"}',
                       "note": "Update the pull request after the rebase"}],
        "working": [{"session": "docs"}], "since": at(9, 40), "done": [{"session": "shop", "turns": 1, "last_at": at(10, 12)}]})
    page = (SITE / "pointe" / "index.html").read_text()
    block = re.search(r'<pre class="term" aria-label="pointe inbox[^"]*"><code>(.*?)</code></pre>', page, re.S).group(1)
    shown = html.unescape(re.sub(r"<[^>]+>", "", block))
    assert shown == f"$ pointe inbox\n\n{want}"


def _landing() -> str:
    return " ".join((SITE / "pointe" / "index.html").read_text().split())


def test_the_landing_says_what_free_means_and_who_pays_whom():
    """docs/install.md: a free Google key has a small quota and that tier may be reviewed; fully local needs a 32 GB
    Apple-silicon Mac (docs/features/local.md). The $1 is list prices, and Pointe takes no money and no data."""
    page = _landing()
    cost = re.search(r'<dt class="kicker">Cost</dt><dd>(.*?)</dd>', page).group(1)
    assert "Free on one Gemini key" not in cost
    for said in ("One free Google key is enough to try it", "the quota is small", "Google may review what you send",
                 "$0 with local models on a 32 GB Apple-silicon Mac"):
        assert said in cost, said
    for said in ("Pointe is free and MIT.", "You pay the model vendors you choose, on your own keys.",
                 "Ballerine receives no money and no data.", "List prices read in November 2026.",
                 "From 2027-01-01, Google's list price for Gemini 3.8 Flash, Flash TTS and Flash-Lite TTS is double "
                 "that of November 2026."):
        assert said in page, said
    assert "higher Gemini prices" not in page, "the rise covers three models, not every Gemini price"
    bench = " ".join((ROOT / "docs" / "benchmarks.md").read_text().split())
    assert "`gemini-3.8-flash` and `gemini-3.8-flash-lite-tts` double on 2027-01-01" in bench
    voices = (ROOT / "docs" / "features" / "voices.md").read_text()
    tts = [line for line in voices.splitlines() if line.startswith("| Gemini Flash")]
    assert len(tts) == 2 and all("Google doubles the price on 2027-01-01" in line for line in tts), tts


def test_the_landing_says_the_install_paths_can_differ():
    """The Mac app installs its own version and install.sh the release pinned in it (docs/mac-app.md, install.sh); the
    plugin installs the repository's main (docs/install.md). Neither of the first two is "the newest release"."""
    page = _landing()
    assert "This installs the repository's current `main`, not a release." in (ROOT / "docs" / "install.md").read_text()
    assert "it runs the app's `install.sh` for its own version" in (ROOT / "docs" / "mac-app.md").read_text()
    assert "bash install.sh [--yes]                   the pinned release below" in (ROOT / "install.sh").read_text()
    assert ("The Mac app and install.sh install a release: the app its own version, install.sh the one pinned in it. "
            "The Claude Code plugin follows the main branch, so it can be a few commits newer.") in page
    assert "install the newest release" not in page


def test_where_the_iphone_app_is_on_the_app_store_the_store_lag_is_said():
    """The store build can trail Pointe on the Mac, and the app then says "Update the Pointe app" (UpdateLine.swift)."""
    lag = "The App Store build can be older than the Mac's version. If the app says Update the Pointe app, use the"
    assert '"Update the Pointe app: ' in (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "UpdateLine.swift").read_text()
    for page in (SITE / "pointe" / "index.html", ROOT / "docs" / "limits.md", ROOT / "docs" / "phone.md",
                 ROOT / "docs" / "comparison.md"):
        text = re.sub(r"<[^>]+>|\[([^\]]*)\]\([^)]*\)", r"\1", " ".join(page.read_text().split()))
        assert lag in text and "TestFlight build" in text, page.name


def test_the_landing_privacy_table_covers_a_linux_hub_and_google_free_tier():
    """A hub can be Linux (docs/linux.md), and Google may review free-tier traffic (docs/install.md)."""
    page = _landing()
    privacy = page[page.index('<section id="privacy"'):page.index("</section>", page.index('<section id="privacy"'))]
    assert "What leaves your computer, and where it goes." in privacy
    assert "your Mac" not in privacy and "leaves the Mac" not in privacy
    assert "Google may use and review" in privacy and "Use a paid key for private work." in privacy


def test_the_landing_machines_caption_says_it_is_experimental():
    """docs/multi-machine.md labels machines experimental; the landing's caption says the same."""
    page = _landing()
    head = page[page.index('<section id="machines"'):page.index("<!-- orchestra:begin")]
    assert "Experimental: not yet tested on real networks." in head


# ---------- links, addresses and the menu ----------

def _built() -> list[Path]:
    return [p for p in sorted(SITE.rglob("*.html")) if p.name == "index.html"]


def test_the_site_links_to_its_own_docs_pages_not_to_their_markdown_on_github():
    """A visitor who pressed a docs link landed on a raw Markdown file on GitHub, though the site has the page."""
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import build_docs
    rendered = {(f"docs/{p}" if not p.startswith("/") else p[1:]) for _, pages in build_docs.NAV for p in pages}
    found = []
    for page in _built():
        if SITE / "pointe" / "docs" in page.parents or page == SITE / "pointe" / "docs" / "index.html":
            continue  # tools/build_docs.py links those itself (tests/test_docs_site.py)
        for path in re.findall(r'href="https://github\.com/ballerine-io/pointe/blob/main/([^"#]+)', page.read_text()):
            if path in rendered:
                found.append(f"{page.relative_to(ROOT)}: {path}")
    assert not found, "\n".join(found)


def test_every_page_names_its_one_address_and_its_preview_picture():
    """rel=canonical, og:url and the sitemap agree; the picture's size is the file's, and it has words."""
    locs = set(re.findall(r"<loc>([^<]+)</loc>", (SITE / "sitemap.xml").read_text()))
    png = (SITE / "pointe" / "social.png").read_bytes()
    size = (str(int.from_bytes(png[16:20], "big")), str(int.from_bytes(png[20:24], "big")))
    for page in _built():
        text, name = page.read_text(), page.relative_to(ROOT)
        address = "https://eng.ballerine.com/" + page.parent.relative_to(SITE).as_posix().removeprefix(".")
        address = address if address.endswith("/") else address + "/"
        assert re.findall(r'<link rel="canonical" href="([^"]+)">', text) == [address], name
        assert address in locs, f"{name}: not in the sitemap"
        meta = dict(re.findall(r'<meta property="(og:[\w:]+)" content="([^"]*)">', text))
        assert meta.get("og:url") == address, name
        if meta["og:image"].endswith("/pointe/social.png"):
            assert (meta.get("og:image:width"), meta.get("og:image:height")) == size, name
        assert meta.get("og:image:alt"), name


def test_the_menu_of_a_narrow_screen_holds_the_header_s_links():
    """Below 1,080 px the header keeps only GitHub, so the menu holds the rest. It is a <details>: it opens by keyboard,
    and with no script. The Download link is the hero's button and the Install section there."""
    for name in ("index.html", "features/index.html", "docs/index.html", "benchmarks/index.html", "benchmarks/hlk/index.html",
                 "roadmap/index.html", "contribute/index.html"):
        text = (SITE / "pointe" / name).read_text()
        head = text[text.index("<header"):text.index("</header>")]
        head = re.sub(r"<!-- nav-download:begin.*?nav-download:end -->", "", head, flags=re.S)
        bar, menu = head.split('<details class="nav-menu" data-menu>')
        assert "<summary>Menu</summary>" in menu and re.search(r'<nav aria-label="\w+">', menu), name
        links = lambda t: [(h, " ".join(re.sub(r"<[^>]+>", "", w).split())) for h, w in re.findall(r"<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", t, re.S)]  # noqa: E731
        shown = [x for x in links(bar[bar.index("<nav"):]) if x[1] != "GitHub"]
        assert shown and [x for x in links(menu) if x[1] != "GitHub"] == shown, name


def test_the_features_page_counts_its_rows_and_names_what_ships():
    page = (SITE / "pointe" / "features" / "index.html").read_text()
    rows = page.count('<li class="pg-feat">')
    assert re.findall(r"\b(\d+) features\b", re.sub(r"<[^>]+>", "", page)) and \
        set(re.findall(r"\b(\d+) features\b", re.sub(r"<[^>]+>", "", page))) == {str(rows)}
    for link, words in (("features/inbox/", "Inbox"), ("features/approvals-record/", "Approvals record"),
                        ("features/side-chat/", "Side chat"), ("how-it-works/#a-focus-speaks-about-its-sessions", "Some sessions"),
                        ("how-it-works/#the-sessions-manager", "Sessions manager")):
        assert f'<a href="../docs/{link}">{words}</a>' in page, words
    assert "Only your voice counts" not in page, "a recording of the owner can pass the voice lock (docs/features/voice-lock.md)"


def test_every_command_block_has_a_copy_button():
    """A long command that runs past its box also shows it: the box scrolls or wraps (tests/test_site_layout.py)."""
    for name in ("index.html", "contribute/index.html"):
        text = (SITE / "pointe" / name).read_text()
        blocks = re.findall(r'<pre class="(?:pg-)?term".*?</pre>(.{0,80})', text, re.S)
        assert blocks and all(re.match(r'\s*<button[^>]* class="copy"|\s*<button class="copy"', after) for after in blocks), (name, blocks)
