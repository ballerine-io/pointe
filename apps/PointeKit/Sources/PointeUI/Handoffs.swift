import SwiftUI

// "Tell me when it's done" (docs/features/handoffs.md, pointe/api/handoffs.py): the watches armed on this Mac, each with
// Stop watching. What a watch told arrives as an inbox item, as every agent reply does. The Mac answers GET /voice/handoffs and
// a screen's cancel on its own loopback listener only, never on the phone's TLS listener: the phone has no list.
// A watch a voice on the call proposed (the voice lock off) shows on the call screen with Watch it and No, the page's
// card in its words; the phone too may answer that one.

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

extension API {
    /// A watch a voice on the call asked for (/voice/status `watch_proposals`): nothing is watched until Watch it.
    /// `name` is the sidebar's, as the page's card shows it.
    struct WatchProposal: Decodable, Equatable, Identifiable, Sendable {
        let id: String
        let name: String
    }
}

extension API.Status {
    /// The voice's proposals this app can read; none from an older Mac.
    var watchProposals: [API.WatchProposal] { (watch_proposals ?? []).compactMap(\.wrappedValue) }
}

/// The words of the watches ("tell me when it's done"): one name for the feature, watch, Watching and Stop watching, as
/// the page says it; and Pointe's own name for each session, never a title.
enum HandoffsCopy {
    static let stop = "Stop watching"
    static let watchingUnnamed = "Watching a session"
    /// A finished reply the page can send on: where, in the words of the page's own button ("Send billing's reply to…").
    static func sendOnPage(_ session: String) -> String { "On the page: Send \(session)'s reply to…" }
    static let notStopped = "Still watching. Try again, or stop it on the page."

    /// A voice's proposal: the page's card says the same (HANDOFFS_COPY in ui_handoffs.html; tests/test_copy_parity.py).
    static let aVoice = "A voice on the call"
    static let asksToWatch = "asks Pointe to watch"
    static let watchIt = "Watch it"
    static let no = "No"
    static func proposalLine(_ n: String) -> String { "If you say yes, Pointe tells you when \"\(n)\" finishes, stops with an error, or gets stuck. Nothing is watched yet." }
    static func asks(_ proposal: API.WatchProposal) -> String { "\(asksToWatch) \(proposal.name)" }
    /// The page's NOT_REACHED.
    static let notReached = "The Mac did not answer, so nothing changed. Check that Pointe is running there, then try again."

    /// A refusal says the Mac's reason; with none, that it answered and refused, never that it did not answer (the page's hoWhy).
    static func refusal(_ error: Error) -> String {
        guard case API.Failure.status(let code, let detail) = error else { return notReached }
        return detail.isEmpty || detail == "HTTP \(code)" ? "Not done: the Mac said \(code)." : detail
    }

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

/// Where the call screen's dock shows a voice's proposal, if any: a view of its own that holds no closure over the call
/// screen and only a reference to its call, so building the dock's frame grows the least (ViewStackTests). `call` is nil
/// in a demo, where an answer only takes the card away.
struct WatchProposalSlot: View {
    let proposal: API.WatchProposal?
    let call: Call?

    var body: some View {
        if let proposal {
            WatchProposalCard(proposal: proposal) { [call] proposal, watch in
                guard let call else { return nil }
                do { try await call.api.answerWatch(proposal, watch: watch) } catch { return HandoffsCopy.refusal(error) }
                return nil
            }
            .transition(.move(edge: .bottom).combined(with: .opacity))
        }
    }
}

/// A voice's ask to watch a session, on the call screen: the page's card (hoProposalCard), its words and its two
/// buttons, which wait as an approval's do. A view of its own, off CallView's chain (ViewStackTests).
struct WatchProposalCard: View {
    let proposal: API.WatchProposal
    /// Nil, or the words of a refusal.
    let answer: (API.WatchProposal, Bool) async -> String?
    // Each by the proposal it is about: another in this one's place starts with none of them, whatever SwiftUI keeps.
    @State private var busy: String?
    @State private var refusal: (id: String, text: String)?
    @State private var answered: String?  // gone at once; the next status has it no more

    var body: some View {
        if answered != proposal.id { card }
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(HandoffsCopy.aVoice).font(.brand(.caption)).foregroundStyle(Brand.muted)
                Text(HandoffsCopy.asks(proposal)).font(.brand(.headline)).accessibilityIdentifier("watchProposalAsks")
            }
            Text(HandoffsCopy.proposalLine(proposal.name)).font(.brand(.subheadline)).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 10) {  // No, Watch it
                Button { act(false) } label: { Text(HandoffsCopy.no).lineLimit(1).frame(maxWidth: .infinity) }
                    .buttonStyle(.brandQuiet).controlSize(.large)
                    .accessibilityLabel("\(HandoffsCopy.no): \(proposal.name)").accessibilityIdentifier("watchProposalNo")
                Button { act(true) } label: { Text(HandoffsCopy.watchIt).lineLimit(1).frame(maxWidth: .infinity) }
                    .buttonStyle(.brandPrimary).controlSize(.large)
                    .accessibilityLabel("\(HandoffsCopy.watchIt): \(proposal.name)").accessibilityIdentifier("watchProposalWatch")
            }
            .disabled(busy == proposal.id)
            .modifier(HeldTaps(key: proposal.id))
            if let refusal, refusal.id == proposal.id {
                Text(refusal.text).font(.brand(.caption)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("watchProposalRefusal")
            }
        }
        .padding(16)
        .background(Brand.card, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Brand.orangeLine, style: StrokeStyle(lineWidth: 1, dash: [5, 4])))
    }

    private func act(_ watch: Bool) {
        let asked = proposal
        busy = asked.id
        refusal = nil
        Task {
            let why = await answer(asked, watch)
            if busy == asked.id { busy = nil }
            if let why { refusal = (asked.id, why) } else { answered = asked.id }
        }
    }
}
