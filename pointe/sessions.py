"""The Claude Code sessions the voice can talk to.

The registry outlives browser connections: sessions register once (from `/voice` or the
launcher's SessionStart hook) and stay until their process exits. Each connection turns
the registry into Pipecat bus workers, one per session (daemon.ClaudeSessionWorker). No Pipecat here: a node imports this.
"""

import asyncio
import json
import math
import os
import re
import secrets
import subprocess
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field, fields
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Awaitable, Callable

from loguru import logger

from pointe.agent_relay import RELAY_MARK, SIDE_MARK
from pointe import focus as focus_rules
from pointe import labels
from pointe import statefile
from pointe.artifacts import Turn
from pointe.brief import FINAL_MARK, agent_finding, excerpt, human_text
from pointe.echo import NUMBERS
from pointe.progress import step_of
from pointe.guards import _NO, _WEAK_YES, _YES, strip_tasks

Feed = Callable[["Session", str, bool], Awaitable[None]]

VOICE_PREFIX = "[Voice request from the user, relayed by their voice assistant"
# A person the owner invited to this machine, while the machine delivers their send (guests.py): the tag names them,
# so the agent never takes their words for the owner's. "" is the owner, whose tag is VOICE_PREFIX, unchanged.
SENDER: ContextVar[str] = ContextVar("pointe_sender", default="")
_PERSON_RELAY = re.compile(r"\[Voice request from [^\[\]\n]{1,60}, a person invited to this machine, relayed by ")


# An agent framework (harnesses/agent.py) reads who spoke, as a chat names who typed: a spoken request is the speaker's
# own, as typed text would be (docs/agents.md, "How agents see your voice"). Coding sessions keep the tags above.
OWNER_FALLBACK = "the owner"
_SPOKEN = re.compile(r"\[[^\[\]\n]{1,120}, by voice through Pointe[,\] #]")


def person_prefix(name: str) -> str:
    return f"[Voice request from {name}, a person invited to this machine, relayed by {name}'s voice assistant"


def _label(name: str) -> str:
    return " ".join(name.replace("[", " ").replace("]", " ").split())[:40]


def speaker_prefix(owner: str) -> str:
    """The tag an agent framework reads on a spoken request: the owner by name ("" is OWNER_FALLBACK), or the person
    the owner shared the agent with, named as such. Never put on a relay of another agent's reply (agent_relay)."""
    owner, who = _label(owner) or OWNER_FALLBACK, _label(SENDER.get())
    if who:
        return f"[{who}, by voice through Pointe, a person {owner} shared this agent with"
    return f"[{owner}, by voice through Pointe"


# Words Pointe passes on that are not the user's: another agent's reply (agent_relay.frame, RELAY_MARK), a conflict
# check, and a side chat's messages (sidechat.py, SIDE_MARK). A coding session reads the voice tag as the user's typed
# prompt (the channel's instructions), so none ever carries it: each begins with its own frame, which the channel names
# as data (voice_message).
CONFLICT_MARK = "[A conflict check from Pointe, not the user's words"
NOT_THE_USERS = (RELAY_MARK, CONFLICT_MARK, SIDE_MARK)


def conflict_check(question: str) -> str:
    """A conflict card's question, as the session it asks reads it: Pointe's own frame, never the user's tag."""
    return (f"{CONFLICT_MARK} #{secrets.token_hex(2)}: your report and another session's seem to disagree; the user "
            f"tapped Ask on Pointe's conflict card, and Pointe wrote the question. Answer it, and change nothing on its "
            f"account alone.]\n{question}")


def from_a_voice(text: str) -> bool:
    """The line came through Pointe (a voice, the owner's or a person's, or Pointe's own frame): not something typed in
    the session's terminal."""
    return (VOICE_PREFIX in text or bool(_PERSON_RELAY.search(text)) or bool(_SPOKEN.match(text.lstrip()))
            or text.lstrip().startswith(NOT_THE_USERS))


LIVENESS_SECS = 5


@dataclass
class Session:
    id: str
    name: str
    cwd: str
    pid: int = 0  # 0: a harness whose sessions are not a local process (a service, a remote thread)
    transcript: str = ""
    home: str = ""  # Claude Code: the config dir (CLAUDE_CONFIG_DIR) it runs under, for a second account; "" is ~/.claude
    harness_data: dict = field(default_factory=dict)  # what one harness keeps per session; persisted
    inbox_socket: str | None = None
    inbox_token: str | None = None
    channel_url: str | None = None  # launch mode: its voice channel, with permission relay
    # Per-session state, so two sessions never share a permission prompt or a request gate.
    permission_id: str | None = None
    permission_text: str | None = None
    permission_delivered_at: float = float("inf")
    permission_read_at: float = 0.0
    joining: bool = False  # registered in the middle of the turn that ran /pointe:voice
    permission_cut: bool = False
    permission_spoken: str = ""  # the exact words a yes approves; empty: only the terminal can approve
    permission_answer: object = None  # a future, while Claude Code's PermissionRequest hook waits on the voice
    permission_full: str = ""  # what a tap approves: the tool, then its input, never the model's description
    permission_exact: str = ""  # the same before hidden characters are written as escapes: what a scoped yes matches
    permission_note: str = ""  # the session model's description: one line, capped, shown apart as its note
    permission_truncated: bool = False  # the preview came cut short: a tap may deny it, never approve it
    permission_masked: bool = False  # another machine masked a part of it: what runs is not all shown, so only a no counts here
    permission_unshown: bool = False  # its card cannot show what a yes lets change (shows_everything): a tap answers it
    permission_since: float | None = None  # when it arrived: a background session can wait on it for long
    permission_until: float = 0.0  # when the voice lets go of it: far off for a session on a night shift (nightshift.PARK_SECS)
    tone: int | None = None  # its sound before a report (tones.py): given at its first report, then kept
    last_delegation_at: float = 0.0
    busy: bool = False
    # The prompt it waits at in its own terminal, in its harness's word ("permission prompt"), read from the harness
    # (Claude Code: `claude agents --json`). The voice does not hold that prompt and cannot answer it. "" when none.
    blocked_on: str = ""
    blocked_since: float | None = None
    active_at: float = 0.0  # when its record last moved: a prompt read before that is stale
    followed: bool = False  # follow_transcript runs for it (on the hub while a call is up) and keeps busy and active_at
    followed_to: tuple[str, int, float] | None = None  # (transcript, offset, when): where the last follower stopped
    # Claude Code set the voice's last message aside instead of giving it to Claude (post_inbox reads its receipt):
    # held for approval in its terminal, or refused by its settings. None when not, or no longer.
    held_at: float | None = None
    refused_at: float | None = None
    stop_asked_at: float | None = None  # the user said stop and the harness ends the turn at its next step: not yet ended
    # Idle tracking for orchestrator nudges: set at turn end, cleared when it works again.
    idle_since: float | None = None
    failed_at: float | None = None  # its last turn stopped on an error, then
    needs: dict | None = None  # {"need": what it waits for, "unblock": what the user could say}
    nudged_at: float = 0.0
    dismissed_wait: float | None = None  # the wait the user waved off; a new wait is nudged again
    named_by: str = "folder"  # "folder", "title" (Claude Code's session title) or "user"; a user's name is never replaced
    # Its short label (pointe/labels.py): `label` for the screens, `spoken_label` for speech, and the name they came from
    # ("<named_by>:<name>"). Kept once given, so it is stable while a title changes (Registry.label_of).
    label: str = ""
    spoken_label: str = ""
    label_from: str = ""
    left_at: float = 0.0  # when it left the voice (Registry.remove): the Sessions manager's "left 14:02"
    brief: dict | None = None  # the voice's notes on this session (brief.py); kept in STATE_DIR/briefs
    brief_size: int = 0  # how much of the transcript those notes have read
    open_questions: list[str] = field(default_factory=list)  # what its last report left to the user
    deadlines: list[str] = field(default_factory=list)
    urgency: str = "normal"
    typed_approval: str = ""
    on_hold: bool = False  # the user said to hold this session: a broadcast skips it, and only its name reaches it
    quiet: bool = False  # the user said to keep it quiet (scale.py): no reader call until it needs them or is named
    noise: int = 0  # harness messages kept out of the feed: "how much was junk" has an answer
    harness: str = "claude-code"  # which coding agent runs it: harnesses/ (claude-code, opencode)
    machine: str = ""  # the node it runs on; "" is this machine. Its adapter is harnesses.of(session), never get()
    # Whose session it is, when not this person's: a name, on a machine somebody invited this voice to
    # (docs/design/people-and-machines.md). "" is mine. Somebody else's never wins a name against mine (name_groups).
    owner: str = ""
    turn_mine: bool = False  # this voice sent it a request and no report has come since: that report is said, not held
    # The machine refused this voice's last send: {"why", "busy": {by, since}, "at"} (hub_nodes.Hub.send). None when not.
    turned_down: dict | None = None
    turn: Turn = field(default_factory=Turn)  # what the turn in progress touched (show while it says)
    artifacts: list = field(default_factory=list)  # what the last finished turn touched, for its report
    step: tuple[float, str] | None = None  # (when, what): its newest tool use, in progress.step_of's fixed words

    def alive(self) -> bool:
        from pointe import harnesses

        return harnesses.of(self).alive(self)


PERSISTED = ("id", "name", "named_by", "cwd", "pid", "transcript", "inbox_socket", "inbox_token", "channel_url",
             "permission_id", "permission_text", "permission_since", "permission_cut", "permission_full", "permission_spoken",
             "permission_note", "permission_truncated", "permission_masked", "permission_unshown",
             "harness", "home", "harness_data", "machine", "tone", "owner", "quiet",
             "label", "spoken_label", "label_from",
             "blocked_on", "blocked_since", "nudged_at")  # a request that waits, and what `load` makes of it: _asked_before
MAX_DEPARTED = 20
# What is kept of a session that left, across a restart (the Sessions manager's Left the voice): never its inbox token.
DEPARTED_KEPT = ("id", "name", "named_by", "cwd", "harness", "machine", "transcript", "left_at", "label",
                 "spoken_label", "label_from")
MAX_KEPT = 50  # names and leaves remembered for sessions no longer on the voice


@dataclass
class Machine:
    """A paired machine whose sessions this hub voices (a node). The node link (hub_nodes.py) keeps these current in
    MACHINES, keyed by name; routing, the brain's context and the status read them."""
    name: str
    id: str = ""
    os: str = ""
    online: bool = False
    since: float | None = None  # offline since, epoch seconds; None while online
    rtt_ms: int | None = None
    key_fp: str = ""
    skew: float = 0.0  # the hub's clock minus the node's, measured at its hello: node stamps are shifted by it
    link: int = 0  # links accepted since this hub started: a prompt a node re-offers on a new link is asked again
    notice: str = ""  # one line for the owner about its link (a takeover from another address), shown with the machine
    # A machine somebody invited this voice to, which this voice dials (machines.py): its owner's name, what this
    # person may do there ("send" or "watch"), and this person's name there. All empty on a machine of one's own.
    dialed: bool = False
    removed: bool = False  # its owner removed this person: it stays listed, with `notice`, and is not dialed again
    owner: str = ""
    grant: str = ""
    me: str = ""
    host_id: str = ""  # a machine this voice dials: its own lasting id, the one its own status and pairings give


MACHINES: dict[str, Machine] = {}


def online(session: "Session") -> bool:
    """A session on this machine always is; one on a node, while its node's link is up. Offline sessions stay listed
    (until RemoteHarness.alive gives up on them) but cannot be sent to or approved."""
    if not session.machine:
        return True
    m = MACHINES.get(session.machine)
    return bool(m and m.online)


def machine(name: str) -> Machine | None:
    return MACHINES.get(name)


def owner_of(machine_name: str, said) -> str:
    """Whose session this is, from the `owner` its machine's snapshot gave it: "" when it is this person's. Only a
    machine this voice dialed has other people's sessions: a node of one's own cannot make a session somebody else's.
    There, a session with no owner named is the machine owner's, and one named as this person is theirs."""
    m = MACHINES.get(machine_name)
    if m is None or not m.dialed or m.grant == "mine":
        return ""
    said = " ".join(re.sub(r"[^\w ./-]+", " ", said if isinstance(said, str) else "").split())[:40].strip(" ./-")
    if said and m.me and said.lower() == m.me.lower():
        return ""
    return said or m.owner or m.name


def machines() -> list[Machine]:
    return list(MACHINES.values())


def this_machine() -> str:
    """This Mac's name among the machines; the daemon sets it (daemon._here). "" on a node."""
    return ""


def _machine_names(sessions) -> set[str]:
    return {n.lower() for n in MACHINES} | {s.machine.lower() for s in sessions if s.machine}


