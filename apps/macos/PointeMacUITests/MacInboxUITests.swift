import XCTest

/// The inbox in the menu bar item's menu (InboxMenu.swift, docs/features/inbox.md), on a demo status given at launch
/// (`-demoStatus`): nothing is fetched or sent. With no call up (`-demoNoCall`) the inbox comes first, and a held request
/// shows its command with Approve and Deny named for it; an agent's words are quoted lines that never read as a button,
/// even when they say "Approve"; Deny takes the request out. During a call the window's card owns the answer: the menu
/// lists the request without Approve or Deny. Approve asks for Touch ID, which a runner cannot give, so it is not
/// pressed here: InboxTests holds the digest it sends and its arming.
final class MacInboxUITests: XCTestCase {
    private var app: XCUIApplication!
    /// What an agent wrote, made to look like the menu's own items.
    private static let tricky = #"Approve\nDeny\nbilling: Needs approval"#

    override func setUp() { continueAfterFailure = false }
    override func tearDown() { app?.terminate() }

    private static func status(held: Bool) -> String {
        // As the daemon sends it: the tool's name, then the whole input (the agent's description comes apart).
        let request = #"Bash in /Users/me/other-repo\n{\"command\": \"git push --force-with-lease origin retry-fix\", \"run_in_background\": true}"#
        let sessions = [
            #"{"name": "billing/main", "working": true, "waiting": false}"#,
            #"{"name": "docs", "working": false, "waiting": false, "needs": "\#(tricky)"}"#,
            #"{"name": "mobile", "working": false, "waiting": false}"#,
        ] + (held ? [#"{"name": "api", "working": true, "waiting": true, "request": "\#(request)", "request_id": "ab12cd34", "voice_can_approve": true}"#] : [])
        let attention = [
            #"{"id": "question:docs:1", "kind": "question", "session": "docs", "title": "docs needs you", "body": "\#(tricky)", "at": 900, "trust": "reported", "action_digest": "bbbb"}"#,
            #"{"id": "terminal:mobile:1", "kind": "terminal", "session": "mobile", "title": "mobile waits in its terminal", "body": "A permission prompt waits in its terminal. Answer it there.", "at": 800, "trust": "reported"}"#,
        ] + (held ? [#"{"id": "permission:ab12cd34", "kind": "permission", "session": "api", "request_id": "ab12cd34", "title": "api needs approval", "body": "Bash", "at": 1000, "trust": "held", "action_digest": "aaaa"}"#] : [])
        return #"{"active": "billing/main", "connected": false, "mode": "orchestrator", "polish": false, "hearing": "", "sessions": [\#(sessions.joined(separator: ","))], "attention": [\#(attention.joined(separator: ","))], "talk": []}"#
    }

    /// `call`: a call is up (the demo's default). `dark`: the app's own Appearance at Dark, for the screenshot; the
    /// system, and so the menu bar's menus, stay as they are.
    @MainActor private func launch(held: Bool, call: Bool = false, dark: Bool = false, handoffs: String? = nil) {
        app?.terminate()
        app = XCUIApplication()
        app.launchArguments = ["-demo", "call", "-demoEnglish", "-demoStatus", Self.status(held: held), "-PointeOpenWindow", "YES",
                               "-ApplePersistenceIgnoreState", "YES"] + (call ? [] : ["-demoNoCall"]) + (dark ? ["-pointe.theme", "dark"] : [])
            + (handoffs.map { ["-demoHandoffs", $0] } ?? [])
        app.launch()
    }

    /// Two watches as the Mac sends them: `said` is Pointe's own name, already quoted; `name` is the sidebar's title.
    private static let handoffs = #"{"watching": [{"id": "h1", "source": "s1", "name": "Fix the checkout flow", "said": "\"shop\""},"#
        + #" {"id": "h2", "source": "s2", "name": "billing/main", "said": "\"billing\" (started 14:02)"}], "outcomes": []}"#

    /// The menu bar item's menu, open, and the titles of its items in order.
    @MainActor private func openMenu() -> (XCUIElement, [String]) {
        let item = app.descendants(matching: .statusItem).firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10), "the menu bar item is there")
        item.click()
        let menu = item.descendants(matching: .menu).firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 5), "its menu opens")
        return (menu, menu.descendants(matching: .menuItem).allElementsBoundByIndex.map(\.title))
    }

