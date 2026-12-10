import SwiftUI

// "Tell me when it's done" (docs/features/handoffs.md, pointe/api/handoffs.py): the watches armed on this Mac, each with
// Stop watching. What a watch told arrives as an inbox item, as every agent reply does. The Mac answers GET /voice/handoffs and
// a screen's cancel on its own loopback listener only, never on the phone's TLS listener: the phone has no list.

extension API {
    /// GET /voice/handoffs, as far as a screen shows it: what is armed. Proposals arm nothing and are not listed here.
    struct Handoffs: Decodable, Equatable {
        var armed: [Armed] = []

        struct Armed: Decodable, Equatable, Identifiable, Sendable {
            let id: String
            /// Pointe's own name for the session, already quoted ("\"shop\"", "\"shop\" (started 14:02)"): shown as it is.
            var said: String? = nil
            var expires_at: Double? = nil
        }

        init(armed: [Armed] = []) { self.armed = armed }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            // An entry this app cannot read is left out, never shown under another name. The Mac's `watching` first; an
            // older Mac's `armed`, which a newer one keeps beside it for older apps.
            func list(_ key: Keys) -> [Armed]? { ((try? c.decodeIfPresent([Tolerant<Armed>].self, forKey: key)) ?? nil)?.compactMap(\.wrappedValue) }
            armed = list(.watching) ?? list(.armed) ?? []
        }

        private enum Keys: String, CodingKey { case watching, armed }

        /// Stop watching names the watch by its id: two sessions can go by one name.
        static func cancelBody(_ watch: Armed) -> [String: String] { ["id": watch.id] }
    }
}

/// The words of the watches ("tell me when it's done"): one name for the feature, watch, Watching and Stop watching, as
/// the page says it; and Pointe's own name for each session, never a title.
enum HandoffsCopy {
    static let stop = "Stop watching"
    static let watchingUnnamed = "Watching a session"
    /// A finished reply the page can send on: where, in the words of the page's own button ("Send billing's reply to…").
    static func sendOnPage(_ session: String) -> String { "On the page: Send \(session)'s reply to…" }
    static let notStopped = "Still watching. Try again, or stop it on the page."

    /// The phone's line: how many sessions are watched, never which (the phone is not a screen for the list).
    static func watchingCount(_ status: API.Status?) -> String? {
        (status?.watching ?? status?.armed).flatMap(watchingCount)
    }

    /// "Watching 2 sessions", under Working on the iPhone's home and in the Mac menu; nil with none.
    static func watchingCount(_ n: Int) -> String? {
        guard n > 0 else { return nil }
        return n == 1 ? "Watching 1 session" : "Watching \(n) sessions"
    }

    static func watching(_ watch: API.Handoffs.Armed) -> String {
        guard let said = watch.said?.trimmingCharacters(in: .whitespacesAndNewlines), !said.isEmpty else { return watchingUnnamed }
        return "Watching \(said)"
    }
}

#if os(macOS)
extension MacSession {
    /// The watches the menu lists: the demo's, or this Mac's own. A paired machine answers this on its TLS listener
    /// with a refusal, so with the call on another machine there is none to show.
    var armedWatches: [API.Handoffs.Armed] {
        (demo?.handoffs?.armed ?? (remote == nil ? handoffs.armed : [])).filter { !watchesCanceled.contains($0.id) }
    }

    /// Read while the menu is open, with "Done since". A Mac without tell (404) has none.
    func handoffsTick() async {
        guard !isDemo, remote == nil else { return }
        handoffs = (try? await call.api.handoffs()) ?? API.Handoffs()
        watchesCanceled = watchesCanceled.intersection(handoffs.armed.map(\.id))  // gone from the Mac: nothing left to hide
    }

    /// Stop watching, a screen's: the Mac stops the watch at once. A refusal says so on the menu's problem line.
    func stopWatching(_ watch: API.Handoffs.Armed) async {
        if isDemo { watchesCanceled.insert(watch.id); return }
        do {
            try await call.api.cancelHandoff(watch)
            watchesCanceled.insert(watch.id)
            inboxProblem = nil
        } catch {
            inboxProblem = InboxProblem(text: HandoffsCopy.notStopped, item: nil)
        }
        await handoffsTick()
    }
}
#endif
