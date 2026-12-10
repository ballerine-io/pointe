import Foundation

/// The Mac app's words. Where the page (ui.html) says the same thing, the string is the page's, word for word:
/// tests/test_macos_parity.py reads this file and the page and fails when they differ. Keep each string on one line.
public enum MacCopy {
    // CONNECT_COPY, the page's words
    public static let connect = "Connect"
    public static let tryAgain = "Try again"
    public static let hangUp = "Hang up"
    public static let cancel = "Cancel"
    public static let notConnected = "Not connected"
    public static let elsewhere = "On a call elsewhere"
    public static let does = "Starts the call on this Mac's microphone"
    public static let noMic = "No microphone found. Plug one in, then press Connect."
    public static let busy = "A call is already up on another page or phone. Hang up there first."
    public static let elsewhereWhy = "The call is on the phone or another page. Hang up there to talk here."
    public static let idleHangup = "The Mac hung up after 30 minutes of quiet. Press Connect to talk again."
    public static let typeLater = "Or type below once connected"
    public static let pressConnect = "Press Connect to start talking"
    public static let typeToo = "Or type below · Press Space to turn the mic off"
    public static let addVoice = "Add a voice"
    public static func connecting(_ place: String) -> String { "Connecting to \(place)…" }
    public static func micFailed(_ why: String) -> String { "The microphone could not start: \(why)" }
    public static func failed(_ why: String) -> String { "The call did not connect\(why.isEmpty ? "" : ": " + why)." }

    // the state line, the page's titles
    public static let notAnswering = "Pointe is not answering"
    public static let reconnecting = "Reconnecting…"
    public static let cannotHear = "Cannot hear you"
    public static let muted = "Mic off"
    public static let speaking = "Speaking"
    public static let hearingYou = "Hearing you"
    public static let listening = "Listening"
    public static let challenging = "Challenging"

    // a session's tag in the list, the page's
    public static let tagOffline = "offline"
    public static let tagApprove = "approve"
    public static let tagNeedsYou = "needs you"
    public static let tagWorking = "working"
    public static let tagIdle = "idle"

    // a request's card, the page's buttons
    public static let approve = "Approve"
    public static let deny = "Deny"