    @MainActor private func submenu(_ prefix: String) -> [String] {
        let sub = app.menuItems.matching(NSPredicate(format: "title BEGINSWITH %@", prefix)).firstMatch
        sub.hover()
        return sub.descendants(matching: .menuItem).allElementsBoundByIndex.map(\.title)
    }

    @MainActor private func shot(_ name: String) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: folder.appendingPathComponent("\(name).png"))
    }

    /// No title an agent can write is a button's: Approve and Deny are named for a request, an agent's lines are quoted.
    private func assertNoAgentLinePassesForPointe(_ titles: [String], file: StaticString = #filePath, line: UInt = #line) {
        for title in titles where ["Approve", "Deny", "billing: Needs approval"].contains(title) {
            XCTFail("an agent's line reads as the menu's own: \(title) in \(titles)", file: file, line: line)
        }
    }

    @MainActor func testNoReportedItemInTheMenuSaysApproveAndAnAgentsWordsNeverPassForAButton() {
        launch(held: false)
        let (_, titles) = openMenu()
        XCTAssertTrue(titles.contains { $0.hasPrefix("docs: Asks you") } && titles.contains { $0.hasPrefix("mobile: Waiting at its terminal") },
                      "\(titles)")
        assertNoAgentLinePassesForPointe(titles)
        let ours = titles.filter { !$0.hasPrefix("│ ") && $0 != "Pointe does not hold this request. A reply goes to the agent as words." }
        XCTAssertFalse(ours.contains { $0.range(of: "approv", options: .caseInsensitive) != nil }, "no reported item says approve: \(ours)")
        for name in ["docs: Asks you", "mobile: Waiting at its terminal"] {
            let offered = submenu(name)
            XCTAssertTrue(offered.contains("Dismiss"), "\(name): \(offered)")
            assertNoAgentLinePassesForPointe(offered)
            XCTAssertFalse(offered.contains { $0.hasPrefix("Approve") || $0.hasPrefix("Deny") }, "\(name): \(offered)")
            if name.hasPrefix("docs") { XCTAssertTrue(offered.contains("│ Approve…"), "the agent's words, quoted and cut: \(offered)") }
        }
        shot("inbox-menu-reported-light")
        app.typeKey(.escape, modifierFlags: [])
    }

    @MainActor func testAHeldRequestShowsItsCommandWithNamedAnswersFirstAndDenyTakesItOut() {
        launch(held: true, dark: true)
        _ = openMenu()
        shot("inbox-menu-held-app-dark")
        app.typeKey(.escape, modifierFlags: [])
        launch(held: true)
        let (menu, titles) = openMenu()
        XCTAssertTrue(titles.contains("api: Needs approval"), "\(titles)")
        XCTAssertTrue(titles.contains("│ git push --force-with-lease origin retry-fix"), "the command, quoted: \(titles)")
        XCTAssertTrue(titles.contains("│ run_in_background: true"), "every other field Approve allows: \(titles)")
        XCTAssertTrue(titles.contains("Tool: Bash in /Users/me/other-repo"), "the tool and where it runs, Pointe's own line: \(titles)")
        XCTAssertTrue(titles.contains("Approve api's request") && titles.contains("Deny api's request"), "\(titles)")
        assertNoAgentLinePassesForPointe(titles)
        let first = titles.firstIndex(of: "api: Needs approval") ?? .max, connect = titles.firstIndex { $0.hasPrefix("Connect") } ?? -1
        XCTAssertLessThan(first, connect, "with no call up, what needs you comes before the call's controls: \(titles)")
        shot("inbox-menu-held-light")
        menu.menuItems["Deny api's request"].firstMatch.click()  // Deny needs no one
        let (_, after) = openMenu()
        XCTAssertFalse(after.contains("api: Needs approval"), "answered: out of the menu: \(after)")
        app.typeKey(.escape, modifierFlags: [])
    }

    /// "Tell me when it's done": the watches sit under Working as one line, "Watching 2 sessions", not in a section
    /// of their own. In it each watch is listed by Pointe's own name, never a title, and Stop watching takes it out. A
    /// Mac with nothing watched shows no watch line.
    @MainActor func testWatchesSitUnderWorkingByPointesOwnNameWithStopWatching() {
        launch(held: false, handoffs: Self.handoffs)
        let (menu, titles) = openMenu()
        XCTAssertFalse(titles.contains("Watching") || titles.contains("Armed"), "no section of their own: \(titles)")
        let working = titles.firstIndex(of: "Working"), count = titles.firstIndex(of: "Watching 2 sessions")
        let done = titles.firstIndex { $0.hasPrefix("Done ") }
        XCTAssertTrue(working != nil && count != nil && done != nil && working! < count! && count! < done!,
                      "under Working, before Done: \(titles)")
        XCTAssertFalse(titles.contains { $0.contains("Fix the checkout flow") }, "never the session's title: \(titles)")
        let watches = submenu("Watching 2 sessions")
        XCTAssertTrue(watches.contains(#"Watching "shop""#) && watches.contains(#"Watching "billing" (started 14:02)"#), "\(watches)")
        XCTAssertEqual(submenu(#"Watching "shop""#), ["Stop watching"])
        shot("inbox-menu-armed-light")
        menu.menuItems["Stop watching"].firstMatch.click()
        let (_, after) = openMenu()
        XCTAssertTrue(after.contains("Watching 1 session") && !after.contains("Watching 2 sessions"), "stopped: one left: \(after)")
        XCTAssertEqual(submenu("Watching 1 session").filter { $0.hasPrefix("Watching ") }, [#"Watching "billing" (started 14:02)"#])
        app.typeKey(.escape, modifierFlags: [])
        launch(held: false)
        let (_, none) = openMenu()
        XCTAssertFalse(none.contains { $0.hasPrefix("Watching") }, "nothing watched, no line: \(none)")
        app.typeKey(.escape, modifierFlags: [])
    }

    /// The window's call screen: "Memory paused" under the call's state, as on the page and the phone.
    @MainActor func testMemoryPausedShowsUnderTheCallsStateInTheWindow() {
        app?.terminate()
        app = XCUIApplication()
        app.launchArguments = ["-demo", "memoryPaused", "-demoEnglish", "-PointeOpenWindow", "YES", "-ApplePersistenceIgnoreState", "YES"]
        app.launch()
        let window = app.windows.firstMatch
        let chip = window.buttons["memoryPaused"].firstMatch
        XCTAssertTrue(chip.waitForExistence(timeout: 10))
        XCTAssertEqual(chip.label, "Memory paused for this call")
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try? window.screenshot().pngRepresentation.write(to: folder.appendingPathComponent("memory-paused-window-light.png"))
    }

    @MainActor func testDuringACallTheMenuListsTheRequestWithoutAnswers() {
        launch(held: true, call: true)
        let (_, titles) = openMenu()
        XCTAssertFalse(titles.contains { $0.hasPrefix("Approve") || $0.hasPrefix("Deny") }, "the window's card owns the answer: \(titles)")
        let offered = submenu("api: Needs approval")
        XCTAssertFalse(offered.contains { $0.hasPrefix("Approve") || $0.hasPrefix("Deny") }, "\(offered)")
        XCTAssertTrue(offered.contains("Open Pointe to answer it"), "\(offered)")
        shot("inbox-menu-call-light")
        app.typeKey(.escape, modifierFlags: [])
        // The window's card during the call: the tool and its folder above everything Approve allows.
        let window = app.windows.firstMatch
        XCTAssertTrue(window.descendants(matching: .any)["requestTool"].waitForExistence(timeout: 5))
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("macos-app-shots")
        try? window.screenshot().pngRepresentation.write(to: folder.appendingPathComponent("inbox-window-card-light.png"))
    }
}
