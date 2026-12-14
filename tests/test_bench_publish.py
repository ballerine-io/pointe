"""The public benchmark pages (site/pointe/benchmarks/, docs/benchmarks/README.md and the landing page's measured
figures) are written by bench/publish.py from one release's committed results; none is edited by hand, and every
number on them is recomputed from the rows by bench/release_report.py."""

import importlib.util
import hashlib
import json
import re
from pathlib import Path

import pytest
from generated import same_as_generated  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# The report scores with the dialogue suite's harness; its module names (core, dialogues) are shared with the other
# harnesses, so the conftest hook enters this one before each test (tests/conv_suite.py).
CONV_SUITE = "dialogues"
RELEASES = sorted(p for p in (ROOT / "bench" / "results").glob("20??-??-??-v*") if (p / "manifest.json").exists())


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "bench" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_there_is_a_published_release():
    assert RELEASES, "bench/results/<date>-<tag>/ with a manifest.json"


@pytest.mark.slow
def test_the_summary_is_what_the_rows_give():
    release = RELEASES[-1]
    report = load("release_report")
    committed = (release / "summary.json").read_text()
    report.main(release)
    try:
        same_as_generated(committed, (release / "summary.json").read_text(), "run bench/release_report.py and commit summary.json", "summary.json")
    finally:
        (release / "summary.json").write_text(committed)


def test_every_page_matches_the_release():
    publish = load("publish")
    for path, text in publish.build(RELEASES[-1]).items():
        same_as_generated(path.read_text(), text, "run bench/publish.py", str(path.relative_to(ROOT)))
    # Digests, not the 2 MB themselves: with CI set pytest diffs two unequal byte strings whole, longer than 300 s.
    published, made = (publish.SITE / RELEASES[-1].name / "rows.tar.gz").read_bytes(), publish.tarball(RELEASES[-1])
    assert hashlib.sha256(published).hexdigest() == hashlib.sha256(made).hexdigest(), "rows.tar.gz is stale: run bench/publish.py"


def test_the_manifest_names_a_tag_and_its_commit():
    m = json.loads((RELEASES[-1] / "manifest.json").read_text())
    assert re.fullmatch(r"v\d+\.\d+\.\d+", m["release"]) and re.fullmatch(r"[0-9a-f]{40}", m["commit"])
    for key in ("date", "agent", "machine", "commands", "spend", "benchmarks"):
        assert m.get(key), key


def test_the_pages_name_the_baseline_and_label_model_judges_and_speech():
    page = (ROOT / "docs" / "benchmarks" / "README.md").read_text()
    for must in ("self-evaluation", "synthetic", "recorded people", "model judge", "not people's ratings",
                 "Where Pointe loses", "Withdrawn", "Raw results"):
        assert must in page, must


def test_the_withdrawn_runs_and_pages_are_not_in_the_tree():
    """The benchmarks of 2026-11-23 were withdrawn: their rows and pages are gone, and one page says what and why."""
    conv = ROOT / "bench" / "conversational"
    assert sorted(conv.glob("*/results/*-20261123-*")) == []
    assert sorted(conv.glob("*/*/RESULTS*.md")) == [conv / "routing" / "routing" / "RESULTS-pinned.md"]
    assert sorted(conv.glob("*/results/summary-*.json")) == []
    assert not (conv / "actions" / "results" / "voice_readable.json").exists()  # read only for those runs' builds
    withdrawn = ROOT / "docs" / "benchmarks" / "withdrawn" / "2026-11-23"
    assert [p.name for p in withdrawn.rglob("*")] == ["README.md"]


def test_every_relative_link_in_the_benchmark_docs_lands_on_a_file():
    pages = [ROOT / "docs" / "benchmarks.md", *(ROOT / "docs" / "benchmarks").rglob("*.md"),
             *(p for p in (ROOT / "bench").rglob("*.md") if "results" not in p.relative_to(ROOT / "bench").parts)]
    dead = []
    for page in pages:
        for target in re.findall(r"\]\(([^)\s]+)\)", page.read_text()):
            if re.match(r"[a-z]+:|#", target):
                continue
            if not (page.parent / target.split("#")[0]).exists():
                dead.append(f"{page.relative_to(ROOT)}: {target}")
    assert dead == []


def test_the_benchmark_pages_name_the_release_not_a_commit_hash():
    """The tag's commit is in the manifest; a page names the release, which a reader can find."""
    pages = [*(ROOT / "docs" / "benchmarks").rglob("*.md"), *(ROOT / "site" / "pointe" / "benchmarks").rglob("*.html")]
    for page in pages:
        hashes = [h for h in re.findall(r"\b[0-9a-f]{7,40}\b", page.read_text()) if re.search(r"[a-f]", h)]
        assert hashes == [], f"{page.relative_to(ROOT)}: {hashes}"


def test_the_run_commands_say_what_to_do_when_the_release_tag_is_not_there():
    """The commands name the tag they ran on; a clone without that tag gets a current release, with other numbers."""
    release = json.loads((RELEASES[-1] / "summary.json").read_text())["release"]
    for page in (ROOT / "docs" / "benchmarks" / "README.md", ROOT / "site" / "pointe" / "benchmarks" / "index.html"):
        text = " ".join(re.sub(r"<[^>]+>", "", page.read_text()).split())
        assert (f"if the {release} tag is not in your clone, use a current release in place of it, and expect other "
                "numbers") in text, page.relative_to(ROOT)
