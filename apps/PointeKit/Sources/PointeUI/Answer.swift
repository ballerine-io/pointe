import Foundation
import LocalAuthentication
import Observation
import SwiftUI

// How an answer to a held request ended, and the one way every screen gives one: the iPhone's inbox, the card during a
// call, the Call menu's Approve and Deny with their keys, the Mac menu's inbox, and a notification's actions (which the
// system checks itself: they share the outcome, not the check). Cancelling Face ID once read as an answer that had
// reached the Mac: the request left the inbox though nothing was approved.

/// How an answer ended. Only `accepted` takes the request away.
enum AnswerOutcome: Equatable, Sendable {
    /// The Mac took it.
    case accepted
    /// The person closed the owner check (Face ID, Touch ID, the passcode): nothing was sent.
    case cancelled
    /// Nothing was answered, and why: the owner check did not pass, the Mac said no, or it could not be reached.
    case refused(String)
    /// Another request, or another action under the same one, is there now.
    case changed
    /// It was sent and no reply came: it may have arrived. The request stays until a status has it no more.
    case unconfirmed

    /// How a request to the Mac ended (nil: it was taken).
    init(_ error: Error?) {
        switch error {
        case nil: self = .accepted
        case API.Failure.status(409, let detail)? where detail.lowercased().hasPrefix("that request changed"): self = .changed
        // Pointe took the request and could not say the session got it. Its one 502 covers an answer another machine has
        // not confirmed yet ("it may have"), so none of them is called not answered.
        case API.Failure.status(500..., _)?: self = .unconfirmed
        case API.Failure.status(_, let detail)?:
            let said = detail.prefix(1).uppercased() + detail.dropFirst()
            self = .refused(said.hasSuffix(".") ? "Not answered: \(said)" : "Not answered: \(said).")
        case API.Failure.waiting?: self = .refused(AlertCopy.unreachable)
        case let error as URLError where Self.neverSent.contains(error.code): self = .refused(AlertCopy.unreachable)
        default: self = .unconfirmed
        }
    }

    /// No connection was made, so nothing went out. Any other failure (a timeout, a link that dropped) may come after the
    /// Mac had the answer.
    private static let neverSent: Set<URLError.Code> = [
        .cannotConnectToHost, .cannotFindHost, .dnsLookupFailed, .notConnectedToInternet, .dataNotAllowed,
        .internationalRoamingOff, .callIsActive, .secureConnectionFailed, .serverCertificateUntrusted,
        .serverCertificateHasBadDate, .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid, .badURL, .unsupportedURL,
    ]

    /// What the screen shows; nil when it was taken, which the request leaving says.
    var line: String? {
        switch self {
        case .accepted: nil
        case .cancelled: AnswerCopy.cancelled
        case .refused(let why): why
        case .changed: InboxCopy.changed
        case .unconfirmed: AnswerCopy.unconfirmed
        }
    }

    /// What to say when the request left the status meanwhile, with no card left to say it on. A cancel needs nothing said
    /// then, and an answer that was not confirmed waited for just that.
    var lineWhenGone: String? {
        switch self {
        case .refused, .changed: line
        case .accepted, .cancelled, .unconfirmed: nil
        }
    }

    /// A cancel is the person's own doing: its line is quiet, with no warning, and brings no window forward.
    var quiet: Bool { self == .cancelled }

    /// What VoiceOver says.
    func spoken(allow: Bool) -> String { line ?? (allow ? AnswerCopy.approved : AnswerCopy.denied) }
}

/// The words of an outcome that only the apps have: the page has no owner check (the rest are InboxCopy's).
enum AnswerCopy {
    static let cancelled = "Cancelled. No answer sent."
    static let unconfirmed = "Not confirmed: your answer may have arrived. The request stays here until Pointe says it was answered."
    static let approved = "Approved."
    static let denied = "Denied."
}

/// One screen's answers: the owner check before an Approve, one answer at a time, and what came of it.
@MainActor @Observable
final class AnswerDesk {
    /// What an answer is for: the request's item (InboxItem.id), and the action digest its card showed.
    struct Ask: Equatable {
        let id: String
        let digest: String?