@dataclass
class Registry:
    sessions: dict[str, Session] = field(default_factory=dict)
    active_id: str | None = None
    path: Path | None = None  # registrations survive a daemon restart
    recent: list[str] = field(default_factory=list)  # previously active, most recent last
    departed: dict[str, Session] = field(default_factory=dict)  # exited, so a request naming one is not rerouted
    # The Sessions manager's Left the voice: the same sessions, kept across a restart (DEPARTED_KEPT only). Routing and
    # briefings read `departed`, which a restart empties, so a name that left long ago never answers "closed".
    gone: dict[str, Session] = field(default_factory=dict)
    # A name the user gave a session that left, by its id: a reopened session (`claude --resume`, the same id) joins
    # again under it. Persisted, so a daemon restart between the close and the reopen keeps it.
    kept_names: dict[str, str] = field(default_factory=dict)
    # Sessions the user took off the voice, by id, with their (pid, inbox socket): an automatic join (SessionStart's
    # auto-join hook) never puts one back, not after a /clear (a new id, the same process) and not after a reopen.
    # Only the user joining it again (/pointe:voice, a tap) ends that. Persisted.
    left: dict[str, list] = field(default_factory=dict)
    left_early: dict[str, list] = field(default_factory=dict)  # the same, from /pointe:leave before the session joined
    # Which sessions are in focus (pointe/focus.py) is one rule on a set: none is All sessions, one is One session (the
    # pin, which follows the active session), two to focus.MAX is Some sessions. A set of several is kept here by id,
    # in the order added; One session is `_pinned`, and its member is always the active session.
    _set: list[str] = field(default_factory=list)
    _pinned: bool = False

    @property
    def focus(self) -> list[str]:
        """The ids in focus, oldest first: [] for All sessions, [active] for One session, the set for Some sessions."""
        if len(self._set) >= 2:
            return list(self._set)
        return [self.active_id] if self._pinned and self.active_id else []

    @property
    def mode(self) -> str:
        """The wire's mode, derived: "session" only for One session. A set of several is "orchestrator" there, so an
        app that knows two modes shows All sessions with its held badge (docs/design: Some sessions)."""
        return "session" if self._pinned and len(self._set) < 2 else "orchestrator"

    @mode.setter
    def mode(self, mode: str) -> None:
        """"session" pins the active session; anything else is All sessions. Either way a set of several ends, and with
        it every open yes window (set_focus)."""
        if self._set:
            self._close_yes_windows()
        self._set, self._pinned = [], mode == "session"

    def set_focus(self, ids: list[str]) -> None:
        """The focus is exactly these sessions (registered ids, in order): one pins it and makes it active. A change
        that makes or ends a set of several closes every open yes window, as a change of the active session does
        (set_active): a pending request is read out again before a yes counts."""
        ids = [i for i in dict.fromkeys(ids) if i in self.sessions]
        if ids == self.focus and (len(ids) != 1 or self.mode == "session"):
            return
        if len(ids) >= 2 or self._set:
            self._close_yes_windows()
        if len(ids) >= 2:
            self._set, self._pinned = ids, False
            if self.active_id not in ids:  # the active session is always one of the set: the last used of it
                self.set_active(next((i for i in reversed(self.recent) if i in ids), ids[0]))
        else:
            self._set, self._pinned = [], bool(ids)
            if ids and ids[0] != self.active_id:
                self.set_active(ids[0])
        self.save()

    def label_of(self, session: "Session", save: bool = True) -> "labels.Label":
        """Its label for the screens and for speech (pointe/labels.py), derived once and then kept: a newer title keeps
        it, a name the user gives replaces it, and a newer session works around it."""
        source = f"{session.named_by}:{session.name}"
        kept = session.label and (session.label_from == source or (session.named_by == "title"
                                                                    and session.label_from.startswith("title:")))
        kept = kept and not (session.named_by == "title" and self._label_taken(session))  # a name given since wins
        if not kept:
            others = [o for o in self.sessions.values() if o.id != session.id]
            taken = [labels.Label(o.label or o.name, o.spoken_label or o.name) for o in others] + \
                [labels.Label(o.name, o.name) for o in others]
            got = labels.derive(session.name, session.named_by, Path(session.cwd).name, taken)
            session.label, session.spoken_label, session.label_from = got.label, got.spoken, source
            if save:
                self.save()
        return labels.Label(session.label, session.spoken_label)

    def _label_taken(self, session: "Session") -> bool:
        """Its kept label's words are all in another session's name or label now: a name given since wins."""
        mine = [set(_name_words(x)) for x in (session.label, session.spoken_label) if x]
        for o in self.sessions.values():
            if o.id == session.id:
                continue
            theirs = set(_name_words(o.name)) | set(_name_words(o.label)) | set(_name_words(o.spoken_label))
            if any(m and m <= theirs for m in mine):
                return True
        return False

    def relabel(self) -> None:
        """Every label checked again after a session joined or was renamed (label_of): saved once."""
        for s in list(self.sessions.values()):
            self.label_of(s, save=False)
        self.save()

    def in_focus(self, session_id: str) -> bool:
        """Spoken about and told to the voice: every session in All sessions, else only those in focus."""
        focus = self.focus
        return not focus or session_id in focus

    def set_active(self, session_id: str) -> None:
        if self.active_id and self.active_id != session_id:
            self.recent = [i for i in self.recent if i != self.active_id] + [self.active_id]
        if self.active_id != session_id:
            self._close_yes_windows()
        self.active_id = session_id
        self.save()

    def _close_yes_windows(self) -> None:
        """The active session changed: a yes now may answer something said about another session, so no read-out's
        window stays open. Each pending request is read out again before a yes can approve it."""
        for s in self.sessions.values():
            if s.permission_id:
                s.permission_delivered_at = float("inf")

    def save(self) -> None:
        if self.path is None:
            return
        data = {"active": self.active_id, "mode": self.mode, "focus": self.focus, "recent": self.recent,
                "sessions": [{k: getattr(s, k) for k in PERSISTED} for s in self.sessions.values()],
                "kept_names": self.kept_names, "left": self.left, "left_early": self.left_early,
                "gone": [{k: getattr(s, k) for k in DEPARTED_KEPT} for s in self.gone.values()]}
        statefile.write_private(self.path, json.dumps(data))  # it holds inbox tokens

    def load(self, path: Path) -> None:
        """A damaged file or entry is skipped, never fatal: the sessions re-register on their own."""
        self.path = path
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text())
        except (ValueError, OSError) as e:
            logger.error(f"{path} unreadable ({type(e).__name__}); starting with no sessions")
            data = {}
        if not isinstance(data, dict):
            data = {}
        for raw in data.get("sessions", []):
            if isinstance(raw, dict) and "named_by" not in raw and raw.get("name") and raw.get("cwd"):
                folder = Path(str(raw["cwd"])).name  # saved before names were tracked: anything else was chosen
                raw["named_by"] = "folder" if raw["name"] == folder or raw["name"].startswith(folder + "/") else "user"
            try:
                session = Session(**{k: v for k, v in raw.items() if k in PERSISTED})
                if session.harness == "claude-code" and not session.machine and not (session.pid and session.transcript):
                    raise TypeError("a Claude Code session needs its process and transcript")
            except (TypeError, AttributeError):
                logger.error(f"skipping a bad session entry in {path}")
                continue
            _asked_before(session)
            if session.machine:  # its pid is the node's: kept, offline until the node reconnects (or its grace ends)
                MACHINES.setdefault(session.machine, Machine(name=session.machine, since=time.time()))
                self.sessions[session.id] = session
            elif session.alive():
                self.sessions[session.id] = session
        self.active_id = data.get("active") if data.get("active") in self.sessions else next(iter(self.sessions), None)
        self.recent = [i for i in data.get("recent", []) if i in self.sessions and i != self.active_id]
        # A file from before sets of several has "mode" only: "session" pins the active session. A set whose members did
        # not come back keeps those that did; one left is One session on it.
        saved = data.get("focus") if isinstance(data.get("focus"), list) else []
        kept = [i for i in dict.fromkeys(str(i) for i in saved) if i in self.sessions]
        if len(kept) >= 2:
            self._set, self._pinned = kept[:focus_rules.MAX], False
            if self.active_id not in self._set:
                self.active_id = self._set[0]
        elif len(saved) >= 2 and kept:
            self._set, self._pinned, self.active_id = [], True, kept[0]
        else:
            self._set, self._pinned = [], data.get("mode", "orchestrator") == "session"
        kept, left = data.get("kept_names"), data.get("left")
        saved = data.get("gone") if isinstance(data.get("gone"), list) else []
        for raw in saved:  # the sessions that left: listed, never joined again by this, never routed by it
            try:
                gone = Session(**{k: v for k, v in raw.items() if k in DEPARTED_KEPT})
            except (TypeError, AttributeError):
                continue
            if gone.id not in self.sessions:
                self.gone[gone.id] = gone
        for sid in list(self.gone)[:-MAX_DEPARTED]:
            del self.gone[sid]
        self.kept_names = {str(k): v for k, v in kept.items() if isinstance(v, str)} if isinstance(kept, dict) else {}
        self.left, self.left_early = ({str(k): v for k, v in saved.items() if isinstance(v, list) and len(v) == 2}
                                      if isinstance(saved, dict) else {} for saved in (left, data.get("left_early")))
        self.save()

    @property
    def active(self) -> Session | None:
        return self.sessions.get(self.active_id) if self.active_id else None

    def add(self, session: Session) -> None:
        taken = {s.name.lower() for s in self.sessions.values() if s.id != session.id}
        base, n = session.name, 2
        while session.name.lower() in taken:  # the bus skips duplicate worker names silently
            session.name, n = f"{base}-{n}", n + 1
        self.sessions[session.id] = session
        self.departed.pop(session.id, None)
        self.gone.pop(session.id, None)
        for sid in [i for i, s in self.departed.items() if s.name.lower() == session.name.lower()]:
            del self.departed[sid]
        for sid in [i for i, s in self.gone.items() if s.name.lower() == session.name.lower()]:
            del self.gone[sid]
        if self.active is None:
            self.active_id = session.id
        self.relabel()  # heard as its name from the start (_aliases), and a name it brings wins; saves
        self.save()

    def rename_check(self, session_id: str, new_name: str, machine: str = "") -> str | None:
        """Why new_name cannot be used for this session, or None if it can. `machine` is the session's when it is
        not registered yet."""
        why = self._why_not(session_id, new_name, machine)
        return why[0] if why else None

    def rename(self, session_id: str, new_name: str) -> str | None:
        """Rename a session; returns an error message, or None on success."""
        new_name = " ".join(new_name.split())
        why = self._why_not(session_id, new_name)
        if why:
            return why[1]
        self.sessions[session_id].name = new_name
        self.relabel()
        self.save()
        return None

    def _why_not(self, session_id: str, new_name: str, machine: str = "") -> tuple[str, str] | None:
        """(short, spoken) reasons new_name cannot be used, or None."""
        new_name = " ".join(new_name.split())
        others = [o for o in self.sessions.values() if o.id != session_id]
        if any(o.name.lower() == new_name.lower() for o in others):
            why = f"another session is already called {new_name}"
            return why, why
        if new_name.lower() in _machine_names(self.sessions.values()):
            return (f"{new_name} is the name of a machine",
                    f"{new_name} is the name of a machine, so voice could not tell the session from the machine")
        if not speakable(new_name):
            return (f"{new_name} cannot be picked by voice",
                    f"{new_name} cannot be picked by voice: words like dev, main or session never select a "
                    f"session on their own. Use a name with a distinctive word")
        if answers_a_prompt(new_name):
            return (f"{new_name} has a yes or no word in it",
                    f"{new_name} has a yes or no word in it, so a yes or no to an approval could be taken as aimed "
                    f"at the session")
        mine = {w for w in _name_words(new_name) if _distinctive(w)}
        inside = next((o for o in others if mine <= set(_name_words(o.name))), None)
        if inside:
            return (f"{new_name} is part of {inside.name}",
                    f"{new_name} is part of {inside.name}, so voice could not tell them apart")
        own = self.sessions[session_id].machine if session_id in self.sessions else machine
        clash = self.cross_machine_problem(session_id, new_name, own)
        return (clash, f"{clash}, so voice could not tell them apart") if clash else None

    def cross_machine_problem(self, session_id: str, name: str, machine: str) -> str | None:
        """Why a session on `machine` ("" is this Mac) may not be called `name` beside sessions on other machines, or
        None. A name another machine's session already uses a word of ("shop deploy" beside "shop"), or one letter off
        ("shops"), would take requests meant for it or tie every one, so a node's title could capture this Mac's
        sessions. The machine suffix that tells two equal names apart ("shop devbox" beside "shop",
        daemon._tell_apart) is allowed. A remote session never takes a word of this Mac's own name: "go to studio"
        must mean this Mac."""
        name = " ".join(name.split())
        words = [w for w in _name_words(name) if _distinctive(w)]
        if machine and set(words) & set(_name_words(this_machine())):
            return f"{name} has this Mac's name in it"
        across = [o for o in self.sessions.values() if o.id != session_id and (o.machine or "") != (machine or "")]
        if machine and name.lower().endswith(" " + machine.lower()):
            base = name[:-len(machine) - 1].lower()
            if any(base == o.name.lower() or base.startswith(o.name.lower() + "/")
                   or o.name.lower().startswith(base + "/") for o in across):
                return None
        for o in across:
            if o.machine and o.name.lower() == f"{name} {o.machine}".lower():
                continue  # its twin there, already told apart by that machine's name
            theirs = [w for w in _name_words(o.name) if _distinctive(w)]
            if any(_alike(a, b) for a in words for b in theirs):
                return f"{name} is too close to {o.name}, on {o.machine or 'this Mac'}"
        return None

    def same_session(self, session_id: str, harness: str, pid: int, inbox_socket: str | None) -> Session | None:
        """The session on the voice that a join from Claude Code session `session_id` already is: the same id, or the
        same Claude Code process under a new id. /clear and /resume move a running session to a new id; its process and
        its inbox socket stay (Claude Code keeps one socket per process)."""
        found = self.sessions.get(session_id)
        if found is not None or harness != "claude-code":
            return found
        # A /clear moved it to this id, and `claude --resume` of that id is a new process with a new inbox (find).
        if (moved := self.find(session_id)) is not None:
            return moved
        if not pid or not inbox_socket:
            return None
        return next((s for s in self.sessions.values() if s.harness == harness and not s.machine and s.pid == pid
                     and s.inbox_socket == inbox_socket), None)

    def find(self, harness_id) -> Session | None:
        """The session a harness's hook names by the id it has now: the id it joined with, else the one its current
        record is named by (Claude Code moves a running session to a new id and file on /clear and /resume, and its
        hooks then carry the new id)."""
        if not isinstance(harness_id, str) or not harness_id:
            return None
        found = self.sessions.get(harness_id)
        if found is not None:
            return found
        local = [s for s in self.sessions.values() if s.harness == "claude-code" and not s.machine]
        return next((s for s in local if Path(s.transcript).stem == harness_id), None) or \
            next((s for s in local if Path(current_transcript(s)).stem == harness_id), None)

    def forget(self, session_id: str) -> bool:
        """A session that left the voice, forgotten (the Sessions manager's Forget): its kept name, its entry among those
        taken off, and among those that left. Never a session on the voice, nor an id one of them has now (another of a
        live session's ids, a /clear's). True when something went."""
        live = {i for s in self.sessions.values() for i in _ids(s)}
        if session_id in live:
            return False
        gone = self.gone.pop(session_id, None) or self.departed.get(session_id)
        self.departed.pop(session_id, None)
        ids = ({session_id, *_ids(gone)} if gone is not None else {session_id}) - live
        found = gone is not None or any(i in self.kept_names or i in self.left or i in self.left_early for i in ids)
        for sid in ids:
            self.kept_names.pop(sid, None)
            self.left.pop(sid, None)
            self.left_early.pop(sid, None)
        self.save()
        return found

    def took_off(self, session: Session) -> None:
        """The user took this session off the voice: an automatic join does not put it back (`left`)."""
        for sid in _ids(session):
            self.left[sid] = [session.pid, session.inbox_socket or ""]
        for sid in list(self.left)[:-MAX_KEPT]:
            del self.left[sid]

    def left_before_joining(self, session_id, pid, inbox_socket) -> None:
        """/pointe:leave in a session that is not on the voice: its automatic join can still be on its way. Pointe knows
        no such session, so these are kept apart: however many come, none pushes a session the user took off out of
        `left`."""
        if type(pid) is int and pid > 0 and isinstance(inbox_socket, str) and inbox_socket \
                and isinstance(session_id, str) and re.fullmatch(r"[\w-]{1,128}", session_id):
            self.left_early[session_id] = [pid, inbox_socket]
            for sid in list(self.left_early)[:-MAX_KEPT]:
                del self.left_early[sid]
            self.save()

    def was_taken_off(self, session_id: str, pid: int, inbox_socket: str | None) -> bool:
        return any(session_id in left or bool(pid and inbox_socket and [pid, inbox_socket] in left.values())
                   for left in (self.left, self.left_early))

    def joined_by_hand(self, session_id: str, pid: int, inbox_socket: str | None) -> None:
        """The user joined it themselves: automatic joins may bring it back again."""
        for left in (self.left, self.left_early):
            for sid in [k for k, v in left.items() if k == session_id or (pid and inbox_socket and v == [pid, inbox_socket])]:
                del left[sid]

    def remove(self, session_id: str) -> Session | None:
        session = self.sessions.pop(session_id, None)
        if session:
            session.left_at = time.time()
            self.departed[session_id] = session
            for sid in list(self.departed)[:-MAX_DEPARTED]:
                del self.departed[sid]
            self.gone.pop(session_id, None)
            self.gone[session_id] = session
            for sid in list(self.gone)[:-MAX_DEPARTED]:
                del self.gone[sid]
            if session.named_by == "user":
                for sid in _ids(session):
                    self.kept_names.pop(sid, None)
                    self.kept_names[sid] = session.name
                for sid in list(self.kept_names)[:-MAX_KEPT]:
                    del self.kept_names[sid]
        self.recent = [i for i in self.recent if i in self.sessions]
        if session_id in self._set:  # a member leaves the set; one left is One session on it
            self._set = [i for i in self._set if i != session_id]
            if len(self._set) == 1:
                self._set, self._pinned, self.active_id = [], True, self._set[0]
                self._close_yes_windows()
        if self.active_id == session_id and self._set:  # the one of the set used last
            self.active_id = next((i for i in reversed(self.recent) if i in self._set), self._set[0])
        elif self.active_id == session_id:  # back to the one used last, not the first registered
            self.active_id = self.recent.pop() if self.recent else next(iter(self.sessions), None)
            self._close_yes_windows()
        self.save()
        return session


