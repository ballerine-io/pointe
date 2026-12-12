"""tools/import_rename.py: the import rename as a script that can be run again on any branch.

Each test builds a small checkout in a temporary folder, runs the script on it, and reads the result. The last one runs
it on a copy of this checkout and asks its own completeness check whether anything flat is left."""

import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import import_rename  # noqa: E402


@pytest.fixture(autouse=True)
def no_hand_edits(request, monkeypatch):
    """The hand edits name files of this checkout: a small tree has none of them."""
    if "this_checkout" not in request.node.name:
        monkeypatch.setattr(import_rename, "HAND", [])


def tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    return tmp_path


BASE = {
    "pointe/alpha.py": "VALUE = 1\n",
    "pointe/beta.py": "import alpha\n\nTWICE = alpha.VALUE * 2\n",
    "pointe/latency.py": "X = 3\n",
    "pointe/harnesses/__init__.py": "from .base import HOST\n",
    "pointe/harnesses/base.py": "HOST = 'here'\n",
    "pointe/harnesses/claude_code.py": "from .base import HOST\nimport alpha\n",
}


def test_every_shape_of_flat_import_becomes_a_pointe_import(tmp_path):
    root = tree(tmp_path, {**BASE, "tests/test_x.py": """
        import os, alpha, json
        import beta as b
        from alpha import VALUE
        from harnesses.base import HOST
        from harnesses import claude_code
        import harnesses.claude_code
        import json; import latency
        from typing import TYPE_CHECKING

        if TYPE_CHECKING:
            from beta import (
                TWICE,  # a comment the rename keeps
            )
        """})
    import_rename.run(root)
    text = (root / "tests/test_x.py").read_text()
    assert "import os; from pointe import alpha; import json\n" in text
    assert "from pointe import beta as b\n" in text
    assert "from pointe.alpha import VALUE\n" in text
    assert "from pointe.harnesses.base import HOST\n" in text
    assert "from pointe.harnesses import claude_code\n" in text
    assert "from pointe import harnesses; import pointe.harnesses.claude_code\n" in text
    assert "import json; from pointe import latency\n" in text
    assert "    from pointe.beta import (\n        TWICE,  # a comment the rename keeps\n    )" in text
    assert (root / "pointe/beta.py").read_text().startswith("from pointe import alpha\n")
    assert "from pointe import alpha\n" in (root / "pointe/harnesses/claude_code.py").read_text()
    assert (root / "pointe/__init__.py").exists()


def test_a_module_beside_the_importer_is_its_own_not_pointes(tmp_path):
    root = tree(tmp_path, {**BASE, "tests/e2e/latency.py": "Y = 1\n", "tests/e2e/rig.py": "import latency\n",
                           "tests/test_y.py": "import latency\n"})
    import_rename.run(root)
    assert (root / "tests/e2e/rig.py").read_text() == "import latency\n"
    assert (root / "tests/test_y.py").read_text() == "from pointe import latency\n"


def test_a_new_folder_of_modules_in_the_package_is_renamed_too(tmp_path):
    """A change adds pointe/api/: its imports are Pointe's like any other."""
    root = tree(tmp_path, {**BASE, "pointe/api/__init__.py": "", "pointe/api/memory.py": "import alpha\n",
                           "tests/test_api.py": "from api import memory\nimport api.memory\n"})
    import_rename.run(root)
    assert (root / "tests/test_api.py").read_text() == (
        "from pointe.api import memory\nfrom pointe import api; import pointe.api.memory\n")
    assert (root / "pointe/api/memory.py").read_text() == "from pointe import alpha\n"


def test_a_sibling_loses_to_the_package_folder_put_first_on_the_path_just_before(tmp_path):
    """bench/fleet/voice.py has its own vendors.py beside it, yet puts pointe/ first and imports Pointe's."""
    root = tree(tmp_path, {**BASE, "bench/fleet/latency.py": "", "bench/fleet/voice.py": """
        import sys
        from pathlib import Path
        HERE = Path(__file__).resolve().parent
        ROOT = HERE.parents[1]
        sys.path.insert(0, str(HERE))
        import latency

        def install():
            sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
            import latency
        """})
    import_rename.run(root)
    text = (root / "bench/fleet/voice.py").read_text()
    assert "sys.path.insert(0, str(HERE))\nimport latency\n" in text
    assert "    sys.path[0:0] = [str(ROOT)]\n    from pointe import latency\n" in text