        init(_ item: InboxItem) { (id, digest) = (item.id, item.digest) }
        init(requestId: String?, digest: String?) { (id, self.digest) = (InboxItem.heldId(requestId), digest) }
    }

    /// An answer is under way, from the tap to the Mac's reply: the answers take no other tap.
    private(set) var checking = false
    /// How many the Mac took: the success haptic plays when it moves, and for nothing else.
    private(set) var accepted = 0
    /// Items answered here that the status still lists: out of view.
    private(set) var hidden: Set<String> = []
    private var said: (ask: Ask, outcome: AnswerOutcome)?

    private let owner: (String) async throws -> Bool
    private let announce: @MainActor (String) -> Void

    init(owner: @escaping (String) async throws -> Bool = AnswerDesk.ownerCheck,
         announce: @escaping @MainActor (String) -> Void = AnswerDesk.voiceOver) {
        self.owner = owner
        self.announce = announce
    }

    /// Deny, or Approve after the owner check. A second one while it runs does nothing. `asked`: after the check, whether
    /// the request is still the one shown. `landed` runs once with the outcome, to read the status again: the answers stay
    /// off until it has after an accepted one, whose request may still be on screen, and no longer than needed after others.
    func answer(_ ask: Ask, allow: Bool, reason: String, asked: () -> Bool, send: () async throws -> Void,
                landed: (AnswerOutcome) async -> Void = { _ in }) async {
        guard !checking else { return }
        checking = true
        said = nil
        let outcome = await run(allow: allow, reason: reason, asked: asked, send: send)
        if outcome == .accepted {
            accepted += 1
            hidden.insert(ask.id)
        } else {
            checking = false
        }
        say(outcome, about: ask, allow: allow)
        await landed(outcome)
        if outcome == .accepted { checking = false }
    }

    private func run(allow: Bool, reason: String, asked: () -> Bool, send: () async throws -> Void) async -> AnswerOutcome {
        if allow {
            do {
                guard try await owner(reason) else { return .refused(OwnerCopy.notChecked) }
            } catch { return OwnerCopy.outcome((error as? LAError)?.code) }
            guard asked() else { return .changed }
        }
        do { try await send() } catch { return AnswerOutcome(error) }
        return .accepted
    }

    /// Shown under the request and said once by VoiceOver.
    func say(_ outcome: AnswerOutcome, about ask: Ask, allow: Bool) {
        said = (ask, outcome)
        announce(outcome.spoken(allow: allow))
    }

    /// What the last answer to this request came to. Another action under the same id is another request: of the last
    /// one's lines it has only "it changed".
    func outcome(_ ask: Ask) -> AnswerOutcome? {
        guard let said, said.ask.id == ask.id, said.ask.digest == ask.digest || said.outcome == .changed else { return nil }
        return said.outcome
    }

    /// Taken out of view here by anything but an answer (Dismiss).
    func hide(_ id: String) { hidden.insert(id) }

    /// The items the status lists now: one that left it is hidden no more.
    func follow(_ waiting: [String]) {
        let still = hidden.intersection(waiting)
        if still != hidden { hidden = still }
    }

    /// Face ID, Touch ID, or the passcode or password.
    static func ownerCheck(_ reason: String) async throws -> Bool {
        try await LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)
    }

    /// High priority: the system sheet closing moves VoiceOver's focus, which talks over a plain announcement.
    static func voiceOver(_ line: String) {
        var words = AttributedString(line)
        words.accessibilitySpeechAnnouncementPriority = .high
        AccessibilityNotification.Announcement(words).post()
    }
}

/// What an answer came to, under its buttons; nothing once the Mac took it.
struct AnswerLine: View {
    let outcome: AnswerOutcome?
    let identifier: String

    var body: some View {
        if let outcome, let line = outcome.line {
            Text(line).font(.brand(.caption)).foregroundStyle(outcome.quiet ? Brand.muted : Brand.accent)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier(identifier)
        }
    }
}
