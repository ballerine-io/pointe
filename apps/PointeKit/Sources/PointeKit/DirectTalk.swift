import Foundation

/// The ways into a direct conversation with an agent from outside the call screen
/// (docs/features/direct-conversation.md, "From outside the app"): a link `pointe://talk/<agent>`, the App Intent
/// "Talk to <agent>" (Siri, Shortcuts, the Action button), a tap on "<agent> replied", and the Mac's menu bar item.
/// These are the rules, with no I/O: the apps carry them out (PointeUI's `DirectEnter`).
///
/// Entering sends the agent nothing. What it changes is who hears the next words: the agent, word for word. So a link,
/// which any app or web page can open, never enters by itself: it only asks, and a tap in Pointe answers.
public enum DirectLink {
    public static let host = "talk"
    /// The longest name a link may carry: an agent's name is short (agents.py), and a link is somebody else's text.
    public static let nameMax = 40

    /// The agent a `pointe://talk/<agent>` link names; nil for any other link, or a name no agent could have.
    public static func agent(_ url: URL) -> String? {
        guard url.scheme?.lowercased() == "pointe", url.host?.lowercased() == host else { return nil }
        let parts = url.pathComponents.filter { $0 != "/" }
        guard parts.count == 1, url.query == nil, url.fragment == nil else { return nil }
        return clean(parts[0])
    }

    public static func url(for agent: String) -> URL? {
        guard let name = clean(agent), let escaped = name.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) else { return nil }
        return URL(string: "pointe://\(host)/\(escaped)")
    }

    /// A name as agents.py takes one: letters, digits, `_`, `-` and spaces, on one line.
    static func clean(_ raw: String) -> String? {
        let name = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name.count <= nameMax else { return nil }
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-_ "))
        return name.unicodeScalars.allSatisfy(allowed.contains) ? name : nil
    }
}

public enum DirectEntry {
    /// Where the wish to talk to an agent came from.
    public enum Source: Equatable, Sendable {
        case tap           // the agent's row, "Talk to <agent>" on a sheet
        case notification  // a tap on "<agent> replied"
        case intent        // Siri, Shortcuts, the Action button
        case menu          // the Mac's menu bar item
        case link          // pointe://talk/<agent>, from any app or page
    }

    public struct Now: Equatable, Sendable {
        public var paired: Bool
        public var call: TalkLaunch.Phase
        /// The agents this Mac has, by the names of their sessions; nil when the Mac has not said yet.
        public var agents: [String]?

        public init(paired: Bool = true, call: TalkLaunch.Phase = .off, agents: [String]? = nil) {
            self.paired = paired
            self.call = call
            self.agents = agents
        }
    }

    public enum Step: Equatable, Sendable {
        case enter(String)  // a call is up: switch to the agent, by its exact name
        case dial(String)   // no call: dial, then enter
        case ask(String)    // a link: show "Talk to <agent>?" and wait for a tap
        case read(String)   // "<agent> replied" with no call up: its replies on screen, with "Talk to <agent>"
        case refuse(Why)
    }

    public enum Why: Equatable, Sendable {
        case notPaired
        case unknown(String)  // the Mac has no agent by that name
    }

    public static func step(_ source: Source, agent wanted: String, now: Now) -> Step {
        guard now.paired else { return .refuse(.notPaired) }
        guard let name = match(wanted, in: now.agents) else { return .refuse(.unknown(wanted)) }
        if source == .link { return .ask(name) }
        if now.call == .live { return .enter(name) }
        // A tap on a notification only reads: it never starts a call, whose microphone would then be open.
        return source == .notification ? .read(name) : .dial(name)
    }

    /// The agent's own spelling for a name said or typed in any case; the name as given when the list is not known yet
    /// (the Mac decides then); nil when the list is known and has nobody by that name.
    public static func match(_ wanted: String, in agents: [String]?) -> String? {
        guard let agents else { return wanted }
        return agents.first { $0 == wanted } ?? agents.first { $0.caseInsensitiveCompare(wanted) == .orderedSame }
    }
}

/// The words of the entry points and of the Live Activity in a conversation. The conversation screen's own words are
/// PointeUI's `DirectCopy`, which are the page's.
public enum DirectTalkCopy {
    public static func talkTo(_ name: String) -> String { "Talk to \(name)" }
    public static func ask(_ name: String) -> String { "Talk to \(name)?" }
    public static func askWhy(_ name: String) -> String {
        "A link opened this. From then on your words reach \(name) as you say them. Nothing is sent until you speak."
    }
    public static let notNow = "Not now"
    public static let intentTitle = "Talk to an agent"
    public static let intentAbout = "Open Pointe in a direct conversation with one of your agents."
    public static let agentParameter = "Agent"
    public static func entered(_ name: String) -> String { "With \(name). Your words reach \(name) as you say them." }
    public static func noAgent(_ name: String) -> String { "This Mac has no agent called \(name)." }
    public static func notEntered(_ name: String, _ why: String) -> String { "Not with \(name): \(why)" }
    public static let noAnswer = "the Mac did not answer."

    // the Live Activity and the Lock Screen
    public static func with(_ name: String) -> String { "With \(name)" }
    public static let speaking = "Speaking"
    public static let working = "Working"
    public static let listening = "Listening"
    public static let stop = "Stop"
    public static let back = "Back"

    /// "Working · 0:42 · reading the calendar": the state, how long she has been at it, and what she is doing, when the
    /// Mac knows.
    public static func detail(state: String, workingFor: Double?, activity: String?) -> String {
        switch state {
        case "speaking": return speaking
        case "working":
            let parts = [working, workingFor.map(clock), activity.flatMap { $0.isEmpty ? nil : $0 }]
            return parts.compactMap { $0 }.joined(separator: " · ")
        default: return listening
        }
    }

    public static func clock(_ seconds: Double) -> String {
        let s = max(0, Int(seconds))
        return "\(s / 60):" + (s % 60 < 10 ? "0" : "") + "\(s % 60)"
    }

    public static func said(_ why: DirectEntry.Why) -> String {
        switch why {
        case .notPaired: TalkLaunchCopy.notPaired
        case .unknown(let name): noAgent(name)
        }
    }
}

/// The conversation as the Live Activity shows it: who, and what she is doing.
public struct DirectNow: Equatable, Sendable {
    public var name: String
    public var state: String        // "speaking", "working", "listening"
    public var workingFor: Double?
    public var activity: String?

    public init(name: String, state: String, workingFor: Double? = nil, activity: String? = nil) {
        self.name = name
        self.state = state
        self.workingFor = workingFor
        self.activity = activity
    }
}
