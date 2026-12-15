import Foundation

/// The lines whoever runs some agents sends, one per agent: `pointe://agent/openclaw?name=<name>&url=<address>&agent=<id>`.
/// A line is somebody else's text: it only fills a form, and one that carries a token is refused, because a link is
/// copied, forwarded and kept in places a token must not be. Its cases are in tests/fixtures/agent_contract.json.
public struct AgentLines: Equatable, Sendable {
    public struct Agent: Equatable, Sendable {
        public let name, url, agent: String
    }

    /// `line` counts from 1; `name` is empty when the line has none that could be shown.
    public struct Refused: Equatable, Sendable {
        public let line: Int
        public let name, why: String
    }

    public static let none = "There is no agent link in it."
    public static let other = "It is not a link for an OpenClaw agent."
    public static let secret = "It carries a token or a password. Nothing of it was kept: a token goes in its own field."
    public static let noName = "It has no name for the agent."
    public static let noAddress = "It has no address."
    public static let twice = "It says the same thing twice."
    public static let named = "Another line has this name."
    public static let most = 20
    public static let tooMany = "Too many at once: \(most) agents at most."

    public private(set) var agents: [Agent] = []
    public private(set) var refused: [Refused] = []

    public init(_ text: String) {
        for (index, line) in text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline).enumerated() {
            let links = Self.links(String(line))
            if links.isEmpty, !line.allSatisfy(\.isWhitespace) { refused.append(Refused(line: index + 1, name: "", why: Self.none)) }
            for link in links { read(link, line: index + 1) }
        }
    }

    /// The line in a link that opened the app; nil for any other link.
    public static func link(_ url: URL) -> String? {
        url.scheme?.lowercased() == "pointe" && url.host?.lowercased() == "agent" ? url.absoluteString : nil
    }

    /// Each link in a line, without what a message puts around it: a bullet, quotes. A name in it may hold spaces.
    private static func links(_ line: String) -> [String] {
        var starts: [String.Index] = [], from = line.startIndex
        while let found = line.range(of: "pointe://", options: .caseInsensitive, range: from..<line.endIndex) {
            starts.append(found.lowerBound)
            from = found.upperBound
        }
        let around = CharacterSet.whitespaces.union(CharacterSet(charactersIn: "'\"`<>,;"))
        return zip(starts, starts.dropFirst() + [line.endIndex]).map { line[$0..<$1].trimmingCharacters(in: around) }
    }

    private mutating func read(_ link: String, line: Int) {
        let parts = URLComponents(string: link), fields = parts?.queryItems ?? []
        func values(_ name: String) -> [String] {
            fields.filter { $0.name == name }.map { ($0.value ?? "").trimmingCharacters(in: .whitespacesAndNewlines) }
        }
        let name = values("name").first ?? "", url = AgentAddress.normalized(values("url").first ?? "")
        let nameProblem = AgentNameRule.problem(name)

        let why: String? = if parts?.host?.lowercased() != "agent" || parts?.path != "/openclaw" { Self.other }
        else if parts?.user != nil || parts?.password != nil || parts?.fragment != nil || fields.contains(where: { Self.isSecret($0.name) }) { Self.secret }
        else if ["name", "url", "agent"].contains(where: { values($0).count > 1 }) { Self.twice }
        else if name.isEmpty { Self.noName }
        else if url.isEmpty { Self.noAddress }
        else if let problem = nameProblem ?? AgentAddress.problem(url) { problem }
        else if agents.contains(where: { $0.name.lowercased() == name.lowercased() }) { Self.named }
        else if agents.count == Self.most { Self.tooMany }
        else { nil }

        if let why { refused.append(Refused(line: line, name: nameProblem == nil ? name : "", why: why)) }
        else { agents.append(Agent(name: name, url: url, agent: values("agent").first ?? "")) }
    }

    private static func isSecret(_ field: String) -> Bool {
        ["token", "key", "secret", "pass", "auth", "credential"].contains { field.lowercased().contains($0) }
    }
}
