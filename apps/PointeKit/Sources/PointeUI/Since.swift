import Foundation

/// The words of "Since you were last here", as the page's SINCE_COPY has them (ui_since.html; tests/test_copy_parity.py).
enum SinceCopy {
    static let title = "Since you were last here"
    static let sent = "You sent"
    static let approved = "You approved"
    static let denied = "denied"
    static let finished = "Finished"
    static let failed = "Failed"
    static let stuck = "Stuck"
    static let loops = "Things you said you would do"
    static let meeting = "from a meeting"
    /// A send whose words are not quoted (the model wrote them): named as speech names it (since.py _sent_sentence).
    static let aMessageTo = "a message to"
}

extension API {
    /// Since you were last here (GET /voice/since, since.home): the parts the page's sinceSection() shows. A missing key
    /// is empty, and an entry this app cannot read is left out. Every session name in it is Pointe's own.
    struct Since: Decodable, Equatable {
        var since_label = ""
        var sent: [Sent] = []
        var meeting_sends = 0
        var approved: [Approved] = []
        var finished: [String] = []
        var failed: [String] = []
        var stuck: [Stuck] = []
        var loops: [Loop] = []

        struct Sent: Decodable, Equatable { let to: [String]; var words: String? = nil }
        struct Approved: Decodable, Equatable { let session: String; let allow: Int; var deny: Int? = nil }
        struct Stuck: Decodable, Equatable { let why: String }
        struct Loop: Decodable, Equatable { let session: String; let label: String; var by: String? = nil }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            func list<T: Decodable & Equatable>(_ key: Keys) -> [T] {
                ((try? c.decodeIfPresent([Tolerant<T>].self, forKey: key)) ?? nil)?.compactMap { $0.wrappedValue } ?? []
            }
            since_label = ((try? c.decodeIfPresent(String.self, forKey: .since_label)) ?? nil) ?? ""
            meeting_sends = ((try? c.decodeIfPresent(Int.self, forKey: .meeting_sends)) ?? nil) ?? 0
            sent = list(.sent)
            approved = list(.approved)
            finished = list(.finished)
            failed = list(.failed)
            stuck = list(.stuck)
            loops = list(.loops)
        }

        private enum Keys: String, CodingKey { case since_label, sent, meeting_sends, approved, finished, failed, stuck, loops }

        /// The section's title, as the page's.
        var title: String { since_label.isEmpty ? SinceCopy.title : "\(SinceCopy.title) (\(since_label))" }

        /// The page's lines, in its order and words. Empty when there is nothing to show: the section is not drawn. An
        /// empty value is left out, as the page leaves out one that is falsy. Each value is isolated, as the page's <bdi>
        /// isolates it, and cut as the menu's other lines are: a menu neither wraps nor scrolls a line.
        var rows: [String] {
            func given(_ s: String?) -> String? { s?.isEmpty == false ? s : nil }
            func row(_ label: String?, _ value: String) -> String {
                let head = label.map { "\($0): " } ?? ""
                let room = InboxModel.menuLineChars - head.count
                return head + TextDirection.isolated(value.count > room ? String(value.prefix(room)) + "…" : value)
            }
            var rows: [String] = []
            var sent = self.sent.map { x in given(x.words).map { "\(x.to.joined(separator: " and ")) \"\($0)\"" } ?? "\(SinceCopy.aMessageTo) \(x.to.joined(separator: " and "))" }
            if meeting_sends > 0 { sent.append("\(meeting_sends) \(SinceCopy.meeting)") }
            if !sent.isEmpty { rows.append(row(SinceCopy.sent, sent.joined(separator: "; "))) }
            let approved = self.approved.map { a in "\(a.allow) (\(a.session))" + (a.deny.flatMap { $0 != 0 ? ", \(SinceCopy.denied) \($0)" : nil } ?? "") }
            if !approved.isEmpty { rows.append(row(SinceCopy.approved, approved.joined(separator: "; "))) }
            if !finished.isEmpty { rows.append(row(SinceCopy.finished, finished.joined(separator: ", "))) }
            if !failed.isEmpty { rows.append(row(SinceCopy.failed, failed.joined(separator: ", "))) }
            rows += stuck.map { row(SinceCopy.stuck, $0.why) }
            if !loops.isEmpty { rows.append("\(SinceCopy.loops):") }
            rows += loops.map { row(nil, "\($0.label) about \($0.session)" + (given($0.by).map { ", by \($0)" } ?? "")) }
            return rows
        }
    }
}

/// When the Mac menu reads Since you were last here, and what it keeps: read only while the menu is open, never in the
/// demo, and only for this Mac (a paired machine refuses it). Closing the menu clears it, and a read that left before a
/// close lands on nothing. A read that failed keeps what was shown, as "Done since" does; an older Mac (404) has none.
struct SinceMenu {
    private(set) var block: API.Since?
    private var open = false
    private var closes = 0  // names a read: one started before the last close is dropped

    var title: String { block?.title ?? SinceCopy.title }
    var rows: [String] { block?.rows ?? [] }

    mutating func opened() { open = true }

    mutating func closed() {
        open = false
        block = nil
        closes += 1
    }

    /// The read to start now, if one is due. Another machine in use clears what this Mac said.
    mutating func due(demo: Bool, paired: Bool) -> Int? {
        if paired { block = nil }
        return open && !demo && !paired ? closes : nil
    }

    mutating func landed(_ answer: Result<API.Since, Error>, read: Int) {
        guard read == closes else { return }
        switch answer {
        case .success(let since): block = since
        case .failure(API.Failure.status(404, _)): block = nil
        case .failure: break
        }
    }
}
