import XCTest

/// Voices (docs/features/voices.md), on the -demo fixtures: no Mac needed, and the demo's previews are silence.
/// Settings has Voices; the sheet names Pointe's voice for each language and each agent's, and what the voice in use
/// cannot do with its reason; the picker stars, marks and keeps a voice, plays a sample, and lists All voices with a
/// search. Screenshots go to VOICES_SHOTS.
@MainActor
final class VoicesUITests: XCTestCase {
    private var app: XCUIApplication!
    private let jessica = "cgSgspJ2msm6clMCkdW9"

    override func setUp() { continueAfterFailure = false }

    private func launch(_ more: [String] = [], dark: Bool = false) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", "call", "-demoEnglish", "-pointe.theme", dark ? "dark" : "light"] + more
        app.launch()
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["VOICES_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }
    /// A button by its identifier: an identifier also reaches what is drawn inside the button, which has no words.
    private func button(_ id: String) -> XCUIElement { app.buttons[id].firstMatch }

    /// An element of the list on screen, scrolled to when it is further down.
    private func reach(_ id: String) -> XCUIElement {
        let item = any(id)
        let list = app.collectionViews.firstMatch
        for _ in 0..<8 { guard !(item.exists && item.isHittable) else { break }; list.swipeUp(velocity: .slow) }
        return item
    }

    func testSettingsOpensVoicesWithEachVoiceAndWhatTheVendorCannotDo() {
        launch()
        let item = app.settingsItem("voicesItem")
        XCTAssertTrue(item.exists, "Settings has Voices")
        XCTAssertEqual(item.label, "Voices")
        item.tap()
        let english = any("voicesWho.pointe.en")
        XCTAssertTrue(english.waitForExistence(timeout: 10), "the sheet opens with Pointe's English voice")
        XCTAssertTrue(english.label.contains("Eric"), english.label)
        XCTAssertTrue(any("voicesWho.pointe.he").exists && any("voicesWho.agent.juniper").exists && any("voicesWho.agent.hermes").exists)
        XCTAssertTrue(any("voicesPlay.pointe.en").exists, "its voice can be heard from the row")
        shot("iphone-voices")
        let local = reach("voiceFeature.localVoice")
        XCTAssertTrue(local.exists, "the features of the voice in use are listed")
        XCTAssertTrue(local.label.contains("is a cloud voice") && local.label.contains("pointe local voice"),
                      "a greyed feature says why, and the step that brings it: \(local.label)")
        let vendor = reach("voiceVendor.elevenlabs:eleven_v4_turbo")
        XCTAssertTrue(vendor.exists && vendor.label.contains("Hebrew") && vendor.label.contains("$0.04"), vendor.label)
        XCTAssertFalse(app.buttons["voiceVendorUse.gemini:gemini-3.8-flash-lite-tts"].exists, "the vendor is changed at the Mac, not from the phone")
    }

    func testThePickerStarsMarksAndKeepsAVoice() {
        for dark in [false, true] {
            launch(["-sheet", "voices"], dark: dark)
            let juniper = any("voicesWho.agent.juniper")
            XCTAssertTrue(juniper.waitForExistence(timeout: 15))
            juniper.tap()
            let row = button("voice.\(jessica)")
            XCTAssertTrue(row.waitForExistence(timeout: 10), "the picker lists the cast")
            XCTAssertTrue(any("voicesSample").label.contains("this is juniper"), "the sample line names who the voice is for")
            XCTAssertTrue(row.label.hasPrefix("Jessica, Playful"), row.label)
            let star = button("voiceStar.\(jessica)")
            star.tap()
            XCTAssertTrue(star.waitForExistence(timeout: 5) && star.isSelected, "a star keeps a favourite")
            XCTAssertFalse(button("voicesUse").exists, "nothing to keep until a voice is marked")
            row.tap()
            let use = button("voicesUse")
            XCTAssertTrue(use.waitForExistence(timeout: 5), "a marked voice offers to be kept")
            XCTAssertEqual(use.label, "Use Jessica for juniper")
            shot("iphone-voices-picker-\(dark ? "dark" : "light")")
            use.tap()
            XCTAssertTrue(use.waitForNonExistence(timeout: 5), "kept: nothing left to keep")
            XCTAssertTrue(button("voice.\(jessica)").label.contains("in use by juniper"), button("voice.\(jessica)").label)
            app.terminate()
        }
    }

    func testAVoiceIsHeardAndAllVoicesAddsTheVendorsListWithASearch() {
        launch(["-sheet", "voices"])
        let juniper = any("voicesWho.agent.juniper")
        XCTAssertTrue(juniper.waitForExistence(timeout: 15))
        juniper.tap()
        let play = button("voicePlay.\(jessica)")
        XCTAssertTrue(play.waitForExistence(timeout: 10))
        XCTAssertTrue(play.isEnabled && play.label.hasSuffix("Play sample"), play.label)
        play.tap()
        XCTAssertFalse(any("voicesSaid").waitForExistence(timeout: 2), "the sample plays: nothing is said to have failed")
        let filter = button("voicesFilter.higher")
        XCTAssertTrue(filter.exists)
        filter.tap()
        XCTAssertTrue(button("voice.\(jessica)").exists, "a higher voice stays in the list")
        XCTAssertFalse(button("voice.nPczCjzI2devNBz1zQrb").exists, "a lower one leaves it")
        filter.tap()
        let all = reach("voicesAll")
        XCTAssertTrue(all.exists, "All voices")
        all.tap()
        XCTAssertTrue(reach("voice.demoOwnVoice01").waitForExistence(timeout: 10), "the vendor's own list adds the person's own voice")
        XCTAssertTrue(button("voice.demoOwnVoice01").label.hasPrefix("Robin at the desk"), button("voice.demoOwnVoice01").label)
        let list = app.collectionViews.firstMatch
        for _ in 0..<8 {
            guard !(any("voicesSearch").exists && any("voicesSearch").isHittable) else { break }
            list.swipeDown(velocity: .slow)
        }
        XCTAssertTrue(any("voicesSearch").exists, "and a search")
    }
}
