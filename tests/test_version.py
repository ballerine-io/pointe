"""The version the page and the app show comes from the plugin manifest, and the three places that carry a version agree."""

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import skew  # noqa: E402
from test_footprint import box  # noqa: E402,F401  (a fixture)
from test_orchestrator import client_for, d  # noqa: E402,F401  (d is a fixture)

ROOT = Path(__file__).resolve().parents[1]


def test_manifest_pyproject_and_lock_agree():
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    pyproject = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    lock = re.search(r'^name = "pointe"\nversion = "([^"]+)"', (ROOT / "uv.lock").read_text(), re.M).group(1)
    assert manifest == pyproject == lock


def test_the_apps_carry_the_manifest_version():
    """The iPhone app and the Mac app are released with the plugin and show its version (tools/releasekit/bump.py)."""
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    for project in ("apps/ios/Pointe.xcodeproj", "apps/macos/PointeMac.xcodeproj"):
        text = (ROOT / project / "project.pbxproj").read_text()
        versions = set(re.findall(r"MARKETING_VERSION = ([0-9.]+);", text))
        assert versions == {manifest}, f"{project}: MARKETING_VERSION is {sorted(versions)}, the manifest says {manifest}"
        builds = set(re.findall(r"CURRENT_PROJECT_VERSION = ([0-9]+);", text))
        assert len(builds) == 1, f"{project}: Debug and Release disagree on CURRENT_PROJECT_VERSION"
    generator = (ROOT / "apps" / "macos" / "tools" / "make_project.py").read_text()
    assert f'VERSION, BUILD = "{manifest}"' in generator, "apps/macos/tools/make_project.py writes the Mac project: its VERSION moves too"


def test_the_changelog_has_a_line_for_the_manifest_version():
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert f"- **{manifest}** (" in (ROOT / "CHANGELOG.md").read_text(), f"CHANGELOG.md: add a line for {manifest} (tools/releasekit/bump.py)"


def test_status_carries_the_manifest_version(d):
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert d.VERSION == manifest
    assert client_for(d).get("/voice/status").json()["version"] == manifest


def test_status_names_the_call_protocol_so_the_app_can_tell_a_mac_too_old_or_too_new(d):
    """The app compares these with its own (PhoneProtocol in ConnectionProblem.swift): a Mac older than the oldest it
    works with says "update the plugin", one that no longer serves this app says "update the app"."""
    from pointe import phone

    got = client_for(d).get("/voice/status").json()
    assert got["phone_protocol"] == phone.PROTOCOL and got["oldest_phone_protocol"] == phone.OLDEST_APP_PROTOCOL
    assert 1 <= phone.OLDEST_APP_PROTOCOL <= phone.PROTOCOL
    problem = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "ConnectionProblem.swift").read_text()
    wire = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeKit" / "Wire.swift").read_text()
    assert "static let app = Wire.protocolVersion" in problem
    assert f"public static let protocolVersion = {phone.PROTOCOL}" in wire, "the app speaks the protocol this Mac speaks"


def test_status_says_beta_exactly_while_the_major_version_is_0(d):
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert client_for(d).get("/voice/status").json()["beta"] is manifest.startswith("0.")


def test_page_shows_the_version_from_status():
    page = (ROOT / "pointe" / "ui.html").read_text()
    assert 'id="ver"' in page and "status.version + (status.build || '') + (status.beta ? ' beta' : '')" in page and "text('ver', ver)" in page


# ---------- which build: pointe/BUILD, stamped by git archive, and the lines that say it ----------

GIT = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "tag.gpgsign=false"]


def _archive(repo: Path, out: Path) -> Path:
    """`git archive` of HEAD, unpacked, as tools/release_tarball.py builds a release: no .git in it."""
    out.mkdir()
    tar = out / "release.tar"
    subprocess.run(["git", "-C", str(repo), "archive", "-o", str(tar), "HEAD"], check=True)
    with tarfile.open(tar) as t:
        t.extractall(out / "x", filter="data")
    return out / "x"


