"""tools/release: the rules each release-time failure taught, held in code. Nothing here reaches
GitHub, Apple or the site: those calls are replaced at the seam (releasekit.github, releasekit.core.sh)."""

import json
import os
import re
import socket
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import conftest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from releasekit import bump, core, github, notes, preflight, steps  # noqa: E402
from releasekit.core import Ctx, Fail, Lock, State, Step, Stop  # noqa: E402

VERSION_FILES = [".claude-plugin/plugin.json", "pyproject.toml", "apps/ios/Pointe.xcodeproj/project.pbxproj",
                 "apps/macos/tools/make_project.py", "CHANGELOG.md"]


def ctx_for(tmp_path, dry=False, **args) -> Ctx:
    return Ctx(root=ROOT, version="9.9.9", dry_run=dry, state=State(tmp_path / "state.json"), work=tmp_path, tree=tmp_path / "tree",
               args=type("A", (), args)())


# ---------- the version commit ----------

def test_the_bump_moves_every_version_together_and_raises_both_builds(tmp_path, monkeypatch):
    for f in VERSION_FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, tmp_path / f)
    monkeypatch.setattr(bump, "sh", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))  # uv lock, make_project.py, site_version.py: not under test here
    old = bump.current(tmp_path)
    new = bump.next_versions(old)["minor"]
    pbx = (tmp_path / VERSION_FILES[2]).read_text()
    ios_before = int(pbx.split("CURRENT_PROJECT_VERSION = ")[1].split(";")[0])
    got = bump.bump(tmp_path, new, "Talk to two machines at once", date="2026-12-01")
    assert json.loads((tmp_path / ".claude-plugin/plugin.json").read_text())["version"] == new
    assert f'version = "{new}"' in (tmp_path / "pyproject.toml").read_text()
    pbx = (tmp_path / VERSION_FILES[2]).read_text()
    assert set(re.findall(r"MARKETING_VERSION = ([0-9.]+);", pbx)) == {new}
    assert set(re.findall(r"CURRENT_PROJECT_VERSION = (\d+);", pbx)) == {str(ios_before + 1)} == {str(got["ios_build"])}
    assert f'VERSION, BUILD = "{new}", "{got["mac_build"]}"' in (tmp_path / VERSION_FILES[3]).read_text()
    assert f"- **{new}** (2026-12-01, beta): Talk to two machines at once" in (tmp_path / "CHANGELOG.md").read_text()
    with pytest.raises(Fail, match="not newer"):
        bump.bump(tmp_path, old, "again")


def test_unreleased_entries_fold_into_the_version_line_and_shipped_ones_are_dropped():
    text = "\n".join(["# Changelog", "", "## 0.9 (beta)", "",
                      "- **Unreleased** (beta): Machines say which side to update", "", "  The detail of it.",
                      "- **Unreleased** (beta): New sessions skip prompts", "  continued", "",
                      "- **0.9.0** (2026-11-26, beta): Linux hub", ""])
    out = bump.fold_changelog(text, "- **0.10.0** (2026-11-27, beta): Many machines", ["- **Unreleased** (beta): New sessions skip prompts"])
    assert "Unreleased" not in out
    assert out.index("- **0.10.0**") < out.index("What is in it:") < out.index("  - Machines say which side to update") < out.index("- **0.9.0**")
    assert "    The detail of it." in out and "New sessions skip prompts" not in out


def test_the_summary_never_says_beta_because_it_becomes_the_app_stores_whats_new(tmp_path):
    ctx = ctx_for(tmp_path, summary="The beta gets faster")
    with pytest.raises(Fail, match="beta"):
        steps.version_commit(ctx)


# ---------- the gates ----------

def run(workflow, status="completed", conclusion="success", sha="a" * 40, ref="main", event="push", at="2026-11-26T10:00:00Z"):
    return {"workflowName": workflow, "status": status, "conclusion": conclusion, "headSha": sha, "headBranch": ref, "event": event,
            "createdAt": at, "url": f"https://github.com/x/{workflow}"}


def test_a_ui_run_cancelled_by_a_newer_push_says_nothing_and_a_dispatch_does_not_count():
    found = [run("ui", conclusion="cancelled", at="2026-11-26T12:00:00Z"), run("ui", event="workflow_dispatch", conclusion="failure", at="2026-11-26T11:00:00Z"),
             run("ui", conclusion="success", at="2026-11-26T09:00:00Z")]
    assert github.verdict(found, "ui", skip_cancelled=True)[0] == "success"
    assert github.verdict(found, "ui")[0] == "failure"  # on a tag nothing may be cancelled: a cancelled run is not green
    assert github.verdict([run("test", status="in_progress", conclusion="")], "test")[0] == "pending"
    still = [run("ui", status="in_progress", conclusion="", at="2026-11-26T13:00:00Z")] + found
    assert github.verdict(still, "ui", skip_cancelled=True, finished=True)[0] == "success"  # main's ui: the newest finished run
    assert github.verdict([run("test", sha="b" * 40)], "test", sha="a" * 40)[0] == "missing"
    assert github.verdict([run("ui", ref="v1.0.0"), run("ui", ref="main", conclusion="failure")], "ui", ref="v1.0.0")[0] == "success"


