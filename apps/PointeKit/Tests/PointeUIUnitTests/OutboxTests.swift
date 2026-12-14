import XCTest
@testable import PointeUI

/// A typed line shows at once and says where it stands (Outbox.swift); the Mac's side, the id that makes a resend
/// safe, is tests/test_bad_network.py.
final class OutboxTests: XCTestCase {
    private func turn(_ id: Int, _ text: String) -> API.Turn {
        API.Turn(id: id, who: "user", text: text, understood: nil, typed: true, corrected: nil)
    }

    func testALineShowsAtOnceAsSendingThenSentThenLeavesWhenTheMacShowsIt() {
        var box = Outbox()
        let line = box.add("ship the hotfix", id: "a")
        XCTAssertEqual(box.lines.map(\.state), [.sending])
        box.sent(line.id, turn: 41)
        XCTAssertEqual(box.line("a")?.state, .sent(turn: 41))
        box.settle([turn(40, "earlier")])  // a status from before the Mac took it
        XCTAssertEqual(box.lines.count, 1)
        box.settle([turn(40, "earlier"), turn(41, "ship the hotfix")])
        XCTAssertTrue(box.lines.isEmpty, "drawn from the Mac's conversation now, once")
    }

    func testALineTheMacDidNotTakeStaysWithItsReasonAndCanBeSentAgain() {
        var box = Outbox()
        box.add("hello", id: "a")
        box.failed("a", why: TypedCopy.noAnswer)
        box.settle([])
        XCTAssertEqual(box.line("a")?.state, .failed(TypedCopy.noAnswer), "a status does not clear a line that was not sent")
        box.sending("a")
        XCTAssertEqual(box.line("a")?.state, .sending)
    }

    func testALineInAMeetingAddsNoTurnAndLeavesAfterTheNextStatus() {
        var box = Outbox()
        box.add("what did Dana say", id: "a")
        box.sent("a", turn: nil)
        box.settle([])
        XCTAssertEqual(box.lines.count, 1, "the status in flight when it was sent may not have it yet")
        box.settle([])
        XCTAssertTrue(box.lines.isEmpty)
    }

    /// The Mac's status holds its last twelve turns: a line Sent as a turn older than every one of them left the window
    /// (statuses missed meanwhile), and is never drawn from there.
    func testASentLineWhoseTurnLeftTheWindowLeaves() {
        var box = Outbox()
        box.add("an early line", id: "a")
        box.sent("a", turn: 3)
        box.add("a later one", id: "b")
        box.sent("b", turn: 30)
        box.settle((10...21).map { turn($0, "turn \($0)") })
        XCTAssertEqual(box.lines.map(\.id), ["b"], "the line older than the window leaves; one newer than it waits")
    }

    /// The reason a line was not sent shows beside Not sent, in words (on the iPhone a hover tip is never seen): the
    /// Mac's own for a line it refused, such as one too long for one message.
    func testTheReasonALineWasNotSentShowsBesideIt() {
        let why = CallView.refusal(413, "too long to send: 2400 characters, and one message holds 2000. Shorten it, or send it in parts")
        XCTAssertEqual(OutgoingBubble.reason(.failed(why)), why)
        XCTAssertTrue(why.hasPrefix("Too long to send: 2400 characters"), why)
        XCTAssertNil(OutgoingBubble.reason(.sending))
        XCTAssertNil(OutgoingBubble.reason(.sent(turn: 4)))
    }

    func testLinesKeepTheirOrder() {
        var box = Outbox()
        box.add("one", id: "1")
        box.add("two", id: "2")
        box.sent("2", turn: 8)
        box.settle([turn(8, "two")])
        XCTAssertEqual(box.lines.map(\.text), ["one"])
    }

    /// The Mac's own answer is the same for a resend (daemon.say_by_typing): the waits only bound how long a line
    /// stays Sending on a path that drops requests.
    func testAResendGivesUpWithinAMinute() {
        XCTAssertLessThan(Outbox.resendWaits.reduce(0, +) + Double(Outbox.resendWaits.count + 1) * API.sayTimeout, 50)
        XCTAssertEqual(Outbox.resendWaits.first, 0.5)
    }

    func testThePageSaysTheSameWords() throws {
        let page = try Repo.text("pointe/ui.html")
        for word in [TypedCopy.sending, TypedCopy.sent, TypedCopy.notSent] {  // the page puts an unsent line back in its box
            XCTAssertTrue(page.contains("'\(word)'"), "ui.html's TYPED_COPY says \(word)")
        }
    }
}
