import LocalAuthentication
import PointeKit
import XCTest
@testable import PointeUI

/// How an answer to a held request ends (Answer.swift). Cancelling Face ID on an inbox request took it out of the inbox
/// though nothing was approved, and the card during a call played the success haptic after a cancel and after an answer
/// the Mac refused: both read "no reason given" as "it was answered".
@MainActor
final class AnswerTests: XCTestCase {
    private let changed = API.Failure.status(409, "that request changed: look at it again before you answer")
    private var said: [String] = []
    private var sent = 0

    private func inbox(_ desk: AnswerDesk, request: String = "npm test") throws -> InboxModel {
        let status = try JSONDecoder().decode(API.Status.self, from: Data("""
        {"connected": false, "sessions": [{"name": "api", "working": true, "waiting": true, "request_id": "r1",
          "request": "Bash\\n{\\"command\\": \\"\(request)\\"}", "voice_can_approve": true}],
         "attention": [{"id": "a1", "kind": "permission", "session": "api", "request_id": "r1", "action_digest": "d-\(request)"}]}
        """.utf8))
        return InboxModel.make(status, hidden: desk.hidden)
    }

    private func desk(_ owner: @escaping (String) async throws -> Bool) -> AnswerDesk {
        AnswerDesk(owner: owner, announce: { [unowned self] in said.append($0) })
    }

    /// One answer to the first held request, and the outcome its screen was given.
    @discardableResult
    private func answer(_ desk: AnswerDesk, allow: Bool = true, stillAsked: Bool = true, mac: Error? = nil) async throws -> AnswerOutcome? {
        let item = try XCTUnwrap(inbox(desk).needsYou.first)
        var landed: AnswerOutcome?
        await desk.answer(.init(item), allow: allow, reason: "approve", asked: { stillAsked },
                          send: { self.sent += 1; if let mac { throw mac } }, landed: { landed = $0 })
        return landed
    }

    // MARK: what each ending does to the request, the haptic and the line

    func testACancelKeepsTheRequestSendsNothingAndGivesNoSuccess() async throws {
        for code in [LAError.Code.userCancel, .appCancel, .systemCancel, .userFallback] {
            said = []
            let desk = desk { _ in throw LAError(code) }
            let outcome = try await answer(desk)
            XCTAssertEqual(outcome, .cancelled)
            XCTAssertEqual(try inbox(desk).needsYou.map(\.session), ["api"], "still waiting, so still in the inbox")
            XCTAssertEqual(desk.accepted, 0, "no success haptic")
            XCTAssertEqual(sent, 0, "nothing reached the Mac")
            XCTAssertEqual(desk.outcome(.init(try XCTUnwrap(inbox(desk).needsYou.first)))?.line, "Cancelled. No answer sent.")
            XCTAssertEqual(said, ["Cancelled. No answer sent."], "said once")
        }
    }

    func testAnAcceptedAnswerHidesTheRequestAndGivesSuccessOnce() async throws {
        let desk = desk { _ in true }
        let item = try XCTUnwrap(inbox(desk).needsYou.first)
        let outcome = try await answer(desk)
        XCTAssertEqual(outcome, .accepted)
        XCTAssertEqual(try inbox(desk).needsYou, [], "out of the inbox before the next status drops it")
        XCTAssertEqual(desk.accepted, 1)
        XCTAssertEqual(sent, 1)
        XCTAssertNil(desk.outcome(.init(item))?.line)
        XCTAssertEqual(said, ["Approved."])
        desk.follow([item.id])
        XCTAssertEqual(desk.hidden, [item.id], "still listed: still hidden")
        desk.follow([])
        XCTAssertEqual(desk.hidden, [], "gone from the status: nothing left to hide")
    }

    func testDenyNeedsNoOwnerCheck() async throws {
        let desk = desk { _ in XCTFail("Deny asks nobody"); return false }
        let outcome = try await answer(desk, allow: false)
        XCTAssertEqual(outcome, .accepted)
        XCTAssertEqual(said, ["Denied."])
    }

