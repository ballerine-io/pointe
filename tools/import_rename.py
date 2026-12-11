#!/usr/bin/env python3
"""Pointe's own modules are imported from the package (`from pointe import brain`), never flat (`import brain`).

    python3 tools/import_rename.py [--root DIR]             rewrite the checkout; a second run changes nothing
    python3 tools/import_rename.py --dry-run [--root DIR]   name the files it would change, write nothing
    python3 tools/import_rename.py --check [--root DIR]     exit 1 while anything flat is left, and name it
    python3 tools/import_rename.py --verify [--root DIR]    --check, then the suite collects and the tests that run code in
                                                       strings pass (targets(); never a keychain test)

A script, not a diff: run it on main once and on each branch after its rebase. What it does:
- adds pointe/__init__.py;
- rewrites every import of a module in pointe/ (and its folders: harnesses/, api/): `import a, os` -> `import os; from pointe
  import a` in place, so no line moves; `from a import x` -> `from pointe.a import x`;
- the same inside strings that name a module: patch targets, sys.modules keys, __import__ and import_module, and
  Python code a file runs (`python -c`, exec, and the constants, templates and helper parameters that code is built
  from: _Code); import-shaped text anywhere else is data and stays as written;
- takes pointe/ off sys.path wherever it is put there and puts the checkout there instead, so an import the rename
  missed fails loudly instead of loading a second copy of a module;
- gives a module run as a file (`python pointe/x.py`, with or without -I) the checkout on its path;
- then the hand edits in HAND: tests that read import statements as text. An edit whose text is no longer found
  stops the run (Drift): main moved under it, and the rule needs a look.
A module beside the importing file with the same name is that folder's own (tests/e2e/latency.py, bench/fleet/turns.py)
and is left alone. The script and its own test are left alone too: they hold flat imports as data.
"""

from __future__ import annotations

import argparse
import ast
import os
import warnings
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

PKG = "pointe"
EXCLUDE = {"tools/import_rename.py", "tests/test_import_rename.py"}
INIT = '"""Pointe\'s modules, imported as `from pointe import <module>` (tools/import_rename.py)."""\n'
BOOT = "if not __package__:  # run as a file (python pointe/<name>.py): the package is in the folder above this one\n"
NON_PY = re.compile(r"^(bin/[^/]+|.*\.sh|\.github/workflows/.*\.ya?ml)$")

# Edits no rule above can make: (file, text on main, text after). Each one is checked on every run.
HAND: list[tuple[str, str, str]] = [
    (".github/workflows/apps.yml", """sys.path.insert(0, "pointe"); import footprint;""",
     """sys.path.insert(0, "."); from pointe import footprint;"""),
    ("tests/test_no_telemetry.py", r'''re.search(r"^import no_telemetry\b", source, re.M)''',
     r'''re.search(r"^from pointe import no_telemetry\b", source, re.M)'''),
    ("tests/test_sinks.py", "    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}\n",
     "    imported |= {n.module.removeprefix(\"pointe.\") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)"
     " and n.module != \"pointe\"}\n    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)"
     " and n.module == \"pointe\" for a in n.names}\n"),
    ("tests/test_node.py", '    assert "node" in loaded\n', '    assert "pointe.node" in loaded\n'),
    ("tests/test_inbox_cli.py", "str(Path(inbox_cli.__file__).parent)]", "str(Path(inbox_cli.__file__).parent.parent)]"),
    # The journal keeps the daemon's own lines by logger name, which is the module's: now pointe.<module>.
    ("pointe/daemon.py", 'filter=lambda r: r["name"] in ("__main__", "daemon", "sessions", "remote"))',
     'filter=lambda r: r["name"] in ("__main__", "pointe.daemon", "pointe.sessions", "pointe.remote"))'),
    ("tests/test_guests.py", """assert ("daemon", "people: Dana asked shop""", """assert ("pointe.daemon", "people: Dana asked shop"""),
    ("tests/test_log_tracebacks.py", 'r.update(name="daemon"))', 'r.update(name="pointe.daemon"))'),
    # The modules a child loaded, by name: now pointe.<module>.
    ("tests/test_no_keychain_outside_pytest.py", 'print("LOADED " + json.dumps(sorted(m for m, mod in',
     'print("LOADED " + json.dumps(sorted(m.removeprefix("pointe.") for m, mod in'),
    # pointe service's CI check reads the footprint of the installed copy: the package's parent goes on the path.
    (".github/workflows/test.yml", """sys.path.insert(0, sys.argv[1]); import footprint\n""",
     """sys.path.insert(0, sys.argv[1]); from pointe import footprint\n"""),
    (".github/workflows/test.yml", """in w for w in own), own' ~/.pointe/9.9.9/pointe\n""",
     """in w for w in own), own' ~/.pointe/9.9.9\n"""),
    ("tests/test_footprint.py", '''imports = set(re.findall(r"^import (\\w+)|^from (\\w+) import", text, re.M))''',
     '''imports = set(re.findall(r"^import (\\w+)|^from (?!pointe\\b)(\\w+) import|^from pointe import (\\w+)", text, re.M))'''),
    # The connector's image copies its three modules: they go in a pointe/ package folder, run from there.
    ("deploy/connector/Dockerfile",
     r"""COPY pointe/connector.py pointe/agent_fleet.py pointe/nodelink.py /app/
RUN printf '#!/bin/sh\nexec /opt/connector/bin/python -I /app/connector.py "$@"\n'""",
     r"""COPY pointe/__init__.py pointe/connector.py pointe/agent_fleet.py pointe/nodelink.py /app/pointe/
RUN printf '#!/bin/sh\nexec /opt/connector/bin/python -I /app/pointe/connector.py "$@"\n'"""),
]


