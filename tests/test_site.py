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
    assert site_version.stale() == [], "run python3 tools/site_version.py (site/deploy.sh does, before a deploy)"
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
    script = (SITE / "deploy.sh").read_text()
    assert script.index("python3 tools/site_version.py") < script.index("exec npx")


DAY = ["walk", "mac", "gym", "drive", "night", "morning"]


def test_the_day_holds_every_beat_in_order_with_a_rail_that_matches_it():
    """The day story's beats run from morning to the next morning, the workout among them; the rail on a wide screen
    links each beat under the beat's own time and feature name, and the stage's grid has one column per beat."""
    page = (SITE / "pointe" / "index.html").read_text()
    day = page[page.index('<section id="day"'):page.index("</section>", page.index('<section id="day"'))]
    assert re.findall(r'<li class="beat" id="beat-([a-z]+)">', day) == DAY
    kickers = re.findall(r'<p class="kicker"><span class="when">([\d:]+)</span> ([^<]+)</p>', day)
    rail = re.findall(r'<a href="#beat-([a-z]+)"><span class="when">([\d:]+)</span> ([^<]+)</a>', day)
    assert [r[0] for r in rail] == DAY and [(r[1], r[2]) for r in rail] == kickers
    times = [t for t, _ in kickers][:-1]  # the last beat is the next morning
    assert times == sorted(times)
    css = (SITE / "pointe" / "style.css").read_text()
    assert f"repeat({len(DAY)}, minmax(0, 1fr)); column-gap: 10px; grid-column: 2; grid-row: 1 / span {len(DAY)};" in css
    assert css.count(f"grid-row: 1 / span {len(DAY)};") == 2


def test_a_beat_label_fits_one_line_on_a_phone():
    """On a phone each beat is a card 86% of a 375 px screen wide; its kicker (time and feature name, 11 px capitals)
    stays on one line up to about 24 characters."""
    page = (SITE / "pointe" / "index.html").read_text()
    for when, name in re.findall(r'<p class="kicker"><span class="when">([\d:]+)</span> ([^<]+)</p>', page):
        assert len(f"{when} {name}") <= 24, name


def test_with_pointe_holds_only_the_film():
    page = (SITE / "pointe" / "index.html").read_text()
    section = page[page.index('<section id="with"'):page.index("</section>", page.index('<section id="with"'))]
    assert section.count("data-film") == 1 and "workout" not in section and 'class="beat' not in section


def _section(page: str, start: str) -> str:
    i = page.index(start)
    return page[i:page.index("</section>", i)]


def test_the_landing_page_runs_in_the_owners_order():
    """After the day: Get Pointe, then voice, machines, agents, how it works, and what it works with."""
    page = (SITE / "pointe" / "index.html").read_text()
    order = re.findall(r'<section id="([a-z-]+)"', page)
    assert order[:10] == ["problems", "before", "with", "day", "install", "voice", "machines", "agents", "how", "works-with"]


def test_the_hero_names_voice_coding_and_shows_the_real_interface():
    page = (SITE / "pointe" / "index.html").read_text()
    hero = _section(page, '<section class="hero"')
    assert "Voice coding</span> for Claude Code, Codex, OpenCode and your agents." in hero
    assert "OpenClaw, Hermes Agent, A2A" in hero
    assert re.findall(r'<span class="shot shot--([a-z]+)', hero) == ["mac", "phone"]  # the iPhone in front of the Mac window
    for src in re.findall(r'<img[^>]* src="([^"]+)"[^>]*alt="[^"]+"', hero[hero.index('class="hui"'):]):
        assert (SITE / "pointe" / src).is_file(), src


def test_the_voice_and_agents_sections_show_real_screens_and_name_only_built_vendors():
    page = (SITE / "pointe" / "index.html").read_text()
    voice, agents = _section(page, '<section id="voice"'), _section(page, '<section id="agents"')
    for src in re.findall(r'src="(img/[^"]+)"', voice + agents):
        assert (SITE / "pointe" / src).is_file(), src
    for vendor in ("ElevenLabs", "Soniox", "Gemini", "OpenAI", "Cartesia", "Deepgram", "Whisper", "Kokoro"):
        assert vendor in voice, vendor
    assert "Azure" not in voice and "Google Cloud" not in voice  # in the table, not built (docs/features/voices.md)
    assert "0.8× to 1.5×" in voice and "OpenClaw" in agents and "Hermes Agent" in agents and "A2A" in agents
    assert "—" not in voice + agents
    assert "Hebrew" not in voice + agents  # public pictures and their words are English only


