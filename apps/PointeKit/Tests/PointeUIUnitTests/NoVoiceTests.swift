import XCTest
import PointeKit
@testable import PointeUI

/// A Mac with no model key yet (status `no_voice`, tests/test_no_voice.py): the state line says Add a voice, and so does
/// Connect. On the Mac it opens the key window; on the iPhone, where no key is added, the stage says where to add one
/// and offers no button. Never red: it is a step, not a failure.
@MainActor
final class NoVoiceTests: XCTestCase {
    private let call = Call(link: DaemonLink(local: LocalDaemon(endpoint: { nil })))

    private func status(_ extra: String = #", "no_voice": {"vendor": "gemini", "line": "No voice yet: Pointe needs a Gemini key to talk. Approvals, the inbox and alerts work without it."}"#,
                        connected: Bool = false) throws -> API.Status {
        try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": \#(connected), "sessions": []\#(extra)}"#.utf8))
    }

    private func title(_ phase: Call.State, _ status: API.Status?, reach: Reach = .ok) -> String {
        CallTitle.line(phase: phase, reach: reach, status: status, call: call, macName: "studio", dumping: false, talking: false,
                       speaking: false, muted: false)
    }

    func testTheStatusCarriesWhichKeyAndAMacWithoutItCarriesNothing() throws {
        XCTAssertEqual(try status().no_voice, API.NoVoice(vendor: "gemini", line: "No voice yet: Pointe needs a Gemini key to talk. Approvals, the inbox and alerts work without it."))
        XCTAssertNil(try status("").no_voice, "an older Mac, or one with a voice")
        XCTAssertNil(try status(#", "no_voice": null"#).no_voice)
        XCTAssertNil(try status(#", "no_voice": 7"#).no_voice, "a shape this app does not know is no voice problem")
    }

    func testTheStateLineSaysAddAVoiceWithNoCallAndNothingElseWouldBeTrue() throws {
        XCTAssertEqual(title(.off, try status()), "Add a voice")
        XCTAssertEqual(title(.off, try status(connected: true)), ConnectCopy.elsewhere, "a call is up elsewhere: that is the line")
        XCTAssertEqual(title(.off, try status(), reach: .unreachable), ConnectCopy.offTitle(reach: .unreachable, macOnACall: false))
        XCTAssertEqual(title(.off, try status("")), ConnectCopy.notConnected)
    }

    func testConnectIsAddAVoiceOnTheMacAndOnThePhoneTheStageSaysWhere() throws {
        let missing = try XCTUnwrap(try status().no_voice)
        let face = ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: false, noVoice: missing)
        XCTAssertTrue(face.addsVoice)
        XCTAssertFalse(face.bad, "a step, never red")
        if Surface.isMac {
            XCTAssertEqual(face.button, "Add a voice")
            XCTAssertEqual(face.pill, "Add a voice")
            XCTAssertEqual(face.why, missing.line)
        } else {
            XCTAssertEqual(face.button, "", "nothing to press on the phone: the key is added on the Mac")
            XCTAssertEqual(face.pill, "")
            XCTAssertEqual(face.why, ConnectCopy.addVoiceOnMac("gemini"))
        }
        let opened = ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: false, noVoice: missing,
                                      note: ConnectCopy.keyWindow)
        XCTAssertEqual(opened.why, Surface.isMac ? ConnectCopy.keyWindow : ConnectCopy.addVoiceOnMac("gemini"))
    }

    func testAProblemOrADialOrACallElsewhereComesFirst() throws {
        let missing = try XCTUnwrap(try status().no_voice)
        let failed = ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: "The microphone could not start: busy", macOnACall: false, noVoice: missing)
        XCTAssertFalse(failed.addsVoice)
        XCTAssertEqual(failed.button, "Try again")
        XCTAssertFalse(ConnectFace.make(phase: .connecting, reach: .ok, host: "h:1", problem: nil, macOnACall: false, noVoice: missing).addsVoice)
        XCTAssertFalse(ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: true, noVoice: missing).addsVoice)
        let none = ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: false)
        XCTAssertFalse(none.addsVoice)
        XCTAssertEqual(none.button, "Connect")
    }

    func testTheWordsAreThePagesAndNeverSayError() {
        XCTAssertEqual(ConnectCopy.addVoice, "Add a voice")
        XCTAssertEqual(MacCopy.addVoice, ConnectCopy.addVoice)
        XCTAssertEqual(ConnectCopy.addVoiceOnMac("gemini"), "Add a voice on the Mac: Add a voice on its page or in the Pointe app, or pointe key gemini.")
        XCTAssertEqual(ConnectCopy.keyWindow, "A window opened on the Mac: paste the new key there. Pointe checks it and restarts.")
        for line in [ConnectCopy.addVoice, ConnectCopy.addVoiceOnMac("gemini"), ConnectCopy.keyWindow] {
            XCTAssertFalse(line.lowercased().contains("error"))
        }
    }

    #if os(macOS)
    func testTheMenusSayAddAVoiceWhileThereIsNone() throws {
        XCTAssertEqual(MacSession.connectLabel(phase: .off, needsVoice: true), "Add a voice")
        XCTAssertEqual(MacSession.connectLabel(phase: .off, needsVoice: false), MacCopy.connect)
        XCTAssertEqual(MacSession.connectLabel(phase: .live, needsVoice: true), MacCopy.hangUp)
    }
    #endif
}