class Drift(Exception):
    """A hand edit's text is on neither side: the file changed on main since the rule was written."""


@dataclass
class Report:
    changed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _files(root: Path) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout.decode()
    return [f for f in out.split("\0") if f and (root / f).is_file() and not (root / f).is_symlink()]


def _modules(files: list[str]) -> set[str]:
    top = {f[len(PKG) + 1:-3] for f in files if f.startswith(PKG + "/") and f.endswith(".py") and f.count("/") == 1}
    top.discard("__init__")
    top |= {f.split("/")[1] for f in files if f.startswith(PKG + "/") and f.endswith(".py") and f.count("/") >= 2}
    return top  # harnesses/, and any folder of modules a branch adds (api/)


class _Tree:
    def __init__(self, root: Path):
        self.root = root
        self.files = _files(root)
        self.set = set(self.files)
        self.top = _modules(self.files)
        self.dirs = {f.rsplit("/", 1)[0] for f in self.files if "/" in f}

    def ours(self, path: str, head: str) -> bool:
        """`import head` in `path` loads Pointe's module, not one beside the file."""
        if head not in self.top:
            return False
        if path.startswith(PKG + "/"):
            return True
        folder = path.rsplit("/", 1)[0] if "/" in path else ""
        local = f"{folder}/{head}" if folder else head
        return f"{local}.py" not in self.set and local not in self.dirs


# ---------- source positions ----------

class _Src:
    def __init__(self, text: str):
        self.text = text
        self.raw = text.encode()
        self.starts = [0]
        for i, b in enumerate(self.raw):
            if b == 10:
                self.starts.append(i + 1)
        self.edits: list[tuple[int, int, bytes]] = []

    def span(self, node) -> tuple[int, int]:
        return (self.starts[node.lineno - 1] + node.col_offset, self.starts[node.end_lineno - 1] + node.end_col_offset)

    def seg(self, node) -> str:
        a, b = self.span(node)
        return self.raw[a:b].decode()

    def put(self, node, new: str) -> None:
        a, b = self.span(node)
        if self.raw[a:b] != new.encode():
            self.edits.append((a, b, new.encode()))

    def insert(self, offset: int, new: str) -> None:
        self.edits.append((offset, offset, new.encode()))

    def result(self) -> str:
        out, last = self.raw, None
        for a, b, new in sorted(self.edits, key=lambda e: (e[0], e[1]), reverse=True):
            if last is not None and b > last:
                raise ValueError(f"overlapping edits at byte {a}")
            out, last = out[:a] + new + out[b:], a
        return out.decode()


# ---------- the rules ----------

