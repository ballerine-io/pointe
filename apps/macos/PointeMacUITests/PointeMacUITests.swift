import XCTest

/// The Mac app on the demo fixtures the iPhone app's UI tests use (`-demo <screen>`): invented sessions, no daemon, no
/// microphone, no network. The window is the shared call screen, so the identifiers are the iPhone suite's; these
/// tests are the Mac's side of the same flows: the sessions column, a request's card, Settings with this Mac's own
/// sections, typing, the brain dump, and the menu bar's commands and their keys. Each test starts the app fresh.
/// Screenshots go to the runner's own temporary folder (it is sandboxed), in `macos-app-shots`; `apps/macos/test.sh` copies
/// them to /tmp/macos-app-shots.
///
/// macOS lets XCUITest drive an app only after a person unlocks Automation Mode (`automationmodetool`), so these do not
/// run unattended; `apps/macos/e2e/smoke.py` drives the same flows through the Accessibility API and does.
final class PointeMacUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() {
        continueAfterFailure = false
    }

    override func tearDown() {
        app?.terminate()
    }

    @MainActor private func launch(_ screen: String = "request", _ extra: [String] = []) -> XCUIElement {
        app = XCUIApplication()
        app.launchArguments = ["-demo", screen, "-PointeOpenWindow", "YES", "-ApplePersistenceIgnoreState", "YES"] + extra
        app.launch()
        app.activate()
        let window = app.windows["pointe.main"]
        XCTAssertTrue(window.waitForExistence(timeout: 10), "the call window opens")
        return window
    }

    @MainActor private func shot(_ name: String) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try app.windows.firstMatch.screenshot().pngRepresentation.write(to: folder.appendingPathComponent("\(name).png"))
        } catch {
            XCTFail("screenshot \(name) was not written: \(error.localizedDescription)")
        }
    }

    @MainActor private func any(_ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    /// What an element says: on the Mac a text that can be selected carries its words as its value, not its label.
    @MainActor private func words(_ element: XCUIElement) -> String { "\(element.label) \(element.value as? String ?? "")" }

    @MainActor func testTheCallScreenIsTheSharedOneWithTheSessionsColumn() {
        let window = launch("call")
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 5))
        XCTAssertTrue(any("sessionsColumn").exists, "a wide window lists the sessions in its left column, as the page does")
        XCTAssertTrue(any("session.billing/main").exists && any("session.docs").exists)
        XCTAssertTrue(any("conversation").exists && any("micRing").exists && any("hangUp").exists)
        XCTAssertFalse(any("driveButton").exists, "drive mode starts on the phone")
        _ = window
        shot("01-call")
    }

    @MainActor func testARequestsCardHasTheCommandDenyAndApprove() {
        _ = launch("request")
        XCTAssertTrue(any("requestCommand").waitForExistence(timeout: 5))
        let deny = app.buttons.matching(identifier: "requestDeny").firstMatch
        XCTAssertTrue(deny.exists && app.buttons.matching(identifier: "requestApprove").firstMatch.exists)
        shot("02-request")
        XCTAssertTrue(deny.waitToBeLive(), "it takes a tap a moment after it shows (TapHold)")
        // A coordinate inside the button: click() first scrolls the element into view, and that step asks the card's
        // scroll view for a hit point it does not have ("Unable to find hit point for ScrollView", every CI run).
        deny.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).click()  // Deny needs no one: the card goes
        XCTAssertTrue(any("requestCommand").waitForNonExistence(timeout: 5), "the card goes")
    }

    @MainActor func testSettingsHaveTheSharedRowsAndThisMacsOwn() {
        _ = launch("call")
        any("settingsButton").click()
        XCTAssertTrue(any("microphoneSetting").waitForExistence(timeout: 5))
        for id in ["patienceSetting", "appearanceSetting", "aboutSetting", "settings.shortcut", "settings.bubble", "settings.login", "settings.daemon",
                   "settings.folders.add"] {
            XCTAssertTrue(any(id).exists, id)
        }
        XCTAssertFalse(app.buttons["Unpair this phone"].exists, "nothing to unpair on the Mac")
        shot("03-settings")
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertFalse(any("microphoneSetting").waitForExistence(timeout: 2), "Esc closes a sheet")
    }

    @MainActor func testTheMenusKeysOpenTheirSheets() {
        _ = launch("call")
        app.typeKey(",", modifierFlags: .command)
        XCTAssertTrue(any("microphoneSetting").waitForExistence(timeout: 5), "⌘, is Settings")
        app.typeKey(.escape, modifierFlags: [])
        app.typeKey("n", modifierFlags: .command)
        XCTAssertTrue(any("newSessionStart").waitForExistence(timeout: 5), "⌘N is New Session")
        app.typeKey(.escape, modifierFlags: [])
        app.typeKey("t", modifierFlags: .command)
        XCTAssertTrue(any("typeField").waitForExistence(timeout: 5), "⌘T is the type bar")
    }

    // A direct conversation with an agent, and the agent's profile (docs/features/direct-conversation.md).

    @MainActor func testADirectConversationShowsHerWordsAndBackLeaves() {
        _ = launch("direct", ["-demoEnglish"])
        XCTAssertTrue(any("directName").waitForExistence(timeout: 5), "her name is the header")
        XCTAssertEqual(any("directName").label, "mika")
        XCTAssertTrue(any("directState").label.hasPrefix("mika, speaking"), any("directState").label)
        XCTAssertTrue(any("directSaid.r1").exists && any("directOnScreen.r1").exists, "her words, and the part that is only on screen")
        XCTAssertTrue(words(any("directSaid.r1")).contains("The first is at nine"), "her words, as she wrote them: \(words(any("directSaid.r1")))")
        XCTAssertTrue(any("directCaught").exists && app.buttons["directSend"].exists, "a catch, with Send to mika instead")
        XCTAssertTrue(any("directHeld").exists && any("voiceLine.quiet").exists)
        XCTAssertTrue(any("directStop").exists && any("directAgain").exists && any("sessionsColumn").exists)
        shot("09-direct")
        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 5), "⌘[ is Back to Pointe")
        XCTAssertFalse(any("directName").exists)
    }

    @MainActor func testWhileAnAgentWorksPointeAsksForTheYes() {
        _ = launch("directWorking")
        XCTAssertTrue(any("directState").waitForExistence(timeout: 5))
        XCTAssertTrue(any("directState").label.contains("mika is working"), any("directState").label)
        XCTAssertTrue(any("requestAsks").exists && any("requestScoped").exists, "Pointe asks; a scoped yes is a voice's")
        XCTAssertEqual(app.buttons.matching(identifier: "requestDeny").firstMatch.label, "No")
        XCTAssertTrue(app.buttons.matching(identifier: "directContinue").firstMatch.exists, "a reply that was cut can be continued")
        shot("10-direct-working")
    }

    @MainActor func testAnAgentsProfileHasItsFieldsBesideTheBriefSheReceives() {
        _ = launch("direct", ["-demoEnglish", "-sheet", "agentProfile"])
        XCTAssertTrue(any("agentProfileName").waitForExistence(timeout: 5))
        for id in ["agentProfile.say_as", "agentProfile.refer", "agentProfile.language", "agentProfile.length", "agentProfileBrief", "agentProfileCopy"] {
            XCTAssertTrue(any(id).exists, id)
        }
        XCTAssertTrue(words(any("agentProfileBrief")).contains("[Pointe voice brief v1 #a41c]"), words(any("agentProfileBrief")))
        shot("11-agent-profile")
        app.typeKey(.escape, modifierFlags: [])
        XCTAssertTrue(any("agentProfileName").waitForNonExistence(timeout: 3), "Esc closes it")
    }

    @MainActor func testTheCallMenuTalksToAnAgent() {
        _ = launch("direct", ["-demoEnglish"])
        XCTAssertTrue(any("directName").waitForExistence(timeout: 5))
        app.typeKey("[", modifierFlags: .command)
        XCTAssertTrue(any("statusLine").waitForExistence(timeout: 5))
        let call = app.menuBars.menuBarItems["Call"]
        call.click()
        let talk = call.menuItems["Talk to an Agent"]
        XCTAssertTrue(talk.waitForExistence(timeout: 5), "the Call menu lists this Mac's agents")
        talk.click()
        let luke = talk.menuItems["luke"]
        XCTAssertTrue(luke.waitForExistence(timeout: 5))
        luke.click()
        XCTAssertTrue(any("directName").waitForExistence(timeout: 5), "the conversation with the agent chosen")
        XCTAssertEqual(any("directName").label, "luke")
        shot("12-direct-from-menu")
    }

    @MainActor func testTheNightShiftHasItsStripItsLedgerAndItsKey() {
        _ = launch("nightShift")
        XCTAssertTrue(any("nightShiftStrip").waitForExistence(timeout: 5), "a running shift shows its strip")
        XCTAssertTrue(any("nightShiftStop").exists)
        shot("06-night-shift")
        app.typeKey("n", modifierFlags: [.command, .shift])
        XCTAssertTrue(any("nightShiftHeadline").waitForExistence(timeout: 5), "⇧⌘N is the night shift's ledger")
        XCTAssertTrue(any("nightShiftSection.decided").exists && any("nightShiftLedgerStop").exists)
        shot("07-night-shift-ledger")
        any("nightShiftLedgerStop").click()
        XCTAssertTrue(any("nightShiftOpenStart").waitForExistence(timeout: 5), "stopped: another can start")
        any("nightShiftOpenStart").click()
        XCTAssertTrue(any("nightShiftTask.0").waitForExistence(timeout: 5))
        XCTAssertTrue(any("nightShiftNotify").exists && any("nightShiftStart").exists)
        shot("08-night-shift-start")
    }

    @MainActor func testTypingAndTheBrainDump() {
        _ = launch("call")
        any("typeButton").click()
        XCTAssertTrue(any("typeField").waitForExistence(timeout: 5))
        any("dumpButton").click()
        XCTAssertTrue(any("dump.panel").waitForExistence(timeout: 5), "the brain dump replaces the conversation")
        shot("04-brain-dump")
    }

    @MainActor func testANarrowWindowHasThePhonesStripInsteadOfTheColumn() {
        let window = launch("call")
        XCTAssertTrue(any("sessionsColumn").waitForExistence(timeout: 5))
        let corner = window.coordinate(withNormalizedOffset: CGVector(dx: 1, dy: 1)).withOffset(CGVector(dx: -3, dy: -3))
        corner.press(forDuration: 0.2, thenDragTo: window.coordinate(withNormalizedOffset: CGVector(dx: 0.45, dy: 1)))
        XCTAssertFalse(any("sessionsColumn").waitForExistence(timeout: 2), "narrow: the strip of sessions and the Sessions sheet")
        XCTAssertTrue(any("sessionsButton").exists)
        shot("05-narrow")
    }
}

extension XCUIElement {
    /// A request's Deny and Approve take a tap a moment after they show (TapHold).
    @MainActor func waitToBeLive(_ timeout: TimeInterval = 5) -> Bool {
        let live = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isEnabled == true"), object: self)
        return XCTWaiter.wait(for: [live], timeout: timeout) == .completed
    }
}