def test_a_red_main_stops_the_line(monkeypatch):
    monkeypatch.setattr(github, "main_state", lambda: {"head": ("c" * 40, None), "test": ("failure", run("test", conclusion="failure")),
                                                       "apps": ("success", run("apps")), "ui": ("success", run("ui"))})
    with pytest.raises(Fail, match="main is red"):
        preflight.ci_main()
    monkeypatch.setattr(github, "main_state", lambda: {"head": ("c" * 40, None), "test": ("success", run("test")),
                                                       "apps": ("success", run("apps")), "ui": ("failure", run("ui", conclusion="failure"))})
    assert "the tag's ui run gates" in preflight.ci_main()  # ui on main is reported: the tag's run is the gate


def test_a_failed_full_ui_run_since_the_last_release_stops_the_line_until_a_newer_full_run_is_green(monkeypatch):
    """0.12.5: the nightly full ui run of 2026-12-02, on an ancestor of the cut, failed mac-smoke; the push runs on main (the
    fast tier, which skips mac-smoke) were green, so the cut went ahead and the tag's own ui run failed the same way."""
    def full(sha, at, conclusion, smoke="success", event="schedule", ref="main"):
        r = run("ui", conclusion=conclusion, sha=sha, ref=ref, event=event, at=at)
        r["jobs"] = [{"name": "ios-ui", "conclusion": "success"}, {"name": "mac-xcuitest", "conclusion": "success"},
                     {"name": "mac-smoke", "conclusion": smoke}]
        return r
    ours = {"a" * 40, "b" * 40, "c" * 40}  # ancestors of main's head since the last release; "d" is another branch
    order = ["a" * 40, "b" * 40, "c" * 40]  # a, then b, then c on main

    def descends(sha, of):
        return order.index(sha) >= order.index(of)
    night = full("a" * 40, "2026-12-02T01:47:00Z", "failure", smoke="failure")
    fast = full("b" * 40, "2026-12-02T09:00:00Z", "success", smoke="skipped", event="push")  # the push tier: not full
    elsewhere = full("d" * 40, "2026-12-02T10:00:00Z", "success", event="workflow_dispatch", ref="ui-check")
    problem = preflight.full_ui_gate([night, fast, elsewhere], lambda sha: sha in ours, descends)
    assert problem and night["url"] in problem and "mac-smoke" in problem and "aaaaaaaa" in problem
    later = full("c" * 40, "2026-12-02T12:00:00Z", "success", event="workflow_dispatch", ref="ui-check-fix")
    assert preflight.full_ui_gate([later, night, fast], lambda sha: sha in ours, descends) is None
    older_green = full("a" * 40, "2026-12-02T00:30:00Z", "success")  # green before the failure: it does not clear it
    assert preflight.full_ui_gate([night, older_green], lambda sha: sha in ours, descends)
    assert preflight.full_ui_gate([fast], lambda sha: sha in ours, descends) is None  # no full run since the release: the tag's run gates


def test_the_preflight_reads_full_ui_runs_on_mains_ancestors_since_the_release(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True, env=env).stdout.strip()

    git("init", "-q")
    shas = []
    for name in ("released", "a", "head"):
        git("commit", "-q", "--allow-empty", "-m", name)
        shas.append(git("rev-parse", "HEAD"))
        if name == "released":
            git("tag", "v1.0.0")
    released, a, head = shas
    monkeypatch.setattr(github, "main_state", lambda: {"head": (head, None), "test": ("success", run("test", sha=head)),
                                                       "apps": ("success", run("apps", sha=head)), "ui": ("success", run("ui", sha=head))})
    def failed_on(sha):
        r = run("ui", conclusion="failure", sha=sha, event="schedule")
        r["jobs"] = [{"name": "mac-smoke", "conclusion": "failure"}]
        return r
    monkeypatch.setattr(github, "ui_runs_with_jobs", lambda keep: [r for r in (failed_on(a), failed_on(released)) if keep(r["headSha"])])
    with pytest.raises(Fail, match="mac-smoke"):
        preflight.ci_main(repo, "v1.0.0")
    monkeypatch.setattr(github, "ui_runs_with_jobs", lambda keep: [r for r in (failed_on(released),) if keep(r["headSha"])])
    assert "test green" in preflight.ci_main(repo, "v1.0.0"), "the release's own commit is before this release's changes"