def test_a_module_faked_in_sys_modules_is_faked_where_the_package_import_looks(tmp_path):
    """`from pointe import x` takes the package's attribute before sys.modules: the fake goes in both places."""
    root = tree(tmp_path, {**BASE, "tests/test_f.py": """
        import sys, types

        def test(monkeypatch):
            monkeypatch.setitem(sys.modules, "alpha", types.SimpleNamespace(VALUE=5))
            monkeypatch.setitem(sys.modules, "numpy", None)
            from beta import TWICE
        """})
    import_rename.run(root)
    text = (root / "tests/test_f.py").read_text()
    assert ('    monkeypatch.setitem(sys.modules, "pointe.alpha", types.SimpleNamespace(VALUE=5)); '
            'monkeypatch.setattr("pointe.alpha", sys.modules["pointe.alpha"], raising=False)\n') in text
    assert '    monkeypatch.setitem(sys.modules, "numpy", None)\n' in text


def test_names_in_strings_follow_the_module(tmp_path):
    root = tree(tmp_path, {**BASE, "tests/test_z.py": """
        import subprocess, sys
        from pathlib import Path
        ROOT = Path(__file__).resolve().parents[1]

        def test(monkeypatch):
            monkeypatch.setattr("alpha.VALUE", 2)
            monkeypatch.setattr("harnesses.claude_code.HOST", "x")
            if "beta" in sys.modules:
                sys.modules["beta"].TWICE = 0
            sys.modules.get("alpha")
            v = __import__("alpha").VALUE
            h = __import__("harnesses.claude_code").claude_code
            subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import alpha, json; "
                            "print(alpha.VALUE)", str(ROOT / "pointe")])
            subprocess.run([sys.executable, "-c", "import beta"], cwd=ROOT / "pointe")
        """})
    import_rename.run(root)
    text = (root / "tests/test_z.py").read_text()
    assert 'monkeypatch.setattr("pointe.alpha.VALUE", 2)' in text
    assert 'monkeypatch.setattr("pointe.harnesses.claude_code.HOST", "x")' in text
    assert 'if "pointe.beta" in sys.modules:\n        sys.modules["pointe.beta"].TWICE = 0' in text
    assert 'sys.modules.get("pointe.alpha")' in text
    assert 'v = __import__("pointe.alpha").alpha.VALUE' in text
    assert 'h = __import__("pointe.harnesses.claude_code").harnesses.claude_code' in text
    assert '"import sys; sys.path.insert(0, sys.argv[1]); from pointe import alpha; import json; "' in text
    assert '"print(alpha.VALUE)", str(ROOT)])' in text
    assert 'subprocess.run([sys.executable, "-c", "from pointe import beta"], cwd=ROOT)' in text


def test_import_text_that_is_not_run_stays_as_written(tmp_path):
    """Strings a test feeds to a reader of imports are data (tests/test_arbiter.py, as written there):
    only code that runs is renamed."""
    root = tree(tmp_path, {**BASE, "pointe/conversation.py": "", "pointe/scale.py": "", "pointe/brain.py": "",
                           "tests/test_arbiter.py": """
        import pytest
        from pathlib import Path

        def test_a_renamed_import_is_still_read(source):
            renamed = source.replace("import conversation as flow", "from pointe import conversation as flow")
            renamed = renamed.replace("\\nimport scale\\n", "\\nfrom pointe import scale\\n")
            assert renamed != source and "\\nimport scale\\n" not in renamed

        @pytest.mark.parametrize("planted", ["import brain", "from brain import Brain", "import pointe.brain",
                                             "from pointe import brain", "from . import brain"])
        def test_a_planted_import_is_found(planted):
            assert "import alpha" in Path("x").read_text()
            (Path("pointe") / "ok.py").write_text("import subprocess, alpha\\ndef f():\\n    pass\\n")
        """})
    before = (root / "tests/test_arbiter.py").read_text()
    import_rename.run(root)
    assert (root / "tests/test_arbiter.py").read_text() == before
    assert import_rename.leftovers(root) == []


