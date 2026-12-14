"""How CI spreads its two slowest jobs over several runners: the iPhone UI tests (ui.yml, `ios-ui-shard`) by suite, and
the page's tests (test.yml, `page-shard`) by file. Each split is balanced by the seconds each suite or file took in CI,
recorded in tools/ci_shards.json.

Shard 1 runs everything the other shards do not name: a suite or file newer than the record runs there, and one the
record names that is gone costs nothing. So between them the shards run every test, whatever the record says. Shard 1
also runs its job's extra steps (FIRST), and the split gives it that much less of the rest.

    python3 -I tools/ci_shards.py ios-ui <shard> <shards>   xcodebuild's -only-testing/-skip-testing options, one a line
    python3 -I tools/ci_shards.py page <shard> <shards>     pytest's paths and --ignore options, one a line
    python3 -I tools/ci_shards.py check-ios-ui <folder>     the run ran each test its options chose and no other
    python3 -I tools/ci_shards.py record ios-ui <log>...    record again from full runs' xcodebuild logs (or job logs)
    python3 -I tools/ci_shards.py record page <junit>...    record again from the page shards' junit files (timing-page-*)
"""

import collections
import json
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "tools" / "ci_shards.json"
UI_TESTS = ROOT / "apps" / "ios" / "PointeUITests"
TARGET = "PointeUITests"
# Seconds of shard 1's extra steps. ios-ui: the bundle's refusal check and the meeting screens (5 minutes together on
# 2026-12-13). page: a second collection of the whole suite and the serial page tests.
FIRST = {"ios-ui": 300, "page": 70}
_CASE = re.compile(r"Test Case '-\[PointeUITests\.(\w+) (\w+)\]' (passed|failed|skipped) \(([0-9.]+) seconds\)")
_DECLARED = re.compile(r"^\s*(?:@\w+\s+)*(?:override\s+)?func (test\w*)\(\)", re.M)
_CLASS = re.compile(r"\bclass (\w+)\s*:\s*XCTestCase\b")


def split(weights: dict[str, float], shards: int, first: float = 0) -> list[list[str]]:
    """The names in `weights`, the longest first, each to the shard with the fewest seconds so far; shard 1 starts at
    `first`. Ties go to the lower shard, so one record always splits the same way."""
    load = [float(first)] + [0.0] * (shards - 1)
    out: list[list[str]] = [[] for _ in range(shards)]
    for name, secs in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0])):
        i = min(range(shards), key=lambda j: (load[j], j))
        load[i] += secs
        out[i].append(name)
    return out


def _named(parts: list[list[str]], shard: int) -> list[str]:
    if not parts[shard - 1]:
        raise SystemExit(f"shard {shard} of {len(parts)} names nothing: record again (tools/ci_shards.py record)")
    return sorted(parts[shard - 1])


def ios_ui(shard: int, shards: int, weights: dict[str, float]) -> list[str]:
    """The options that select shard `shard` of `shards`: shards 2 and up by suite, shard 1 the target without theirs."""
    if shards == 1:
        return [f"-only-testing:{TARGET}"]
    parts = split(weights, shards, FIRST["ios-ui"])
    if shard > 1:
        return [f"-only-testing:{TARGET}/{suite}" for suite in _named(parts, shard)]
    return [f"-only-testing:{TARGET}", *(f"-skip-testing:{TARGET}/{s}" for s in sorted(s for p in parts[1:] for s in p))]


def page(shard: int, shards: int, weights: dict[str, float]) -> list[str]:
    """The paths that select shard `shard` of `shards`: shards 2 and up by file, shard 1 tests/ without theirs. A file
    the record names that is gone is left out of the split: pytest refuses a path that does not exist."""
    if shards == 1:
        return ["tests/"]
    parts = split({f: s for f, s in weights.items() if (ROOT / f).is_file()}, shards, FIRST["page"])
    if shard > 1:
        return _named(parts, shard)
    return ["tests/", *(f"--ignore={f}" for f in sorted(f for p in parts[1:] for f in p))]


def declared() -> dict[str, list[str]]:
    """The tests apps/ios/PointeUITests declares, by suite: a file's `func test...()` are its one XCTestCase class's (an
    extension of that class in the file included)."""
    suites: dict[str, list[str]] = {}
    for f in sorted(UI_TESTS.glob("*.swift")):
        text = f.read_text()
        tests, classes = _DECLARED.findall(text), _CLASS.findall(text)
        if tests and len(classes) != 1:
            raise SystemExit(f"{f.relative_to(ROOT)}: {len(tests)} tests and {len(classes)} XCTestCase classes; "
                             "tools/ci_shards.py takes a file's tests as its one class's")
        for suite in classes:
            suites.setdefault(suite, []).extend(tests)
    return suites


