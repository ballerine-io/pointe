import XCTest
import PointeKit
@testable import PointeUI

/// The call's link as decisions (LinkMachine in CallWire.swift): what a drop, a quiet link or a new network does, and
/// what ends the call. tests/test_calllink.py holds the Mac's side to the same protocol.
final class LinkMachineTests: XCTestCase {
    private func live(token: String? = "tok") -> LinkMachine {
        var m = LinkMachine()
        m.start()
        m.dialOpened()
        if let token { m.answered(token: token) }
        return m
    }

    func testConnectDialsThenALinkThatDropsIsDialledAgainAlmostAtOnceWithTheCallsToken() {
        var m = LinkMachine()
        m.start()
        XCTAssertEqual(m.state, .connecting)
        m.dialOpened()
        m.answered(token: "tok")
        XCTAssertEqual(m.state, .live)
        let next = m.dropped(code: 1006, http: nil, reason: "", place: "mac:7443", random: 1)
        XCTAssertEqual(next, .dial(after: Redial.first))
        XCTAssertEqual(m.state, .reconnecting)
        XCTAssertEqual(m.token, "tok", "the redial's hello brings this call back")
        XCTAssertNil(m.problem)
    }

    /// 1.23: the socket opened (the count went back to 0), then the Mac closed it 4409 because it still held the dead
    /// call, and the phone took that for a first try: the call ended as "A call is already up". A redial keeps trying.
    func testARedialThatMeetsTheMacsHeldCallKeepsTryingInsteadOfEndingAsBusy() {
        var m = live()
        _ = m.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 0)
        m.dialOpened()  // the redial's socket opened...
        let next = m.dropped(code: 4409, http: 101, reason: "a call is already up", place: "h:1", random: 0)  // ...and was turned away
        XCTAssertEqual(m.state, .reconnecting)
        XCTAssertNil(m.problem)
        XCTAssertEqual(next, .dial(after: 0.25), "the second wait of the backoff: the first redial did not reset it")
    }

    func testConnectOnAMacWhereAnotherCallIsUpSaysSo() {
        var m = LinkMachine()
        m.start()
        m.dialOpened()
        XCTAssertEqual(m.dropped(code: 4409, http: 101, reason: "", place: "h:1", random: 0), .stop)
        XCTAssertEqual(m.problem, ConnectCopy.busy)
        XCTAssertEqual(m.state, .off)
    }

    /// A redial keeps trying for about 2 minutes on a phone's link, then the call ends and the microphone stops: it
    /// redialled for ever with the microphone running (the orange dot, the battery). The Mac's own loopback keeps trying.
    func testAFirstDialThatNeverOpensSaysWhyButARedialThatCannotReachTheMacKeepsTryingForTwoMinutes() {
        var m = LinkMachine()
        m.start()
        XCTAssertEqual(m.dropped(code: 0, http: nil, reason: "", place: "mac:7443", random: 0), .stop)
        XCTAssertEqual(m.problem, ConnectCopy.unreachableHere("mac:7443"))
        var r = live()
        r.giveUpAfter = LinkMachine.phoneGivesUpAfter
        _ = r.dropped(code: 1006, http: nil, reason: "", place: "mac:7443", random: 0, at: 1000)
        XCTAssertEqual(r.dropped(code: 0, http: nil, reason: "", place: "mac:7443", random: 0, at: 1001), .dial(after: 0.25))
        XCTAssertNil(r.problem)
        XCTAssertEqual(r.dropped(code: 0, http: nil, reason: "", place: "mac:7443", random: 0, at: 1119), .dial(after: 0.5),
                       "still inside the 2 minutes")
        XCTAssertEqual(r.dropped(code: 0, http: nil, reason: "", place: "mac:7443", random: 0, at: 1120), .stop)
        XCTAssertEqual(r.state, .off)
        XCTAssertEqual(r.problem, ConnectCopy.gaveUp)
        XCTAssertNil(r.token)
        XCTAssertEqual(LinkMachine.phoneGivesUpAfter, 120)
        var mac = live()
        _ = mac.dropped(code: 1006, http: nil, reason: "", place: "this Mac", random: 0, at: 0)
        XCTAssertEqual(mac.dropped(code: 0, http: nil, reason: "", place: "this Mac", random: 0, at: 3600), .dial(after: 0.25),
                       "no limit unless one is set")
    }

    /// The Mac's own loopback redialled a Pointe that had crashed for ever, with the microphone open: it gives up after
    /// 30 s, in the Mac's words. A phone's link keeps its 2 minutes.
    func testTheMacsLoopbackGivesUpAfterThirtySecondsInItsOwnWords() {
        let mac = LinkMachine.giveUp(local: true), phone = LinkMachine.giveUp(local: false)
        XCTAssertEqual(mac.after, 30)
        XCTAssertEqual(mac.line, MacCopy.loopbackGaveUp)
        XCTAssertEqual(phone.after, LinkMachine.phoneGivesUpAfter)
        XCTAssertEqual(phone.line, ConnectCopy.gaveUp)
        var m = live()
        (m.giveUpAfter, m.gaveUpLine) = mac
        _ = m.dropped(code: 1006, http: nil, reason: "", place: "this Mac", random: 0, at: 0)
        XCTAssertEqual(m.dropped(code: 0, http: nil, reason: "", place: "this Mac", random: 0, at: 29), .dial(after: 0.25))
        XCTAssertEqual(m.dropped(code: 0, http: nil, reason: "", place: "this Mac", random: 0, at: 30), .stop)
        XCTAssertEqual(m.problem, MacCopy.loopbackGaveUp)
    }

    /// The 2 minutes count from the drop; the Mac answering a redial starts them again, and so does a quiet link.
    func testTheTwoMinutesCountFromTheDropUntilTheMacAnswers() {
        var r = live()
        r.giveUpAfter = 120
        XCTAssertEqual(r.quiet(random: 1, at: 0), .dial(after: 0.25))
        r.dialOpened()
        r.answered(token: "tok")
        _ = r.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 1, at: 200)
        XCTAssertEqual(r.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 1, at: 310), .dial(after: 0.5),
                       "110 s since this drop, not since the first")
        XCTAssertEqual(r.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 1, at: 321), .stop)
    }

    /// A dial the Mac does not answer was left on "Connecting to …" for up to a minute against an asleep computer.
    /// After 15 s, the page's wait (its first answer waits on the call's ears being built), it counts as a dial that
    /// never answered: the user's own Connect says why, a redial tries again.
    func testADialThatIsNotAnsweredIn15SecondsIsGivenUp() throws {
        XCTAssertEqual(LinkMachine.dialTimeout, 15)
        let page = try Repo.text("pointe/ui.html")
        XCTAssertTrue(page.contains("const DIAL_SECS = \(Int(LinkMachine.dialTimeout));"), "the page waits as long")
        var m = LinkMachine()
        m.start()
        XCTAssertEqual(m.dialTimedOut(place: "mac:7443", random: 0), .stop)
        XCTAssertEqual(m.problem, Surface.isMac ? ConnectCopy.unanswered : ConnectCopy.unreachable("mac:7443"),
                       "a phone's socket that never opened: the Mac's address is the question")
        var r = live()
        _ = r.dropped(code: 1006, http: nil, reason: "", place: "mac:7443", random: 0)
        XCTAssertEqual(r.dialTimedOut(place: "mac:7443", random: 0), .dial(after: 0.25))
        var answered = live()
        XCTAssertEqual(answered.dialTimedOut(place: "mac:7443", random: 0), .none, "the Mac answered: the dial is done")
        XCTAssertEqual(answered.state, .live)
    }

    /// The Mac's first dial that timed out said Pointe "is not running" (a dial can time out on a Pointe that runs and
    /// builds the call slowly); the page says it did not answer. A socket that opened and got no answer says so too.
    func testADialThatTimesOutSaysSo() throws {
        XCTAssertEqual(ConnectCopy.unanswered, "The call did not connect: Pointe did not answer in 15 s.")
        let page = try Repo.text("pointe/ui.html")
        XCTAssertTrue(page.contains("failed: why => `The call did not connect${why ? ': ' + why : ''}.`"))
        XCTAssertTrue(page.contains("unanswered: secs => `Pointe did not answer in ${secs} s`"))
        var m = LinkMachine()
        m.start()
        m.dialOpened()
        XCTAssertEqual(m.dialTimedOut(place: "mac:7443", random: 0), .stop)
        XCTAssertEqual(m.problem, ConnectCopy.unanswered, "it opened: the address is right, Pointe did not answer")
        XCTAssertEqual(m.state, .off)
    }

    /// The Mac answers the hello once the call can start (its ears and voice built; phone.py). The apps showed the
    /// call live, "Listening", at the socket's open: talk and words went nowhere until then, or for good when the Mac
    /// then closed it 4500. Open is not live, on a first dial and on a redial; the Mac's answer is.
    func testTheCallIsLiveOnlyOnceTheMacAnswered() {
        var m = LinkMachine()
        m.start()
        m.dialOpened()
        XCTAssertEqual(m.state, .connecting, "open is not live")
        m.answered(token: "tok")
        XCTAssertEqual(m.state, .live)
        _ = m.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 0)
        m.dialOpened()
        XCTAssertEqual(m.state, .reconnecting, "a redial's socket open: the Mac has not taken the call back yet")
        XCTAssertEqual(m.quiet(random: 0), .none, "not live: the dial's own timer covers it")
        m.answered(token: "tok")
        XCTAssertEqual(m.state, .live)
    }

    /// The Mac closes a call it cannot start with 4500 and the reason (a refused key, a setup it cannot build). On a
    /// redial (Pointe restarted with no usable key under a live call) the apps took it for a drop and dialled again
    /// for 30 s or 2 minutes, then ended with "did not come back"; the page stops at once and shows the reason.
    func testACallTheMacRefusesOnARedialEndsWithItsReason() throws {
        let why = "the Anthropic key was refused. Fix the key: pointe key anthropic"
        var r = live()
        r.giveUpAfter = LinkMachine.phoneGivesUpAfter
        XCTAssertNotEqual(r.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 0), .stop, "a drop is redialled")
        r.dialOpened()
        XCTAssertEqual(r.dropped(code: 4500, http: 101, reason: why, place: "h:1", random: 0), .stop)
        XCTAssertEqual(r.problem, ConnectCopy.failed(why))
        XCTAssertEqual(r.state, .off)
        XCTAssertNil(r.token)
        var first = LinkMachine()
        first.start()
        first.dialOpened()
        XCTAssertEqual(first.dropped(code: 4500, http: 101, reason: why, place: "h:1", random: 0), .stop)
        XCTAssertEqual(first.problem, ConnectCopy.failed(why))
        let page = try Repo.text("pointe/ui.html")
        XCTAssertTrue(page.contains("else if (e.code === 4500) { wantCall = false; callNote = CONNECT_COPY.failed(e.reason); }"),
                      "the page's rule, which the apps match")
    }

    func testUnpairingEndsTheCallWhateverTheState() {
        for code in [4401, 1008] {
            var m = live()
            XCTAssertEqual(m.dropped(code: code, http: 101, reason: "unpaired", place: "h:1", random: 0), .stop)
            XCTAssertEqual(m.problem, ConnectCopy.notPairedHere)
            XCTAssertNil(m.token)
        }
        var redialling = live()
        _ = redialling.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 0)
        XCTAssertEqual(redialling.dropped(code: 0, http: 403, reason: "", place: "h:1", random: 0), .stop)
    }

    func testTheBackoffGrowsUntilTheMacAnswersThenStartsAgain() {
        var m = live()
        var waits: [TimeInterval] = []
        for _ in 0..<7 {
            if case .dial(let after) = m.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 1) { waits.append(after) }
        }
        XCTAssertEqual(waits, [0.25, 0.5, 1, 2, 4, 8, 8])
        m.dialOpened()
        m.answered(token: "tok")
        XCTAssertEqual(m.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 1), .dial(after: 0.25))
    }

    func testAQuietLinkIsGivenUpAndANewNetworkIsUsedAtOnce() {
        var m = live()
        XCTAssertEqual(m.quiet(random: 1), .dial(after: 0.25))
        XCTAssertEqual(m.state, .reconnecting)
        XCTAssertEqual(m.quiet(random: 1), .none, "already dialling")
        XCTAssertEqual(m.networkChanged(), .dial(after: 0))
        var l = live()
        XCTAssertEqual(l.networkChanged(), .dial(after: 0))
        var off = LinkMachine()
        XCTAssertEqual(off.networkChanged(), .none, "no call, nothing to move")
    }

    /// Try again right after a hang-up: the hung-up dial's socket opened after the new dial went out and counted as the
    /// new one's. On a phone the new dial, which never opened, then timed out as "Pointe did not answer" instead of
    /// asking about the Mac's address. Only the dial's own socket opens it.
    func testALateOpenOfAnEarlierDialsSocketIsNotTheNewDials() {
        var m = LinkMachine()
        m.start()
        m.dialling(socket: 1)
        m.hungUp()
        m.start()
        m.dialling(socket: 2)
        XCTAssertFalse(m.opened(socket: 1), "the hung-up dial's socket, late")
        XCTAssertEqual(m.dialTimedOut(place: "mac:7443", random: 0), .stop)
        XCTAssertEqual(m.problem, Surface.isMac ? ConnectCopy.unanswered : ConnectCopy.unreachable("mac:7443"),
                       "a phone's socket that never opened: the Mac's address is the question")
        var own = LinkMachine()
        own.start()
        own.dialling(socket: 3)
        XCTAssertTrue(own.opened(socket: 3))
        XCTAssertEqual(own.dialTimedOut(place: "mac:7443", random: 0), .stop)
        XCTAssertEqual(own.problem, ConnectCopy.unanswered, "its own socket opened: Pointe did not answer")
    }

    /// Back from the background, a redial still waiting for the Mac's answer was dialled again: its socket closed, its
    /// 15 s started over, and the call the Mac was building for it was thrown away. A dropped call waiting for its
    /// redial, or a socket still opening (it may have died in the background), is dialled at once.
    func testComingBackDialsADroppedCallButNotARedialTheMacIsAnswering() {
        var m = live()
        XCTAssertFalse(m.dialsOnResume, "live")
        _ = m.dropped(code: 1006, http: nil, reason: "", place: "h:1", random: 0)
        XCTAssertTrue(m.dialsOnResume, "dropped, its redial not out yet")
        m.dialling(socket: 2)
        XCTAssertTrue(m.dialsOnResume, "its socket still opening")
        m.opened(socket: 2)
        XCTAssertFalse(m.dialsOnResume, "open, waiting for the Mac to answer")
        _ = m.dialTimedOut(place: "h:1", random: 0)
        XCTAssertTrue(m.dialsOnResume, "the Mac did not answer in time: dialled again")
        XCTAssertFalse(LinkMachine().dialsOnResume, "no call")
    }

    func testHangingUpForgetsTheCall() {
        var m = live()
        m.hungUp()
        XCTAssertEqual(m.state, .off)
        XCTAssertNil(m.token)
        m.start()
        XCTAssertEqual(m.state, .connecting)
        XCTAssertNil(m.token, "a new Connect is a new call")
    }

    /// The phone's words for the state, the page's too (tests/test_copy_parity.py reads ui.html).
    func testTheReconnectingLineSaysTheCallGoesOn() {
        XCTAssertEqual(ConnectCopy.redialling, "The connection dropped. The call picks up where it was when it is back; Cancel ends it.")
    }

    /// A microphone that delivers audio, all of it silence (the wrong input, its volume at 0, a dead device), showed
    /// "Listening" for ever: 5 s of it on a live, unmuted call is said, and a sound clears it.
    func testAMicrophoneThatGivesOnlySilenceIsSaid() {
        var w = MicWatch()
        for t in stride(from: 0.0, through: 5.0, by: 0.5) {
            w.heard(at: t, peak: 0)
            XCTAssertEqual(w.check(listening: true, at: t), .none, "audio arrives: nothing to restart")
        }
        XCTAssertFalse(w.flat, "not yet 5 s")
        w.heard(at: 5.5, peak: 0)
        _ = w.check(listening: true, at: 5.5)
        XCTAssertTrue(w.flat)
        XCTAssertFalse(w.silent, "the tap delivers: this is not a stopped engine")
        w.heard(at: 6, peak: 0.02)
        XCTAssertFalse(w.flat, "a sound: the microphone works")
        _ = w.check(listening: false, at: 7)
        w.heard(at: 8, peak: 0)
        _ = w.check(listening: true, at: 8)
        w.heard(at: 12, peak: 0)
        _ = w.check(listening: true, at: 12)
        XCTAssertFalse(w.flat, "muted meanwhile: the 5 s start again")
        w.heard(at: 13.5, peak: 0.0000001)
        _ = w.check(listening: true, at: 13.5)
        XCTAssertTrue(w.flat, "under the floor is silence")
        let sound = Surface.isMac ? " in System Settings, Sound" : ""
        XCTAssertEqual(Call.micFlat("USB Audio"), "The microphone gives only silence (USB Audio). Check the input and its volume\(sound).")
        XCTAssertEqual(Call.micFlat(nil), "The microphone gives only silence. Check the input and its volume\(sound).")
    }

    /// In push to talk a whole press of silence is enough: the press is what was meant to be heard.
    func testAPressOfSilenceIsSaid() {
        var w = MicWatch()
        w.heard(at: 0, peak: 0)
        _ = w.check(listening: true, at: 0)
        w.heard(at: 1, peak: 0.3)
        XCTAssertFalse(w.pressEnded(openedAt: 0.5, at: 2), "a sound inside the press")
        XCTAssertFalse(w.flat)
        w.heard(at: 3, peak: 0)
        XCTAssertTrue(w.pressEnded(openedAt: 2.5, at: 3.5))
        XCTAssertTrue(w.flat)
        w.heard(at: 4, peak: 0.1)
        XCTAssertFalse(w.flat)
        var none = MicWatch()
        XCTAssertFalse(none.pressEnded(openedAt: 0, at: 0.1), "nothing heard at all: the engine watch says that")
    }

    /// A live, unmuted call whose microphone went silent is restarted once, then said; audio, or muting, clears it.
    func testASilentMicrophoneIsRestartedOnceThenSaid() {
        var w = MicWatch()
        XCTAssertEqual(w.check(listening: true, at: 0), .none)
        XCTAssertEqual(w.check(listening: true, at: 2), .none)
        XCTAssertEqual(w.check(listening: true, at: 2.5), .restart)
        XCTAssertFalse(w.silent)
        XCTAssertEqual(w.check(listening: true, at: 5), .none)
        XCTAssertTrue(w.silent)
        w.heard(at: 5.1, peak: 0.1)
        XCTAssertFalse(w.silent)
        XCTAssertEqual(w.check(listening: true, at: 7.5), .restart)  // a later silence gets its own restart
        XCTAssertEqual(w.check(listening: false, at: 20), .none)  // muted: nothing is expected, and the count starts over
        XCTAssertEqual(w.check(listening: true, at: 21), .none)
        XCTAssertEqual(w.check(listening: true, at: 23.5), .restart)
    }

    /// An interruption that never sends its "ended" (Siri, a call, a route) left the microphone dead for the rest of
    /// the call: one restart, then only words. While it stays silent it is tried again every 10 s.
    func testASilentMicrophoneIsTriedAgainEvery10Seconds() {
        var w = MicWatch()
        _ = w.check(listening: true, at: 0)
        XCTAssertEqual(w.check(listening: true, at: 2.5), .restart)
        XCTAssertEqual(w.check(listening: true, at: 5), .none)
        XCTAssertTrue(w.silent)
        var restarts: [TimeInterval] = []
        for t in stride(from: 5.5, through: 40, by: 0.5) where w.check(listening: true, at: t) == .restart { restarts.append(t) }
        XCTAssertEqual(restarts, [12.5, 22.5, 32.5], "every 10 s")
        XCTAssertTrue(w.silent, "said all along")
        XCTAssertEqual(MicWatch.retryEvery, 10)
    }

    /// A restart stops the engine, and with it what Pointe was saying: the 10 s retry cut Pointe's voice off every
    /// time while the microphone stayed silent. A restart waits while Pointe speaks, then comes at once.
    func testARetryWaitsWhilePointeSpeaks() {
        var w = MicWatch()
        _ = w.check(listening: true, at: 0)
        XCTAssertEqual(w.check(listening: true, at: 2.5), .restart)
        _ = w.check(listening: true, at: 5)
        var restarts: [TimeInterval] = []
        for t in stride(from: 5.5, through: 40, by: 0.5) where w.check(listening: true, speaking: t >= 10 && t < 20, at: t) == .restart {
            restarts.append(t)
        }
        XCTAssertEqual(restarts, [20, 30, 40], "none while Pointe speaks; the next as soon as it stops")
        XCTAssertTrue(w.silent, "said all along")
        var first = MicWatch()
        _ = first.check(listening: true, speaking: true, at: 0)
        XCTAssertEqual(first.check(listening: true, speaking: true, at: 2.5), .none, "the first restart waits too")
        XCTAssertEqual(first.check(listening: true, speaking: false, at: 5), .restart)
    }
}

private extension LinkMachine {
    /// A dial went out and its own socket opened.
    mutating func dialOpened() {
        dialling(socket: 7)
        opened(socket: 7)
    }
}
