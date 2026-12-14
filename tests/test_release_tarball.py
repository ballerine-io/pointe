"""What the release tarball holds. install.sh and `pointe update` install `git archive` of the tag
(tools/release_tarball.py build), less what .gitattributes marks export-ignore: what no installed copy runs or reads.
Everything a person runs stays: the daemon and its page, the commands, the installer, the hooks, the plugin, the apps
(`pointe apps` builds them from source), and the docs the daemon reads. The Claude Code plugin is a clone of the
repository and still has all of it. Offline: `git archive` of HEAD into a temporary folder.

uv run --locked pytest -q tests/test_release_tarball.py
"""

import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import release_tarball  # noqa: E402

# What no installed copy runs or reads: the tests and CI, instructions for coding assistants, design records,
# the App Store material, withdrawn benchmark pages, and the maintainers' release and recording tools.
LEFT_OUT = ("bench/", "evals/", "site/", "tests/", ".github/", "CLAUDE.md", "AGENTS.md", "docs/design/", "docs/ios/",
            "docs/benchmarks/withdrawn/", "tools/release", "tools/release_secrets.sh", "tools/releasekit/",
            "tools/demo-video/", "tools/stop_gap.py", "tools/security_review.sh")

# What runs, and what it reads: footprint reads the egress list; the page and the apps link the phone, Mac app and
# privacy docs (on GitHub, but a copy stays with the release).
KEPT = ("install.sh", "pyproject.toml", "uv.lock", ".claude-plugin/plugin.json", "bin/pointe", "bin/voice-daemon",
        "bin/install-uv", "pointe/daemon.py", "pointe/ui.html", "pointe/BUILD", "hooks/hooks.json",
        "plugin/commands/setup.md", "channel/package.json", "apps/PointeKit/Package.swift",
        "apps/macos/tools/make_project.py", "apps/ios/Pointe.xcodeproj/project.pbxproj",
        "docs/security/egress-allowlist.txt", "docs/phone/wifi.md", "docs/mac-app.md", "PRIVACY.md", "README.md",
        "tools/release_tarball.py")


def _shipped(tmp_path) -> set[str]:
    """The paths in `git archive` of HEAD, with the attributes of the working tree (so a rule is tested before it is
    committed). release_tarball.build archives a tag the same way."""
    archive = tmp_path / "head.tar"
    subprocess.run(["git", "-C", str(ROOT), "archive", "--worktree-attributes", "--format=tar", "-o", str(archive), "HEAD"],
                   check=True)
    with tarfile.open(archive) as tar:
        return {m.name for m in tar.getmembers() if m.isfile() or m.issym()}


def _left_out(path: str, rule: str) -> bool:
    return path == rule or (rule.endswith("/") and path.startswith(rule))


def test_the_release_tarball_leaves_out_what_no_installed_copy_runs(tmp_path):
    shipped = _shipped(tmp_path)
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True, capture_output=True, text=True).stdout.split("\0")
    for rule in LEFT_OUT:
        assert [p for p in tracked if _left_out(p, rule)], f"{rule}: nothing in the repository is there, so the rule is not tested"
        assert not [p for p in shipped if _left_out(p, rule)], f"{rule} is in the release tarball"


def test_the_release_tarball_keeps_what_runs(tmp_path):
    shipped = _shipped(tmp_path)
    assert [p for p in KEPT if p not in shipped] == []
    for folder in ("pointe/", "bin/", "hooks/", "plugin/", "apps/"):
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", folder], check=True, capture_output=True,
                                 text=True).stdout.split("\0")
        assert {p for p in tracked if p} <= shipped, f"part of {folder} is left out of the release tarball"


def test_a_new_file_under_a_left_out_folder_is_left_out_too():
    """The rule is the folder's, not a list of today's files. tools/release is the one file of that name."""
    paths = ["tests/test_new.py", ".github/workflows/new.yml", "docs/design/new.md", "docs/ios/new.md",
             "tools/releasekit/new.py", "tools/demo-video/new.py", "tools/release", "tools/release_tarball.py",
             "tools/release_new.py", "docs/new.md"]
    out = subprocess.run(["git", "-C", str(ROOT), "check-attr", "-z", "--stdin", "export-ignore"],
                         input="\0".join(paths).encode(), check=True, capture_output=True).stdout.decode().split("\0")
    ignored = {out[i] for i in range(0, len(out) - 2, 3) if out[i + 2] == "set"}
    assert ignored == set(paths[:7])


def test_the_test_release_leaves_out_the_same(tmp_path):
    """release_tarball.worktree, the test release install tests and CI's clean install use, follows the same rules."""
    archive = release_tarball.worktree(tmp_path, "9.9.9")
    with tarfile.open(archive) as tar:
        shipped = {m.name.split("/", 1)[1] for m in tar.getmembers() if "/" in m.name}
    assert not [p for p in shipped if any(_left_out(p, rule) for rule in LEFT_OUT)]
    assert [p for p in KEPT if p not in shipped] == []
