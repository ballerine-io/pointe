import LocalAuthentication
import PointeKit
import PointeMacKit
import SwiftUI
import XCTest
@testable import Pointe
@testable import PointeUI

/// What is the Mac target's own: the shell around the shared screens. The screens, the call, the models and the rules
/// are tested in the package (`swift test` in apps/PointeKit), on the Mac and in the iPhone simulator.
@MainActor
final class PointeMacTests: XCTestCase {
    /// The menu bar mark is the brand's small drawing in both states; only its strength changes.
    func testTheMenuBarImageFollowsTheState() {
        XCTAssertEqual(MenuBarLabel.image(.off), "MenuOff")
        XCTAssertEqual(MenuBarLabel.image(.down), "MenuOff")
        for glyph in [MacSession.Glyph.live, .talking, .speaking, .thinking, .needsYou] { XCTAssertEqual(MenuBarLabel.image(glyph), "MenuLive") }
        for name in ["MenuOff", "MenuLive"] { XCTAssertNotNil(NSImage(named: name), name) }
    }

    /// Loopback HTTP is the one exception to App Transport Security; the app is a menu bar agent and says why it
    /// wants the microphone.
    func testTheBundleAsksForNoMoreThanItNeeds() throws {
        let info = try XCTUnwrap(Bundle.main.infoDictionary)
        let transport = try XCTUnwrap(info["NSAppTransportSecurity"] as? [String: Any])
        XCTAssertEqual(transport.keys.sorted(), ["NSAllowsLocalNetworking"])
        XCTAssertEqual(info["LSUIElement"] as? Bool, true)
        XCTAssertFalse((info["NSMicrophoneUsageDescription"] as? String ?? "").isEmpty)
        XCTAssertNil(info["CFBundleURLTypes"], "no URL scheme: nothing outside can open the app with data")
    }