def test_code_run_through_a_template_or_a_helper_is_renamed_and_still_runs(tmp_path):
    """A template filled by .format, its sys.modules lookups, the path it is given, and code handed to a helper that runs
    it: tests/test_daemon_import_state.py and tests/test_no_keychain_outside_pytest.py on main."""
    root = tree(tmp_path, {**BASE, "tests/test_t.py": """
        import subprocess, sys
        from pathlib import Path
        ROOT = Path(__file__).resolve().parents[1]
        WATCH = \"\"\"
        import json, sys
        sys.path[0:0] = [{pointe!r}]
        import alpha
        print(json.dumps([getattr(sys.modules.get("alpha"), "VALUE", None), "alpha" in sys.modules, sys.modules["alpha"].VALUE]))
        \"\"\"
        LOADED = \"\"\"
        import sys
        print(sorted(m for m in sys.modules if m.endswith("beta")))
        \"\"\"

        def watch():
            return subprocess.run([sys.executable, "-c", WATCH.format(pointe=str(ROOT / "pointe"))], cwd="/",
                                  capture_output=True, text=True)

        def _child(code):
            return subprocess.run([sys.executable, "-c", code + LOADED], cwd="/", capture_output=True, text=True)

        def child():
            return _child(f"import sys; sys.path[0:0] = [{str(ROOT / 'pointe')!r}]; import beta\\n")
        """})
    sys.path.insert(0, str(root / "tests"))
    try:
        import test_t
        before = (test_t.watch().stdout, test_t.child().stdout)
        assert before == ("[1, true, 1]\n", "['beta']\n"), before
        import_rename.run(root)
        text = (root / "tests/test_t.py").read_text()
        assert 'WATCH.format(pointe=str(ROOT))' in text and "\nfrom pointe import alpha\n" in text
        assert 'sys.modules.get("pointe.alpha")' in text and '"pointe.alpha" in sys.modules' in text
        assert 'sys.modules["pointe.alpha"]' in text
        assert "from pointe import beta" in text
        del sys.modules["test_t"]
        import test_t
        assert (test_t.watch().stdout, test_t.child().stdout) == ("[1, true, 1]\n", "['pointe.beta']\n")
    finally:
        sys.path.remove(str(root / "tests"))
        sys.modules.pop("test_t", None)


def test_code_kept_in_a_constant_and_a_template_finds_the_checkout(tmp_path):
    root = tree(tmp_path, {**BASE, "tests/test_q.py": """
        import subprocess, sys
        from pathlib import Path
        ROOT = Path(__file__).resolve().parents[1]
        PROBE = \"\"\"
        import sys
        sys.path.insert(0, sys.argv[1])
        import alpha
        \"\"\"
        TEMPLATE = "import os, sys; sys.path[:0] = [os.path.join({root!r}, 'pointe')]; import beta"

        def test():
            subprocess.run([sys.executable, "-I", "-c", PROBE, str(ROOT / "pointe"), "more"])
            subprocess.run([sys.executable, "-c", TEMPLATE.format(root=str(ROOT))])
        """})
    import_rename.run(root)
    text = (root / "tests/test_q.py").read_text()
    assert "\nfrom pointe import alpha\n" in text
    assert '[sys.executable, "-I", "-c", PROBE, str(ROOT), "more"]' in text
    assert "sys.path[:0] = [{root!r}]; from pointe import beta" in text


def test_the_package_folder_leaves_the_path_and_the_checkout_takes_its_place(tmp_path):
    root = tree(tmp_path, {**BASE, "tests/test_p.py": """
        import os, subprocess, sys
        from pathlib import Path
        ROOT = Path(__file__).resolve().parents[1]
        sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
        sys.path.insert(0, str(ROOT / "pointe"))
        sys.path[:0] = [str(ROOT / "pointe"), str(ROOT / "tests")]
        sys.path.insert(0, os.path.join(str(ROOT), "pointe"))
        PROBE = f"import sys; sys.path[:0] = [{str(ROOT / 'pointe')!r}]; import alpha"
        subprocess.run([sys.executable, "-c", PROBE])
        """,
        "pointe/tool.py": """
        import os
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run as a script in isolated mode (-I)
        import alpha
        """})
    import_rename.run(root)
    text = (root / "tests/test_p.py").read_text()
    assert 'sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]\n' in text
    assert "sys.path.insert(0, str(ROOT))\n" in text
    assert 'sys.path[:0] = [str(ROOT), str(ROOT / "tests")]\n' in text
    assert "sys.path.insert(0, str(ROOT))\n" in text.split("os.path.join")[0] and "os.path.join" not in text
    assert "PROBE = f\"import sys; sys.path[:0] = [{str(ROOT)!r}]; from pointe import alpha\"" in text
    assert "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run as a" in (
        root / "pointe/tool.py").read_text()


