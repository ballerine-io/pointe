"""Write docs/design/parity-matrix.md: which feature each surface has, read from the code of all three.

    python3 tools/parity.py            write docs/design/parity-matrix.md
    python3 tools/parity.py --check    exit 1 if the file is not what this would write
    python3 tools/parity.py --json     the matrix as JSON on stdout (tests/test_parity_matrix.py reads it)

The four surfaces are the page (ui.html), the iPhone app (apps/ios/Pointe and the package it links), the Mac app
(apps/macos/PointeMac and the package it links) and the Linux hub: the same page, served by a daemon on Linux
(docs/linux.md). The Linux column reads the page's sources with the page's patterns unless a row says otherwise; what
the daemon does differently off a Mac is LINUX_BRANCHES, one entry per Mac-only branch in pointe/ (mac_only_branches). A feature is a row of FEATURES: per surface, the regular expressions that
must all be found in that surface's sources. All found is "yes", some is "partial", none is "no". A surface that cannot
have the feature carries the reason in `bound`, and is "n/a". The Swift the two apps share (apps/PointeKit) counts for
an app only when its project links that target, and is read with the other platform's `#if os(...)` branches blanked,
so a screen compiled out of the Mac app does not count for it. Standard library only.
"""

import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = "docs/design/parity-matrix.md"
BASELINE = "tools/parity_baseline.json"
SURFACES = ("web", "ios", "mac", "linux")
NAMES = {"web": "Page", "ios": "iPhone", "mac": "Mac", "linux": "Linux hub"}

# ---------- sources ----------

_IF = re.compile(r"^\s*#(if|elseif|else|endif)\b(.*)$")


def _truth(condition: str, platform: str) -> bool | None:
    """True or False when the condition is decided by the platform alone; None when it is not (DEBUG, a mix)."""
    c = condition.split("//")[0].strip()  # a comment after the condition is not part of it
    facts = {"os(iOS)": platform == "ios", "os(macOS)": platform == "mac", "canImport(UIKit)": platform == "ios",
             "canImport(AppKit)": platform == "mac"}
    if c in facts:
        return facts[c]
    if c.startswith("!") and c[1:].strip() in facts:
        return not facts[c[1:].strip()]
    return None


def for_platform(text: str, platform: str) -> str:
    """The Swift source as one platform compiles it: lines in a branch the platform does not take are blanked, so
    line numbers stay. A condition that is not about the platform keeps every branch."""
    out, stack = [], []  # stack: [taken so far in this #if chain (None: undecided), this branch is live]
    for line in text.split("\n"):
        m = _IF.match(line)
        if m:
            word, rest = m.group(1), m.group(2)
            if word == "if":
                t = _truth(rest, platform)
                stack.append([t, t is not False])
            elif word in ("elseif", "else") and stack:
                taken = stack[-1][0]
                t = True if word == "else" else _truth(rest, platform)
                if taken is None or t is None:
                    stack[-1] = [None, True]
                else:
                    stack[-1] = [taken or t, (not taken) and t]
            elif word == "endif" and stack:
                stack.pop()
            out.append("")
            continue
        out.append(line if all(live for _, live in stack) else "")
    return "\n".join(out)


_DEPENDS = re.compile(r'\.target\(name: "(\w+)"(?:, dependencies: \[([^\]]*)\])?')


def linked(project: Path, root: Path) -> list[str]:
    """The package targets an app links: the products its project names, and the targets those depend on. A module the
    app does not link is not the app's code, whatever it holds."""
    depends = {name: re.findall(r'"(\w+)"', deps or "")
               for name, deps in _DEPENDS.findall((root / "apps" / "PointeKit" / "Package.swift").read_text())}
    todo = re.findall(r"isa = XCSwiftPackageProductDependency;[^}]*?productName = (\w+);", (project / "project.pbxproj").read_text())
    seen: list[str] = []
    while todo:
        target = todo.pop()
        if target in depends and target not in seen:
            seen.append(target)
            todo += depends[target]
    return sorted(seen)


def sources(surface: str, root: Path = ROOT) -> dict[str, str]:
    """Path (relative to the repository) to text, for one surface."""
    if surface in ("web", "linux"):  # a Linux hub serves the same page
        return {path.name: path.read_text() for path in sorted((root / "pointe").glob("ui*.html"))}  # the page and the parts daemon.py puts in it
    # the iPhone app's own folders: the app, the intents it shares with its widget extension, and the extension
    project, own = {"ios": ("apps/ios/Pointe.xcodeproj", ["apps/ios/Pointe", "apps/ios/PointeShared", "apps/ios/PointeWidget"]),
                    "mac": ("apps/macos/PointeMac.xcodeproj", ["apps/macos/PointeMac"])}[surface]
    folders = own + [f"apps/PointeKit/Sources/{target}" for target in linked(root / project, root)]
    found = {}
    for folder in folders:
        for path in sorted((root / folder).rglob("*.swift")):
            found[str(path.relative_to(root))] = for_platform(path.read_text(), surface)
    return found


# ---------- the features ----------

@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    web: tuple[str, ...] = ()
    ios: tuple[str, ...] = ()
    mac: tuple[str, ...] = ()
    linux: tuple[str, ...] = ()
    bound: dict = field(default_factory=dict)  # surface -> why it cannot have the feature

    def needs(self, surface: str) -> tuple[str, ...]:
        return getattr(self, surface)


def F(id: str, title: str, web=(), swift=(), ios=None, mac=None, linux=None) -> Feature:
    """`swift` is what both apps must show; `ios` or `mac` replaces it for one. `linux` is the page's (patterns or
    reason) unless given: a Linux hub serves the same page. A list is patterns; a plain sentence in place of a list is
    the reason that surface cannot have the feature."""
    given = {"web": web, "ios": swift if ios is None else ios, "mac": swift if mac is None else mac,
             "linux": web if linux is None else linux}
    reasons = {s: v for s, v in given.items() if isinstance(v, str)}
    needs = {s: () if s in reasons else tuple(v) for s, v in given.items()}
    return Feature(id, title, needs["web"], needs["ios"], needs["mac"], needs["linux"], reasons)


def ident(*names: str) -> str:
    """An accessibility identifier, any of these."""
    return r'accessibilityIdentifier\("(?:' + "|".join(re.escape(n) for n in names) + r')"\)'


PAGE_IS_THE_MAC = "the page is served by the daemon on the Mac: it is the side that shows the code"
NO_DAEMON_NO_PAGE = "the page exists only while the daemon runs, so there is nothing to start, find or demo from it"
MAC_SHELL = "a Mac shell feature: AppKit only (docs/design/macos-app.md)"
DRIVE_IS_THE_PHONES = "drive mode is for a phone in a car: it starts there or by voice, and the Mac only shows it and stops it"
PHONE_ONLY_HARDWARE = "needs the phone's own hardware or system service"
LINUX_POWER = ("holding off sleep for a call, and the idle and power checks, are macOS only (pointe/mac.py: caffeinate, "
               "ioreg, pmset); on a Linux hub they are off (docs/linux.md, Limits on Linux)")
OWN_AGENTS = "this computer runs Pointe, which connects the agent itself (agents.add)"
IPHONE_SYSTEM = "an iPhone system surface (Controls, Live Activities, Home Screen widgets: WidgetKit and App Intents on iOS 18)"

