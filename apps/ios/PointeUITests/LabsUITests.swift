import XCTest

/// Settings → Labs (pointe/labs.py, Labs.swift), on the -demo fixtures with the status a Mac sends: a new Mac shows none
/// of meeting mode, people and challenge outside Labs, a Mac that uses them shows them as before, and a switch in Labs
/// brings its way in back. Agents are out of Labs: their switch and Connect an agent are in Settings, Agents.
/// Screenshots go to PARITY_SHOTS (the ui workflow's parity folder).
@MainActor
final class LabsUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }

    /// A Mac with one session, this Mac only, agents on with none connected, and Labs as given.
    private static func status(meeting: Bool, people: Bool, challenge: Bool) -> String {
        #"{"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "", "talk": [], "#
            + #""sessions": [{"name": "billing/main", "working": true, "waiting": false, "needs": null}], "#
            + #""machines": [{"id": "hub", "name": "studio", "here": true, "os": "macos", "online": true, "sessions": 1}], "#
            + #""can_invite": true, "agents": {"count": 0}, "agents_setting": {"on": true, "forced": false}, "#
            + #""labs": {"meeting": \#(meeting), "people": \#(people), "challenge": \#(challenge)}}"#
    }

    private func launch(_ status: String) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", "call", "-demoEnglish", "-demoStatus", status]
        app.launch()
        XCTAssertTrue(app.buttons["Settings"].firstMatch.waitForExistence(timeout: 15), "the call screen")
    }

    private func shot(_ name: String) {
        guard let folder = ProcessInfo.processInfo.environment["PARITY_SHOTS"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    /// Which of the items Settings has anywhere: the list is longer than a screen and draws only what is near, so each
    /// is looked for at every step from the top to the bottom, all in the one pass (a pass is 12 swipes, about a minute
    /// on CI). Settings opens again to start at its top: a swipe down at the top of a sheet closes it.
    private func inSettings(_ ids: [String]) -> [String] {
        app.closeSettings()
        app.openSettings()
        let list = app.collectionViews.firstMatch
        var found: Set<String> = []
        for step in 0...12 {
            for id in ids where !found.contains(id) && any(id).exists { found.insert(id) }
            if found.count == ids.count || step == 12 { break }
            list.swipeUp(velocity: .slow)
        }
        return ids.filter(found.contains)
    }

    func testANewMacShowsNoneOfTheThreeOutsideLabs() {
        launch(Self.status(meeting: false, people: false, challenge: false))
        XCTAssertFalse(app.buttons["startMeeting"].exists, "no meeting button at the top")
        shot("iphone-labs-new-call")
        XCTAssertEqual(inSettings(["Start a meeting", "Meeting settings", "menu.challenge"]), [], "none outside Labs")
        for name in ["meeting", "people", "challenge"] {
            let lab = app.settingsItem("lab.\(name)", .switch)
            XCTAssertTrue(lab.exists, "Labs has \(name)")
            XCTAssertEqual(lab.value as? String, "0", "\(name) is off")
        }
        shot("iphone-labs-new-settings")
        let agents = app.settingsItem("agentsItem", .button)
        XCTAssertTrue(agents.exists && agents.label.contains("Connect an agent"), "Settings, Agents: Connect an agent")
        XCTAssertTrue(app.settingsItem("agentsSetting", .switch).exists, "the agents switch is out of Labs")
        app.settingsItem("machinesItem", .button).tap()
        XCTAssertTrue(any("machine.studio").waitForExistence(timeout: 5) || app.navigationBars["Machines"].waitForExistence(timeout: 5))
        XCTAssertFalse(any("peopleItem").exists, "no People: nobody is invited and people is off")
    }

    func testAMacThatUsesThemShowsThemAsBefore() {
        launch(Self.status(meeting: true, people: true, challenge: true))
        XCTAssertTrue(app.buttons["startMeeting"].waitForExistence(timeout: 5), "the meeting button at the top")
        let all = ["Start a meeting", "Meeting settings", "menu.challenge"]
        XCTAssertEqual(inSettings(all), all, "each where it was")
        XCTAssertEqual(app.settingsItem("lab.meeting", .switch).value as? String, "1")
        app.settingsItem("machinesItem", .button).tap()
        XCTAssertTrue(any("peopleItem").waitForExistence(timeout: 5), "People, with Invite a person")
    }

    func testTurningMeetingModeOnInLabsBringsTheButtonBack() {
        launch(Self.status(meeting: false, people: false, challenge: false))
        XCTAssertFalse(app.buttons["startMeeting"].exists)
        app.flipSetting("lab.meeting")
        XCTAssertEqual(app.settingsItem("lab.meeting", .switch).value as? String, "1")
        app.closeSettings()
        XCTAssertTrue(app.buttons["startMeeting"].waitForExistence(timeout: 5), "meeting mode is back at the top")
        XCTAssertEqual(inSettings(["menu.challenge"]), [], "only the one switched")
    }
}
