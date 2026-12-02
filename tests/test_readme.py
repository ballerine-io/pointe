"""The README's first screen is what a stranger reads before deciding to try Pointe: what it is, the film, one install
line per platform, what it needs, and how it compares. Each check is something a visitor would trip on."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()
FIRST = README[:README.index("## What it does")]


def _section(title: str) -> str:
    return README.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]


def test_the_first_screen_says_what_it_is_and_what_it_needs():
    flat = " ".join(FIRST.split())
    assert "Voice coding" in flat and "from your phone, Mac or browser" in flat
    assert "Google Chrome" in flat, "the call page is tested in Chrome only (issue #8): say so before the install"


def test_the_first_screen_has_one_install_line_per_platform():
    for needle in ("releases/latest/download/Pointe.dmg", "apps.apple.com/app/id6838678047",
                   "claude plugin marketplace add https://github.com/ballerine-io/pointe.git",
                   "curl -fsSLO https://eng.ballerine.com/pointe/install.sh"):
        assert needle in FIRST, needle


def test_the_badge_row_has_at_most_six_badges():
    assert 1 <= FIRST.count("img.shields.io") <= 6


def test_the_film_at_the_top_is_a_file_in_the_repository():
    """GitHub shows no player for a repository file this big, and its raw link downloads it: the poster links the
    website's copy, which is served as video/mp4 and plays with sound."""
    films = re.findall(r'href="https://eng\.ballerine\.com/pointe/(film/[^"]+\.mp4)"', FIRST)
    assert films and all((ROOT / "site" / "pointe" / f).is_file() for f in films), films
    posters = re.findall(r'(?:src|srcset)="(site/pointe/film/[^"]+\.jpg)"', FIRST)
    assert posters and all((ROOT / p).is_file() for p in posters), posters


def test_every_tool_in_the_compared_to_table_is_in_the_comparison_doc():
    table = _section("Compared to")
    cells = re.findall(r"^\| (\*\*.+?) \|", table, re.M)
    assert len(cells) >= 6, cells
    doc = (ROOT / "docs" / "comparison.md").read_text().replace("`", "")
    for cell in cells:
        name = cell.split("**")[1].replace("`", "")
        examples = [x.strip() for e in re.findall(r"\((.+?)\)", cell) for x in e.split(",") if x.strip() != "MIT"]
        assert name in doc or (examples and all(x in doc for x in examples)), cell
    assert "docs/comparison.md" in table


def test_limits_is_short_and_defines_its_words():
    limits = _section("Limits")
    assert len(re.findall(r"^- \*\*", limits, re.M)) <= 7, "the full list is docs/limits.md"
    for word in ("harness", "hub", "node"):
        assert f"*{word}*:" in limits, word
    assert "docs/limits.md" in limits


def test_the_readme_says_it_was_built_with_claude_code():
    assert "Built with Claude Code" in README


def test_no_em_dash_in_the_readme():
    assert "—" not in README
