import XCTest
@testable import PointeUI

/// "Tell me when it's done" on the Mac (handoffs.py, GET /voice/handoffs): each armed watch with Cancel, named by
/// Pointe's own name exactly as the Mac sends it (`said`, already quoted), never by a session's title.
final class HandoffsTests: XCTestCase {
    static let view = #"""
    {"armed": [
       {"id": "h1", "source": "s-shop", "name": "Fix checkout", "harness": "claude_code", "armed_at": 1000, "armed_how": "page",
        "expires_at": 44200, "said": "\"shop\""},
       {"id": "h2", "source": "s-api", "name": "api", "harness": "codex", "armed_at": 1100, "armed_how": "voice",
        "expires_at": 44300, "said": "\"api\" (started 14:02)"}],
     "proposals": [{"id": "p1", "source": "s-docs", "name": "docs", "harness": "opencode", "at": 900, "by": "token", "said": "\"docs\""}],
     "outcomes": [], "changed_outside": false}
    """#

    private func view(_ json: String) throws -> API.Handoffs {
        try JSONDecoder().decode(API.Handoffs.self, from: Data(json.utf8))
    }

    func testEachWatchIsNamedByPointesOwnNameAsTheMacSendsIt() throws {
        let armed = try view(Self.view).armed
        XCTAssertEqual(armed.map(\.id), ["h1", "h2"])
        XCTAssertEqual(armed.map(HandoffsCopy.watching), [#"Watching "shop""#, #"Watching "api" (started 14:02)"#])
        XCTAssertFalse(HandoffsCopy.watching(armed[0]).contains("Fix checkout"), "never the session's title")
    }

    func testAProposalIsNotAWatch() throws {
        XCTAssertFalse(try view(Self.view).armed.contains { $0.id == "p1" }, "a command line's proposal arms nothing")
    }

    func testAWatchWithNoNameOfPointesIsNotShownUnderAnotherName() throws {
        let odd = try view(#"{"armed": [{"id": "h9", "source": "s", "name": "Billing title", "said": ""}, {"id": "h8", "source": "s"},"#
                           + #" {"id": 7}], "outcomes": []}"#)
        XCTAssertEqual(odd.armed.map(HandoffsCopy.watching), [HandoffsCopy.watchingUnnamed, HandoffsCopy.watchingUnnamed],
                       "no `said`: Pointe's fixed words, not the title; an entry with no id is left out")
    }

    func testAnOlderMacOrAnEmptyAnswerIsNoWatch() throws {
        XCTAssertEqual(try view("{}").armed, [])
        XCTAssertEqual(try view(#"{"armed": null}"#).armed, [])
    }

    func testStopWatchingIsTheScreensAndNamesTheWatchById() throws {
        XCTAssertEqual(API.Handoffs.cancelBody(try view(Self.view).armed[1]), ["id": "h2"])
        XCTAssertEqual(HandoffsCopy.stop, "Stop watching", "one word for one action, as the page says it")
        XCTAssertEqual(HandoffsCopy.watchingCount(2), "Watching 2 sessions", "one name for the feature: watch, Watching, Stop watching; never Armed")
        XCTAssertEqual(HandoffsCopy.watchingCount(1), "Watching 1 session")
        XCTAssertNil(HandoffsCopy.watchingCount(0), "nothing watched: no line")
    }

    func testTheDemoShowsWatchesAndNeedsNoNetwork() throws {
        let demo = try XCTUnwrap(Demo.make(.armed))
        XCTAssertEqual(demo.handoffs?.armed.map(HandoffsCopy.watching), [#"Watching "shop""#, #"Watching "billing""#])
    }

    /// The Mac names the watches `watching` now (each with `since` and `how`), and keeps `armed` beside them for older
    /// apps: this app reads the new name first, and an older Mac's `armed` still.
    func testTheMacsWatchingIsReadFirstAndAnOlderMacsArmedStill() throws {
        let new = try view(#"""
        {"watching": [{"id": "w1", "source": "s-shop", "name": "Fix checkout", "harness": "claude_code", "since": 1000,
                       "how": "page", "expires_at": 44200, "said": "\"shop\""}],
         "armed": [{"id": "old", "said": "\"stale\""}]}
        """#)
        XCTAssertEqual(new.armed.map(\.id), ["w1"])
        XCTAssertEqual(try view(Self.view).armed.map(\.id), ["h1", "h2"], "an older Mac: armed")
        func status(_ extra: String) throws -> API.Status {
            try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": false, "sessions": []\#(extra)}"#.utf8))
        }
        XCTAssertEqual(HandoffsCopy.watchingCount(try status(#", "watching": 3, "armed": 3"#)), "Watching 3 sessions")
        XCTAssertEqual(HandoffsCopy.watchingCount(try status(#", "watching": 1"#)), "Watching 1 session")
        XCTAssertEqual(HandoffsCopy.watchingCount(try status(#", "armed": 2"#)), "Watching 2 sessions", "an older Mac")
    }

    /// The page's finished card offers "Send billing's reply to…"; the same card on the iPhone and in the Mac menu had
    /// no such button and no word on why. They say where it is, in the page's words.
    func testAFinishedReplyThatCanBeSentOnSaysWhereInThePagesWords() throws {
        func status(gate: String, end: String = "done", others: Bool = true) throws -> API.Status {
            let other = others ? #", {"name": "shop", "working": false, "waiting": false}"# : ""
            let json = #"{"connected": false, "sessions": [{"name": "billing", "working": false, "waiting": false}\#(other)], "#
                + #""attention": [{"id": "tell:o1", "kind": "agent_reply", "session": "billing", "text": "Done.", "body": "Done.", "#
                + #""at": 10, "tell": {"end": "\#(end)", "handoff": "h1", "source": "s1", "name": "billing", "line": "x", "gate": "\#(gate)"}}]}"#
            return try JSONDecoder().decode(API.Status.self, from: Data(json.utf8))
        }
        let item = try XCTUnwrap(InboxModel.make(try status(gate: "send")).needsYou.first)
        XCTAssertEqual(item.note, "On the page: Send billing's reply to…")
        XCTAssertNil(InboxModel.make(try status(gate: "tell_only")).needsYou.first?.note, "the page offers no Send either")
        XCTAssertNil(InboxModel.make(try status(gate: "send", end: "failed")).needsYou.first?.note)
        XCTAssertNil(InboxModel.make(try status(gate: "send", others: false)).needsYou.first?.note, "no other session to send it to")
        let page = try Repo.text("pointe/ui_handoffs.html")
        XCTAssertTrue(page.contains("sendThis: n => [`Send `, n, `'s reply to…`]"), "the page's button says the same")
    }

    /// The phone is not a screen for /voice/handoffs: it shows how many watches there are, from /voice/status `armed`,
    /// and no name.
    func testThePhoneSaysHowManySessionsAreWatchedAndNoName() throws {
        func status(_ armed: String) throws -> API.Status {
            try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": false, "sessions": [], "armed": \#(armed)}"#.utf8))
        }
        XCTAssertEqual(HandoffsCopy.watchingCount(try status("1")), "Watching 1 session")
        XCTAssertEqual(HandoffsCopy.watchingCount(try status("2")), "Watching 2 sessions", "with no call up too")
        for nothing in ["0", "null", "-1", #""2""#, "{}"] {
            XCTAssertNil(HandoffsCopy.watchingCount(try status(nothing)), nothing)
        }
        XCTAssertNil(HandoffsCopy.watchingCount(try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": true, "sessions": []}"#.utf8))),
                     "an older Mac sends no count")
        XCTAssertNil(HandoffsCopy.watchingCount(nil))
        XCTAssertEqual(Demo.make(.armed)?.status.armed, 2, "the demo's count matches its two watches")
    }

    func testTheWordsHaveNoEmDash() throws {
        for line in [HandoffsCopy.watchingCount(2)!, HandoffsCopy.stop, HandoffsCopy.watchingUnnamed, HandoffsCopy.notStopped]
            + (try view(Self.view).armed.map(HandoffsCopy.watching)) {
            XCTAssertFalse(line.contains("\u{2014}"), line)
        }
    }

    // MARK: a watch the voice proposed, confirmed in the apps (the page's card: ui_handoffs.html hoProposalCard)

    private func status(_ extra: String) throws -> API.Status {
        try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": true, "sessions": []\#(extra)}"#.utf8))
    }

    func testAWatchTheVoiceProposedComesInTheStatusAndAnOlderMacSendsNone() throws {
        let got = try status(#", "watch_proposals": [{"id": "p-1", "name": "docs"}, {"id": 7}, {"name": "no id"}]"#)
        XCTAssertEqual(got.watchProposals, [API.WatchProposal(id: "p-1", name: "docs")], "one this app cannot read is left out")
        XCTAssertEqual(try status("").watchProposals, [])
    }

    func testTheCardSaysWhatThePageSays() {
        let p = API.WatchProposal(id: "p-1", name: "docs")
        XCTAssertEqual(HandoffsCopy.aVoice, "A voice on the call")
        XCTAssertEqual(HandoffsCopy.asks(p), "asks Pointe to watch docs")
        XCTAssertEqual(HandoffsCopy.proposalLine("docs"),
                       #"If you say yes, Pointe tells you when "docs" finishes, stops with an error, or gets stuck. Nothing is watched yet."#)
        XCTAssertEqual([HandoffsCopy.watchIt, HandoffsCopy.no], ["Watch it", "No"])
        for line in [HandoffsCopy.asks(p), HandoffsCopy.proposalLine("docs")] { XCTAssertFalse(line.contains("\u{2014}"), line) }
    }

    private func api(_ status: Int, _ reply: String) -> API {
        HubStub.reply = (status, reply); HubStub.bodies = []
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [HubStub.self]
        return API(pairing: Demo.pairing, session: URLSession(configuration: config))
    }

    /// Watch it reads the proposal's one-time code and sends it, as the page's Watch it does; No takes it away.
    func testWatchItAndNoSendThePagesRequests() async throws {
        let p = API.WatchProposal(id: "p-1", name: "docs")
        try await api(200, #"{"p-1": "c0de", "p-other": "x"}"#).answerWatch(p, watch: true)
        XCTAssertEqual(HubStub.bodies.map { $0["path"] as? String }, ["/voice/handoffs/codes", "/voice/handoffs/confirm"])
        XCTAssertEqual(HubStub.bodies.last?["body"] as? [String: String], ["id": "p-1", "code": "c0de"])
        try await api(200, "{}").answerWatch(p, watch: false)
        XCTAssertEqual(HubStub.bodies.map { $0["path"] as? String }, ["/voice/handoffs/drop"])
        XCTAssertEqual(HubStub.bodies.last?["body"] as? [String: String], ["id": "p-1"])
    }

    func testARefusalSaysTheMacsReasonAndNoAnswerSaysSo() {
        XCTAssertEqual(HandoffsCopy.refusal(API.Failure.status(409, "I can only watch that one during a call.")),
                       "I can only watch that one during a call.")
        XCTAssertEqual(HandoffsCopy.refusal(API.Failure.status(403, "")), "Not done: the Mac said 403.")
        XCTAssertEqual(HandoffsCopy.refusal(URLError(.timedOut)), "The Mac did not answer, so nothing changed. Check that Pointe is running there, then try again.")
    }

    /// Watch it and No wait as an approval's Deny and Approve do (TapHold): a tap meant for what stood there is not a yes.
    func testTheCardsButtonsWaitAsAnApprovalsDo() throws {
        let handoffs = try Repo.source("Handoffs.swift")
        let card = try XCTUnwrap(handoffs.range(of: "struct WatchProposalCard: View {"))
        let answers = try XCTUnwrap(handoffs[card.lowerBound...].range(of: "HStack(spacing: 10) {  // No, Watch it"))
        XCTAssertTrue(handoffs[answers.lowerBound...].prefix(1000).contains(".disabled(busy == proposal.id)\n            .modifier(HeldTaps(key: proposal.id))"), "both, together")
        XCTAssertEqual(TapHold.wait, 0.7)
    }

    /// On the call screen, never beside an approval (the page's rule) nor on the road, where nothing is tapped.
    func testTheCallScreenShowsItWhenNoRequestWaits() throws {
        let call = try Repo.source("CallView.swift")
        XCTAssertTrue(call.contains("WatchProposalSlot(proposal: waiting.isEmpty ? status?.watchProposals.first : nil, call: demo == nil ? call : nil)"))
        let slot = try XCTUnwrap(call.range(of: "                watchProposal  // a voice's ask to watch"))
        XCTAssertTrue(call[..<slot.lowerBound].suffix(300).contains("if !driving {"), "not on the road")
        let demo = try XCTUnwrap(Demo.make(.watchProposal))
        XCTAssertEqual(demo.status.watchProposals.first?.name, "docs")
        XCTAssertTrue(demo.status.sessions.allSatisfy { !$0.waiting }, "no request beside it")
    }

}
