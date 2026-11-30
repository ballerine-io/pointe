import XCTest

/// Quick settings (docs/features/quick-settings.md), on the -demo fixtures: no Mac needed. A reply length and a speed
/// set in the sheet are kept in the call's status (the sheet shows them again when reopened, and the header's button
/// carries its dot); a voice with no speed number (Gemini) shows the speed greyed, with the reason and the key that
/// brings it. WhisperUITests holds the sheet's tour. Screenshots go to PARITY_SHOTS.
@MainActor
final class QuickSettingsUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }

    private func launch(_ screen: String) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-demoEnglish", "-pointe.theme", "light"]
        app.launch()
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["PARITY_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    func testALengthAndASpeedSetInTheSheetAreKept() {
        launch("request")  // Clean up my words off: every quick setting at its default
        let button = app.buttons["quickButton"]
        XCTAssertTrue(button.waitForExistence(timeout: 15))
        XCTAssertEqual((button.value as? String) ?? "", "", "at the defaults: no dot")
        button.tap()
        let length = app.segmentedControls["quickLength"], speed = app.segmentedControls["quickSpeed"]
        XCTAssertTrue(length.waitForExistence(timeout: 5))
        length.buttons["Detailed"].tap()
        XCTAssertEqual(any("quickLengthHint").label, "The answer, then why, and the caveat that matters.")
        speed.buttons["Slower"].tap()
        XCTAssertEqual(any("quickSpeedHint").label, "0.9× normal speed.")
        app.buttons["Done"].tap()
        XCTAssertTrue(length.waitForNonExistence(timeout: 5))
        XCTAssertEqual(button.value as? String, "Changed", "off its defaults: the dot")

        button.tap()
        XCTAssertTrue(length.waitForExistence(timeout: 5))
        XCTAssertTrue(length.buttons["Detailed"].isSelected, "the length is kept")
        XCTAssertTrue(speed.buttons["Slower"].isSelected, "the speed is kept")
        XCTAssertEqual(any("quickSpeedHint").label, "0.9× normal speed.")
        shot("iphone-quick-kept")
    }

    func testAVoiceWithNoSpeedNumberShowsTheSpeedGreyedWithWhyAndTheKey() {
        launch("speedGreyed")
        let button = app.buttons["quickButton"]
        XCTAssertTrue(button.waitForExistence(timeout: 15))
        button.tap()
        XCTAssertTrue(app.segmentedControls["quickLength"].waitForExistence(timeout: 5), "the length still shows")
        XCTAssertFalse(app.segmentedControls["quickSpeed"].exists, "no speed to set on this voice")
        let why = any("quickSpeedGreyed")
        XCTAssertTrue(why.exists, "the speed is greyed, not hidden")
        XCTAssertEqual(why.label, "Gemini Flash has no speed number, only a style prompt, so a speed would be a guess.")
        XCTAssertEqual(any("quickSpeedUnlock").label, "Speaking speed: choose ElevenLabs v4 Turbo in Settings, Voices. Its key is already saved")
        shot("iphone-quick-speed-greyed")
    }
}