GROUPS: list[tuple[str, list[Feature]]] = [
    ("The call", [
        F("call.connect", "Connect, Try again, Cancel and Hang up, with the reason a call did not start",
          web=['id="connectbtn"', 'id="hangup"', "CONNECT_COPY"], swift=[ident("connectButton"), r"ConnectCopy\.|MacCopy\.tryAgain"]),
        F("call.add-voice", "With no model key, Add a voice in place of Connect: the key window on the Mac, looked for again in front",
          web=[r"addVoice: 'Add a voice'", r"postSafe\('/voice/key', \{vendor\}\)", r"postSafe\('/voice/recheck'"],
          ios="the key is added on the Mac; the stage says where",
          mac=[r'(?<!public )static let addVoice = "Add a voice"', r"connectLabel\(phase:", r"call\.recheckVoice\(\)"]),
        F("call.redial", "A dropped call is redialled; a refused or idle-ended one is not, and says why",
          web=["e.code === 4409", "idleHangup"], swift=[r"func refusal\(|static func refusal", "idleHangup"]),
        F("call.resume", "A dropped link comes back on the same call: its token in the hello, the copy while it does",
          web=["resume: call.token", "CONNECT_COPY.redialling"], swift=[r"Wire\.hello\(device: link\.device, resume:", r"ConnectCopy\.redialling"]),
        F("call.state", "The state line: listening, speaking, muted, holding, reconnecting",
          web=['id="state"', "'Reconnecting…'|reconnecting"], swift=[ident("statusLine", "state"), r"TurnsCopy\.holding"]),
        F("call.mute", "Mute and unmute the microphone",
          web=['id="mic"', "Unmute|toggleMute|setMuted"], swift=[r"func toggleMute\("]),
        F("ios.airpods", "An AirPods press talks or mutes",
          ios=[r"MPRemoteCommandCenter"], mac=[r"setInputMuteStateChangeHandler", r"MacRemoteCommands\("],
          web="a browser tab gets no AirPods mute gesture; the page has a headset's play/pause only while it has the focus"),
        F("call.transcript", "The conversation, newest line followed",
          web=['id="list"'], swift=[ident("conversation")]),
        F("call.new-pill", "A New pill when lines arrive while you read further up",
          web=['id="newpill"'], swift=[r"pillShown"]),
        F("call.hearing", "Your words as you speak them",
          web=['id="caption-text"'], swift=[r"struct (?:LiveBubble|HearingBubble)\b"]),
        F("call.type", "Type instead of talking",
          web=['id="typed"', "/voice/say"], swift=[ident("typeField"), r'"voice/say"']),
        F("call.newline", "A new line in a typed message: Enter sends; Shift+Enter, Option+Enter, or New line on the iPhone",
          web=[r"ev\.shiftKey \|\| ev\.altKey", r"ev\.isComposing"], ios=[ident("composerNewLine")],
          mac=[r"Composer\.returnKey\(shift:"]),
        F("call.type-sending", "A typed line shows at once, Sending then Sent; one the Mac did not take can be sent again",
          web=["TYPED_COPY", "outgoing.set"], swift=[r"struct OutgoingBubble\b", r'"client_id"']),
        F("call.correct", "Fix what was heard in a line of yours",
          web=["/voice/correct"], swift=[ident("fixField"), r'"voice/correct"']),
        F("call.polish", "Clean up my words",
          web=[r"toggle\('qs-polish'", r"key === 'polish'"], swift=[r'"Clean up my words"', r'"voice/polish"']),
        F("call.problem", "The daemon's last problem (a refused key, a vendor down) on screen",
          web=['id="problem"'], swift=[r"shownProblem|store\.notice|\.notice\b"]),
        F("call.rtl", "Hebrew lines read right to left",
          web=['dir="auto"'], swift=[r"enum TextDirection\b"]),
        F("call.reply-links", "A web address in a reply is a link to tap, shown short",
          web=[r"function linked\(", r"rel = 'noopener noreferrer'"], swift=[r"static func attributed\(", r"Links\.text\(turn\.text\)"]),
        F("call.context", "How full the voice model's context is",
          web=['id="ctx"'], swift=[ident("contextTokens")]),
        F("call.recent", "Recent requests and where each went",
          web=['id="recent"'], swift=[r"recentAndContext|struct RecentRequests\b"]),
        F("call.keep-awake", "A line while the Mac keeps itself awake for a call from another device",
          swift=[ident("keepAwake")], web="the rule runs only for a call from another device; on the Mac there is nothing to say",
          mac="the rule runs only for a call from another device; on the Mac there is nothing to say",
          linux=LINUX_POWER),
    ]),
    ("Push to talk and turn taking", [
        F("talk.mode", "Microphone: Always on or Push to talk",
          web=['id="pref-mic"'], swift=[ident("microphoneSetting", "settings.microphone")]),
        F("talk.switch", "The microphone at hand: the switch over the mic, or on the Mac a chip in the quick row",
          web=['id="micmode-ptt"'], swift=[ident("micMode", "micModeSwitch", "micmode")],
          mac=[r"QuickRow\(session:", r"session\.setQuick\(\.microphone\(", ident("talkMode")]),
        F("talk.style", "Talk button: Hold to talk or Tap to talk",
          web=['id="pref-style"'], swift=[ident("talkStyleSetting", "settings.talkStyle")]),
        F("talk.ring", "The mic is the talk button: hold it, or tap it",
          web=['id="talk"|id="mic"', "pttHold"], swift=[r"talkPress\(|talkDown\("]),
        F("talk.draft", "A draft of what a press has heard so far",
          web=['id="caption-draft"'], swift=[r"TalkDraft\.line"]),
        F("talk.closed-why", "Why the Mac closed a press by itself (held too long, no audio)",
          web=["closed_why|closedWhy"], swift=[r"closedLine\("]),
        F("talk.key", "Talk without touching the screen: a key, a system-wide shortcut, or the Action button",
          web=['id="pref-key"', 'id="pref-talk"'], ios=[r"struct TalkIntent\b"], mac=[r"RegisterEventHotKey", r'"settings\.shortcut"']),
        F("skip.key", "Skip from any app: a system-wide shortcut, set in Settings",
          web="A page hears keys only while its tab has the focus: it has the button, and no key from another app.",
          ios="An iPhone has no system-wide key: it has the button.",
          mac=[r"HotKey\(id: 2\)", r'"settings\.skipShortcut"', r"skipHint"]),
        F("talk.patience", "Wait before answering: Quick, Normal or Patient",
          web=['id="pref-patience"'], swift=[ident("patienceSetting", "settings.patience")]),
        F("talk.hold", "Hold mode (\"don't interrupt me\"): quiet until you release it",
          web=["holding: 'Holding'"], swift=[r"TurnsCopy\.holdingHow|TurnsCopy\.holding\b"]),
    ]),
    ("Quick settings", [
        F("quick.length", "Reply length: Brief, Concise, Detailed or Thorough, a tap away, with a line on what each does",
          web=[r"chip\('qs-length'", r"QUICK_COPY\[level \+ 'Hint'\]", "'replies.length'"],
          swift=[ident("quickLength"), r"QuickRule\.level\(", r"\.length\("]),
        F("quick.speed", "Speaking speed, 0.8× to 1.5×, this device's own, on every voice: Pointe makes it itself, with the pitch kept",
          web=[r"chip\('qs-speed'", r"\.page\b", "speed_shown", r"\[1\.5, 'fastest'\]"],
          swift=[ident("quickSpeed"), r"QuickRule\.surface", r"speedShown", r"Speed\(value: 1\.5"]),
        F("quick.toggles", "Clean up my words and Whisper as switches in the row, their state never colour alone",
          web=[r"toggle\('qs-polish'", r"toggle\('qs-whisper'", "'aria-checked'"],
          swift=[r'"quickPolish"', r'"quickWhisper"']),
        F("quick.glow", "A change by voice glows on its chip",
          web=[r"classList\.add\('glow'\)"], swift=[r"QuickRule\.glow\("],
          ios="the iPhone's quick settings are in a sheet, closed while you talk; the dot on its button and the sheet show the new value"),
        F("quick.narrow", "On a narrow screen the row keeps its values: the page moves it to More, the Mac drops the words",
          web=[r"row\.parentElement !== \$\('more-list'\)", r"\.qhead"], mac=[r"ViewThatFits\(in: \.horizontal\)", r"strip\(\.tight\)", r"fit != \.full"],
          ios="the iPhone shows quick settings in a sheet of its own, the width of the screen"),
        F("quick.button", "A Quick button in the iPhone's header, with a dot while a quick setting is off its default",
          ios=[ident("quickButton"), r"QuickRule\.offDefault\("], mac="the Mac shows the chips themselves in its title strip",
          web="the page shows the chips themselves in its top bar"),
        F("quick.keys", "The Voice menu: ⌘1 to ⌘4 reply length, ⌥⌘1 to ⌥⌘8 speed, ⇧⌘K clean up my words",
          mac=[r"CommandMenu\(MacMenu\.voice\)", r'keyboardShortcut\("k", modifiers: \[\.command, \.shift\]\)'],
          ios="an iPhone has no menu bar; a hardware keyboard is rare on it",
          web="a browser keeps ⌘1 to ⌘9 for its own tabs"),
    ]),
    ("Sessions and machines", [
        F("sessions.list", "Sessions, grouped by machine, with each one's agent and state",
          web=['id="side"', "harnessMark"], swift=[r"struct (?:SessionsSheet|SessionSidebar)\b", r"struct MachineView\b"]),
        F("sessions.switch", "Focus on a session",
          web=["/voice/switch"], swift=[r'"voice/switch"']),
        F("sessions.mode", "All sessions or One session mode",
          web=['id="m-orchestrator"', "/voice/mode"], swift=[r'"voice/mode"', r"SessionsCopy\.|setMode\("]),
        F("sessions.held", "Session mode holds the other sessions' news: a quiet count, the list, Tell me",
          web=['id="heldnews"', "/voice/held"], swift=[ident("heldBadge"), ident("heldTell"), r'"voice/held"']),
        F("sessions.rename", "Rename a session",
          web=["/voice/rename"], swift=[r'"voice/rename"']),
        F("sessions.disconnect", "Disconnect a session from the voice",
          web=["/voice/disconnect"], swift=[r'"voice/disconnect"']),
        F("sessions.filter", "Show only one machine's sessions",
          web=['id="mchips"'], swift=[r"struct MachineFilter\b"]),
        F("sessions.new", "Start a new session: agent, folder, machine, name, first prompt",
          web=['id="newsheet"', "/voice/new-session"], swift=[r"struct NewSessionSheet\b", r'"voice/new-session"']),
        F("sessions.new.readback", "The read-back card of a session asked for by voice: Start or Cancel",
          web=['id="startask"'], swift=[r"struct StartCard\b|\"startCard\""]),
        F("sessions.add", "Add sessions already open, or reopen one from this week: search, by machine and agent",
          web=['id="addsheet"', "/voice/add-sessions"], swift=[r"struct AddSessionsSheet\b", r'"voice/add-sessions"']),
        F("sessions.add.readback", "The read-back card of sessions asked for by voice: Join, Reopen or Cancel",
          web=['id="attachask"'], swift=[r"struct AttachCard\b"]),
        F("sessions.new.folders", "Which folders a new session may start in",
          web=['id="pref-folders"'], mac=[ident("settings.folders.add")],
          ios="the daemon takes this setting at the Mac only (daemon.py: voice/prefs refuses sessions.folders off the Mac)"),
        F("sessions.new.permissions", "Permissions for new sessions: Skip permission prompts (default) or Ask before actions",
          web=['id="pref-permissions"', "'sessions.permissions'"],
          swift=[ident("newSessionPermissionsSetting"), r'"sessions\.permissions"']),
        F("sessions.auto_join.setting", "Join every Claude Code session: Settings → New sessions, on by default, so each session joins as it starts and stays itself after a resume, /clear or compaction",
          web=['id="pref-auto-join"', "'sessions.auto_join'", "AUTO_JOIN_COPY.hint"],
          swift=[ident("autoJoinSetting"), r'"sessions\.auto_join"', r"AutoJoinCopy\.hint"]),
        F("sessions.new.notice", "The risk line under a start, the first time a session skips permission prompts",
          web=[r"x\.notice"], swift=[r"public let notice: String\?", r"failed \? detail : notice"]),
        F("sessions.manage", "The Sessions manager: every session by machine with its agent, state and marks, and its menu",
          web=['id="mgrsheet"', r"function openSessionsManager\(", r"function mgrMenu\("],
          swift=[r"struct ManagerRowView\b", r'"voice/sessions"']),
        F("sessions.last_active", "When each session last moved: now, 4 min ago, yesterday 18:20",
          web=[r"'mwhen', relTime\(x\.last_active_at\)", r"function relTime\("], swift=[r"SessionsManagerCopy\.ago\("]),
        F("sessions.select", "Select several sessions: Focus on them, a side chat between two, Disconnect them",
          web=['id="mgr-selbar"', 'id="mgr-focus"'], swift=[ident("selectBar"), ident("selectFocus")]),
        F("sessions.focus_set", "Some sessions: two to six sessions in focus, set, added to and dropped from",
          web=[r"mgrPost\('/voice/focus'", 'id="m-some"'], swift=[r'"voice/focus"']),
        F("sessions.quiet", "Keep a session quiet, or stop, from its menu",
          web=["/voice/quiet"], swift=[r'"voice/quiet"']),
        F("sessions.history", "A session's history from its menu, without changing the focus, with Back",
          web=["viewing-back", r"function viewHistory\("], swift=[ident("historyViewing"), ident("historyBack")]),
        F("sessions.forget", "Left the voice: Reopen, or Forget the name and notes Pointe kept (two clicks)",
          web=["/voice/forget", "SESSIONS_COPY.leftVoice"], swift=[r'"voice/forget"']),
        F("sessions.watch_mark", "Watching beside a session in the manager",
          web=["const mgrWatching = "], mac=[r"SessionsManagerCopy\.watching"],
          ios="the list of watches never crosses the phone's connection (pointe/api/handoffs.py): the iPhone says how many, never which"),
        F("sessions.tell", "Tell me when done, or Stop watching, from a session's menu",
          web=["SESSIONS_COPY.tell"], mac=[r'"voice/handoffs/tell"'],
          ios="the list of watches never crosses the phone's connection (pointe/api/handoffs.py): the iPhone says how many, never which"),
        F("sidechat.panel", "A side chat's panel: who, about what, the count and time left, each message, whose turn; a strip when hidden; Pointe's summary when it ends",
          web=['id = \'sidechat\'', r"function scPanel\(", r"function scStrip\("], swift=[r"struct SideChatPanel\b", r'"voice/side-chat"']),
        F("sidechat.start", "Start a side chat between two sessions: the topic, the read-back, Start or No",
          web=[r"function sideChatAsk\(", r"sidechat:\$\{p\.id\}:\$\{action\}"], swift=[r"SideChatCopy\.start\b"]),
        F("sidechat.stop", "Stop, Pause or Continue a side chat",
          web=[r"scButton\(SIDECHAT_COPY\.stop, \(\) => scAct\('stop'\)", r"scAct\('pause'\)"], swift=[ident("sideChatStop"), r"SideChatCopy\.stop\b"]),
        F("sidechat.steer", "Tell them: the user's own words into a side chat",
          web=[r"scAct\('steer'"], swift=[r"func steer\(id:", r"SideChatCopy\.tell\b"]),
        F("history.filtered", "In One session and Some sessions the conversation is the focus's history: its turns, its own words, older pages",
          web=[r"function talkView\(", "/voice/history"], swift=[r"func historyRequest\(", r"struct HistoryBubble\b"]),
        F("machines.list", "Machines on this voice: online, sessions, round trip, key fingerprint",
          web=['id="machines"', 'id="mach-list"'], swift=[r"struct MachinesSheet\b"]),
        F("machines.invite", "Invite a machine with a one-time code, cancel it, revoke a machine",
          web=['id="mach-invitebtn"', "hub/revoke|mach-cancel"], swift=[ident("inviteMachine"), r'"voice/hub/revoke"']),
        F("machines.add", "Add a machine somebody invited you to, from its owner's line: paste it (the iPhone also scans it)",
          web=['id="mach-add"', "/voice/machines/add"], swift=[r"struct AddMachineSheet\b", r'"voice/machines/add"']),
        F("machines.disclosure", "Once after a machine is added: which services your voice sends its transcripts to, until OK",
          web=['id="mach-disclosure"', r"PEOPLE_COPY\.disclosure\("],
          swift=[r"struct DisclosureCard\b", r"PeopleCopy\.disclosure\(", ident("disclosureOK")]),
        F("agents.list", "Agents built on agent frameworks on this voice: kind, address, whether each answers",
          web=['id="agents-list"', r"fetch\('/voice/agents'\)"], swift=[r"struct AgentsSheet\b", r'"voice/agents"', ident("agentsItem")]),
        F("agents.add", "Connect an agent: OpenClaw, Hermes, any A2A or OpenAI-compatible agent; its credential goes to the Keychain",
          web=['id="agent-add"', r"function addAgent\("], swift=[r"struct AddAgentSheet\b", ident("agentConnect")]),
        F("agents.remove", "Remove an agent and its saved credential, after a confirm",
          web=[r"function removeAgent\(", r"'/voice/agents/' \+ encodeURIComponent"],
          swift=[ident("agentRemoveConfirm"), r"func removeAgent\("]),
        F("agents.disclosure", "Once after an agent is added: which services hear what it says, until OK",
          web=['id="agent-disclosure"', "/voice/agents/seen"], swift=[ident("agentDisclosureOK"), r'"voice/agents/seen"']),
        F("agents.setting", "Settings, Agents: agents on or off, saved on the Mac; says so when POINTE_AGENTS decides instead",
          web=['id="agents-on"', r"'agents\.on'", 'id="agents-forced"'],
          swift=[ident("agentsSetting"), r'"agents\.on"', r"AgentsCopy\.forced\("]),
        F("agents.connect", "Connect an agent, offered while none is connected: the page's first screen, the apps' Settings",
          web=['id="connect-agent"', r"AGENTS_FIRST"], swift=[ident("agentsItem"), r"AgentsCopy\.add\b"]),
        F("labs.settings", "Settings, Labs: meeting mode, people on this machine and challenge, each switched on your computer; off, its way in is hidden",
          web=['id="g-labs"', r"function setLab\(", r"function labsFollow\("],
          swift=[r"LabsCopy\.meeting\b", r"LabsCopy\.people\b", r"LabsCopy\.challenge\b", r'"labs\.\\\(name\)"', r"LabsRule\.meeting\("]),
        # A direct conversation with an agent (docs/features/direct-conversation.md). Entering and the local commands are
        # voice; these are what each screen shows and offers.
        F("direct.screen", "A direct conversation with an agent: her name as the header and what she is doing (speaking, working with the time and the tool, listening)",
          web=[r"box\.id = 'direct'", r"function directFollow\(", r"directElapsed\(d\.working_for\)"],
          swift=[r"struct DirectScreen\b", ident("directName"), ident("directState"), r"DirectCopy\.subtitle\("]),
        F("direct.words", "Her reply as she wrote it, sentence by sentence, with the one being said marked and the ones not heard dimmed",
          web=[r"span\.dataset\.state = s\.state", r"DIRECT_COPY\.now"], swift=[r"static func marked\(", r"DirectCopy\.now", ident("directSaid.\\(reply.id)")]),
        F("direct.on-screen", "The part of a reply that is on screen, not read aloud; a reply whose stop was not confirmed is shown, never read",
          web=[r"DIRECT_COPY\.screen", r"DIRECT_COPY\.silenced"], swift=[r"DirectCopy\.screen", r"DirectCopy\.silenced"]),
        F("direct.stop", "Stop: her voice if she is speaking, her work if she is working",
          web=[r"\['continue', 'again', 'stop', 'back'\]", "/voice/direct"], swift=[ident("directStop"), r'"voice/direct"']),
        F("direct.again", "Again: her last reply once more, with no new turn",
          web=[r"\['continue', 'again', 'stop', 'back'\]"], swift=[ident("directAgain")]),
        F("direct.continue", "Continue a reply that was cut, from the first sentence not heard",
          web=[r"'direct-continue', !d\.can_continue"], swift=[ident("directContinue"), r"DirectRule\.showsContinue\("]),
        F("direct.back", "Back: leave the conversation for all sessions",
          web=[r"\['continue', 'again', 'stop', 'back'\]"], swift=[ident("directBack")]),
        F("direct.back-key", "Back to Pointe from the keyboard: ⌘[",
          mac=[r'keyboardShortcut\("\[", modifiers: \.command\)'],
          ios="an iPhone has no menu bar; a hardware keyboard is rare on it",
          web="a browser keeps the key ⌘[ for its own Back, so the page has the button only"),
        F("direct.caught", "A word Pointe caught as a command, with Send to <agent> instead",
          web=[r"send\.id = 'direct-send'", r"DIRECT_COPY\.caught\("], swift=[ident("directSend"), r"DirectCopy\.caught\("]),
        F("direct.mine", "Your own words to the agent, as you said them, above the reply they got",
          swift=[ident("directMine"), r"DirectRule\.items\("],
          web="the page shows the conversation above the call, whose own transcript under it already lists your words"),
        F("direct.held", "In a conversation the other sessions' updates wait in one quiet strip, with Tell me",
          web=['id="heldnews"', "/voice/held"], swift=[ident("directHeld"), ident("directHeldTell")]),
        F("direct.approval", "In a conversation a request is Pointe's to ask: Pointe asks, No, Yes once, and the words for a yes for this session where the Mac allows one",
          web=[r"window\.DIRECT_ASKS = DIRECT_COPY", r"asks\.yesOnce", r"x\.scope_allowed"],
          swift=[ident("requestAsks"), ident("requestScoped"), r"DirectCopy\.yesOnce"]),
        F("direct.mic-notice", "An open microphone with no voice lock, in a conversation: said once, with Hold to talk and Only when I say Pointe",
          web=[r"mic\.id = 'direct-mic'", r"DIRECT_MIC_KEY"], swift=[ident("directMic"), r"micNoticeKey"]),
        F("direct.rtl", "A Hebrew reply reads from the right, each line of the screen part in its own direction",
          web=[r"p\.dir = 'auto'"], swift=[r"\.readingDirection\(of: whole\)", r"\.readingDirection\(of: String\(line\)\)"]),
        F("direct.tap", "A tap on an agent opens the conversation with it: its row, and Talk in Settings, Agents",
          web=["/voice/switch"], swift=[ident("agentTalk.\\(a.name)"), r"is_agent"]),
        F("direct.reply-talk", "From an agent's replies (a tap on \"<agent> replied\") into the conversation; on a call the tap opens it at once",
          swift=[ident("agentReplyTalk"), r"DirectOpener\.shared\.want\(reply, \.notification\)"],
          web="the page is the call: its reply sheet opens over the conversation, with nothing to enter from"),
        F("direct.link", "pointe://talk/<agent> asks \"Talk to <agent>?\" and enters on a tap; a link never enters or dials by itself",
          ios=[r"DirectLink\.agent\(url\)", r"struct DirectAskSheet\b", ident("directAskTalk")],
          mac="the Mac app registers no URL scheme, so that nothing outside it can open it with data (PointeMacTests); its way in is the menu bar",
          web="a page has no app link; its address is the daemon's"),
        F("direct.intent", "Talk to <agent> from Siri, Shortcuts and the Action button",
          ios=[r"struct TalkToAgentIntent\b", r"AppShortcut\(intent: TalkToAgentIntent\(\)"], mac=IPHONE_SYSTEM, web=IPHONE_SYSTEM),
        F("direct.menu", "Talk to <agent> from the menu bar item and the Call menu",
          mac=[r"MacMenu\.talkTo\(name\)", r"Menu\(MacMenu\.talkTo\)", r"func talk\(to agent: String\)"],
          ios=MAC_SHELL, web=MAC_SHELL),
        F("direct.live-activity", "The Lock Screen and the Dynamic Island in a conversation: With <agent>, Stop, the talk button, Back",
          ios=[r"case \.with:", r"StopAgentIntent\(\)", r"LeaveAgentIntent\(\)", r"TalkActivityState\.with\("], mac=IPHONE_SYSTEM, web=IPHONE_SYSTEM),
        F("profile.editor", "An agent's conversation profile: name, refer, voice, speed, language, length, style, call me, long replies, code, pipe, the stricter choices",
          web=[r"function profBuild\(", r"/voice/agents/\$\{encodeURIComponent\(name\)\}/profile"],
          swift=[r"struct AgentProfileSheet\b", r'"voice/agents/\\\(escaped\)/profile"', ident("agentProfile.\\(field)")]),
        F("profile.brief", "The exact brief the agent receives, how its framework gets it, and how often it followed it",
          web=['id = \'prof-brief\'', r"prof-how", r"prof-adherence"],
          swift=[ident("agentProfileBrief"), ident("agentProfileHow"), ident("agentProfileAdherence")]),
        F("profile.copy", "Copy for AGENTS.md: the brief as text to paste into the agent's own instructions",
          web=[r"copy\.id = 'prof-copy'"], swift=[ident("agentProfileCopy"), r"Clipboard\.copy\(view\.agents_md\)"]),
        F("profile.refusal", "A change the Mac does not take is said in the Mac's own words; a choice goes back, typed words stay",
          web=[r"err\.textContent = r \? await refusal\(r\) : DIRECT_COPY\.notSaved"], swift=[ident("agentProfileRefusal"), r"static let notSaved = "]),
        F("profile.open", "The profile opens from the agent's row in Settings, Agents, and from the conversation",
          web=[r"function agentProfileButton\(", r"profile\.id = 'direct-profile'"], swift=[ident("agentProfile.\\(a.name)"), r'DirectCopy\.profile, "directProfile"']),
        F("voice.lines", "What a voice-only control did stays on screen: keep quiet, send it anyway, a busy session, a relay's read-back",
          web=['id="voicelines"', r"function showVoiceLines\("], swift=[r"struct VoiceLinesStrip\b", ident("voiceLine.\\(line.kind)"), r"voice_lines"]),
        F("machines.owner", "Whose a machine and a session is, shown only where it is not yours",
          web=[r"PEOPLE_COPY\.whose\(x\.owner\)", r"PEOPLE_COPY\.whose\(m\.owner\)"],
          swift=[r"func ownerTag\(_ s: API\.Session\)", r"func ownerTag\(machine name: String\)", r"machines\.ownerTag\("]),
        F("sessions.mine", "Mine: show only your own sessions, while somebody else's are in your voice",
          web=[r"PEOPLE_COPY\.mine\b", r"mv\.others \? \[MINE\]"],
          swift=[r"MachineView\.mineFilter, PeopleCopy\.mine"]),
        F("people.invite", "Invite a person to this machine: a name, talk or watch only, a one-time line and its code; cancel it",
          web=['id="people-invitebtn"', 'id="people-qr"', "/voice/people/invite"],
          swift=[r"struct PeopleSheet\b", ident("personInviteQR"), r'"voice/people/invite"']),
        F("people.grant", "Change what a person may do: talk to the sessions, or watch only",
          web=["/voice/people/grant"], swift=[r'"voice/people/grant"', r"Text\(PeopleCopy\.watch\)\.tag"]),
        F("people.remove", "Remove a person from this machine, after a confirm",
          web=["/voice/people/remove", r"PEOPLE_COPY\.removeAsk\(p\.name\)"],
          swift=[r'"voice/people/remove"', r"PeopleCopy\.removeAsk"]),
        F("sessions.private", "Private: keep a session of this machine to yourself, or share it with people again",
          web=['id="row-private"', "/voice/share"], swift=[r'"voice/share"', r"PeopleCopy\.makePrivate : PeopleCopy\.makeShared"]),
        F("people.settings", "What people can do on this machine: approve requests, start sessions, how their sessions start",
          web=['id="people-can"', "/voice/people/settings"], swift=[r'"voice/people/settings"', r"PeopleCopy\.canDo\b"]),
        F("sessions.new.there", "Start a session on a machine somebody invited you to: its folders, whose it is, how it starts sessions",
          web=[r"/voice/new-session' \+ \(picked\.here", r"PEOPLE_COPY\.startsThere\("],
          swift=[r'URLQueryItem\(name: "machine"', r"PeopleCopy\.owned\(target\.owner"]),
    ]),
    ("Approvals and alerts", [
        F("approve.card", "A permission request as a card with the exact request, Deny and Approve",
          web=['id="attention"', "/voice/approve"], swift=[r"struct (?:RequestCard|ApprovalCard)\b", r'"voice/approve"']),
        F("approve.asked", "A request somebody else is asked first for: who and how long, Approve only once it is yours, and "
          "who answered", web=[r"PEOPLE_COPY\.askedFirst\(", r"x\.can_answer === false", r"PEOPLE_COPY\.resolved\("],
          swift=[r"PeopleCopy\.askedFirst\(", r"can_answer", r"PeopleCopy\.resolved\("]),
        F("approve.voice", "Any request can be approved by a spoken yes: read out short or word for word; the card says "
          "which (a secret is never said: tap)", web=["voice_can_approve"], swift=[r"voice_can_approve"]),
        F("approve.owner", "Approve asks that it is you: Face ID on the phone, Touch ID or the password on the Mac",
          swift=[r"deviceOwnerAuthentication"],
          web="a browser page cannot ask for Touch ID without WebAuthn enrolment; the page is on the unlocked Mac beside the terminal"),
        F("approve.more", "How many more requests wait",
          web=["more waiting"], swift=[r"more waiting|MacCopy\.moreWaiting"]),
        F("approve.offline", "A request whose machine went offline says it is back in its terminal",
          web=["offline"], swift=[ident("requestOffline") + r"|MacCopy\.offlineCard"]),
        F("alerts.notify", "A notification when a session needs you and you are not looking",
          web=["new Notification\\(", 'id="pref-desktop"'], swift=[r"UNUserNotificationCenter", r"struct AlertsSheet\b|" + ident("settings.alerts")]),
        F("alerts.approve", "Approve from notifications, as a setting",
          web=['id="pref-watch"'], swift=[r"watchApprove"]),
        F("alerts.actions", "Deny and Approve on the notification itself",
          swift=[r"UNNotificationAction\("], web="a web notification has no authenticated action; the click opens the page"),
        F("alerts.agent-reply", "An agent replied with no call up: one notification, and a tap opens its replies",
          web=[r"openAgentReply\(a\.session\)", 'id="replysheet"'], swift=[r"AlertOpen\.agentReply\(", r"struct AgentReplySheet\b"]),
        F("alerts.sinks", "ntfy, Telegram and webhook messages while you are away from the computer",
          web=['id="sinks"', r"data-remove="],
          swift="set on the computer's page: the messages arrive in ntfy, Telegram or the webhook, with the app closed"),
        F("alerts.background", "Alerts keep arriving while the app is in the background",
          ios=[r"BGAppRefreshTask|backgroundTask\(\.appRefresh"], mac=[r"MenuBarExtra"],
          web="a background tab keeps its timer; there is nothing to schedule"),
    ]),
    ("Brain dump and challenge", [
        F("dump.panel", "Brain dump: think aloud, the thoughts listed, Done or Discard",
          web=['id="dump"', "/voice/dump"], swift=[r"struct BrainDumpPanel\b", r'"voice/dump"']),
        F("dump.review", "Review the structured prompt: edit, pick who gets it, send",
          web=['id="dumpsheet"', 'id="dump-send"', 'id="dump-to"'], swift=[ident("dump.send"), ident("dump.text"), r"DumpTarget"]),
        F("dump.more", "Add more, or have it read back, before sending",
          web=['id="dump-more"', 'id="dump-read"'], swift=[r"BrainDumpCopy\.addMore", r"BrainDumpCopy\.readBack"]),
        F("dump.challenge", "Challenge the plan from the review",
          web=['id="dump-challenge"'], swift=[r"ChallengeCopy\.fromDump"]),
        F("challenge.panel", "Challenge (devil's advocate): the items, the plan, End",
          web=['id="challenge"', "/voice/challenge"], swift=[r"struct ChallengePanel\b", r'"voice/challenge"']),
    ]),
    ("Meetings", [
        F("meeting.start", "Start a meeting: mode, context, sessions that may be asked, consent",
          web=['id="meetsheet"', 'id="meetconsent"', 'id="meetbrief"'], swift=[r"struct MeetingStartSheet\b", ident("meetingConsent"), ident("meetingBrief")]),
        F("meeting.mode", "Listening or Participating, switched during the meeting",
          web=['id="mm-listening"', 'id="mm-participating"'], swift=[r"meetingMode-"]),
        F("meeting.notes", "The notes feed, filtered by kind, and the transcript",
          web=['id="notelist"', "/voice/meeting/transcript"], swift=[r"struct NotesFeed\b", r'"voice/meeting/transcript"']),
        F("meeting.hand", "A raised hand: let it speak, later, or type it",
          web=['id="hand"', 'id="handspeak"'], swift=[r"struct HandCard\b", ident("handSpeak")]),
        F("meeting.speakers", "Name the speakers; \"that was me\"",
          web=['id="speakers"', "renameSpeaker"], swift=[r"struct SpeakersSheet\b"]),
        F("meeting.ask", "Ask or add context during the meeting, and look a note up",
          web=['id="meetsay"'], swift=[r"struct MeetingBar\b", ident("lookUp")]),
        F("meeting.end", "End: the summary, export notes (with the transcript), send the action items, discard",
          web=['id="endsheet"', "exportMeeting", 'id="endsend"', 'id="enddiscard"'],
          swift=[r"struct MeetingEndSheet\b", ident("exportTranscript"), ident("meetingSend"), ident("meetingDiscard")]),
        F("meeting.settings", "Meeting settings: default mode, lookups, consent, notes language",
          web=['id="g-meetings"', 'id="pref-lang"', 'id="pref-lookups"'], swift=[r"struct MeetingSettingsSheet\b"]),
    ]),
    ("Briefings, whisper, drive", [
        F("briefing.sheet", "Briefing: what happened since, play, stop, length",
          web=['id="briefsheet"', 'id="brf-go"'], swift=[r"struct BriefingSheet\b"]),
        F("briefing.ready", "A ready briefing offers itself; playing, it has its own bar",
          web=['id="briefalert"'], swift=[r"struct BriefingReadyCard\b", r"struct BriefingNowBar\b"]),
        F("briefing.schedule", "A scheduled briefing: days, time, length, skip when empty",
          web=['id="brf-sched"', 'id="brf-days"'], swift=[r"struct BriefingSettingsSheet\b"]),
        F("night.start", "Night shift: tasks for the sessions, the hours and the message budget, Start",
          web=['id="nightsheet"', 'id="night-start"', "/voice/night-shift"], swift=[r"struct NightShiftSheet\b", r'"voice/night-shift"']),
        F("night.readback", "The read-back card of a night shift asked for by voice: Start or Cancel",
          web=['id="shiftask"'], swift=[r"struct ShiftCard\b|\"shiftCard\""]),
        F("night.status", "A running night shift: tasks done, the blocked count, Stop",
          web=['id="nightstrip"', "stopShift"], swift=[r"struct NightShiftStrip\b", ident("nightShiftStop")]),
        F("night.ledger", "The night's ledger: decisions, questions, done, blocked with the exact request, in flight",
          web=['id="night-ledger"', "NIGHT_ORDER"], swift=[r"struct NightShiftLedger\b"]),
        F("night.notify", "Alerts about a night shift's blockers: off unless asked for",
          web=['id="night-notify"'], swift=[r"NightShiftCopy\.notify"]),
        F("whisper", "Whisper: short quiet replies, with the notes it held back",
          web=['id="whisperbtn"', 'id="whispercard"'], swift=[r"struct WhisperCard\b", ident("whisperItem")]),
        F("mute", "Mute Pointe: one button beside the status line, every reply as text, each device's own choice",
          web=['id="mutebtn"', "/voice/reading'", "pointe.reading", r"muteQuery\(\)"],
          swift=[r"struct MuteButton\b", ident("muteButton"), r'"voice/reading"', r"MuteChoice\.callURL"]),
        F("mute.writing", "Muted, the state line says Writing… where it would say Speaking…",
          web=["'Speaking…'", "'Writing…'", "muteWriting"], swift=[r"MuteCopy\.speaking", r"MuteCopy\.writing", r"MuteChoice\.writing"]),
        F("mute.cut", "Muting mid-reply stops what the device still holds to play",
          web=[r"muteSet[\s\S]{0,400}postMessage\('flush'\)"], swift=[r"func hush\(", r"call\.hush\(\)"]),
        F("thinking", "The status line says Thinking… from the end of the turn until the reply",
          web=["'Thinking…'", r"phaseIs\(s, 'thinking'\)", r"\[data-state=thinking\]"],
          swift=[r"ThinkingCopy\.thinking", r"ThinkingRule\.phase\(", r"case \.thinking: \.shrink"]),
        F("thinking.working", "The status line names the session that has the request: \"billing is working…\"",
          web=["is working…`", r"phaseIs\(s, 'working'\)", r"\[data-state=working\]"],
          swift=[r"ThinkingCopy\.working\(", r'waiting\?\.name == "working"']),
        F("thinking.link", "The call's own link says the turn was taken: Thinking… without waiting for a status",
          web=[r"m\.type === 'phase'", r"function phaseRemote\("], swift=[r"ThinkingRule\.message\(", r"toldPhase = "]),
        F("thinking.motion", "The state's dot tells thinking, speaking and working apart by motion, and Reduce Motion stops it",
          web=[r"@keyframes think", r"prefers-reduced-motion: reduce"], swift=[r"struct StateDot\b", r"accessibilityReduceMotion"]),
        F("tones", "Session tones: a setting, off by default, and a session's row names its tone",
          web=['id="pref-tones"', "'reports.tones'", r"function harnessMark[\s\S]{0,700}toneLabel\(x\)"],
          swift=[ident("sessionTonesSetting"), r'"reports\.tones"', r"tone: TonesCopy\.label\(s\)"]),
        F("voices.features", "Voices: what the voice in use can do; what it cannot is greyed, with one line of reason and the vendor key that does it best",
          web=['id="voices-features"', r"f\.state === 'greyed'", r"f\.suggest\.line"],
          swift=[ident("voicesItem"), r'accessibilityIdentifier\("voiceFeature\.', r"suggest\.line"]),
        F("voices.choose", "Voices: Pointe's voice for each language and a voice for each agent, chosen from a cast, with favourites first",
          web=['id="voices-who"', r"who: 'pointe', language: voicesLang, voice: v\.id", r"favourite: v\.id"],
          swift=[ident("voicesPicker"), r"who\.body\(voice\.id\)", r'"favourite": voice\.id']),
        F("voices.hebrew", "Voices: Pointe's Hebrew voice is greyed on a voice with no Hebrew, with the key that brings one",
          web=[r"lang === 'he' && noHebrew", 'id="voices-greyed"'], swift=[r"VoicesRule\.blocked\(", r'accessibilityIdentifier\("voicesGreyed\.']),
        F("voices.alike", "Voices: two who sound alike in one call are named, with Pick for me; nothing is blocked",
          web=['id="voices-alike"', r"pick_for:"], swift=[ident("voicesAlike"), r'"pick_for"']),
        F("voices.vendors", "Voices: where voices come from, the vendors compared by Hebrew, first sound and price",
          web=['id="voices-vendors"', r"v\.first_audio_ms"], swift=[r'accessibilityIdentifier\("voiceVendor\.', r"VoicesRule\.vendorLine"]),
        F("voices.previews", "Voices: each voice says the sample line before you choose, made with your own key and kept",
          web=[r"/voice/voices/preview", r"function voicesPlay\("], swift=[r'"voice/voices/preview"', r'accessibilityIdentifier\("voicePlay\.', r"final class VoicePlayer"]),
        F("voices.all", "Voices: All voices, the vendor's own list with your own voices first, and a search",
          web=[r"/voice/voices/all", 'id="voices-search"'], swift=[r'"voice/voices/all"', ident("voicesAll"), ident("voicesSearch")]),
        F("voices.field", "Voices: one picker for every screen that names a voice (the Voices sheet, an agent's profile)",
          web=[r"function voicesRow\("], swift=[r"struct VoicePicker: View", r"struct VoiceField: View", r"struct VoicesActions"]),
        F("voices.vendor", "Voices: speak with another vendor from the next call",
          web=[r"voicesPost\(\{mouth: v\.id\}\)"], mac=[r'\["mouth": v\.id\]', r'accessibilityIdentifier\("voiceVendorUse\.'],
          ios="where voices come from is changed at the Mac itself: the choice is written to the Mac's own configuration"),
        F("mic.addressed", "Only when I say Pointe: the microphone setting between Always on and push to talk, and the state line says how to talk",
          web=['id="micmode-addressed"', '<option value="addressed">', r"addressedLine\(s\)"],
          swift=[r'Text\("Say “Pointe”"\)\.tag\(AddressedCopy\.mode\)', r'Text\("Only when I say Pointe"\)\.tag\(AddressedCopy\.mode\)',
                 r"AddressedCopy\.line\(status\)"]),
        F("approvals.record", "The approvals record: each answer that went through Pointe, when, by voice or tap, the exact request, the voice lock's score",
          web=['id="approvals-list"', r"fetch\('/voice/approvals'\)", r"function approvalLock\("],
          swift=[r"struct ApprovalsSheet\b", r'request\("voice/approvals"\)', r"static func lock\(_ a: API\.Approval\)", ident("approvalsItem")]),
        F("approvals.scoped.setting", "Never approve for the whole session: Settings → Permissions, off by default, so a scoped yes (“yes for this session”) is allowed",
          web=['id="pref-never-session"', "'approvals.never_for_session'", "settingsJump\\('g-permissions'\\)"],
          swift=[ident("neverForSessionSetting"), r'"approvals\.never_for_session"', r"ScopedYesCopy\.section"]),
        F("approvals.scoped.card", "What a scoped yes approves again: a line per request, how often, and Stop",
          web=[r"function scopedLine\(", r"'/voice/scoped-yes/revoke'"],
          swift=[r"struct ScopedYesLine\b", r'"voice/scoped-yes/revoke"', ident("scopedYesStop"), r"ScopedYesLine\(who:"]),
        F("approvals.scoped.record", "The approvals record names an approval a scoped yes gave",
          web=[r"scoped: 'by a scoped yes'"], swift=[r'case "scoped": scoped']),
        F("a11y.motion", "Reduce Motion: no animation runs, no symbol pulses and no scroll glides",
          web=[r"@media \(prefers-reduced-motion: reduce\)", r"const glide = \(\) => matchMedia\('\(prefers-reduced-motion: reduce\)'\)"],
          swift=[r"func withAnimation<Result>", r"func motion<V: Equatable>", r"func pulsing\(", r"Motion\.reduced\(system\)"]),
        F("a11y.state", "A screen reader hears the state line as one element, with the line under it",
          web=['id="statesay" role="status"'], swift=[r'accessibilityLabel\("\\\(title\), \\\(subtitle\)"\)', ident("statusLine")]),
        F("a11y.agent", "A session's agent is its name in plain text, read as \"runs on Codex\"",
          web=[r"'runs on ' \+ h\.name", r"el\('span', 'hmark', h\.name\)"], swift=[r'accessibilityLabel\("runs on \\\(name\)"\)', r"Harness\.name\("]),
        F("thinking.bubble", "The call bubble and the menu bar item show thinking",
          web="The page has no bubble and no menu bar item: its state line is always on screen.",
          ios="The iPhone has no bubble: its state line is the call screen's.",
          mac=[r"BubbleRule\.stateGlyph\(", r"glyph == \.thinking"]),
        F("thinking.cue", "The waiting sound: a setting, on by default",
          web=['id="pref-cue"', "'thinking.cue'"], swift=[ident("waitCueSetting"), r'"thinking\.cue"']),
        F("progress", "Progress updates while a session works: a setting, off by default",
          web=['id="pref-progress"', "'progress.spoken'"], swift=[ident("progressSetting"), r'"progress\.spoken"']),
        F("skip", "Skip what Pointe is saying: one button beside the status line, after the mute button, only while it speaks",
          web=['id="skipbtn"', "/voice/skip'", "skipShows"], swift=[r"struct SkipButton\b", ident("skipButton"), r'"voice/skip"', r"SkipRule\.shows"]),
        F("skip.cut", "Skipping stops what the device still holds to play",
          web=[r"skipNow[\s\S]{0,300}postMessage\('flush'\)"], swift=[r"func skipNow\(\)[\s\S]{0,200}call\.hush\(\)"]),
        F("talk.copy", "The conversation's text can be selected and copied",
          web=[r"#talk li \{ -webkit-user-select: text", r"function selecting\("], swift=[r"CopyCopy\.copy", r"static func copyText\("]),
        F("drive.screen", "Drive mode on screen: the one line, the request, Stop",
          web=['id="drivebar"', 'id="drive-stop"'], swift=[r"struct DriveScreen\b", ident("driveStop")]),
        F("drive.start", "Turn drive mode on from the screen",
          ios=[ident("driveButton")], web=DRIVE_IS_THE_PHONES, mac=DRIVE_IS_THE_PHONES),
        F("drive.suggest", "Offer drive mode when the phone is in a car",
          ios=[r"CMMotionActivityManager", r"struct DriveSuggestion\b"],
          web="no motion sensor and no car audio route on a Mac", mac="no motion sensor and no car audio route on a Mac"),
    ]),
    ("Voice lock, dictionary, conflicts, show", [
        F("lock.level", "Voice lock: which actions only your voice may do",
          web=['id="vl-levels"'], swift=[r"voiceLevel-|" + ident("settings.voiceLock")]),
        F("lock.enrol", "Teach Pointe your voice, per device, and delete a voiceprint",
          web=['id="vl-enrolbtn"', 'id="vl-deleteall"'], swift=[ident("enrolLine"), r"deleteVoiceprint-"]),
        F("lock.invite", "The invite to teach Pointe your voice: after the first hello, and once after a fallback; Skip",
          web=['id="voiceinvite"', "/voice/voice-invite", "'invite-skip'"],
          swift=[r"struct VoiceInviteCard\b", r'"voice/voice-invite"', ident("voiceInviteSkip")]),
        F("lock.ignored", "What the lock ignored, and the note after three unsure yeses",
          web=['id="ignoredsheet"', "unsure_streak"], swift=[r"struct IgnoredSheet\b", ident("voiceUnsure")]),
        F("dictionary.sheet", "Dictionary: the terms, add, edit, delete, suggestions, learn from fixes",
          web=['id="dict-open"', "/voice/dictionary|dictionary"], swift=[r"struct VocabularySheet\b", ident("dictionaryLearn")]),
        F("dictionary.toast", "A term learned during the call shows, with Undo",
          web=['id="dicttoast"'], swift=[r"struct LearnedToast\b"]),
        F("conflicts.card", "Two sessions disagree: the card, ask either, dismiss",
          web=['id="conflicts"', "/voice/conflicts"], swift=[r"struct ConflictCard\b", r'"voice/conflicts"']),
        F("conflicts.settings", "Conflict alarm settings: on, spoken",
          web=['id="pref-conflicts"', 'id="pref-conflicts-spoken"'], swift=[r"struct ConflictSettingsSheet\b"]),
        F("show.card", "Show while it says: the file, the diff or the test the voice is talking about",
          web=['id="show"', "/voice/artifact"], swift=[r"struct ShowSheet\b", r'"voice/artifact"']),
        F("show.setting", "Also show on the phone, as a setting",
          web=['id="pref-showphone"'], swift=[r"struct ShowSettingsSheet\b"]),
    ]),
    ("Pairing, appearance, about, help", [
        F("pair.show", "Show the code that pairs a phone, list the paired phones, unpair",
          web=['id="phone"', 'id="ph-qr"', 'id="ph-unpair"'], mac=[r"struct PhoneSheet\b", r'"voice/phone/invite"'],
          ios="the phone is the device being paired: it reads the code the Mac shows"),
        F("pair.read", "Pair with the Mac: scan or paste the code in the app, then confirm; unpair this phone",
          ios=[r"struct PairView\b", r"Unpair this phone"], web=PAGE_IS_THE_MAC, mac="the Mac app talks to its own daemon on loopback: nothing to pair"),
        F("appearance", "Appearance: System, Light or Dark",
          web=['id="theme-system"', 'id="theme-dark"'], swift=[ident("appearanceSetting", "settings.theme")]),
        F("about", "About: what Pointe is, the version, the repository",
          web=['id="g-about"', 'id="about-ver"'], swift=[r"struct AboutSheet\b"]),
        F("about.version", "The app's version beside the daemon's when they differ",
          web=['id="ver"'], swift=[ident("versionLine") + r"|versionNote"]),
        F("local-mode", "Local mode, as one read-only line",
          web=['id="g-local"'], swift=[r"local\??\.short"]),
        F("help", "The voice knows where this surface keeps each control (product_help.json)",
          web=[], ios=[], mac=[]),  # filled from product_help.json below
        F("demo", "A demo with invented sessions, no Mac needed",
          swift=[r"struct Demo\b", ident("tryDemo")], web=NO_DAEMON_NO_PAGE),
        F("keys", "Keyboard: a key for every main action",
          web=["addEventListener\\('keydown'", "Space mutes"], mac=[r"\.keyboardShortcut\("],
          ios="an iPhone has no keyboard by default; VoiceOver and Switch Control reach every control by its label"),
    ]),
    ("The Mac shell", [
        F("mac.menubar", "A menu bar item with the state and who needs you",
          mac=[r"MenuBarExtra"], web=MAC_SHELL, ios=MAC_SHELL),
        F("inbox", "The inbox while no call is up: Needs you with Deny and Approve, Working, Done since (the iPhone: its "
          "home; the Mac: its menu bar item)",
          web=[r"function showInbox\(", r"/voice/inbox\?since="], mac=[r"struct InboxMenu\b", r"InboxMenu\(session:"],
          ios=[r"struct InboxHome\b", r"InboxHome\(status:"]),
        F("memory", "Memory: the lines Pointe keeps in your own words, each with when and how you said it, to forget or "
          "pause (the Mac: the page's, from its Memory paused chip)",
          web=[r"function openMemory\(", r"fetch\('/voice/memory'"], mac=[r"openPage\(anchor: \"memory\"\)"],
          ios="not yet: the phone shows Memory paused and says Memory is on the Mac's page (docs/features/memory.md)"),
        F("watch", "Watch a session: Pointe tells you when it finishes, stops with an error or gets stuck; each watch with "
          "Stop watching",
          web=[r"'/voice/handoffs'", r"'/voice/handoffs/cancel'"], mac=[r"func stopWatching\(", r"cancelHandoff\("],
          ios="the phone shows how many sessions Pointe watches, never their names: no session name crosses its "
              "connection (docs/features/handoffs.md)"),
        F("watch.proposal", "A watch asked for by a voice on the call (the voice lock off): the card with Watch it and No, "
          "on the call screen too, its buttons waiting as an approval's",
          web=[r"function hoProposalCard\(", r"'/voice/handoffs/confirm'", r"function hoCallCards\("],
          swift=[r"struct WatchProposalCard\b", r"WatchProposalCard\(proposal:", r'"voice/handoffs/confirm"']),
        F("since", "Since you were last here: what you sent and approved, what your sessions did, your open loops",
          web=[r"fetch\('/voice/since'\)"],
          ios="not yet: the call reads it to you, and the page shows it (docs/features/inbox.md)",
          mac=[r'"voice/since"', r"var rows: \[String\]", r"Section\(since\.title\)"]),
        F("mac.bubble", "A small call bubble that floats over other apps while a call is up: click to open, drag, small or full, ×",
          mac=[r"struct BubbleView\b", r"func acceptsFirstMouse\b", r"\"bubble\.close\"", r"func resetBubblePosition\("],
          web=MAC_SHELL, ios=MAC_SHELL),
        F("mac.talkmode", "The talk mode and the talk shortcut (\"Hold ⌃⌥Space\"), in the window and the bubble",
          mac=[r"BubbleRule\.talkMode\(", ident("talkMode"), ident("bubble.mode")], web=MAC_SHELL, ios=MAC_SHELL),
        F("mac.airpods", "Play/pause in a call: Mute Pointe, Skip or Nothing, set in Settings; taken only during a call; the window and bubble say what an AirPods press does",
          mac=[r"presses\.update\(onCall:", ident("settings.playPause"), ident("airPodsHint"), ident("bubble.airPods")],
          web="a browser tab gets no AirPods mute gesture and no media keys from other apps; the page has Space and a headset's play/pause while it has the focus",
          ios="iOS mutes the input itself on the press, and the iPhone's play/pause is the talk button or drive mode's mute (ios.airpods)"),
        F("mac.login", "Open at login",
          mac=[r"SMAppService"], web=MAC_SHELL, ios=MAC_SHELL),
        F("mac.keep", "Keep Pointe running: launchd starts it at login and again if it dies, on by default, with a switch and macOS's approval",
          mac=[r"service: SMAppService \{ SMAppService\.agent\(", ident("settings.keepRunning"), ident("keepRunningNotice")], web=MAC_SHELL, ios=MAC_SHELL,
          linux="a command on a Linux hub, not a control on its page: `pointe service install`, a systemd user unit running `pointe serve`, started again 30 s after it dies (docs/keep-running.md)"),
        F("mac.daemon", "Find, start and restart Pointe on this Mac; say when versions differ",
          mac=[r"func startDaemon\(", r"func restartAsked\("], web=NO_DAEMON_NO_PAGE, ios="the phone reaches a Mac that already runs Pointe"),
        F("keys.status", "Which roles the keys fill: a key no role needs is Optional, an empty role names the one key to add",
          web=['id="g-keys"', "KEYS_COPY"], mac=[r"KeyPlan\(present:", r"KeyCopy\.whatYouNeed"],
          ios="the keys live in the Mac's Keychain, and the iPhone app shows none of them"),
        F("mac.keys", "Which vendor keys are in the Keychain, and Add…",
          mac=[r"KeychainPresence"], web="keys are added with `pointe key`, never through a page", ios="the keys live in the Mac's Keychain"),
    ]),
    ("The phone alone", [
        F("ios.nowplaying", "Drive mode on the lock screen",
          ios=[r"nowPlayingInfo = driving"], web=PHONE_ONLY_HARDWARE, mac=PHONE_ONLY_HARDWARE),
        F("ios.control", "Talk to Pointe from Control Center, the Lock Screen or the Action button: one press opens Pointe on All sessions, talking, the next sends",
          ios=[r"struct TalkControl: ControlWidget", r"openAppWhenRun = true", r"TalkLaunch\.press\("],
          web=IPHONE_SYSTEM + "; the page's from-any-app is a system-wide shortcut running `pointe talk`",
          mac=IPHONE_SYSTEM + "; the Mac app's is its talk shortcut (talk.key)"),
        F("ios.live-activity", "The call on the Lock Screen and in the Dynamic Island, with Send, Cancel, Talk and Hang up",
          ios=[r"ActivityConfiguration\(for: TalkActivityAttributes", r"struct SendTalkIntent\b", r"struct CancelTalkIntent\b"],
          web=IPHONE_SYSTEM, mac=IPHONE_SYSTEM + "; the Mac app's call bubble does the same (mac.bubble)"),
        F("ios.widget", "A Home Screen tile: Talk to Pointe, with the Mac's status where the app group allows",
          ios=[r"struct TalkWidget: Widget", r"TalkLaunchCopy\.line\(", r"store\.publish\("],
          web=IPHONE_SYSTEM, mac=IPHONE_SYSTEM + "; the Mac app's menu bar item shows the same (mac.menubar)"),
        F("ios.outside-setting", "Turn Talk from outside the app on or off",
          ios=[ident("talkOutsideSetting")], web=IPHONE_SYSTEM, mac=IPHONE_SYSTEM),
        F("ios.agents", "Connect an OpenClaw agent with no computer, wait for its owner's approval, and hold a text conversation with it",
          ios=[r"AgentsHome\(book: \.shared, computer:", r"struct ConnectAgentSheet\b", r"struct AgentWaitView\b", r"struct AgentTalkView\b", ident("connectAgent"), ident("agentStop")],
          web=OWN_AGENTS, mac=OWN_AGENTS),
    ]),
]