POINTE_DIR = [re.compile(r"^str\((?P<b>.+) / (?P<q>[\"'])" + PKG + r"(?P=q)\)$"),
              re.compile(r"^(?P<b>.+) / (?P<q>[\"'])" + PKG + r"(?P=q)$"),
              re.compile(r"^os\.path\.join\((?P<b>.+), (?P<q>[\"'])" + PKG + r"(?P=q)\)$")]
SELF_DIR = {"os.path.dirname(os.path.abspath(__file__))": "os.path.dirname(os.path.dirname(os.path.abspath(__file__)))",
            "str(Path(__file__).resolve().parent)": "str(Path(__file__).resolve().parents[1])",
            "str(Path(__file__).parent)": "str(Path(__file__).parent.parent)",
            "str(HERE)": "str(HERE.parent)"}


def _pointe_dir(text: str) -> str | None:
    """The checkout, for an expression that names its pointe/ folder."""
    if text in ('"pointe"', "'pointe'"):
        return '"."'
    for pattern in POINTE_DIR:
        m = pattern.match(text)
        if m:
            base = m["b"]
            return f"str({base})" if text.startswith("str(") else base
    return None


def _is_sys(node, *attrs: str) -> bool:
    for attr in reversed(attrs):
        if not (isinstance(node, ast.Attribute) and node.attr == attr):
            return False
        node = node.value
    return isinstance(node, ast.Name) and node.id == "sys"


def _alias(a: ast.alias) -> str:
    return a.name + (f" as {a.asname}" if a.asname else "")


def _import(ours, node: ast.Import) -> str | None:
    parts: list[str] = []
    group: list[str] = []
    need_pkg: list[str] = []
    touched = False

    def flush():
        if group:
            parts.append(f"from {PKG} import " + ", ".join(group))
            group.clear()

    for a in node.names:
        head = a.name.split(".")[0]
        if not ours(head, node.lineno):
            flush()
            parts.append("import " + _alias(a))
            continue
        touched = True
        if "." not in a.name:
            group.append(_alias(a))
        elif a.asname:
            flush()
            mod, leaf = a.name.rsplit(".", 1)
            parts.append(f"from {PKG}.{mod} import {leaf} as {a.asname}")
        else:  # `import harnesses.x` binds `harnesses` and loads x
            flush()
            if head not in need_pkg:
                parts.append(f"from {PKG} import {head}")
                need_pkg.append(head)
            parts.append(f"import {PKG}.{a.name}")
    flush()
    return "; ".join(parts) if touched else None


CODE_IMPORT = re.compile(r"(?P<lead>^|[;\n\"'\]]|\\n)(?P<ind>[ \t]*)import (?P<names>[A-Za-z_][\w.]*(?: as \w+)?"
                         r"(?:, *[A-Za-z_][\w.]*(?: as \w+)?)*)")
CODE_FROM = re.compile(r"\bfrom (?P<mod>[A-Za-z_]\w*)(?P<rest>(?:\.\w+)* import\b)")
CODE_DIR = re.compile(r"str\((?P<b>[\w.()\[\]]+) / (?P<q>[\"'])" + PKG + r"(?P=q)\)"
                      r"|os\.path\.join\((?P<j>[^,()]+(?:\([^()]*\))?), (?P<r>[\"'])" + PKG + r"(?P=r)\)")


CODE_MODULES = [  # in a string's source text, so a quote may be escaped: sys.modules.get(\"daemon\")
    re.compile(r"(?P<a>sys\.modules(?:\.(?:get|pop|setdefault)\(|\[)\s*\\?(?P<q>[\"']))(?P<mod>[A-Za-z_]\w*)(?=(?:\.\w+)*\\?(?P=q))"),
    re.compile(r"(?P<a>\\?(?P<q>[\"']))(?P<mod>[A-Za-z_]\w*)(?=(?:\.\w+)*\\?(?P=q)\s+(?:not\s+)?in\s+sys\.modules\b)")]