def test_a_release_archive_says_its_own_build_not_dev(tmp_path):
    """The release tarball install.sh unpacks has no .git: pointe/BUILD, stamped by `git archive` (export-subst in
    .gitattributes), says it is the release itself, or which commit it was built from."""
    repo = tmp_path / "repo"
    (repo / "pointe").mkdir(parents=True)
    shutil.copy(ROOT / ".gitattributes", repo / ".gitattributes")
    shutil.copy(ROOT / "pointe" / "BUILD", repo / "pointe" / "BUILD")
    subprocess.run([*GIT, "init", "-q", str(repo)], check=True)
    subprocess.run([*GIT, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "one"], check=True)
    first = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                           check=True).stdout.strip()
    assert skew.build(_archive(repo, tmp_path / "untagged")) == f"+g{first}"  # no tag behind it: still its commit
    subprocess.run([*GIT, "-C", str(repo), "tag", "v9.9.9"], check=True)
    assert skew.build(_archive(repo, tmp_path / "tagged")) == ""
    (repo / "README").write_text("x")
    subprocess.run([*GIT, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "two"], check=True)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                         check=True).stdout.strip()
    assert skew.build(_archive(repo, tmp_path / "after")) == f"+g{sha}"



def test_the_archive_stamp_carries_whole_commit_ids(tmp_path):
    """`%h` and describe's `-g<abbrev>` grow with the clone's object count, so one tag archived from two clones gave two
    different tarballs, and a release's assets must never change. The stamp holds 40-hex ids; skew.build cuts to 7."""
    repo = tmp_path / "repo"
    (repo / "pointe").mkdir(parents=True)
    shutil.copy(ROOT / ".gitattributes", repo / ".gitattributes")
    shutil.copy(ROOT / "pointe" / "BUILD", repo / "pointe" / "BUILD")
    subprocess.run([*GIT, "init", "-q", str(repo)], check=True)
    subprocess.run([*GIT, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "one"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "tag", "v9.9.9"], check=True)
    (repo / "README").write_text("x")
    subprocess.run([*GIT, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "two"], check=True)
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()
    archived = _archive(repo, tmp_path / "after")
    stamp = (archived / "pointe" / "BUILD").read_text().strip()
    assert stamp == f"v9.9.9-1-g{head} {head}", stamp
    assert skew.build(archived) == f"+g{head[:7]}"

def test_pointe_version_says_the_build_beside_the_version(tmp_path):
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    for word in ("version", "--version", "-V"):
        got = subprocess.run([str(ROOT / "bin" / "pointe"), word], capture_output=True, text=True, timeout=30,
                             env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})
        assert got.returncode == 0 and got.stdout == f"Pointe {manifest}{skew.build(ROOT)}\n", got


def test_pointe_status_says_which_build_runs_and_from_where(tmp_path):
    from test_skew import Answering

    daemon = Answering(tmp_path / "state", 200, json.dumps({"version": "0.12.6", "build": "+gabcdef1", "connected": False}))
    try:
        (tmp_path / "state" / "daemon.root").write_text("/opt/pointe-copy\n")
        got = subprocess.run([str(ROOT / "bin" / "pointe"), "status"], capture_output=True, text=True, timeout=30,
                             env=daemon.env)
    finally:
        daemon.close()
    lines = got.stdout.splitlines()
    assert got.returncode == 0 and lines[0].startswith("running (pid ") and len(lines) == 2, got
    assert lines[1] == "Pointe 0.12.6+gabcdef1 runs from /opt/pointe-copy"