def chosen(options: list[str], tests: set[str]) -> set[str]:
    """The tests of `tests` ("Suite/test") that xcodebuild runs given `options`: -only-testing and -skip-testing of the
    target, a suite or one test."""
    def hits(option: str, test: str) -> bool:
        name = option.split(":", 1)[1].split("/")
        return name[0] == TARGET and test.split("/")[:len(name) - 1] == name[1:]
    only = [o for o in options if o.startswith("-only-testing:")]
    skip = [o for o in options if o.startswith("-skip-testing:")]
    return {t for t in tests if any(hits(o, t) for o in only) and not any(hits(o, t) for o in skip)}


def every_test() -> set[str]:
    return {f"{s}/{t}" for s, tests in declared().items() for t in tests}


def expected(shard: int, shards: int, weights: dict[str, float]) -> set[str]:
    """Each test shard `shard` of `shards` must run, as "Suite/test"."""
    return chosen(ios_ui(shard, shards, weights), every_test())


def ran(folder: Path) -> set[str]:
    """Each test with an outcome line in a shard's logs, as "Suite/test". The run once more counts: a test the runner
    crashed under has an outcome line only there."""
    names: set[str] = set()
    for f in (Path(folder) / "xcodebuild.log", Path(folder) / "xcodebuild-again.log"):
        if f.exists():
            names |= {f"{s}/{t}" for s, t, _, _ in _CASE.findall(f.read_text(errors="replace"))}
    return names


def check(got: set[str], mine: set[str]) -> list[str]:
    """Why a shard did not run each of its tests and no other; empty when it did."""
    problems = []
    if missing := sorted(mine - got):
        problems.append(f"{len(missing)} of its tests did not run: {', '.join(missing)}")
    if extra := sorted(got - mine):
        problems.append(f"{len(extra)} tests ran that are not its own: {', '.join(extra)}")
    return problems


def _junit_file(classname: str) -> str:
    parts = classname.split(".")
    for i in range(len(parts), 0, -1):
        if (ROOT / ("/".join(parts[:i]) + ".py")).is_file():
            return "/".join(parts[:i]) + ".py"
    return "/".join(parts) + ".py"


def record_ios_ui(logs: list[Path]) -> dict[str, int]:
    """Seconds per suite: the sum of its tests' median times over `logs` (a test run twice in one log: its longer run)."""
    times = collections.defaultdict(list)
    for log in logs:
        once: dict[str, float] = {}
        for s, t, _, secs in _CASE.findall(Path(log).read_text(errors="replace")):
            once[f"{s}/{t}"] = max(once.get(f"{s}/{t}", 0.0), float(secs))
        for test, secs in once.items():
            times[test].append(secs)
    suites: collections.Counter = collections.Counter()
    for test, secs in times.items():
        suites[test.split("/")[0]] += statistics.median(secs)
    return {s: round(v) for s, v in sorted(suites.items())}


def record_page(junits: list[Path]) -> dict[str, int]:
    """Seconds per test file: the median over `junits` of the sum of its tests' times."""
    runs = []
    for junit in junits:
        files: collections.Counter = collections.Counter()
        for case in ET.parse(junit).getroot().iter("testcase"):
            files[_junit_file(case.get("classname", ""))] += float(case.get("time") or 0)
        runs.append(files)
    names = set().union(*runs) if runs else set()
    return {f: round(statistics.median(r.get(f, 0.0) for r in runs)) for f in sorted(names)}


def main(argv: list[str]) -> int:
    weights = json.loads(RECORD.read_text())
    if argv[:1] in (["ios-ui"], ["page"]) and len(argv) == 3:
        shard, shards = int(argv[1]), int(argv[2])
        if not 1 <= shard <= shards:
            raise SystemExit(f"no shard {shard} of {shards}")
        print("\n".join((ios_ui if argv[0] == "ios-ui" else page)(shard, shards, weights[argv[0]])))
        return 0
    if argv[:1] == ["check-ios-ui"] and len(argv) == 2:
        folder = Path(argv[1])
        if not (folder / "options.txt").exists():
            print(f"no options.txt in {folder}: the run did not start")
            return 1
        options = (folder / "options.txt").read_text().split()
        tests = every_test()
        got, mine = ran(folder), chosen(options, tests)
        problems = [f"chooses no test: {o}" for o in options if o.startswith("-only-testing:") and not chosen([o], tests)]
        problems += check(got, mine)
        print(f"{len(got & mine)} of its {len(mine)} tests ran")
        print("\n".join(problems))
        return 1 if problems else 0
    if argv[:2] in (["record", "ios-ui"], ["record", "page"]) and len(argv) > 2:
        files = [Path(a) for a in argv[2:]]
        weights[argv[1]] = record_ios_ui(files) if argv[1] == "ios-ui" else record_page(files)
        RECORD.write_text(json.dumps(weights, indent=1, sort_keys=True) + "\n")
        print(f"{argv[1]}: {len(weights[argv[1]])} entries, {sum(weights[argv[1]].values())} s")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