def _code(tree: _Tree, path: str, text: str) -> str:
    """Python code inside a string literal's source text, with its flat imports and its sys.modules keys rewritten."""
    def one(m):
        items = [s.strip() for s in m["names"].split(",")]
        runs: list[tuple[bool, list[str]]] = []  # in their order: `import no_telemetry, os` keeps no_telemetry first
        for s in items:
            name = s.split(" ")[0]
            mine = "." not in name and tree.ours(path, name)
            if runs and runs[-1][0] == mine:
                runs[-1][1].append(s)
            else:
                runs.append((mine, [s]))
        if not any(mine for mine, _ in runs):
            return m.group(0)
        new = "; ".join((f"from {PKG} import " if mine else "import ") + ", ".join(names) for mine, names in runs)
        return m["lead"] + m["ind"] + new

    text = CODE_IMPORT.sub(one, text)
    text = CODE_FROM.sub(lambda m: f"from {PKG}.{m['mod']}{m['rest']}" if tree.ours(path, m["mod"]) else m.group(0), text)
    for pattern in CODE_MODULES:
        text = pattern.sub(lambda m: m["a"] + (f"{PKG}." if tree.ours(path, m["mod"]) else "") + m["mod"], text)
    if "sys.path" in text:
        text = CODE_DIR.sub(lambda m: f"str({m['b']})" if m["b"] else m["j"], text)
    return text


RUNS_CODE = {"exec", "compile", "eval"}
TEMPLATE_METHODS = {"format", "replace", "strip", "lstrip", "rstrip", "dedent"}