def test_half_done_work_is_refused(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}

    def git(*a):
        subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, env=env)

    git("init", "-q")
    (repo / "a.txt").write_text("one\n")
    git("add", "."), git("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    (repo / "CHANGELOG.md").write_text("- **1.0.0** (x): y\n")
    git("add", "."), git("commit", "-q", "-m", "Clean subject")
    assert "no WIP" in preflight.wip(repo, base)
    (repo / "b.txt").write_text("half " + preflight.WIP_MARK + "\n")
    git("add", "."), git("commit", "-q", "-m", "WIP: the new screen")
    with pytest.raises(Fail) as e:
        preflight.wip(repo, base)
    assert "WIP: the new screen" in str(e.value) and "b.txt" in str(e.value)


def test_the_version_commit_adds_the_skew_matrix_entry_when_main_has_none(tmp_path):
    (tmp_path / "tests/fixtures").mkdir(parents=True)
    fixture = tmp_path / preflight.SKEW_FIXTURE
    data = {"what": "x", "releases": [{"release": "0.9.0", "requests": [1]}, {"release": "0.10.0", "requests": [2, 3]}]}
    fixture.write_text(json.dumps(data, indent=1) + "\n")
    assert "has an entry for 0.10.0" in preflight.skew_entry(tmp_path, "0.10.0")
    assert "copies 0.10.0's" in preflight.skew_entry(tmp_path, "0.10.1")
    assert "added" in bump.add_skew_entry(tmp_path, "0.10.1")
    assert json.loads(fixture.read_text())["releases"][-1] == {"release": "0.10.1", "requests": [2, 3]}
    assert "has 0.10.1" in bump.add_skew_entry(tmp_path, "0.10.1")  # once only


# ---------- publishing ----------

def test_the_site_never_pins_a_prerelease(tmp_path, monkeypatch):
    """0.9.0: install.sh on the site pinned 0.9.0 while it was a prerelease and 0.8.7 was Latest."""
    installer = tmp_path / "install.sh"
    installer.write_text('POINTE_VERSION="0.9.0"\nPOINTE_SHA256="' + "a" * 64 + '"\n')
    page = "<p>Pointe 0.9.0 · macOS 15+ · 4.6 MB</p>".encode()
    answers = {steps.LIVE: (200, page), steps.LIVE + "install.sh": (200, installer.read_bytes()), github.LATEST_DMG: (200, b"dmg")}
    monkeypatch.setattr(github, "anonymous", lambda url, *a, **k: answers[url])
    monkeypatch.setattr(github, "latest", lambda: {"tagName": "v0.8.7"})
    problems = steps.live_checks("0.9.0", "a" * 64, installer, "4.6 MB")
    assert any("never pin a prerelease" in p for p in problems)
    monkeypatch.setattr(github, "latest", lambda: {"tagName": "v0.9.0"})
    assert steps.live_checks("0.9.0", "a" * 64, installer, "4.6 MB") == []


def test_the_site_waits_for_the_owner_when_hand_written_pages_changed_since_its_last_production_deploy(tmp_path, monkeypatch):
    """0.12.1: hand-written pages changed in 0.12.0, whose site waited for the owner and was never deployed. 0.12.1
    compared against the 0.12.0 tag, saw only generated changes and deployed production without his look. The baseline
    is the last release whose site was deployed; with no record of one, hand-written changes count as present."""
    repo = tmp_path / "tree"
    repo.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True, env=env).stdout.strip()

    def commit(path, text, tag=None):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
        git("add", "."), git("commit", "-q", "-m", path)
        if tag:
            git("tag", tag)

    git("init", "-q")
    commit("site/pointe/index.html", "<h1>Pointe</h1>\n", "v1.0.0")
    commit("site/pointe/index.html", "<h1>Pointe, on every platform</h1>\n", "v1.1.0")  # the owner never saw this live
    commit("site/pointe/docs/a/index.html", "generated\n")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    home = tmp_path / "pointe-release"
    for version, site_status in (("1.0.0", "done"), ("1.1.0", "waiting")):
        State(home / version / "state.json").mark("publish.site", site_status)
    ctx = Ctx(root=ROOT, version="1.2.0", dry_run=False, state=State(home / "1.2.0" / "state.json"), work=home / "1.2.0",
              tree=repo, args=type("A", (), {})())
    ctx.state.set(previous="v1.1.0")
    deploys = []
    real_sh = steps.sh
    monkeypatch.setattr(steps, "sh", lambda cmd, *a, **k: deploys.append(cmd[1:]) or subprocess.CompletedProcess(cmd, 0, "", "")
                        if cmd[0] in ("tools/deploy_site.sh", "python3") else real_sh(cmd, *a, **k))
    monkeypatch.setattr(steps, "fetch", lambda ctx: None)
    monkeypatch.setattr(steps.creds, "wrangler", lambda: steps.creds.Probe("wrangler", True, "signed in"))

    with pytest.raises(Stop) as e:
        steps.site(ctx)
    assert e.value.waiting and "site/pointe/index.html" in e.value.why
    assert [d for d in deploys if d[:1] != ["tools/roadmap.py"]] == [["rel-1-2-0"]], "a preview only, never production"

    State(home / "1.0.0" / "state.json").mark("publish.site", "waiting")  # no release on this clone deployed the site
    ctx.state.set(preview=None)
    with pytest.raises(Stop) as e:
        steps.site(ctx)
    assert e.value.waiting and "no record" in e.value.why

    State(home / "1.1.0" / "state.json").mark("publish.site", "done")
    State(home / "1.1.0" / "state.json").set(site_deployed_from=git("rev-parse", "HEAD~1"))
    deploys.clear()
    assert "only generated changes" in steps.site(ctx)
    assert [] in deploys, "production"
    assert ctx.state.fact("site_deployed_from") == git("rev-parse", "HEAD")


