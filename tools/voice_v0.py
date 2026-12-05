"""The `/voice/*` API as v0: every route's method and path, the parameters FastAPI declares for it, the keys it reads
from a JSON body, and the top-level keys of `/voice/status`, written from the code itself.

    uv run --locked python tools/voice_v0.py           compare the code with docs/api/voice-v0.json, exit 1 on a difference
    uv run --locked python tools/voice_v0.py --write   write the file from the code

v0 is frozen (docs/api/voice-v0.md): tests/test_voice_v0_contract.py fails when a route's shape changes. A client the
apps or the page shipped keeps working only while the shape it was built against holds; a new need gets a new route
or a new optional key, and the file is written again in the same change, with the reason in its pull request.
"""
from __future__ import annotations

import ast
import inspect
import json
import os
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs" / "api" / "voice-v0.json"
BODY_READERS = {"_body", "body_of", "pairing_body"}  # the modules' own readers of a JSON body


def _body_keys(endpoint, body: str | None = None, depth: int = 0) -> list[str]:
    """The string keys the endpoint reads from the request's JSON body: `x.get("k")` and `x["k"]` on a name bound to
    `await request.json()` or on that expression itself, and, two calls deep, in a function of the same module the body
    is handed to whole."""
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(endpoint)))
    except (OSError, TypeError, SyntaxError):
        return []

    def is_json(node) -> bool:
        node = node.value if isinstance(node, ast.Await) else node
        return isinstance(node, ast.Call) and (
            (isinstance(node.func, ast.Attribute) and node.func.attr == "json")  # await request.json()
            or (isinstance(node.func, (ast.Name, ast.Attribute))
                and getattr(node.func, "id", getattr(node.func, "attr", "")) in BODY_READERS))

    names = {body} if body else set()
    names |= {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and is_json(n.value)
              for t in n.targets if isinstance(t, ast.Name)}

    def of_body(node) -> bool:
        return (isinstance(node, ast.Name) and node.id in names) or is_json(node)

    keys = set()
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and of_body(n.func.value)
                and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
            keys.add(n.args[0].value)
        elif (isinstance(n, ast.Subscript) and of_body(n.value) and isinstance(n.slice, ast.Constant)
              and isinstance(n.slice.value, str)):
            keys.add(n.slice.value)
        elif (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.In, ast.NotIn))
              and of_body(n.comparators[0]) and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str)):
            keys.add(n.left.value)
        elif isinstance(n, ast.Call) and depth < 2 and any(of_body(a) for a in n.args):
            callee = _resolve(endpoint, n.func)
            if not (inspect.isfunction(callee) or inspect.ismethod(callee)):
                continue
            try:
                params = list(inspect.signature(callee).parameters)
            except (TypeError, ValueError):
                continue
            for i, arg in enumerate(n.args):
                if of_body(arg) and i < len(params):
                    keys |= set(_body_keys(callee, params[i], depth + 1))
    return sorted(keys)