def test_the_machines_section_draws_how_the_parts_connect_and_holds_still_without_motion():
    """The connections figure: the clients, the private network and your machines, each running Pointe. A wide and a
    tall drawing, a text description for a screen reader, and every movement only when reduced motion is not asked for."""
    page = (SITE / "pointe" / "index.html").read_text()
    machines = _section(page, '<section id="machines"')
    assert "orchestra:begin" not in page and "viz/viz.js" not in page
    assert 'data-cx' in machines and 'aria-labelledby="cx-desc"' in machines and 'id="cx-desc"' in machines
    assert 'class="cx-svg cx-wide"' in machines and 'class="cx-svg cx-tall"' in machines
    for word in ("iPhone app", "Mac app", "Web page", "Tailscale", "Twingate", "SSH tunnel", "Claude Code", "Codex",
                 "OpenCode", "OpenClaw", "Hermes Agent", "A2A", "OpenAI-compatible"):
        assert word in machines, word
    figure = machines[machines.index('<figure class="cx"'):machines.index("</figure>")]
    assert "Call cloud." in figure and "on cloud" in figure and ">cloud<" in figure and "Linux · cloud machine" in figure
    assert not re.search(r"server|kite|VPS", figure), "the third machine is cloud, a Linux cloud machine"
    assert "—" not in machines
    css = (SITE / "pointe" / "style.css").read_text()
    moving = css[css.index("@media (prefers-reduced-motion: no-preference) {\n  .cx-live"):]
    assert ".cx-live .cx-mach { animation" in moving
    tail = page[page.index("<!-- connections:begin"):page.index("<!-- connections:end -->")]
    assert "prefers-reduced-motion: reduce" in tail  # the script plays nothing then
    assert "new IntersectionObserver(" in tail and "window.IntersectionObserver" in tail  # it plays only while seen


def test_the_page_says_computer_and_dates_its_measurements():
    page = (SITE / "pointe" / "index.html").read_text()
    assert "What leaves your Mac" not in page and "What leaves your computer, and where it goes." in page
    assert "Measured in Pointe 0.8.5, an earlier release" in page


def test_the_theme_is_set_before_the_css_and_the_toggle_is_a_real_button():
    """The head sets <html data-theme> from the stored choice, else the system, before the stylesheet: no flash of the
    other theme. The toggle is a button with a label and a pressed state; the CSS keys dark to the attribute, with the
    system as the fallback when the script did not run."""
    page = (SITE / "pointe" / "index.html").read_text()
    head = page[:page.index("</head>")]
    script = head.index("localStorage.getItem('pointe-theme')")
    assert script < head.index('<link rel="stylesheet" href="style.css">') and "dataset.theme" in head
    button = re.search(r'<button type="button" class="theme-btn" data-theme-toggle ([^>]*)>', page)
    assert button and 'aria-pressed="false"' in button.group(1) and 'aria-label="Dark theme"' in button.group(1)
    js = (SITE / "pointe" / "theme.js").read_text()
    assert "localStorage.setItem('pointe-theme'" in js and "setAttribute('aria-pressed'" in js
    assert '<script src="theme.js" defer></script>' in page
    css = (SITE / "pointe" / "style.css").read_text()
    assert ':root[data-theme="dark"] {' in css and ":root:not([data-theme]) {" in css
    assert css.count("@media (prefers-color-scheme: dark) {\n  :root {") == 0  # never the system alone


