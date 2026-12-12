import Foundation
import SwiftUI

/// Web addresses in a reply, shown as links to tap: the rule the daemon (pointe/links.py) and the page (ui.html
/// `linkParts`) follow, held to it by tests/fixtures/links.json. Only http and https are links; an address is ASCII, so
/// a character outside it ends one and every surface counts its length the same. A markdown link shows its own text;
/// a bare address shows without its scheme, cut to `shownMax`. The voice never reads one out (it says a name).
enum Links {
    static let shownMax = 40

    enum Part: Equatable {
        case text(String)
        /// `label`: a markdown link's own text; `written`: the link as it stands in the text.
        case link(url: String, label: String?, written: String)
    }

    private static let urlChars = Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~:/?#[]@!$&'()*+,;=%".unicodeScalars)
    private static let trailing = Set(".,;:!?'\"*_".unicodeScalars)

    private static func alnum(_ c: Unicode.Scalar) -> Bool {
        ("a"..."z").contains(c) || ("A"..."Z").contains(c) || ("0"..."9").contains(c)
    }

    /// The length of "http://" or "https://" at `i`, any case; 0 when neither starts there.
    private static func scheme(_ s: [Unicode.Scalar], _ i: Int) -> Int {
        for word in ["https://", "http://"] {
            let w = Array(word.unicodeScalars)
            guard i + w.count <= s.count else { continue }
            if zip(s[i..<i + w.count], w).allSatisfy({ a, b in (("A"..."Z").contains(a) ? a.value + 32 : a.value) == b.value }) {
                return w.count
            }
        }
        return 0
    }

    private static func valid(_ u: [Unicode.Scalar]) -> Bool {
        let n = scheme(u, 0)
        return n > 0 && u.count > n && alnum(u[n])
    }

    private static func scan(_ s: [Unicode.Scalar], _ from: Int, stop: Set<Unicode.Scalar> = []) -> Int {
        var i = from
        while i < s.count, urlChars.contains(s[i]), !stop.contains(s[i]) { i += 1 }
        return i
    }

    private static func trimmed(_ url: ArraySlice<Unicode.Scalar>) -> ArraySlice<Unicode.Scalar> {
        var u = url
        func count(_ c: Unicode.Scalar) -> Int { u.filter { $0 == c }.count }
        while let last = u.last {
            if trailing.contains(last) || (last == ")" && count(")") > count("(")) || (last == "]" && count("]") > count("[")) {
                u = u.dropLast()
            } else { break }
        }
        return u
    }

    private static func string<S: Sequence>(_ s: S) -> String where S.Element == Unicode.Scalar {
        var v = String.UnicodeScalarView()
        v.append(contentsOf: s)
        return String(v)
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
                while close < s.count, !"[]\n".unicodeScalars.contains(s[close]) { close += 1 }
                if close + 1 < s.count, s[close] == "]", s[close + 1] == "(" {
                    let end = scan(s, close + 2, stop: ["(", ")"])
                    let url = Array(s[close + 2..<end])
                    if end < s.count, s[end] == ")", valid(url) {
                        let label = string(s[i + 1..<close]).trimmingCharacters(in: .whitespacesAndNewlines)
                        let labelScalars = Array(label.unicodeScalars)
                        flush()
                        out.append(.link(url: string(url), label: label.isEmpty || scheme(labelScalars, 0) > 0 ? nil : label,
                                         written: string(s[i...end])))
                        i = end + 1
                        continue
                    }
                }
            }
            if scheme(s, i) > 0, i == 0 || !alnum(s[i - 1]) {
                let url = trimmed(s[i..<scan(s, i)])
                if valid(Array(url)) {
                    flush()
                    out.append(.link(url: string(url), label: nil, written: string(url)))
                    i += url.count
                    continue
                }
            }
            plain.append(s[i])
            i += 1
        }
        flush()
        return out
    }

    /// What a screen shows for a link: its own text, else its address without the scheme, cut when long.
    static func shown(_ url: String, label: String?) -> String {
        if let label, !label.isEmpty { return label }
        var s = Array(url.unicodeScalars)
        s.removeFirst(scheme(s, 0))
        if s.count >= 4, string(s[0..<4]).lowercased() == "www." { s.removeFirst(4) }
        while s.last == "/" { s.removeLast() }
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