def test_a_changed_image_on_the_site_counts_as_hand_written_and_does_not_stop_the_release(tmp_path):
    """0.13.1's site step stopped on UnicodeDecodeError: an image had changed since the last deploy, and its old bytes
    were read as text. A maintainer looks at a changed image as at any hand-written page; a version span is no change."""
    ctx = ctx_for(tmp_path)
    ctx.tree = repo = tmp_path / "tree"
    (repo / "site/pointe").mkdir(parents=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}

    def commit(files: dict[str, bytes | None]) -> None:
        for name, data in files.items():
            (repo / "site/pointe" / name).unlink() if data is None else (repo / "site/pointe" / name).write_bytes(data)
        for args in (["add", "-A"], ["commit", "-q", "-m", "site"]):
            subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)

    png = b"\x89PNG\r\n\x1a\n\x00"
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True, env=env)
    commit({"hero.png": png + b"\xff\x01", "gone.png": png, "same.png": png, "latin.txt": b"caf\xe9",
            "index.html": b"<p>Pointe <span data-version>0.13.0</span></p>"})
    since = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    # hero.png differs only in a byte that is no UTF-8 in either: read with replacement characters, it looked the same
    commit({"hero.png": png + b"\xfe\x01", "gone.png": None, "new.png": png + b"another picture", "latin.txt": b"caf\xe8",
            "index.html": b"<p>Pointe <span data-version>0.13.1</span></p>"})
    assert steps.site_changes(ctx, since) == [f"site/pointe/{name}" for name in ("gone.png", "hero.png", "latin.txt", "new.png")]


