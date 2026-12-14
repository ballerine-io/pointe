"""The iPhone UI tests (apps/ios/PointeUITests) ask the app for an element through XCUITest: each `exists`, `frame` or
`isHittable` is a query of the app's element tree, about half a second on CI's loaded simulator. A loop written
`for _ in 0..<n where condition { step }` asks `condition` on every one of its n turns, also after it stopped holding:
settingsItem asked 12 times, about 18 s, for a Settings row that was already in view, and those loops took a large
part of the full tier's two hours. Such a loop stops at the first turn its condition fails:
`for _ in 0..<n { guard condition else { break }; step }`.

    uv run pytest -q tests/test_ui_test_loops.py
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_TESTS = ROOT / "apps" / "ios" / "PointeUITests"
# A loop over a count; `for row in rows where ...` asks once per row and is not one of these.
FILTERED = re.compile(r"\bfor\s+\w+\s+in\s+\d+\s*\.\.[.<]\s*\d+\s+where\s")


def test_no_ui_test_loop_keeps_asking_after_its_condition_stopped_holding():
    found = [f"{f.name}:{n}" for f in sorted(UI_TESTS.glob("*.swift"))
             for n, line in enumerate(f.read_text().splitlines(), 1) if FILTERED.search(line)]
    assert not found, f"`for ... where` asks on every turn; use `guard <condition> else {{ break }}`: {found}"


def test_the_check_finds_the_form_it_refuses():
    assert FILTERED.search("        for _ in 0..<6 where !element.exists { list.swipeUp(velocity: .slow) }")
    assert FILTERED.search("for attempt in 0..<2 where !menu.label.contains(x) {")
    assert not FILTERED.search("        for _ in 0..<6 { guard !element.exists else { break }; list.swipeUp() }")
    assert not FILTERED.search("        for name in names { XCTAssertTrue(app.buttons[name].exists, \"where it was\") }")
    assert not FILTERED.search("        for e in app.buttons.allElementsBoundByIndex where e.exists {")
