import XCTest

/// Mac flows that had no Mac test, on the -demo fixtures the iPhone suite uses: Agents (the list, Connect an agent, Remove
/// and its confirm, the Labs switch's place), the briefing, a challenge, People and Machines. What needs Touch ID or the password
/// (Connect, Remove, Invite, Revoke) is driven up to that ask and no further: a hosted runner cannot answer it.
final class MacFlowsUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() { continueAfterFailure = false }
    override func tearDown() { app?.terminate() }

    @MainActor private func launch(_ screen: String, _ extra: [String] = []) {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-demoEnglish", "-PointeOpenWindow", "YES", "-ApplePersistenceIgnoreState", "YES"] + extra
        app.launch()
        app.activate()
        XCTAssertTrue(app.windows["pointe.main"].waitForExistence(timeout: 10), "the call window opens")
    }

    @MainActor private func shot(_ name: String) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try? app.windows.firstMatch.screenshot().pngRepresentation.write(to: folder.appendingPathComponent("\(name).png"))
    }

    @MainActor private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    /// Words on screen: macOS gives a text its words as its value, and some as their label. Texts only: the same query
    /// over every element of the window timed out (two minutes) on the hosted runner.
    @MainActor private func text(_ fragment: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "value CONTAINS[c] %@ OR label CONTAINS[c] %@", fragment, fragment)).firstMatch
    }

    @MainActor private func value(_ element: XCUIElement) -> String { element.value.map { "\($0)" } ?? "" }

    /// A click inside the element: click() first scrolls it into view, and in a scroll view that has no hit point it fails.
    @MainActor private func press(_ element: XCUIElement, dx: CGFloat = 0.5) {
        element.coordinate(withNormalizedOffset: CGVector(dx: dx, dy: 0.5)).click()
    }

    /// An element of the open sheet's list, scrolled to until it can be clicked.
    @MainActor private func reveal(_ element: XCUIElement) -> XCUIElement {
        let list = app.sheets.firstMatch.exists ? app.sheets.firstMatch : app.windows["pointe.main"]
        for _ in 0..<8 where !(element.exists && element.isHittable) { list.scroll(byDeltaX: 0, deltaY: -250) }
        for _ in 0..<8 where !(element.exists && element.isHittable) { list.scroll(byDeltaX: 0, deltaY: 250) }
        return element
    }

    // MARK: agents

    @MainActor func testAgentsListsEachAgentConnectIsOffUntilFilledAndRemoveAsksFirst() {
        launch("call", ["-sheet", "agents"])
        XCTAssertTrue(any("agent.juniper").waitForExistence(timeout: 10), "the demo's agents are listed")
        XCTAssertTrue(any("agent.hermes").exists)
        XCTAssertTrue(text("offline: hermes is not reachable").exists, "an agent that does not answer says so")
        shot("20-agents")

        press(any("agentRemove.hermes"))
        let confirm = any("agentRemoveConfirm")
        XCTAssertTrue(confirm.waitForExistence(timeout: 5), "Remove asks before it removes")
        XCTAssertTrue(text("Remove hermes? Its saved credential is deleted from the Mac.").exists)
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(confirm.waitForNonExistence(timeout: 5))
        XCTAssertTrue(any("agent.hermes").exists, "Cancel removes nothing")

        press(any("agentAdd"))
        let connect = app.buttons.matching(identifier: "agentConnect").firstMatch
        XCTAssertTrue(connect.waitForExistence(timeout: 10), "the form opens")
        XCTAssertFalse(connect.isEnabled, "nothing to connect until it is filled")
        for (id, words) in [("agentName", "lantern"), ("agentURL", "127.0.0.1:18790"), ("agentSecret", "demo-token-0000")] {
            let field = any(id)
            XCTAssertTrue(reveal(field).exists, id)
            press(field)
            field.typeText(words)
        }
        XCTAssertTrue(connect.wait(for: \.isEnabled, toEqual: true, timeout: 5), "filled: Connect is offered")
        shot("21-agents-connect")
    }

    @MainActor func testTheAgentsSwitchIsInSettingsAgentsNotLabs() {
        // A Mac that sends the agents setting (the demo's call does not): its status given whole.
        let status = #"{"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "", "sessions": [{"name": "billing/main", "working": true, "waiting": false, "needs": null}], "talk": [], "agents_setting": {"on": false, "forced": false}}"#
        launch("call", ["-demoStatus", status])
        app.typeKey(",", modifierFlags: .command)
        XCTAssertTrue(any("microphoneSetting").waitForExistence(timeout: 5))
        let agents = reveal(any("agentsSetting"))
        XCTAssertTrue(agents.exists, "Settings → Agents has the switch")
        XCTAssertTrue(any("agentsFooter").exists)
        XCTAssertFalse(any("labsFooter").exists, "no Labs section on a Mac that sends no labs: agents left it")
        XCTAssertEqual(value(agents), "0", "off, as the Mac sent it")
        // Not flipped here: a click from XCUITest does not move a Settings switch (MacParityUITests says why); the Mac
        // smoke presses Settings' switches through the Accessibility API, on a demo whose status has no agents setting.
        shot("22-agents-setting")
    }

    // MARK: labs

    /// A Mac with one session, agents on with none connected, and Labs as given (pointe/labs.py).
    private static func labsStatus(_ on: Bool) -> String {
        #"{"active": "billing/main", "connected": true, "mode": "orchestrator", "polish": false, "hearing": "", "talk": [], "#
            + #""sessions": [{"name": "billing/main", "working": true, "waiting": false, "needs": null}], "#
            + #""machines": [{"id": "hub", "name": "studio", "here": true, "os": "macos", "online": true, "sessions": 1}], "#
            + #""can_invite": true, "agents": {"count": 0}, "agents_setting": {"on": true, "forced": false}, "#
            + #""labs": {"meeting": \#(on), "people": \#(on), "challenge": \#(on)}}"#
    }

    /// Whether the open Settings has the element anywhere: looked for at every step from the top to the bottom.
    @MainActor private func inSettings(_ element: XCUIElement) -> Bool {
        let list = app.sheets.firstMatch.exists ? app.sheets.firstMatch : app.windows["pointe.main"]
        for _ in 0..<10 { list.scroll(byDeltaX: 0, deltaY: 400) }
        for _ in 0..<16 {
            if element.exists { return true }
            list.scroll(byDeltaX: 0, deltaY: -250)
        }
        return element.exists
    }

    /// Whether the Call menu has the item, read with the menu open (Briefing first: the menu is open), then closed.
    @MainActor private func callMenuHas(_ title: String) -> Bool {
        let call = app.menuBars.menuBarItems["Call"]
        call.click()
        defer { app.typeKey(.escape, modifierFlags: []) }
        XCTAssertTrue(call.menuItems["Briefing"].waitForExistence(timeout: 5), "the Call menu is open")
        return call.menuItems[title].exists
    }

    @MainActor func testANewMacShowsNoneOfTheThreeOutsideLabs() {
        launch("call", ["-demoStatus", Self.labsStatus(false)])
        XCTAssertFalse(any("startMeeting").exists, "no meeting button in the title strip")
        XCTAssertFalse(callMenuHas("Start a Meeting"), "nor in the Call menu")
        app.typeKey(",", modifierFlags: .command)
        XCTAssertTrue(any("microphoneSetting").waitForExistence(timeout: 5))
        XCTAssertFalse(inSettings(any("menu.challenge")), "no Challenge in Settings")
        XCTAssertFalse(inSettings(app.buttons["Meeting settings"].firstMatch), "no Meeting settings")
        for name in ["meeting", "people", "challenge"] {
            let lab = reveal(any("lab.\(name)"))
            XCTAssertTrue(lab.exists, "Settings → Labs has \(name)")
            XCTAssertEqual(value(lab), "0", "\(name) is off")
        }
        XCTAssertTrue(any("labsFooter").exists)
        XCTAssertTrue(reveal(any("agentsItem")).exists, "Settings → Agents: Connect an agent")
        shot("26-labs-new-mac")
    }

    @MainActor func testAMacThatUsesThemShowsThemAsBefore() {
        launch("call", ["-demoStatus", Self.labsStatus(true)])
        XCTAssertTrue(any("startMeeting").waitForExistence(timeout: 5), "the meeting button in the title strip")
        XCTAssertTrue(callMenuHas("Start a Meeting"), "and in the Call menu")
        app.typeKey(",", modifierFlags: .command)
        XCTAssertTrue(any("microphoneSetting").waitForExistence(timeout: 5))
        XCTAssertTrue(inSettings(any("menu.challenge")), "Challenge in Settings")
        XCTAssertEqual(value(reveal(any("lab.meeting"))), "1")
    }

    // MARK: briefing

    @MainActor func testTheBriefingBannerPlaysAndTheSheetSkipsAndStops() {
        launch("briefing")
        XCTAssertTrue(text("Your 08:30 briefing is ready.").waitForExistence(timeout: 10), "the ready banner")
        shot("23-briefing-ready")
        press(app.buttons["Hear it"].firstMatch)
        XCTAssertTrue(text("Part 1 of 3").waitForExistence(timeout: 5), "it plays, and says how far it is")
        XCTAssertFalse(app.buttons["Hear it"].exists, "the banner is gone once it plays")
        app.terminate()

        launch("briefing", ["-sheet", "briefing"])
        let start = app.buttons["Brief me"].firstMatch
        XCTAssertTrue(start.waitForExistence(timeout: 10), "the Briefing sheet")
        XCTAssertTrue(app.buttons["The night"].exists && app.buttons["Today"].exists && app.buttons["Yesterday"].exists)
        press(start)
        XCTAssertTrue(text("Part 1 of 3").waitForExistence(timeout: 5))
        press(app.buttons["Skip"].firstMatch)
        XCTAssertTrue(text("Part 2 of 3").waitForExistence(timeout: 5), "skip goes to the next session")
        shot("24-briefing-playing")
        press(app.buttons["Stop"].firstMatch)
        XCTAssertTrue(app.buttons["Brief me"].firstMatch.waitForExistence(timeout: 5), "stopped: it can start again")
    }

    // MARK: challenge

    @MainActor func testAChallengeShowsThePlanAndEndingItLetsItClose() {
        launch("challenge")
        let panel = any("challenge.panel")
        XCTAssertTrue(panel.waitForExistence(timeout: 10), "the challenge panel")
        XCTAssertTrue(text("Move the checkout retries into a queue").exists, "the plan")
        XCTAssertTrue(text("A queue replays the charge on failover").exists, "an objection")
        shot("25-challenge")
        let end = app.buttons["challenge.end"].firstMatch
        XCTAssertTrue(end.exists)
        press(end)
        let close = app.buttons["challenge.close"].firstMatch
        XCTAssertTrue(close.waitForExistence(timeout: 5), "ended: it can be closed")
        XCTAssertTrue(text("Challenge ended").exists)
        press(close)
        XCTAssertTrue(panel.waitForNonExistence(timeout: 5), "closed: back to the conversation")
    }

    // MARK: people and machines

    @MainActor func testPeopleListsEachPersonInviteNeedsANameAndRemoveAsksFirst() {
        launch("people", ["-sheet", "people"])
        XCTAssertTrue(any("person.dana").waitForExistence(timeout: 10), "the people")
        XCTAssertTrue(text("can talk · online").exists && text("watch only · last seen").exists, "with the trust line")
        let invite = app.buttons.matching(identifier: "invitePerson").firstMatch
        XCTAssertTrue(reveal(invite).exists)
        XCTAssertFalse(invite.isEnabled, "a name first")
        let name = reveal(any("personName"))
        press(name)
        name.typeText("noa")
        XCTAssertTrue(invite.wait(for: \.isEnabled, toEqual: true, timeout: 5), "named: Invite is offered (it asks for Touch ID)")
        shot("26-people")

        let menu = reveal(any("personMenu.omer"))
        XCTAssertTrue(menu.exists)
        press(menu)
        let remove = app.menuItems["Remove"].firstMatch
        XCTAssertTrue(remove.waitForExistence(timeout: 5), "each person has Remove")
        remove.click()
        XCTAssertTrue(text("Remove Omer? Their voice loses this machine's sessions now.").waitForExistence(timeout: 5), "it asks first")
        XCTAssertTrue(any("confirmRemovePerson").exists)
        shot("27-people-remove")
    }

    @MainActor func testMachinesListsEachMachineInviteIsOfferedAndRevokeAsksFirst() {
        launch("machines", ["-sheet", "machines"])
        let invite = app.buttons.matching(identifier: "inviteMachine").firstMatch
        XCTAssertTrue(invite.waitForExistence(timeout: 10), "Invite a machine (it asks for Touch ID)")
        XCTAssertTrue(invite.isEnabled)
        let revoke = app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH %@", "revoke.")).firstMatch
        XCTAssertTrue(reveal(revoke).exists, "a paired machine can be revoked")
        let name = revoke.identifier.replacingOccurrences(of: "revoke.", with: "")
        XCTAssertTrue(any("machine.\(name)").exists)
        shot("28-machines")
        press(revoke)
        XCTAssertTrue(any("confirmRevoke").waitForExistence(timeout: 5), "Revoke asks first")
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(any("confirmRevoke").waitForNonExistence(timeout: 5))
        XCTAssertTrue(any("machine.\(name)").exists, "Cancel revokes nothing")
    }
}
