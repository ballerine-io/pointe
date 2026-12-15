"""How often Pointe asks "are you sure?" about the commands agents run, and what it misses (pointe/risky.py).

Three numbers, only useful together: a rule that asked about nothing would have the best rate.

- Asked: over bench/results/readout_corpus.jsonl (described in bench/readout_bench.py), each command counted as often as
  it was run. The corpus cuts a command at 300 characters, so what stood after the cut is not judged.
- Missed: the commands tests/test_risky.py says it must ask about, and it does not.
- Known misses: the commands it is known to let through, each a stated limit (docs/features/risky-confirm.md).

It exits 1 when more than MOST_ASKED of the commands ask, or one is missed. No command is run.

  uv run --locked python bench/risky_bench.py [--list]
"""

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(ROOT / "tests")]

from pointe import risky  # noqa: E402

MOST_ASKED = 0.005  # of the commands an agent runs


def asked() -> tuple[Counter, int, list[dict]]:
    """(commands asked about, by reason; all of them; the rows asked about)."""
    rows = [json.loads(line) for line in (ROOT / "bench" / "results" / "readout_corpus.jsonl").read_text().splitlines() if line]
    found = [{**row, "risk": risk} for row in rows if (risk := risky.command(row["command"], row["cwd"]))]
    by = Counter()
    for row in found:
        by[row["risk"]] += row["seen"]
    return by, sum(row["seen"] for row in rows), found


def tables() -> tuple[list[str], list[str]]:
    """(the commands it must ask about, the known misses), from the tests that hold them."""
    import test_risky

    must = [c for table in test_risky.MUST_ASK.values() for c in table]
    return must, test_risky.KNOWN_MISSES


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    args.add_argument("--list", action="store_true", help="name each command asked about, and each known miss")
    args = args.parse_args()
    os.environ["HOME"] = "/Users/dev"
    by, total, rows = asked()
    must, known = tables()
    missed = [c for c in must if risky.command(c, "/work/shop") is None]
    asks = sum(by.values())
    print(f"asked:        {asks} of {total} commands ({100 * asks / total:.2f}%; at most {100 * MOST_ASKED:.1f}%)")
    for reason, n in by.most_common():
        print(f"              {n:3}  it {reason}")
    print(f"missed:       {len(missed)} of {len(must)} that must ask")
    print(f"known misses: {sum(risky.command(c, '/work/shop') is None for c in known)} of {len(known)} stated limits")
    for c in missed:
        print(f"  MISSED {c!r}")
    if args.list:
        for row in rows:
            print(f"  asked  {row['seen']:3}  {row['command'][:100]!r}")
        for c in known:
            print(f"  known  {c!r}")
    return int(asks > total * MOST_ASKED or bool(missed))


if __name__ == "__main__":
    sys.exit(main())