class _Code:
    """The string literals of a file that hold Python code it runs, and only those: import-shaped text anywhere else is
    data (a test feeding "import brain" to a reader of imports). Code is the argument after "-c" and what exec() runs,
    and every string it is built from: a constant it names, a template it fills (.format, .replace, +, dedent), and for
    a helper's parameter, what each call of the helper passes."""

    def __init__(self, module: ast.Module):
        self.scope: dict[int, ast.AST] = {}
        for f in [module, *(n for n in ast.walk(module) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))]:
            for n in ast.walk(f):
                self.scope[id(n)] = f  # the innermost, as the walk reaches inner functions later
        self.assigned: dict[tuple[int, str], list] = {}
        for n in ast.walk(module):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) and n.value else []
            for t in targets:
                if isinstance(t, ast.Name):
                    self.assigned.setdefault((id(self.scope[id(n)]), t.id), []).append(n.value)
        self.module = module
        self.functions = {f.name: f for f in ast.walk(module) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.calls = [c for c in ast.walk(module) if isinstance(c, ast.Call)]
        self.strings: set[int] = set()
        self._names: dict[tuple[int, str], set[int]] = {}
        for n in ast.walk(module):
            if isinstance(n, (ast.List, ast.Tuple)):
                for i, e in enumerate(n.elts[:-1]):
                    if isinstance(e, ast.Constant) and e.value == "-c":
                        self.strings |= self.of(n.elts[i + 1])
            elif isinstance(n, ast.Call) and getattr(n.func, "id", None) in RUNS_CODE and n.args:
                self.strings |= self.of(n.args[0])

    def of(self, node) -> set[int]:
        """The string literals this expression's text is made from."""
        if isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            return {id(node)}
        if isinstance(node, ast.BinOp):
            return self.of(node.left) | self.of(node.right)
        if isinstance(node, ast.IfExp):
            return self.of(node.body) | self.of(node.orelse)
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name == "dedent" and node.args:
                return self.of(node.args[0])
            if name in TEMPLATE_METHODS and isinstance(node.func, ast.Attribute):
                return self.of(node.func.value)
            return set()
        if isinstance(node, ast.Name):
            return self._name(node)
        return set()

    def _name(self, node: ast.Name) -> set[int]:
        scope = self.scope.get(id(node), self.module)
        key = (id(scope), node.id)
        if key not in self._names:
            self._names[key] = set()  # a name built from itself ends here
            self._names[key] = self._resolve(scope, node.id)
        return self._names[key]

    def _resolve(self, scope, name: str) -> set[int]:
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            params = [a.arg for a in [*scope.args.posonlyargs, *scope.args.args]]
            if name in params or name in [a.arg for a in scope.args.kwonlyargs]:
                out: set[int] = set()
                for call in self.calls:
                    callee = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
                    if callee != scope.name:
                        continue
                    i = params.index(name) if name in params else None
                    if i is not None and i < len(call.args):
                        out |= self.of(call.args[i])
                    out |= set().union(*(self.of(k.value) for k in call.keywords if k.arg == name))
                return out
        values = self.assigned.get((id(scope), name)) or self.assigned.get((id(self.module), name), [])
        return set().union(*(self.of(v) for v in values))


def _docstrings(module: ast.Module) -> set[int]:
    out = set()
    for n in ast.walk(module):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def _string_targets(module: ast.Module) -> list:
    """The outermost string literals: plain strings and f-strings, never a part of an f-string."""
    inner = {id(v) for n in ast.walk(module) if isinstance(n, ast.JoinedStr) for v in ast.walk(n) if v is not n}
    return [n for n in ast.walk(module) if id(n) not in inner and (
        isinstance(n, ast.JoinedStr) or (isinstance(n, ast.Constant) and isinstance(n.value, str)))]


def _prefixed(src: _Src, node) -> None:
    """"daemon.X" -> "pointe.daemon.X": after the opening quote (and an f prefix)."""
    text = src.seg(node)
    m = re.match(r"^([rRfFbBuU]*[\"'])", text)
    src.put(node, m.group(1) + PKG + "." + text[m.end():])


def _head_of(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split(".")[0]
    if isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant):
        return node.values[0].value.split(".")[0] or None
    return None


def rewrite(tree: _Tree, path: str, text: str, notes: list[str]) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)  # an invalid escape in a test file is its own business
        module = ast.parse(text)
    src = _Src(text)
    claimed: set[int] = set()  # string nodes a structural rule rewrote already
    firsts = sorted((n.lineno, _puts_pointe_first(src, n)) for n in ast.walk(module) if _path_statement(n))

    def ours(head: str, line: int) -> bool:
        """As tree.ours, and a module beside the file loses to pointe/ when the last path change before puts it first."""
        if tree.ours(path, head):
            return True
        before = [first for at, first in firsts if at < line]
        return head in tree.top and bool(before) and before[-1]
    takes_path = {t.id for n in module.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                  and isinstance(n.value.value, str) and "sys.argv[1]" in n.value.value and "sys.path" in n.value.value
                  for t in n.targets if isinstance(t, ast.Name)}  # PROBE = "...sys.path.insert(0, sys.argv[1])..."

    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            new = _import(ours, node)
            if new is not None:
                src.put(node, new)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            head = node.module.split(".")[0]
            if ours(head, node.lineno):
                seg = src.seg(node)
                src.put(node, re.sub(r"^from\s+" + re.escape(node.module), f"from {PKG}.{node.module}", seg, count=1))
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            first = node.args[0] if node.args else None
            head = _head_of(first) if first is not None else None
            if name in ("setattr", "delattr", "patch") and head and isinstance(first, ast.Constant) \
                    and "." in first.value and tree.ours(path, head):
                _prefixed(src, first)
                claimed.add(id(first))
            elif name == "import_module" and head and tree.ours(path, head):
                _prefixed(src, first)
                claimed.add(id(first))
            elif name == "__import__" and isinstance(first, ast.Constant) and head and tree.ours(path, head):
                src.put(node, f'__import__("{PKG}.{first.value}").{head}')
                claimed.add(id(first))
            elif name in ("get", "pop", "setdefault") and isinstance(func, ast.Attribute) \
                    and _is_sys(func.value, "modules") and head and isinstance(first, ast.Constant) and tree.ours(path, head):
                _prefixed(src, first)
                claimed.add(id(first))
            elif isinstance(func, ast.Attribute) and func.attr in ("insert", "append") and _is_sys(func.value, "path"):
                arg = node.args[-1] if node.args else None
                if arg is not None:
                    _path_entry(src, path, arg, notes)
            for kw in node.keywords:  # cwd=ROOT / "pointe" for `python -c` code: the checkout instead
                if kw.arg == "cwd" and any(isinstance(a, (ast.List, ast.Tuple)) and any(
                        isinstance(e, ast.Constant) and e.value == "-c" for e in a.elts) for a in node.args):
                    base = _pointe_dir(src.seg(kw.value))
                    if base is not None and base != '"."':
                        src.put(kw.value, base)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) \
                and node.value.func.attr == "setitem" and len(node.value.args) == 3 and _is_sys(node.value.args[0], "modules") \
                and isinstance(node.value.args[1], ast.Constant) and tree.ours(path, _head_of(node.value.args[1]) or ""):
            # monkeypatch.setitem(sys.modules, "x", fake): `from pointe import x` reads the package's attribute first
            call, key = node.value, node.value.args[1].value
            src.put(node, src.seg(call).replace(f'"{key}"', f'"{PKG}.{key}"', 1).replace(f"'{key}'", f'"{PKG}.{key}"', 1)
                    + f'; {src.seg(call.func.value)}.setattr("{PKG}.{key}", sys.modules["{PKG}.{key}"], raising=False)')
            claimed.add(id(call.args[1]))
        elif isinstance(node, ast.Subscript) and _is_sys(node.value, "modules"):
            key = node.slice
            head = _head_of(key)
            if isinstance(key, ast.Constant) and head and tree.ours(path, head):
                _prefixed(src, key)
                claimed.add(id(key))
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)) \
                and _is_sys(node.comparators[0], "modules"):
            head = _head_of(node.left)
            if isinstance(node.left, ast.Constant) and head and tree.ours(path, head):
                _prefixed(src, node.left)
                claimed.add(id(node.left))
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Subscript) \
                and _is_sys(node.targets[0].value, "path") and isinstance(node.value, ast.List):
            _path_list(src, path, node.value)
        elif isinstance(node, (ast.List, ast.Tuple)):  # [python, "-c", "...sys.path.insert(0, sys.argv[1])...", ROOT/pointe]
            for i, e in enumerate(node.elts):
                if (isinstance(e, ast.Name) and e.id in takes_path) or (
                        isinstance(e, (ast.Constant, ast.JoinedStr, ast.BinOp)) and "sys.argv[1]" in src.seg(e)
                        and "sys.path" in src.seg(e)):
                    for later in node.elts[i + 1:i + 2]:
                        base = _pointe_dir(src.seg(later))
                        if base is not None:
                            src.put(later, base)

    docs = _docstrings(module)
    code = _Code(module)
    for node in ast.walk(module):  # WATCH.format(pointe=str(ROOT / "pointe")) for `sys.path[0:0] = [{pointe!r}]`
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            texts = [src.seg(n) for n in ast.walk(module) if id(n) in code.of(node.func.value) & code.strings]
            for kw in node.keywords:
                base = _pointe_dir(src.seg(kw.value)) if kw.arg else None
                if base is not None and base != '"."' and any(
                        "sys.path" in line and "{" + kw.arg in line for t in texts for line in t.splitlines()):
                    src.put(kw.value, base)
    for node in _string_targets(module):
        if id(node) in docs or id(node) in claimed or id(node) not in code.strings:
            continue
        seg = src.seg(node)
        if "import " not in seg and "sys.path" not in seg:
            continue
        new = _code(tree, path, seg)
        if new != seg:
            src.put(node, new)

    if path.startswith(PKG + "/") and path.count("/") == 1:
        _bootstrap(module, src, path, text)
    return src.result()