def test_every_shot_has_a_light_and_a_dark_picture_in_modern_formats_at_several_widths():
    page = (SITE / "pointe" / "index.html").read_text()
    day_a = page.index('<section id="day"')
    outside = page[:day_a] + page[page.index("</section>", day_a):]  # the day's phones are drawn, not pictures
    shots = re.findall(r'<span class="shot shot--[a-z]+[^"]*">(.*?</picture>)</span>', outside, re.S)
    assert len(shots) == 6  # and the agents section's phone is drawn too (.ag-shot .app)
    assert 'class="app dx" role="img" aria-label="' in page
    for shot in shots:
        light, dark = re.findall(r'<picture class="th-([ld])">(.*?)</picture>', shot, re.S)
        assert light[0] == "l" and dark[0] == "d"
        for _, pic in (light, dark):
            assert 'type="image/avif"' in pic and 'type="image/webp"' in pic and 'loading="lazy"' in pic
            assert re.search(r'<img[^>]* width="\d+" height="\d+"', pic), "fixed size: no shift when the theme swaps"
            files = set(re.findall(r'(img/shots/[^ "]+)', pic))
            assert len(files) >= 6 and all((SITE / "pointe" / f).is_file() for f in files)
    # an iPhone frame carries the Dynamic Island the simulator's screenshot leaves out
    assert outside.count('<span class="shot shot--phone"><span class="island" aria-hidden="true"></span>') == 2
    # the older pictures that followed the system follow the theme through the toggle's script
    assert page.count('data-dark') >= 2 and "source[data-dark]" in (SITE / "pointe" / "theme.js").read_text()
    assert "matchMedia('(prefers-color-scheme: dark)').matches;" not in page[page.index("// The film"):]


def test_every_page_of_the_site_has_the_theme_toggle_and_no_flash():
    """The head script before the stylesheet, the toggle, a wordmark per theme and theme.js, on the hand-written pages
    and on what tools/build_docs.py, tools/roadmap.py and bench/publish.py write (tools/site_theme.py)."""
    import subprocess
    import sys
    got = subprocess.run([sys.executable, str(ROOT / "tools" / "site_theme.py"), "--check"], capture_output=True, text=True)
    assert got.returncode == 0, got.stderr[-600:]
    for page in ("pointe/docs/agents/index.html", "pointe/roadmap/index.html", "pointe/features/index.html"):
        assert "data-theme-toggle" in (SITE / page).read_text(), page


def test_above_the_fold_the_hero_says_what_the_voice_does_and_where_pointe_runs():
    """Before the buttons, five things the voice does, each with its icon and the section that shows it; under them,
    the platforms (tools/apps_status.py)."""
    page = (SITE / "pointe" / "index.html").read_text()
    hero = _section(page, '<section class="hero"')
    vcap = hero[hero.index('<ul class="vcap"'):hero.index("</ul>", hero.index('<ul class="vcap"'))]
    items = re.findall(r'<li><svg[^>]*>.*?</svg><a href="(#[a-z]+)">([^<]+)</a></li>', vcap)
    assert [a for a, _ in items] == ["#voice", "#voice", "#voice", "#approvals", "#machines"]
    assert all(f'id="{a[1:]}"' in page for a, _ in items)
    assert "1.5×" in vcap and all(v in vcap for v in ("Soniox", "ElevenLabs", "Gemini", "OpenAI"))
    assert hero.index('<ul class="vcap"') < hero.index('class="hero-cta"') < hero.index('<ul class="plat"')
    assert re.findall(r'<a href="[^"]+">(iPhone app|Mac app|Browser|Linux)</a>', hero) == ["iPhone app", "Mac app", "Browser", "Linux"]


def test_the_features_page_states_the_number_of_features_it_lists():
    page = (SITE / "pointe" / "features" / "index.html").read_text()
    n = page.count('class="pg-feat"')
    assert f"All {n} features." in page and f"<title>Pointe: all {n} features</title>" in page
    assert f'content="Pointe: all {n} features"' in page


def test_each_scene_of_the_day_plays_its_clip_beside_her_phone_stepping_in_time():
    """Six scenes, no meeting. Each has its AI-labelled clip and, beside it, her phone: her lines and what answers, each
    step at its second in the clip. A permission or a start is answered by a plain yes, the only yes that counts
    (SECURITY.md). Without the script the steps all show."""
    page = (SITE / "pointe" / "index.html").read_text()
    day = page[page.index('<section id="day"'):page.index("</section>", page.index('<section id="day"'))]
    assert "beat-meeting" not in day and "meeting" not in day.lower() and "beat-ui" not in day
    clips = re.findall(r'<source src="(day/[a-z-]+\.mp4)" type="video/mp4">', day)
    assert len(clips) == 6 and all((SITE / "pointe" / c).is_file() for c in clips)
    assert day.count('<span class="ai">AI-generated footage</span>') == 6
    for beat in re.findall(r'<li class="beat" id="beat-[a-z]+">(.*?)</li>\n        (?:<li class="beat"|</ol>)', day + "\n        </ol>", re.S):
        at = [float(x) for x in re.findall(r'data-at="([\d.]+)"', beat)]
        assert at and at == sorted(at), "each step at its second, in order"
        assert 'data-state="' in beat and ('class="app-you"' in beat or 'class="app-drive"' in beat)
    yeses = re.findall(r'<li class="app-you" data-at="[\d.]+" data-state="[^"]+"><p>(Yes[^<]*)</p>', day)
    assert yeses and all(y == "Yes." for y in yeses)
    assert "—" not in day and "Hebrew" not in day
    assert "She says" not in day and "mika" not in day.lower()  # the app has no such labels; her assistant is "Assistant"
    features = (SITE / "pointe" / "features" / "index.html").read_text()
    assert "meeting-mode" in features
    js = page[page.index("const follow = (beat, v) =>"):]
    assert "data-at" in js or "dataset.at" in js


