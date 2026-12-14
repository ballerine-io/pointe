"""Every route an app screen calls is open to the phone's key (guards._PHONE_PATHS), derived from the Swift client
itself, so a new screen cannot drift: the docs track found Approvals, Agents and People settings missing, each a 403
on the iPhone. The few routes only the Mac app calls (Settings, Phone: the page's own) are named here with why."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pointe import guards  # noqa: E402

SOURCES = [ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI", ROOT / "apps" / "PointeKit" / "Sources" / "PointeKit"]
# The Mac app's Settings, Phone: they make and show the phone's own pairing code, so a phone's key never reaches them
# (phone_pairing.install, the_page).
# Add a voice (API.addVoice) opens the Mac's key window, and its look again (API.recheckVoice) runs when the Mac app comes
# to the front: only the Mac app calls them; the phone's stage only says where to add the key.
# "Tell me when it's done" (Handoffs.swift): the menu's list of watches and its Stop watching are a screen's, and the phone
# is not a screen for them (api/handoffs.py answers only on loopback); the phone shows /voice/status `watching`, a count.
# The Sessions manager's Tell me when done (SessionsManager.swift) is the Mac app's for the same reason.
# A watch a voice proposed (status `watch_proposals`) a paired phone's key confirms or drops, on a call or not: the
# routes take only those from it.
# Allow for what paired through the relay (door.py): on the Mac only.
# Since you were last here (Since.swift): the Mac menu reads it from the Mac it runs on, never from a paired machine; the
# iPhone does not show it, and it holds what you sent and the things you said you would do.
MAC_ONLY = {"/voice/phone/invite", "/voice/phone/routes", "/voice/phone/unpair", "/voice/key", "/voice/recheck",
            "/voice/handoffs", "/voice/handoffs/cancel", "/voice/handoffs/tell", "/voice/link/allow", "/voice/link/deny",
            "/voice/since"}


def app_paths() -> set[str]:
    found = set()
    for folder in SOURCES:
        for f in folder.rglob("*.swift"):
            for raw in re.findall(r'"(voice/[^"]*)"', f.read_text()):
                path = "/" + re.sub(r"\\\([^)]*\)", "x", raw).split("?")[0]
                found.add(path)
    return found


def test_the_client_is_read():
    paths = app_paths()
    assert {"/voice/status", "/voice/approvals", "/voice/agents/x/replies"} <= paths, sorted(paths)


def test_every_route_an_app_screen_calls_takes_the_phones_key():
    missing = sorted(p for p in app_paths() - MAC_ONLY if not guards.phone_path(p))
    assert not missing, f"open these to the phone in guards._PHONE_PATHS: {missing}"


def test_the_mac_only_routes_stay_closed_to_the_phone_and_a_name_is_one_segment():
    assert not any(guards.phone_path(p) for p in MAC_ONLY)
    assert guards.phone_path("/voice/agents/hermes") and guards.phone_path("/voice/agents/hermes/replies")
    assert not guards.phone_path("/voice/agents/hermes/token") and not guards.phone_path("/voice/agents/a/b/replies")
    # The apps' conversation with an agent and its profile (Direct.swift, AgentProfile.swift).
    assert guards.phone_path("/voice/direct") and guards.phone_path("/voice/agents/hermes/profile")
    assert not guards.phone_path("/voice/agents/a/b/profile") and not guards.phone_path("/voice/direct/x")


def test_the_phone_answers_a_watch_a_voice_proposed_and_never_reads_the_list():
    assert all(guards.phone_path(p) for p in ("/voice/handoffs/codes", "/voice/handoffs/confirm", "/voice/handoffs/drop"))
    assert not guards.phone_path("/voice/handoffs") and not guards.phone_path("/voice/handoffs/tell")
    assert not guards.phone_path("/voice/handoffs/cancel")
