import Foundation
import PointeKit

/// What a conversation with an agent shows, from what the gateway says: the same rules as the daemon's
/// (pointe/harnesses/openclaw.py `_agent`, `_chat`). Values only; AgentTalk has the connection.
struct AgentTranscript {
    enum Who: Equatable { case me, agent, note }

    enum LineState: Equatable {
        case sending
        /// It went out, and the connection went before the gateway answered.
        case unsure
        case failed(String)
        case sent
        /// The reply is being written.
        case writing
        case done
    }

    struct Line: Identifiable, Equatable {
        let id: Int
        let who: Who
        var text: String
        var state: LineState
        var run: String?
    }

    let key: String
    private(set) var lines: [Line] = []
    /// The turns the agent is working on, oldest first.
    private(set) var active: [String] = []
    private var next = 0

    init(key: String) { self.key = key }

    var isWriting: Bool { lines.contains { $0.state == .writing } }
    var unsettled: [Line] { lines.filter { $0.state == .unsure } }

    private mutating func add(_ who: Who, _ text: String, _ state: LineState, run: String? = nil) {
        next += 1
        lines.append(Line(id: next, who: who, text: text, state: state, run: run))
    }

    // MARK: what the person does

    mutating func sending(run: String, text: String) { add(.me, text, .sending, run: run) }

    mutating func resending(_ id: Int, run: String) {
        guard let i = lines.firstIndex(where: { $0.id == id }) else { return }
        lines[i].state = .sending
        lines[i].run = run
    }

    /// The gateway took it, under the run id it gives back.
    mutating func sent(run: String, as name: String) {
        set(run, .sent, name: name)
        // A quick turn's final can come before the answer to its chat.send.
        if !active.contains(name), !lines.contains(where: { $0.who != .me && $0.run == name }) { active.append(name) }
    }

    mutating func unsure(run: String) { set(run, .unsure) }
    mutating func failed(run: String, _ why: String) { set(run, .failed(why)) }

    private mutating func set(_ run: String, _ state: LineState, name: String? = nil) {
        guard let i = lines.lastIndex(where: { $0.who == .me && $0.run == run }) else { return }
        lines[i].state = state
        lines[i].run = name ?? run
    }

    // MARK: what the gateway says

    mutating func event(_ name: String, _ payload: JSONValue) {
        guard payload["sessionKey"]?.string?.lowercased() == key.lowercased(), let run = payload["runId"]?.string else { return }
        if name == "agent" { streamed(run, payload) } else if name == "chat" { chat(run, payload) }
    }

    /// `text` is the whole of the piece being written, `delta` adds to it. Only for a turn this phone knows of: a run
    /// nobody here started shows once it is whole.
    private mutating func streamed(_ run: String, _ payload: JSONValue) {
        guard payload["stream"]?.string == "assistant", active.contains(run), let data = payload["data"] else { return }
        let last = lines.lastIndex { $0.run == run && $0.state == .writing }
        let before = last.map { lines[$0].text } ?? ""
        let text: String
        if let whole = data["text"]?.string, !whole.isEmpty { text = whole }
        else if let more = data["delta"]?.string, !more.isEmpty { text = before + more }
        else { return }
        if let last, text.hasPrefix(before) || before.hasPrefix(text) {
            lines[last].text = text
        } else {  // a new piece (words, a tool, more words): the one before it stays
            if let last { lines[last].state = .done }
            add(.agent, text, .writing, run: run)
        }
    }

    private mutating func chat(_ run: String, _ payload: JSONValue) {
        guard let state = payload["state"]?.string, ["final", "error", "aborted"].contains(state) else { return }
        let ours = active.contains(run) || lines.contains { $0.run == run }
        active.removeAll { $0 == run }
        if state == "final" {
            finish(run, with: Self.text(payload["message"]))
        } else if ours {
            end(run)
            if state == "aborted" { add(.note, "Stopped.", .done, run: run) }
            else { add(.note, "The agent could not answer" + (payload["errorMessage"]?.string.map { ": \($0.prefix(300))" } ?? "."), .done, run: run) }
        }
    }

    private mutating func end(_ run: String) {
        for i in lines.indices where lines[i].run == run && lines[i].state == .writing { lines[i].state = .done }
    }

    /// The reply, whole. One with no text of its own is what was streamed.
    private mutating func finish(_ run: String, with text: String) {
        end(run)
        guard !text.isEmpty, text != "NO_REPLY" else { return }
        let pieces = lines.indices.filter { lines[$0].run == run && lines[$0].who == .agent }
        guard let last = pieces.last else { return add(.agent, text, .done, run: run) }
        if pieces.count > 1, text.hasPrefix(lines[pieces[0]].text) {
            lines[pieces[0]].text = text
            for i in pieces.dropFirst().reversed() { lines.remove(at: i) }
        } else {
            lines[last].text = text
        }
    }