def test_hold_site_and_suite_from_ci_are_kept_for_resume_and_a_held_site_waits_with_nothing_hand_written(tmp_path, monkeypatch):
    """0.12.1: a resume without --suite-from-ci ran the full suite on the owner's Mac. 0.12.2: the owner had not yet seen
    the live site, and only generated pages had changed since it was deployed, so only --hold-site keeps production for
    his look. Both flags are kept in the release's state, so a resume cannot drop them."""
    ctx = ctx_for(tmp_path, suite_from_ci=True, hold_site=True)
    core.keep_flags(ctx)
    later = Ctx(root=ROOT, version="9.9.9", dry_run=False, state=State(tmp_path / "state.json"), work=tmp_path,
                tree=tmp_path / "tree", args=type("A", (), {})())
    core.keep_flags(later)
    assert later.args.suite_from_ci and later.args.hold_site

    repo = later.tree
    repo.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "base"], ["tag", "v9.9.8"], ["update-ref", "refs/remotes/origin/main", "HEAD"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)
    State(tmp_path / "home" / "9.9.8" / "state.json").mark("publish.site", "done")
    later.work = tmp_path / "home" / "9.9.9"
    deploys = []
    real_sh = steps.sh
    monkeypatch.setattr(steps, "sh", lambda cmd, *a, **k: deploys.append(cmd[1:]) or subprocess.CompletedProcess(cmd, 0, "", "")
                        if cmd[0] in ("tools/deploy_site.sh", "python3") else real_sh(cmd, *a, **k))
    monkeypatch.setattr(steps, "fetch", lambda ctx: None)
    monkeypatch.setattr(steps.creds, "wrangler", lambda: steps.creds.Probe("wrangler", True, "signed in"))
    assert steps.site_changes(later, steps.site_baseline(later)) == []
    with pytest.raises(Stop) as e:
        steps.site(later)
    assert e.value.waiting and "--hold-site" in e.value.why and "--site-approved" in e.value.how
    assert [] not in deploys, "never production while held"

    # Fixers kept pushing to main while the owner looked: his yes is for the preview's pages, not main's new ones.
    (repo / "site/pointe").mkdir(parents=True)
    (repo / "site/pointe/index.html").write_text("<h1>A hero he never saw</h1>\n")
    for args in (["add", "."], ["commit", "-q", "-m", "hero"], ["update-ref", "refs/remotes/origin/main", "HEAD"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)
    later.args.site_approved = True
    deploys.clear()
    with pytest.raises(Stop) as e:
        steps.site(later)
    assert e.value.waiting and "site/pointe/index.html" in e.value.why
    assert deploys == [["rel-9-9-9"]], "a new preview, never production"
    assert not later.state.fact("site_approved")
    later.args.site_approved = True
    assert "site deployed to production" in steps.site(later) and [] in deploys


def test_never_latest_before_the_disk_image_and_never_with_draft_notes(tmp_path, monkeypatch):
    ctx = ctx_for(tmp_path)
    ctx.state.set(notes=str(tmp_path / "notes.md"), dmg_sha="d" * 64)
    edits = []
    monkeypatch.setattr(steps, "sh", lambda cmd, **k: edits.append(cmd))
    release = {"body": notes.DRAFT + "\nnotes", "isPrerelease": True, "assets": [{"name": "pointe-9.9.9.tar.gz"}]}
    monkeypatch.setattr(github, "release", lambda tag: release)
    with pytest.raises(Stop, match="still the draft"):
        steps.promote(ctx)
    release["body"] = "Rewritten notes"
    with pytest.raises(Fail, match="lacks"):
        steps.promote(ctx)
    assert edits == [], "nothing was promoted"


def test_a_release_found_latest_without_its_image_is_set_back(tmp_path, monkeypatch):
    """0.8.7: a second release run published it Latest with the tarball only; releases/latest/download/Pointe.dmg was a 404."""
    ctx = ctx_for(tmp_path)
    ctx.state.set(previous="v9.9.8", notes=str(tmp_path / "n.md"))
    (ctx.tree / "dist").mkdir(parents=True)
    tarball = ctx.tree / "dist" / "pointe-9.9.9.tar.gz"
    tarball.write_bytes(b"tarball")
    ran = []
    monkeypatch.setattr(steps, "sh", lambda cmd, **k: ran.append(cmd))
    monkeypatch.setattr(github, "release", lambda tag: {"isPrerelease": False, "assets": [{"name": "pointe-9.9.9.tar.gz"}]})
    monkeypatch.setattr(github, "download_checked", lambda tag, name, folder: (folder / name, github.sha256(b"tarball")))
    assert "set back to prerelease" in steps.tarball(ctx)
    assert ["gh", "release", "edit", "v9.9.9", "-R", core.REPO, "--prerelease"] in ran
    assert ["gh", "release", "edit", "v9.9.8", "-R", core.REPO, "--latest"] in ran


def test_a_tag_someone_else_pushed_elsewhere_is_never_moved(tmp_path, monkeypatch):
    ctx = ctx_for(tmp_path)
    ctx.state.set(version_commit="a" * 40)
    monkeypatch.setattr(github, "remote_tag", lambda tag: "b" * 40)
    with pytest.raises(Fail, match="never moved"):
        steps.tag(ctx)


def test_an_approval_the_release_waits_for_is_asked_of_a_maintainer():
    """What the release tool and the release and contributing docs wait for is a maintainer's yes: each place that asks
    for one says so, and none says "the owner's yes"."""
    asks = {"tools/release": 1, "tools/releasekit/steps.py": 3, "tools/releasekit/asc.py": 1, "docs/releases.md": 0,
            "CONTRIBUTING.md": 1, "CLAUDE.md": 1, "docs/security/supply-chain.md": 1,
            "docs/security/dependencies-allowlist.txt": 1}
    for name, n in asks.items():
        text = " ".join((ROOT / name).read_text().split())
        assert "owner's yes" not in text.lower(), f"{name} still asks for the owner's yes"
        said = text.lower().count("a maintainer's yes")
        assert said == n, f"{name} asks for a maintainer's yes {said} time(s), not {n}"



def test_the_release_material_names_who_acts_as_a_maintainer():
    """Every instruction the release tool prints, and the release doc, says a maintainer does it, on the maintainer's
    Mac or iPhone: the word "owner" is not in them."""
    files = [ROOT / "tools" / "release", ROOT / "tools" / "release_secrets.sh", ROOT / "tools" / "deploy_site.sh",
             ROOT / "docs" / "releases.md",
             *sorted((ROOT / "tools" / "releasekit").glob("*.py"))]
    said = [f"{p.relative_to(ROOT)}:{n}" for p in files for n, line in enumerate(p.read_text().splitlines(), 1)
            if re.search(r"\bowner", line, re.I)]
    assert not said, said


def test_the_release_material_speaks_of_runs_not_agents():
    """Two release runs of one version are runs: the tool's messages and docstrings name no agent."""
    files = [ROOT / "tools" / "release", *sorted((ROOT / "tools" / "releasekit").glob("*.py"))]
    said = [f"{p.relative_to(ROOT)}:{n}" for p in files for n, line in enumerate(p.read_text().splitlines(), 1)
            if re.search(r"\bagent", line, re.I) and "User-Agent" not in line]
    assert not said, said

# ---------- resuming ----------

def test_resume_skips_done_steps_and_a_stop_holds_only_what_needs_it(tmp_path):
    ctx = ctx_for(tmp_path)
    calls = []

    def ok(name):
        return lambda c: calls.append(name) or f"{name} fine"

    def needs_owner(c):
        calls.append("sign")
        raise Stop("Xcode has 0 Apple Account(s)", "add the account", waiting=True)

    plan = [Step("a", "a", ok("a")), Step("sign", "sign", needs_owner, needs=("a",)), Step("upload", "upload", ok("upload"), needs=("sign",)),
            Step("linux", "linux", ok("linux"), needs=("a",))]
    out = core.run_steps(ctx, plan)
    assert [out[n].status for n in ("a", "sign", "upload", "linux")] == ["done", "waiting", "blocked", "done"]
    assert calls == ["a", "sign", "linux"]
    calls.clear()
    again = ctx_for(tmp_path)  # a later `resume`: a new process, the same state file
    core.run_steps(again, plan)
    assert calls == ["sign"], "done steps are not run again"


def test_one_release_run_at_a_time(tmp_path):
    lock = tmp_path / "lock"
    lock.write_text(json.dumps({"pid": os.getppid(), "host": socket.gethostname(), "since": "x", "version": "9.9.9"}))
    with pytest.raises(Stop, match="another release run"):
        Lock(lock).__enter__()
    lock.write_text(json.dumps({"pid": 2 ** 22 + 12345, "host": socket.gethostname()}))  # a run that died
    with Lock(lock):
        assert json.loads(lock.read_text())["pid"] == os.getpid()
    assert not lock.exists()


# ---------- the notes ----------

def test_commits_are_grouped_by_what_a_person_uses_and_test_only_commits_are_tooling():
    c = notes.Commit
    assert c("1", "Mute holds", ["pointe/ui.html", "tests/test_ui.py"]).group == "The page"
    assert c("2", "iPhone UI test: the lede", ["apps/ios/PointeUITests/NewSessionUITests.swift"]).group.startswith("Tests")
    assert c("3", "Keys in the login keyring on Linux", ["pointe/keys.py"]).group == "Linux"
    assert c("4", "CI runs the Linux hub smoke", [".github/workflows/test.yml"]).group.startswith("Tests")
    assert c("5", "Sheets say their title once", ["apps/PointeKit/Sources/PointeUI/Sheet.swift"]).group == "Both apps"


def test_an_openssl_der_signature_becomes_the_64_byte_jwt_form():
    from releasekit import asc

    r, s = b"\x00" + b"\x81" * 32, b"\x01" * 31  # r with DER's sign byte, s one byte short
    der = b"\x30" + bytes([4 + len(r) + len(s)]) + b"\x02" + bytes([len(r)]) + r + b"\x02" + bytes([len(s)]) + s
    assert asc._raw_signature(der) == b"\x81" * 32 + b"\x00" + b"\x01" * 31


def test_a_network_drop_is_a_wait_not_a_defect():
    """A fetch that cannot reach github.com stopped 0.10.0's push as "failed"; resume is the answer, not a fix."""
    with pytest.raises(Stop, match="network dropped"):
        core.sh(["sh", "-c", "echo \"fatal: unable to access: Failed to connect to github.com port 443\" >&2; exit 128"])
    with pytest.raises(Fail):
        core.sh(["sh", "-c", "exit 3"])


def test_a_red_ci_run_gets_one_rerun_of_its_failed_jobs_then_counts(tmp_path, monkeypatch):
    ctx = ctx_for(tmp_path, no_wait=False)
    red = ("failure", {**run("test", conclusion="failure"), "databaseId": 7})
    answers = iter([{"test": red}, {"test": ("success", run("test"))}, {"test": red}, {"test": red}])
    reruns = []
    monkeypatch.setattr(github, "commit_state", lambda *a, **k: next(answers))
    monkeypatch.setattr(github, "sh", lambda cmd, **k: reruns.append(cmd))
    conftest.no_sleep(monkeypatch, github)
    assert "test green" in github.wait_green(ctx, "a" * 40, ("test",), "main", "CI", 1)
    assert reruns == [["gh", "run", "rerun", "7", "-R", core.REPO, "--failed"]]
    with pytest.raises(Fail, match="failed again after one re-run"):  # the same run red again: no second re-run
        github.wait_green(ctx, "a" * 40, ("test",), "main", "CI", 1)
    assert len(reruns) == 1


def test_a_new_minor_version_opens_its_own_changelog_section_and_a_patch_joins_it():
    text = "# Changelog\n\n## 0.10 (beta)\n\n- **0.10.0** (2026-11-26, beta): Many machines\n\n## 0.9 (beta)\n\n- **0.9.0** (x, beta): Linux\n"
    patch = bump.fold_changelog(text, "- **0.10.1** (2026-11-27, beta): The iPhone app", [])
    assert patch.count("## 0.10 (beta)") == 1 and patch.index("## 0.10 (beta)") < patch.index("- **0.10.1**") < patch.index("- **0.10.0**")
    minor = bump.fold_changelog(text, "- **0.11.0** (2026-12-01, beta): Next", [])
    assert minor.index("## 0.11 (beta)") < minor.index("- **0.11.0**") < minor.index("## 0.10 (beta)")


# ---------- signing in CI (.github/workflows/release.yml) ----------

def test_the_ci_image_is_checked_before_it_is_attached_because_an_asset_is_never_replaced(tmp_path, monkeypatch):
    from releasekit import ci, verify

    ctx = ctx_for(tmp_path)
    ctx.state.set(ci_mac=True, pin_commit="p" * 40)
    image = tmp_path / "ci-dmg" / "Pointe-9.9.9.dmg"
    monkeypatch.setattr(github, "release", lambda tag: {"assets": [{"name": "pointe-9.9.9.tar.gz"}]})
    monkeypatch.setattr(steps, "upload_wanted", lambda c: False)
    monkeypatch.setattr(ci, "wait_job", lambda c, platform, upload: "https://ci/job")
    monkeypatch.setattr(ci, "download_dmg", lambda c, folder: (image.parent.mkdir(exist_ok=True), image.write_bytes(b"image"), image)[2])
    ran = []
    monkeypatch.setattr(steps, "sh", lambda cmd, **k: ran.append(cmd))

    def refused(path, version, work):
        raise Fail("Gatekeeper does not accept Pointe-9.9.9.dmg")

    monkeypatch.setattr(verify, "dmg", refused)
    with pytest.raises(Fail, match="Gatekeeper"):
        steps.dmg(ctx)
    assert ran == [], "nothing attached"
    monkeypatch.setattr(verify, "dmg", lambda path, version, work: "accepted")
    assert "built in CI" in steps.dmg(ctx)
    upload = ran[-1]
    assert upload[:4] == ["gh", "release", "upload", "v9.9.9"]
    assert {Path(f).name for f in upload[6:]} == {"Pointe-9.9.9.dmg", "Pointe-9.9.9.dmg.sha256", "Pointe.dmg", "Pointe.dmg.sha256"}
    assert ctx.state.fact("dmg_sha") == github.sha256(b"image")


def test_ci_signing_needs_every_secret_and_the_tag_rule_and_the_choice_holds_on_resume(tmp_path, monkeypatch):
    from releasekit import ci

    every = {n for names in ci.SECRETS.values() for n in names}
    monkeypatch.setattr(ci, "protected", lambda: True)
    monkeypatch.setattr(ci, "secret_names", lambda: every - {"IOS_WIDGET_PROFILE"})
    ctx = ctx_for(tmp_path)
    assert ci.use(ctx, "mac") and not ci.use(ctx, "iphone"), "a missing iPhone secret sends only the iPhone to this Mac"
    monkeypatch.setattr(ci, "secret_names", lambda: every)
    assert not ci.use(ctx_for(tmp_path), "iphone"), "a resume keeps the path the release started on"
    monkeypatch.setattr(ci, "protected", lambda: False)
    assert not ci.use(ctx_for(tmp_path / "unprotected"), "mac"), "secrets an untagged ref could reach are not used"
    monkeypatch.setattr(ci, "protected", lambda: True)
    assert not ci.use(ctx_for(tmp_path / "local", local_signing=True), "mac")


def test_the_release_workflow_runs_only_by_dispatch_in_the_protected_environment_and_cleans_up():
    import yaml

    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
    assert list(doc[True]) == ["workflow_dispatch"], "no push, pull_request or release trigger: tools/release dispatches it on the tag"
    assert doc["permissions"] == {"contents": "read"}
    for name, job in doc["jobs"].items():
        assert job["environment"] == "release", name
        assert "github.ref_type == 'tag'" in job["if"], name
        last = job["steps"][-1]
        assert last.get("if") == "always()" and "cleanup" in last["run"], f"{name}: the keychain and the key go, whatever happened"
        for step in job["steps"]:
            assert "secrets." not in step.get("run", ""), f"{name}: a secret reaches a step only through env"
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert not re.search(r"echo[^\n]*\$\{\{\s*secrets", text)


def test_a_test_tag_never_uploads_and_a_release_tag_must_name_its_version(tmp_path):
    script = ROOT / "tools" / "ci_signing.sh"
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "RUNNER_TEMP": str(tmp_path)}
    out = subprocess.run([str(script), "pin"], env={**env, "TAG": "v0.0.0-ci-test", "UPLOAD": "true"}, capture_output=True, text=True)
    assert out.returncode == 1 and "nothing built from it is uploaded" in out.stderr
    out = subprocess.run([str(script), "pin"], env={**env, "TAG": "v0.0.0-ci-test", "UPLOAD": "false"}, capture_output=True, text=True)
    assert out.returncode == 0 and "no upload" in out.stdout
    out = subprocess.run([str(script), "pin"], env={**env, "TAG": "v99.0.0", "UPLOAD": "true"}, capture_output=True, text=True)
    assert out.returncode == 1 and "not the version at the tag" in out.stderr


