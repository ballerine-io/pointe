#if DEBUG
import XCTest
@testable import PointeKit
@testable import PointeUI

/// The text conversation with an agent: what a person sees after each thing the gateway says, and that a dropped
/// connection loses no reply and says none twice.
@MainActor
final class AgentTalkTests: XCTestCase {
    private let key = "agent:main:pointe-0123456789ab"

    private func line(_ t: AgentTranscript) -> [String] {
        t.lines.map { l in
            let who = switch l.who { case .me: "me"; case .agent: "agent"; case .note: "note" }
            return "\(who): \(l.text)"
        }
    }

    private func json(_ text: String) -> JSONValue { JSONValue(json: text)! }

    private func agent(_ run: String, _ data: String) -> JSONValue {
        json(#"{"runId":"\#(run)","sessionKey":"\#(key)","stream":"assistant","data":\#(data)}"#)
    }

    private func chat(_ run: String, _ state: String, _ more: String = "") -> JSONValue {
        json(#"{"runId":"\#(run)","sessionKey":"\#(key)","state":"\#(state)"\#(more)}"#)
    }

    private func message(_ role: String, _ text: String, _ at: Int) -> String {
        #"{"role":"\#(role)","content":[{"type":"text","text":"\#(text)"}],"timestamp":\#(at)}"#
    }

    private func history(_ messages: [String], _ more: String = #","sessionInfo":{"hasActiveRun":false}"#) -> JSONValue {
        json(#"{"messages":[\#(messages.joined(separator: ","))]\#(more)}"#)
    }

    private func started(_ text: String = "book it") -> AgentTranscript {
        var t = AgentTranscript(key: key)
        t.sending(run: "r1", text: text)
        t.sent(run: "r1", as: "r1")
        return t
    }

    // MARK: what is on screen

    func testAReplyGrowsAndItsFinalTextReplacesIt() {
        var t = started()
        XCTAssertEqual(t.active, ["r1"])
        t.event("agent", agent("r1", #"{"delta":"Boo"}"#))
        t.event("agent", agent("r1", #"{"delta":"ked","text":"Booked"}"#))
        XCTAssertEqual(line(t), ["me: book it", "agent: Booked"])
        XCTAssertTrue(t.isWriting)
        t.event("chat", chat("r1", "final", #","message":\#(message("assistant", "Booked for seven.", 5))"#))
        XCTAssertEqual(line(t), ["me: book it", "agent: Booked for seven."])
        XCTAssertEqual(t.active, [])
    }

    /// Words, then a tool, then more words: the second piece does not take the first one off the screen.
    func testANewPieceKeepsTheOneBefore() {
        var t = started()
        t.event("agent", agent("r1", #"{"text":"Let me look."}"#))
        t.event("agent", agent("r1", #"{"text":"Two"}"#))
        t.event("agent", agent("r1", #"{"text":"Two tables left."}"#))
        XCTAssertEqual(line(t), ["me: book it", "agent: Let me look.", "agent: Two tables left."])
        var whole = t
        t.event("chat", chat("r1", "final", #","message":\#(message("assistant", "Two tables left.", 5))"#))
        XCTAssertEqual(line(t), ["me: book it", "agent: Let me look.", "agent: Two tables left."])
        whole.event("chat", chat("r1", "final", #","message":\#(message("assistant", #"Let me look.\n\nTwo tables left."#, 5))"#))
        XCTAssertEqual(line(whole), ["me: book it", "agent: Let me look.\n\nTwo tables left."], "a final with all of it is one reply")
    }

    func testAFinalWithNoTextKeepsWhatWasStreamedAndAFailureIsSaidAsPointes() {
        var t = started()
        t.event("agent", agent("r1", #"{"text":"Booked."}"#))
        t.event("chat", chat("r1", "final"))
        XCTAssertEqual(line(t), ["me: book it", "agent: Booked."])
        var failed = started()
        failed.event("chat", chat("r1", "error", #","errorMessage":"model overloaded""#))
        XCTAssertEqual(line(failed), ["me: book it", "note: The agent could not answer: model overloaded"])
        XCTAssertEqual(failed.active, [])
        var stopped = started()
        stopped.event("agent", agent("r1", #"{"text":"One, two"}"#))
        stopped.event("chat", chat("r1", "aborted"))
        XCTAssertEqual(line(stopped), ["me: book it", "agent: One, two", "note: Stopped."])
    }

    func testAnotherConversationsWordsAreNotShownAndAnAnnouncementIs() {
        var t = started()
        t.event("chat", json(#"{"runId":"x","sessionKey":"agent:main:main","state":"final","message":\#(message("assistant", "not yours", 5))}"#))
        XCTAssertEqual(line(t), ["me: book it"])
        t.event("agent", agent("cron-1", #"{"text":"half of it"}"#))
        XCTAssertEqual(line(t), ["me: book it"], "a run nobody here started shows once it is whole")
        t.event("chat", chat("cron-1", "final", #","message":\#(message("assistant", "Good morning.", 6))"#))
        XCTAssertEqual(line(t), ["me: book it", "agent: Good morning."])
        XCTAssertEqual(t.active, ["r1"])
    }

    // MARK: history

    func testHistoryAfterADropFinishesTheReplyOnce() {
        var t = started()
        t.event("agent", agent("r1", #"{"text":"Booked: "}"#))
        let ids = t.lines.map(\.id)
        t.history(history([message("user", "book it", 1), message("assistant", "Booked: seven o'clock.", 2)]))
        XCTAssertEqual(line(t), ["me: book it", "agent: Booked: seven o'clock."])
        XCTAssertEqual(t.lines.map(\.id), ids, "the same lines: nothing jumps")
        XCTAssertEqual(t.active, [])
        t.history(history([message("user", "book it", 1), message("assistant", "Booked: seven o'clock.", 2)]))
        XCTAssertEqual(line(t).count, 2)
    }

    func testHistoryWithARunStillGoingGoesOnWithIt() {
        var t = started()
        t.history(history([message("user", "book it", 1)], #","sessionInfo":{"hasActiveRun":true},"inFlightRun":{"runId":"r1","text":"Looking"}"#))
        XCTAssertEqual(line(t), ["me: book it", "agent: Looking"])
        XCTAssertEqual(t.active, ["r1"])
        t.event("agent", agent("r1", #"{"text":"Looking now"}"#))
        XCTAssertEqual(line(t), ["me: book it", "agent: Looking now"])
        var fresh = AgentTranscript(key: key)  // the app was started anew while the agent worked
        fresh.history(history([message("user", "book it", 1)], #","inFlightRun":{"runId":"r9","text":""}"#))
        XCTAssertEqual(fresh.active, ["r9"])
        fresh.event("agent", agent("r9", #"{"text":"Booked."}"#))
        XCTAssertEqual(line(fresh), ["me: book it", "agent: Booked."])
    }

    func testLinesOlderThanTheHistoryStayAndEqualLinesAreNotMixedUp() {
        var t = AgentTranscript(key: key)
        t.history(history([message("user", "ok", 1), message("assistant", "Done.", 2), message("user", "ok", 3), message("assistant", "Done.", 4)]))
        XCTAssertEqual(line(t).count, 4)
        t.history(history([message("user", "ok", 3), message("assistant", "Done.", 4), message("user", "thanks", 5), message("assistant", "Any time.", 6)]))
        XCTAssertEqual(line(t), ["me: ok", "agent: Done.", "me: ok", "agent: Done.", "me: thanks", "agent: Any time."])
    }

    /// The gateway cuts a very long message in its history: the whole one that was streamed stays.
    func testALongerTextIsNotReplacedByACutOne() {
        var t = started()
        let long = String(repeating: "a long answer ", count: 40)
        t.event("chat", chat("r1", "final", #","message":\#(message("assistant", long, 2))"#))
        t.history(history([message("user", "book it", 1), message("assistant", String(long.prefix(300)) + "...(truncated)...", 2)]))
        XCTAssertEqual(line(t), ["me: book it", "agent: \(long.trimmingCharacters(in: .whitespaces))"])
    }

    /// It ended while the record was being read, and is in both: said once.
    func testAReplyInTheRecordAndHeardMeanwhileIsShownOnce() {
        var t = started()
        let final = chat("r1", "final", #","message":\#(message("assistant", "Booked.", 2))"#)
        t.history(history([message("user", "book it", 1), message("assistant", "Booked.", 2)]),
                  heard: [("agent", agent("r1", #"{"text":"Boo"}"#)), ("chat", final)])
        XCTAssertEqual(line(t), ["me: book it", "agent: Booked."])
        XCTAssertEqual(t.active, [])
        var early = started()  // the record was written a moment before the reply was
        early.history(history([message("user", "book it", 1)], #","inFlightRun":{"runId":"r1","text":"Boo"}"#), heard: [("chat", final)])
        XCTAssertEqual(line(early), ["me: book it", "agent: Booked."])
    }

    func testAMessageThatMayNotHaveArrivedIsSettledByTheHistory() {
        var t = AgentTranscript(key: key)
        t.sending(run: "r1", text: "book it")
        t.unsure(run: "r1")
        var arrived = t
        arrived.history(history([message("user", "book it", 1)]))
        XCTAssertEqual(arrived.lines.map(\.state), [.sent])
        t.history(history([]))
        XCTAssertEqual(t.lines.map(\.state), [.unsure])
        XCTAssertEqual(t.unsettled.map(\.run), ["r1"])
    }

    // MARK: over a connection

    private let stub = StubGateway()
    private var book: AgentBook!

    override func tearDown() async throws { book?.suspend() }

    private func until(_ what: String, file: StaticString = #filePath, line: UInt = #line, _ done: () -> Bool) async {
        for _ in 0..<800 {
            if done() { return }
            try? await Task.sleep(for: .milliseconds(5))
        }
        XCTFail("not in time: \(what)", file: file, line: line)
    }

    private func talk() async -> AgentTalk {
        let pace = AgentPace(first: .milliseconds(20), longest: .milliseconds(80), approval: .milliseconds(20), refused: .milliseconds(150),
                             hello: .milliseconds(500), request: .milliseconds(400))
        stub.approvesAfter = 1
        book = AgentBook(vault: TestVault(), client: AgentClient(version: "1"), pace: pace, dial: stub.dial, ownerCheck: { _ in true })
        book.resume()
        let refused = await book.connect([AgentDraft(name: "mika", url: "https://agent.example.com")], tokens: ["https://agent.example.com": "made-up-agent-token"])
        XCTAssertEqual(refused, [:])
        let talk = book.talk(book.agents[0])!
        await until("online") { book.state(of: book.agents[0]) == .online && !talk.loading }
        return talk
    }

    func testSendAndReadTheReply() async {
        let talk = await talk()
        XCTAssertTrue(talk.send("  book it "))
        await until("the reply") { talk.transcript.active.isEmpty && talk.transcript.lines.count == 2 }
        XCTAssertEqual(line(talk.transcript), ["me: book it", "agent: Booked: seven o'clock, two people."])
        let sent = stub.calls("chat.send")[0]
        XCTAssertEqual(sent["sessionKey"]?.string, book.agents[0].sessionKey)
        XCTAssertFalse(talk.send("   "))
    }

    func testAReplyThatEndedWhileTheConnectionWasGoneIsThereAndOnce() async {
        let talk = await talk()
        stub.drops = true
        XCTAssertTrue(talk.send("book it"))
        await until("the reply") { talk.transcript.active.isEmpty && talk.transcript.lines.last?.text == "Booked: seven o'clock, two people." }
        XCTAssertEqual(line(talk.transcript), ["me: book it", "agent: Booked: seven o'clock, two people."])
        XCTAssertEqual(stub.calls("chat.send").count, 1)
    }

    func testAReplyThatArrivesWhileTheHistoryIsReadIsShownOnce() async {
        let talk = await talk()
        stub.beforeHistory = { [stub] key in stub.announce("Good morning.", key: key) }
        stub.dropAll()
        await until("the announcement") { talk.transcript.lines.contains { $0.text == "Good morning." } }
        try? await Task.sleep(for: .milliseconds(100))
        XCTAssertEqual(line(talk.transcript), ["agent: Good morning."])
    }

    func testAMessageCutOffOnItsWayIsSentAgainWithTheSameKeyAndAnsweredOnce() async {
        let talk = await talk()
        stub.loses = 1  // the connection goes before the gateway reads it
        XCTAssertTrue(talk.send("book it"))
        await until("the reply") { talk.transcript.active.isEmpty && talk.transcript.lines.count == 2 }
        let keys = stub.calls("chat.send").compactMap { $0["idempotencyKey"]?.string }
        XCTAssertEqual(Set(keys).count, 1)
        XCTAssertEqual(line(talk.transcript), ["me: book it", "agent: Booked: seven o'clock, two people."])
        XCTAssertEqual(stub.state.history.values.first?.count, 2, "one question, one answer at the agent")
    }

    /// The connection stays up and nothing is answered: no reconnect will settle it, so the person can.
    func testAMessageAGatewayNeverAnswersCanBeSentAgain() async {
        let talk = await talk()
        stub.mute = true
        XCTAssertTrue(talk.send("book a table"))
        await until("it says so") { talk.transcript.lines.last?.state == .failed(AgentTalk.notArrived) }
        stub.mute = false
        talk.again(talk.transcript.lines.last!)
        await until("the reply") { self.line(talk.transcript) == ["me: book a table", "agent: Booked: seven o'clock, two people."] }
    }

    func testARefusedMessageSaysSoAndCanBeSentAgain() async {
        let talk = await talk()
        stub.refusesSend = true
        XCTAssertTrue(talk.send("book it"))
        await until("the refusal") { if case .failed = talk.transcript.lines.last?.state { true } else { false } }
        stub.refusesSend = false
        talk.again(talk.transcript.lines[0])
        await until("the reply") { talk.transcript.active.isEmpty && talk.transcript.lines.count == 2 }
        XCTAssertEqual(line(talk.transcript)[0], "me: book it")
    }

    func testStopEndsTheReply() async {
        let talk = await talk()
        stub.holds = true
        XCTAssertTrue(talk.send("book it"))
        await until("the first words") { talk.transcript.isWriting }
        talk.stop()
        await until("stopped") { talk.transcript.active.isEmpty }
        XCTAssertEqual(talk.transcript.lines.last?.text, "Stopped.")
        XCTAssertEqual(stub.calls("chat.abort")[0]["runId"], stub.calls("chat.send")[0]["idempotencyKey"])
    }

    func testOfflineKeepsTheWordsInTheField() async {
        let talk = await talk()
        stub.down = true
        stub.dropAll()
        await until("offline") { if case .offline = book.state(of: book.agents[0]) { true } else { false } }
        XCTAssertFalse(talk.send("book it"))
        XCTAssertEqual(talk.transcript.lines.count, 0)
    }

    /// The sample agent: the conversation with nothing connected, for a look before one has an agent.
    func testTheSampleAgentAnswersAndReachesNothing() async {
        let talk = AgentSample.talk()
        XCTAssertTrue(talk.send("book it"))
        await until("its answer") { talk.transcript.active.isEmpty && talk.transcript.lines.last?.who == .agent && talk.transcript.lines.count >= 2 }
        XCTAssertTrue(talk.transcript.lines.last!.text.contains("sample"))
    }
}
#endif