FEATURES = [f for _, group in GROUPS for f in group]


# ---------- the Linux hub ----------

@dataclass(frozen=True)
class Branch:
    """What one Mac-only branch in pointe/ means for a Linux hub. `kind`: "path", the hub does the same another way;
    "limit", part of the features is not on a Linux hub (said in the matrix); "bound", the features cannot be on a Linux
    hub and carry a Linux reason. `features` may be empty for a branch no feature row covers (setup, uninstall)."""
    kind: str
    features: tuple[str, ...]
    linux: str


def B(kind: str, linux: str, *features: str) -> Branch:
    return Branch(kind, features, linux)


SETUP_ONLY = "not a feature row: the terminal setup and uninstall, run once"
# Every function in pointe/ whose behaviour depends on running on a Mac (mac_only_branches finds them), by file and
# function. tests/test_parity_matrix.py fails on a branch missing here and on an entry whose branch is gone: a new
# Mac-only branch needs its Linux decision written down.
LINUX_BRANCHES: dict[str, Branch] = {
    "agent_fleet.py:peer_is_this_process": B("path", "a fleet target's port tells the daemon's own connections from another "
                                       "program's by /proc (the socket's inode among this process's), not lsof"),
    "node_service.py:install": B("path", "the node service is a systemd user unit (Restart=always; at boot with "
                                 "lingering), not a launch agent; with no systemd user session it says so"),
    "node_service.py:remove": B("path", "the node service's systemd user unit is disabled and its file removed"),
    "node_service.py:status": B("path", "the node service's state is systemd's: running or not"),
    "vendors.py:missing_key_help": B("path", "the no-key line says pointe key puts the key in the login keyring, or with "
                                     "--file in the key file, not a Keychain item", "keys.status"),
    "keys.py:on_a_mac": B("path", "`pointe key` asks in the terminal with hidden typing and saves the key in the login "
                          "keyring (Secret Service), not the Keychain", "keys.status"),
    "agents.py:_ask_secret": B("path", "`pointe agent add` asks for the agent's credential in the terminal with hidden typing, "
                               "not in a Mac dialog", "agents.add"),
    "agents.py:_delete": B("path", "removing an agent deletes its credential from the Secret Service (secret-tool), not the "
                                 "Keychain", "agents.remove"),
    "sinks.py:Sinks.view": B("limit", "a Linux hub cannot read its idle time, so it sends even while you are at it, and "
                             "the card says so; secrets are in the login keyring", "alerts.sinks"),
    "sinks.py:_lookup": B("path", "a sink's secret is read with secret-tool; a failure with nothing on stderr is \"not there\", any "
                          "other failure is tried again"),
    "sinks.py:Keychain.forget": B("path", "a sink's secret taken off is deleted from the Secret Service (secret-tool), not the "
                                  "Keychain"),
    "agents.py:_absent": B("path", "an OpenClaw agent's device key is made when the Secret Service has none (secret-tool "
                           "cannot tell a missing item from a locked keyring; saving fails while it is locked)", "agents.add"),
    "harnesses/openclaw.py:<module>": B("path", "the words for approving an OpenClaw device say \"this computer\", not "
                                        "\"this Mac\"", "agents.list"),
    "vendors.py:store_name": B("path", "a key the login keyring will not give is said as the login keyring's, not the "
                               "Keychain's", "keys.status"),
    "vendors.py:from_store": B("path", "keys are read from the Secret Service (secret-tool), not the Keychain", "keys.status"),
    "vendors.py:_stored": B("path", "only Pointe's own key names are read: the pre-release names are a Mac Keychain history",
                            "keys.status"),
    "daemon.py:add_key": B("path", "the page's Add answers with the terminal command (pointe key <vendor>, hidden typing) "
                           "instead of opening a key window", "keys.status"),
    "daemon.py:_status_machines": B("path", "the hub names its own system, linux, in the machines list", "machines.list"),
    "node.py:_os": B("path", "a node tells the hub its system, linux, for the machines list", "machines.list"),
    "daemon.py:_start_harnesses": B("path", "the agent list says Claude Code opens in a tmux window on this machine",
                                    "sessions.new"),
    "harnesses/claude_code.py:ClaudeCode.can_start": B("path", "starting Claude Code needs tmux; without it the start says "
                                                       "how to install it", "sessions.new"),
    "harnesses/claude_code.py:opens_where": B("path", "a started session opens in a tmux window (tmux attach -t pointe)",
                                              "sessions.new", "sessions.add"),
    "harnesses/claude_code.py:could_not_open": B("path", "a failed start names tmux", "sessions.new", "sessions.add"),
    "harnesses/claude_code.py:open_window": B("path", "a started or reopened session runs in a tmux window, not a Terminal "
                                              "window", "sessions.new", "sessions.add"),
    "harnesses/claude_code.py:<module>": B("path", "Claude Code's managed settings are read from /etc/claude-code"),
    "daemon.py:add_sessions_options": B("limit", "a Linux hub joins its open sessions and its machines' sessions, and does "
                                        "not offer to reopen its own recent ones (reopen_here is false)", "sessions.add"),
    "local.py:supported": B("limit", "the one-step local mode needs an Apple-silicon Mac; on Linux each role is set to local "
                            "by hand (docs/features/local.md), and the page's line shows it", "local-mode"),
    "local.py:supported_voice": B("limit", "Voice stays local needs an Apple-silicon Mac (MLX); on Linux ears and mouth are "
                                  "set to local by hand", "local-mode"),
    "vendors.py:_local_ears": B("path", "local ears are faster-whisper instead of MLX Whisper", "local-mode"),
    "local.py:status_lines": B("limit", "pointe doctor offers no `pointe local` and adds no line about it: the setups list "
                               "names it once, as Mac only", "local-mode"),
    "doctor.py:key_how": B("path", "doctor's Fix lines say `pointe key` asks in the terminal with hidden typing and keeps the "
                           "key in the login keyring, not a Mac window and the Keychain", "keys.status"),
    "doctor.py:no_key": B("path", "with no key, `pointe open` and doctor say the terminal and the login keyring, not a Mac "
                          "window and the Keychain", "keys.status"),
    "pair.py:_wifi": B("path", "Same network listens on the private address of the default route (wired or Wi-Fi)",
                       "pair.show"),
    "pair.py:_open_picture": B("path", "the pairing QR is printed in the terminal; no picture opens", "pair.show"),
    "pair.py:main": B("path", "Twingate through a Docker-bridged connector gets the --listen docker hint", "pair.show"),
    "mac.py:<module>": B("path", "a call from another device keeps the machine awake through `systemd-inhibit` (when "
                         "installed), on mains power or with no battery, read from /sys/class/power_supply"),
    "phone_check.py:<module>": B("path", "the route check and `pointe doctor` say \"this computer\", not \"this Mac\", and the "
                                 "connector hint is `docker start` or Twingate's Linux package, not `colima start`",
                                 "pair.show"),
    "terminal_setup.py:here": B("path", SETUP_ONLY + "; codex and opencode setup say \"this machine\", not \"this Mac\""),
    "follow.py:_began": B("path", "a Claude Code process's start time is read from /proc/<pid>/stat and the boot time "
                          "in /proc/stat, not from proc_pidinfo"),
    "terminal_setup.py:desktop": B("path", SETUP_ONLY + "; a screen exists only in a desktop session (DISPLAY, WAYLAND_DISPLAY)"),
    "terminal_setup.py:first_setup": B("path", SETUP_ONLY + "; it says \"this machine\" and does not require Chrome first"),
    "footprint.py:_in_keychain": B("path", SETUP_ONLY + "; keys are looked up in the login keyring"),
    "footprint.py:plan": B("path", SETUP_ONLY + "; keyring items are listed, and no pre-release Keychain names"),
    "uninstall.py:remove": B("path", SETUP_ONLY + "; keyring items are removed with secret-tool"),
    "footprint.py:keychain_entries": B("path", SETUP_ONLY + "; the login keyring is searched for application=pointe "
                                       "(secret-tool hands over the values too; only the names are kept)"),
    "footprint.py:report": B("path", SETUP_ONLY + "; the keys' heading says secret-tool hands over each value"),
    "uninstall.py:_store": B("path", SETUP_ONLY + "; the keys are in the login keyring, and the words say so"),
    "footprint.py:key_items": B("path", SETUP_ONLY + "; they are called keyring items"),
    "footprint.py:launch_agent_loaded": B("path", SETUP_ONLY + "; there is no launchd agent to list (mac.keep)"),
    "service.py:install": B("path", "`pointe service install` writes and enables a systemd user unit that runs `pointe serve`; "
                            "on a Mac it points to the Mac app's switch", "mac.keep"),
    "service.py:status": B("path", "`pointe service status` reads systemd's view of the unit, lingering and the key file; on a "
                           "Mac, launchd's view of the Mac app's agent", "mac.keep"),
    "service.py:uninstall": B("path", "`pointe service uninstall` stops and removes the unit; on a Mac it points to the Mac "
                              "app's switch", "mac.keep"),
    "uninstall.py:main": B("path", SETUP_ONLY + "; no Mac app, so no login items to unregister and no System Settings step, "
                           "and its list is of what Pointe added to \"this computer\""),
    "setups.py:text_table": B("limit", "`pointe setup` and the doctor name the two local setups once, as Mac only, and "
                              "never recommend them", "local-mode"),
    "doctor.py:no_key_about": B("limit", "no \"no key at all: pointe local\" line: the local mode is Mac only", "local-mode"),
    "setups.py:main": B("path", SETUP_ONLY + "; `pointe setup <id>` says pointe key asks in the terminal with hidden typing, "
                        "not that it opens a Mac window"),
}