def test_an_iphone_left_out_of_a_run_is_pending_not_done(tmp_path):
    ctx = ctx_for(tmp_path)
    ctx.state.set(platforms="linux,mac")
    with pytest.raises(Stop, match="pending") as stop:
        steps.ios(ctx)
    assert stop.value.waiting and "--platforms iphone,mac,linux" in stop.value.how


# ---------- the order of the steps ----------

def test_nothing_is_published_before_every_check_and_a_dry_run_publishes_nothing():
    """The version commit waits for every preflight check; Latest waits for the downloads checked
    anonymously, the disk image's notarization, both installs and the tag's ui run; and from the push on, every step
    has a dry version (a step without one runs its real action in a dry run, core.Step.dry). Only the checks and the
    local version commit run as themselves."""
    by = {s.name: s for s in steps.STEPS}
    assert len(by) == len(steps.STEPS), "one step per name"
    assert {n for n in by if n.startswith("preflight.")} - {"preflight.tree"} <= set(by["version.commit"].needs)  # each needs the tree
    assert {"verify.assets", "verify.dmg", "verify.mac-install", "verify.linux", "publish.ui"} <= set(by["publish.promote"].needs)
    assert by["version.push"].needs == ("version.commit",) and by["tag"].needs == ("version.ci",)

    def before(name: str) -> set[str]:
        out, todo = set(), list(by[name].needs)
        while todo:
            n = todo.pop()
            if n not in out:
                out.add(n)
                todo += by[n].needs
        return out

    for late in ("publish.site", "publish.live", "dist.app-store", "dist.external"):
        assert {"tag.ci", "version.ci", "preflight.ci"} <= before(late), late
    assert {"publish.promote", "verify.dmg"} <= before("publish.live")
    without_dry = {s.name for s in steps.STEPS if s.dry is None}
    assert without_dry == {n for n in by if n.startswith("preflight.") and n != "preflight.tree"} | {"version.commit"}, without_dry


