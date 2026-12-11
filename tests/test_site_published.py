"""What the site publishes: Cloudflare Pages uploads the whole site/ folder, so every file in it is public. The release
procedure is a maintainer's and stays off the site; a visitor gets a short page on how releases are made."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"

spec = importlib.util.spec_from_file_location("build_docs", ROOT / "tools" / "build_docs.py")
build_docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_docs)


def redirects() -> set[tuple[str, ...]]:
    return {tuple(line.split()) for line in (SITE / "_redirects").read_text().splitlines()
            if line.strip() and not line.startswith("#")}


def test_the_release_procedure_is_not_on_the_site():
    assert not (ROOT / "docs" / "releasing.md").exists()
    assert not (SITE / "pointe" / "docs" / "releasing").exists()
    assert not [p for p in build_docs.pages() if "releasing" in p]
    assert "docs/releases.md" in build_docs.pages()


def test_the_old_release_address_redirects_to_how_releases_are_made():
    for old in ("/pointe/docs/releasing", "/pointe/docs/releasing/"):
        assert (old, "/pointe/docs/releases/", "301") in redirects(), old
    assert (SITE / "pointe" / "docs" / "releases" / "index.html").is_file()


def test_how_releases_are_made_names_no_signing_or_hosting_detail():
    text = (ROOT / "docs" / "releases.md").read_text()
    assert text.startswith("# How releases are made\n")
    for word in ("pages.dev", "Route 53", "Cloudflare", "keychain", "secrets.", "_P12", "notary profile"):
        assert word.lower() not in text.lower(), word
    assert not re.search(r"\([A-Z0-9]{10}\)", text), "an Apple team id"


def test_no_shell_script_is_published():
    """The deploy script and any other tool live outside site/: the upload would serve them. One exception: the deploy
    copies the repository's install.sh to site/pointe/install.sh (gitignored), served on purpose."""
    served = {SITE / "pointe" / "install.sh"}
    scripts = [p.relative_to(ROOT) for p in SITE.rglob("*") if p.is_file() and p not in served
               and (p.suffix == ".sh" or p.read_bytes()[:2] == b"#!")]
    assert not scripts, scripts
    assert (ROOT / "tools" / "deploy_site.sh").is_file()
