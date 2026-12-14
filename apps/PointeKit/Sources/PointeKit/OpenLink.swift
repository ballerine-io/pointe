import Foundation

/// `pointe://open`: the link a message from a sink carries (pointe/sinks.py LINK, docs/features/alerts.md). Opening the
/// app is all it does: it pairs nothing, enters nothing and answers nothing, so any app or page may open it.
public enum OpenLink {
    public static let host = "open"

    public static func matches(_ url: URL) -> Bool {
        url.scheme?.lowercased() == "pointe" && url.host?.lowercased() == host
    }
}
