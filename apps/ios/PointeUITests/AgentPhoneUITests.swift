import XCTest

/// The iPhone's own agents, with no computer paired: the first screen, connecting one, the wait for its owner's
/// approval. The gateway is a stand-in inside the app (POINTE_STUB_GATEWAY): no network, and a token that is made up.
@MainActor
final class AgentPhoneUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }

    private func launch(_ stub: String = "fresh", _ arguments: [String] = []) {
        app = XCUIApplication()
        app.launchEnvironment["POINTE_FORGET"] = "1"
        app.launchEnvironment["POINTE_STUB_GATEWAY"] = stub
        app.launchArguments = arguments
        app.launch()
    }

    private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    private func shot(_ name: String) {
        let s = XCTAttachment(screenshot: app.screenshot())
        s.name = name
        s.lifetime = .keepAlways
        add(s)
    }

    private func type(_ text: String, into field: XCUIElement) {
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText(text)
    }

    private func connect(token: String = "made-up-agent-token") {
        app.buttons["connectAgent"].tap()
        type("mika", into: app.textFields["agentName"])
        type("https://agent.example.com", into: app.textFields["agentUrl"])
        type(token, into: app.secureTextFields["agentToken"])
        if !app.buttons["phoneAgentConnect"].isHittable { app.swipeUp() }
        app.buttons["phoneAgentConnect"].tap()
    }

    func testAPhoneWithNothingOffersAComputerAnAgentAndTheDemo() {
        launch()
        XCTAssertTrue(app.buttons["connectComputer"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["connectAgent"].exists && app.buttons["tryDemo"].exists)
        shot("agents-start")
        app.buttons["connectComputer"].tap()
        XCTAssertTrue(app.buttons["Pair"].waitForExistence(timeout: 10), "the pairing screen, as it was")
        app.buttons["pairBack"].tap()
        XCTAssertTrue(app.buttons["connectAgent"].waitForExistence(timeout: 10), "and back")
    }

    func testConnectingAnAgentAsksForTheApprovalThenOpensByItselfAndComesBackAfterARelaunch() {
        launch()
        XCTAssertTrue(app.buttons["connectAgent"].waitForExistence(timeout: 15))
        connect()
        let request = app.staticTexts["agentRequest"]
        XCTAssertTrue(request.waitForExistence(timeout: 15), "the request to send to whoever runs it")
        XCTAssertTrue(request.label.contains("openclaw devices approve req-1."), request.label)
        XCTAssertFalse(request.label.contains("made-up"), "no token in it")
        XCTAssertTrue(app.buttons["agentShare"].exists && app.buttons["agentCheck"].exists)
        shot("agents-waiting")
        XCTAssertTrue(request.waitForNonExistence(timeout: 60), "approved: it goes on by itself")
        XCTAssertTrue(any("typeField").waitForExistence(timeout: 15), "into the conversation")
        shot("agents-approved")

        launch("kept")
        XCTAssertTrue(app.buttons["agentOpen.mika"].waitForExistence(timeout: 15), "the agent is there after a relaunch")
        let online = NSPredicate(format: "label == %@", "Online")
        XCTAssertTrue(online.wait(for: app.staticTexts["agentState.mika"], timeout: 15), "and let in with no new approval")
        XCTAssertTrue(app.buttons["connectComputer"].exists, "a computer can still be connected")
        shot("agents-list")
        app.buttons["phoneAgentRemove.mika"].tap()
        app.buttons["phoneAgentRemoveConfirm"].firstMatch.tap()
        XCTAssertTrue(app.buttons["tryDemo"].waitForExistence(timeout: 10), "the last one gone: the first screen")
    }

    private func say(_ words: String) {
        type(words, into: any("typeField"))
        any("typeField").typeText("\n")
    }

    private func reply(_ words: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier == 'agentReply' AND label CONTAINS %@", words)).firstMatch
    }

    private func replies(with words: String) -> Int {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier == 'agentReply' AND label CONTAINS %@", words)).count
    }

    /// Connected and approved: the conversation.
    private func open() {
        launch("approved")
        XCTAssertTrue(app.buttons["connectAgent"].waitForExistence(timeout: 15))
        connect()
        XCTAssertTrue(any("typeField").waitForExistence(timeout: 20), "approved before: no wait")
    }

    func testAMessageItsReplyAndTheConversationAfterARelaunch() {
        open()
        say("book a table")
        let answer = reply("two people")
        XCTAssertTrue(answer.waitForExistence(timeout: 20), "the whole reply")
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "book a table")).firstMatch.exists)
        XCTAssertFalse(app.buttons["agentStop"].exists, "nothing to stop any more")
        shot("agents-conversation")
        launch("kept")
        XCTAssertTrue(app.buttons["agentOpen.mika"].waitForExistence(timeout: 15))
        app.buttons["agentOpen.mika"].tap()
        XCTAssertTrue(answer.waitForExistence(timeout: 15), "the gateway's record brings it back")
        XCTAssertEqual(replies(with: "two people"), 1)
    }

    func testStopEndsALongReply() {
        open()
        say("count slowly")
        let stop = app.buttons["agentStop"]
        XCTAssertTrue(stop.waitForExistence(timeout: 10))
        shot("agents-working")
        stop.tap()
        XCTAssertTrue(any("agentNote").waitForExistence(timeout: 10))
        XCTAssertEqual(any("agentNote").label, "Stopped.")
        XCTAssertFalse(stop.exists)
    }

    /// The connection goes in the middle of a reply, which ends while this phone is away.
    func testAReplyThatEndedWhileTheConnectionWasGoneIsThereOnce() {
        open()
        say("drop the line")
        let answer = reply("two people")
        XCTAssertTrue(answer.waitForExistence(timeout: 30), "nothing is lost")
        XCTAssertEqual(replies(with: "Booked"), 1, "and nothing is said twice")
    }

    /// What App Review can try with no agent: it answers inside the app.
    func testTheSampleAgentAnswersWithNothingConnected() {
        app = XCUIApplication()  // no stand-in: as in a Release build
        app.launchEnvironment["POINTE_FORGET"] = "1"
        app.launch()
        XCTAssertTrue(app.buttons["connectAgent"].waitForExistence(timeout: 15))
        app.buttons["connectAgent"].tap()
        let sample = app.buttons["agentSample"]
        XCTAssertTrue(sample.waitForExistence(timeout: 10))
        for _ in 0..<4 { guard !sample.isHittable else { break }; app.swipeUp() }
        sample.tap()
        say("hello")
        XCTAssertTrue(reply("your next visit").waitForExistence(timeout: 20))
        shot("agents-sample")
    }

    func testARefusedTokenIsSaidOnTheFormAndNothingIsKept() {
        launch()
        XCTAssertTrue(app.buttons["connectAgent"].waitForExistence(timeout: 15))
        connect(token: "made-up-wrong")
        let problem = app.staticTexts["agentProblem"]
        XCTAssertTrue(problem.waitForExistence(timeout: 15))
        XCTAssertTrue(problem.label.contains("refused this token"), problem.label)
        app.buttons["Cancel"].tap()
        XCTAssertTrue(app.buttons["tryDemo"].waitForExistence(timeout: 10), "no agent in the list")
    }

    /// The demo is App Review's way in: it stays in reach at the largest type.
    func testAtTheLargestTypeEveryChoiceIsReached() {
        launch("fresh", ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"])
        XCTAssertTrue(app.buttons["connectComputer"].waitForExistence(timeout: 15))
        for id in ["connectComputer", "connectAgent", "tryDemo"] {
            for _ in 0..<6 { guard !app.buttons[id].isHittable else { break }; app.swipeUp(velocity: .slow) }
            XCTAssertTrue(app.buttons[id].isHittable, id)
        }
        shot("agents-start-largest")
    }

    /// With a computer paired the app opens on the call, as it did; these agents are one row in Settings.
    func testAPairedPhoneOpensOnTheCallAndHasItsAgentsInSettings() {
        app = XCUIApplication()
        app.launchEnvironment["POINTE_FORGET"] = "1"
        app.launchEnvironment["POINTE_MEMORY_VAULT"] = "1"
        app.launchEnvironment["POINTE_STUB_GATEWAY"] = "fresh"
        app.launchEnvironment["POINTE_PAIR"] = "pointe://pair?v=1&host=studio.invalid&port=7443&fp=\(String(repeating: "ab", count: 32))&key=\(String(repeating: "k", count: 40))"
        app.launch()
        XCTAssertTrue(app.buttons["typeButton"].waitForExistence(timeout: 20), "the call screen")
        XCTAssertFalse(app.buttons["connectAgent"].exists)
        let row = app.settingsItem("Agents on this iPhone", .button)
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        row.tap()
        XCTAssertTrue(app.buttons["connectAgent"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["connectComputer"].exists, "it has one")
    }
}

extension XCUIApplication {
    /// The pairing screen, on a phone with nothing connected: one tap from the first screen.
    func connectAComputer() {
        XCTAssertTrue(buttons["connectComputer"].waitForExistence(timeout: 15), "the first screen")
        buttons["connectComputer"].tap()
        XCTAssertTrue(buttons["Pair"].waitForExistence(timeout: 15), "the pairing screen")
    }
}
