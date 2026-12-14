import PointeKit
import XCTest
@testable import PointeUI

/// A direct conversation with an agent on the iPhone and the Mac (docs/features/direct-conversation.md): what the
/// status's `direct` says, the screen's rules, and its words, which are the page's.
@MainActor
final class DirectTests: XCTestCase {
    private func status(_ screen: Demo.Screen, english: Bool = true) throws -> API.Status {
        try XCTUnwrap(Demo.make(screen, english: english), "\(screen) decodes").status
    }

    private func direct(_ json: String) throws -> API.Direct {
        try JSONDecoder().decode(API.Direct.self, from: Data(json.utf8))
    }

    // MARK: the status

    func testTheConversationDecodesAsTheDaemonSendsIt() throws {
        let d = try XCTUnwrap(try status(.direct).direct)
        XCTAssertEqual([d.agent, d.name, d.state, d.pipe_label, d.length], ["mika", "mika", "speaking", "Word for word", "concise"])
        XCTAssertEqual(d.replies.count, 1)
        XCTAssertEqual(d.replies[0].sentences?.map(\.state), ["heard", "speaking", "waiting"])
        XCTAssertEqual(d.caught, API.DirectCaught(kind: "again", said: "again", did: "Said the last reply again"))
        XCTAssertEqual(d.send_instead, "Send to mika instead")
        XCTAssertEqual(d.mine?.text, "What do I have tomorrow morning?")
        XCTAssertEqual(d.adherence, "Followed in 9 of her last 10 replies")
    }

    func testOutsideAConversationAndFromAnOlderMacThereIsNone() throws {
        XCTAssertNil(try status(.call).direct)
        XCTAssertNil(try status(.held).voice_lines)
        let older = try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": true, "sessions": [], "direct": null}"#.utf8))
        XCTAssertNil(older.direct)
    }