# The vendors' own files, byte for byte (launch/logo-permissions.md in the launch kit records where each came from).
BRAND_FILES = {
    "OAI_OpenAI-Blossom_Black.svg": "75c1e9fffa5e8c43",
    "OAI_OpenAI-Blossom_White.svg": "01d158767c4eec0e",
    "Tailscale_logo_blk_rgb.svg": "b08879b0b5d00bd6",
    "Tailscale_logo_wht_rgb.svg": "6d7523f4cd84ebd7",
    "a2a_black.svg": "4b997ffe8bd46b3a",
    "a2a_white.svg": "a76be827d1afe79c",
    "claude-code-logo-one-color.svg": "e74ce9e4de15fb07",
    "claude-code-logo-slate.svg": "d8a00c51cd1a31e8",
    "elevenlabs-logo-black.svg": "7a41b7f26b6286f6",
    "elevenlabs-logo-white.svg": "e9643312068cbadb",
    "nous-girl-black.svg": "d105c5357560610b",
    "nous-girl-white.svg": "d84d87421e321d94",
    "openclaw-horizontal-dark-text.svg": "5357de47869f074f",
    "openclaw-horizontal-light-text.svg": "ddb068c1460260fa",
    "opencode-works-with-a-dark-20.svg": "b78a4caf3a5e15f9",
    "opencode-works-with-a-light-20.svg": "79f0830b97e27a0f",
    "soniox-wordmark-black.svg": "a2818590e6b55356",
    "soniox-wordmark-white.svg": "e5a68f0b660dfece",
}


def test_works_with_uses_only_the_vendors_own_logos_unmodified_small_and_for_compatibility_only():
    """Each logo is the vendor's file, unchanged; none is taller than 28px (Pointe's mark is 32px); none links anywhere but
    OpenCode's badge (its rules ask for the link); no word claims a partnership; the note and the footer say whose
    marks they are, on every page (tools/site_theme.py --check)."""
    import hashlib
    page = (SITE / "pointe" / "index.html").read_text()
    ww = _section(page, '<section id="works-with"')
    brands = SITE / "pointe" / "img" / "brands"
    used = set(re.findall(r'<img[^>]* src="img/brands/([^"]+)"', ww))
    assert used == set(BRAND_FILES) == {p.name for p in brands.iterdir()}
    for name, sha in BRAND_FILES.items():
        assert hashlib.sha256((brands / name).read_bytes()).hexdigest()[:16] == sha, f"{name} was changed"
    assert all(int(h) <= 28 for h in re.findall(r'<img[^>]* src="img/brands/[^"]+"[^>]* height="(\d+)"', ww))
    assert re.findall(r'<a href="([^"]+)"><img', ww) == ["https://opencode.ai"]
    assert not re.search(r"(?i)partner|powered by|certified|official|endorsed by", ww.replace("not affiliated", ""))
    for name in ("Gemini", "Twingate", "OpenAI-compatible agents", "Whisper", "Kokoro", "Codex", "Hermes Agent"):
        assert re.search(rf">[^<]*{name}", ww), name  # the name stays readable where there is no logo or only a symbol
    assert "Logos show compatibility only. To ask for a change, email" in ww and "security@ballerine.com" in ww
    import sys
    sys.path.insert(0, str(SITE.parent / "tools"))
    import site_theme
    assert all(site_theme.TRADEMARKS in p.read_text() for p in site_theme.pages())
    assert "—" not in ww and "mika" not in page and "ledger" not in page.lower()
