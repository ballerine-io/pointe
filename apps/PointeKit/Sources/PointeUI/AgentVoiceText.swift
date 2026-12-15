import Foundation

/// One sentence of an agent's reply as it is said: markdown dropped, code names and file names as words. nil for what
/// cannot be read aloud (code, a table, a link, a secret): the reading stops there, and the rest is shown. The daemon's
/// rule (`_speakable`) for an iPhone with no daemon; a secret is refused by the shapes of readout.py.
enum AgentVoiceText {
    private static let unreadable = [#"```"#, #"https?://|www\."#, #"(?m)^\s*\|.*\|\s*$"#].map(pattern)
    private static let secrets = [
        #"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"#,
        #"\b(?:sk|rk|pk)[-_](?:live|test|ant|proj|or)?[-_]?[A-Za-z0-9_-]{12,}"#,
        #"\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}|\bxox[abprs]-[\w-]{10,}|\bAIza[0-9A-Za-z_-]{30,}"#,
        #"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}|\bglpat-[\w-]{16,}"#,
        #"\bbearer\s+[\w.~+/=-]{6,}"#,
        #"(?:secret|token|passw(?:or)?d|pwd|api[_-]?key|access[_-]?key|private[_-]?key|credential)[\w.-]*[ \t]*(?:=>|:=|[:=])[ \t]*[^\s"'#,;|&]{4,}"#,
        #"(?<!\w)(?:password|passcode|passphrase|secret|token|api key|ה?סיסמ[הא])\s*(?:is|was|:|=|היא|הוא|זה)?\s*(?=[^\s"']*\d)[^\s"']{4,}"#,
    ].map(pattern)
    private static let marks = pattern(#"\*\*|__|(?m)^\s*(?:#{1,6}|[-*•]|\d+[.)])\s+"#)
    private static let code = pattern(#"`([\w./-]{1,80})`"#)
    private static let path = pattern(#"(?<![\w/.@])(?:[\w.-]+/)+[\w-]+(?:\.[A-Za-z]{1,5})?(?![\w/])"#)

    private static func pattern(_ p: String) -> NSRegularExpression {
        try! NSRegularExpression(pattern: p, options: .caseInsensitive)  // a constant of this file: the tests compile each
    }

    static func speakable(_ sentence: String) -> String? {
        guard !(unreadable + secrets).contains(where: { $0.firstMatch(in: sentence, range: whole(sentence)) != nil }) else { return nil }
        var text = marks.stringByReplacingMatches(in: sentence, range: whole(sentence), withTemplate: "")
        text = named(named(text, code, group: 1), path, group: 0)
        text = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return text.contains("`") || !text.contains(where: { $0.isLetter || $0.isNumber }) ? nil : text
    }

    /// Each match as a person says it: the file's name without its folder or extension, underscores as spaces.
    private static func named(_ text: String, _ pattern: NSRegularExpression, group: Int) -> String {
        var out = text
        for match in pattern.matches(in: text, range: whole(text)).reversed() {
            guard let all = Range(match.range, in: text), let name = Range(match.range(at: group), in: text) else { continue }
            let last = text[name].split(separator: "/").last.map(String.init) ?? ""
            let said = last.replacing(/\.[A-Za-z]{1,5}$/, with: "").split(separator: "_").joined(separator: " ")
            out.replaceSubrange(all, with: said)
        }
        return out
    }

    private static func whole(_ text: String) -> NSRange { NSRange(text.startIndex..., in: text) }
}

/// The words of one press, from a recognizer that may start its text again after a pause (Apple's does, on the device):
/// each piece is the text since the last pause, and the pieces before it are kept.
struct AgentVoiceTranscript {
    private var kept: [String] = []
    private var piece = ""
    private var closed = false  // the recognizer said this piece is whole

    var text: String { (kept + [piece]).filter { !$0.isEmpty }.joined(separator: " ") }

    mutating func take(_ text: String, ended: Bool = false) {
        guard !text.isEmpty else { return }
        if !kept.isEmpty, Self.repeats(Self.words(self.text), Self.words(text)) {
            kept = []  // the last result holds every piece again
        } else if !piece.isEmpty, startsAgain(text) {
            kept.append(piece)
        }
        (piece, closed) = (text, ended)
    }

    /// New words after a pause, not a correction of the piece: after one that is whole, a text that is shorter or not
    /// the same words; after one that is not, a text so much shorter that no correction explains it.
    private func startsAgain(_ text: String) -> Bool {
        let old = Self.words(piece), new = Self.words(text)
        return closed ? !Self.repeats(old, new) : new.count * 2 < old.count && new.first != old.first
    }

    /// The old words again, some of them corrected, with more after them or not.
    private static func repeats(_ old: [String], _ new: [String]) -> Bool {
        new.count >= old.count && zip(old, new).filter { $0 == $1 }.count * 2 >= old.count
    }

    private static func words(_ text: String) -> [String] {
        text.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }
}
