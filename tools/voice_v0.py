"""The `/voice/*` API as v0: every route's method and path, the parameters FastAPI declares for it, the keys it reads
from a JSON body (and which it requires), the top-level keys of `/voice/status` with their JSON types, and the
messages the daemon sends on a call's socket with their keys, written from the code itself.

    uv run --locked python tools/voice_v0.py           compare the code with docs/api/voice-v0.json, exit 1 on a difference
    uv run --locked python tools/voice_v0.py --write   write the file from the code; refused while anything breaks v0
    uv run --locked python tools/voice_v0.py --write --allow-break   write it anyway: a break decided on purpose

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


def _body_keys(endpoint, body: str | None = None, depth: int = 0) -> dict[str, dict]:
    """The string keys the endpoint reads from the request's JSON body, each with whether a body without it fails:
    `x["k"]` on a name bound to `await request.json()` (or on that expression itself) is required, unless the same key is
    also read as `x.get("k")` or tested with `"k" in x`, which make it optional. Followed two calls deep, into a function
    of the same module the body is handed to whole."""
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(endpoint)))
    except (OSError, TypeError, SyntaxError):
        return {}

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

    required, optional, deeper = set(), set(), []
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and of_body(n.func.value)
                and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
            optional.add(n.args[0].value)
        elif (isinstance(n, ast.Subscript) and of_body(n.value) and isinstance(n.slice, ast.Constant)
              and isinstance(n.slice.value, str)):
            required.add(n.slice.value)
        elif (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.In, ast.NotIn))
              and of_body(n.comparators[0]) and isinstance(n.left, ast.Constant) and isinstance(n.left.value, str)):
            optional.add(n.left.value)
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
                    deeper.append(_body_keys(callee, params[i], depth + 1))
    keys = {k: {"required": k in required and k not in optional} for k in required | optional}
    for found in deeper:
        for k, spec in found.items():
            keys[k] = {"required": keys.get(k, {"required": False})["required"] or spec["required"]}
    return dict(sorted(keys.items()))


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


def json_type(value) -> str:
    return ("null" if value is None else "bool" if isinstance(value, bool) else "number" if isinstance(value, (int, float))
            else "string" if isinstance(value, str) else "list" if isinstance(value, list) else "object")


def status(daemon) -> dict[str, str]:
    """The keys `/voice/status` carries for a daemon with nothing joined, no call and no phone, asked as the page asks
    (its cookie, on the Mac's loopback), each with its JSON type: the apps decode them by type. Other keys appear only
    when something is so: optional by design."""
    from fastapi.testclient import TestClient

    daemon.no_voice = lambda: None  # a daemon with its voice, whatever keys this machine has: no_voice null, as key_refused
    # and an empty secret store: the status says which keys are there, and this tool never reads this machine's Keychain
    # (on 2026-12-06 two agents' runs read the owner's, 8 items each). tests/test_no_keychain_outside_pytest.py
    daemon.vendors.from_store = lambda name, timeout=5: None
    page = TestClient(daemon.app, base_url="http://127.0.0.1:7860", cookies={"pointe_local": daemon.PAGE_KEY})
    got = page.get("/voice/status")
    got.raise_for_status()
    return {k: json_type(v) for k, v in sorted(got.json().items())}


CALL_MODULES = ("daemon.py", "calllink.py", "phone.py")  # what the daemon sends on a call's socket (phone.py describes it)


def _typed(node) -> tuple[str, dict] | None:
    """A dict literal with a constant "type" and only constant keys: (its type, its fields)."""
    if not isinstance(node, ast.Dict) or not node.keys or not all(isinstance(k, ast.Constant) and isinstance(k.value, str)
                                                                  for k in node.keys):
        return None
    fields = dict(zip((k.value for k in node.keys), node.values))
    kind = fields.get("type")
    return (kind.value, fields) if isinstance(kind, ast.Constant) and isinstance(kind.value, str) else None


def messages(modules=CALL_MODULES) -> dict[str, list[str]]:
    """The text messages the daemon sends on a call's socket (/voice/call, /voice/phone), which the apps and the page
    decode by "type", with the keys each carries: every dict literal with a constant "type" that goes into json.dumps,
    directly or through a name in the same function (`ping = {...}; ping["heard_ms"] = ...; json.dumps(ping)`: a key
    set on that name counts too). A type built in two places carries the keys of both."""
    out: dict[str, set] = {}
    for name in modules:
        tree = ast.parse((ROOT / "pointe" / name).read_text())
        for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            body = list(ast.walk(scope)) if scope is not tree else [n for n in ast.walk(tree)]
            dumped = [n.args[0] for n in body if isinstance(n, ast.Call) and n.args and isinstance(n.func, ast.Attribute)
                      and n.func.attr == "dumps" and getattr(n.func.value, "id", "") == "json"]
            bound = {t.id: n.value for n in body if isinstance(n, ast.Assign) and _typed(n.value)
                     for t in n.targets if isinstance(t, ast.Name)}
            for arg in dumped:
                literal = bound.get(arg.id) if isinstance(arg, ast.Name) else arg
                found = _typed(literal)
                if not found:
                    continue
                keys = set(found[1]) - {"type"}
                if isinstance(arg, ast.Name):  # keys set on the name before it is sent
                    keys |= {n.targets[0].slice.value for n in body if isinstance(n, ast.Assign)
                             and isinstance(n.targets[0], ast.Subscript) and getattr(n.targets[0].value, "id", "") == arg.id
                             and isinstance(n.targets[0].slice, ast.Constant)}
                out.setdefault(found[0], set()).update(keys)
    return {k: sorted(v) for k, v in sorted(out.items())}


def schema() -> dict:
    """Imports the daemon against a throwaway state folder, as the tests do, and reads its routes."""
    if "pointe.daemon" not in sys.modules:
        state = Path(tempfile.mkdtemp(prefix="voice-v0-"))
        (state / "token").write_text("v0")
        os.environ["CLAUDE_VOICE_STATE"] = str(state)
        os.environ.setdefault("CLAUDE_VOICE_SKIP_KEY_CHECK", "1")
    sys.path[0:0] = [str(ROOT)]
    from pointe import daemon

    return {"version": "v0", "status": status(daemon), "messages": messages(), "routes": routes(daemon.app)}


def differences(frozen: dict, now: dict) -> tuple[list[str], list[str]]:
    """What breaks a v0 client (a route, parameter, body key, status key or call message key gone or changed; a
    parameter or a body key now required; a status value of another type), and what is only new (a route, an optional
    parameter or body key, a key shown, a message)."""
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
        for part, what in (("query", "query parameter"), ("headers", "headers parameter"), ("body", "body parameter"),
                           ("body_keys", "body key")):
            old_, now_ = a.get(part) or {}, b.get(part) or {}
            for name in sorted(set(old_) - set(now_)):
                breaks.append(f"{where}: {what} {name} gone" if part != "body_keys" else f"{where}: body key {name} no longer read")
            for name, spec in sorted(now_.items()):
                if name not in old_:
                    (breaks if spec["required"] else new).append(
                        f"{where}: new {'required ' if spec['required'] else ''}{what} {name}" if part != "body_keys"
                        else f"{where}: body key {name} read{', required' if spec['required'] else ''}")
                elif spec["required"] and not old_[name]["required"]:
                    breaks.append(f"{where}: {what} {name} is now required")
                elif old_[name]["required"] and not spec["required"]:
                    new.append(f"{where}: {what} {name} is now optional")
    for name, kind in sorted(frozen["status"].items()):
        got = now["status"].get(name)
        if got is None:
            breaks.append(f"GET /voice/status: key {name} gone")
        elif got != kind and kind != "null":
            breaks.append(f"GET /voice/status: key {name} is {got}, was {kind}")
        elif got != kind:
            new.append(f"GET /voice/status: key {name} is {got}, was null")
    for name in sorted(set(now["status"]) - set(frozen["status"])):
        new.append(f"GET /voice/status: key {name} new")
    for kind, keys in sorted(frozen["messages"].items()):
        if kind not in now["messages"]:
            breaks.append(f"call message {kind}: no longer sent")
            continue
        for key in sorted(set(keys) - set(now["messages"][kind])):
            breaks.append(f"call message {kind}: key {key} gone")
        for key in sorted(set(now["messages"][kind]) - set(keys)):
            new.append(f"call message {kind}: key {key} new")
    for kind in sorted(set(now["messages"]) - set(frozen["messages"])):
        new.append(f"call message {kind}: new")
    return breaks, new


def main(argv: list[str]) -> int:
    got = schema()
    breaks, new = differences(json.loads(SCHEMA.read_text()), got) if SCHEMA.exists() else ([], [])
    for line in breaks:
        print(f"breaks v0: {line}")
    if "--write" in argv:
        if breaks and "--allow-break" not in argv:
            print("not written: the lines above break apps already installed. Keep the old shape, or, for a break decided "
                  "on purpose, --write --allow-break and say why in the pull request.")
            return 1
        SCHEMA.parent.mkdir(parents=True, exist_ok=True)
        SCHEMA.write_text(json.dumps(got, indent=1) + "\n")
        print(f"wrote {SCHEMA.relative_to(ROOT)}: {len(got['routes'])} routes, {len(got['status'])} status keys, "
              f"{len(got['messages'])} call messages")
        return 0
    for line in new:
        print(f"new, not recorded: {line}")
    return 1 if breaks or new else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