def test_a_module_run_as_a_file_still_runs_isolated_or_not(tmp_path):
    root = tree(tmp_path, {**BASE, "pointe/plain.py": """
        import sys
        import beta

        if __name__ == "__main__":
            print(beta.TWICE)
        """, "pointe/isolated.py": """
        import sys
        from pathlib import Path

        def main():
            import beta
            print(beta.TWICE)

        if __name__ == "__main__":
            sys.path.insert(0, str(Path(__file__).resolve().parent))  # run with python -I: its own folder is not on the path
            main()
        """})
    for args in (["pointe/plain.py"], ["-I", "pointe/isolated.py"]):
        assert subprocess.run([sys.executable, *args], cwd=root, capture_output=True, text=True).stdout == "2\n"
    import_rename.run(root)
    assert "import beta" not in (root / "pointe/plain.py").read_text().replace("from pointe import beta", "")
    for args in (["pointe/plain.py"], ["-I", "pointe/plain.py"], ["-I", "pointe/isolated.py"]):
        got = subprocess.run([sys.executable, *args], cwd=root, capture_output=True, text=True)
        assert got.stdout == "2\n", (args, got.stderr)
    # Imported as the package's module, the file does not touch the path.
    got = subprocess.run([sys.executable, "-c", "import sys; n = len(sys.path); from pointe import plain; print(len(sys.path) - n)"],
                         cwd=root, capture_output=True, text=True)
    assert got.stdout == "0\n", got.stderr


def test_a_tracks_hook_patch_still_applies_after_the_rename(tmp_path):
    """A patch file kept in the checkout, holding a later edit to the daemon: its import lines move with the
    rename, so it still applies to the renamed tree."""
    daemon = "import os\nimport alpha\nimport beta\n\nX = 1\n"
    root = tree(tmp_path, {**BASE, "pointe/daemon.py": daemon})
    (root / "pointe/daemon.py").write_text(daemon.replace("import beta\n", "import beta\nimport latency\n"))
    (root / "tests").mkdir()
    (root / "tests/test_new.py").write_text('import sys\nsys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]\nimport alpha\n')
    subprocess.run(["git", "-C", str(root), "add", "-N", "tests/test_new.py"], check=True)
    patch = subprocess.run(["git", "-C", str(root), "diff"], capture_output=True, text=True, check=True).stdout
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "."], check=True)
    subprocess.run(["git", "-C", str(root), "rm", "-q", "--cached", "tests/test_new.py"], check=True)
    (root / "tests/test_new.py").unlink()
    (root / "dev/patches").mkdir(parents=True)
    (root / "dev/patches/track.patch").write_text(patch)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    import_rename.run(root)
    assert "+from pointe import latency\n" in (root / "dev/patches/track.patch").read_text()
    assert import_rename.leftovers(root) == []
    subprocess.run(["git", "-C", str(root), "apply", "dev/patches/track.patch"], check=True)
    assert "from pointe import beta\nfrom pointe import latency\n" in (root / "pointe/daemon.py").read_text()
    assert (root / "tests/test_new.py").read_text() == "import sys\nsys.path[0:0] = [str(ROOT)]\nfrom pointe import alpha\n"


def test_verify_runs_the_tests_that_hold_code_and_fails_when_one_is_red(tmp_path):
    """Collecting proves the imports, not the code in strings: --verify runs the tests that run code (python -c,
    sys.modules, patch targets), and a red one fails it."""
    root = tree(tmp_path, {**BASE, "tests/test_v.py": """
        import subprocess, sys
        from pathlib import Path
        ROOT = Path(__file__).resolve().parents[1]

        def test_split_code_the_rename_cannot_read():
            got = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import " + "alpha",
                                  str(ROOT / "pointe")])
            assert got.returncode == 0
        """, "tests/test_w.py": "def test_plain():\n    assert True\n"})
    pytest_here = [sys.executable, "-m", "pytest"]
    assert import_rename.targets(root) == ["tests/test_v.py"]
    assert import_rename.verify(root, pytest_here) == 0, "green before the rename"
    import_rename.run(root)
    assert import_rename.leftovers(root) == []
    assert import_rename.verify(root, pytest_here) == 1