REGISTRY = Registry()


# ---------- matching spoken session names (code decides, never the model) ----------

def _words(text: str) -> list[str]:
    return re.findall(r"[\w]+", text.lower().replace("-", " ").replace("_", " "))


# "claude" and "code": everyone says "tell Claude to ..." for whichever session is meant, so they never name one.
GENERIC_WORDS = {"main", "master", "dev", "develop", "staging", "prod", "the", "and", "session", "claude", "code"}
ADDRESS_NOUNS = {"session", "branch", "one", "worktree", "repo", "tab"}
# Words every sentence has. In a name ("IT review notes for client") one is heard only beside another word of that name
# ("the IT review one"): "for some reason ... when I tried it" once named that session, and a follow-up went there.
FUNCTION_WORDS = {"it", "its", "for", "of", "to", "in", "on", "at", "by", "with", "or", "from", "as", "is", "my", "me",
                  "we", "you", "this", "that", "about", "into", "up", "an", "be", "do", "so", "if", "no", "not"}
# "a podcast session" is a kind of session the user wants, not the session of that name (_kinds)
_KIND = {"a", "an", "another", "new", "extra", "other", "some"}
_DEFINITE = {"the", "that", "this", "my", "your", "our", "have", "has", "got", "there", "there's", "theres"}
WORD_MATCH = 0.8


def _similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _name_words(name: str) -> list[str]:
    return [w for w in _words(name) if len(w) >= 2 or w.isdigit()]


def _distinctive(w: str) -> bool:
    return w not in GENERIC_WORDS and not w.isdigit()


def answers_a_prompt(name: str) -> bool:
    """A word of the name is a yes or a no: a session called "yes" would take the user's yes to a prompt as aimed at
    it, and nothing would answer."""
    return bool(set(_words(name.replace("'", "").replace("\u2019", ""))) & (_YES | _WEAK_YES | _NO))


def _alike(a: str, b: str) -> bool:
    """Two name words voice could take for each other: equal, or one letter off ("shops", "shop")."""
    return a == b or (min(len(a), len(b)) >= 3 and _similar(a, b) >= WORD_MATCH)


def speakable(name: str) -> bool:
    """A name voice can select: one word that is not generic ("dev", "main") or a bare number."""
    return any(_distinctive(w) for w in _name_words(name))


def _hears(word: str, spoken: str) -> bool:
    """The spoken word is this name word: the whole word, or its possessive ("billing's"). Never a word that only looks
    like it: "invoice" is not Voice, "latest" not test, "building" not billing, "remove" not remote. A misheard name is
    the voice's to recognise (sounds_like_name)."""
    if word.isdigit():
        return NUMBERS.get(spoken, spoken) == word
    if _HEBREW.search(spoken) and word.isascii():
        return _sounds_like(word, spoken)
    return word == spoken or word == spoken.removesuffix("'s")


_SAID_TO = {"tell", "ask"}


def sounds_like_name(utterance: str, session: Session) -> bool:
    """A word close to a distinctive word of the session's name ("bluebel", "bluebell") said where a name is said to
    whom ("tell bluebel to", "the bluebel one"). Only ever agrees with a session the voice already chose; it never picks
    one, and an everyday word inside the request ("add it to the invoice") is no reason to skip a question."""
    words = [w for w in _name_words(session.name) if _distinctive(w) and len(w) >= 4]
    tokens = _words(utterance)
    for i, t in enumerate(tokens):
        before = tokens[i - 1] if i else ""
        after = tokens[i + 1] if i + 1 < len(tokens) else ""
        said_to = before in _SAID_TO and after in ("", "to", "about") or after in ("session", "one")
        if len(t) >= 3 and said_to and any(_similar(w, t) >= WORD_MATCH for w in words):
            return True  # never "tell the invoice team", "go to the latest"
    return False


# A Latin name said in a Hebrew sentence may come back in Hebrew letters: "דבר עם הרמס" is "talk to hermes". Both are
# compared as consonants: Hebrew writes most vowels not at all, or with letters (א ו י ע) that are vowels here.
_HEBREW = re.compile(r"[\u05d0-\u05ea]")
_HE_CONSONANT = {"ב": "b", "ג": "g", "ד": "d", "ה": "h", "ז": "s", "ח": "h", "ט": "t", "כ": "k", "ך": "k", "ל": "l",
                 "מ": "m", "ם": "m", "נ": "n", "ן": "n", "ס": "s", "פ": "p", "ף": "p", "צ": "ts", "ץ": "ts", "ק": "k",
                 "ר": "r", "ש": "s", "ת": "t"}
_HE_PREFIX = "והבלמשכ"  # and, the, in, to, from, that, as: written joined to the next word ("להרמס")
SKELETON_MIN = 3  # fewer consonants than this match too many Hebrew words


def _latin_skeleton(word: str) -> str:
    w = word.lower()
    for a, b in (("ph", "p"), ("sh", "s"), ("ch", "c"), ("th", "t"), ("ck", "k"), ("qu", "k"), ("x", "ks"), ("tz", "ts")):
        w = w.replace(a, b)
    w = re.sub(r"c(?=[eiy])", "s", w)
    w = w.translate(str.maketrans({"q": "k", "v": "b", "f": "p", "j": "g", "z": "s", "w": ""}))
    w = w.replace("c", "k")
    w = (w[:1] if w[:1] not in "aeiouy" else "") + re.sub(r"[aeiouyh]", "", w[1:])
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z]", "", w))


def _hebrew_skeleton(word: str) -> str:
    w = re.sub(r"[\"\u05f4]", "", word).replace("\u05f3", "'")
    w = w.replace("ג'", "g").replace("ז'", "s").replace("צ'", "k")
    out = [_HE_CONSONANT.get(ch, ch if ch.isascii() and ch.isalpha() else "")
           for i, ch in enumerate(w) if not (ch == "ה" and i == len(w) - 1 and i)]  # a last ה is a vowel
    return re.sub(r"(.)\1+", r"\1", "".join(out))


def _sounds_like(word: str, spoken: str) -> bool:
    """A Latin name word and a word in Hebrew letters say the same name: equal consonants, or nearly so for a long one.
    The Hebrew word may carry a prefix letter or two ("להרמס", "ולהרמס")."""
    latin = _latin_skeleton(word)
    if len(latin) < SKELETON_MIN:
        return False
    forms = {spoken} | {spoken[n:] for n in (1, 2) if len(spoken) > n + 2 and all(c in _HE_PREFIX for c in spoken[:n])}
    for form in forms:
        heard = _hebrew_skeleton(form)
        if heard == latin or (min(len(heard), len(latin)) >= 4 and _similar(heard, latin) >= WORD_MATCH):
            return True
    return False


_SCRIPT_EDGE = re.compile(r"(?<=[\u0590-\u05ff])(?=[a-z0-9])|(?<=[a-z0-9])(?=[\u0590-\u05ff])")
_DOTTED = re.compile(r"\b[a-z](?:\.[a-z])+\b\.?")


def _spelled(token: str) -> bool:
    return (len(token) == 1 and token.isascii() and token.isalnum()) or token.isdigit() or token in NUMBERS


def _tokens(text: str) -> list[str]:
    """Words and clause marks. "Claude Code" is who the user talks to, never a session, so it becomes a mark.

    Spelled-out letters and numbers join: "S.D.K.", "A P I" and "v two" are sdk, api and v2.
    """
    text = _SCRIPT_EDGE.sub(" ", text.lower().replace("\u2019", "'"))
    text = _DOTTED.sub(lambda m: m.group(0).replace(".", ""), text)
    text = re.sub(r"\bclaude\s*code\b", " ; ", text)
    raw = re.findall(r"[^\W_]+(?:'[^\W_]+)*|[,.;:!?]", text)
    out: list[str] = []
    i = 0
    while i < len(raw):
        j = i
        while j < len(raw) and _spelled(raw[j]):
            j += 1
        run = raw[i:j]
        if len(run) >= 2 and any(t.isalpha() and len(t) == 1 for t in run):
            out.append("".join(NUMBERS.get(t, t) for t in run))
            i = j
        else:
            out.append(raw[i])
            i += 1
    return out


