"""The light/dark theme on every page of the site, from one place.

Each page gets the trademark line at its foot (TRADEMARKS), and, in its <head> before the first stylesheet, a three-line script that sets <html data-theme> from the
visitor's stored choice, else the system's, so a stored choice never flashes the other theme; a toggle button in its
header, before the GitHub link; its wordmark as one image per theme; and site/pointe/theme.js, which runs the button.
The CSS keys dark to the attribute, with the system as the fallback when scripts do not run (style.css, pages.css).

The page generators (tools/build_docs.py, tools/roadmap.py, bench/publish.py) call apply() on what they write; the
hand-written pages carry the same markup, and --check finds any page that does not.

    python3 tools/site_theme.py            put the theme on the hand-written pages
    python3 tools/site_theme.py --all      the same on every page, the generated ones too
    python3 tools/site_theme.py --check    exit 1 if a page of the site lacks it
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
HAND = ["index.html", "pointe/index.html", "pointe/features/index.html", "pointe/contribute/index.html"]

HEAD = """<script>
  // The theme: the visitor's choice from the toggle, else the system's, set before the CSS paints (tools/site_theme.py).
  (() => { let t = null; try { t = localStorage.getItem('pointe-theme'); } catch (e) {}
    document.documentElement.dataset.theme = t === 'light' || t === 'dark' ? t
      : (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'); })();
</script>
"""
BUTTON = ('<button type="button" class="theme-btn" data-theme-toggle aria-pressed="false" aria-label="Dark theme" '
          'title="Dark theme"><svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><circle cx="8" cy="8" r="6.25" '
          'fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M8 1.75a6.25 6.25 0 0 1 0 12.5z" '
          'fill="currentColor"/></svg></button>')
WORDMARK = re.compile(r'<picture><source srcset="([^"]*)brand/lockup-small-on-dark\.svg" media="\(prefers-color-scheme: dark\)">'
                      r'<img src="[^"]*brand/lockup-small\.svg" width="112" height="32" alt="Pointe"></picture>')


TRADEMARKS = ("Claude, Codex, OpenCode, OpenClaw, Hermes, Soniox, ElevenLabs, Gemini, Tailscale, Twingate and other names "
              "and logos are trademarks of their owners, used only to show compatibility. Pointe is an independent "
              "open-source project and is not affiliated with, sponsored by or endorsed by them.")


def _trademarks(html: str) -> str:
    """The trademark line at the foot of the page, in the page's own column: before </footer>, or before </main> on a
    page with no footer."""
    if TRADEMARKS in html:
        return html
    wrap = "pg-wrap" if "pages.css" in html.split("</head>", 1)[0] else "page"
    line = f'<div class="{wrap}"><p class="tm-note">{TRADEMARKS}</p></div>\n'
    end = "</footer>" if "</footer>" in html else "</main>"
    i = html.rindex(end)
    return html[:i] + line + html[i:]


def _up(html: str) -> str:
    """The path from the page to site/pointe/, read from its stylesheet link."""
    m = re.search(r'<link rel="stylesheet" href="([^"]*?)style\.css">', html)
    if not m:
        raise ValueError("a page of the site without style.css")
    return m.group(1)


def apply(html: str) -> str:
    """The page with the theme's head script, toggle, per-theme wordmark, theme.js and the trademark line. Idempotent."""
    up = _up(html)
    html = _trademarks(html)
    if "localStorage.getItem('pointe-theme')" not in html.split("</head>", 1)[0]:
        i = html.index('<link rel="stylesheet"')
        html = html[:i] + HEAD + html[i:]
    html = WORDMARK.sub(lambda m: (f'<picture><img class="th-l" src="{m.group(1)}brand/lockup-small.svg" width="112" height="32" alt="Pointe">'
                                   f'<img class="th-d" src="{m.group(1)}brand/lockup-small-on-dark.svg" width="112" height="32" alt="Pointe"></picture>'), html)
    if "data-theme-toggle" not in html:
        m = re.search(r'\n(\s*)<a class="(?:pg-gh|gh)"', html)
        if m:
            html = html[:m.start()] + f"\n{m.group(1)}{BUTTON}" + html[m.start():]
    script = f'<script src="{up}theme.js" defer></script>'
    if script not in html:
        i = html.rindex("</body>")
        html = html[:i] + script + "\n" + html[i:]
    return html


def pages() -> list[Path]:
    """Every page of the site that loads style.css."""
    return sorted(p for p in SITE.rglob("index.html") if 'style.css"' in p.read_text())


def missing(path: Path) -> list[str]:
    html = path.read_text()
    head = html.split("</head>", 1)[0]
    lacks = []
    if "localStorage.getItem('pointe-theme')" not in head or head.index("localStorage.getItem('pointe-theme')") > head.index('<link rel="stylesheet"'):
        lacks.append("the head script before the stylesheet")
    if f'<script src="{_up(html)}theme.js" defer></script>' not in html:
        lacks.append("theme.js")
    if ('class="pg-gh"' in html or 'class="gh"' in html) and "data-theme-toggle" not in html:
        lacks.append("the toggle")
    if WORDMARK.search(html):
        lacks.append("a wordmark per theme")
    if TRADEMARKS not in html:
        lacks.append("the trademark line")
    return lacks


if __name__ == "__main__":
    if "--check" in sys.argv:
        bad = {str(p.relative_to(ROOT)): m for p in pages() if (m := missing(p))}
        for page, lacks in bad.items():
            print(f"{page}: lacks {', '.join(lacks)}", file=sys.stderr)
        sys.exit(1 if bad else 0)
    for path in pages() if "--all" in sys.argv else [SITE / rel for rel in HAND]:
        path.write_text(apply(path.read_text()))
        print("wrote", path.relative_to(ROOT))