    /// The gateway's own record after a (re)connect. It settles what was open here; what it no longer reaches back to,
    /// and what it does not have, stays. `heard`: what came while it was read.
    mutating func history(_ payload: JSONValue, heard: [(name: String, payload: JSONValue)] = []) {
        let kept: [Line] = (payload["messages"]?.list ?? []).compactMap { message in
            let who: Who
            switch message["role"]?.string {
            case "user": who = .me
            case "assistant": who = .agent
            default: return nil
            }
            let text = Self.text(message)
            guard !text.isEmpty, text != "NO_REPLY" else { return nil }
            next += 1
            return Line(id: next, who: who, text: text, state: who == .me ? .sent : .done)
        }
        lines = Self.merged(lines, kept)

        let flying = payload["inFlightRun"]?["runId"]?.string
        active = payload["sessionInfo"]?["activeRunIds"]?.list?.compactMap(\.string) ?? []
        if let flying, !active.contains(flying) { active.append(flying) }
        if active.isEmpty, payload["sessionInfo"]?["hasActiveRun"]?.isTrue == true { active = lines.last { $0.who == .me }?.run.map { [$0] } ?? [] }
        if let flying, let text = payload["inFlightRun"]?["text"]?.string, !text.isEmpty {
            if let i = lines.lastIndex(where: { $0.run == flying && $0.who == .agent }) {
                if text.count > lines[i].text.count { lines[i].text = text }
                lines[i].state = .writing
            } else {
                add(.agent, text, .writing, run: flying)
            }
        }
        for i in lines.indices where lines[i].state == .writing && !active.contains(lines[i].run ?? "") { lines[i].state = .done }

        let ended = Set(heard.filter { $0.name == "chat" && $0.payload["state"]?.string != "status" && $0.payload["state"]?.string != "delta" }
            .compactMap { $0.payload["runId"]?.string })
        for (name, payload) in heard {
            let run = payload["runId"]?.string ?? ""
            if ended.contains(run) {
                guard name == "chat" else { continue }  // its final has the whole
                let text = Self.text(payload["message"])
                // The record may have the reply already, under no run: this is that one, not another.
                if !text.isEmpty, let i = lines.lastIndex(where: { $0.who == .agent && $0.text == text }), lines[i].run == nil { lines[i].run = run }
            }
            event(name, payload)
        }
    }

    /// The lines here and the gateway's, in one order, each said once: the longest way to pair them up in order, and a
    /// line with no pair stays behind the one it followed.
    private static func merged(_ here: [Line], _ there: [Line]) -> [Line] {
        guard !here.isEmpty else { return there }
        var best = Array(repeating: Array(repeating: 0, count: there.count + 1), count: here.count + 1)
        for i in here.indices.reversed() {
            for j in there.indices.reversed() {
                best[i][j] = max(best[i + 1][j], best[i][j + 1], same(here[i], there[j]) ? best[i + 1][j + 1] + 1 : 0)
            }
        }
        var out: [Line] = [], i = 0, j = 0
        while i < here.count || j < there.count {
            if i < here.count, j < there.count, same(here[i], there[j]), best[i][j] == best[i + 1][j + 1] + 1 {
                var line = here[i]  // its own id: the line on screen stays the one it was
                if line.who == .agent, there[j].text.count > line.text.count { line.text = there[j].text }
                if line.who == .agent || line.state != .sent { line.state = there[j].state }
                out.append(line)
                (i, j) = (i + 1, j + 1)
            } else if i < here.count, j == there.count || best[i][j] == best[i + 1][j] {
                out.append(here[i])
                i += 1
            } else {
                out.append(there[j])
                j += 1
            }
        }
        return out
    }

    /// The same message, though one side may have only its start: cut by the connection here, or by the gateway, which
    /// shortens a very long one in its record.
    private static func same(_ here: Line, _ there: Line) -> Bool {
        guard here.who == there.who else { return false }
        if here.text == there.text { return true }
        if here.who == .me { return false }
        if here.state == .writing { return there.text.hasPrefix(here.text) }
        return here.text.count > 200 && there.text.count > 200 && here.text.prefix(200) == there.text.prefix(200)
    }

    static func text(_ message: JSONValue?) -> String {
        if let plain = message?["content"]?.string { return plain.trimmingCharacters(in: .whitespacesAndNewlines) }
        return (message?["content"]?.list ?? []).compactMap { part in
            guard part["type"]?.string == "text", let text = part["text"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return nil }
            return text
        }.joined(separator: "\n\n")
    }
}
