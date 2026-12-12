#!/usr/bin/env -S python3 -I
"""This repository is public: no planning notes, decision records, maintainers' names, hashes of commits it does not
have or paths from a developer's machine in its files or commit messages. CI runs this on every push
(.github/workflows/test.yml, job `hygiene`).

    python3 -I tools/public_hygiene.py                    every tracked text file; exit 1 and name each hit
    python3 -I tools/public_hygiene.py --messages A..B    also the commit messages in that range

A hit names the file, the line and the rule. A product word that only looks like a rule (the Night Shift feature, the
person who owns a Mac) is not matched: the rules below are narrow on purpose. A legitimate line a rule still matches
goes in ALLOW with its reason, never by loosening the rule.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Invented people in tests and fixtures, and placeholders in docs: /Users/<one of these>/ is no machine's path.
INVENTED_HOMES = ("mira", "sam", "dana", "me", "u", "x", "someone", "other", "you", "alice", "bob", "test", "runner",
                  "dev", "user", "a")

# The words that cite a commit before its hash.
HASH_LEADS = r"commits?:?|at|in|since|by|from|see|build|sha|rev"
# A short hash (7 to 12) or a full one (40), the whole token: a 16- or 64-letter fingerprint or pin, or a uuid's first
# part, is not one. It needs two digits and a letter ("in deadbeef", "at 12345678", "in face2face" pass), and a number
# such as 1e100000 is not one either.
HASH = (r"(?=(?:[a-f]*[0-9]){2})(?=[0-9]*[a-f])(?![0-9]+e[0-9]+(?![\w-]))"
        r"(?:[0-9a-f]{40}|[0-9a-f]{7,12})(?![\w-])")

RULES = {
    "planning notes": re.compile(r"(?i:launch[- ]kit|\blaunch (?:film|release item)\b|\bShow HN\b|\bgo/no-go\b"
                                 r"|\b12-15 tag\b|\bpre-launch\b)|(?<![\w-])(?:NEXT|PLAN|LEDGER)\.md\b|COMMON-RULES"
                                 r"|COVERAGE-AUDIT|FILM SLOT"),
    "work-split letters": re.compile(r"\b[Tt]racks? [A-K]\d?\b|\btrack-[a-k]-\w+|\b[Bb]rief \d+\b|\bPLAN \d+(?:\.\d+)*\b"
                                     r"|\b[A-K]\d(?:'s)? (?:review|inbox|Needs you)\b|\bk-hold\b|\bdevice-checklist\b"),
    "decision records": re.compile(r"\bowner(?:'s)? (?:decision|rule|feedback)s?\b|\bthe coordinator\b|\bcoordinator's\b"
                                   r"|\breviewer said\b|\bdecided in review\b|\bowner's call \d{4}-|\bpreview the owner approved\b",
                                   re.I),
    "local paths": re.compile(r"~/workspace\b|claude-voice-wt|alonperetz|/home/alon\b"
                              r"|/Users/(?!(?:" + "|".join(INVENTED_HOMES) + r")\b)[a-z][\w.-]*/", re.I),
    "work email": re.compile(r"\b[\w.+-]+@ballerine\.com\b(?<!\bsecurity@ballerine\.com)", re.I),
    "real session names": re.compile(r"\bensemble-[0-9a-f]{2}\b", re.I),
    "personal names": re.compile(r"\balon\b|\bperetz\b", re.I),
    # A commit cited by its hash: the history before this repository went public is not in it, so such a hash opens
    # nothing. Say the version or the date. The rule is HASH_LEADS then a hash, or a hash in parentheses.
    "commit hash": re.compile(r"(?i:\b(?:" + HASH_LEADS + r"))\s+`?" + HASH + r"|\(`?" + HASH + r"`?\)"),
}

# A commit message's "<Key>-by: " trailers (Signed-off-by, Co-Authored-By, Reviewed-by...) name a person: the
# personal-name rule skips them there (the work-email rule does not).
TRAILER = re.compile(r"[A-Z][A-Za-z-]*-[Bb]y: ")
# Whole lines git writes into a message (`git cherry-pick -x`, `git revert`): the commit-hash rule skips them there.
GIT_WRITES = re.compile(r"\(cherry picked from commit [0-9a-f]{40}\)|This reverts commit [0-9a-f]{40}\.")

# (path or folder/, rule, why): exempt from that rule.
ALLOW = [
    ("tools/public_hygiene.py", "*", "the rules themselves"),
    ("tests/test_public_hygiene.py", "*", "plants each rule's words to prove it fires"),
    # What the voice model said and wrote in bench runs: "the owner" there is the person who owns the Mac.
    ("bench/results/", "decision records", "recorded model output"),
    ("bench/conversational/routing/results/", "decision records", "recorded model output"),
    # Another repository's commit, which does open there.
    ("THIRD_PARTY.md", "commit hash", "the font repositories' commits the bundled files come from"),
    ("pointe/harnesses/opencode.py", "commit hash", "the OpenCode source the harness was checked against"),
    ("docs/design/turn-taking.md", "commit hash", "the turn model's upstream commit"),
    ("bench/conversational/actions/voices.toml", "commit hash", "the Kokoro MLX revision on Hugging Face"),
    # Not a commit: the git tree of the pointe/ folder each run measured, as the rows record it (bench/fleet/report.py).
    ("bench/fleet/RESULTS.md", "commit hash", "the fleet benchmark's key for the code each run measured"),
    # Invented commits in made-up material.
    ("evals/scenarios/long-reports-1.md", "commit hash", "a scenario's invented team and repository"),
    ("tests/test_night_shift.py", "commit hash", "an invented agent's DONE line"),
]


def allowed(path: str, rule: str) -> bool:
    return any((path == p or p.endswith("/") and path.startswith(p)) and r in ("*", rule) for p, r, _ in ALLOW)


def scan_text(name: str, text: str, message: bool = False) -> list[str]:
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        trailer = message and TRAILER.match(line)
        git_wrote = message and GIT_WRITES.fullmatch(line)
        for rule, rx in RULES.items():
            m = not (trailer and rule == "personal names" or git_wrote and rule == "commit hash") and rx.search(line)
            if m and not allowed(name, rule):
                hits.append(f"{name}:{n}: {rule}: {m.group(0)!r}")
    return hits


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def scan_tree() -> list[str]:
    hits = []
    for name in tracked():
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue  # binary
        hits += scan_text(name, data.decode("utf-8", "replace"))
    return hits


def scan_messages(span: str) -> list[str]:
    out = subprocess.run(["git", "log", "--format=%H%x00%B%x01", span], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout
    hits = []
    for entry in filter(str.strip, out.split("\x01")):
        sha, body = entry.strip().split("\0", 1)
        hits += scan_text(f"commit {sha[:10]}", body, message=True)
    return hits


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--messages", metavar="RANGE", help="also scan the commit messages in this git range")
    args = ap.parse_args(argv)
    hits = scan_tree() + (scan_messages(args.messages) if args.messages else [])
    for h in hits:
        print(h)
    if hits:
        print(f"{len(hits)} line(s) this public repository must not carry (tools/public_hygiene.py)", file=sys.stderr)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
