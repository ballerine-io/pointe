import XCTest

/// A phone that holds several machines (docs/design/multi-machine-clients.md): the list with how each is reached and
/// whether it answers, a tap that moves calls to another, Remove, and the flag that keeps it all off by default. The
/// stand-in machines are names under `.invalid`, which never resolve, as a Twingate name does not while its connector
/// is stopped: both show "Not reachable" with the cause.
@MainActor
final class MachinesUITests: XCTestCase {
    private let key = String(repeating: "k", count: 40)
    private func line(_ host: String, _ fp: Character, via: String) -> String {
        "pointe://pair?v=1&host=\(host)&port=7443&fp=\(String(repeating: fp, count: 64))&key=\(key)&via=\(via)"
    }

    override func setUp() { continueAfterFailure = false }

    private func launch(several: Bool) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchEnvironment["POINTE_FORGET"] = "1"
        app.launchEnvironment["POINTE_MEMORY_VAULT"] = "1"  // unsigned in CI: the Simulator's Keychain keeps nothing
        app.launchEnvironment["POINTE_PAIR"] = line("studio.invalid", "a", via: "tailscale")
        app.launchEnvironment["POINTE_PAIR_MORE"] = line("kite.invalid", "b", via: "host")
        app.launchEnvironment["POINTE_MACHINES"] = several ? "1" : "0"
        app.launch()
        return app
    }

    private func any(_ app: XCUIApplication, _ id: String) -> XCUIElement { app.descendants(matching: .any)[id].firstMatch }

    private func shot(_ app: XCUIApplication, _ name: String) {
        let s = XCTAttachment(screenshot: app.screenshot())
        s.name = name
        s.lifetime = .keepAlways
        add(s)
    }

    func testTheListShowsEachMachineItsRouteAndThatItIsNotReachable() {
        let app = launch(several: true)
        let bar = any(app, "machineBar")
        XCTAssertTrue(bar.waitForExistence(timeout: 20), "the machine the call goes to, over the call")
        XCTAssertTrue(bar.label.contains("studio.invalid"), bar.label)
        bar.tap()
        XCTAssertTrue(any(app, "machineRow-studio.invalid").waitForExistence(timeout: 10))
        XCTAssertTrue(any(app, "machineRow-kite.invalid").exists, "both machines are on the phone")
        let kite = any(app, "machineState-kite.invalid")
        // Waited for by hand, so a wait that runs out says what the list and the checks did (a full UI run once saw
        // "Checking…" a minute in, the list gone, and nothing more): the bar carries the checks' trace in Debug.
        let deadline = Date().addingTimeInterval(30)
        while !(kite.exists && kite.label.contains("Not reachable")) && Date() < deadline { usleep(500_000) }
        XCTAssertTrue(kite.exists && kite.label.contains("Not reachable"),
                      "kite: \(kite.exists ? kite.label : "the list is gone"); bar: \(bar.label); \(bar.value as? String ?? "no trace")")
        XCTAssertTrue(kite.label.contains("Twingate or VPN"), "how the phone reaches it: \(kite.label)")
        XCTAssertTrue(any(app, "machineState-studio.invalid").label.contains("Tailscale"))
        shot(app, "machines-list")
    }

    func testATapMovesCallsToAnotherMachineAndRemoveTakesOneOff() {
        let app = launch(several: true)
        let bar = any(app, "machineBar")
        XCTAssertTrue(bar.waitForExistence(timeout: 20))
        bar.tap()
        let kite = any(app, "machineRow-kite.invalid")
        XCTAssertTrue(kite.waitForExistence(timeout: 10))
        kite.tap()
        let moved = NSPredicate(format: "label CONTAINS %@", "kite.invalid")
        expectation(for: moved, evaluatedWith: any(app, "machineBar"))
        waitForExpectations(timeout: 15)
        shot(app, "machines-switched")

        any(app, "machineBar").tap()
        let studio = app.buttons["machineRow-studio.invalid"]  // the query the removal's wait below asks, seen to match
        XCTAssertTrue(studio.waitForExistence(timeout: 10))
        // swipeLeft is a quick flick, and on a loaded runner the row once took it for a tap: the calls moved back to
        // studio and the list closed. A drag that holds before it lets go is never a tap.
        studio.coordinate(withNormalizedOffset: CGVector(dx: 0.8, dy: 0.5))
            .press(forDuration: 0.1, thenDragTo: studio.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)),
                   withVelocity: .slow, thenHoldForDuration: 0.3)
        let remove = app.buttons["Remove"].firstMatch
        XCTAssertTrue(remove.waitForExistence(timeout: 5), "the drag shows Remove; the list is \(studio.exists ? "up" : "gone")")
        remove.tap()
        // By its identifier: while the dialog comes up the swipe's own Remove can still be in the tree, and a tap on it
        // lands outside the dialog and closes it.
        let confirm = app.buttons["confirmRemovePairedMachine"].firstMatch  // a button in a button, both named so
        XCTAssertTrue(confirm.waitForExistence(timeout: 5), "Remove asks first")
        confirm.tap()
        // The row was gone in a run that still failed here: on a loaded runner one look at the app's whole tree took
        // 9 s, so a 10 s wait got a single, late answer. The row is a button; the wait gives the looks room.
        XCTAssertTrue(studio.waitForNonExistence(timeout: 30), "Remove takes the row off")
        XCTAssertTrue(any(app, "machineRow-kite.invalid").exists, "the other machine stays")
    }

    func testWithTheFlagOffThereIsNoListAndOneMachine() {
        let app = launch(several: false)
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15))
        sleep(3)
        XCTAssertFalse(any(app, "machineBar").exists, "several machines is a Labs setting, off by default")
    }
}