def _path_statement(node) -> bool:
    return (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Subscript)
            and _is_sys(node.targets[0].value, "path")) or (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "insert"
        and _is_sys(node.func.value, "path") and len(node.args) == 2)


def _puts_pointe_first(src: _Src, node) -> bool:
    first = node.args[1] if isinstance(node, ast.Call) else (
        node.value.elts[0] if isinstance(node.value, ast.List) and node.value.elts else None)
    return first is not None and _pointe_dir(src.seg(first)) is not None


def _path_entry(src: _Src, path: str, node, notes: list[str]) -> None:
    text = src.seg(node)
    base = _pointe_dir(text)
    if base is None and path.startswith(PKG + "/"):
        base = SELF_DIR.get(text)
        if text == "str(HERE)" and "HERE = Path(__file__).resolve().parent\n" not in src.text:
            notes.append(f"{path}: sys.path gets str(HERE), and HERE is not this file's folder: left as it is")
            base = None
    if base is not None:
        src.put(node, base)


def _path_list(src: _Src, path: str, node: ast.List) -> None:
    out: list[str] = []
    for e in node.elts:
        text = src.seg(e)
        base = _pointe_dir(text)
        text = base if base is not None else text
        if text not in out:
            out.append(text)
    old = [src.seg(e) for e in node.elts]
    if out != old:
        src.put(node, "[" + ", ".join(out) + "]")


