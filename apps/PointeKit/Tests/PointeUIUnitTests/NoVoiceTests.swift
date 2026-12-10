import XCTest
import PointeKit
@testable import PointeUI

/// A Mac with no model key yet (status `no_voice`, tests/test_no_voice.py): the state line says Add a voice, and so does
/// Connect. On the Mac it opens the key window; on the iPhone, where no key is added, the stage says where to add one
/// and offers no button. Never red: it is a step, not a failure.
@MainActor
final class NoVoiceTests: XCTestCase {
    private let call = Call(link: DaemonLink(local: LocalDaemon(endpoint: { nil })))

    private func status(_ extra: String = #", "no_voice": {"vendor": "gemini", "line": "No voice yet: Pointe needs a Gemini key to talk. Approvals, holds and sessions waiting at a terminal work without it."}"#,
                        connected: Bool = false) throws -> API.Status {
        try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": \#(connected), "sessions": []\#(extra)}"#.utf8))
    }

    private func title(_ phase: Call.State, _ status: API.Status?, reach: Reach = .ok) -> String {
        CallTitle.line(phase: phase, reach: reach, status: status, call: call, macName: "studio", dumping: false, talking: false,
                       speaking: false, muted: false)
    }

    func testTheStatusCarriesWhichKeyAndAMacWithoutItCarriesNothing() throws {
        XCTAssertEqual(try status().no_voice, API.NoVoice(vendor: "gemini", line: "No voice yet: Pointe needs a Gemini key to talk. Approvals, holds and sessions waiting at a terminal work without it."))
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
                                      note: ConnectCopy.voiceWindow)
        XCTAssertEqual(opened.why, Surface.isMac ? ConnectCopy.voiceWindow : ConnectCopy.addVoiceOnMac("gemini"))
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
        XCTAssertEqual(ConnectCopy.addVoiceOnMac("gemini"), "Add a voice on the Mac's Pointe page or in its Pointe app, or run pointe key gemini there.")
        XCTAssertEqual(ConnectCopy.typeNoVoice, "Once Pointe has a voice, tap the keyboard to type", "the page's typeNoVoice")
        XCTAssertEqual(ConnectCopy.hint(addsVoice: true), ConnectCopy.typeNoVoice)
        XCTAssertEqual(ConnectCopy.hint(addsVoice: false), ConnectCopy.typeLaterHere)
        for line in [ConnectCopy.addVoice, ConnectCopy.addVoiceOnMac("gemini"), ConnectCopy.voiceWindow] {
            XCTAssertFalse(line.lowercased().contains("error"))
        }
    }

    private func api(_ status: Int, _ reply: String) -> API {
        HubStub.reply = (status, reply); HubStub.bodies = []
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [HubStub.self]
        return API(pairing: Demo.pairing, session: URLSession(configuration: config))
    }

    func testAddAVoiceAsksPointeOnTheMacAndALookAgainAsksItToo() async throws {
        try await api(200, "{}").addVoice(vendor: "gemini")
        XCTAssertEqual(HubStub.bodies.first?["path"] as? String, "/voice/key")
        XCTAssertEqual((HubStub.bodies.first?["body"] as? [String: Any])?["vendor"] as? String, "gemini")
        try await api(200, #"{"no_voice": null}"#).recheckVoice()
        XCTAssertEqual(HubStub.bodies.first?["path"] as? String, "/voice/recheck")
    }

    /// The window's button, the menu bar item and the Call menu: one line on the stage for what happened, never silence.
    func testWhatAddAVoiceDidIsSaidWhicheverWayItWasAskedFor() async {
        XCTAssertEqual(VoiceNote.after(nil), ConnectCopy.voiceWindow)
        XCTAssertEqual(ConnectCopy.voiceWindow, "A window opened on the Mac: paste the key there. Pointe checks it and restarts.")
        do { try await api(403, #"{"detail": "add a key at the Mac"}"#).addVoice(vendor: "gemini"); XCTFail() } catch {
            XCTAssertEqual(VoiceNote.after(error), "Add a key at the Mac.")
        }
        XCTAssertEqual(VoiceNote.after(URLError(.cannotConnectToHost)), ConnectCopy.voiceNoAnswer)
        XCTAssertFalse(ConnectCopy.voiceNoAnswer.lowercased().contains("error"))
    }

    // A Keychain that would not give the key (status no_voice.keychain): the key is there, so not Add a voice, which
    // would save it again. The page's CONNECT_COPY.cantRead and stillCantRead.
    private let locked = #", "no_voice": {"vendor": "gemini", "keychain": true, "line": "Pointe could not read its Gemini key from the Keychain: unlock the Keychain, or choose Always Allow when it asks, then try again."}"#

    func testALockedKeychainSaysPointeCannotReadItsKeyWithTryAgain() throws {
        XCTAssertEqual(ConnectCopy.cantRead, "Pointe can't read its key")
        XCTAssertEqual(ConnectCopy.stillCantRead, "Pointe still could not read the key.")
        let missing = try XCTUnwrap(try status(locked).no_voice)
        XCTAssertTrue(missing.locked)
        XCTAssertFalse(try XCTUnwrap(try status().no_voice).locked)
        XCTAssertEqual(title(.off, try status(locked)), "Pointe can't read its key")
        let face = ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: false, noVoice: missing)
        XCTAssertTrue(face.readsKey)
        XCTAssertFalse(face.bad)
        XCTAssertEqual(face.why, missing.line, "on the phone too: the line says what to do on the Mac")
        XCTAssertEqual(face.button, Surface.isMac ? "Try again" : "")
        XCTAssertEqual(face.pill, face.button)
        XCTAssertFalse(ConnectFace.make(phase: .off, reach: .ok, host: "h:1", problem: nil, macOnACall: false,
                                        noVoice: try XCTUnwrap(try status().no_voice)).readsKey)
    }

    func testTryAgainAsksTheMacToReadTheKeyAndSaysWhenItStillCannot() async throws {
        let still = try await api(200, #"{"no_voice": {"vendor": "gemini", "keychain": true, "line": "x"}}"#).recheckVoice()
        XCTAssertEqual(HubStub.bodies.first?["path"] as? String, "/voice/recheck")
        XCTAssertEqual(VoiceNote.afterRecheck(still, nil), ConnectCopy.stillCantRead)
        let read = try await api(200, #"{"no_voice": null}"#).recheckVoice()
        XCTAssertNil(VoiceNote.afterRecheck(read, nil), "read: Connect is back")
        do { _ = try await api(403, #"{"detail": "Try again on the Mac itself."}"#).recheckVoice(); XCTFail() } catch {
            XCTAssertEqual(VoiceNote.afterRecheck(nil, error), "Try again on the Mac itself.")
        }
    }

    #if os(macOS)
    func testTheMenusSayAddAVoiceWhileThereIsNone() throws {
        XCTAssertEqual(MacSession.connectLabel(phase: .off, needsVoice: true), "Add a voice")
        XCTAssertEqual(MacSession.connectLabel(phase: .off, needsVoice: false), MacCopy.connect)
        XCTAssertEqual(MacSession.connectLabel(phase: .live, needsVoice: true), MacCopy.hangUp)
        XCTAssertEqual(MacSession.connectLabel(phase: .off, needsVoice: true, keyLocked: true), "Try again")
        XCTAssertEqual(MacSession.connectLabel(phase: .live, needsVoice: true, keyLocked: true), MacCopy.hangUp)
    }
    #endif
    /// A refused key had "Fix the key" on the page and nothing in the apps. One entry point does it for the call screen
    /// and for Settings: on this Mac its key window; on the phone, where to fix it. Never silent.
    func testFixTheKeyOpensTheKeyWindowOnTheMacAndSaysWhereOnThePhone() async throws {
        let page = try Repo.text("pointe/ui.html")
        XCTAssertTrue(page.contains("keyWindow: '\(ConnectCopy.keyWindow)'"), "the page's words")
        XCTAssertTrue(page.contains("fixOnMac: vendor => `Fix it on the Mac: Settings → Model keys there, or pointe key ${vendor}.`"))
        XCTAssertEqual(ConnectCopy.fixOnMac("anthropic"), "Fix it on the Mac: Settings → Model keys there, or pointe key anthropic.")
        let said = await Connect.fixKey(vendor: "anthropic", api: call.api)
        if Surface.isMac {
            XCTAssertEqual(said, ConnectCopy.voiceNoAnswer, "no Pointe answered on this Mac: said, not swallowed")
        } else {
            XCTAssertEqual(said, ConnectCopy.fixOnMac("anthropic"), "the key window opens on the Mac, not here")
        }
    }
}