def test_pointe_status_lists_the_sessions_by_machine(tmp_path):
    """Multi-machine run: no command on the hub listed its sessions by machine; pointe status said only that it ran."""
    from test_skew import Answering

    body = {"version": "0.13.0", "build": "", "connected": False,
            "machines": [{"id": "hub", "name": "studio", "here": True, "online": True, "sessions": 2},
                         {"id": "n1", "name": "devbox", "here": False, "online": True, "sessions": 1},
                         {"id": "n2", "name": "laptop", "here": False, "online": False, "since": None, "sessions": 0}],
            "sessions": [{"name": "billing", "machine": "studio", "online": True, "working": True, "waiting": False},
                         {"name": "docs\x1b[2J", "machine": "studio", "online": True, "working": False, "waiting": False},
                         {"name": "shop", "machine": "devbox", "online": True, "working": False, "waiting": True}]}
    daemon = Answering(tmp_path / "state", 200, json.dumps(body))
    try:
        got = subprocess.run([str(ROOT / "bin" / "pointe"), "status"], capture_output=True, text=True, timeout=30,
                             env=daemon.env)
    finally:
        daemon.close()
    assert got.returncode == 0, got
    assert got.stdout.splitlines()[1:] == [
        "Pointe 0.13.0", "Sessions, by machine:", "  studio (this machine)", "    billing  working", "    docs\\x1b[2J",
        "  devbox", "    shop  waiting on an approval", "  laptop (offline): no sessions"], got.stdout


def test_pointe_status_with_no_session_says_how_one_joins(tmp_path):
    from test_skew import Answering

    body = {"version": "0.13.0", "build": "", "sessions": [],
            "machines": [{"id": "hub", "name": "studio", "here": True, "online": True, "sessions": 0}]}
    daemon = Answering(tmp_path / "state", 200, json.dumps(body))
    try:
        got = subprocess.run([str(ROOT / "bin" / "pointe"), "status"], capture_output=True, text=True, timeout=30,
                             env=daemon.env)
    finally:
        daemon.close()
    assert got.stdout.splitlines()[2].startswith("No sessions on the voice: /pointe:voice"), got.stdout


def test_pointe_status_of_a_stopped_pointe_is_one_line(tmp_path):
    got = subprocess.run([str(ROOT / "bin" / "pointe"), "status"], capture_output=True, text=True, timeout=30,
                         env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(tmp_path / "s"),
                              "CLAUDE_VOICE_DAEMON_PORT": "7987"})
    assert got.returncode == 0 and got.stdout == "stopped\n" and got.stderr == ""


def test_doctor_says_the_build_that_runs(tmp_path, monkeypatch):
    from pointe import doctor

    assert doctor.running_line({"version": "0.12.6", "build": "+gabcdef1"}).startswith("Running Pointe 0.12.6+gabcdef1: ")
    assert doctor.running_line({"version": "0.12.6", "build": ""}).startswith("Running Pointe 0.12.6: ")
    copy = tmp_path / "copy"
    (copy / "pointe").mkdir(parents=True)
    (copy / "pointe" / "BUILD").write_text("v0.12.6-3-gabcdef1\n")
    state = tmp_path / "state"
    state.mkdir()
    (state / "daemon.pid").write_text(str(os.getpid()))
    (state / "daemon.root").write_text(str(copy))
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(state))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("POINTE_HOME", str(tmp_path / "no-pointe-home"))
    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    assert f"  running: {copy.resolve()}, build +gabcdef1" in doctor.install_lines()



def test_doctor_names_the_build_the_process_runs_not_the_files_on_disk(tmp_path, monkeypatch):
    """After a git pull with no restart the folder holds a newer commit than the running Pointe: the doctor said the
    files' build as the one running."""
    from pointe import doctor

    copy = tmp_path / "copy"
    (copy / "pointe").mkdir(parents=True)
    (copy / "pointe" / "BUILD").write_text("v0.12.6-3-gabcdef1\n")
    state = tmp_path / "state"
    state.mkdir()
    (state / "daemon.pid").write_text(str(os.getpid()))
    (state / "daemon.root").write_text(str(copy))
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(state))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("POINTE_HOME", str(tmp_path / "no-pointe-home"))
    monkeypatch.setattr(doctor, "state_dir", lambda: state)
    monkeypatch.setattr(doctor, "running_status", lambda: {"version": "0.12.6", "build": "+g1111111"})
    lines = doctor.install_lines()
    assert f"  running: {copy.resolve()}, build +g1111111" in lines, lines
    assert any("+gabcdef1" in line and "pointe restart" in line for line in lines), lines
    monkeypatch.setattr(doctor, "running_status", lambda: {"version": "0.12.6", "build": "+gabcdef1"})
    lines = doctor.install_lines()
    assert f"  running: {copy.resolve()}, build +gabcdef1" in lines and not any("pointe restart" in x for x in lines)