def _published(monkeypatch, digests: dict[str, str], listed: dict[str, str] | None = None):
    """A release whose files download (as a stranger would) with these SHA-256s; GitHub lists `listed` for each."""
    listed = listed if listed is not None else {n: f"sha256:{d}" for n, d in digests.items()}
    monkeypatch.setattr(github, "release", lambda tag: {"assets": [{"name": n, "digest": listed.get(n)} for n in digests],
                                                        "isPrerelease": True})

    def download_checked(tag, name, folder):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x")
        return folder / name, digests[name]

    monkeypatch.setattr(github, "download_checked", download_checked)


@pytest.mark.parametrize("case, why", [
    ("tarball", "not the one the tag builds"),
    ("alias", "Pointe.dmg is not the same image"),
    ("listed", "GitHub lists"),
])
def test_the_anonymous_download_check_refuses_any_file_that_is_not_the_one_built(tmp_path, monkeypatch, case, why):
    """verify.assets: the tarball a stranger downloads is the one the tag builds and install.sh pins,
    Pointe.dmg is the versioned image, and each file matches what GitHub lists for it. 0.8.2's Pointe.dmg held the
    previous app."""
    ctx = ctx_for(tmp_path)
    ctx.state.set(tarball_sha="t" * 64)
    good = {"pointe-9.9.9.tar.gz": "t" * 64, "Pointe-9.9.9.dmg": "d" * 64, "Pointe.dmg": "d" * 64}
    _published(monkeypatch, good)
    assert "anonymous downloads match" in steps.assets(ctx)
    bad = dict(good)
    if case == "tarball":
        bad["pointe-9.9.9.tar.gz"] = "e" * 64
        _published(monkeypatch, bad)
    elif case == "alias":
        bad["Pointe.dmg"] = "o" * 64
        _published(monkeypatch, bad)
    else:
        _published(monkeypatch, good, {**{n: f"sha256:{d}" for n, d in good.items()}, "Pointe-9.9.9.dmg": "sha256:" + "f" * 64})
    with pytest.raises(Fail, match=why):
        steps.assets(ctx)