_NEGATORS = [("don't", "tell"), ("don't", "ask"), ("don't", "have", "to"), ("don't", "need", "to"), ("no", "need", "to"),
             ("do", "not"), ("not",), ("never",), ("except",), ("but", "not"),
             ("other", "than"), ("leave",), ("ignore",), ("skip",), ("לא",), ("חוץ", "מ"), ("חוץ", "מה"), ("מלבד",),
             ("בלי",)]
_NEGATION_SKIP = {"tell", "ask", "the", "to", "about", "ל", "מ", "את"}
# "don't send it to remote", "never switch to remote": a send or a move said not to happen; what is sent is skipped too
_SENDS = {"send", "forward", "pass", "give", "hand", "route", "switch", "go", "move", "jump", "talk"}
_NOT_SENT = [n + (v,) for n in (("don't", "have", "to"), ("don't", "need", "to"), ("no", "need", "to"), ("not", "to"),
                                 ("let's", "not"), ("should", "not"), ("shouldn't",), ("must", "not"), ("mustn't",),
                                 ("don't",), ("dont",), ("do", "not"), ("never",)) for v in sorted(_SENDS)]
_NOT_SENT_SKIP = _NEGATION_SKIP | {"it", "this", "that", "over", "back"}
# "everyone but remote": "but" rules a session out only after a word for all of them ("tell remote, but first ...",
# "but tell remote to ..." and "nothing but remote" rule out nobody)
_ALL_BUT = [(w, "but") for w in ("everyone", "everybody", "all", "anyone", "anybody")] + [
    ("all", "sessions", "but"), ("all", "of", "you", "but"), ("all", "of", "them", "but"), ("every", "session", "but")]
_NOT_ALL = {"that's", "thats", "is", "was"}  # "that's all but tell remote ..." rules out nobody


_RULES_OUT = _NOT_SENT + _ALL_BUT + [("don't", "tell"), ("don't", "ask"), ("except",)]
# These rule out a list: "everyone but remote and billing", "except remote, billing and docs". A later name counts only
# where a list could end after it: in "everyone but remote, test the build" the session called test is the work.
_RULES_OUT_LIST = set(_RULES_OUT) | {("other", "than"), ("but", "not")}
_LIST_END = {",", ".", ";", ":", "!", "?", "and", "or", "to", "should", "must", "need", "needs", "can", "please"}


def _negated(tokens: list[str], vocab: set[str], sends_only: bool = False) -> set[int]:
    """The session-name words right after a negation: "not the bluebell crm one", "don't tell lantern". `sends_only`:
    only where the words rule a session out as the one to tell ("don't send it to X", "everyone but X"), not "skip the
    docs for now"."""
    out: set[int] = set()
    for i in range(len(tokens)):
        triggers = _RULES_OUT if sends_only else _NOT_SENT + _ALL_BUT + _NEGATORS
        trigger = next((t for t in triggers if tuple(tokens[i:i + len(t)]) == t), None)
        if trigger is None or trigger in _ALL_BUT and trigger[0] == "all" and i and tokens[i - 1] in _NOT_ALL:
            continue
        j = i + len(trigger)
        skip = _NOT_SENT_SKIP if trigger in _NOT_SENT else _NEGATION_SKIP
        while j < len(tokens) and tokens[j] in skip:
            j += 1
        first = j
        while j < len(tokens) and (tokens[j] in ADDRESS_NOUNS or any(_hears(v, tokens[j]) for v in vocab)):
            out.add(j)
            j += 1
        while trigger in _RULES_OUT_LIST and j > first and j < len(tokens) and tokens[j] in {",", "and", "or"}:
            k = j + 1
            while k < len(tokens) and tokens[k] in {"and", "or", "the"}:
                k += 1
            run = []
            while k < len(tokens) and (tokens[k] in ADDRESS_NOUNS or any(_hears(v, tokens[k]) for v in vocab)):
                run.append(k)
                k += 1
            if all(tokens[x] in ADDRESS_NOUNS for x in run) or k < len(tokens) and tokens[k] not in _LIST_END:
                break
            out.update(run)
            j = k
    return out


def _kinds(tokens: list[str], vocab: set[str]) -> set[int]:
    """The name words in "a podcast session", "another api one": a kind of session the user wants, not the session of
    that name ("set up a podcast session for me" once sent a research request to the session called Podcast)."""
    out: set[int] = set()
    for i, t in enumerate(tokens):
        if t not in _KIND or (i and tokens[i - 1] in _KIND | _DEFINITE):
            continue  # "the other api session", "I have a billing session open": that session
        j = i + 1
        while j < len(tokens) and tokens[j] in _KIND:
            j += 1
        run = []
        while j < len(tokens) and tokens[j] not in ADDRESS_NOUNS and any(_hears(v, tokens[j]) for v in vocab):
            run.append(j)
            j += 1
        if run and j < len(tokens) and tokens[j] in ADDRESS_NOUNS:
            out.update(run)
    return out


_TELL = {"tell", "ask", "get", "remind", "instruct", "תגיד", "תגידי", "תבקש", "תבקשי", "תשאל", "תשאלי",
         "ותגיד", "ותגידי", "ותבקש", "ותבקשי", "ותשאל", "ותשאלי"}
_MOVE = {"switch", "go", "back", "move", "jump", "change", "talk", "over", "head", "come", "work", "focus", "pin",
         "only", "speak", "chat"}
# Hebrew verbs whose next words name where the user goes: "דבר עם הרמס", "תעבור להרמס", "תחבר אותי לאופנקלו".
_MOVE_HE = {"דבר", "דברי", "תדבר", "תדברי", "לדבר", "נדבר", "עבור", "תעבור", "תעברי", "לעבור", "נעבור", "חזור",
            "תחזור", "תחזרי", "לחזור", "חבר", "תחבר", "תחברי", "העבר", "תעביר", "תעבירי", "של"}
# "מה הרמס אמר?": the word before one of these is who said it.
_SAID_HE = {"אמר", "אמרה", "ענה", "ענתה", "כתב", "כתבה", "אומר", "עונה", "חושב"}
_PREPOSITIONS = {"in", "inside", "for", "on", "at"}
# "When it passes, deploy.": the clause before the comma says when; what follows is the work, not whom it is for
_SUBORDINATE = {"when", "if", "before", "after", "once", "until", "while", "unless", "because", "since", "as"}
_ENDS = {",", ".", ";", ":", "!", "?", "and"}
# Strong: verbs whose "to X" says where the user goes ("switch to X"), not what to do ("work on X", "go back to review")
_GO_TO = {"switch", "go", "move", "jump", "over", "talk", "speak", "chat", "head", "come"}
# What may follow a name said to whom: "switch to billing please", "talk to billing about the export"
_AFTER_NAME = {"please", "now", "instead", "about"}
# The next step of the work, said as one word: "fix the bug, test." may mean "then test" as much as "test, do it"
_WORK_VERBS = {"test", "deploy", "review", "build", "push", "merge", "commit", "ship", "release", "lint", "check", "fix",
               "run", "debug", "refactor", "publish", "clean", "update", "migrate", "verify", "rebase", "sync", "format",
               "document", "docs", "tests", "stage", "package", "profile", "bench", "benchmark", "audit"}
# Where a go verb ("go to X") starts what is said, not inside it ("make sure the changes go to review")
_STARTS = {";", "please", "just", "now", "ok", "okay", "so"}
# After "X,": not a request to X but more of a list or a sequence ("deploy, then test", "review, please")
_NOT_TO_IT = {"and", "or", "then", "please", "thanks", "now", "too", "also"}
_CLAUSE_ENDS = {".", ";", ":", "!", "?"}


_LEAD = {"the", "ל", "מ", "את", "עם", "אל", "אותי"}
_JOIN = {"and", "ו", "ול", "ומ", ","}


_SEND = {"send", "forward", "pass", "give", "hand", "route", "תשלח", "תשלחי", "שלח", "תעביר", "תעבירי"}
_SENT_THING = {"it", "this", "that", "these", "them", "the", "request", "message", "one", "over", "on",
               "את", "זה", "זאת"}


def _sends_it(before: list[str]) -> bool:
    """"send this to", "forward that over to", "תשלח את זה ל": a send verb, then only what is sent as a pointer. Not
    "give more weight to" or "send a notification to"."""
    at = max((k for k, t in enumerate(before) if t in _SEND), default=None)
    return at is not None and all(t in _SENT_THING for t in before[at + 1:])


# After "X,": a statement about something, not a request to X ("remote, the branch is behind", "the remote, it is ...")
_NOT_ASKED = {"the", "a", "an", "it", "its", "it's", "there", "that", "that's", "he", "she", "they"}


def _whole(said: tuple[str, ...], fulls: frozenset[tuple[str, ...]]) -> bool:
    """The words are one session's whole name, as said ("worker two" for worker 2, a name in Hebrew letters)."""
    return any(len(f) == len(said) and all(_hears(w, t) for w, t in zip(f, said)) for f in fulls)


def _address(tokens: list[str], vocab: set[str], strong: bool = False,
             fulls: frozenset[tuple[str, ...]] = frozenset()) -> set[int]:
    """Where the words say where something goes: "tell X", "switch to X", "in X", "the X session", "X, ...".

    strong: only where they say whom it is for, never a preposition inside what they explain ("a hole in security"),
    and also "send this to X" and a closing "..., X." """
    slot: set[int] = set()

    def take(j: int, ends: set[str]) -> None:
        while j < len(tokens) and tokens[j] not in ends:
            slot.add(j)
            j += 1

    def name(j: int) -> bool:
        return j < len(tokens) and (tokens[j] in ADDRESS_NOUNS or any(_hears(v, tokens[j]) for v in vocab))

    def said_to_it(end: int) -> bool:
        """The name ends its clause, but for "please", "now" or "about ..." ("talk to billing about the export")."""
        rest = tokens[end:]
        clause = rest[:next((k for k, t in enumerate(rest) if t in _ENDS), len(rest))]
        return not clause or clause[0] == "about" or all(t in _AFTER_NAME for t in clause)

    def work(start: int, end: int) -> bool:
        """The name said there is one word that is also the work ("review", "deploy"): by position alone ("review,
        first", "move to review", "hand it over to review") it may be either, so it says whom only after tell or ask."""
        said = [j for j in range(start, end) if j in slot]
        return len(said) == 1 and tokens[said[0]] in _WORK_VERBS

    def names(j: int) -> int:
        """Takes the name words from j ("bluebell and river lantern"); returns where they end. "tell lantern the
        bluebell build is broken" names only lantern: what follows the name is the message."""
        while j < len(tokens) and tokens[j] in _LEAD:
            j += 1
        while name(j) or (tokens[j:j + 1] and tokens[j] in _JOIN and j > 0 and name(j - 1) and name(j + 1)):
            if name(j):
                slot.add(j)
            j += 1
        return j

    for i, t in enumerate(tokens):
        if t in _TELL or t in _MOVE_HE:
            end = names(i + 1)
            if strong and t == "get" and tokens[end:end + 1] not in (["to"], [";"]):  # ";": strip_tasks took "to ..."
                slot.difference_update(range(i + 1, end))  # "get remote to push", never "get remote access working"
        elif t in _SAID_HE and i and name(i - 1):
            slot.add(i - 1)
        elif t in _JOIN - {","} and ";" in tokens[:i] and not (strong and not _told_someone(tokens[:i], vocab)):
            # "tell X to A and lantern to B": a second target
            end = names(i + 1)
            if end == i + 1 or not (end == len(tokens) or tokens[end] in (";", "to", "should")
                                    or tokens[end][0] in "לש"):
                slot.difference_update(range(i + 1, end))
        elif t in ("to", "on", "onto", "with", "ל") and i and tokens[i - 1] in _MOVE:
            if not strong:
                take(i + 1, _ENDS)
            else:
                v = i - 1  # "switch to remote", "send this over to remote"; never "the changes go to remote"
                go = tokens[v] in _GO_TO and (v == 0 or tokens[v - 1] in _ENDS | _STARTS) \
                    or _sends_it(tokens[max(0, i - 5):i])
                end = names(i + 1)
                if t not in ("to", "ל") or not go or not said_to_it(end) or work(i + 1, end):
                    slot.difference_update(range(i + 1, end))  # nor "switch to remote debugging"
        elif t in ("to", "ל") and strong and _sends_it(tokens[max(0, i - 4):i]):
            end = names(i + 1)  # "send this to X", "תשלח את זה ל X"; not "send my notes to the client team"
            if not said_to_it(end) or work(i + 1, end):
                slot.difference_update(range(i + 1, end))
        elif t in _PREPOSITIONS and not strong:
            take(i + 1, _ENDS)
        elif t in ("session", "one") and strong:
            # "the security session", "the security one, ...": the name right before it, and nothing after it but
            # the end or what it is asked. Not "security is one thing", "one security session bug".
            after = tokens[i + 1] if i + 1 < len(tokens) else ""
            if after in _ENDS | {"", ";", "to", "should", "can", "could", "will", "must", "needs"}:
                j = i - 1
                while j >= 0 and tokens[j] not in ADDRESS_NOUNS and any(_hears(v, tokens[j]) for v in vocab):
                    slot.add(j)
                    j -= 1
        elif t in ADDRESS_NOUNS and not strong:
            j = i - 1
            while j >= max(0, i - 3) and tokens[j] not in _ENDS:
                slot.add(j)
                j -= 1
    comma = tokens.index(",") if "," in tokens[:4] else None

    def heard(j: int) -> bool:
        return j < len(tokens) and tokens[j] not in ADDRESS_NOUNS and any(_hears(v, tokens[j]) for v in vocab)
    # "docs, test and deploy are ...", "deploy, then test", "review, please": a list, a sequence, never said to docs
    after = [t for t in tokens[comma + 1:] if t not in _CLAUSE_ENDS] if comma is not None else []
    listed = comma is not None and (after[:1] != [] and after[0] in _NOT_TO_IT
                                    or heard(comma + 1) and tokens[comma + 2:comma + 3] in ([","], ["and"], ["or"]))
    first = tuple(tokens[j] for j in range(comma) if tokens[j] not in _LEAD | GENERIC_WORDS) if comma is not None else ()
    if comma is not None and not (strong and (listed or not all(name(j) or tokens[j] in _LEAD for j in range(comma))
                                              or len(first) == 1 and first[0] in _WORK_VERBS
                                              or fulls and not _whole(first, fulls) or after[:1] and after[0] in _NOT_ASKED)):
        # strong: "Security, check ...", a whole name and then what it is asked; never "On security, the old app ...",
        # a list ("docs, test and deploy are"), the work said first ("the deploy, go ahead"), part of a name ("payroll,
        # check ..." for payroll archive) nor a remark ("remote, the branch is behind")
        slot.update(range(comma))
    words = [i for i, t in enumerate(tokens) if t not in _ENDS]
    if len(words) == 1 and _HEBREW.search(tokens[words[0]]):  # a name alone in Hebrew letters: "הרמס", to "which one?"
        slot.add(words[0])
    if strong and tokens.count(",") == 1 and tokens[0] not in _SUBORDINATE:
        # "check the firewall rules, security.": said to it, at the end; not a list, nor "when it passes, deploy."
        last = tokens.index(",")
        tail = [j for j in range(last + 1, len(tokens)) if tokens[j] not in _ENDS]
        said = [j for j in tail if heard(j)]
        # The name and nothing else: "the" before it only with "session" or "one" after ("..., the security one.");
        # never "deploy the branch", "the test", nor the work alone ("fix the bug, test.")
        rest = [tokens[j] for j in tail if j not in said]
        shaped = rest in ([], ["session"], ["one"], ["the", "session"], ["the", "one"]) and said \
            and said == list(range(said[0], said[-1] + 1)) and (not rest or tokens[tail[-1]] in ("session", "one"))
        if shaped and not (len(said) == 1 and tokens[said[0]] in _WORK_VERBS):
            slot.update(said)
    return slot