    func testAnAnswerThatFailedKeepsTheRequestAndGivesNoSuccess() async throws {
        let failures: [(Error, AnswerOutcome)] = [
            (API.Failure.status(409, "that request is no longer pending"), .refused("Not answered: That request is no longer pending.")),
            (API.Failure.status(502, "the answer did not reach the session; answer in its terminal"), .unconfirmed),
            (URLError(.cannotConnectToHost), .refused(AlertCopy.unreachable)),
            (changed, .changed),
            (URLError(.timedOut), .unconfirmed),
            (URLError(.networkConnectionLost), .unconfirmed),
            (API.Failure.status(502, "HTTP 502"), .unconfirmed),
        ]
        for (error, wanted) in failures {
            for allow in [true, false] {
                said = []
                let desk = desk { _ in true }
                let outcome = try await answer(desk, allow: allow, mac: error)
                XCTAssertEqual(outcome, wanted, "\(error)")
                XCTAssertEqual(try inbox(desk).needsYou.map(\.session), ["api"], "\(error)")
                XCTAssertEqual(desk.accepted, 0, "\(error): no success haptic")
                XCTAssertEqual(said, [wanted.line], "\(error): said once")
            }
        }
    }

    func testAnOwnerCheckThatDidNotPassSaysWhyAndSendsNothing() async throws {
        struct Other: Error {}
        let checks: [(Error?, String)] = [(LAError(.authenticationFailed), OwnerCopy.noMatch), (LAError(.passcodeNotSet), OwnerCopy.noPasscode),
                                          (Other(), OwnerCopy.notChecked), (nil, OwnerCopy.notChecked)]
        for (error, why) in checks {
            let desk = desk { _ in if let error { throw error }; return false }
            let outcome = try await answer(desk)
            XCTAssertEqual(outcome, .refused(why))
            XCTAssertEqual(try inbox(desk).needsYou.count, 1)
            XCTAssertEqual(desk.accepted, 0)
        }
        XCTAssertEqual(sent, 0)
    }

    func testARequestThatChangedDuringTheCheckIsNotSent() async throws {
        let desk = desk { _ in true }
        let outcome = try await answer(desk, stillAsked: false)
        XCTAssertEqual(outcome, .changed)
        XCTAssertEqual(outcome?.line, "The request changed. Review it again.")
        XCTAssertEqual(sent, 0)
        XCTAssertEqual(try inbox(desk).needsYou.count, 1)
    }

    /// The same id with another action is another request: "that did not match" was about the last one, "it changed" is
    /// about this one.
    func testOnlyItChangedIsSaidOnTheRequestThatTookThePlace() async throws {
        let refused = desk { _ in throw LAError(.authenticationFailed) }, moved = desk { _ in true }
        try await answer(refused)
        try await answer(moved, mac: changed)
        let first = AnswerDesk.Ask(try XCTUnwrap(inbox(refused).needsYou.first))
        let next = AnswerDesk.Ask(try XCTUnwrap(inbox(refused, request: "rm -rf build").needsYou.first))
        XCTAssertEqual(refused.outcome(first), .refused(OwnerCopy.noMatch))
        XCTAssertNil(refused.outcome(next))
        XCTAssertEqual(moved.outcome(next), .changed)
        XCTAssertEqual(AnswerDesk.Ask(requestId: "r1", digest: "d-npm test"), first, "the card during a call asks about the same request")
    }

    // MARK: one at a time

    func testASecondTapDuringTheCheckIsIgnored() async throws {
        var checks = 0, pass: CheckedContinuation<Bool, Never>?
        let desk = desk { _ in
            checks += 1
            guard checks == 1 else { return true }  // a second check fails the test, and does not hang it
            return await withCheckedContinuation { pass = $0 }
        }
        let first = Task { try await self.answer(desk) }
        while pass == nil { await Task.yield() }
        XCTAssertTrue(desk.checking, "the buttons are off")
        for allow in [true, false] {
            let second = try await answer(desk, allow: allow)
            XCTAssertNil(second, "nothing came of it: it was never given")
        }
        XCTAssertEqual(sent, 0)
        pass?.resume(returning: true)
        let outcome = try await first.value
        XCTAssertEqual(outcome, .accepted)
        XCTAssertEqual([checks, sent, desk.accepted], [1, 1, 1])
        XCTAssertEqual(said, ["Approved."])
        XCTAssertFalse(desk.checking, "and on again")
    }