def test_verify_never_runs_a_test_of_the_keychain(tmp_path, monkeypatch):
    """These files read or write a real keychain; CI runs them. Nor does --verify pass on CI=1."""
    files = {name: 'import subprocess, sys\nsubprocess.run([sys.executable, "-c", "pass"])\n' for name in import_rename.NEVER_HERE}
    root = tree(tmp_path, {**BASE, **files, "tests/test_v.py": 'import sys\nassert "x" not in sys.modules\n'})
    assert import_rename.targets(root) == ["tests/test_v.py"]
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("POINTE_KEYCHAIN_TESTS", "1")
    seen, real = {}, subprocess.run
    monkeypatch.setattr(import_rename.subprocess, "run", lambda cmd, **kw: real(cmd, **kw) if cmd[0] == "git" else (
        seen.update(cmd=cmd, env=kw["env"]) or subprocess.CompletedProcess(cmd, 0, "", "")))
    import_rename.verify(root, ["pytest"])
    assert "CI" not in seen["env"] and "POINTE_KEYCHAIN_TESTS" not in seen["env"]
    assert not any(name in " ".join(seen["cmd"]) for name in import_rename.NEVER_HERE)


def test_a_second_run_changes_nothing(tmp_path):
    root = tree(tmp_path, {**BASE, "tests/test_x.py": "import alpha\nimport sys\nsys.path.insert(0, 'pointe')\n"})
    first = import_rename.run(root)
    assert first.changed
    snapshot = {p: p.read_bytes() for p in root.rglob("*.py")}
    second = import_rename.run(root)
    assert not second.changed
    assert snapshot == {p: p.read_bytes() for p in root.rglob("*.py")}


def test_the_check_names_what_is_left_and_fails(tmp_path):
    root = tree(tmp_path, {**BASE, "tests/test_x.py": "import alpha\n"})
    import_rename.run(root)
    assert import_rename.leftovers(root) == []
    (root / "tests/test_late.py").write_text('import beta\nimport sys\nsys.modules["alpha"]\n')
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    left = import_rename.leftovers(root)
    assert any("tests/test_late.py:1" in line and "import beta" in line for line in left), left
    assert any("tests/test_late.py:3" in line for line in left), left
    assert subprocess.run([sys.executable, str(ROOT / "tools" / "import_rename.py"), "--check", "--root", str(root)],
                          capture_output=True).returncode == 1


def test_a_hand_rule_whose_text_moved_on_main_stops_the_run(tmp_path, monkeypatch):
    root = tree(tmp_path, {**BASE, "tests/test_x.py": "PATTERN = 'old words'\n"})
    monkeypatch.setattr(import_rename, "HAND", [("tests/test_x.py", "'old words'", "'new words'"),
                                             ("tests/test_x.py", "'gone'", "'other'")])
    with pytest.raises(import_rename.Drift, match="tests/test_x.py.*'gone'"):
        import_rename.run(root)


def test_the_dry_run_writes_nothing(tmp_path):
    root = tree(tmp_path, {**BASE})
    before = {p: p.read_bytes() for p in root.rglob("*.py")}
    report = import_rename.run(root, write=False)
    assert report.changed and "pointe/beta.py" in report.changed
    assert before == {p: p.read_bytes() for p in root.rglob("*.py")}
    assert not (root / "pointe/__init__.py").exists()


@pytest.mark.slow
def test_on_a_copy_of_this_checkout_nothing_flat_is_left(tmp_path):
    copy = tmp_path / "copy"
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout
    for name in filter(None, files.decode().split("\0")):
        source = ROOT / name
        if source.is_file() and not source.is_symlink():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy / name)
    subprocess.run(["git", "init", "-q", str(copy)], check=True)
    subprocess.run(["git", "-C", str(copy), "add", "-A"], check=True)
    import_rename.run(copy)
    assert import_rename.leftovers(copy) == []
    assert not import_rename.run(copy).changed