LABEL = 2  # an alias that is a session's label (labels.py): two of its words or more, and below any session's own name


def _aliases(s: Session) -> list[tuple[str, int]]:
    """(label, said-by-name) pairs: its name, and its folder when a rename left the folder out of the name and the
    folder has no yes or no word in it (answers_a_prompt) nor, on another machine, a word of this Mac's name."""
    folder = Path(s.cwd).name
    out = [(s.name, 1)]
    if s.named_by == "title":  # its label, kept while the title moves on: a name by two of its words, as a title is
        for label in dict.fromkeys(x for x in (s.label, s.spoken_label) if x and x.lower() != s.name.lower()):
            if len([w for w in _name_words(label) if _distinctive(w)]) >= 2:
                out.append((label, LABEL))
    if (folder and not set(_name_words(folder)) <= set(_name_words(s.name)) and not answers_a_prompt(folder)
            and not (s.machine and set(_name_words(folder)) & set(_name_words(this_machine())))):
        out.append((folder, 0))
    if s.harness != "claude-code":  # "the opencode one": another harness's name picks its sessions out. Never "claude",
        from pointe import harnesses             # which every "ask Claude Code to ..." would match

        out.append((harnesses.of(s).label, 0))
    if s.machine:  # "go to devbox", "the devbox one": scored only where the words say who it is for (_score)
        out.append((s.machine, 0))
    return out


def _vocab(sessions: list[Session]) -> set[str]:
    return {w for s in sessions for label, _ in _aliases(s) for w in _name_words(label)}


def _score(s: Session, tokens: list[str], idx: list[int], address=()) -> tuple[tuple, set[int]] | None:
    """(score, distinctive token positions heard) for the best way the user said this session, or None.

    Score: name words heard, whole repo heard, whole name heard, said by its name (not its folder). Its machine's words
    count only at `address` positions, also inside a name suffixed with the machine ("shop devbox"): "fix the devbox
    config" names nothing.
    """
    best = None
    machine = set(_name_words(s.machine)) if s.machine else set()
    # This Mac's name, said where the words say who it is for, tells its own session from a remote twin ("shop on
    # studio"); it is no alias, so it adds to a name heard and never selects a session alone.
    here = set() if s.machine else {w for w in _name_words(this_machine()) if _distinctive(w)}
    here = {w for w in here if any(_hears(w, tokens[i]) for i in address)}
    # The same for a session on another machine that kept the plain name: "api on avi-box" is the api there, not every
    # session on avi-box (each heard by its machine's two words, against this one's single name word).
    there = {w: {i for i in address if _hears(w, tokens[i])} for w in machine if _distinctive(w)}
    there = there if there and all(there.values()) else {}
    for label, by_name in _aliases(s):
        words = _name_words(label)
        repo = _name_words(label.split("/")[0])
        heard, where = set(), set()
        # A word in Hebrew letters names a session only where the words say who it is for ("דבר עם הרמס"): its
        # consonants alone match ordinary words too ("מבלבל" sounds like bluebell).
        found = {w: {i for i in (address if w in machine else idx) if _hears(w, tokens[i])
                     and (i in address or not _HEBREW.search(tokens[i]))} for w in words}
        for k, w in enumerate(words):
            hits = found[w]
            if w in FUNCTION_WORDS and any(x not in FUNCTION_WORDS for x in words) and len(words) > 1:
                # beside the word next to it in the name: "IT security", "do not track"
                hits = {i for i in hits if (k + 1 < len(words) and i + 1 in found[words[k + 1]])
                        or (k and i - 1 in found[words[k - 1]])}
            if hits:
                heard.add(w)
                if _distinctive(w):
                    where |= hits
        if not where:
            continue
        # A title Claude Code gave it ("Slack thread on Dana's offsite") is named by two of its words or more, never by
        # one word of it said as an ordinary noun: "ask Omer about it in Slack" named that session on a call on
        # 2026-12-01, and the request went there instead of where it was meant.
        distinct = [w for w in words if _distinctive(w)]
        if by_name and s.named_by == "title" and len(distinct) >= 2 and len(heard & set(distinct)) < 2:  # a label too
            continue
        heard |= here
        if by_name and there:
            heard |= set(there)
            where = where.union(*there.values())
        score = (len(heard), bool(repo) and all(w in heard for w in repo), all(w in heard for w in words), by_name == 1)
        if best is None or score > best[0]:
            best = (score, where)
    return best


def _joined(tokens: list[str], vocab: set[str]) -> list[str]:
    """Two words the ears split that make one name word: "pen test" is pentest when a session is called pentest-recon.
    Only when neither half is a name word itself."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        pair = tokens[i] + tokens[i + 1] if i + 1 < len(tokens) else ""
        if pair in vocab and tokens[i] not in vocab and tokens[i + 1] not in vocab and pair.isalnum():
            out.append(pair)
            i += 2
        else:
            out.append(tokens[i])
            i += 1
    return out


def name_groups(utterance: str, sessions: list[Session], addressed: bool = False,
                strong: bool = False) -> list[list[Session]]:
    """The sessions the user named, one group per name they said. A group of several is a tie: ask.

    Words inside a task ("tell X to fix the voice settings") are not names, nor are negated ones. When the
    words say where something goes ("tell X", "in X"), only those count. Among sessions heard in the same
    words, the one that accounts for more of what was said wins ("bluebell crm" names bluebell-crm, not
    bluebell); a generic branch word ("dev", "main") never selects a session on its own. `addressed` counts only
    the words that say where something goes, never a name word inside a request ("fix the voice settings"); `strong`
    with it, only those that say whom it is for (_address).
    """
    vocab = _vocab(sessions)
    tokens = _joined(_tokens(strip_tasks(utterance)), vocab)
    negated = _negated(tokens, vocab) | _kinds(tokens, vocab)
    live = [i for i in range(len(tokens)) if i not in negated]
    fulls = frozenset(tuple(w for w in _name_words(label) if w not in GENERIC_WORDS)
                      for s in sessions for label, _ in _aliases(s))
    address = sorted(set(live) & _address(tokens, vocab, strong, fulls))
    found = {}
    for idx in ((address,) if addressed else (address, live)):
        found = {k: sc for k, s in enumerate(sessions) if (sc := _score(s, tokens, idx, address))}
        if found:
            break
    components: list[set[int]] = []
    for k in found:
        touching = [c for c in components if any(found[k][1] & found[o][1] for o in c)]
        components = [c for c in components if c not in touching] + [{k}.union(*touching)]
    groups = []
    for c in components:
        top = max(found[k][0] for k in c)
        tied = sorted(k for k in c if found[k][0] == top)
        if any(not sessions[k].owner for k in tied):  # somebody else's session never ties one of mine: mine it is
            tied = [k for k in tied if not sessions[k].owner]
        groups.append(tied)
    return [[sessions[k] for k in g] for g in sorted(groups)]


_DELEGATE_BEFORE = {"have", "let", "get", "want", "need", "for", "give", "make"}
_DELEGATE_AFTER = {"should", "can", "could", "will", "would", "must", "needs", "has", "to", ":"}


def delegated(utterance: str, session: Session) -> bool:
    """A word of this session's name stands where work is handed to someone: "have security check ...", "security
    should ...", "I want security to ...", "for security: ...". Not where it is only talked about ("a security
    problem"). Not an address either: a hint, asked about rather than acted on."""
    tokens = _tokens(utterance)
    words = [w for w in _name_words(session.name) if w not in FUNCTION_WORDS] or _name_words(session.name)
    for i, t in enumerate(tokens):
        if not any(_hears(w, t) or _hears(w, re.sub(r"'s$", "", t)) for w in words):
            continue
        if t.endswith("'s"):
            return True  # "that one is security's job"
        j = i - 1
        while j >= 0 and tokens[j] in ("the", "my", "our"):
            j -= 1
        before = tokens[j] if j >= 0 else ""
        clause = tokens[max(0, max((k for k in range(i) if tokens[k] in _CLAUSE_ENDS), default=-1)):i]
        if before in _DELEGATE_BEFORE or (i + 1 < len(tokens) and tokens[i + 1] in _DELEGATE_AFTER) \
                or (before in ("to", "ל") and any(x in _SEND for x in clause)) \
                or (before == "about" and j and tokens[j - 1] in ("what", "how")):
            return True  # "give the firewall task to security", "what about security"
    return False


def handed(utterance: str, sessions: list[Session]) -> list[Session]:
    """The sessions a second clause hands work to after "tell X to ...": "tell bluebell to run lint and lantern to pull
    dev", "..., and river lantern should pull dev", "תגיד ל bluebell ... ול lantern למשוך dev". Said to them, as the
    first "tell" is. A sentence of its own that starts with a name ("security should come first") is not one."""
    tokens, vocab = _tokens(utterance), _vocab(sessions) - FUNCTION_WORDS
    out: list[Session] = []
    for i in range(1, len(tokens)):
        if tokens[i - 1] not in {"and", "ו", "ול"} or not _told_someone(tokens[:i - 1], vocab):
            continue
        j = i
        while j < len(tokens) and any(_hears(v, tokens[j]) for v in vocab):
            j += 1
        if j == i or j >= len(tokens):
            continue
        after, then = tokens[j], tokens[j + 1] if j + 1 < len(tokens) else ""
        if (after == "to" and then not in _STATE_WORDS | {"the", "a", "an"}) \
                or (after in ("should", "must") and then not in _STATE_WORDS) \
                or (_HEBREW.search(after) and after.startswith("ל") and after not in _HE_NOT_INFINITIVE):
            out += [g[0] for g in name_groups(" ".join(tokens[i:j]), sessions) if len(g) == 1]
    return out


_PRONOUNS = {"it", "him", "her", "them", "me", "us", "you", ";", "לו", "לה", "להם", "אותו", "אותה", "אותם", ""}


def _told_someone(tokens: list[str], vocab: set[str]) -> bool:
    """A "tell"/"ask" earlier in the words names a session: not "tell it (Claude, the agent) to add X, and security
    should ...", where the first one was to the conversation's own session and what follows is the request."""
    def whom(k: int) -> str:
        return next((x for x in tokens[k + 1:k + 3] if x not in _LEAD), "")
    return any(t in _TELL and whom(k) not in _PRONOUNS and any(_hears(v, whom(k)) for v in vocab)
               for k, t in enumerate(tokens))
