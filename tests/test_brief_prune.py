"""The notes the reader keeps on each session (<state>/briefs/<session id>.json) go 30 days after the session was last
seen: a session still on the sidebar keeps its notes however old they are, one that left keeps them 30 days."""

import json
import os
import sys
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import brief  # noqa: E402
from test_orchestrator import add, d  # noqa: E402,F401  (d is the daemon fixture)

NOW = 1796911200.0
DAY = 86400.0


def _notes(folder: Path, sid: str, age_days: float) -> Path:
    folder.mkdir(exist_ok=True, mode=0o700)
    path = folder / f"{sid}.json"
    path.write_text(json.dumps({"brief": {"goal": "Ship the export"}, "size": 10}))
    os.utime(path, (NOW - age_days * DAY, NOW - age_days * DAY))
    return path


def test_notes_of_a_session_gone_30_days_are_deleted_and_the_rest_kept(tmp_path):
    folder = tmp_path / "briefs"
    old, recent, live = _notes(folder, "gone-old", 31), _notes(folder, "gone-recent", 29), _notes(folder, "here", 90)
    other = folder / "readme.txt"
    other.write_text("not a session's notes")
    os.utime(other, (NOW - 90 * DAY, NOW - 90 * DAY))
    assert brief.prune_notes(folder, {"here"}, NOW) == 1
    assert not old.exists() and recent.exists() and live.exists() and other.exists()
    assert live.stat().st_mtime == NOW  # seen now: its 30 days start again when it leaves


def test_a_session_that_leaves_keeps_its_notes_30_days_from_when_it_was_last_seen(tmp_path):
    folder = tmp_path / "briefs"
    path = _notes(folder, "billing", 90)
    brief.prune_notes(folder, {"billing"}, NOW)  # on the sidebar today
    assert brief.prune_notes(folder, set(), NOW + 29 * DAY) == 0 and path.exists()
    assert brief.prune_notes(folder, set(), NOW + 31 * DAY) == 1 and not path.exists()


def test_no_folder_is_nothing_to_do(tmp_path):
    assert brief.prune_notes(tmp_path / "briefs", set(), NOW) == 0


def test_the_daemon_forgets_old_notes_in_its_housekeeping_round(d, monkeypatch):  # noqa: F811
    folder = d.STATE_DIR / "briefs"
    add(d, "s1", "billing")
    real = time.time()
    keep, gone = _notes(folder, "s1", 0), _notes(folder, "s-left", 0)
    for p in (keep, gone):
        os.utime(p, (real - 40 * DAY, real - 40 * DAY))
    monkeypatch.setattr(d, "_NOTES_PRUNED_AT", 0.0)
    d._prune_briefs()
    assert keep.exists() and not gone.exists()
    import inspect

    assert '("forgetting old session notes", _prune_briefs)' in inspect.getsource(d._liveness_round)
