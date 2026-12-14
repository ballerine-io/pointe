import XCTest

/// The owner-voice lock, on the -demo fixtures: no Mac needed, so these run in every UI test pass. Screenshots go to
/// TEST_RUNNER_VOICE_LOCK_SHOTS when it names a folder.
@MainActor
final class VoiceLockUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }

    private func launch(_ screen: String) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen]
        app.launch()
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["VOICE_LOCK_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    private func text(_ fragment: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS[c] %@", fragment)).firstMatch
    }

    private func openSheet() {
        let item = app.settingsItem("Voice lock", .button)
        XCTAssertTrue(item.waitForExistence(timeout: 5), "Voice lock is in Settings")
        item.tap()
        XCTAssertTrue(app.navigationBars["Voice lock"].waitForExistence(timeout: 5), "the sheet opens")
    }

    private func help() -> String { any("voiceLockHelp").label }

    /// The invite had three buttons in one row: Teach my voice, Not now and Skip, and Not now beside Skip read as one.
    /// Two buttons now, and never being asked again a quiet link under them, as on the page.
    func testTheInviteHasTwoButtonsAndAQuietDontAskAgainUnderThem() {
        let status = #"{"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "", "talk": [], "#
            + #""sessions": [{"name": "billing/main", "working": true, "waiting": false, "needs": null}], "#
            + #""voice_invite": {"kind": "first"}}"#
        app = XCUIApplication()
        app.launchArguments = ["-demo", "call", "-demoEnglish", "-demoStatus", status]
        app.launch()
        let teach = app.buttons["voiceInviteTeach"], notNow = app.buttons["voiceInviteNotNow"], skip = app.buttons["voiceInviteSkip"]
        XCTAssertTrue(teach.waitForExistence(timeout: 15), "the invite shows")
        XCTAssertEqual(teach.label, "Teach my voice")
        XCTAssertEqual(notNow.label, "Not now")
        XCTAssertEqual(skip.label, "Don\u{2019}t ask again")
        XCTAssertEqual(teach.frame.midY, notNow.frame.midY, accuracy: 2, "the two buttons share their row")
        XCTAssertGreaterThan(skip.frame.minY, max(teach.frame.maxY, notNow.frame.maxY), "Don't ask again is under them, not a third button")
        XCTAssertLessThan(skip.frame.height, teach.frame.height, "a quiet link, smaller than the buttons")
        shot("voice-invite-first")
        skip.tap()
        XCTAssertTrue(teach.waitForNonExistence(timeout: 5), "answered: the invite goes at once")
    }

    /// Ends the owner check a tap started, which fails it. A simulator without a passcode fails it at once; one with a
    /// passcode shows the system's "Enter iPhone Passcode" sheet, which with the hardware keyboard has no keypad and no
    /// Cancel (a run found it so, a few seconds after the tap, and it stayed over the app). Sending the app to the
    /// background cancels a check in flight whatever its sheet looks like, so it is done every time, after the sheet
    /// had its chance to come up.
    private func endOwnerCheck() {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let prompt = springboard.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS[c] %@", "Passcode")).firstMatch
        _ = prompt.waitForExistence(timeout: 8)
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(NSPredicate(format: "state != %d", XCUIApplication.State.runningForeground.rawValue).wait(for: app, timeout: 10),
                      "Pointe went to the background")
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10), "and came back")
        XCTAssertTrue(prompt.waitForNonExistence(timeout: 5), "no passcode sheet over Pointe")
    }

    func testNotEnrolledShowsTheEnrolmentCardAndOnlyOff() throws {
        launch("voiceLock")
        openSheet()
        XCTAssertTrue(text("Pointe can learn your voice").exists, "the intro")
        XCTAssertTrue(app.buttons["Teach my voice"].isEnabled, "the demo call is live")
        XCTAssertTrue(app.buttons["voiceLevel-off"].isEnabled)
        for level in ["approvals", "commands", "everything"] {
            XCTAssertFalse(app.buttons["voiceLevel-\(level)"].isEnabled, "\(level) needs a voiceprint")
        }
        XCTAssertEqual(help(), "Any voice works, as before.")
        XCTAssertEqual(any("voiceLockNeedsVoice").label, "Teach Pointe your voice to use the other levels.", "why the others are off")
        XCTAssertFalse(any("voiceIgnored").exists, "nothing ignored, no counter")
        shot("voice-lock-new")
    }

    func testEnrolling() throws {
        launch("voiceLockEnrolling")
        openSheet()
        XCTAssertTrue(text("Read this line aloud").exists)
        XCTAssertEqual(any("enrolLine").label, "Pack my box with five dozen jugs.")
        XCTAssertTrue(text("42%").exists)
        XCTAssertTrue(text("Didn't count: too quiet").exists)
        XCTAssertTrue(text("Downloading the voice model (40 MB, once)").exists)
        XCTAssertTrue(app.buttons["Cancel"].exists)
        shot("voice-lock-enrolling")
    }

    func testEnrolledLevelsIgnoredAndUnsure() throws {
        launch("voiceLockEnrolled")
        XCTAssertTrue(any("voiceUnsure").waitForExistence(timeout: 15), "three unsure yeses beside the request card")
        XCTAssertEqual(any("voiceUnsure").label, "Tap to approve, or teach it again.")

        let ignored = app.buttons["voiceIgnored"]
        XCTAssertEqual(ignored.label, "2 ignored (not your voice)")
        shot("voice-lock-call")
        ignored.tap()
        XCTAssertTrue(app.navigationBars["Ignored"].waitForExistence(timeout: 5))
        XCTAssertTrue(text("2.4 s").exists)
        XCTAssertTrue(text("tell docs to delete the branch").exists, "the words, when the Mac sent them")
        XCTAssertTrue(text("1.8 s").exists)
        shot("voice-lock-ignored")
        app.navigationBars["Ignored"].buttons["Done"].tap()

        openSheet()
        XCTAssertTrue(text("Learned on: iPhone · AirPods Pro").exists)
        XCTAssertTrue(app.buttons["deleteVoiceprint-iPhone"].exists)
        XCTAssertTrue(app.buttons["Add this device"].exists)
        XCTAssertTrue(app.buttons["Delete my voiceprint"].exists)
        XCTAssertEqual(help(), "A spoken yes counts only in your voice. A no counts from anyone.")
        XCTAssertFalse(any("voiceLockNeedsVoice").exists, "every level is open: no reason to give")
        shot("voice-lock-enrolled")

        // Raising needs nothing.
        app.buttons["voiceLevel-commands"].tap()
        XCTAssertTrue(NSPredicate(format: "label == %@", "Only your voice reaches Pointe. Other voices are listed as ignored, with their words.")
            .evaluate(with: any("voiceLockHelp")), "raised to Commands: \(help())")

        // Lowering needs the owner. A simulator without a passcode fails the check at once; one with a passcode asks, and
        // the test ends the check. Either way nothing changes.
        app.buttons["voiceLevel-off"].tap()
        endOwnerCheck()
        XCTAssertTrue(app.navigationBars["Voice lock"].waitForExistence(timeout: 5), "the sheet is still open")
        XCTAssertEqual(help(), "Only your voice reaches Pointe. Other voices are listed as ignored, with their words.")

        // Deleting asks once, then needs the owner too.
        app.buttons["Delete my voiceprint"].tap()
        XCTAssertTrue(text("Delete your voiceprint from this Mac? The lock turns off.").waitForExistence(timeout: 5))
    }
}