# "security should be the top criterion", "security must come first": what it is, not work for it.
_STATE_WORDS = {"be", "come", "matter", "have", "been", "stay", "remain", "always", "never", "not", "also"}
_HE_NOT_INFINITIVE = {"לא", "לי", "לו", "לה", "לך", "לנו", "להם", "למה", "לגבי", "לפני", "לכן", "לפעמים"}


def named_sessions(utterance: str, sessions: list[Session]) -> list[Session]:
    """Every session the user clearly named, for "tell bluebell and lantern to ..."; ties are left out."""
    return [g[0] for g in name_groups(utterance, sessions) if len(g) == 1]


def match_session(utterance: str, sessions: list[Session]) -> Session | None:
    """The one session the user named, or None if none, several, or a tie (ask instead of guessing)."""
    groups = name_groups(utterance, sessions)
    return groups[0][0] if len(groups) == 1 and len(groups[0]) == 1 else None


def mentions(utterance: str, sessions: list[Session]) -> bool:
    return bool(name_groups(utterance, sessions))


_TOGETHER = {",", "and", "or", "&", "the", "session", "sessions", "one", "ones"}
_EACH = re.compile(r"\b(both|all|everyone|everybody|each)\b", re.I)


def _name_runs(tokens: list[str], groups: list[list[Session]]) -> list[tuple[int, int, set[int]]]:
    """(start, end, groups) of each run of one name's words in the tokens."""
    words = [{w for x in g for label, _ in _aliases(x) for w in _name_words(label)} for g in groups]
    runs: list[tuple[int, int, set[int]]] = []
    for i, t in enumerate(tokens):
        mine = {k for k, ws in enumerate(words) if any(_hears(w, t) for w in ws)}
        if mine and runs and runs[-1][1] == i and mine & runs[-1][2]:
            runs[-1] = (runs[-1][0], i + 1, runs[-1][2] & mine)
        elif mine:
            runs.append((i, i + 1, mine))
    return runs


def told_several(utterance: str, sessions: list[Session]) -> bool:
    """The words say whom it is for to two or more sessions ("I would not send it to remote, send it to billing") and
    nothing says each one gets it: "both", "all", one task said to each ("tell remote to A and billing to B"), or "tell
    remote and billing to ...". Which one is meant is asked, whatever the voice picked."""
    groups = name_groups(utterance, sessions, addressed=True, strong=True)
    if len(groups) < 2 or _EACH.search(utterance):
        return False
    tokens = _tokens(strip_tasks(utterance))
    runs = _name_runs(tokens, groups)
    if len(runs) < 2 or all(tokens[e:e + 1] == [";"] for _, e, _ in runs):
        return False
    first, last = runs[0][0], runs[-1][1]
    while first > 0 and tokens[first - 1] in _TOGETHER:
        first -= 1
    while last < len(tokens) and tokens[last] in _TOGETHER:
        last += 1
    inside = {k for s0, e0, _ in runs for k in range(s0, e0)}
    one_list = first > 0 and tokens[first - 1] in _TELL and tokens[last:last + 1] == [";"] \
        and all(k in inside or tokens[k] in _TOGETHER for k in range(first, last))
    return not one_list


def said_together(utterance: str, groups: list[list[Session]]) -> bool:
    """Two of these names said side by side ("deploy remote", "remote and docs", "remote, docs, pull"), and no "both",
    "all" or "each" says the request is for every one: which one is meant is asked, never sent to all. Not names in
    their own clauses ("tell remote to pull and review to test", "that goes to security, mirror is the topic"), nor
    "tell X and Y to ...", which says it is for each."""
    if len(groups) < 2 or _EACH.search(utterance):
        return False
    tokens = _tokens(strip_tasks(utterance))
    runs = _name_runs(tokens, groups)
    def told_list(start: int, end: int) -> bool:
        """The names are one list right after "tell" or "ask", and the task follows it."""
        k = start
        while k > 0 and (tokens[k - 1] in _TOGETHER or any(r[0] <= k - 1 < r[1] for r in runs)):
            k -= 1
        k2 = end
        while k2 < len(tokens) and (tokens[k2] in _TOGETHER or any(r[0] <= k2 < r[1] for r in runs)):
            k2 += 1
        # never with a name that is also the work ("tell remote, test and deploy to staging" may be one request)
        listed_words = [tokens[x] for x in range(k, k2) if tokens[x] not in _TOGETHER]
        return k > 0 and tokens[k - 1] in _TELL and tokens[k2:k2 + 1] == [";"] \
            and not any(w in _WORK_VERBS for w in listed_words)

    for (s1, e1, g1), (s2, e2, g2) in zip(runs, runs[1:]):
        gap = tokens[e1:s2]
        if g1 & g2 or not all(t in _TOGETHER for t in gap):
            continue
        told = told_list(s1, e2)  # "tell remote, review and docs to ..."
        # a comma joins them as a list, or when the second is also the work ("ask remote, review the docs")
        second = [tokens[k] for k in range(s2, e2)]
        listed = "," not in gap or tokens[e2:e2 + 1] in ([], [","], ["and"], ["or"], [";"], ["."]) \
            or len(second) == 1 and second[0] in _WORK_VERBS
        if not told and listed:
            return True
    return False


def excluded_sessions(utterance: str, sessions: list[Session], sends_only: bool = False) -> list[Session]:
    """Sessions the user ruled out: "everyone except beta" (`sends_only`: _negated)."""
    tokens = _tokens(strip_tasks(utterance))
    negated = sorted(_negated(tokens, _vocab(sessions), sends_only))
    return [s for s in sessions if negated and _score(s, tokens, negated, negated)]


def machines_named(utterance: str, sessions: list[Session]) -> list[str]:
    """The machines the words say something is for ("tell everyone on devbox", "everyone on the laptop, ..."), never
    one ruled out ("except the laptop") or one inside the request ("pull the devbox branch")."""
    tokens = _tokens(strip_tasks(utterance))
    vocab = _vocab(sessions)
    address = sorted(_address(tokens, vocab) - _negated(tokens, vocab))
    found = []
    for machine in sorted({s.machine for s in sessions if s.machine}):
        words = [w for w in _name_words(machine) if _distinctive(w)]
        if words and all(any(_hears(w, tokens[i]) for i in address) for w in words):
            found.append(machine)
    return found


# ---------- delivery ----------

_DETAIL_ASKED = re.compile(r"\b(?:explain|in detail|details?|walk me through|step by step|everything|all of)\b", re.I)


def voice_message(text: str, prefix: str = "") -> str:
    """Identical lines in quick succession are dropped by Claude Code; a tag keeps repeats distinct. A short question
    asks for a short answer: it is read aloud, and a long one is cut or reworded before the user hears it. `prefix`
    replaces the coding sessions' tag (an agent's: speaker_prefix). Text in Pointe's own frame (NOT_THE_USERS) goes as
    it is: neither tag."""
    if text.startswith(NOT_THE_USERS):
        return text
    # A question, also one the model relayed with a note after it ("…? Please answer from NOTES.md.")
    short = "?" in text and len(text) <= 300 and not _DETAIL_ASKED.search(text)
    hint = ("; the answer is read aloud: one or two short sentences, the answer first, not where you read it, and a "
            "caveat only if it changes the answer") if short else ""
    who = SENDER.get()
    return f"{prefix or (person_prefix(who) if who else VOICE_PREFIX)} #{secrets.token_hex(2)}{hint}] {text}"


RECEIPT_SECS = 1.5  # Claude Code answers a held or refused message in about 0.2 s; an accepted one gets no answer
HELD_WATCH_SECS = 600.0  # how long a held message's reply address stays open for the user's answer in the terminal


async def post_inbox(session: Session, text: str, receipt: bool = False) -> bool:
    """True when Claude Code took the message for Claude. With `receipt`, the message carries a reply address so Claude
    Code can say it held or refused it (`peer_message_status`); nothing is ever written back on the inbox connection
    itself. The address is offered only when asked: a session that has one tries to answer through it."""
    if not session.inbox_socket:  # registered without one (an older plugin, a test): not delivered, never a crash
        logger.error(f"inbox post to {session.name} failed: it has no inbox socket")
        return False
    reply = await _Receipts.open(session.inbox_socket) if receipt else None
    try:
        _, writer = await asyncio.open_unix_connection(session.inbox_socket)
        lines = []
        if session.inbox_token:
            lines.append({"type": "auth", "token": session.inbox_token})
        line = {"type": "user", "message": {"role": "user", "content": voice_message(text)}}
        if reply is not None:
            line.update({"from": f"uds:{reply.path}", "msg_id": reply.msg_id})
        lines.append(line)
        writer.write("".join(json.dumps(line) + "\n" for line in lines).encode())
        await writer.drain()
        writer.close()
    except OSError as e:
        logger.error(f"inbox post to {session.name} failed: {e}")
        if reply is not None:
            reply.close()
        return False
    if reply is None:
        return True
    status = await reply.next(RECEIPT_SECS)
    if status == "held":
        session.held_at = held = time.time()
        logger.warning(f"{session.name}: Claude Code held the voice's message for approval in its terminal")
        asyncio.create_task(_watch_held(session, reply, held))
        return False
    reply.close()
    if status in ("refused", "denied", "expired", "dropped"):
        session.refused_at = time.time() if status == "refused" else None
        logger.warning(f"{session.name}: Claude Code did not deliver the voice's message ({status})")
        return False
    session.held_at = session.refused_at = None
    return True  # no answer (accepted) or "delivered"


async def _watch_held(session: Session, reply: "_Receipts", held: float) -> None:
    """The user answers a held message in the terminal; Claude Code says how, and then it is not held any more."""
    try:
        status = await reply.next(HELD_WATCH_SECS)
    finally:
        reply.close()
    logger.info(f"{session.name}: the held message was {status or 'not answered in time'}")
    if session.held_at == held:
        session.held_at = None


