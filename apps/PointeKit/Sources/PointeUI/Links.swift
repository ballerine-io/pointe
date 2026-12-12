import Foundation
import SwiftUI

/// Web addresses in a reply, shown as links to tap: the rule the daemon (pointe/links.py, which says it in full) and
/// the page (ui.html `linkParts`) follow, held to it by tests/fixtures/links.json. Only http and https are links; an
/// address is ASCII, so every surface counts its length the same. A markdown link shows its own text unless that reads
/// as another site's domain; a bare address shows without its scheme or "user@", cut to `shownMax`. Linear in the
/// text. The voice never reads one out (it says a name).
enum Links {
    static let shownMax = 40

    enum Part: Equatable {
        case text(String)
        /// `label`: a markdown link's own text; `written`: the link as it stands in the text.
        case link(url: String, label: String?, written: String)
    }

    private static let urlChars = Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~:/?#[]@!$&'()*+,;=%".unicodeScalars)
    private static let trailing = Set(".,;:!?'\"*_".unicodeScalars)
    private static let labelSpace = CharacterSet(charactersIn: " \t\r\n\u{0C}\u{0B}")
    private static let schemes: [[Unicode.Scalar]] = [Array("https://".unicodeScalars), Array("http://".unicodeScalars)]

    private static func alnum(_ c: Unicode.Scalar) -> Bool {
        ("a"..."z").contains(c) || ("A"..."Z").contains(c) || ("0"..."9").contains(c)
    }

    /// A character outside ASCII that would carry an address on: a letter, a mark, a digit or a hidden character.
    private static func foreign(_ c: Unicode.Scalar) -> Bool {
        guard !c.isASCII else { return false }
        switch c.properties.generalCategory {
        case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter,
             .nonspacingMark, .spacingMark, .enclosingMark, .decimalNumber, .letterNumber, .otherNumber, .format:
            return true
        default:
            return false
        }
    }

    /// The length of "http://" or "https://" at `i`, any case; 0 when neither starts there.
    private static func scheme(_ s: [Unicode.Scalar], _ i: Int) -> Int {
        guard i < s.count, s[i] == "h" || s[i] == "H" else { return 0 }
        for w in schemes where i + w.count <= s.count {
            var same = true
            for k in 0..<w.count where (("A"..."Z").contains(s[i + k]) ? s[i + k].value + 32 : s[i + k].value) != w[k].value {
                same = false
                break
            }
            if same { return w.count }
        }
        return 0
    }

    private static func valid(_ u: [Unicode.Scalar]) -> Bool {
        let n = scheme(u, 0)
        return n > 0 && u.count > n && alnum(u[n])
    }

    private static func scan(_ s: [Unicode.Scalar], _ from: Int) -> Int {
        var i = from
        while i < s.count, urlChars.contains(s[i]) { i += 1 }
        return i
    }

    private static func markdownEnd(_ s: [Unicode.Scalar], _ from: Int) -> Int? {
        var depth = 0
        var i = from
        while i < s.count, urlChars.contains(s[i]), s[i] != "[", s[i] != "]" {
            if s[i] == "(" { depth += 1 } else if s[i] == ")" {
                if depth == 0 { return i }
                depth -= 1
            }
            i += 1
        }
        return nil
    }

    private static func trimmed(_ url: ArraySlice<Unicode.Scalar>) -> ArraySlice<Unicode.Scalar> {
        var opens = 0, closes = 0, squares = 0, unsquares = 0
        for c in url {
            switch c {
            case "(": opens += 1
            case ")": closes += 1
            case "[": squares += 1
            case "]": unsquares += 1
            default: break
            }
        }
        var u = url
        while let last = u.last {
            if trailing.contains(last) {
            } else if last == ")", closes > opens {
                closes -= 1
            } else if last == "]", unsquares > squares {
                unsquares -= 1
            } else { break }
            u = u.dropLast()
        }
        return u
    }

    private static func string<S: Sequence>(_ s: S) -> String where S.Element == Unicode.Scalar {
        var v = String.UnicodeScalarView()
        v.append(contentsOf: s)
        return String(v)
    }

    static func host(_ url: String) -> String {
        var s = Array(url.unicodeScalars)
        s.removeFirst(scheme(s, 0))
        if let stop = s.firstIndex(where: { $0 == "/" || $0 == "?" || $0 == "#" }) { s = Array(s[..<stop]) }
        if let at = s.lastIndex(of: "@") { s = Array(s[(at + 1)...]) }
        if let colon = s.firstIndex(of: ":") { s = Array(s[..<colon]) }
        let h = string(s).lowercased()
        return h.hasPrefix("www.") ? String(h.dropFirst(4)) : h
    }