def test_footprint_names_this_copy_and_its_build(box):
    from pointe import footprint

    assert footprint.report()[-1] == f"This copy: Pointe {skew.version()}{skew.build()}, in {ROOT}"


def _test_release_stamp(repo: Path, tmp_path: Path, name: str) -> str:
    sys.path.insert(0, str(ROOT / "tools"))
    import release_tarball

    archive = release_tarball.worktree(tmp_path / name, "9.9.1", root=repo)
    with tarfile.open(archive) as t:
        return t.extractfile("pointe-9.9.1/pointe/BUILD").read().decode()


def test_a_test_release_is_stamped_as_git_archive_stamps_its_commit(tmp_path):
    """tools/release_tarball.py worktree(): pointe/BUILD as `git archive` of the commit writes it (export-subst), never
    the version it was asked for. A test build of an untagged commit said "v9.9.1" and read as that release."""
    repo = tmp_path / "repo"
    (repo / "pointe").mkdir(parents=True)
    (repo / ".claude-plugin").mkdir()
    shutil.copy(ROOT / ".gitattributes", repo / ".gitattributes")
    shutil.copy(ROOT / "pointe" / "BUILD", repo / "pointe" / "BUILD")
    (repo / ".claude-plugin" / "plugin.json").write_text('{"name": "pointe", "version": "9.9.0"}')
    subprocess.run([*GIT, "init", "-q", str(repo)], check=True)
    subprocess.run([*GIT, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "one"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "tag", "v9.9.0"], check=True)
    (repo / "README").write_text("x")
    subprocess.run([*GIT, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "two"], check=True)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    untagged = _test_release_stamp(repo, tmp_path, "untagged")
    assert untagged == (_archive(repo, tmp_path / "a1") / "pointe" / "BUILD").read_text()
    assert untagged.strip() == f"v9.9.0-1-g{sha} {sha}"
    (tmp_path / "x1").mkdir()
    (tmp_path / "x1" / "pointe").mkdir()
    (tmp_path / "x1" / "pointe" / "BUILD").write_text(untagged)
    assert skew.build(tmp_path / "x1") == f"+g{sha[:7]}", "a test build of an untagged commit names its commit"

    subprocess.run([*GIT, "-C", str(repo), "tag", "v9.9.1"], check=True)
    tagged = _test_release_stamp(repo, tmp_path, "tagged")
    assert tagged == (_archive(repo, tmp_path / "a2") / "pointe" / "BUILD").read_text()
    assert tagged.strip() == f"v9.9.1 {sha}"


def test_pointe_status_says_the_build_whatever_the_rest_of_the_answer_holds():
    """A name with a newline would forge a line; an odd field must not cost the build line."""
    from pointe import status_cli

    odd = {"version": "0.13.0", "build": "", "sessions": [
        {"name": "a\nPointe is not running", "machine": ["x"]}, {"name": "b\u202eexe.txt\u200f", "machine": "devbox"}],
        "machines": [{"name": "studio", "here": True}, {"name": "devbox", "online": False, "since": 1e30},
                     {"name": "devbox"}, {"name": ["x"]}, {"name": "box", "online": False, "since": True}]}
    said = status_cli.lines(odd, "/opt/p\nx")
    assert said[0] == "Pointe 0.13.0 runs from /opt/p\\x0ax"
    assert all("\n" not in line and "\u202e" not in line and "\u200f" not in line for line in said), said
    assert said.count("  devbox (offline)") == 1 and "  box (offline): no sessions" in said, said
    assert "    a\\x0aPointe is not running" in said and said[said.index("    a\\x0aPointe is not running") - 1] == "  studio (this machine)"
    assert status_cli.lines({"version": "0.13.0", "sessions": [{"name": "s"}]})[1:] == [
        "Sessions, by machine:", "  this machine", "    s"]