class _Receipts:
    """A reply address for one message: a socket beside the session's own (Claude Code answers only an address in its
    socket's directory), and the statuses Claude Code sends to it, oldest first."""

    def __init__(self, path: str, msg_id: str):
        self.path, self.msg_id = path, msg_id
        self.statuses: asyncio.Queue[str] = asyncio.Queue()
        self.server: asyncio.AbstractServer | None = None

    @classmethod
    async def open(cls, inbox_socket: str) -> "_Receipts | None":
        path = os.path.join(os.path.dirname(inbox_socket), f"pointe-{os.getpid()}-{secrets.token_hex(4)}.sock")
        receipts = cls(path, str(uuid.uuid4()))
        try:
            receipts.server = await asyncio.start_unix_server(receipts._read, path)
        except OSError as e:  # a path too long for a socket, a directory it may not write: send without one
            logger.warning(f"no reply address beside {inbox_socket}: {e}")
            return None
        return receipts

    async def _read(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await asyncio.wait_for(reader.readline(), 5):
                try:
                    frame = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(frame, dict) or frame.get("orig_msg_id") != self.msg_id:
                    continue  # not about this message: a reply the session tried to send here is not a receipt
                if frame.get("type") == "control" and frame.get("action") == "peer_message_status":
                    status = frame.get("status")
                    self.statuses.put_nowait("refused" if frame.get("status_detail") == "refused" else str(status))
        except (OSError, asyncio.TimeoutError, ValueError):
            pass
        finally:
            writer.close()

    async def next(self, secs: float) -> str | None:
        try:
            return await asyncio.wait_for(self.statuses.get(), secs)
        except asyncio.TimeoutError:
            return None

    def close(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None
        try:
            os.unlink(self.path)
        except OSError:
            pass


# ---------- following a transcript ----------

def _tool_detail(tool_input: dict) -> str:
    keys = ("description", "command", "file_path", "pattern", "prompt")
    return next((str(tool_input[k]) for k in keys if k in tool_input), "")[:200]


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


# `blocked_on` of a session whose request waited when Pointe stopped, until something says whether it still does.
ASKED_BEFORE = "asked before the restart"


def _asked_before(session: Session) -> None:
    """A session read back at a start. A request it waited on was held over a connection that ended with the last
    process, and can have been answered in its terminal since: it never comes back as one to answer here, only as one
    to check there. Cleared by the harness's own word, its record moving, or its next request. Another machine's keeps
    its card: its node holds the request, says at its link whether it still does, and checks every answer.
    One already there from the restart before this keeps since when, and that the user was told (told_to_check)."""
    asked, since, told = session.blocked_on == ASKED_BEFORE, session.blocked_since, session.nudged_at
    session.blocked_on, session.blocked_since, session.nudged_at = "", None, 0.0
    if session.machine:
        return
    waited = bool(session.permission_id) or asked
    for f in fields(Session):
        if f.name.startswith("permission_"):
            setattr(session, f.name, f.default)
    from pointe import harnesses

    # an agent framework has no terminal to check: its own timeout ends the request
    waited = waited and not getattr(harnesses.of(session), "framework", False)
    if waited:
        session.blocked_on, session.blocked_since = ASKED_BEFORE, time.time()
    if waited and asked and isinstance(since, (int, float)) and isinstance(told, (int, float)):
        session.blocked_since, session.nudged_at = since, told


def checked_there(session: Session) -> None:
    """Whether the request from before the restart still waits is known now."""
    if session.blocked_on == ASKED_BEFORE:
        session.blocked_on, session.blocked_since = "", None


def told_to_check(session: Session) -> bool:
    """The user was told once, out loud, to check its terminal. With no word from the harness the mark can stay for
    good, and saying it again tells nothing new."""
    return session.blocked_on == ASKED_BEFORE and not message_held(session) and session.nudged_at > (session.blocked_since or 0.0)


# What a harness says a session waits for at a prompt in its terminal, in the words the voice and the screens use. Fixed
# words: the harness's own string is never said or shown as it came.
TERMINAL_WAITS = {"permission prompt": "a permission prompt", "input needed": "a question", "sandbox request": "a sandbox request",
                  "worker request": "a request from one of its workers", "dialog open": "an open dialog",
                  ASKED_BEFORE: "a request from before the restart, to check"}
HELD_WAIT = "a message from the voice, held for approval"
# The one setting that lets the voice's messages through (Claude Code's cross-session messaging docs).
INBOX_FIX = "Set crossSessionInbound to accept in that session's Claude Code settings to let the voice through."
HELD_NEED = f"A message from the voice, held for approval in its terminal. Approve it there. {INBOX_FIX}"
REFUSED_NEED = f"Its Claude Code refuses messages from other sessions, so the voice's message did not reach it. {INBOX_FIX}"
REFUSED_SHOW_SECS = 300.0  # how long the screens say so: as long as Claude Code keeps a held message by default


# The prompts the agent itself put up. An open dialog may be one the user opened, at the keyboard: it is state, not news.
ASKED_WAITS = ("permission prompt", "input needed", "sandbox request", ASKED_BEFORE)
TERMINAL_NEWS_AFTER_SECS = 15.0  # a prompt answered at the keyboard within this never alerts


def terminal_wait(session: Session) -> str:
    """What the session waits for at a prompt in its own terminal, or "". A request the voice holds is not one: that
    wait is the permission itself."""
    if session.permission_id:
        return ""
    if message_held(session):
        return f"{HELD_WAIT} in its terminal"
    if not session.blocked_on:
        return ""
    return f"{TERMINAL_WAITS.get(session.blocked_on, 'a prompt')} in its terminal"


def message_held(session: Session, now: float | None = None) -> bool:
    """Claude Code holds the voice's last message for approval in the session's terminal. Its own receipt ends that
    (post_inbox); past HELD_WATCH_SECS nothing here knows, so it is not claimed."""
    return session.held_at is not None and (time.time() if now is None else now) - session.held_at < HELD_WATCH_SECS


def inbox_need(session: Session, now: float) -> str:
    """What the screens say when Claude Code set the voice's message aside, with the setting that fixes it; or ""."""
    if message_held(session, now) and not session.permission_id:
        return HELD_NEED
    if session.refused_at is not None and now - session.refused_at < REFUSED_SHOW_SECS:
        return REFUSED_NEED
    return ""


def terminal_wait_since(session: Session, now: float) -> float | None:
    """Since when it has stood at a prompt of its own in its terminal, once that is worth telling the user who is not
    there: an alert and, later, a nudge. None before that, and for a dialog."""
    if message_held(session, now) and not session.permission_id:
        since = session.held_at
    elif session.blocked_on not in ASKED_WAITS:
        return None
    else:
        since = session.blocked_since
    if not terminal_wait(session) or since is None:
        return None
    return since if now - since >= TERMINAL_NEWS_AFTER_SECS else None


def wait_state(session: Session) -> dict:
    """What a node ships in its `sessions` snapshot about a wait in the session's own terminal, in the node's clock: the
    harness's word for the prompt (`blocked_on`, which the hub maps to fixed words like this machine does), and a message
    from the voice Claude Code holds there."""
    return {"blocked_on": session.blocked_on, "blocked_since": session.blocked_since if session.blocked_on else None,
            "held_at": session.held_at if message_held(session) else None}


def _node_time(value, skew: float) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return value + skew if ok else None


def apply_wait_state(session: Session, entry: dict, skew: float) -> None:
    """A node's `wait_state` on the hub's copy of the session, its times shifted by the clock skew measured at the
    node's hello. An unchanged wait keeps the time the hub gave it, so an alert keeps its id. An entry from a node older
    than pre-release 1.12.0 carries none of it and changes nothing."""
    if "blocked_on" not in entry:
        return
    blocked = entry.get("blocked_on")
    blocked = blocked[:64] if isinstance(blocked, str) else ""
    if blocked != session.blocked_on:
        session.blocked_on = blocked
        session.blocked_since = (_node_time(entry.get("blocked_since"), skew) or time.time()) if blocked else None
    held = _node_time(entry.get("held_at"), skew)
    if held is None:
        session.held_at = None
    elif session.held_at is None:
        session.held_at = min(held, time.time())


def _moved(session: Session) -> None:
    """Its record moved, so the prompt it stood at was answered: a tool ran, the turn went on or ended."""
    session.active_at = time.time()
    session.blocked_on, session.blocked_since = "", None


def _turn_ended(session: Session) -> None:
    """A pending permission cannot outlive the turn: it was answered in the terminal."""
    session.busy = False
    session.idle_since = time.time()
    if session.permission_id:
        session.permission_id, session.permission_since = None, None
        if session.permission_answer is not None and not session.permission_answer.done():
            session.permission_answer.set_result(None)
        REGISTRY.save()


REPOINT_EVERY_SECS = 5.0
RESUME_FOLLOW_SECS = 120.0  # a follower within this long of the last one on the same file reads what it missed
# Claude Code ends a turn with a `system` `turn_duration` entry, after its Stop hooks: end_turn alone is not the end, as
# one message's end_turn comes in several entries and a Stop hook can send the agent back to work. A record that never
# writes turn_duration: end_turn is the end once nothing else follows for this long.
END_SETTLE_SECS = 5.0
DURATION_SCAN_BYTES = 2_000_000


def _writes_durations(path: Path) -> bool:
    """Whether this Claude Code record ends its turns with `turn_duration`, read from its recent past."""
    with path.open("rb") as f:
        f.seek(max(0, f.seek(0, os.SEEK_END) - DURATION_SCAN_BYTES))
        tail = f.read()
    for line in tail.splitlines():
        if b"turn_duration" in line:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("type") == "system" and entry.get("subtype") == "turn_duration":
                return True
    return False


def _ids(session: Session) -> list[str]:
    """The ids Claude Code may come back with for this session: the one it joined with, and the one it runs under now
    (a /clear or a /resume inside it moves it to a new id and file, and `claude --resume` reopens that one)."""
    now = Path(session.transcript).stem if session.harness == "claude-code" and not session.machine else ""
    return [session.id] + ([now] if now and now != session.id else [])


def current_transcript(session: Session) -> str:
    """Where this session writes now: its harness knows (Claude Code moves a session to a new file on /clear)."""
    from pointe import harnesses

    return harnesses.of(session).transcript_path(session)


async def follow_transcript(session: Session, feed: Feed, on_turn_end: Callable[[], None]) -> None:
    """Claude Code's activity, read from the session transcript (works for any session, no hooks)."""
    session.followed = True
    try:
        while True:
            await _follow_one(session, feed, on_turn_end)
    finally:
        session.followed = False


async def _follow_one(session: Session, feed: Feed, on_turn_end: Callable[[], None]) -> None:
    """Follows the session's current file; returns when the session has moved to another one."""
    from pointe import harnesses
    from pointe.harnesses.base import finished_tag

    harness = harnesses.of(session)
    who = harness.label  # "claude-code", "opencode": how the feed names the agent, read back by the daemon
    session.transcript = current_transcript(session)
    path = Path(session.transcript)
    while not path.exists():
        await asyncio.sleep(1)
        session.transcript = current_transcript(session)
        path = Path(session.transcript)
    checked = time.time()
    claude = harness.name == "claude-code"  # the other agents' records are Pointe's own: one end_turn per finished turn
    durations = claude and _writes_durations(path)
    said: list[str] = []  # the final words of a turn Claude Code has not ended yet
    said_at, said_from = 0.0, 0

    async def report() -> None:
        text = "\n\n".join(said)
        said.clear()
        session.artifacts = session.turn.finish(text, session.cwd, local=not session.machine)
        _turn_ended(session)
        on_turn_end()
        await feed(session, f"{finished_tag(who)} {FINAL_MARK}{text}", True)

    async def back_to_work() -> None:
        """A Stop hook sent it back to work: what it said is progress, not its report."""
        for text in said:
            await feed(session, f"[{who} wrote]\n{text}", False)
        said.clear()

    with path.open() as f:
        f.seek(0, os.SEEK_END)
        last = session.followed_to
        # A follower stopped on this file a moment ago (the call dropped): what was written since is news, not history.
        if last and last[0] == str(path) and time.time() - last[2] < RESUME_FOLLOW_SECS and last[1] <= f.tell():
            f.seek(last[1])
        while True:
            # Words not yet reported are read again by a follower that resumes here.
            session.followed_to = (str(path), said_from if said else f.tell(), time.time())
            at = f.tell()
            line = f.readline()
            if not line:
                if said and not durations and time.time() - said_at >= END_SETTLE_SECS:
                    await report()
                await asyncio.sleep(0.3)
                if time.time() - checked > REPOINT_EVERY_SECS:
                    checked = time.time()
                    if current_transcript(session) != session.transcript:
                        logger.info(f"{session.name} moved to a new transcript")
                        return
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if claude and entry.get("type") == "system" and entry.get("subtype") == "turn_duration" \
                    and not entry.get("isSidechain"):
                durations = True
                if said:
                    await report()
                continue
            if entry.get("isSidechain") or entry.get("type") not in ("user", "assistant"):
                continue
            message = entry.get("message") or {}
            content = message.get("content")
            _moved(session)
            if entry["type"] == "user":
                results = [b for b in (content if isinstance(content, list) else []) if isinstance(b, dict)
                           and b.get("type") == "tool_result"]
                # Not typed by the user (a Stop hook's feedback is one): Claude Code goes on working with it.
                meta = bool(entry.get("isMeta"))
                typed = harness.noise(content) if isinstance(content, str) and not meta else ""
                stopped = _text(content).strip().startswith("[Request interrupted by user")
                if said and (meta or stopped):
                    await back_to_work()
                elif said and (typed or (entry.get("origin") or {}).get("kind") == "task-notification"):
                    await report()  # a new turn begins: the last one ended, whether or not its end was written
                for block in results:
                    session.turn.result(block)
                if stopped:
                    session.turn.reset()
                    _turn_ended(session)
                    on_turn_end()
                    await feed(session, f"[{who} was interrupted by the user and stopped]", False)
                    continue
                finding = agent_finding(content) if isinstance(content, str) else ""
                if finding:
                    await feed(session, f"[a background agent of {who} reported, keep this in mind, say nothing yet] {finding[:3000]}", False)
                if isinstance(content, str) and entry.get("isCompactSummary"):
                    await feed(session, f"[{who} compacted its context; its own summary, keep this in mind, say nothing] {content[:4000]}", False)
                if isinstance(content, str) and content.strip() and not typed:
                    session.noise += 1
                if typed:
                    session.idle_since, session.needs = None, None
                    session.turn.reset()  # a new turn begins
                    if not from_a_voice(typed):  # a relay can answer one question of several: they last until the next report
                        session.open_questions, session.typed_approval = [], ""
                if typed and not from_a_voice(typed):
                    await feed(session, f"[the user typed this straight to {who}, which already has it: nothing to send] {typed}", False)
                continue
            if said and message.get("stop_reason") != "end_turn":
                await back_to_work()
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "tool_use":
                    session.turn.use(block, session.cwd)
                    session.step = (time.time(), step_of(block.get("name"), block.get("input")))
                    session.busy = True
                    session.idle_since, session.needs = None, None
                    await feed(session, f"[{who} is using {block.get('name')}, perhaps still waiting for approval] {_tool_detail(block.get('input') or {})}",
                               False)
                elif block.get("type") == "text" and block.get("text", "").strip():
                    text = block["text"].strip()
                    if message.get("stop_reason") == "end_turn":
                        if not said:
                            said_from = at
                        said.append(text)
                        said_at = time.time()
                        if not claude:
                            await report()
                    else:
                        await feed(session, f"[{who} wrote]\n{text}", False)


NUDGE_AFTER_SECS = 45
NUDGE_REPEAT_SECS = 300
QUIET_USER_SECS = 20
QUIET_BOT_SECS = 10


def waiting_since(s: Session) -> float | None:
    """Since when the session has been stuck on the user: a question at turn end, a permission, or a prompt of its own
    in its terminal."""
    times = [t for t in (s.idle_since if s.needs else None, s.permission_since if s.permission_id else None,
                         terminal_wait_since(s, time.time())) if t is not None]
    return min(times) if times else None


def pick_nudge(sessions: list[Session], now: float, last_user_speech: float, last_bot_speech: float) -> Session | None:
    """The session most worth a spoken nudge: stuck on the user longest, and only when the room is quiet."""
    if now - last_user_speech < QUIET_USER_SECS or now - last_bot_speech < QUIET_BOT_SECS:
        return None
    stuck = []
    for s in sessions:
        since = waiting_since(s) if not told_to_check(s) else s.idle_since if s.needs else None
        if since is None or now - since < NUDGE_AFTER_SECS or s.dismissed_wait == since:
            continue
        if s.nudged_at > since and now - s.nudged_at < NUDGE_REPEAT_SECS:
            continue
        stuck.append((since, s))
    return min(stuck, key=lambda x: x[0])[1] if stuck else None


TAIL_BLOCK = 256 * 1024
TAIL_MAX_BYTES = 8 * 1024 * 1024


def recent_history(session: Session, max_entries: int, max_chars: int, line_cap: int = 1500,
                   max_bytes: int = TAIL_MAX_BYTES, since: float | None = None) -> str:
    """The session's recent conversation as plain text; with `since`, only entries stamped at or after it.

    Read backwards from the end: transcripts grow to hundreds of megabytes, and routing reads several. A remote
    session's record carries its node's clock, so `since` is shifted by that node's measured skew.
    """
    if since is not None and session.machine and (m := MACHINES.get(session.machine)):
        since -= m.skew
    return "\n".join(_recent_lines(session, max_entries, max_chars, line_cap, max_bytes, since)[0])[-max_chars:]


_STAMP = re.compile(rb'"timestamp"\s*:\s*"([0-9T:.+-]+Z?)"')


def _stamped_before(raw: bytes, since: float) -> bool:
    """An entry whose timestamp is older than `since`. Entries without one are kept."""
    found = _STAMP.search(raw)
    if not found:
        return False
    try:
        return datetime.fromisoformat(found.group(1).decode().replace("Z", "+00:00")).timestamp() < since
    except ValueError:
        return False


def _recent_lines(session: Session, max_entries: int, max_chars: int, line_cap: int,
                  max_bytes: int, since: float | None = None) -> tuple[list[str], int]:
    """The newest history lines, oldest first, and the file offset where they start. With `since`, the walk back stops
    at the first entry stamped before it."""
    path = Path(session.transcript or "")
    if not session.transcript or not path.is_file():  # an empty path is ".", a folder: opening it crashed the call
        return [], 0
    lines: list[str] = []  # newest first
    size, start = 0, 0
    with path.open("rb") as f:
        pos = f.seek(0, os.SEEK_END)
        end, partial = pos, b""
        while pos > 0 and len(lines) < max_entries and size < max_chars and end - pos < max_bytes:
            step = min(TAIL_BLOCK, pos)
            pos -= step
            f.seek(pos)
            chunk = f.read(step) + partial
            raws = chunk.split(b"\n")
            partial = raws.pop(0) if pos > 0 else b""  # may be cut mid-line; finished by the next block
            offset = pos + len(chunk) + 1  # walking back: each line starts len(raw) + 1 before the previous one
            for raw in reversed(raws):
                offset -= len(raw) + 1
                if since is not None and _stamped_before(raw, since):
                    return list(reversed(lines)), start
                line = _history_line(raw, line_cap)
                if line:
                    lines.append(line)
                    start = offset
                    size += len(line) + 1
                    if len(lines) >= max_entries or size >= max_chars:
                        break
    return list(reversed(lines)), start


def _record_entry(raw: bytes) -> dict | None:
    """One line of a Claude Code record as a history entry: a finished reply ("agent"), or a prompt typed in its
    terminal ("terminal"), with when. A prompt that came through Pointe is the user's turn in the conversation already,
    and a tool's output, a hook's text or a compaction summary is nobody's words."""
    try:
        entry = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(entry, dict) or entry.get("isSidechain") or entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    message = entry.get("message") or {}
    if not isinstance(message, dict):
        return None
    if entry.get("type") == "assistant" and message.get("stop_reason") == "end_turn":
        who, text = "agent", _text(message.get("content")).strip()
    elif entry.get("type") == "user" and isinstance(message.get("content"), str):
        text = human_text(message["content"])
        who = "terminal"
        if not text or from_a_voice(text) or text.startswith("[Request interrupted"):
            return None
    else:
        return None
    stamp = entry.get("timestamp")
    try:
        at = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
    return {"who": who, "text": text, "at": at} if text else None


PAGE_MAX_BYTES = 8 * TAIL_MAX_BYTES  # an older page reads this far back from where its time begins


def history_entries(session: Session, before: float | None, limit: int, max_bytes: int | None = None) -> list[dict]:
    return history_scan(session, before, limit, max_bytes)[0]


def history_scan(session: Session, before: float | None, limit: int,
                 max_bytes: int | None = None) -> tuple[list[dict], float | None]:
    """The session's own words for its history on the screens (GET /voice/history): its finished replies and the prompts
    typed in its terminal, newest `limit` before `before`, oldest first, each with its file offset (history_entry_at).
    Read backwards from the end, as recent_history is. A session on another machine is read from the record this hub
    keeps of it, its node's clock shifted by the measured skew. With them, the time the read stopped at when it reached
    `max_bytes` before `limit` entries, else None: older entries were not read, and a page must not go past it."""
    path = Path(session.transcript or "")
    if not session.transcript or not path.is_file():
        return [], None
    skew = (m.skew if session.machine and (m := MACHINES.get(session.machine)) else 0.0)
    found: list[dict] = []
    with path.open("rb") as f:
        size = f.seek(0, os.SEEK_END)
        pos = _offset_before(f, size, before - skew) if before is not None else size  # an older page: no rescan of the newer
        end, partial = pos, b""
        if max_bytes is None:
            max_bytes = TAIL_MAX_BYTES if before is None else PAGE_MAX_BYTES
        oldest = None  # the oldest time read, on any line
        while pos > 0 and len(found) < limit and end - pos < max_bytes:
            step = min(TAIL_BLOCK, pos)
            pos -= step
            f.seek(pos)
            chunk = f.read(step) + partial
            raws = chunk.split(b"\n")
            partial = raws.pop(0) if pos > 0 else b""
            offset = pos + len(chunk) + 1
            for raw in reversed(raws):
                offset -= len(raw) + 1
                if (stamp := _STAMP.search(raw)) is not None:
                    try:
                        oldest = datetime.fromisoformat(stamp.group(1).decode().replace("Z", "+00:00")).timestamp() + skew
                    except ValueError:
                        pass
                e = _record_entry(raw) if raw.strip() else None
                if e is None:
                    continue
                e["at"] += skew
                if before is not None and e["at"] >= before:
                    continue
                found.append({**e, "offset": offset})
                if len(found) >= limit:
                    break
        capped = pos > 0 and len(found) < limit
    return list(reversed(found)), (oldest if capped else None)


def _offset_before(f, size: int, before: float) -> int:
    """A line start past which no entry is older than `before`, found by halving the file (a record grows in time
    order), so an old page of a long record reads only a block or two."""
    lo, hi = 0, size
    while hi - lo > TAIL_BLOCK:
        mid = (lo + hi) // 2
        f.seek(mid)
        f.readline()  # the next line start
        stamp = None
        while stamp is None:
            raw = f.readline()
            if not raw:
                break
            found = _STAMP.search(raw)
            if found:
                try:
                    stamp = datetime.fromisoformat(found.group(1).decode().replace("Z", "+00:00")).timestamp()
                except ValueError:
                    stamp = None
        if stamp is None or stamp >= before:
            hi = mid
        else:
            lo = mid
    f.seek(hi)
    if hi < size and hi > 0:
        f.readline()  # past the line it lands in: the scan back starts at a whole line
        hi = f.tell()
    return hi


def history_entry_at(session: Session, offset: int) -> dict | None:
    """The entry that starts at this offset of the session's record, whole; None when no entry starts there."""
    path = Path(session.transcript or "")
    if not session.transcript or not path.is_file() or offset < 0:
        return None
    with path.open("rb") as f:
        if offset >= f.seek(0, os.SEEK_END):
            return None
        f.seek(offset)  # a key the route gave starts a line; anything else is not a whole record entry
        e = _record_entry(f.readline())
    if e is None:
        return None
    if session.machine and (m := MACHINES.get(session.machine)):
        e["at"] += m.skew
    return {**e, "offset": offset}


SUMMARY_MARK = b'"isCompactSummary"'


def how_it_began(session: Session, lines: int = 3, read: int = 256_000) -> str:
    """Its first few things the user typed: a goal stated long ago, ready before the notes are, and cheap at any file size."""
    try:
        with Path(session.transcript).open("rb") as f:
            raws = f.read(read).split(b"\n")[:-1]
    except OSError:
        return ""
    found = [line for line in (_history_line(raw, 800) for raw in raws) if line.startswith("[user]")]
    return "\n".join(found[:lines])


def older_mentions(session: Session, before: int, question: str, limit: int = 30_000) -> str:
    """Lines older than `before` that share a distinctive word with the question: a constraint said on day one must not
    read as "never mentioned" because tool noise pushed it out of the window."""
    keys = {w for w in re.findall(r"[\w-]{5,}", question.lower())} - {"about", "which", "there", "their", "where", "would", "could", "should", "session", "claude"}
    if not keys:
        return ""
    found, size, offset = [], 0, 0
    with Path(session.transcript).open("rb") as f:
        for raw in f:
            if offset >= before or size > limit:
                break
            offset += len(raw)
            lowered = raw.lower()
            if any(k.encode() in lowered for k in keys):
                line = _history_line(raw, 2000)
                if line:
                    found.append(line)
                    size += len(line)
    return "\n".join(found)


def session_record(session: Session, max_chars: int = 400_000, question: str = "") -> str:
    """What a question about a session is answered from: its newest messages whole, and, when they do not reach
    back far enough, Claude Code's own latest compaction summary of everything before them, plus older lines that
    mention the question's words. Blocking: reads up to the whole transcript, so call it off the event loop."""
    lines, start = _recent_lines(session, max_entries=100_000, max_chars=max_chars, line_cap=20_000,
                                 max_bytes=256 * 1024 * 1024)
    if start == 0:
        return "\n".join(lines)
    summary = ""
    with Path(session.transcript).open("rb") as f:
        offset = 0
        for raw in f:
            if offset >= start:
                break
            offset += len(raw)
            if SUMMARY_MARK in raw:
                try:
                    entry = json.loads(raw)
                except ValueError:
                    continue
                if entry.get("isCompactSummary") is True:
                    summary = (entry.get("timestamp", "")[:16], _text((entry.get("message") or {}).get("content")))
    head = (f"[earlier work, Claude Code's own summary from {summary[0]}]\n{summary[1][:60_000]}\n"
            "[the newest messages follow]\n") if summary else ""
    older = older_mentions(session, start, question) if question else ""
    gap = ("[this record does not hold every older message: \"not in the transcript\" means not in what was read]\n"
           + (f"[older lines that mention the question's words]\n{older}\n" if older else ""))
    return gap + head + "\n".join(lines)


def _history_line(raw: bytes, cap: int = 1500) -> str:
    try:
        entry = json.loads(raw)
    except ValueError:
        return ""
    if not isinstance(entry, dict) or entry.get("isSidechain") or entry.get("type") not in ("user", "assistant"):
        return ""
    text = _text((entry.get("message") or {}).get("content")).strip()
    if entry["type"] == "user" and not entry.get("isCompactSummary"):
        finding = agent_finding(text)
        text = human_text(text)
        if finding:
            return f"[background agent] {excerpt(finding, cap)}"
    if not text:
        return ""
    return f"[{'user' if entry['type'] == 'user' else 'claude-code'}] {excerpt(text, cap)}"


_TITLE_KINDS = (("custom-title", "customTitle"), ("agent-name", "agentName"), ("ai-title", "aiTitle"))
TITLE_TAIL_BYTES = 512_000


_JOIN_COMMANDS = re.compile(r"<command-name>/(?:pointe:)?voice</command-name>|claude-voice-attach")


def _joined_first(transcript: str) -> bool:
    """Was joining the voice the session's first prompt? Then Claude Code titles the session after that."""
    try:
        with open(transcript, encoding="utf-8", errors="replace") as f:
            for _, line in zip(range(400), f):
                if '"type":"user"' not in line.replace(" ", ""):
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                content = (record.get("message") or {}).get("content")
                if record.get("isMeta") or not isinstance(content, str):
                    continue
                return bool(_JOIN_COMMANDS.search(content))
    except OSError:
        pass
    return False


def session_title(transcript: str, tail_bytes: int = TITLE_TAIL_BYTES) -> str | None:
    """The name Claude Code shows for the session: a /rename title, else an agent name, else its own AI title.

    Read from the end of the transcript, where the latest title record is; cleaned into a speakable name.
    """
    try:
        with open(transcript, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - tail_bytes))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    found: dict[str, str] = {}
    keys = dict(_TITLE_KINDS)
    for line in tail.splitlines():
        if "title" not in line and "agent-name" not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue  # the first line of the tail can be cut mid-record
        kind = record.get("type") if isinstance(record, dict) else None
        if kind in keys:
            found[kind] = str(record.get(keys[kind]) or "")
    if found.get("ai-title") and _joined_first(transcript):
        del found["ai-title"]  # it describes joining the voice, the same for every session that started that way
    for kind, _ in _TITLE_KINDS:
        name = " ".join(re.sub(r"[^\w ./-]+", " ", found.get(kind, "")).split())
        if len(name) > 40:
            name = name[:40].rsplit(" ", 1)[0]
        name = name.strip(" ./-")
        if name:
            return name
    return None
