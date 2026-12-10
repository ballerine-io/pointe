import XCTest
@testable import PointeUI

final class TalkGateTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_000)

    private func ptt() -> TalkGate { var g = TalkGate(); g.mode = "ptt"; return g }

    private func status(_ json: String) -> API.PTTStatus {
        try! JSONDecoder().decode(API.PTTStatus.self, from: Data(json.utf8))
    }

    func testAlwaysOnSendsEverythingAndIgnoresPresses() {
        var g = TalkGate()
        XCTAssertTrue(g.sends(at: t0))
        g.press(.ring, at: t0)
        XCTAssertFalse(g.isOpen)
    }

    func testPushToTalkSendsNothingUntilHeld() {
        var g = ptt()
        XCTAssertFalse(g.sends(at: t0))
        g.press(.ring, at: t0)
        XCTAssertTrue(g.isOpen)
        XCTAssertTrue(g.sends(at: t0))
    }

    func testOpenWhileAnyHoldIsDown() {
        var g = ptt()
        g.press(.ring, at: t0)
        g.press(.caption, at: t0)
        g.release(.ring, at: t0)
        XCTAssertTrue(g.isOpen, "the caption is still held")
        g.release(.caption, at: t0)
        XCTAssertFalse(g.isOpen)
    }

    func testTheTailKeepsSendingAfterARelease() {
        var g = ptt()
        g.press(.ring, at: t0)
        g.release(.ring, at: t0)
        XCTAssertTrue(g.sends(at: t0.addingTimeInterval(TalkGate.tail - 0.05)))
        XCTAssertFalse(g.sends(at: t0.addingTimeInterval(TalkGate.tail + 0.05)))
    }

    func testAToggleOpensAndClosesAndTheLastEventWins() {
        var g = ptt()
        g.toggle(at: t0)
        XCTAssertTrue(g.isOpen)
        g.press(.ring, at: t0)
        g.release(.ring, at: t0)  // the ring let go last: closed, even though the AirPods had opened it
        XCTAssertFalse(g.isOpen)
        g.press(.ring, at: t0)
        g.toggle(at: t0)  // the AirPods pressed last while the ring is held: closed
        XCTAssertFalse(g.isOpen)
        g.release(.ring, at: t0)
        XCTAssertFalse(g.isOpen)
    }

    func testTheMacClosingAPressItShowedOpenClosesItHere() {
        var g = ptt()
        g.press(.ring, at: t0)
        XCTAssertNil(g.follow(status(#"{"mode":"ptt","open":false,"closed_why":"held too long"}"#)),
                     "an earlier press's close, before the Mac showed this one open")
        XCTAssertTrue(g.isOpen)
        XCTAssertNil(g.follow(status(#"{"mode":"ptt","open":true,"closed_why":""}"#)))
        XCTAssertEqual(g.follow(status(#"{"mode":"ptt","open":false,"closed_why":"held too long"}"#)), "held too long")
        XCTAssertFalse(g.isOpen)
        XCTAssertFalse(g.sends(at: t0), "the Mac's gate is shut: no tail")
    }

    func testAReleasedCloseDoesNotCloseANewPress() {
        var g = ptt()
        g.press(.ring, at: t0)
        _ = g.follow(status(#"{"open":true}"#))
        XCTAssertNil(g.follow(status(#"{"open":false,"closed_why":"released"}"#)))
        XCTAssertTrue(g.isOpen)
    }

    func testAReconnectStartsClosed() {
        var g = ptt()
        g.toggle(at: t0)
        g.reset()
        XCTAssertFalse(g.isOpen)
        XCTAssertFalse(g.sends(at: t0))
    }

    func testTheControlMessage() throws {
        let text = TalkGate.message(open: true, at: Date(timeIntervalSince1970: 12.5))
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any])
        XCTAssertEqual(json["type"] as? String, "ptt")
        XCTAssertEqual(json["open"] as? Bool, true)
        XCTAssertEqual(json["at"] as? Int, 12_500)
    }

    func testInAMeetingTheRoomIsSentWithoutAPressAndStopsAfter() {
        var g = ptt()
        XCTAssertFalse(g.sends(at: t0))
        _ = g.follow(status(#"{"mode":"ptt","open":false,"closed_why":"","room_heard":true}"#))
        XCTAssertTrue(g.roomHeard)
        XCTAssertTrue(g.sends(at: t0))
        XCTAssertFalse(g.isOpen)  // the room is heard; the user is not talking to Pointe
        _ = g.follow(status(#"{"mode":"ptt","open":false,"closed_why":"","room_heard":false}"#))
        XCTAssertFalse(g.sends(at: t0))
    }

    func testTheRingShowsThePhonesPressAndTheMacsGateOnlyWhileItHoldsNone() {
        var g = ptt()
        XCTAssertTrue(g.shows(macOpen: true), "no press of its own yet: the Mac's open gate shows (a shortcut, the demo)")
        XCTAssertFalse(g.shows(macOpen: false))
        g.press(.ring, at: t0)
        XCTAssertTrue(g.shows(macOpen: false), "the press shows at the touch, before the Mac's status")
        g.release(.ring, at: t0.addingTimeInterval(1))
        XCTAssertFalse(g.shows(macOpen: true), "the status still says open after a lift: the lift wins, and a new press is not swallowed")
        g.press(.ring, at: t0.addingTimeInterval(1.1))
        XCTAssertTrue(g.isOpen && g.shows(macOpen: true))
        g.reset()
        XCTAssertTrue(g.shows(macOpen: true), "a new call: nothing let go yet")
    }

    func testTheLinesForAPressTheMacClosedAreThePages() {
        XCTAssertEqual(TalkGate.closedLine("held too long", style: .hold), "Talk closed after 90 s: press again")
        XCTAssertEqual(TalkGate.closedLine("held too long", style: .tap), "Talk closed after 90 s: tap again")
        XCTAssertEqual(TalkGate.closedLine("no audio", style: .tap), "Talk closed: no audio reached the Mac")
    }

    func testTheMacsShortcutOpensAndClosesThePressAndIsIgnoredWhenAlwaysOn() {
        var g = ptt()
        g.set(open: true, at: t0)
        XCTAssertTrue(g.isOpen)
        XCTAssertTrue(g.sends(at: t0))
        g.set(open: true, at: t0)  // said again: still the one press
        XCTAssertTrue(g.isOpen)
        g.set(open: false, at: t0)
        XCTAssertFalse(g.isOpen)
        var always = TalkGate()
        always.set(open: true, at: t0)
        XCTAssertFalse(always.isOpen, "always on: the Mac's gate takes no press, and the phone shows none")
    }

    func testStatusAndPrefsDecodeWithAndWithoutPushToTalk() throws {
        let prefs = try JSONDecoder().decode(API.Prefs.self, from: Data(#"{"microphone":"ptt"}"#.utf8))
        XCTAssertEqual(prefs.microphone, "ptt")
        XCTAssertEqual(try JSONDecoder().decode(API.Prefs.self, from: Data("{}".utf8)).microphone, "always")
        let old = try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected":true,"sessions":[]}"#.utf8))
        XCTAssertNil(old.ptt)
    }
}

/// Hold or tap: the device's choice, with the page's words (tests/test_ptt_modes.py reads both).
final class TalkStyleTests: XCTestCase {
    func testStoredPerDeviceAndHoldByDefault() {
        let defaults = UserDefaults(suiteName: "TalkStyleTests")!
        defaults.removePersistentDomain(forName: "TalkStyleTests")
        defer { defaults.removePersistentDomain(forName: "TalkStyleTests") }
        XCTAssertEqual(TalkStyle.stored(in: defaults), .hold)
        defaults.set("tap", forKey: TalkStyle.key)
        XCTAssertEqual(TalkStyle.stored(in: defaults), .tap)
        defaults.set("lean", forKey: TalkStyle.key)
        XCTAssertEqual(TalkStyle.stored(in: defaults), .hold, "an unknown value is the default, not a crash")
    }

    func testTheWordsAreThePages() {
        XCTAssertEqual(TalkStyle.allCases.map(\.rawValue), ["hold", "tap"])
        XCTAssertEqual(TalkStyle.hold.label, "Hold to talk")
        XCTAssertEqual(TalkStyle.tap.label, "Tap to talk")
        XCTAssertEqual(TalkStyle.hold.talkingLine, "Talking")
        XCTAssertEqual(TalkStyle.tap.talkingLine, "Talking · tap to send")
        XCTAssertEqual(TalkStyle.sentLine, "Sent")
        XCTAssertEqual(TalkStyle.shortPressLine, "Hold to talk · or choose Tap to talk in Settings")
        XCTAssertEqual(TalkStyle.shortPress, 0.25)
    }
}

/// A press while the call is placed or its link dialled again was lost without a word (and on the Mac the shortcut
/// pulled the window over the editor). It is said, and a press the link's drop cut is said too.
@MainActor
final class TalkNotReadyTests: XCTestCase {
    func testAPressBeforeTheLinkIsUpSaysToPressAgain() {
        XCTAssertEqual(TalkGate.notReady(.connecting), "Connecting: press again")
        XCTAssertEqual(TalkGate.notReady(.reconnecting), "Reconnecting: press again")
        XCTAssertNil(TalkGate.notReady(.live), "taken")
        XCTAssertNil(TalkGate.notReady(.off), "no call: the caller offers Connect")
        XCTAssertEqual(TalkGate.droppedMidPress, "The connection dropped during the press: say it again")
        let page = try! Repo.text("pointe/ui.html")  // the page's EARLY_COPY says the same
        XCTAssertTrue(page.contains("connecting: '\(TalkGate.notReady(.connecting)!)', reconnecting: '\(TalkGate.notReady(.reconnecting)!)'"))
        XCTAssertTrue(page.contains("dropped: '\(TalkGate.droppedMidPress)'"))
    }

    #if DEBUG  // Call.drive, the tests' hand on the link, is in Debug builds only
    /// The guard itself, on a Call: while it is placed or dialled again a press, a tap-to-talk toggle or the Mac's
    /// shortcut opens nothing (nothing would reach the Mac) and the state line says to press again.
    func testAPressWhileTheCallIsPlacedOrRedialledOpensNothingAndSaysSo() {
        let call = Call(link: DaemonLink(local: LocalDaemon(endpoint: { nil })))
        call.setMicrophone("ptt")
        call.drive { $0.start(); return .none }
        XCTAssertEqual(call.state, .connecting)
        call.talkPress(.ring)
        XCTAssertFalse(call.talk.isOpen, "nothing opens before the Mac answers")
        XCTAssertEqual(call.talkNote, "Connecting: press again")
        call.talkToggle()
        XCTAssertFalse(call.talk.isOpen)
        call.drive {
            $0.answered(token: "tok")
            return $0.dropped(code: 1006, http: nil, reason: "", place: "this Mac", random: 0)
        }
        XCTAssertEqual(call.state, .reconnecting)
        call.talkPress(.shortcut)
        XCTAssertFalse(call.talk.isOpen)
        XCTAssertEqual(call.talkNote, "Reconnecting: press again")
        call.drive { $0.answered(token: "tok"); return .none }
        XCTAssertEqual(call.state, .live)
        call.talkPress(.ring)
        XCTAssertTrue(call.talk.isOpen, "live: the press is taken")
        call.talkRelease(.ring)
    }

    /// "Sending…" after a release stayed up to 10 s over "Reconnecting…" when the link dropped meanwhile: the press's
    /// words may not have reached the Mac, and that is said, as for a drop during the press.
    func testADropAfterTheReleaseSaysSo() {
        let call = Call(link: DaemonLink(local: LocalDaemon(endpoint: { nil })))
        call.follow(try! JSONDecoder().decode(API.PTTStatus.self, from: Data(#"{"mode":"ptt","open":false,"last":null}"#.utf8)))
        call.drive { $0.start(); $0.answered(token: "tok"); return .none }
        call.talkPress(.ring)
        Thread.sleep(forTimeInterval: TalkStyle.shortPress + 0.05)  // a real press, not a tap
        call.talkRelease(.ring)
        XCTAssertEqual(call.talkNote, PressReport.sending)
        call.drive { $0.dropped(code: 1006, http: nil, reason: "", place: "this Mac", random: 0) }
        XCTAssertEqual(call.state, .reconnecting)
        XCTAssertEqual(call.talkNote, TalkGate.droppedMidPress)
    }
    #endif

    /// The Mac's talk shortcut while a call is placed or redialled is the call's (said there, no window pulled over the
    /// editor); only with no call does the caller bring the window forward.
    func testTheMacsShortcutIsTheCallsWhileItIsPlacedOrRedialled() {
        XCTAssertTrue(TalkGate.shortcutIsTheCalls(.connecting))
        XCTAssertTrue(TalkGate.shortcutIsTheCalls(.reconnecting))
        XCTAssertTrue(TalkGate.shortcutIsTheCalls(.live))
        XCTAssertFalse(TalkGate.shortcutIsTheCalls(.off))
    }

    /// A demo draws a live call on a Call that is off: its presses still open the gate there (PushToTalkUITests).
    func testWithNoCallThePressIsTheDemosAndSaysNothing() {
        let call = Call(link: DaemonLink(local: LocalDaemon(endpoint: { nil })))
        call.setMicrophone("ptt")
        call.talkPress(.ring)
        XCTAssertTrue(call.talk.isOpen)
        XCTAssertNil(call.talkNote, "nothing to say: no call is being placed")
        call.talkRelease(.ring)
        XCTAssertFalse(call.talk.isOpen)
    }
}

/// What became of a press (status ptt.last): "Sending…" from the release until the Mac says, then "Sent" or why
/// nothing went. A press that heard nothing said "Sent" and then nothing at all.
final class PressReportTests: XCTestCase {
    private func ptt(_ json: String) -> API.PTTStatus {
        try! JSONDecoder().decode(API.PTTStatus.self, from: Data(json.utf8))
    }

    func testTheReleaseWaitsForTheMacsWordOnThatPress() {
        var r = PressReport()
        XCTAssertNil(r.follow(ptt(#"{"mode":"ptt","open":false,"last":{"at":100,"sent":true,"why":"sent","bytes":9000}}"#)),
                     "an earlier press's outcome, before this one")
        XCTAssertTrue(r.closed(), "a Mac that tells outcomes: Sending… until it does")
        XCTAssertNil(r.follow(ptt(#"{"mode":"ptt","open":false,"last":{"at":100,"sent":true,"why":"sent","bytes":9000}}"#)),
                     "still the earlier press")
        let last = r.follow(ptt(#"{"mode":"ptt","open":false,"last":{"at":105,"sent":false,"why":"nothing_heard","bytes":32000}}"#))
        XCTAssertEqual(last?.why, "nothing_heard")
        XCTAssertNil(r.follow(ptt(#"{"mode":"ptt","open":false,"last":{"at":105,"sent":false,"why":"nothing_heard","bytes":32000}}"#)),
                     "said once")
    }

    func testAFirstPressWaitsFromNoOutcomeYet() {
        var r = PressReport()
        XCTAssertNil(r.follow(ptt(#"{"mode":"ptt","open":false,"last":null}"#)))
        XCTAssertTrue(r.closed())
        XCTAssertEqual(r.follow(ptt(#"{"mode":"ptt","last":{"at":1,"sent":true,"why":"sent","bytes":10}}"#))?.sent, true)
    }

    func testAnOlderMacThatTellsNothingIsSentAtOnce() {
        var r = PressReport()
        XCTAssertNil(r.follow(ptt(#"{"mode":"ptt","open":false}"#)))
        XCTAssertFalse(r.closed(), "no ptt.last on that Mac: Sent at the release, as before")
    }

    /// A press the call's end cut off gets an outcome of its own (why "call_ended"): before, it got none.
    func testAPressTheCallsEndCutOffIsSaid() throws {
        let last = try JSONDecoder().decode(API.PTTLast.self, from: Data(#"{"at":1,"sent":false,"why":"call_ended","bytes":100}"#.utf8))
        XCTAssertEqual(PressReport.line(last, style: .hold), "The call ended during the press: say it again")
        XCTAssertEqual(PressReport.line(last, style: .tap), "The call ended during the press: say it again")
    }

    func testEachOutcomeHasItsLine() {
        func last(_ sent: Bool, _ why: String, _ bytes: Int = 100) -> API.PTTLast {
            try! JSONDecoder().decode(API.PTTLast.self, from: Data(#"{"at":1,"sent":\#(sent),"why":"\#(why)","bytes":\#(bytes)}"#.utf8))
        }
        XCTAssertEqual(PressReport.sending, "Sending…")
        XCTAssertEqual(PressReport.line(last(true, "sent"), style: .hold), "Sent")
        XCTAssertEqual(PressReport.line(last(true, "timeout"), style: .hold), "Sent", "what was heard went")
        XCTAssertEqual(PressReport.line(last(false, "nothing_heard"), style: .hold), "Nothing heard: hold, speak, then let go")
        XCTAssertEqual(PressReport.line(last(false, "nothing_heard"), style: .tap), "Nothing heard: tap, speak, then tap again")
        XCTAssertEqual(PressReport.line(last(false, "no_audio", 0), style: .hold), "No sound reached Pointe: check the microphone")
        XCTAssertEqual(PressReport.line(last(false, "ears_reconnecting"), style: .hold), "The ears were reconnecting: say it again")
        XCTAssertEqual(PressReport.line(last(false, "timeout"), style: .hold), "Nothing heard: hold, speak, then let go")
        XCTAssertEqual(PressReport.line(last(false, "something new"), style: .hold), "Nothing heard: hold, speak, then let go")
        XCTAssertFalse(PressReport.line(last(true, "sent"), style: .hold).contains("\u{2014}"))
    }

    /// The page says the same lines (PRESS_COPY in ui.html).
    func testTheLinesAreThePages() throws {
        let page = try Repo.text("pointe/ui.html")
        func last(_ why: String) -> API.PTTLast {
            try! JSONDecoder().decode(API.PTTLast.self, from: Data(#"{"at":1,"sent":false,"why":"\#(why)","bytes":0}"#.utf8))
        }
        XCTAssertTrue(page.contains("sending: '\(PressReport.sending)'"))
        XCTAssertTrue(page.contains("noAudio: '\(PressReport.line(last("no_audio"), style: .hold))'"))
        XCTAssertTrue(page.contains("earsReconnecting: '\(PressReport.line(last("ears_reconnecting"), style: .hold))'"))
        XCTAssertTrue(page.contains("tap ? '\(PressReport.line(last("nothing_heard"), style: .tap))' : '\(PressReport.line(last("nothing_heard"), style: .hold))'"))
    }
}

/// The talk shortcut in Always on (the Mac's ⌃⌥Space, the window's Space, the bubble): a tap turns the microphone off or
/// on, and a hold talks. Press, speak, let go muted the microphone, and the next sentences went nowhere.
final class AlwaysOnKeyTests: XCTestCase {
    func testAHoldNeverEndsMuted() {
        var key = AlwaysOnKey()
        XCTAssertFalse(key.down(at: 10, muted: false), "the microphone stays on while the key is held")
        XCTAssertEqual(key.up(at: 11.5), false, "a hold leaves it on")
        XCTAssertFalse(key.down(at: 20, muted: true), "held while muted: on at once, so the words are heard")
        XCTAssertEqual(key.up(at: 21), false)
    }

    func testATapTurnsTheMicrophoneOffOrOn() {
        var key = AlwaysOnKey()
        XCTAssertFalse(key.down(at: 10, muted: false))
        XCTAssertEqual(key.up(at: 10.1), true, "a tap mutes")
        XCTAssertFalse(key.down(at: 12, muted: true))
        XCTAssertEqual(key.up(at: 12.1), false, "a second tap turns it on again")
    }

    func testAKeyUpWithNoDownChangesNothing() {
        var key = AlwaysOnKey()
        XCTAssertNil(key.up(at: 5), "the down went to another mode, or the call came up between them")
        _ = key.down(at: 6, muted: false)
        _ = key.up(at: 6.1)
        XCTAssertNil(key.up(at: 6.2), "one up per down")
    }

    func testTheHintSaysWhatTheKeyDoes() {
        XCTAssertEqual(AlwaysOnKey.hint(shortcut: "⌃⌥Space"), "⌃⌥Space: mic on/off")
        XCTAssertEqual(AlwaysOnKey.tap, TalkStyle.shortPress, "a tap is what Hold to talk calls a short press")
    }
}

/// A press is one message: its words show as a draft until the Mac sends them (tests/test_ptt_message.py holds the page's).
final class TalkDraftTests: XCTestCase {
    func testThePressDraftIsLabelledUntilItIsSent() {
        XCTAssertEqual(TalkDraft.line(draft: true, open: true), "Draft · not sent yet")
        XCTAssertEqual(TalkDraft.line(draft: true, open: false), "Sending", "closed: the last words are being finalized")
        XCTAssertNil(TalkDraft.line(draft: false, open: true), "sent, or always on: the usual live bubble")
        XCTAssertNil(TalkDraft.line(draft: nil, open: true), "an older Mac says nothing about drafts")
    }

    func testTheDraftFlagDecodesAndAnOlderMacSendsNone() throws {
        let now = try JSONDecoder().decode(API.PTTStatus.self, from: Data(#"{"mode":"ptt","open":true,"draft":true}"#.utf8))
        XCTAssertEqual(now.draft, true)
        let old = try JSONDecoder().decode(API.PTTStatus.self, from: Data(#"{"mode":"ptt","open":true}"#.utf8))
        XCTAssertNil(old.draft)
    }
}