    /// Keep Pointe running: SMAppService.agent finds the launch agent only in Contents/Library/LaunchAgents, by this name,
    /// and voice-daemon starts the job by this label.
    func testTheLaunchAgentIsInTheBundleUnderItsLabel() throws {
        let plist = Bundle.main.bundleURL.appendingPathComponent("Contents/Library/LaunchAgents/\(KeepRunning.plistName)")
        let data = try Data(contentsOf: plist)
        let agent = try XCTUnwrap(PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any])
        XCTAssertEqual(agent["Label"] as? String, KeepRunning.label)
        XCTAssertEqual((agent["KeepAlive"] as? [String: Bool])?["SuccessfulExit"], false)
    }

    /// Every switch in this Mac's Settings carries an accessibility identifier: apps/macos/e2e/smoke.py presses each
    /// switch by it, and one without (Keep Pointe running, 0.12.5) failed the tag's smoke. Each `Toggle(` statement, up
    /// to its closing modifiers, names one.
    func testEverySwitchInMacSettingsHasAnIdentifier() throws {
        let source = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("PointeMac/MacSettings.swift")
        let lines = try String(contentsOf: source, encoding: .utf8).components(separatedBy: "\n")
        var toggles = 0
        for (index, line) in lines.enumerated() where line.contains("Toggle(") {
            toggles += 1
            var statement = line
            for next in lines.dropFirst(index + 1) {
                guard next.trimmingCharacters(in: .whitespaces).hasPrefix(".") else { break }
                statement += next
            }
            XCTAssertTrue(statement.contains(".accessibilityIdentifier("), "MacSettings.swift:\(index + 1): a Toggle with no identifier")
        }
        XCTAssertGreaterThanOrEqual(toggles, 5)
    }

    /// The app's own diagnostics went to print, which no one reads in an app: they go to the unified log (Console.app,
    /// subsystem io.ballerine.pointe). Settings, a failed start and a stopped Pointe have Show log, for the daemon's.
    func testDiagnosticsGoToTheLogAndTheDaemonsLogIsOneClickAway() throws {
        let here = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let sources = here.appendingPathComponent("../PointeKit/Sources").standardized
        let files = ["PointeUI/Call.swift", "PointeUI/CallWire.swift", "PointeUI/MacShell.swift", "PointeUI/AirPods.swift", "PointeUI/Pairing.swift"]
            .map { sources.appendingPathComponent($0) }
            + (try FileManager.default.contentsOfDirectory(at: sources.appendingPathComponent("PointeMacKit"), includingPropertiesForKeys: nil))
            + (try FileManager.default.contentsOfDirectory(at: here.appendingPathComponent("PointeMac"), includingPropertiesForKeys: nil))
        for file in files where file.pathExtension == "swift" {
            let text = try String(contentsOf: file, encoding: .utf8)
            XCTAssertNil(text.range(of: #"(^|[^\w.])print\("#, options: .regularExpression), "\(file.lastPathComponent): print, not the log")
        }
        let settings = try String(contentsOf: here.appendingPathComponent("PointeMac/MacSettings.swift"), encoding: .utf8)
        XCTAssertTrue(settings.contains(#"Button(MacCopy.showLog) { model.showLog() }.accessibilityIdentifier("settings.showLog")"#))
        let panels = try String(contentsOf: here.appendingPathComponent("PointeMac/Panels.swift"), encoding: .utf8)
        XCTAssertTrue(panels.contains(#"accessibilityIdentifier("setup.showLog")"#) && panels.contains(#"accessibilityIdentifier("stopped.showLog")"#))
        XCTAssertEqual(MacCopy.showLog, "Show log")
    }

    /// The box is what the shared screens ask for the daemon's address: empty until the locator verified a listener,
    /// and emptied by `lost`, so the page key waits for the next check.
    func testTheEndpointIsForgottenWhenNothingAnswers() {
        let box = EndpointBox()
        XCTAssertNil(box.endpoint)
        let daemon = LocalDaemon(endpoint: { box.endpoint }, lost: { box.set(nil) })
        box.set(DaemonEndpoint(port: 7999, credential: .pageKey("made-up", token: "made-up")))
        XCTAssertNotNil(box.endpoint)
        XCTAssertEqual(daemon, daemon)
        box.set(nil)
        XCTAssertNil(box.endpoint)
    }

    /// With no call and no daemon the shell says so, and a press of the talk shortcut is not a talk press: the caller
    /// brings the window forward instead.
    func testWithNoCallTheShellIsOffAndTheShortcutOpensTheWindow() {
        let session = MacSession(daemon: LocalDaemon(endpoint: { nil }))
        XCTAssertEqual(session.phase, .off)
        XCTAssertFalse(session.live)
        XCTAssertEqual(session.glyph, .off)
        XCTAssertEqual(session.needCount, 0)
        XCTAssertTrue(session.waiting.isEmpty)
        XCTAssertFalse(session.talkDown(), "no call: the shortcut opens the window")
        session.talkUp()
        XCTAssertEqual(session.dumpLabel, "Brain dump")
    }

    /// The AirPods press is Pointe's on a real call only: with no call, and in a demo that looks live, nothing is taken
    /// from the music and no hint shows.
    func testTheAirPodsPressIsNeverClaimedWithoutARealCall() {
        let session = MacSession(daemon: LocalDaemon(endpoint: { nil }))
        session.syncPresses(.mutePointe)
        XCTAssertNil(session.airPodsHint)
        session.tryDemo()
        XCTAssertTrue(session.live, "the demo looks live")
        session.syncPresses(.mutePointe)
        XCTAssertNil(session.airPodsHint, "a demo hears no AirPods")
        let before = UserDefaults.standard.object(forKey: "reading") as? Bool
        session.toggleVoice()
        XCTAssertEqual(UserDefaults.standard.object(forKey: "reading") as? Bool, before, "play/pause keeps no choice from an invented call")
        session.exitDemo()
    }

    /// Cancelling Touch ID on the menu's Approve: the request stays, and no window comes forward. Only an answer that was
    /// taken hides it.
    func testTheMenuKeepsACancelledRequestQuietlyAndHidesOnlyAnAcceptedOne() async throws {
        let session = MacSession(daemon: LocalDaemon(endpoint: { nil }))
        session.tryDemo()
        defer { session.exitDemo() }
        var check: LAError.Code? = .userCancel
        session.inboxDesk = AnswerDesk(owner: { _ in if let check { throw LAError(check) }; return true }, announce: { _ in })
        let item = try XCTUnwrap(session.inbox.topHeld)
        func approve() async {
            session.inboxArming = InboxArming()
            session.inboxArming.saw(session.inbox, now: Date().addingTimeInterval(-5))  // on screen for a while
            await session.answer(item, allow: true)
        }
        await approve()
        XCTAssertEqual(session.inboxProblem, InboxProblem(text: "Cancelled. No answer sent.", item: item.id, quiet: true), "no window opens for it")
        XCTAssertEqual(session.inbox.topHeld?.id, item.id, "still waiting")
        check = .authenticationFailed
        await approve()
        XCTAssertEqual(session.inboxProblem, InboxProblem(text: OwnerCopy.noMatch, item: item.id))
        XCTAssertEqual(session.inbox.topHeld?.id, item.id)
        check = nil
        await approve()
        XCTAssertNil(session.inboxProblem)
        XCTAssertNotEqual(session.inbox.topHeld?.id, item.id, "accepted: out of the menu")
    }

    /// "Try a demo" shows invented sessions with a request waiting, live, and leaving it puts the shell back.
    func testTheDemoShowsARequestAndLeavesNothingBehind() {
        let session = MacSession(daemon: LocalDaemon(endpoint: { nil }))
        session.tryDemo()
        XCTAssertTrue(session.isDemo)
        XCTAssertEqual(session.phase, .live)
        XCTAssertEqual(session.needCount, 1)
        XCTAssertEqual(session.glyph, .needsYou)
        XCTAssertEqual(session.menuTitle, MacCopy.needYou(1))
        XCTAssertEqual(session.waiting.count, 1)
        session.exitDemo()
        XCTAssertFalse(session.isDemo)
        XCTAssertEqual(session.phase, .off)
        XCTAssertEqual(session.needCount, 0)
    }

    /// Before Pointe runs, the window is the setup guide and has no call screen: Settings and About open on the guide
    /// itself (its words send people to Settings, Model keys); the other commands wait for the call screen.
    func testTheSetupGuideOpensSettingsAndAbout() {
        XCTAssertFalse(AppModel.shared.ready, "a test host finds no Pointe on this Mac")
        XCTAssertEqual(MacSetupSheet(.settings), .settings)
        XCTAssertEqual(MacSetupSheet(.about), .about)
        for command in [MacSession.Command.sessions, .newSession, .brainDump, .meeting, .type, .briefing, .machines, .phone, .nightShift,
                        .sideChat, .stopSideChat] {
            XCTAssertNil(MacSetupSheet(command), "\(command)")
        }
    }

    /// A restart from Settings keeps the call screen; a daemon found stopped at launch shows the guide, with Start. Once
    /// Pointe ran in this launch, a crash kept nothing: the window became "Set up Pointe" and the call redialled for ever
    /// with the microphone open. It keeps the call screen, with a line over it that says what happened, Start and Show log.
    func testARestartKeepsTheCallScreen() {
        XCTAssertTrue(AppModel.showsCall(daemon: .starting, restarting: true, demo: false, live: false))
        XCTAssertTrue(AppModel.showsCall(daemon: .stopped, restarting: true, demo: false, live: false))
        XCTAssertFalse(AppModel.showsCall(daemon: .stopped, restarting: false, demo: false, live: false))
        XCTAssertFalse(AppModel.showsCall(daemon: .failed("no"), restarting: true, demo: false, live: false), "a failed start says why on the guide")
        XCTAssertTrue(AppModel.showsCall(daemon: .running, restarting: false, demo: false, live: false))
        for phase in [AppModel.DaemonPhase.stopped, .checking, .starting, .failed("no")] {
            XCTAssertTrue(AppModel.showsCall(daemon: phase, restarting: false, demo: false, live: false, ran: true), "\(phase): Pointe ran in this launch")
        }
        for phase in [AppModel.DaemonPhase.noPlugin, .node, .squatter] {
            XCTAssertFalse(AppModel.showsCall(daemon: phase, restarting: false, demo: false, live: false, ran: true), "\(phase): the guide says what to do")
        }
    }

    /// Pointe that ran in this launch and is down: the line over the call screen says so, with Start and Show log. The app
    /// starts nothing by itself: it cannot tell a crash from pointe stop, a restart or an update in a terminal (launchd's
    /// Keep Pointe running starts a crashed one again), and one it started on its own would undo the person's stop.
    func testAPointeThatStoppedIsSaidAndStartedOnlyByThePerson() throws {
        XCTAssertEqual(AppModel.stoppedLine(.stopped), MacCopy.daemonDown, "one sentence for Pointe down, wherever the Mac says it")
        XCTAssertEqual(AppModel.stateLine(.stopped, build: nil), MacCopy.daemonDown)
        XCTAssertEqual(AppModel.stoppedLine(.starting), MacCopy.starting)
        XCTAssertEqual(AppModel.stoppedLine(.checking), MacCopy.starting)
        XCTAssertEqual(AppModel.stoppedLine(.failed("uv is missing.")), "Pointe did not start: uv is missing.")
        XCTAssertNil(AppModel.stoppedLine(.running))
        let model = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("PointeMac/AppModel.swift"), encoding: .utf8)
        let from = model.range(of: "func locate() async {")!.lowerBound
        let locate = String(model[from..<model.range(of: "\n    }\n", range: from..<model.endIndex)!.upperBound])
        XCTAssertFalse(locate.contains("startDaemon"), "a look never starts Pointe")
        for command in ["func addKey(", "func chooseSetup(", "private func pointeRestart("] {
            let start = model.range(of: command)!.lowerBound
            let body = String(model[start..<model.range(of: "\n    }\n", range: start..<model.endIndex)!.upperBound])
            XCTAssertTrue(body.contains("restartingAround"), "\(command): a restart the person started here shows no stopped line")
        }
    }

    /// Every build said 0.12.6: Settings and About name the build Pointe on this Mac runs ("0.12.6+gabc1234", from the
    /// status's version and build), and the folder the app starts it from.
    func testSettingsAndAboutNameTheRunningBuildAndItsFolder() throws {
        XCTAssertEqual(AppModel.stateLine(.running, build: "0.12.6+gabc1234"), "Running, version 0.12.6+gabc1234")
        XCTAssertEqual(AppModel.stateLine(.running, build: nil), "Running")
        let home = URL(fileURLWithPath: "/Users/mira")
        XCTAssertEqual(AppModel.pluginLine(root: URL(fileURLWithPath: "/Users/mira/.pointe/0.12.6"), version: "0.12.6", home: home),
                       "version 0.12.6, in ~/.pointe/0.12.6")
        XCTAssertEqual(AppModel.pluginLine(root: URL(fileURLWithPath: "/opt/pointe"), version: "0.12.6", home: home), "version 0.12.6, in /opt/pointe")
        XCTAssertEqual(AppModel.shortPath(URL(fileURLWithPath: "/Users/mira/code/pointe"), home: home), "~/code/pointe", "the folder Pointe runs from")
        let kit = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("../PointeKit/Sources/PointeUI").standardized
        let call = try String(contentsOf: kit.appendingPathComponent("CallView.swift"), encoding: .utf8)
        XCTAssertTrue(call.contains("AboutSheet(mac: status?.macBuild)"), "About names the Mac's build, as the header does")
        let window = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("PointeMac/Panels.swift"), encoding: .utf8)
        XCTAssertTrue(window.contains("MacSetupSheetView(sheet: sheet, version: model.session.daemonBuild)"), "the setup guide's About too")
    }

    /// A key, a setup or Restart restarts Pointe, and a restart ends a live call: the person is asked first ("This ends
    /// the call. Continue?"), and only a Continue lets the command end it (--during-call). Cancel runs nothing.
    func testAKeyASetupOrARestartEndsALiveCallOnlyWhenThePersonSaysSo() {
        var asked = 0
        XCTAssertEqual(AppModel.duringCall(callUp: false) { asked += 1; return true }, false, "no call: nothing to ask")
        XCTAssertEqual(asked, 0)
        XCTAssertEqual(AppModel.duringCall(callUp: true) { asked += 1; return true }, true)
        XCTAssertEqual(asked, 1)
        XCTAssertNil(AppModel.duringCall(callUp: true) { false }, "Cancel: nothing runs")
        XCTAssertEqual(MacCopy.endsCall, "This ends the call. Continue?")
    }

    /// "This ends the call" must be what happens. Turning Keep Pointe running off restarted Pointe with no question; and
    /// after a key, setup or restart the app hung up before the command ran (a refused restart still cut the call), or
    /// not at all after one that worked (its link redialled the new Pointe and a new call began). Every command that
    /// restarts Pointe goes through one path: asked first, nothing on Cancel, the call hung up after a restart that
    /// worked and only then.
    func testAChangeThatRestartsPointeEndsTheCallItSaidItWould() async throws {
        var log: [String] = []
        let cancelled = await AppModel.restarting(callUp: true, ask: { log.append("ask"); return false },
                                                  run: { _ in log.append("run"); return (true, "") }, hangUp: { log.append("hang up") })
        XCTAssertNil(cancelled)
        XCTAssertEqual(log, ["ask"], "Cancel runs nothing")
        log = []
        let done = await AppModel.restarting(callUp: true, ask: { log.append("ask"); return true },
                                             run: { during in log.append("run \(during)"); return (true, "Pointe restarted.") }, hangUp: { log.append("hang up") })
        XCTAssertEqual(done?.line, "Pointe restarted.")
        XCTAssertEqual(log, ["ask", "run true", "hang up"], "hung up after the restart worked, as it said")
        log = []
        _ = await AppModel.restarting(callUp: true, ask: { true }, run: { _ in log.append("run"); return (false, "Not restarted.") },
                                      hangUp: { log.append("hang up") })
        XCTAssertEqual(log, ["run"], "a refused restart leaves the call up")
        log = []
        _ = await AppModel.restarting(callUp: false, ask: { log.append("ask"); return true },
                                      run: { during in log.append("run \(during)"); return (true, "") }, hangUp: { log.append("hang up") })
        XCTAssertEqual(log, ["run false"], "no call: no question, nothing to hang up")
        let model = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("PointeMac/AppModel.swift"), encoding: .utf8)
        XCTAssertFalse(model.contains("locator.stop("), "no restart outside the asked path")
        for command in ["func addKey(", "func chooseSetup(", "func restartAsked(", "func setKeepRunning("] {
            let start = model.range(of: command)!.lowerBound
            let body = String(model[start..<model.range(of: "\n    }\n", range: start..<model.endIndex)!.upperBound])
            XCTAssertTrue(body.contains("Self.restarting("), "\(command) restarts Pointe through the asked path")
        }
    }

    /// A start, Restart, a key or a setup ran the installed copy's scripts and swapped a checkout's Pointe for it without a
    /// word: each runs the copy that runs (DaemonLocator.commandCopy, tested in LocatorTests).
    func testEveryStartOrRestartRunsTheCopyThatRuns() throws {
        let model = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("PointeMac/AppModel.swift"), encoding: .utf8)
        for command in ["func startDaemon(", "func addKey(", "func chooseSetup(", "func restartAsked(", "func setKeepRunning("] {
            let start = model.range(of: command)!.lowerBound
            let body = String(model[start..<model.range(of: "\n    }\n", range: start..<model.endIndex)!.upperBound])
            XCTAssertTrue(body.contains("commandPlugin"), "\(command) runs the copy that runs")
        }
    }

    /// The menu bar's inbox opened the window after a refused answer or a failed switch, but its reason was drawn only in
    /// the menu, which had closed: the window opened with no word. The reason rides with the open and stays over the
    /// window until OK.
    func testTheWindowSaysWhyTheMenuOpenedIt() throws {
        let here = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let app = try String(contentsOf: here.appendingPathComponent("PointeMac/PointeMacApp.swift"), encoding: .utf8)
        XCTAssertEqual(app.components(separatedBy: "{ model.showMain(saying: $0) }").count - 1, 2, "both inbox menus pass the reason")
        let panels = try String(contentsOf: here.appendingPathComponent("PointeMac/Panels.swift"), encoding: .utf8)
        XCTAssertTrue(panels.contains("if let note = model.windowNote") && panels.contains(#"accessibilityIdentifier("windowNote")"#))
    }

    /// A setup switch said nothing while it ran, and a local one downloads its models for minutes.
    func testASetupSwitchSaysWhatItIsDoing() {
        XCTAssertEqual(AppModel.setupNote("local", restart: true), "Downloading the models Fully local runs on this Mac: this can take several minutes…")
        XCTAssertEqual(AppModel.setupNote("two", restart: true), "Switching to Two keys: Pointe restarts on it…")
        XCTAssertEqual(AppModel.setupNote("free", restart: false), "Saving Free start…")
    }

    /// A refused key's row says so, in the accent, and offers the call screen's own way out.
    func testARefusedKeysRowSaysRefusedAndOffersFixTheKey() {
        XCTAssertEqual(KeyRow.text(.refused), "Refused")
        XCTAssertNotEqual(KeyRow.symbol(.refused), KeyRow.symbol(.inUse))
        XCTAssertEqual(MacSession.fixKeyLabel, "Fix the key")
    }

    /// The setup guide's slash commands never wrap after their slash.
    func testASlashCommandStaysWhole() {
        let line = SetupPanel.unbroken("Start it here, or run /pointe:voice in a session. See docs/setups.md.")
        XCTAssertEqual(line, "Start it here, or run /\u{2060}pointe:voice in a session. See docs/setups.md.")
        XCTAssertEqual(SetupPanel.unbroken("/pointe:stop"), "/\u{2060}pointe:stop")
    }

    /// Every menu command has a key, and no two share one (docs/design/parity.md, "Keys").
    func testTheMenusWordsAreTheSheetsTitles() {
        XCTAssertEqual(MacMenu.newSession, "New Session")
        XCTAssertEqual(MacMenu.sessions, "Sessions and Mode")
        XCTAssertEqual(MacMenu.meeting, "Start a Meeting")
        XCTAssertEqual(MacMenu.nightShift, "Night Shift", "the ledger's own title, in a menu's title case")
        XCTAssertEqual(MacMenu.sideChat, MacMenu.title("Side chat"), "the panel's own title, in a menu's title case")
        XCTAssertEqual(MacMenu.stopSideChat, MacMenu.title("Stop side chat"))
    }

    /// A menu item is in title case (the Mac's own menus are): "Hang up" next to "Start a Meeting" read as a mistake.
    func testMenuItemsAreInTitleCase() {
        XCTAssertEqual(MacMenu.title("Hang up"), "Hang Up")
        XCTAssertEqual(MacMenu.title("Brain dump"), "Brain Dump")
        XCTAssertEqual(MacMenu.title("Open the page"), "Open the Page")
        XCTAssertEqual(MacMenu.title("Show call bubble during calls"), "Show Call Bubble During Calls")
        XCTAssertEqual(MacMenu.title("Type instead of talking"), "Type Instead of Talking")
        XCTAssertEqual(MacMenu.title("Pair a phone…"), "Pair a Phone…")
        XCTAssertEqual(MacMenu.title("a new session"), "A New Session", "the first word always")
        XCTAssertEqual(MacMenu.title("Review"), "Review")
        XCTAssertEqual(MacMenu.help, "Pointe Help")
        XCTAssertEqual(MacMenu.helpURL.host, "github.com", "the docs, on a host the egress allowlist names")
    }

    // MARK: the call bubble

    /// The bubble is the call's: while one is up or being placed, and with none only when pinned. Off is off.
    /// On the setup guide (no Pointe running) Settings… and About Pointe did nothing: there was no call screen to open
    /// their sheets. Those two open over the guide; the rest need Pointe and wait for it.
    func testSettingsAndAboutOpenOnTheSetupGuide() {
        XCTAssertTrue(AppModel.setupAnswers(.settings))
        XCTAssertTrue(AppModel.setupAnswers(.about))
        for command in [MacSession.Command.sessions, .newSession, .brainDump, .meeting, .type, .briefing, .machines, .phone, .nightShift,
                        .sideChat, .stopSideChat, .approve, .deny] {
            XCTAssertFalse(AppModel.setupAnswers(command), "\(command)")
        }
    }

    /// Help opens Pointe's Mac page; macOS's own item looked for a help book the app does not have.
    func testHelpOpensTheMacAppsPage() {
        XCTAssertEqual(MacMenu.help, "Pointe Help")
        XCTAssertEqual(MacMenu.helpURL.absoluteString, "https://github.com/ballerine-io/pointe/blob/main/docs/mac-app.md")
    }

    func testTheBubbleShowsOnACallOrWhenPinned() {
        XCTAssertFalse(BubbleRule.shows(on: true, pinned: false, phase: .off), "no call: no bubble saying Not connected")
        for phase in [MacSession.Phase.connecting, .live, .reconnecting] { XCTAssertTrue(BubbleRule.shows(on: true, pinned: false, phase: phase)) }
        XCTAssertTrue(BubbleRule.shows(on: true, pinned: true, phase: .off), "pinned: on screen with no call too")
        XCTAssertFalse(BubbleRule.shows(on: false, pinned: true, phase: .live), "turned off, by × or the menu: never")
    }

    /// Always on, Say “Pointe”, or in push to talk the shortcut as the person set it, with Hold or Tap.
    func testTheTalkModeNamesTheShortcut() {
        XCTAssertEqual(BubbleRule.talkMode(pushToTalk: false, addressed: false, hold: true, shortcut: "⌥Space"), "Always on")
        XCTAssertEqual(BubbleRule.talkMode(pushToTalk: true, addressed: false, hold: true, shortcut: "⌥Space"), "Hold ⌥Space")
        XCTAssertEqual(BubbleRule.talkMode(pushToTalk: true, addressed: false, hold: false, shortcut: Shortcut.standard.display), "Tap ⌃⌥Space")
        XCTAssertEqual(BubbleRule.talkMode(pushToTalk: true, addressed: false, hold: true, shortcut: nil), "Push to talk", "no shortcut that works: none named")
        XCTAssertEqual(BubbleRule.talkMode(pushToTalk: false, addressed: true, hold: true, shortcut: "⌥Space"), "Say “Pointe”",
                       "Only when I say Pointe: not Always on, as the window and the bubble said")
        XCTAssertNotEqual(BubbleRule.talkModeGlyph(pushToTalk: true), BubbleRule.talkModeGlyph(pushToTalk: false))
    }

    /// In Always on the talk key turns the microphone off and on: the bubble's line says so, with the key, where it said
    /// "Always on" and the key's effect was a surprise (a press, words and a release left the microphone off).
    func testInAlwaysOnTheBubbleSaysWhatTheTalkKeyDoes() {
        XCTAssertEqual(BubbleRule.bubbleMode(pushToTalk: false, addressed: false, hold: true, shortcut: "⌃⌥Space"), "⌃⌥Space: mic on/off")
        XCTAssertEqual(BubbleRule.bubbleMode(pushToTalk: false, addressed: false, hold: true, shortcut: nil), "Always on", "no key that works")
        XCTAssertEqual(BubbleRule.bubbleMode(pushToTalk: false, addressed: true, hold: true, shortcut: "⌃⌥Space"), "Say “Pointe”")
        XCTAssertEqual(BubbleRule.bubbleMode(pushToTalk: true, addressed: false, hold: true, shortcut: "⌃⌥Space"), "Hold ⌃⌥Space")
    }

    /// VoiceOver has one action and no held press. In Hold to talk the action was a press and its release at once, so
    /// nothing was ever said: the first action now holds the button and the next lets go and sends. In Always on it is a
    /// tap (the key's own up comes with it, or the press is left open), the microphone on or off.
    func testVoiceOverCanTalkFromTheBubbleInEveryMode() {
        XCTAssertEqual(BubbleRule.voiceOverSteps(off: true, pushToTalk: true, hold: true, talking: false), [.call])
        XCTAssertEqual(BubbleRule.voiceOverSteps(off: false, pushToTalk: true, hold: true, talking: false), [.down], "the first action holds")
        XCTAssertEqual(BubbleRule.voiceOverSteps(off: false, pushToTalk: true, hold: true, talking: true), [.up], "the next one sends")
        XCTAssertEqual(BubbleRule.voiceOverSteps(off: false, pushToTalk: true, hold: false, talking: false), [.down], "Tap to talk: a tap")
        XCTAssertEqual(BubbleRule.voiceOverSteps(off: false, pushToTalk: true, hold: false, talking: true), [.down])
        for hold in [true, false] {
            XCTAssertEqual(BubbleRule.voiceOverSteps(off: false, pushToTalk: false, hold: hold, talking: false), [.down, .up], "Always on: mic on/off")
        }
    }

    /// The talk button sends one down per press and its up exactly once: from the gesture's end, or, when the bubble
    /// went small mid-press and the button left the screen, from its leaving. The release never came then, and the
    /// press stayed open.
    func testABubblePressEndsOnceHoweverItEnds() throws {
        var press = BubblePress()
        XCTAssertTrue(press.press())
        XCTAssertFalse(press.press(), "a drag's further changes are the same press")
        XCTAssertTrue(press.release())
        XCTAssertFalse(press.release(), "the button leaving after the release sends nothing")
        XCTAssertFalse(press.release(), "no press: no release")
        XCTAssertTrue(press.press())
        XCTAssertTrue(press.release(), "the bubble went small mid-press: its leaving ends the press")
        let bubble = try String(contentsOf: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("PointeMac/Bubble.swift"), encoding: .utf8)
        XCTAssertTrue(bubble.contains(".onDisappear(perform: letGo)"), "the talk button ends its press when it leaves the screen")
        XCTAssertTrue(bubble.contains("@GestureState private var held"), "the press follows a GestureState, which ends however the gesture does")
    }

    /// Why a call did not start comes first; heard words keep their newest end; a session's name keeps its start, so
    /// "…ser access capability question" cannot happen.
    func testTheDetailLineSaysWhyAndKeepsANamesStart() {
        let name = "billing retry tests and the user access capability question"
        let off = BubbleRule.detail(problem: MacCopy.micDenied, phase: .off, hearing: "", session: name)
        XCTAssertEqual(off.text, MacCopy.micDenied)
        XCTAssertTrue(off.bad)
        XCTAssertFalse(off.keepsEnd)
        let named = BubbleRule.detail(problem: nil, phase: .off, hearing: "", session: name)
        XCTAssertEqual(named.text, name)
        XCTAssertFalse(named.keepsEnd, "a name is cut at its end")
        let heard = BubbleRule.detail(problem: "an old reason", phase: .live, hearing: "run the checkout tests", session: name)
        XCTAssertEqual(heard.text, "run the checkout tests", "on a call an old reason is gone")
        XCTAssertTrue(heard.keepsEnd)
        XCTAssertEqual(BubbleRule.detail(problem: nil, phase: .off, hearing: "", session: nil).text, MacCopy.appName)
    }

    /// While a side chat is on, the second line says how far it is, in place of the session's name; what is heard, and
    /// why a call did not start, still come first.
    func testTheDetailLineSaysHowFarASideChatIs() {
        let chat = BubbleRule.detail(problem: nil, phase: .live, hearing: "", session: "billing", sideChat: "Side chat: 3 of 6")
        XCTAssertEqual(chat.text, "Side chat: 3 of 6")
        XCTAssertFalse(chat.keepsEnd || chat.bad)
        XCTAssertEqual(BubbleRule.detail(problem: nil, phase: .live, hearing: "stop the side chat", session: "billing", sideChat: "Side chat: 3 of 6").text,
                       "stop the side chat")
        XCTAssertEqual(BubbleRule.detail(problem: MacCopy.micDenied, phase: .off, hearing: "", session: nil, sideChat: "Side chat: 3 of 6").text,
                       MacCopy.micDenied)
        XCTAssertEqual(BubbleRule.detail(problem: nil, phase: .live, hearing: "", session: "billing", sideChat: nil).text, "billing", "none on: the session")
    }

    /// Heard words that do not fit lose whole words from their start, never half of one.
    func testHeardWordsAreCutAtAWord() {
        XCTAssertEqual(BubbleRule.tails("ask river lantern whether"), ["ask river lantern whether", "…river lantern whether", "…lantern whether", "…whether"])
        XCTAssertEqual(BubbleRule.tails("retry"), ["retry"])
        XCTAssertEqual(BubbleRule.tails(""), [""])
    }

    /// A call the person placed that ended with a reason opens the window, where Connect says the reason and its fix;
    /// one being placed waits; one that started, or that the person cancelled, opens nothing.
    func testAFailedDialOpensTheWindowAndOneBeingPlacedWaits() {
        XCTAssertNil(BubbleRule.failedDial(phase: .connecting, problem: nil))
        XCTAssertNil(BubbleRule.failedDial(phase: .reconnecting, problem: nil))
        XCTAssertEqual(BubbleRule.failedDial(phase: .live, problem: nil), false)
        XCTAssertEqual(BubbleRule.failedDial(phase: .off, problem: MacCopy.busy), true)
        XCTAssertEqual(BubbleRule.failedDial(phase: .off, problem: nil), false)
    }

    /// Small and full size swap around the corner nearest the screen's edges; a new bubble, and Reset Position, sit
    /// top right; a place on a display that went away is not kept.
    func testTheBubbleKeepsItsCornerAndComesHome() {
        let screen = NSRect(x: 0, y: 0, width: 1512, height: 916)
        let topRight = NSRect(x: 1228, y: 804, width: 264, height: 80)
        XCTAssertEqual(BubbleRule.resized(topRight, to: BubbleRule.small, in: screen), NSRect(x: 1412, y: 840, width: 80, height: 44))
        let bottomLeft = NSRect(x: 40, y: 30, width: 80, height: 44)
        XCTAssertEqual(BubbleRule.resized(bottomLeft, to: BubbleRule.full, in: screen), NSRect(x: 40, y: 30, width: 264, height: 80))
        let home = BubbleRule.home(size: BubbleRule.full, in: screen)
        XCTAssertTrue(screen.contains(NSRect(origin: home, size: BubbleRule.full)))
        XCTAssertGreaterThan(home.x, screen.midX)
        XCTAssertTrue(BubbleRule.reachable(topRight, screens: [screen]))
        XCTAssertFalse(BubbleRule.reachable(NSRect(x: 2400, y: 300, width: 264, height: 80), screens: [screen]))
    }

    /// Push to talk with a session waiting: the state's circle turns orange while you talk, and the orange dot that says
    /// a session waits sat on that circle's corner, where the two ran together. The dot is the talk mode glyph's now.
    func testTheSmallBubblesWaitingDotNeverTouchesTheStatesCircle() {
        let pill = BubbleRule.Pill()
        XCTAssertFalse(pill.dot.intersects(pill.circle), "the dot overlaps the state's circle")
        XCTAssertGreaterThanOrEqual(pill.dot.minX - pill.circle.maxX, 8, "the dot stands clear of the circle, with air between")
        XCTAssertTrue(pill.bounds.contains(pill.circle) && pill.bounds.contains(pill.glyph))
        // The pill is a capsule: at the dot's height its straight edge has given way to the round end.
        let radius = pill.bounds.height / 2
        for corner in [CGPoint(x: pill.dot.maxX, y: pill.dot.minY), CGPoint(x: pill.dot.maxX, y: pill.dot.maxY)] {
            let centre = CGPoint(x: pill.bounds.maxX - radius, y: radius)
            XCTAssertLessThanOrEqual(hypot(max(0, corner.x - centre.x), corner.y - centre.y), radius - 2, "the dot stays inside the pill")
        }
        XCTAssertEqual(pill.dot.width, 9)
        XCTAssertEqual(pill.circle.midY, pill.glyph.midY, accuracy: 0.01, "the circle and the glyph share a line")
    }

    /// While Pointe thinks the bubble's circle shows three dots, in the full bubble and the small one: the turn was taken.
    /// Talking (a press held) and no call come first; with the mic off the dots still show, since the words were typed.
    func testTheBubblesCircleShowsThinking() {
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .live, thinking: true, pushToTalk: false, talking: false, muted: false), "ellipsis")
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .live, thinking: true, pushToTalk: true, talking: false, muted: false), "ellipsis")
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .live, thinking: true, pushToTalk: true, talking: true, muted: false), "mic.fill")
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .off, thinking: true, pushToTalk: false, talking: false, muted: false), "phone.fill")
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .live, thinking: false, pushToTalk: false, talking: false, muted: false), "mic.fill")
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .live, thinking: false, pushToTalk: false, talking: false, muted: true), "mic.slash.fill")
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .live, thinking: false, pushToTalk: true, talking: false, muted: false), "mic")
        XCTAssertEqual(BubbleRule.thinkingGlyph, "ellipsis")
        // A link dialled again or a call being placed is not "no call": no phone, which says Connect and would hang up.
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .reconnecting, thinking: false, pushToTalk: true, talking: false, muted: false), "mic")
        XCTAssertEqual(BubbleRule.stateGlyph(phase: .connecting, thinking: false, pushToTalk: false, talking: false, muted: false), "mic.fill")
    }

    /// The skip key is shown the way the talk key is: "Skip ⌃⌥S" beside "Hold ⌃⌥Space" in the window, and on the bubble's
    /// own line while Pointe speaks (what the keys do now).
    func testTheSkipShortcutIsShownAsTheTalkShortcutIs() {
        let key = Shortcut.Role.skip.standard.display
        XCTAssertEqual(BubbleRule.skipHint(shortcut: key), "Skip ⌃⌥S")
        XCTAssertNil(BubbleRule.skipHint(shortcut: nil), "no working shortcut: nothing to name")
        let quiet = BubbleRule.modeLine(talkMode: "Hold ⌃⌥Space", speaking: false, skipHint: "Skip ⌃⌥S")
        XCTAssertEqual(quiet.text, "Hold ⌃⌥Space")
        XCTAssertFalse(quiet.skip)
        let speaking = BubbleRule.modeLine(talkMode: "Hold ⌃⌥Space", speaking: true, skipHint: "Skip ⌃⌥S")
        XCTAssertEqual(speaking.text, "Skip ⌃⌥S")
        XCTAssertTrue(speaking.skip)
        XCTAssertEqual(BubbleRule.modeLine(talkMode: "Always on", speaking: true, skipHint: nil).text, "Always on")
        XCTAssertEqual(MacCopy.skip(shortcut: key), "Skip this message (⌃⌥S)")
        XCTAssertEqual(MacCopy.skip(shortcut: nil), "Skip this message")
    }

    /// One combination does one thing: the skip shortcut may not be the talk shortcut, nor a key macOS answers itself.
    func testTheSkipShortcutMayNotBeTheTalkShortcut() {
        let skip = Shortcut.Role.skip.standard
        XCTAssertNil(AppModel.problem(skip, besides: .standard, .talk))
        XCTAssertEqual(AppModel.problem(.standard, besides: .standard, .talk), "⌃⌥Space is the talk shortcut. Choose another.")
        XCTAssertNil(AppModel.problem(nil, besides: .standard, .talk), "no skip shortcut is a choice, not a problem")
        XCTAssertNotNil(AppModel.problem(Shortcut(keyCode: 1, modifiers: 0), besides: .standard, .talk), "S alone would be taken from every app")
        XCTAssertNotNil(AppModel.problem(Shortcut(keyCode: 49, modifiers: Shortcut.command), besides: .standard, .talk), "Spotlight's")
        // The talk shortcut set to the skip shortcut's keys: Settings names the clash, not macOS, and skip keeps them.
        XCTAssertEqual(AppModel.problem(skip, besides: skip, .skip), "⌃⌥S is the skip shortcut. Choose another.")
    }

    /// The app has two hot keys, and Carbon hands every hot key's event to every handler: each hears only its own.
    func testAHotKeyHearsOnlyItsOwnEvent() {
        XCTAssertTrue(HotKey.hears(1, as: 1) && HotKey.hears(2, as: 2))
        XCTAssertFalse(HotKey.hears(2, as: 1), "the skip key pressed the talk button")
        XCTAssertFalse(HotKey.hears(1, as: 2), "the talk key skipped a message")
    }

    /// The bug behind "nothing happens when I click it": the panel never becomes key and the app is not active, so a
    /// view that does not take the first mouse never sees the click. The bubble's host takes it, and the panel is not
    /// dragged by its background (which would take the mouse down before the view could tell a click from a drag).
    func testTheBubbleTakesTheFirstClick() throws {
        let panel = Windows.bubblePanel(Text("bubble"))
        let host = try XCTUnwrap(panel.contentView as? BubbleHost<Text>)
        XCTAssertTrue(host.acceptsFirstMouse(for: nil))
        XCTAssertFalse(panel.isMovableByWindowBackground)
        XCTAssertFalse(panel.canBecomeKey, "it never takes the keyboard from the app in front")
        XCTAssertTrue(panel.styleMask.contains(.nonactivatingPanel))
        XCTAssertEqual(panel.frame.size, BubbleRule.full)
    }

    /// A launch the person made opens the window (the menu bar item may be behind the notch); one at login does not.
    func testOnlyALaunchAtLoginOpensNoWindow() {
        XCTAssertTrue(AppDelegate.opensWindow(asLoginItem: false))
        XCTAssertFalse(AppDelegate.opensWindow(asLoginItem: true))
        XCTAssertFalse(AppDelegate.launchedAsLoginItem, "a test run is no login item")
    }
}