def _resolve(endpoint, func):
    """The function a call names, `f(...)` or `x.f(...)`, from the endpoint's module or the closure it was made in."""
    scope = dict(getattr(endpoint, "__globals__", {}))
    code, cells = getattr(endpoint, "__code__", None), getattr(endpoint, "__closure__", None) or ()
    if code is not None:
        for name, cell in zip(code.co_freevars, cells):
            try:
                scope[name] = cell.cell_contents
            except ValueError:
                pass
    if isinstance(func, ast.Name):
        return scope.get(func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in scope:
        return getattr(scope[func.value.id], func.attr, None)
    return None


def _params(params) -> dict:
    return {p.alias or p.name: {"required": p.field_info.is_required()} for p in params}


def routes(app) -> list[dict]:
    from fastapi.routing import APIRoute, APIWebSocketRoute

    out = []
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/voice"):
            continue
        if isinstance(route, APIRoute):
            dep = route.dependant
            for method in sorted(route.methods - {"HEAD"}):
                out.append({"method": method, "path": path, "path_params": sorted(p.name for p in dep.path_params),
                            "query": _params(dep.query_params), "headers": _params(dep.header_params),
                            "body": _params(dep.body_params), "body_keys": _body_keys(route.endpoint)})
        elif isinstance(route, APIWebSocketRoute):
            out.append({"method": "WEBSOCKET", "path": path, "path_params": sorted(p.name for p in route.dependant.path_params),
                        "query": _params(route.dependant.query_params)})
    return sorted(out, key=lambda r: (r["path"], r["method"]))


def status_keys(daemon) -> list[str]:
    """The keys `/voice/status` carries for a daemon with nothing joined, no call and no phone, asked as the page asks
    (its cookie, on the Mac's loopback). Other keys appear only when something is so: optional by design."""
    from fastapi.testclient import TestClient

    page = TestClient(daemon.app, base_url="http://127.0.0.1:7860", cookies={"pointe_local": daemon.PAGE_KEY})
    got = page.get("/voice/status")
    got.raise_for_status()
    return sorted(got.json())


def schema() -> dict:
    """Imports the daemon against a throwaway state folder, as the tests do, and reads its routes."""
    if "daemon" not in sys.modules:
        state = Path(tempfile.mkdtemp(prefix="voice-v0-"))
        (state / "token").write_text("v0")
        os.environ["CLAUDE_VOICE_STATE"] = str(state)
        os.environ.setdefault("CLAUDE_VOICE_SKIP_KEY_CHECK", "1")
    sys.path[0:0] = [str(ROOT / "pointe")]
    import daemon

    return {"version": "v0", "status_keys": status_keys(daemon), "routes": routes(daemon.app)}


def differences(frozen: dict, now: dict) -> tuple[list[str], list[str]]:
    """What breaks a v0 client (a route, parameter, body key or status key gone or changed; a parameter now required),
    and what is only new (a route, an optional parameter, a key read or shown)."""
    breaks, new = [], []
    was = {(r["method"], r["path"]): r for r in frozen["routes"]}
    is_ = {(r["method"], r["path"]): r for r in now["routes"]}
    for key in sorted(was.keys() - is_.keys()):
        breaks.append(f"{key[0]} {key[1]}: gone")
    for key in sorted(is_.keys() - was.keys()):
        new.append(f"{key[0]} {key[1]}: new route")
    for key in sorted(was.keys() & is_.keys()):
        a, b, where = was[key], is_[key], f"{key[0]} {key[1]}"
        if a.get("path_params") != b.get("path_params"):
            breaks.append(f"{where}: path parameters {a.get('path_params')} -> {b.get('path_params')}")
        for part in ("query", "headers", "body"):
            for name in sorted(set(a.get(part) or {}) - set(b.get(part) or {})):
                breaks.append(f"{where}: {part} parameter {name} gone")
            for name, spec in sorted((b.get(part) or {}).items()):
                if name not in (a.get(part) or {}):
                    (breaks if spec["required"] else new).append(f"{where}: new {'required ' if spec['required'] else ''}{part} parameter {name}")
                elif spec["required"] and not a[part][name]["required"]:
                    breaks.append(f"{where}: {part} parameter {name} is now required")
        for name in sorted(set(a.get("body_keys") or []) - set(b.get("body_keys") or [])):
            breaks.append(f"{where}: body key {name} no longer read")
        for name in sorted(set(b.get("body_keys") or []) - set(a.get("body_keys") or [])):
            new.append(f"{where}: body key {name} read")
    for name in sorted(set(frozen["status_keys"]) - set(now["status_keys"])):
        breaks.append(f"GET /voice/status: key {name} gone")
    for name in sorted(set(now["status_keys"]) - set(frozen["status_keys"])):
        new.append(f"GET /voice/status: key {name} new")
    return breaks, new


def main(argv: list[str]) -> int:
    got = schema()
    if "--write" in argv:
        SCHEMA.parent.mkdir(parents=True, exist_ok=True)
        SCHEMA.write_text(json.dumps(got, indent=1) + "\n")
        print(f"wrote {SCHEMA.relative_to(ROOT)}: {len(got['routes'])} routes, {len(got['status_keys'])} status keys")
        return 0
    breaks, new = differences(json.loads(SCHEMA.read_text()), got)
    for line in breaks:
        print(f"breaks v0: {line}")
    for line in new:
        print(f"new, not recorded: {line}")
    return 1 if breaks or new else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
