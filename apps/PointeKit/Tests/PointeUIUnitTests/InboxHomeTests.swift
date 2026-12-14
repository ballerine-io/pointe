import XCTest
@testable import PointeUI

/// The iPhone's home while no call is up (InboxHome.swift, docs/features/inbox.md): the same items the Mac menu and the
/// page list, from the shared InboxModel; the empty state that says where news comes; VoiceOver's words for each card.
final class InboxHomeTests: XCTestCase {
    private func status(_ json: String) -> API.Status {
        try! JSONDecoder().decode(API.Status.self, from: Data(json.utf8))
    }

    func testTheHomeIsTheInboxOnlyWithNoCallAndNothingWrong() {
        let ok = status(#"{"connected": false, "sessions": []}"#)
        XCTAssertTrue(InboxHome.shown(phase: .off, trouble: false, status: ok))
        for phase in [Call.State.connecting, .live, .reconnecting] {
            XCTAssertFalse(InboxHome.shown(phase: phase, trouble: false, status: ok), "\(phase): the call has the screen")
        }
        XCTAssertFalse(InboxHome.shown(phase: .off, trouble: true, status: ok), "a connection problem says how to fix it first")
        XCTAssertFalse(InboxHome.shown(phase: .off, trouble: false, status: nil), "nothing read from the Mac yet")
        let noVoice = status(#"{"connected": false, "sessions": [], "no_voice": {"vendor": "gemini", "line": "Add a voice"}}"#)
        XCTAssertFalse(InboxHome.shown(phase: .off, trouble: false, status: noVoice), "Add a voice comes first")
    }

    func testTheDemoInboxHasEveryKindOfItemTheMacAndThePageShow() throws {
        let demo = try XCTUnwrap(Demo.make(.inbox))
        XCTAssertTrue(demo.noCall, "the home with no call up")
        let inbox = InboxModel.make(demo.status)
        XCTAssertEqual(inbox.needsYou.map(\.trust), [.held, .reported, .reported], "held first, as on every screen")
        XCTAssertEqual(inbox.needsYou.map(\.state), [InboxCopy.needsApproval, InboxCopy.asks, InboxCopy.replied])
        XCTAssertEqual(inbox.needsYou[0].actions, [.deny, .approve])
        XCTAssertNotNil(inbox.needsYou[0].digest, "Approve names the action digest the card shows")
        XCTAssertFalse(inbox.needsYou.dropFirst().contains { $0.actions.contains(.approve) }, "a reported item never says approve")
        XCTAssertEqual(inbox.working, ["billing/main"])
        XCTAssertEqual(demo.inboxDone.count, 2)
        XCTAssertEqual(HandoffsCopy.watchingCount(demo.status), "Watching 2 sessions")
    }

    func testTheEmptyDemoHasNothingThatWaits() throws {
        let demo = try XCTUnwrap(Demo.make(.inboxEmpty))
        XCTAssertTrue(demo.noCall)
        XCTAssertEqual(InboxModel.make(demo.status).needsYou, [])
        XCTAssertEqual(PhoneInboxCopy.empty, "Nothing needs you.")
        XCTAssertEqual(PhoneInboxCopy.emptyWhere(alertsOn: true), "Pointe will tell you here and by notification.")
    }

    func testVoiceOverReadsEachCardWhole_AndEachButtonSaysWhoseItIs() throws {
        let inbox = InboxModel.make(try XCTUnwrap(Demo.make(.inbox)).status)
        let held = inbox.needsYou[0], asked = inbox.needsYou[1]
        XCTAssertTrue(InboxHome.label(held).hasPrefix("\(held.label), Needs approval."), InboxHome.label(held))
        XCTAssertTrue(InboxHome.label(held).contains("What runs: "), InboxHome.label(held))
        XCTAssertTrue(InboxHome.label(asked).contains("Its words: "), InboxHome.label(asked))
        XCTAssertEqual(InboxHome.buttonLabel(.approve, held), "Approve \(held.label)'s request")
        XCTAssertEqual(InboxHome.buttonLabel(.deny, held), "Deny \(held.label)'s request")
        XCTAssertEqual(InboxHome.buttonLabel(.dismiss, asked), "Dismiss, \(asked.label)")
        XCTAssertEqual(InboxHome.buttonLabel(.reply, asked), "Reply, \(asked.label)")
    }

    /// "Nothing has finished since then." flashed before the done list was first read: the list starts unread, with no
    /// section, as one that could not be read.
    func testBeforeTheFirstReadThereIsNoSection() {
        XCTAssertNil(InboxHome.finished(InboxHome.doneBeforeFirstRead))
        XCTAssertEqual(InboxHome.finished([]), [InboxCopy.nothingDone], "read, and empty: said")
    }

    /// A first-run user who tapped Don't Allow read "allow it in Settings, then tap Try again" on the inbox with nothing
    /// to tap: Open Settings lived on the Connect panel, which the inbox covers. The inbox offers the problem's way out:
    /// Open Settings for the microphone, Fix the key for a refused key.
    func testADeniedMicrophoneOffersSettingsOnTheInbox() throws {
        let refusedLine = "The model key was refused."
        XCTAssertEqual(InboxHome.problemAction(shown: ConnectCopy.micDeniedHere, mac: nil, keyRefused: nil), .openSettings)
        XCTAssertEqual(InboxHome.ProblemAction.openSettings.label, "Open Settings")
        let refused = try JSONDecoder().decode(API.KeyRefused.self, from: Data(#"{"vendor": "anthropic", "ears": false}"#.utf8))
        XCTAssertEqual(InboxHome.problemAction(shown: refusedLine, mac: refusedLine, keyRefused: refused), .fixKey("anthropic"))
        XCTAssertEqual(InboxHome.ProblemAction.fixKey("anthropic").label, ConnectCopy.fixKey)
        XCTAssertEqual(InboxHome.problemAction(shown: ConnectCopy.micDeniedHere, mac: refusedLine, keyRefused: refused), .openSettings,
                       "the action of the line shown, not of another problem behind it")
        XCTAssertNil(InboxHome.problemAction(shown: "Not switched to docs.", mac: refusedLine, keyRefused: refused),
                     "a line of the screen's own: no Fix the key under it")
        XCTAssertNil(InboxHome.problemAction(shown: nil, mac: nil, keyRefused: nil))
    }

    func testThePairingScreenSaysWhereToInstallPointeFirst() {
        XCTAssertEqual(PairCopy.install, "Install Pointe on your Mac")
        XCTAssertEqual(PairCopy.installURL.absoluteString, "https://github.com/ballerine-io/pointe#install",
                       "the README's Install (tests/test_app_store.py holds the heading)")
        XCTAssertEqual(PairCopy.setupCommand, "/pointe:setup phone")
        XCTAssertTrue(PairCopy.installNote.hasSuffix(":"), "the command follows on its own line")
    }

    func testThePhonesOwnWordsHaveNoEmDash() {
        for line in [PhoneInboxCopy.empty, PhoneInboxCopy.emptyWhere(alertsOn: true), PhoneInboxCopy.emptyWhere(alertsOn: false),
                     PhoneInboxCopy.turnOnAlerts, PhoneInboxCopy.whatRuns, PairCopy.install, PairCopy.installNote] {
            XCTAssertFalse(line.contains("\u{2014}"), line)
        }
    }
    /// With no call the inbox is the whole screen: a problem drawn under it, on the conversation, was never seen.
    func testTheScreensProblemShowsOnTheInbox() {
        XCTAssertEqual(InboxHome.problemLine(own: nil, screen: "The Mac did not answer."), "The Mac did not answer.")
        XCTAssertEqual(InboxHome.problemLine(own: "Not answered: gone.", screen: "The Mac did not answer."), "Not answered: gone.",
                       "the inbox's own answer first: it is about the card just tapped")
        XCTAssertNil(InboxHome.problemLine(own: nil, screen: nil))
        XCTAssertNil(InboxHome.problemLine(own: nil, screen: ""))
    }

    /// The empty inbox promised notifications that are off until turned on: it says so, with the way to turn them on.
    func testTheEmptyInboxPromisesNotificationsOnlyWhenTheyAreOn() {
        XCTAssertEqual(PhoneInboxCopy.emptyWhere(alertsOn: true), "Pointe will tell you here and by notification.")
        XCTAssertEqual(PhoneInboxCopy.emptyWhere(alertsOn: false), "Pointe will tell you here. Notifications are off.")
        XCTAssertEqual(PhoneInboxCopy.turnOnAlerts, "Turn on notifications")
    }

    /// Reply or Hear it on a call already being placed hung it up (Connect is a toggle), and a switch that failed was
    /// swallowed: the call then went to whichever session was in focus.
    func testReplyDialsOnlyWithNoCallAndAFailedSwitchIsSaid() {
        XCTAssertTrue(InboxHome.dials(phase: .off))
        for phase in [Call.State.connecting, .live, .reconnecting] { XCTAssertFalse(InboxHome.dials(phase: phase), "\(phase)") }
        XCTAssertEqual(PhoneInboxCopy.notSwitched("billing", API.Failure.status(404, "no such session")),
                       "Not switched to billing: no such session.")
        XCTAssertEqual(PhoneInboxCopy.notSwitched("billing", URLError(.timedOut)), AlertCopy.unreachable)
    }

    /// "Done in the last 12 hours" said "nothing done" when the request for it failed: a failure hides the section.
    func testAFailedReadHidesWhatFinishedInsteadOfSayingNothingWasDone() {
        XCTAssertNil(InboxHome.finished(nil), "not read: no section")
        XCTAssertEqual(InboxHome.finished([]), [InboxCopy.nothingDone])
        let one = InboxDone(session: "billing", turns: 1, last_at: 0)
        XCTAssertEqual(InboxHome.finished([one], clock: { _ in "09:20" }), ["billing: \(InboxCopy.finishedAt) 09:20"])
    }
}