def test_a_published_tarball_that_differs_from_the_tags_build_is_never_replaced(tmp_path, monkeypatch):
    """A release that already holds the tarball: the published one must be the tag's build byte for byte, or the step
    fails and uploads nothing (an asset is never replaced; a new patch is cut)."""
    ctx = ctx_for(tmp_path)
    local = ctx.tree / "dist" / "pointe-9.9.9.tar.gz"
    local.parent.mkdir(parents=True)
    local.write_bytes(b"the tag's build")
    monkeypatch.setattr(github, "release", lambda tag: {"assets": [{"name": local.name}], "isPrerelease": True})
    monkeypatch.setattr(github, "download_checked", lambda tag, name, folder: (folder / name, "0" * 64))
    ran = []
    monkeypatch.setattr(steps, "sh", lambda cmd, **k: ran.append(cmd))
    monkeypatch.setattr(steps, "_tarball", lambda c, ref: local, raising=False)
    with pytest.raises(Fail, match="never replace an asset"):
        steps.tarball(ctx)
    assert not [c for c in ran if "upload" in c], ran


# ---------- the Linux hub check (verify.LINUX_SCRIPT) ----------

def test_the_linux_hub_check_puts_neither_the_token_nor_the_page_key_on_curls_command_line(tmp_path):
    """Any user of the machine can read a command line. The hub check's curl calls take the token and the page key
    from a config on stdin (curl -K -), never as arguments; run here against a curl that records what it gets."""
    from releasekit import verify

    calls = [line.strip() for line in verify.LINUX_SCRIPT.splitlines() if "curl" in line and "$PORT" in line]
    assert len(calls) >= 4
    fake = tmp_path / "curl"
    fake.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$LOG.argv"\n'
                    'for a in "$@"; do [ "$a" = - ] && cat >> "$LOG.stdin"; done\n'
                    'case " $* " in *" -w "*) printf 200 ;; *) printf \'{"version": "9.9.9"}\' ;; esac\n')
    fake.chmod(0o755)
    log = tmp_path / "log"
    script = "set -euo pipefail\n" + "\n".join(calls) + "\n"
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "LOG": str(log), "PORT": "17860", "VERSION": "9.9.9",
           "T": "token-not-on-argv", "K": "key-not-on-argv"}
    done = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    argv = (tmp_path / "log.argv").read_text()
    assert argv.count("\n") == len(calls) and "token-not-on-argv" not in argv and "key-not-on-argv" not in argv
    stdin = (tmp_path / "log.stdin").read_text()
    assert "Bearer token-not-on-argv" in stdin and "key=key-not-on-argv" in stdin