    func testAFieldThisAppDoesNotKnowNeverBlanksTheConversationOrTheCall() throws {
        let d = try direct(#"{"agent": "mika", "state": "pondering", "replies": [{"id": "r1", "sentences": "soon"}], "caught": 7, "tomorrow": {"a": 1}}"#)
        XCTAssertEqual(d.name, "mika", "no spoken name sent: the session's")
        XCTAssertEqual(DirectCopy.title(d), "mika, listening", "a state from a newer Mac reads as listening, never as speaking")
        XCTAssertNil(d.caught)
        XCTAssertEqual(d.replies.count, 1)
        let broken = try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": true, "sessions": [], "direct": {"state": "speaking"}, "voice_lines": "none"}"#.utf8))
        XCTAssertNil(broken.direct, "no agent named: no conversation, and the rest of the status still shows")
        XCTAssertNil(broken.voice_lines)
        XCTAssertTrue(broken.connected)
    }

    func testAnAgentsSessionIsMarkedAndTheOthersAreNot() throws {
        let s = try status(.direct)
        XCTAssertEqual(DirectRule.agents(s), ["mika", "luke"], "who Talk to <agent> and the menu bar may offer")
        XCTAssertEqual(DirectRule.agents(try status(.call)), [])
        XCTAssertEqual(DirectRule.agents(nil), [])
        XCTAssertTrue(try Repo.text("pointe/daemon.py").contains(#"**({"is_agent": True} if _is_agent(s) else {})"#), "the daemon's key")
    }

    // MARK: the screen's rules

    func testYourWordsStandAboveTheReplyTheyGotAndLastWhileSheWorksOnThem() throws {
        let speaking = try XCTUnwrap(try status(.direct).direct)
        XCTAssertEqual(DirectRule.items(speaking).map(\.id), ["mine", "reply.r1"], "said at 10, answered at 11")
        let working = try XCTUnwrap(try status(.directWorking).direct)
        XCTAssertEqual(DirectRule.items(working).map(\.id), ["reply.r1", "reply.r2", "mine"], "said at 20, after both: she works on them")
        var none = speaking
        none.mine = nil
        XCTAssertEqual(DirectRule.items(none).map(\.id), ["reply.r1"])
    }

    func testWordsPointeCaughtAreInTheCaughtLineNotAmongYourWordsToHer() throws {
        var d = try XCTUnwrap(try status(.direct).direct)
        d.mine = API.DirectMine(text: "again", at: 12)
        XCTAssertEqual(DirectRule.items(d).map(\.id), ["reply.r1"], "\"again\" was Pointe's to act on: it never reached her")
    }

    func testAReplyThatCameWholeIsShownAsWaitingAndOneWithOnlyAScreenPartSaysNothing() {
        let whole = API.DirectReply(id: "a", text: "On it.", sentences: [])
        XCTAssertEqual(DirectRule.said(whole), [API.DirectSentence(text: "On it.", state: "waiting")])
        let shown = API.DirectReply(id: "b", text: "| a | b |", screen: "| a | b |", sentences: [])
        XCTAssertEqual(DirectRule.said(shown), [], "only a table: nothing of it is said, all of it is on screen")
    }

    func testStopShowsOnlyWhileSheSpeaksOrWorksAndContinueOnlyForACutReply() throws {
        var d = try XCTUnwrap(try status(.direct).direct)
        XCTAssertTrue(DirectRule.showsStop(d) && !DirectRule.showsContinue(d) && DirectRule.showsAgain(d))
        d.state = "listening"
        XCTAssertFalse(DirectRule.showsStop(d), "nothing to stop")
        let working = try XCTUnwrap(try status(.directWorking).direct)
        XCTAssertTrue(DirectRule.showsStop(working) && DirectRule.showsContinue(working))
        var only = working
        only.replies = working.replies.filter { $0.error == true }
        XCTAssertFalse(DirectRule.showsAgain(only), "Pointe's own line is not hers to say again")
    }

    func testTheSentenceBeingSaidIsMarkedForTheEyeAndForVoiceOver() throws {
        let sentences = try XCTUnwrap(try status(.direct).direct?.replies[0].sentences)
        XCTAssertEqual(DirectReplyCard.spoken(sentences),
                       "Three meetings. Being said now: The first is at nine with the team, then a call with Dana at half past ten.")
        let marked = DirectReplyCard.marked(sentences)
        XCTAssertEqual(String(marked.characters), "Three meetings. The first is at nine with the team, then a call with Dana at half past ten.")
        let runs = Array(marked.runs)
        XCTAssertEqual(runs.count, 3, "heard, being said, and waiting each look their own way")
        XCTAssertNotNil(runs[1].underlineStyle, "never by colour alone: the line being said is underlined and heavier")
        XCTAssertNil(runs[0].underlineStyle)
        XCTAssertNotNil(runs[2].foregroundColor, "not heard yet: dimmed")
    }

    func testHebrewRepliesReadFromTheRight() throws {
        let d = try XCTUnwrap(try status(.directRTL, english: false).direct)
        let said = DirectRule.said(d.replies[0]).map(\.text).joined(separator: " ")
        XCTAssertEqual(TextDirection.of(said), .rightToLeft)
        XCTAssertEqual(TextDirection.of(try XCTUnwrap(d.mine?.text)), .rightToLeft)
        XCTAssertEqual(TextDirection.of("09:00  Team sync · 30 min"), .leftToRight, "each line of the screen part in its own direction")
        XCTAssertTrue(DirectCopy.caught("שוב", "Said the last reply again").contains("\u{2068}שוב\u{2069}"), "her word keeps its direction inside our sentence")
    }

    // MARK: the approval, in a conversation

    func testTheAgentsOwnRequestComesFirstAndAScopedYesIsOfferedOnlyWhereTheDaemonAllowsOne() throws {
        let s = try status(.directWorking)
        let waiting = s.sessions.filter(\.waiting)
        XCTAssertEqual(DirectRule.first(waiting, agent: "mika")?.name, "mika")
        XCTAssertEqual(DirectRule.first(waiting, agent: "luke")?.name, "mika", "no request of the agent's: the first that waits")
        let mika = try XCTUnwrap(waiting.first)
        XCTAssertTrue(DirectRule.scopedYesAllowed(mika), "the Mac says a scoped yes may follow")
        var not = mika
        not.scope_allowed = nil
        XCTAssertFalse(DirectRule.scopedYesAllowed(not), "the setting is on, another machine, somebody else's session, or an older Mac")
        let secret = try JSONDecoder().decode(API.Session.self, from: Data(#"{"name": "mika", "working": true, "waiting": true, "request": "x", "request_id": "r", "voice_can_approve": false, "needs": null, "harness": "openclaw", "capabilities": null, "scope_allowed": true}"#.utf8))
        XCTAssertFalse(DirectRule.scopedYesAllowed(secret), "never read out: no spoken yes answers it")
        // The Mac decides, by the rule a spoken scoped yes itself passes; a tap never carries a scope.
        let daemon = try Repo.text("pointe/daemon.py")
        XCTAssertTrue(daemon.contains(#"**({"scope_allowed": True} if s.permission_id and _no_scope_why(s) is None else {}),"#))
        XCTAssertFalse(try Repo.source("API.swift").contains("\"scope\""), "the apps send no scope with an answer")
    }

    func testTheCardSaysPointeAsksAndThatAYesStaysOutOfTheConversation() throws {
        XCTAssertEqual(DirectCopy.asks("mika"), "Pointe asks · mika needs your yes")
        XCTAssertEqual([DirectCopy.no, DirectCopy.yesOnce], ["No", "Yes, once"])
        XCTAssertTrue(DirectCopy.asksNote.contains("Pointe’s voice") && DirectCopy.asksNote.contains("not sent into the conversation"))
        XCTAssertTrue(DirectCopy.yesForSession.contains("say “yes for this session”"))
        // The page's request card says the same in a conversation (ui_direct.html DIRECT_COPY).
        let page = try Repo.text("pointe/ui_direct.html")
        XCTAssertTrue(page.contains("asks: name => `Pointe asks · ${name} needs your yes`"))
        XCTAssertTrue(page.contains("no: '\(DirectCopy.no)', yesOnce: '\(DirectCopy.yesOnce)'"))
        XCTAssertTrue(page.contains("yesForSession: '\(DirectCopy.yesForSession)'"))
        XCTAssertTrue(page.contains("asksNote: '\(DirectCopy.asksNote.replacingOccurrences(of: Surface.tap, with: "tap"))'"))
        XCTAssertTrue(page.contains("asksSecret: '\(DirectCopy.asksSecret.replacingOccurrences(of: Surface.tap, with: "tap"))'"))
    }

    // MARK: the words are the page's

    func testTheWordsAreThePagesWordForWord() throws {
        let page = try Repo.text("pointe/ui_direct.html")
        for (key, words) in [("screen", DirectCopy.screen), ("silenced", DirectCopy.silenced), ("now", DirectCopy.now), ("pointe", DirectCopy.pointe),
                             ("micPtt", DirectCopy.micPtt), ("micAddressed", DirectCopy.micAddressed), ("profile", DirectCopy.profile)] {
            XCTAssertTrue(page.contains("\(key): '\(words)'"), "\(key): \(words)")
        }
        XCTAssertTrue(page.contains("continue: '\(DirectCopy.continue)', again: '\(DirectCopy.again)', stop: '\(DirectCopy.stop)', back: '\(DirectCopy.back)'"))
        XCTAssertTrue(page.contains("dismiss: '\(DirectCopy.dismiss)'"))
        XCTAssertTrue(page.contains("speaking: name => `${name}, speaking`") && DirectCopy.speaking("mika") == "mika, speaking")
        XCTAssertTrue(page.contains("working: name => `${name} is working`") && DirectCopy.working("mika") == "mika is working")
        XCTAssertTrue(page.contains("listening: name => `${name}, listening`") && DirectCopy.listening("mika") == "mika, listening")
        XCTAssertTrue(page.contains("caught: (said, did) => [`Caught by Pointe: “`, said, `”. ${did}.`]"))
        XCTAssertEqual(DirectCopy.caught("stop", "Stopped").replacingOccurrences(of: "\u{2068}", with: "").replacingOccurrences(of: "\u{2069}", with: ""),
                       "Caught by Pointe: “stop”. Stopped.")
        XCTAssertTrue(page.contains("notReached: (what, name, why) => `${what} did not reach ${name}: ${why || 'the Mac did not answer.'}`"))
        XCTAssertEqual(DirectCopy.notReached("Stop", "mika", ""), "Stop did not reach mika: the Mac did not answer.")
        XCTAssertEqual(DirectCopy.notReached("Stop", "mika", "no direct conversation is open"), "Stop did not reach mika: no direct conversation is open")
        XCTAssertTrue(page.contains("mic: name => `The microphone is always on and voice lock is off: talk in the room would reach ${name}, who can act on it.`"))
        XCTAssertEqual(DirectCopy.mic("mika"), "The microphone is always on and voice lock is off: talk in the room would reach mika, who can act on it.")
        XCTAssertTrue(try Repo.text("pointe/daemon.py").contains(#""send_instead": f"Send to {_direct_name(session)} instead""#))
        XCTAssertEqual(DirectCopy.sendInstead("mika"), "Send to mika instead", "the Mac's own line, for a Mac that sent none")
    }

    func testTheTimeSheHasWorkedIsThePages() throws {
        XCTAssertTrue(try Repo.text("pointe/ui_direct.html").contains("return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;"))
        XCTAssertEqual([DirectCopy.elapsed(8.4), DirectCopy.elapsed(72.4)], ["8 s", "1 min 12 s"])
        let working = try XCTUnwrap(try status(.directWorking).direct)
        XCTAssertEqual(DirectCopy.title(working), "mika is working")
        XCTAssertEqual(DirectCopy.subtitle(working), "8 s · using her calendar tool")
        XCTAssertEqual(DirectCopy.subtitle(try XCTUnwrap(try status(.direct).direct)), "", "only while she works")
    }

    func testWhoseWordsACardHoldsIsSaidInWordsNeverByTheVoiceAlone() {
        XCTAssertEqual(DirectCopy.words("mika", refer: "she"), "mika · her words")
        XCTAssertEqual(DirectCopy.words("luke", refer: "he"), "luke · his words")
        XCTAssertEqual(DirectCopy.words("hermes", refer: nil), "hermes · its words")
        XCTAssertEqual(DirectCopy.framework("openclaw"), "OpenClaw")
        XCTAssertEqual(AgentInitial.index("mika"), AgentInitial.index("Mika"), "the same colour for the same name, every launch")
        XCTAssertEqual(Set(["mika", "luke", "hermes"].map(AgentInitial.index)).count, 3, "three agents in one list, three colours")
    }

    func testNoWordOfTheScreenHasAnEmDash() {
        let words = [DirectCopy.screen, DirectCopy.silenced, DirectCopy.empty, DirectCopy.entered("mika"), DirectCopy.asks("mika"), DirectCopy.asksNote,
                     DirectCopy.asksSecret, DirectCopy.yesForSession, DirectCopy.mic("mika"), DirectCopy.backToPointe]
        XCTAssertFalse(words.contains { $0.contains("\u{2014}") })
    }

    // MARK: the demo's buttons, as the Mac would answer them

    func testTheDemosButtonsDoWhatTheMacsDo() throws {
        let start = try status(.direct)
        let stopped = try XCTUnwrap(Demo.after("stop", text: nil, status: start)?.direct)
        XCTAssertEqual(stopped.state, "listening")
        XCTAssertEqual(stopped.replies[0].sentences?.map(\.state), ["heard", "cut", "cut"], "what was not heard stays on screen")
        XCTAssertEqual(stopped.can_continue, true)
        XCTAssertTrue(DirectRule.isCut(stopped.replies[0]), "Continue shows on the reply that was cut")
        XCTAssertFalse(DirectRule.isCut(start.direct!.replies[0]), "not while a sentence of it is being said")
        var after = start
        after.direct = stopped
        let on = try XCTUnwrap(Demo.after("continue", text: nil, status: after)?.direct)
        XCTAssertEqual(on.replies[0].sentences?.map(\.state), ["heard", "speaking", "waiting"], "from the first sentence not heard")
        XCTAssertEqual(on.can_continue, false)
        let sent = try XCTUnwrap(Demo.after("send", text: "again", status: start)?.direct)
        XCTAssertNil(sent.caught)
        XCTAssertEqual(sent.mine?.text, "again", "the caught words go as they were said")
        XCTAssertEqual(sent.state, "working")
        XCTAssertEqual(DirectRule.items(sent).last?.id, "mine")
        let left = try XCTUnwrap(Demo.after("back", text: nil, status: start))
        XCTAssertNil(left.direct)
        XCTAssertEqual(left.mode, "orchestrator")
    }

    func testATapOnAnAgentEntersTheConversationWithIt() throws {
        let entered = try XCTUnwrap(Demo.entering("luke", from: try status(.call)))
        XCTAssertEqual(entered.direct?.agent, "luke")
        XCTAssertEqual(entered.direct?.state, "listening")
        XCTAssertEqual(entered.direct?.replies, [], "nothing is sent on the way in: a turn costs the agent real tokens")
        XCTAssertEqual(entered.active, "luke")
    }

    // MARK: entry from outside the screen

    func testAWishFromOutsideIsKeptUntilTheCallScreenTakesIt() {
        let opener = DirectOpener.shared
        opener.want("mika", .link)
        let first = opener.wanted
        XCTAssertEqual(first?.agent, "mika")
        XCTAssertEqual(first?.source, .link)
        opener.want("mika", .link)
        XCTAssertNotEqual(opener.wanted, first, "the same link twice is two wishes")
        if let first { opener.taken(first) }
        XCTAssertNotNil(opener.wanted, "taking the older one leaves the newer")
        if let now = opener.wanted { opener.taken(now) }
        XCTAssertNil(opener.wanted)
    }

    func testTheCallsStateIsNamedForTheEntryRules() {
        XCTAssertEqual([Call.State.off.phase, Call.State.connecting.phase, Call.State.live.phase, Call.State.reconnecting.phase],
                       [.off, .connecting, .live, .reconnecting])
    }

    func testWhatTheLockScreenShowsIsTheConversationsState() throws {
        let working = try XCTUnwrap(try status(.directWorking).direct)
        XCTAssertEqual(DirectRule.now(working), DirectNow(name: "mika", state: "working", workingFor: 8.4, activity: "using her calendar tool"))
        let state = TalkActivityState.with(DirectRule.now(working), ptt: true, pressOpen: false, talkLabel: TalkStyle.hold.label, needs: 0, mac: "studio")
        XCTAssertEqual([state.title, state.detail, state.talk], ["With mika", "Working · 0:08 · using her calendar tool", "Hold to talk"])
    }

    // MARK: what a voice-only control did (voice_lines.py)

    func testAVoiceOnlyControlsLineDecodesAndIsShownAsTheMacWroteIt() throws {
        let lines = try XCTUnwrap(try status(.direct).voice_lines)
        XCTAssertEqual(lines.count, 1)
        XCTAssertEqual(lines[0].kind, "quiet")
        XCTAssertTrue(lines[0].line.hasPrefix("Keeping billing/main quiet: you asked."))
        let python = try Repo.text("pointe/voice_lines.py")
        XCTAssertTrue(python.contains(#"return (f"Keeping {who} quiet: you asked. {its} finished turns are not read aloud, and wait under ""#), "the demo's line is the daemon's")
        for kind in ["quiet", "busy", "anyway", "relay"] {
            XCTAssertTrue(python.contains("= \"\(kind)\""), kind)
            XCTAssertNotEqual(VoiceLinesStrip.symbol(kind), VoiceLinesStrip.symbol("something new"), "\(kind) has its own picture")
        }
        XCTAssertTrue(try Repo.source("CallView.swift").contains("VoiceLinesStrip(lines: lines)"))
    }
}