def _bootstrap(module: ast.Module, src: _Src, path: str, text: str) -> None:
    """A module run as a file finds the package: the checkout goes on its path, only when it is not imported as one."""
    if BOOT in text or not any(isinstance(n, ast.If) and "__main__" in ast.unparse(n.test) for n in module.body):
        return
    if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("insert", "append")
           and _is_sys(n.func.value, "path") for n in ast.walk(module)):
        return  # it puts its own folder on the path, which the path rule turned into the checkout

    def mine(stmt) -> bool:
        return any(e[0] >= src.span(stmt)[0] and e[1] <= src.span(stmt)[1] for e in src.edits) and any(
            isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(stmt))

    first = next((s for s in module.body if mine(s)), None)
    if first is None:
        return
    offset = src.starts[first.lineno - 1]
    src.insert(offset, BOOT.replace("<name>", Path(path).stem) + "    import os\n    import sys\n\n"
               "    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n")


def _patch(tree: _Tree, text: str, notes: list[str], name: str) -> str:
    """A patch kept in the checkout (dev/patches/): each import line and pointe/-on-the-path line it adds, removes or
    keeps as context, as the rename writes it, so the patch applies to the renamed tree.
    One line stays one line, so the hunks' counts hold."""
    out, target = [], None
    for line in text.splitlines(keepends=True):
        if line.startswith("+++ "):
            target = line[4:].strip().removeprefix("b/")
        elif target and target.endswith(".py") and line[:1] in " +-" and not line.startswith(("--- ", "+++ ")):
            body = line[1:].rstrip("\n")
            stripped = body.lstrip()
            if stripped.startswith(("import ", "from ")) or (stripped.startswith("sys.path") and PKG in stripped):
                try:
                    new = rewrite(tree, target, stripped, notes)
                except SyntaxError:
                    notes.append(f"{name}: {stripped[:60]!r} is part of a longer statement: left as it is")
                    new = stripped
                line = line[0] + body[:len(body) - len(stripped)] + new + line[1 + len(body):]
        out.append(line)
    return "".join(out)


# ---------- the run ----------

def run(root: Path, write: bool = True) -> Report:
    root = Path(root)
    tree = _Tree(root)
    report = Report()
    new_files: dict[str, str] = {}
    init = f"{PKG}/__init__.py"
    if init not in tree.set and not (root / init).exists():
        new_files[init] = INIT
    for path in tree.files:
        if path in EXCLUDE or not path.endswith((".py", ".patch")):
            continue
        text = (root / path).read_text()
        if path.endswith(".patch"):
            new = _patch(tree, text, report.notes, path)
        else:
            try:
                new = rewrite(tree, path, text, report.notes)
            except SyntaxError as e:
                report.notes.append(f"{path}: not Python 3 ({e.msg}): left as it is")
                continue
        if new != text:
            new_files[path] = new
    for path, old, new in HAND:
        text = new_files.get(path) or ((root / path).read_text() if (root / path).exists() else "")
        if old in text:
            new_files[path] = text.replace(old, new)
        elif new not in text:
            raise Drift(f"{path}: neither {old!r} nor {new!r} is there: main moved; look at the rule in HAND")
    for path, text in sorted(new_files.items()):
        report.changed.append(path)
        if write:
            (root / path).write_text(text)
    if write and init in new_files:
        subprocess.run(["git", "-C", str(root), "add", "--intent-to-add", init], capture_output=True)
    return report