def _is_platform_test(node: ast.AST) -> bool:
    """`sys.platform` or `platform.system()`: a test of which system this is."""
    if isinstance(node, ast.Attribute) and node.attr == "platform" and isinstance(node.value, ast.Name) and node.value.id == "sys":
        return True
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "system"
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "platform")


def mac_only_branches(root: Path = ROOT) -> dict[str, list[int]]:
    """"file:Class.function" (or "file:<module>") to the lines where pointe/ asks which system it runs on."""
    found: dict[str, list[int]] = {}
    for path in sorted((root / "pointe").rglob("*.py")):
        rel = str(path.relative_to(root / "pointe"))

        def walk(node: ast.AST, scope: list[str]) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    walk(child, scope + [child.name])
                    continue
                if _is_platform_test(child):
                    key = f"{rel}:{'.'.join(scope) or '<module>'}"
                    found.setdefault(key, []).append(child.lineno)
                walk(child, scope)

        walk(ast.parse(path.read_text(), str(path)), [])
    return found


# ---------- the scan ----------

@dataclass
class Cell:
    state: str            # yes, partial, no, n/a
    refs: list[str]       # file:line for each pattern found
    missing: list[str]    # patterns not found
    why: str = ""         # for n/a


def _find(pattern: str, files: dict[str, str]) -> str | None:
    rx = re.compile(pattern)
    for path, text in files.items():
        m = rx.search(text)
        if m:
            return f"{path}:{text.count(chr(10), 0, m.start()) + 1}"
    return None


