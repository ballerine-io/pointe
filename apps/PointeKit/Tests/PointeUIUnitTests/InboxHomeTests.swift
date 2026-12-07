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
        XCTAssertEqual(PhoneInboxCopy.emptyWhere, "Pointe will tell you here and by notification.")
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

    func testThePairingScreenSaysWhereToInstallPointeFirst() throws {
        XCTAssertEqual(PairCopy.install, "Install Pointe on your Mac")
        XCTAssertEqual(PairCopy.installURL.absoluteString, "https://github.com/ballerine-io/pointe#install", "the README's Install")
        let readme = try Repo.text("README.md")
        XCTAssertTrue(readme.contains("\n## Install\n"), "the anchor is the README's own heading")
        XCTAssertTrue(PairCopy.installNote.contains("/pointe:setup phone"), PairCopy.installNote)
    }

    func testThePhonesOwnWordsHaveNoEmDash() {
        for line in [PhoneInboxCopy.empty, PhoneInboxCopy.emptyWhere, PhoneInboxCopy.whatRuns, PairCopy.install, PairCopy.installNote] {
            XCTAssertFalse(line.contains("\u{2014}"), line)
        }
    }
}