    /// A markdown link's text as its name: not when it is empty, an address, or another site's domain.
    private static func label(_ raw: String, url: String) -> String? {
        let label = raw.trimmingCharacters(in: labelSpace)
        guard !label.isEmpty, scheme(Array(label.unicodeScalars), 0) == 0 else { return nil }
        var domain = String(label.lowercased().unicodeScalars.prefix { ("a"..."z").contains($0) || ("0"..."9").contains($0) || $0 == "." || $0 == "-" }.map(Character.init))
        while domain.hasSuffix(".") { domain.removeLast() }
        if domain.hasPrefix("www.") { domain = String(domain.dropFirst(4)) }
        if domain.wholeMatch(of: /[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z][a-z0-9-]+/) != nil {
            let h = host(url)
            if h != domain && !h.hasSuffix("." + domain) { return nil }
        }
        return label
    }

    static func parts(_ text: String) -> [Part] {
        let s = Array(text.unicodeScalars)
        var out: [Part] = []
        var plain: [Unicode.Scalar] = []
        func flush() { if !plain.isEmpty { out.append(.text(string(plain))); plain.removeAll() } }
        var i = 0
        while i < s.count {
            if s[i] == "[" {
                var close = i + 1
                while close < s.count, s[close] != "[", s[close] != "]", s[close] != "\n" { close += 1 }
                if close + 1 < s.count, s[close] == "]", s[close + 1] == "(", let end = markdownEnd(s, close + 2) {
                    let url = Array(s[close + 2..<end])
                    if valid(url) {
                        let address = string(url)
                        flush()
                        out.append(.link(url: address, label: label(string(s[i + 1..<close]), url: address), written: string(s[i...end])))
                        i = end + 1
                        continue
                    }
                }
            }
            if scheme(s, i) > 0, i == 0 || !alnum(s[i - 1]) {
                let end = scan(s, i)
                let url = trimmed(s[i..<end])
                if valid(Array(url)), !(end < s.count && foreign(s[end])) {
                    flush()
                    out.append(.link(url: string(url), label: nil, written: string(url)))
                    i += url.count
                } else {
                    plain.append(contentsOf: s[i..<end])  // no link starts inside it either: each character is looked at once
                    i = end
                }
                continue
            }
            plain.append(s[i])
            i += 1
        }
        flush()
        return out
    }

    /// What a screen shows for a link: its own text, else its address without the scheme or a "user@" (which can pass
    /// for another host), cut when long.
    static func shown(_ url: String, label: String?) -> String {
        if let label, !label.isEmpty { return label }
        var s = Array(url.unicodeScalars)
        s.removeFirst(scheme(s, 0))
        let authority = s.firstIndex(where: { $0 == "/" || $0 == "?" || $0 == "#" }) ?? s.count
        if let at = s[..<authority].lastIndex(of: "@") { s = Array(s[(at + 1)...]) }
        if s.count >= 4, string(s[0..<4]).lowercased() == "www." { s.removeFirst(4) }
        while s.last == "/" { s.removeLast() }
        if s.isEmpty { s = Array(url.unicodeScalars) }
        return s.count <= shownMax ? string(s) : string(s[0..<shownMax - 1]) + "…"
    }

    /// Only a web page opens from a reply: http or https with a host, never javascript:, file: or an app's own scheme.
    static func opens(_ url: URL) -> Bool {
        guard let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" else { return false }
        return !(url.host() ?? "").isEmpty
    }

    /// The reply's words with each link tappable (an AttributedString link, which the system opens in the browser) and
    /// shown by `shown`. Text that holds no address is the same plain text it always was.
    static func attributed(_ text: String) -> AttributedString {
        guard text.contains("://") else { return AttributedString(text) }
        var out = AttributedString()
        for part in parts(text) {
            switch part {
            case .text(let words):
                out.append(AttributedString(words))
            case .link(let address, let label, let written):
                guard let url = URL(string: address), opens(url) else {
                    out.append(AttributedString(written))
                    continue
                }
                var piece = AttributedString(shown(address, label: label))
                piece.link = url
                out.append(piece)
            }
        }
        return out
    }

    /// A reply's text for a `Text`: links tappable when it has any. A plain `Text`, so a bubble's view stays as small.
    static func text(_ words: String) -> Text {
        words.contains("://") ? Text(attributed(words)) : Text(words)
    }

    /// The last check before a tapped link leaves the app: a web page goes to the browser, anything else nowhere.
    static var openAction: OpenURLAction { OpenURLAction { url in opens(url) ? .systemAction : .discarded } }
}