def _help_cell(surface: str, root: Path) -> Cell:
    """The product help names this surface, and at least one topic has a path on it."""
    key = {"web": "page", "ios": "iphone", "mac": "mac", "linux": "page"}[surface]  # a Linux hub's help is the page's
    data = json.loads((root / "pointe" / "product_help.json").read_text())
    with_path = sum(1 for e in data["entries"] if e.get(key))
    if key in data["surfaces"] and with_path:
        return Cell("yes", [f"product_help.json ({with_path} topics)"], [])
    return Cell("no", [], [f"product_help.json has no '{key}' surface"])


def scan(root: Path = ROOT) -> dict[str, dict[str, Cell]]:
    files = {s: sources(s, root) for s in SURFACES}
    matrix = {}
    for f in FEATURES:
        row = {}
        for s in SURFACES:
            if s in f.bound:
                row[s] = Cell("n/a", [], [], f.bound[s])
            elif f.id == "help":
                row[s] = _help_cell(s, root)
            else:
                needs = f.needs(s)
                assert needs, f"{f.id}: no pattern and no reason for {s}"
                found = [(p, _find(p, files[s])) for p in needs]
                refs = [r for _, r in found if r]
                state = "yes" if len(refs) == len(needs) else "partial" if refs else "no"
                row[s] = Cell(state, refs, [p for p, r in found if not r])
        matrix[f.id] = row
    return matrix