    /// Reading the status again can take ten seconds when the Mac is away: after a cancel the answers are on at once. After
    /// an accepted one they wait, as its card may still be on screen.
    func testOnlyAnAcceptedAnswerKeepsTheButtonsOffWhileTheStatusIsRead() async throws {
        for (passes, off) in [(true, true), (false, false)] {
            let desk = desk { _ in if passes { return true }; throw LAError(.userCancel) }
            var during: Bool?
            await desk.answer(.init(requestId: "r1", digest: "d"), allow: true, reason: "approve", asked: { true }, send: {},
                              landed: { _ in during = desk.checking })
            XCTAssertEqual(during, off)
            XCTAssertFalse(desk.checking)
        }
    }

    /// A request with no id was sent nowhere, and that read as answered.
    func testARequestWithNoIdIsNotAnswered() async throws {
        let session = try JSONDecoder().decode(API.Session.self, from: Data(#"{"name": "api", "working": true, "waiting": true}"#.utf8))
        let api = Call(link: DaemonLink(local: LocalDaemon(endpoint: { nil }))).api
        do {
            try await api.answer(session, digest: nil, allow: true)
            XCTFail("nothing was sent")
        } catch { XCTAssertEqual(AnswerOutcome(error), .refused("Not answered: That request is no longer pending.")) }
    }

    func testTheNextAnswerTakesTheLastLineAway() async throws {
        var passes = false
        let desk = desk { _ in if passes { return true }; throw LAError(.userCancel) }
        let ask = AnswerDesk.Ask(try XCTUnwrap(inbox(desk).needsYou.first))
        try await answer(desk)
        XCTAssertEqual(desk.outcome(ask), .cancelled)
        passes = true
        try await answer(desk)
        XCTAssertNil(desk.outcome(ask)?.line)
        XCTAssertEqual(desk.accepted, 1)
    }

    // MARK: the words

    func testOnlyARefusalOrAChangeIsSaidOnceTheRequestIsGone() {
        XCTAssertEqual(AnswerOutcome.refused("Not answered: gone.").lineWhenGone, "Not answered: gone.")
        XCTAssertEqual(AnswerOutcome.changed.lineWhenGone, InboxCopy.changed)
        for outcome in [AnswerOutcome.accepted, .cancelled, .unconfirmed] { XCTAssertNil(outcome.lineWhenGone, "\(outcome)") }
        XCTAssertEqual([AnswerOutcome.accepted, .cancelled, .refused("x"), .changed, .unconfirmed].filter(\.quiet), [.cancelled])
        for line in [AnswerCopy.cancelled, AnswerCopy.unconfirmed, AlertCopy.unconfirmed] { XCTAssertFalse(line.contains("\u{2014}"), line) }
    }

    /// Every screen's answer goes through the desk: no other code sends one, checks the owner for one, or plays success.
    func testEveryScreenAnswersThroughTheDesk() throws {
        var sends: [String] = [], haptics: [String] = []
        for file in ["CallView.swift", "InboxHome.swift", "InboxMenu.swift", "MacShell.swift", "Inbox.swift", "Drive.swift"] {
            for line in try Repo.source(file).split(separator: "\n") {
                if line.contains("api.answer(") { sends.append(line.trimmingCharacters(in: .whitespaces)) }
                if line.contains("sensoryFeedback(.success") && file != "Drive.swift" { haptics.append(line.trimmingCharacters(in: .whitespaces)) }
            }
        }
        XCTAssertEqual(sends.count, 3, "the inbox, the card and the Call menu, the Mac menu: \(sends)")
        for line in sends { XCTAssertTrue(line.hasPrefix("send: { if "), line) }
        XCTAssertEqual(haptics, Array(repeating: ".sensoryFeedback(.success, trigger: desk.accepted)", count: 2))
        XCTAssertTrue(try Repo.source("InboxHome.swift").contains(".disabled(item.trust == .held && desk.checking)"))
        XCTAssertTrue(try Repo.source("CallView.swift").contains("act: act).disabled(desk.checking)"))
        XCTAssertTrue(try Repo.source("InboxMenu.swift").contains(".disabled(item.trust == .held && session.inboxDesk.checking)"))
    }
}