def leftovers(root: Path) -> list[str]:
    """Every flat import, name in a string, or pointe/ on sys.path still in the checkout, as `path:line: text`."""
    root = Path(root)
    tree = _Tree(root)
    found: list[str] = []
    alt = "|".join(sorted(tree.top, key=len, reverse=True))
    if f"{PKG}/__init__.py" not in tree.set and not (root / PKG / "__init__.py").exists():
        found.append(f"{PKG}/__init__.py: missing")
    for path in tree.files:
        if path in EXCLUDE:
            continue
        text = (root / path).read_text(errors="replace")
        if path.endswith(".py"):
            try:
                after = rewrite(tree, path, text, [])
            except SyntaxError:
                continue
            if after != text:
                old, new = text.splitlines(), after.splitlines()
                if len(old) == len(new):
                    found += [f"{path}:{i + 1}: {a.strip()[:140]}" for i, (a, b) in enumerate(zip(old, new)) if a != b]
                else:
                    found.append(f"{path}: the rename would still change it")
        elif path.endswith(".patch"):
            if _patch(tree, text, [], path) != text:
                found.append(f"{path}: a hunk still has a flat import line")
        elif NON_PY.match(path) and alt:
            for i, line in enumerate(text.splitlines(), 1):
                if re.search(r"(?<!from pointe )\bimport (" + alt + r")\b", line) and ("python" in line or "-c" in line):
                    found.append(f"{path}:{i}: {line.strip()[:140]}")
    for path, old, new in HAND:
        if (root / path).exists() and old in (root / path).read_text():
            found.append(f"{path}: hand edit not made: {old[:80]!r}")
    return found


PYTEST = ["uv", "run", "--locked", "--group", "test-tools", "pytest", "--runslow", "-n", "2"]
# A reference to a module the collection cannot check: code in a string, a sys.modules key, a patch target.
RUNS_STRINGS = re.compile(r"""["']-c["']|sys\.modules|\bexec\(|import_module\(|__import__\(|"""
                          r"""\b(?:setattr|delattr|patch)\(\s*["']""" + PKG + r"""\.""")
# They read or write a real keychain: CI runs them, --verify never does.
NEVER_HERE = ("tests/test_key_save.py", "tests/test_uninstall.py", "tests/test_chrome_keychain.py",
              "tests/test_openclaw_device.py")


def targets(root: Path) -> list[str]:
    """The test files whose references to Pointe's modules only a run can check, and those a hand edit changed."""
    root = Path(root)
    hand = {path for path, _old, _new in HAND}
    out = []
    for path in _Tree(root).files:
        if not (path.startswith("tests/") and Path(path).name.startswith("test_") and path.endswith(".py")):
            continue
        if path.startswith("tests/e2e/") or path in EXCLUDE or path in NEVER_HERE:
            continue
        if path in hand or RUNS_STRINGS.search((root / path).read_text(errors="replace")):
            out.append(path)
    return out


def verify(root: Path, pytest: list[str] = PYTEST) -> int:
    """Run targets(root) as tools/test-changed runs the inner loop: never a test marked keychain (tests/conftest.py)."""
    files = targets(root)
    env = {k: v for k, v in os.environ.items() if k not in ("CI", "POINTE_KEYCHAIN_TESTS")}
    print(f"running the {len(files)} test files that hold code in strings, sys.modules keys or patch targets")
    got = subprocess.run([*pytest, "-q", "-p", "no:cacheprovider", *files], cwd=root, env=env, capture_output=True,
                         text=True)
    print("\n".join(got.stdout.strip().splitlines()[-30:]))
    if got.returncode != 0:
        print(got.stderr[-2000:], file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)
    if args.check or args.verify:
        left = leftovers(args.root)
        for line in left:
            print(line)
        if left:
            print(f"{len(left)} left: run tools/import_rename.py, then look at what it cannot reach", file=sys.stderr)
            return 1
        print("nothing flat is left")
        if args.verify:
            got = subprocess.run(["uv", "run", "--locked", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                                  "tests/", "--ignore=tests/e2e", "--runslow"], cwd=args.root, capture_output=True,
                                 text=True)
            tail = got.stdout.strip().splitlines()[-1:] or [""]
            print("collect:", tail[0])
            if got.returncode != 0:
                print(got.stdout[-4000:], got.stderr[-2000:], file=sys.stderr)
                return 1
            return verify(args.root)
        return 0
    try:
        report = run(args.root, write=not args.dry_run)
    except Drift as e:
        print(f"stopped: {e}", file=sys.stderr)
        return 2
    for note in report.notes:
        print("note:", note)
    print(("would change" if args.dry_run else "changed"), len(report.changed), "files")
    for path in report.changed:
        print(" ", path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