def counts(matrix: dict[str, dict]) -> dict[str, dict[str, int]]:
    out = {s: {"yes": 0, "partial": 0, "no": 0, "n/a": 0} for s in SURFACES}
    for row in matrix.values():
        for s in SURFACES:
            cell = row[s]
            out[s][cell.state if isinstance(cell, Cell) else cell] += 1
    return out


# ---------- the document ----------

MARK = {"yes": "yes", "partial": "partial", "no": "**no**", "n/a": "n/a"}


def render(matrix: dict[str, dict[str, Cell]], baseline: dict | None) -> str:
    lines = ["# Parity matrix",
             "",
             "Written by `python3 tools/parity.py` from the code of the four surfaces; do not edit by hand. The Linux hub",
             "serves the page: its column is the page's unless a row or a Mac-only branch (at the end) says otherwise.",
             "`tests/test_parity_matrix.py` fails when this file is stale, and when a feature is missing from a surface",
             "without a reason. What the rows mean, how the scan works and the component spec: [parity.md](parity.md).",
             ""]
    now = counts(matrix)
    lines += ["## Counts", "", "| Surface | yes | partial | no | n/a (bound to another surface) |", "|---|---|---|---|---|"]
    for s in SURFACES:
        c = now[s]
        lines.append(f"| {NAMES[s]} | {c['yes']} | {c['partial']} | {c['no']} | {c['n/a']} |")
    if baseline:
        lines += ["", f"Before this work ({baseline['at']}), by the same scan:", "",
                  "| Surface | yes | partial | no | n/a |", "|---|---|---|---|---|"]
        for s in SURFACES:
            c = baseline["counts"].get(s)  # a surface added after the baseline has no count in it
            lines.append(f"| {NAMES[s]} | " + (" | ".join(str(c[k]) for k in ("yes", "partial", "no", "n/a")) if c
                                               else "not a surface then | | |") + " |")
    for title, group in GROUPS:
        lines += ["", f"## {title}", "", "| Feature | Page | iPhone | Mac | Linux hub |", "|---|---|---|---|---|"]
        for f in group:
            cells = []
            for s in SURFACES:
                cell = matrix[f.id][s]
                text = MARK[cell.state]
                if s == "linux" and cell.state == "yes" and cell.refs == matrix[f.id]["web"].refs:
                    text += " (the page)"
                elif cell.refs:
                    text += " `" + cell.refs[0] + "`"
                cells.append(text)
            lines.append(f"| {f.title} <br>`{f.id}` | " + " | ".join(cells) + " |")
    bound = [(f, s) for f in FEATURES for s in SURFACES if s in f.bound]
    lines += ["", "## Bound to a platform", "", "A feature a surface cannot have, and why. Everything else is on all four.", "",
              "| Feature | Not on | Why |", "|---|---|---|"]
    for f, s in bound:
        lines.append(f"| {f.title} | {NAMES[s]} | {f.bound[s]} |")
    gaps = [(f, s, matrix[f.id][s]) for f in FEATURES for s in SURFACES if matrix[f.id][s].state in ("no", "partial")]
    lines += ["", "## Gaps", ""]
    if not gaps:
        lines.append("None: every feature is on every surface that can have it.")
    else:
        lines += ["| Feature | Surface | State | Not found |", "|---|---|---|---|"]
        for f, s, cell in gaps:
            lines.append(f"| {f.title} | {NAMES[s]} | {cell.state} | " + "; ".join(f"`{p}`" for p in cell.missing).replace("|", "\\|") + " |")
    lines += ["", "## The Linux hub: what the daemon does differently off a Mac", "",
              "Each function in `pointe/` that asks which system it runs on (`LINUX_BRANCHES`). A path does the same another",
              "way; a limit leaves part of the features out on Linux; a bound feature carries its Linux reason above.", "",
              "| Branch | Kind | Features | On a Linux hub |", "|---|---|---|---|"]
    for key, b in sorted(LINUX_BRANCHES.items()):
        lines.append(f"| `{key}` | {b.kind} | " + (", ".join(f"`{x}`" for x in b.features) or "none") + f" | {b.linux} |")
    return "\n".join(lines) + "\n"