    // the Mac app's own lines
    public static let appName = "Pointe"
    public static let micDenied = "Pointe needs the microphone: allow it in System Settings → Privacy & Security → Microphone, then press Connect."
    public static let noEchoCancelling = "This audio device gave no echo cancellation, so the bot may hear itself: use headphones."
    public static let daemonDown = "Pointe on this Mac is not running. Start it here, or run pointe open in a terminal."
    public static let keyRefused = "Pointe on this Mac refused this app. Restart Pointe: Settings → Pointe on this Mac → Restart."
    /// A paired machine refused this app (it unpaired it): restarting Pointe on this Mac cannot help.
    public static func machineRefused(_ machine: String) -> String {
        "\(machine) no longer accepts this Mac. Pair it again: run pointe pair on it, then paste its line in Pair a machine."
    }
    public static let squatter = "Another program is answering on Pointe's port, so this app sent it nothing."
    public static let node = "This Mac is a machine on another Mac's voice: the call is there. Open Pointe on that Mac, or use the phone app."
    public static let noPlugin = "Pointe is not installed on this Mac yet."
    /// Pointe on this Mac stopped while the app had it running: the call screen stays, with this line over it.
    public static let startingAgain = "Pointe stopped. Starting again…"
    public static let stoppedAgain = "Pointe stopped again. Show log says why; Start tries once more."
    public static let stoppedOnPurpose = "Pointe was stopped (pointe stop). Start it here when you want it."
    public static let showLog = "Show log"
    public static let pageNotOpened = "The page did not open."
    /// The call's link to Pointe on this Mac stayed down: the call ends and the microphone is off.
    public static let loopbackGaveUp = "Pointe on this Mac did not come back in 30 seconds, so the call ended and the microphone is off. Press Connect to call again."
    /// A key, a setup or Restart while a call is up: Pointe restarts, which ends the call. Asked first, never done unasked.
    public static let endsCall = "This ends the call. Continue?"
    public static let endsCallWhy = "Pointe restarts to use the change, and the call that is up now ends. Cancel keeps the call: make the change once it is over."
    /// The daemon is coming up. It downloads nothing: the installer put the packages there first (Installer.swift).
    public static let starting = "Starting Pointe…"
    public static let installCommand = "claude plugin marketplace add https://github.com/ballerine-io/pointe.git && claude plugin install pointe@pointe"
    public static let approveReason = "approve a session's request"
    public static let lowerLockReason = "lower the voice lock"
    public static let startReason = "start a new session"
    public static let alreadyAnswered = "Already answered"
    public static let approveOnPage = "Approve this one in the window"
    public static let offlineCard = "offline: answer it in its terminal"
    public static let noSessions = "No sessions yet"
    public static let noSessionsHow = "Run /pointe:voice in a Claude Code session to join it to the voice."
    /// The install step's tick (install.sh --no-claude-plugin when it is off).
    public static let alsoClaudeCode = "Also add Pointe to Claude Code"
    /// Under the box, and in install.sh's plan: what the plugin changes in Claude Code.
    /// install.sh's plan line for install-uv's PATH step (tests/test_claude_plugin.py): the app shows it on its install screen.
    public static let pathLine = "~/.local/bin to a new terminal's PATH (uv tool update-shell: one line in your shell's startup file), if it lacks it"
    public static let claudeCodeJoins = "New Claude Code sessions join the voice, and their permission prompts reach Pointe through a hook."
    public static let claudeCodeAdded = "Pointe is in Claude Code: each new session joins the voice by itself, and /pointe:voice joins one by hand. Restart sessions that were open before."
    public static let claudeCodeMissing = "Claude Code is on this Mac without Pointe's plugin, so its sessions can't join the voice or be approved by voice yet. Add it: one click adds it from this install."
    public static func claudeCodeStale(_ version: String) -> String {
        "Claude Code has Pointe \(version), older than this install: /pointe:voice and its hooks may not match. One click updates it."
    }
    public static let noClaudeCode = "No Claude Code on this Mac. With Codex: pointe join codex. With OpenCode: /voice in a session."
    public static let nothingSaid = "Nothing said yet"
    public static let typeHere = "Type to Pointe"
    public static let openPage = "Open the page"
    public static let thisMac = "This Mac"
    /// The bubble's skip button, with the key that does the same from any app: "Skip this message (⌃⌥S)".
    public static func skip(shortcut: String?) -> String { "Skip this message" + (shortcut.map { " (\($0))" } ?? "") }
    /// What waits, counted by item as the inbox lists it: "3 need you".
    public static func needYou(_ n: Int) -> String { n == 1 ? "1 needs you" : "\(n) need you" }
    public static func unreachable(_ place: String) -> String { "Pointe on this Mac is not answering at \(place)." }
    public static func versions(daemon: String, app: String) -> String { "Pointe on this Mac is \(daemon); this app is \(app)." }
    public static let updatePlugin = "Update Pointe: pointe update in a terminal (for the Claude Code plugin: claude plugin marketplace update pointe, then claude plugin update pointe@pointe), then Restart."
    public static let updateApp = "Update this app from the release page on GitHub."
}

/// The app's version against the daemon's (the plugin's): they are released together, so a difference says which side
/// is behind.
public enum VersionCheck {
    public enum Verdict: Equatable, Sendable { case same, daemonOlder, appOlder, unknown }

    static func parts(_ version: String) -> [Int]? {
        let fields = version.split(separator: ".").map { Int($0) }
        return fields.isEmpty || fields.contains(nil) ? nil : fields.compactMap { $0 }
    }

    public static func compare(app: String, daemon: String?) -> Verdict {
        guard let daemon, let a = parts(app), let d = parts(daemon) else { return .unknown }
        for i in 0..<max(a.count, d.count) {
            let (x, y) = (i < a.count ? a[i] : 0, i < d.count ? d[i] : 0)
            if x != y { return x > y ? .daemonOlder : .appOlder }
        }
        return .same
    }

    /// What to say and do about it; nil when they agree or the daemon is a development checkout ("dev").
    public static func note(app: String, daemon: String?) -> (line: String, fix: String)? {
        switch compare(app: app, daemon: daemon) {
        case .same, .unknown: nil
        case .daemonOlder: (MacCopy.versions(daemon: daemon ?? "", app: app), MacCopy.updatePlugin)
        case .appOlder: (MacCopy.versions(daemon: daemon ?? "", app: app), MacCopy.updateApp)
        }
    }
}
