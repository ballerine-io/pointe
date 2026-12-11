"""tools/public_hygiene.py: a line this public repository must not carry fails CI, and a product word that only looks like
one does not. Offline: a throwaway git repository in tmp_path.

uv run pytest -q tests/test_public_hygiene.py
"""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("public_hygiene", ROOT / "tools" / "public_hygiene.py")
hygiene = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hygiene)

PLANTED = [
    ("planning notes", "Evidence: research/run-1 in the launch kit."),
    ("planning notes", "The call's record (NEXT.md L10)."),
    ("planning notes", "<!-- FILM SLOT: goes here -->"),
    ("work-split letters", "the daemon side is Track C's"),
    ("work-split letters", "B2 review 3: the first line"),
    ("decision records", "Not in every report (owner decision)."),
    ("decision records", "Owner rule: a no from any voice denies"),
    ("decision records", "(\"Speaking speed added\", the owner's call 2026-11-25)"),
    ("local paths", "worktrees under ~/workspace/repo-wt"),
    ("local paths", "File \"/Users/jdoe/src/app.py\", line 3"),
    ("work email", "Signed-off-by: Someone <someone@ballerine.com>"),
    ("real session names", "Open ones not on the voice: ensemble-95"),
    ("personal names", 'agents.save_owner(state, "Alon")'),
    ("personal names", "the session in ~/peretz-shop"),
    ("commit hash", "Normal now waits 1.3 s (commit 756088c7)."),
    ("commit hash", "Line numbers are from `main` at `1b6e55b2`."),
    ("commit hash", "r14 sample b at bb36fafb: the model sent it to billing first"),
    ("commit hash", "the release was fixed in 3037f1a9"),
]

PRODUCT = [
    "A night shift's blocker is held the same way.",
    "Such an item is the owner's only: PEOPLE.offer is not called for it.",
    "a spoken yes is the owner's yes to that agent",
    "Write notes/plan.md and docs/retry-plan.md",
    "Report it to security@ballerine.com.",
    "tests use /Users/dana/shop and /Users/<you>/.claude-voice",
    "Pointe's rule: the lowest friction by default, with a stricter choice always there.",
    "func makeCoordinator() -> Reader { Reader() }",
    "Salon and Alonso are other words; so is Peretzky.",
    'ASSETS = {"model.onnx": "3f2a9c41d07be2153f2a9c41d07be2153f2a9c41d07be2153f2a9c41d07be215"}',
    "sha256 3f2a9c41d07be2153f2a9c41d07be215, the pinned model",
    "Line numbers are from main on 2026-11-27, after 0.10.2.",
    "in 2026 at 1300 hours, in deadbeef, at 12345678",
]


@pytest.mark.parametrize("rule,line", PLANTED)
def test_a_planted_line_is_named_with_its_rule(rule, line):
    hits = hygiene.scan_text("docs/x.md", line)
    assert hits and f"docs/x.md:1: {rule}:" in hits[0], hits


@pytest.mark.parametrize("line", PRODUCT)
def test_a_product_word_that_only_looks_like_one_passes(line):
    assert hygiene.scan_text("docs/x.md", line) == []


def test_recorded_model_output_may_say_the_owners_decision_but_not_a_local_path():
    said = "relaying this as the owner's decision, not as that typed approval"
    assert hygiene.scan_text("bench/results/raw/first_word.jsonl", said) == []
    assert hygiene.scan_text("bench/results/raw/first_word.jsonl", "cwd ~/workspace/shop")


def test_a_maintainers_name_in_a_test_is_named_too():
    assert hygiene.scan_text("tests/test_x.py", 'agents.save_owner(state, "Alon")') == [
        "tests/test_x.py:1: personal names: 'Alon'"]


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                           *args], cwd=repo, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.md").write_text("Pointe reads you the exact command before a yes counts.\n")
    git(tmp_path, "add", "a.md")
    git(tmp_path, "commit", "-q", "-m", "Docs: the read-out")
    monkeypatch.setattr(hygiene, "ROOT", tmp_path)
    return tmp_path


def test_the_check_is_red_on_a_planted_tracked_line_and_green_once_it_goes(repo, capsys):
    assert hygiene.main([]) == 0
    (repo / "b.py").write_text("# the evidence is in the launch kit\n")
    assert hygiene.main([]) == 0, "an untracked file is not the repository's yet"
    git(repo, "add", "b.py")
    assert hygiene.main([]) == 1
    assert "b.py:1: planning notes:" in capsys.readouterr().out
    git(repo, "rm", "-q", "--cached", "b.py")
    assert hygiene.main([]) == 0


def test_the_check_is_red_on_a_planted_commit_message_in_the_range(repo, capsys):
    git(repo, "commit", "-q", "--allow-empty", "-m", "Fix the read-out\n\nThe owner's decision, 2026-12-01.")
    assert hygiene.main(["--messages", "HEAD~1..HEAD"]) == 1
    assert "decision records" in capsys.readouterr().out
    git(repo, "commit", "-q", "--allow-empty", "-m", "Fix the read-out\n\nA yes counts only after the full read-out.")
    assert hygiene.main(["--messages", "HEAD~1..HEAD"]) == 0


def test_a_commit_trailer_may_name_its_author_but_not_with_a_work_email(repo, capsys):
    trailers = ("Co-Authored-By: Claude <noreply@anthropic.com>\n"
                "Signed-off-by: Alon Peretz <8467965+alonp99@users.noreply.github.com>")
    body = f"Fix the read-out\n\nA yes counts after the read-out.\n\n{trailers}"
    git(repo, "commit", "-q", "--allow-empty", "-m", body)
    assert hygiene.main(["--messages", "HEAD~1..HEAD"]) == 0, capsys.readouterr().out
    body = "Fix the read-out\n\nSigned-off-by: Alon Peretz <alon@ballerine.com>"
    git(repo, "commit", "-q", "--allow-empty", "-m", body)
    assert hygiene.main(["--messages", "HEAD~1..HEAD"]) == 1
    out = capsys.readouterr().out
    assert "work email" in out and "personal names" not in out, out
    git(repo, "commit", "-q", "--allow-empty", "-m", "Fix the read-out\n\nAlon heard it twice.")
    assert hygiene.main(["--messages", "HEAD~1..HEAD"]) == 1, "only a trailer line may carry the name"
    assert "personal names" in capsys.readouterr().out
    assert hygiene.scan_text("docs/x.md", trailers.splitlines()[1]), "a file is not a commit's trailer"


def test_this_repository_is_clean():
    assert hygiene.scan_tree() == []