def as_json(matrix: dict[str, dict[str, Cell]]) -> dict:
    return {"counts": counts(matrix),
            "features": {fid: {s: {"state": c.state, "refs": c.refs, "missing": c.missing, "why": c.why} for s, c in row.items()}
                         for fid, row in matrix.items()}}


def main(argv: list[str]) -> int:
    matrix = scan()
    if "--json" in argv:
        print(json.dumps(as_json(matrix), indent=1))
        return 0
    if "--baseline" in argv:  # once, at the commit the work starts from
        at = argv[argv.index("--baseline") + 1]
        (ROOT / BASELINE).write_text(json.dumps({"at": at, "counts": counts(matrix),
                                                 "states": {fid: {s: c.state for s, c in row.items()} for fid, row in matrix.items()}},
                                                indent=1) + "\n")
        return 0
    path = ROOT / BASELINE
    text = render(matrix, json.loads(path.read_text()) if path.exists() else None)
    if "--check" in argv:
        if (ROOT / OUT).read_text() != text:
            print(f"{OUT} is stale: run python3 tools/parity.py", file=sys.stderr)
            return 1
        return 0
    (ROOT / OUT).write_text(text)
    c = counts(matrix)
    print(f"{OUT}: " + ", ".join(f"{NAMES[s]} {c[s]['yes']} yes / {c[s]['partial']} partial / {c[s]['no']} no" for s in SURFACES))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
