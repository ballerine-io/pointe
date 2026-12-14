import XCTest
@testable import PointeUI

/// A side chat between two sessions: what the Mac sends decodes (and what an older Mac does not send leaves the status
/// whole), the words every screen shows, which buttons each state offers, and what the app sends.
final class SideChatTests: XCTestCase {
    private func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
        return try Data(contentsOf: url)
    }

    private func status(_ json: String) throws -> API.Status { try JSONDecoder().decode(API.Status.self, from: Data(json.utf8)) }

    private func chat(_ json: String) throws -> API.SideChat { try JSONDecoder().decode(API.SideChat.self, from: Data(json.utf8)) }

    private let utc = TimeZone(identifier: "UTC")!

    // MARK: what the Mac sends

    func testTheStatusCarriesTheChatAndItsReadBack() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: fixture("status-side-chat"))
        let chat = try XCTUnwrap(status.side_chat)
        XCTAssertEqual(chat.id, "a1b2")
        XCTAssertEqual(chat.phase, .running)
        XCTAssertEqual(chat.sessions, ["billing", "shop"])
        XCTAssertEqual(chat.topic, "the retry contract for failed charges")
        XCTAssertEqual([chat.n, chat.of], [3, 6])
        XCTAssertEqual(chat.secs_left, 250)
        XCTAssertEqual(chat.turn, "billing")
        XCTAssertEqual(chat.last.map(\.n), [2, 3])
        XCTAssertEqual(chat.last.map(\.from), ["billing", "shop"])
        XCTAssertTrue(chat.messages.isEmpty, "the status has the last two only")
        let pending = try XCTUnwrap(status.side_chat_pending)
        XCTAssertEqual(pending.id, "p9")
        XCTAssertEqual(pending.line, "Side chat, 4 more messages, up to 10 in all. Start?")
        XCTAssertEqual(pending.expires_in, 41)
        XCTAssertTrue(pending.extends)
        XCTAssertEqual(status.voice_lines?.first?.kind, "side_chat", "a voice line of the new kind still decodes")
    }

    func testAStatusFromAnOlderMacHasNoSideChat() throws {
        for name in ["status-busy", "status-daemon", "status-empty"] {
            let old = try JSONDecoder().decode(API.Status.self, from: fixture(name))
            XCTAssertNil(old.side_chat, name)
            XCTAssertNil(old.side_chat_pending, name)
        }
        let bare = try status(#"{"connected": true, "sessions": []}"#)
        XCTAssertNil(bare.side_chat)
        XCTAssertNil(bare.side_chat_pending)
        let none = try status(#"{"connected": true, "sessions": [], "side_chat": null, "side_chat_pending": null}"#)
        XCTAssertNil(none.side_chat)
    }

    func testASideChatInAShapeThisAppDoesNotKnowLeavesTheStatusWhole() throws {
        let odd = try status(#"""
        {"connected": true, "sessions": [{"name": "billing", "working": true, "waiting": false}],
         "side_chat": "running", "side_chat_pending": {"line": "no id"}}
        """#)
        XCTAssertNil(odd.side_chat, "a string where a chat should be")
        XCTAssertNil(odd.side_chat_pending, "a read-back with no id answers nothing")
        XCTAssertEqual(odd.sessions.map(\.name), ["billing"], "the rest of the status still shows")
        let fields = try chat(#"{"id": "x", "n": "three", "of": 6, "sessions": "billing", "secs_left": "soon", "last": 5}"#)
        XCTAssertEqual([fields.n, fields.of], [0, 6], "a field in another form is dropped, never the chat")
        XCTAssertEqual(fields.sessions, [])
        XCTAssertNil(fields.secs_left)
        XCTAssertEqual(fields.last, [])
    }

    func testAStateThisAppDoesNotKnowReadsAsRunningWithOnlyStop() throws {
        let later = try chat(#"{"id": "x", "state": "negotiating", "sessions": ["billing", "shop"], "n": 2, "of": 6}"#)
        XCTAssertEqual(later.phase, .other)
        XCTAssertEqual(SideChatCopy.strip(later), "Side chat: billing and shop · 2 of 6 · working")
        XCTAssertEqual(SideChatRule.buttons(later), [.stop])
        XCTAssertEqual(try chat(#"{"id": "x"}"#).phase, .running, "no state at all: running")
    }

    func testTheTranscriptIsTheStatusesChatWithItsMessages() throws {
        let page = try XCTUnwrap(try JSONDecoder().decode(API.SideChatAnswer.self, from: fixture("side-chat")).chat)
        XCTAssertEqual(page.id, "a1b2")
        XCTAssertEqual(page.phase, .waitingYes)
        XCTAssertEqual(page.sessions, ["billing", "shop"])
        XCTAssertEqual([page.n, page.of], [4, 6])
        XCTAssertEqual(page.started_at, 1700000500, "the page's `at` is when it started")
        XCTAssertNil(page.ended_at)
        XCTAssertEqual(page.messages.map(\.n), [1, 2, 3, 4], "a message in another shape, or with no number, is left out")
        let opening = page.messages[0]
        XCTAssertEqual(opening.from, "")
        XCTAssertEqual(SideChatCopy.sender(opening), "Pointe", "the opening is Pointe's own frame around the topic")
        XCTAssertEqual(page.messages[1].hidden, 2)
        XCTAssertTrue(page.messages[2].cut)
        let waits = page.messages[3]
        XCTAssertEqual(waits.state, "waits_yes")
        XCTAssertEqual(waits.line, "billing's reply to shop has words that ask for an approval. Send it?")
        XCTAssertEqual(page.messages[1].to, "shop")
    }

    func testBothNamesForWhenItStartedAndEndedDecode() throws {
        let page = try chat(#"{"id": "x", "at": 100, "ended": 700}"#)
        XCTAssertEqual([page.started_at, page.ended_at], [100, 700])
        let status = try chat(#"{"id": "x", "started_at": 200, "ended_at": 900, "at": 100, "ended": 700}"#)
        XCTAssertEqual([status.started_at, status.ended_at], [200, 900], "the longer names win")
    }

    func testTheIndexHasTheCurrentChatTheReadBackAndTheLastSeven() throws {
        let page = try JSONDecoder().decode(API.SideChatPage.self, from: Data(#"""
        {"current": null, "pending": {"id": "p1", "line": "Side chat. Start?", "expires_in": 30},
         "history": [{"id": "old", "state": "ended", "at": 100, "ended": 200, "bottom_line": "Nothing agreed."},
                     {"id": "new", "state": "ended", "at": 300, "ended": 400},
                     {"state": "ended"}]}
        """#.utf8))
        XCTAssertNil(page.current)
        XCTAssertEqual(page.pending?.id, "p1")
        XCTAssertFalse(page.pending?.extends ?? true)
        XCTAssertEqual(page.history.map(\.id), ["old", "new"], "a summary with no id is left out")
        XCTAssertEqual(SideChatRule.latest(page)?.id, "new")
        var running = page
        running.current = try chat(#"{"id": "now"}"#)
        XCTAssertEqual(SideChatRule.latest(running)?.id, "now", "the running one first")
        let unordered = try JSONDecoder().decode(API.SideChatPage.self, from: Data(#"{"history": [{"id": "b", "at": 9}, {"id": "a", "at": 3}]}"#.utf8))
        XCTAssertEqual(SideChatRule.latest(unordered)?.id, "b", "by when it started, not by place")
        XCTAssertNil(SideChatRule.latest(try JSONDecoder().decode(API.SideChatPage.self, from: Data("{}".utf8))))
    }

    // MARK: the words

    func testTheStripTheHeaderAndTheTopicSayWhatThePageSays() throws {
        let running = try XCTUnwrap(try JSONDecoder().decode(API.Status.self, from: fixture("status-side-chat")).side_chat)
        XCTAssertEqual(SideChatCopy.strip(running), "Side chat: billing and shop · 3 of 6 · working")
        XCTAssertEqual(SideChatCopy.counters(running), "message 3 of 6 · 4:10 left")
        XCTAssertEqual(SideChatCopy.about(running), "billing and shop, about: the retry contract for failed charges")
        XCTAssertEqual(SideChatRule.writing(running), "billing")
        XCTAssertEqual(SideChatCopy.writing("billing"), "billing is writing…")
        XCTAssertEqual(SideChatCopy.bubble(running), "Side chat: 3 of 6")
        let paused = try chat(#"{"id": "x", "state": "paused", "sessions": ["billing", "shop"], "n": 3, "of": 6, "turn": "shop", "why": "Side chat paused: you spoke to shop."}"#)
        XCTAssertEqual(SideChatCopy.strip(paused), "Side chat: billing and shop · 3 of 6 · paused")
        XCTAssertNil(SideChatRule.writing(paused), "nobody writes in a paused chat")
        XCTAssertEqual(SideChatCopy.strip(try chat(#"{"id": "x", "state": "waiting_user", "sessions": ["billing", "shop"], "n": 3, "of": 6}"#)),
                       "Side chat: billing and shop · 3 of 6 · needs you")
        XCTAssertEqual(SideChatCopy.strip(try chat(#"{"id": "x", "state": "waiting_yes", "sessions": ["billing", "shop"], "n": 4, "of": 6}"#)),
                       "Side chat: billing and shop · 4 of 6 · waiting for your yes")
        let noClock = try chat(#"{"id": "x", "sessions": ["billing", "shop"], "n": 1, "of": 12}"#)
        XCTAssertEqual(SideChatCopy.counters(noClock), "message 1 of 12")
        XCTAssertEqual(SideChatCopy.about(try chat(#"{"id": "x", "sessions": ["billing", "shop"]}"#)), "billing and shop")
    }

    /// The Mac's bubble says how far a chat is while it is on, and the Call menu's Stop Side Chat is there only then.
    func testTheBubbleSaysHowFarWhileItIsOn() throws {
        XCTAssertEqual(SideChatCopy.bubbleLine(try chat(#"{"id": "x", "state": "running", "n": 3, "of": 6}"#)), "Side chat: 3 of 6")
        XCTAssertEqual(SideChatCopy.bubbleLine(try chat(#"{"id": "x", "state": "paused", "n": 3, "of": 6}"#)), "Side chat: 3 of 6")
        XCTAssertNil(SideChatCopy.bubbleLine(try chat(#"{"id": "x", "state": "ended", "n": 5, "of": 6}"#)))
        XCTAssertNil(SideChatCopy.bubbleLine(nil))
        let call = try Repo.source("CallView.swift")
        XCTAssertTrue(call.contains("case .sideChat: sideChatAsk = .open") && call.contains("case .stopSideChat: sideChatAsk = .stop"),
                      "the Call menu's two items reach the slot")
    }

    func testTheTimeLeftIsMinutesAndSeconds() {
        XCTAssertEqual(SideChatCopy.left(250), "4:10")
        XCTAssertEqual(SideChatCopy.left(65), "1:05")
        XCTAssertEqual(SideChatCopy.left(0), "0:00")
        XCTAssertEqual(SideChatCopy.left(-3), "0:00", "never below nothing")
        XCTAssertEqual(SideChatCopy.left(1799.6), "30:00", "rounded as the Mac rounds")
    }

    func testAnEndedChatSaysWhenAndWhyAndHasNoCounters() throws {
        // 1700001000 is 22:30 UTC
        let fromPage = try chat(#"{"id": "x", "state": "ended", "why": "done", "line": "billing said it is done.", "ended": 1700001000, "n": 5, "of": 6, "sessions": ["billing", "shop"]}"#)
        XCTAssertEqual(SideChatCopy.endedLine(fromPage, twelveHour: false, timeZone: utc), "ended 22:30: billing said it is done.",
                       "the page's line is the words; its `why` is the reason's key")
        let fromStatus = try chat(#"{"id": "x", "state": "ended", "why": "They used all 6 messages."}"#)
        XCTAssertEqual(SideChatCopy.endedLine(fromStatus, twelveHour: false, timeZone: utc), "ended: They used all 6 messages.")
        XCTAssertEqual(SideChatCopy.endedLine(try chat(#"{"id": "x", "state": "ended", "ended_at": 1700001000}"#), twelveHour: true, timeZone: utc),
                       "ended 10:30 PM")
        XCTAssertNil(SideChatCopy.counters(fromPage), "an ended chat counts nothing down")
        XCTAssertEqual(SideChatCopy.strip(fromPage), "Side chat: billing and shop · 5 of 6 · ended")
        XCTAssertNil(SideChatRule.writing(fromPage))
        XCTAssertEqual(SideChatCopy.transcript(5), "Transcript (5 messages)")
        XCTAssertEqual(SideChatCopy.transcript(1), "Transcript (1 message)")
    }

    func testEachMessageIsSaidWithItsSenderAndTime() throws {
        let page = try XCTUnwrap(try JSONDecoder().decode(API.SideChatAnswer.self, from: fixture("side-chat")).chat)
        let shop = page.messages[2]
        // 1700000580 is 22:23 UTC
        XCTAssertEqual(SideChatCopy.spoken(shop, twelveHour: false, timeZone: utc),
                       "shop, 22:23: Accepted.\\u2061 The key goes in the Idempotency-Key header.")
        let bare = try JSONDecoder().decode(API.SideChatMessage.self, from: Data(#"{"n": 9, "from": "billing", "text": "Done."}"#.utf8))
        XCTAssertEqual(SideChatCopy.spoken(bare, twelveHour: false, timeZone: utc), "billing: Done.")
        XCTAssertEqual(bare.state, "sent")
    }

    // MARK: the rules

    func testEachStateOffersItsButtons() throws {
        func buttons(_ state: String, erased: Bool = false) throws -> [SideChatRule.Button] {
            SideChatRule.buttons(try chat(#"{"id": "x", "state": "\#(state)", "erased": \#(erased)}"#))
        }
        XCTAssertEqual(try buttons("running"), [.stop, .pause, .tell])
        XCTAssertEqual(try buttons("paused"), [.stop, .continue, .tell])
        XCTAssertEqual(try buttons("waiting_user"), [.stop, .continue, .tell])
        XCTAssertEqual(try buttons("waiting_yes"), [.stop], "the yes is spoken: a tap here could not give it")
        XCTAssertEqual(try buttons("ended"), Surface.isMac ? [.erase] : [], "Erase is the page's and the Mac's, not the phone's")
        XCTAssertEqual(try buttons("ended", erased: true), [], "nothing left to erase")
        XCTAssertEqual(try buttons("something new"), [.stop])
    }

    func testAMessageShowsItsFirst1500CharactersWithShowAll() {
        let long = String(repeating: "a", count: 1_501)
        let cut = SideChatRule.preview(long, all: false)
        XCTAssertTrue(cut.cut)
        XCTAssertEqual(cut.text, String(repeating: "a", count: 1_500) + "…")
        XCTAssertEqual(SideChatRule.preview(long, all: true).text, long, "Show all shows it whole")
        XCTAssertFalse(SideChatRule.preview(long, all: true).cut)
        let exact = String(repeating: "b", count: 1_500)
        XCTAssertEqual(SideChatRule.preview(exact, all: false).text, exact)
        XCTAssertFalse(SideChatRule.preview(exact, all: false).cut)
    }

    func testAFormatCharacterThatRemainsIsShownAsItsCode() {
        XCTAssertEqual(SideChatRule.visible("go\u{2061}on"), "go\\u2061on")
        XCTAssertEqual(SideChatRule.visible("a\u{E0001}b"), "a\\uE0001b")
        XCTAssertEqual(SideChatRule.visible("plain words"), "plain words")
        XCTAssertEqual(SideChatRule.visible("👩‍💻 שלום"), "👩‍💻 שלום", "a joiner the Mac keeps on purpose, inside an emoji, stays as it is")
        XCTAssertEqual(SideChatRule.visible("x\u{200D}\u{200D}y"), "x\u{200D}\u{200D}y", "the Mac removes a run of joiners before this")
    }

    func testCodeFencesAreDrawnAsCode() {
        XCTAssertEqual(SideChatRule.parts("Take this:\n```swift\nlet key = 1\nlet b = 2\n```\nThen ship."),
                       [.words("Take this:"), .code("let key = 1\nlet b = 2"), .words("Then ship.")])
        XCTAssertEqual(SideChatRule.parts("no code here"), [.words("no code here")])
        XCTAssertEqual(SideChatRule.parts("open:\n```\nrm -rf build"), [.words("open:"), .code("rm -rf build")], "an open fence runs to the end")
        XCTAssertEqual(SideChatRule.parts("```\nonly code\n```"), [.code("only code")])
        XCTAssertEqual(SideChatRule.parts(""), [])
    }

    func testTheTopicIsTheOwnersWordsAtMost300Characters() {
        XCTAssertEqual(SideChatRule.topic("  the retry contract \n"), "the retry contract")
        XCTAssertEqual(SideChatRule.topic(String(repeating: "x", count: 400)).count, 300)
        XCTAssertEqual(SideChatRule.topic("   "), "")
    }

    func testTheReadBacksTapsCountOnly0point7SecondsAfterTheCardIsDrawn() {
        XCTAssertEqual(TapHold.wait, 0.7)
        let drawn = Date(timeIntervalSince1970: 1_000)
        var hold = TapHold()
        hold.answers("p1", now: drawn)
        XCTAssertFalse(hold.ready(drawn.addingTimeInterval(0.69)))
        XCTAssertTrue(hold.ready(drawn.addingTimeInterval(0.7)))
        hold.answers("p2", now: drawn.addingTimeInterval(1))
        XCTAssertFalse(hold.ready(drawn.addingTimeInterval(1.5)), "another read-back in its place waits anew")
    }

    func testTheStripShowsWhileItRunsAndAnEndedChatUntilItsPanelWasOpened() throws {
        let running = try chat(#"{"id": "a", "state": "running"}"#), ended = try chat(#"{"id": "a", "state": "ended"}"#)
        XCTAssertTrue(SideChatRule.showsStrip(running, panelOpen: false, stopped: [], seen: []))
        XCTAssertFalse(SideChatRule.showsStrip(running, panelOpen: true, stopped: [], seen: []), "the panel has Stop too")
        XCTAssertFalse(SideChatRule.showsStrip(running, panelOpen: false, stopped: ["a"], seen: []), "stopped here: gone before the status says so")
        XCTAssertTrue(SideChatRule.showsStrip(ended, panelOpen: false, stopped: ["a"], seen: []), "ended: Open shows Pointe's summary")
        XCTAssertFalse(SideChatRule.showsStrip(ended, panelOpen: false, stopped: [], seen: ["a"]), "read once: it goes")
        XCTAssertFalse(SideChatRule.showsStrip(nil, panelOpen: false, stopped: [], seen: []))
    }

    /// A chat the Mac sends with parts missing reads without empty pieces; a message with no sender is Pointe's.
    func testMissingPartsLeaveNoHolesInTheWords() throws {
        let bare = try chat(#"{"id": "a", "state": "running", "messages": [{"n": 1, "text": "opening"}]}"#)
        XCTAssertEqual(SideChatCopy.strip(bare), "Side chat: working")
        XCTAssertEqual(SideChatCopy.bubble(bare), "Side chat")
        XCTAssertEqual(bare.messages.first?.from, "", "no sender: still shown, as Pointe's")
    }

    func testThePanelKeepsTheMessagesItHasAndAsksForTheRest() throws {
        let first = try chat(#"{"id": "a", "n": 2, "messages": [{"n": 1, "from": "", "text": "open"}, {"n": 2, "from": "billing", "text": "hi"}]}"#)
        let more = try chat(#"{"id": "a", "n": 3, "state": "paused", "messages": [{"n": 3, "from": "shop", "text": "ok"}]}"#)
        let merged = SideChatRule.merged(first, more)
        XCTAssertEqual(merged.messages.map(\.n), [1, 2, 3])
        XCTAssertEqual(merged.state, "paused", "the rest is the newer answer's")
        let other = try chat(#"{"id": "b", "messages": [{"n": 1, "from": "", "text": "new"}]}"#)
        XCTAssertEqual(SideChatRule.merged(first, other).messages.map(\.text), ["new"], "another chat starts afresh")
        let waiting = try chat(#"{"id": "a", "messages": [{"n": 1, "from": "", "text": "o"}, {"n": 2, "from": "b", "text": "x", "state": "waits_yes"}, {"n": 3, "from": "s", "text": "y"}]}"#)
        let settled = try chat(#"{"id": "a", "messages": [{"n": 2, "from": "b", "text": "x", "state": "sent"}]}"#)
        XCTAssertEqual(SideChatRule.merged(waiting, settled).messages.map(\.state), ["sent", "sent", "sent"])
        let erased = try chat(#"{"id": "a", "erased": true}"#)
        XCTAssertTrue(SideChatRule.merged(first, erased).messages.isEmpty, "erased: nothing is kept")
    }

    func testThePanelShowsTheStatusesCountersWithTheTranscriptsMessages() throws {
        let page = try chat(#"{"id": "a", "n": 2, "state": "running", "line": "", "ended": 700, "bottom_line": "", "messages": [{"n": 2, "from": "billing", "text": "whole text"}]}"#)
        let live = try chat(#"{"id": "a", "n": 3, "state": "ended", "why": "They used all 6 messages.", "last": [{"n": 3, "from": "shop", "text": "preview"}]}"#)
        let shown = try XCTUnwrap(SideChatRule.display(page, live: live))
        XCTAssertEqual(shown.n, 3)
        XCTAssertEqual(shown.state, "ended")
        XCTAssertEqual(shown.messages.map(\.text), ["whole text"], "the transcript's, never the status's previews")
        XCTAssertEqual(shown.ended_at, 700)
        XCTAssertEqual(SideChatRule.display(nil, live: live)?.messages.map(\.text), ["preview"], "until the transcript comes")
        let other = try chat(#"{"id": "b"}"#)
        XCTAssertEqual(SideChatRule.display(page, live: other)?.id, "b", "a new chat in the status is the one shown")
        XCTAssertEqual(SideChatRule.display(page, live: nil)?.id, "a", "a past chat, opened from the menu")
        XCTAssertNil(SideChatRule.display(nil, live: nil))
    }

    // MARK: what the app sends (the Mac's route: /voice/side-chat)

    private func api(_ status: Int, _ reply: String) -> API {
        HubStub.reply = (status, reply); HubStub.bodies = []; HubStub.urls = []
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [HubStub.self]
        return API(pairing: Demo.pairing, session: URLSession(configuration: config))
    }

    func testTheIndexAndOneChatAreAskedFor() async throws {
        let index = try await api(200, #"{"current": {"id": "a1b2", "state": "running"}, "pending": null, "history": []}"#).sideChat()
        XCTAssertEqual(HubStub.bodies.first?["path"] as? String, "/voice/side-chat")
        XCTAssertNil(HubStub.urls.first?.query)
        XCTAssertEqual(index?.current?.id, "a1b2")
        let reply = String(decoding: try fixture("side-chat"), as: UTF8.self)
        let page = try await api(200, reply).sideChat(id: "a1b2", since: 2)
        XCTAssertEqual(HubStub.urls.first?.query, "id=a1b2&since=2")
        XCTAssertEqual(page?.messages.count, 4)
    }

    func testAMacWithoutSideChatsAnswers404AndTheScreensShowNone() async throws {
        let index = try await api(404, #"{"detail": "Not Found"}"#).sideChat()
        XCTAssertNil(index)
        let page = try await api(404, "").sideChat(id: "a1b2")
        XCTAssertNil(page)
    }

    func testStartPostsTheTwoSessionsAndTheTopicAndGetsTheReadBack() async throws {
        let pending = try await api(200, #"{"pending": {"id": "p1", "line": "Side chat. billing and shop, about: retries. Start?", "expires_in": 60}}"#)
            .startSideChat(sessions: ["billing", "shop"], topic: "retries")
        XCTAssertEqual(HubStub.bodies.first?["path"] as? String, "/voice/side-chat")
        let expected: NSDictionary = ["action": "start", "sessions": ["billing", "shop"], "topic": "retries"]
        XCTAssertEqual(HubStub.bodies.first?["body"] as? NSDictionary, expected)
        XCTAssertEqual(pending?.id, "p1")
    }

    func testEachButtonSendsItsActionWithTheChatsId() async throws {
        for action in ["stop", "pause", "continue", "confirm", "cancel"] {
            try await api(200, "{}").sideChatAction(action, id: "a1b2")
            XCTAssertEqual(HubStub.bodies.first?["body"] as? [String: String], ["action": action, "id": "a1b2"], action)
        }
        try await api(200, "{}").sideChatAction("erase", id: "a1b2")
        XCTAssertEqual(HubStub.bodies.first?["body"] as? [String: String], ["action": "erase", "id": "a1b2"])
        try await api(200, #"{"sent": true}"#).steer(id: "a1b2", text: "the deadline is Friday")
        XCTAssertEqual(HubStub.bodies.first?["body"] as? [String: String], ["action": "steer", "id": "a1b2", "text": "the deadline is Friday"])
    }

    @MainActor
    func testARefusalIsShownInTheMacsOwnWords() async throws {
        do {
            try await api(409, #"{"detail": "Not started: a side chat is already on. Say stop the side chat first."}"#)
                .startSideChat(sessions: ["billing", "shop"], topic: "x")
            XCTFail("a 409 is a refusal")
        } catch {
            XCTAssertEqual(SideChatCopy.refusal(error), "Not started: a side chat is already on. Say stop the side chat first.")
        }
        do { try await api(404, "").sideChatAction("stop", id: "gone"); XCTFail("an action on no chat is refused") } catch {
            XCTAssertEqual(SideChatCopy.refusal(error), "Pointe on the Mac has no side chat yet: update it.")
        }
        do { try await api(500, "").sideChatAction("stop", id: "a"); XCTFail() } catch {
            XCTAssertEqual(SideChatCopy.refusal(error), "Not done: the Mac said 500.")
        }
        XCTAssertEqual(SideChatCopy.refusal(URLError(.timedOut)), "The Mac did not answer, so nothing changed. Try again.")
    }

    // MARK: the screens

    func testTheCardsNoAndStartWaitByTheReadBackTheyAnswer() throws {
        let view = try Repo.source("SideChatView.swift")
        XCTAssertTrue(view.contains(".modifier(HeldTaps(key: pending.id))"), "the card's No and Start wait 0.7 s, anew for each read-back")
        XCTAssertTrue(view.contains("SideChatCopy.faceIDReason"), "Start asks for Face ID or Touch ID first")
        let call = try Repo.source("CallView.swift")
        XCTAssertEqual(call.components(separatedBy: "SideChatSlot(").count - 1, 1, "one place on the call screen")
        XCTAssertFalse(call.contains("SideChatPanel("), "the panel's sheet hangs off the slot, never off the call screen's chain")
    }

    func testTheDemoHasEachScreenInEnglish() throws {
        let running = try XCTUnwrap(Demo.make(.sideChat)?.status.side_chat)
        XCTAssertEqual(SideChatCopy.strip(running), "Side chat: billing and shop · 3 of 6 · working")
        XCTAssertEqual(running.last.count, 2)
        XCTAssertEqual(SideChatRule.writing(running), "billing")
        let pending = try XCTUnwrap(Demo.make(.sideChatPending)?.status.side_chat_pending)
        XCTAssertTrue(pending.line.hasPrefix("Side chat. billing and shop, about: the retry contract for failed charges."))
        XCTAssertTrue(pending.line.hasSuffix("Start?"))
        XCTAssertNil(Demo.make(.sideChatPending)?.status.side_chat)
        let ended = try XCTUnwrap(Demo.make(.sideChatEnded)?.status.side_chat)
        XCTAssertEqual(ended.phase, .ended)
        let hebrew: (String) -> Bool = { $0.unicodeScalars.contains { (0x0590...0x05FF).contains($0.value) } }
        for screen in [Demo.Screen.sideChat, .sideChatPending, .sideChatEnded] { XCTAssertFalse(hebrew(Demo.source(screen)), "\(screen)") }
    }

    func testTheDemosTranscriptsShowAllTheirParts() throws {
        let running = try XCTUnwrap(Demo.sideChat("sc-run"), "the fixture decodes")
        XCTAssertEqual(running.messages.map(\.from), ["billing", "shop"])
        let billing = running.messages[0].text
        XCTAssertGreaterThan(billing.count, SideChatRule.previewChars, "Show all shows")
        XCTAssertTrue(SideChatRule.parts(billing).contains { if case .code = $0 { true } else { false } }, "code drawn as code")
        XCTAssertTrue(SideChatRule.parts(SideChatRule.preview(billing, all: false).text).contains { if case .code = $0 { true } else { false } },
                      "the code is in the part shown before Show all")
        let ended = try XCTUnwrap(Demo.sideChat("sc-end"))
        XCTAssertEqual(ended.messages.count, 5)
        XCTAssertEqual(ended.messages.last?.state, "shown_only")
        XCTAssertFalse(ended.bottom_line.isEmpty)
        let shown = try XCTUnwrap(SideChatRule.display(ended, live: Demo.make(.sideChatEnded)?.status.side_chat))
        XCTAssertEqual(SideChatCopy.endedLine(shown, twelveHour: false, timeZone: utc), "ended 19:35: shop said it is done.")
        XCTAssertEqual(SideChatRule.latest(try XCTUnwrap(Demo.sideChatPage))?.id, "sc-end", "the menu opens on the last chat")
        XCTAssertNil(Demo.sideChat("nothing"))
    }

    // MARK: words a person reads

    func testNoWordOnTheScreensHasAnEmDash() {
        let words = [SideChatCopy.title, SideChatCopy.open, SideChatCopy.stop, SideChatCopy.pause, SideChatCopy.continue, SideChatCopy.tell,
                     SideChatCopy.erase, SideChatCopy.summary, SideChatCopy.waitsYes, SideChatCopy.topicLabel, SideChatCopy.startRule,
                     SideChatCopy.startTitle, SideChatCopy.extendTitle, SideChatCopy.empty, SideChatCopy.older, SideChatCopy.erased,
                     SideChatCopy.eraseAsk, SideChatCopy.yesErase, SideChatCopy.shownOnly, SideChatCopy.notSent, SideChatCopy.hidden(2),
                     SideChatCopy.partLeftOut]
        for line in words { XCTAssertFalse(line.contains("\u{2014}"), line) }
    }

    /// What the side chat's daemon itself makes (pointe/sidechat.py `Chat.status`, `Chat.view`, `Chat.summary`,
    /// `Pending.view`, captured from the model) decodes as the apps read it.
    func testWhatTheDaemonSendsDecodes() throws {
        let data = try fixture("side-chat-daemon")
        struct Captured: Decodable {
            let status: API.Status
            let running: API.SideChatAnswer
            let held: API.SideChatAnswer
            let ended: API.SideChatAnswer
            let index: API.SideChatPage
            let ended_status: API.Status
        }
        let got = try JSONDecoder().decode(Captured.self, from: data)
        let live = try XCTUnwrap(got.status.side_chat)
        XCTAssertEqual([live.id, live.state, live.turn], ["a1b2", "running", "billing"])
        XCTAssertEqual(live.sessions, ["billing", "shop"])
        XCTAssertEqual([live.n, live.of], [3, 6])
        XCTAssertEqual(SideChatCopy.strip(live), "Side chat: billing and shop · 3 of 6 · working")
        XCTAssertEqual(got.status.side_chat_pending?.id, "p1")
        let running = try XCTUnwrap(got.running.chat)
        XCTAssertEqual(running.messages.map(\.n), [1, 2, 3])
        XCTAssertEqual(running.messages.first?.from, "", "the opening is Pointe's")
        XCTAssertEqual(running.messages[1].hidden, 2)
        XCTAssertTrue(running.messages[2].cut)
        XCTAssertEqual(running.started_at, 1700000000)
        let held = try XCTUnwrap(got.held.chat)
        XCTAssertEqual(held.phase, .waitingYes)
        XCTAssertEqual(held.messages.last?.line, "billing wants to tell shop: approve the push. Send it?")
        let ended = try XCTUnwrap(got.ended.chat)
        XCTAssertEqual(ended.phase, .ended)
        XCTAssertEqual(ended.bottom_line, "They agreed on a header. Open: who owns the migration.")
        XCTAssertEqual(ended.ended_at, 1700000400)
        XCTAssertEqual(got.index.current?.id, "a1b2")
        XCTAssertEqual(got.index.history.count, 2)
        XCTAssertNil(SideChatCopy.bubbleLine(got.ended_status.side_chat), "an ended chat is no longer on")
    }
}
