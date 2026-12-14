#if os(macOS)
import Foundation
import PointeKit
import Testing
@testable import PointeMacKit

/// Answers `lsof` and `pgrep` from a table and records everything else it was asked to run.
final class FakeRunner: CommandRunning, @unchecked Sendable {
    private let lock = NSLock()
    private var log: [(URL, [String], [String: String]?)] = []
    private var waits: [TimeInterval] = []
    var listening = "", children = "", script = CommandResult(status: 0, output: "http://127.0.0.1:7999\n")

    var ran: [(URL, [String], [String: String]?)] { lock.withLock { log } }
    var timeouts: [TimeInterval] { lock.withLock { waits } }

    func run(_ executable: URL, _ arguments: [String], environment: [String: String]?, timeout: TimeInterval) async throws -> CommandResult {
        lock.withLock { log.append((executable, arguments, environment)); waits.append(timeout) }
        switch executable.lastPathComponent {
        case "lsof": return CommandResult(status: listening.isEmpty ? 1 : 0, output: listening)
        case "pgrep": return CommandResult(status: children.isEmpty ? 1 : 0, output: children)
        default: return script
        }
    }
}

struct Sandbox {
    let home: URL
    var state: URL { home.appendingPathComponent(".claude-voice") }

    init() throws {
        home = FileManager.default.temporaryDirectory.appendingPathComponent("pointe-locator-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: home.appendingPathComponent(".claude-voice"), withIntermediateDirectories: true)
    }

    func write(_ text: String, to path: String) throws {
        let url = home.appendingPathComponent(path)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try text.write(to: url, atomically: true, encoding: .utf8)
    }

    /// A folder that looks like the installed plugin: the manifest and an executable `bin/voice-daemon`.
    @discardableResult func plugin(_ path: String, version: String, name: String = "pointe") throws -> URL {
        try write(#"{"name": "\#(name)", "version": "\#(version)"}"#, to: "\(path)/.claude-plugin/plugin.json")
        try write("#!/bin/sh\n", to: "\(path)/bin/voice-daemon")
        let root = home.appendingPathComponent(path)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: root.appendingPathComponent("bin/voice-daemon").path)
        return root
    }

    func locator(_ runner: FakeRunner, environment: [String: String] = [:]) -> DaemonLocator {
        DaemonLocator(environment: environment, home: home, runner: runner)
    }

    func remove() { try? FileManager.default.removeItem(at: home) }
}

@Suite struct PathTests {
    let home = URL(fileURLWithPath: "/Users/mira")

    @Test func theDefaultsAreTheDaemons() {
        let paths = DaemonPaths(environment: [:], home: home)
        #expect(paths.stateDir.path == "/Users/mira/.claude-voice" && paths.port == 7860 && paths.isDefault)
    }

    @Test func theScriptsVariablesMoveBoth() {
        let paths = DaemonPaths(environment: ["CLAUDE_VOICE_STATE": "/tmp/cv-state", "CLAUDE_VOICE_DAEMON_PORT": "7999"], home: home)
        #expect(paths.stateDir.path == "/tmp/cv-state" && paths.port == 7999 && !paths.isDefault)
        #expect(DaemonPaths(environment: ["CLAUDE_VOICE_DAEMON_PORT": "seven"], home: home).port == 7860)
        #expect(DaemonPaths(environment: ["CLAUDE_VOICE_DAEMON_PORT": "70000"], home: home).port == 7860)
    }
}

@Suite struct ListenerTests {
    @Test func nothingListeningIsStopped() async throws {
        let box = try Sandbox(); defer { box.remove() }
        #expect(await box.locator(FakeRunner()).state() == .stopped)
    }

    @Test func theRecordedProcessOrItsChildIsOurs() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.write("4100\n", to: ".claude-voice/daemon.pid")
        let runner = FakeRunner()
        runner.listening = "4100\n"
        #expect(await box.locator(runner).state() == .running(pid: 4100))
        runner.listening = "4177\n"; runner.children = "4177\n"  // uv run is the parent of the Python that listens
        #expect(await box.locator(runner).state() == .running(pid: 4100))
    }

    @Test func anotherProgramOnThePortGetsNothing() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.write("4100\n", to: ".claude-voice/daemon.pid")
        try box.write("the-page-key", to: ".claude-voice/page_key")
        let runner = FakeRunner()
        runner.listening = "999\n"
        #expect(await box.locator(runner).state() == .squatter)
        await #expect(throws: LocatorError.squatter) { try await box.locator(runner).endpoint() }
    }

    @Test func aListenerWithNoPidFileIsNotTrusted() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let runner = FakeRunner()
        runner.listening = "4100\n"
        #expect(await box.locator(runner).state() == .squatter)
    }

    @Test func theKeyIsHandedOnlyToTheVerifiedDaemonAndOnLoopback() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.write("4100", to: ".claude-voice/daemon.pid")
        try box.write("the-page-key\n", to: ".claude-voice/page_key")
        try box.write("this-starts-token\n", to: ".claude-voice/token")
        let runner = FakeRunner()
        runner.listening = "4100\n"
        let endpoint = try await box.locator(runner, environment: ["CLAUDE_VOICE_DAEMON_PORT": "7999"]).endpoint()
        #expect(endpoint == DaemonEndpoint(port: 7999, credential: .pageKey("the-page-key", token: "this-starts-token")))
        #expect(endpoint.base.host == "127.0.0.1")
    }

    @Test func aDaemonThatHasNotWrittenItsKeyYetSaysSo() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.write("4100", to: ".claude-voice/daemon.pid")
        let runner = FakeRunner()
        runner.listening = "4100\n"
        await #expect(throws: LocatorError.noKey) { try await box.locator(runner).endpoint() }
        try box.write("  \n", to: ".claude-voice/page_key")
        await #expect(throws: LocatorError.noKey) { try await box.locator(runner).endpoint() }
        try box.write("the-page-key\n", to: ".claude-voice/page_key")  // a key, and no token of this start: no proof
        await #expect(throws: LocatorError.noKey) { try await box.locator(runner).endpoint() }
    }

    @Test func aNodeHasNoCall() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.write(#"{"hub": {"name": "studio"}}"#, to: ".claude-voice/node.json")
        #expect(await box.locator(FakeRunner()).state() == .node)
        await #expect(throws: LocatorError.node) { try await box.locator(FakeRunner()).endpoint() }
    }
}

@Suite struct PluginTests {
    @Test func theRecordedInstallPathWins() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let recorded = try box.plugin(".claude/plugins/cache/pointe/pointe/1.14.8", version: "1.14.8")
        try box.plugin(".claude/plugins/cache/pointe/pointe/1.15.0", version: "1.15.0")
        try box.write(#"{"plugins": {"pointe@pointe": [{"installPath": "\#(recorded.path)", "version": "1.14.8"}]}}"#,
                      to: ".claude/plugins/installed_plugins.json")
        #expect(box.locator(FakeRunner()).plugin()?.version == "1.14.8")
    }

    @Test func withoutARecordTheNewestCachedVersionIsUsed() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.plugin(".claude/plugins/cache/pointe/pointe/1.9.0", version: "1.9.0")
        try box.plugin(".claude/plugins/cache/pointe/pointe/1.14.8", version: "1.14.8")
        try box.plugin(".claude/plugins/cache/pointe/pointe/1.10.2", version: "1.10.2")
        #expect(box.locator(FakeRunner()).plugin()?.version == "1.14.8")
    }

    @Test func aFolderThatIsNotThePluginIsSkipped() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.plugin(".claude/plugins/cache/pointe/pointe/9.9.9", version: "9.9.9", name: "something-else")
        try box.write(#"{"name": "pointe", "version": "2.0.0"}"#, to: ".claude/plugins/cache/pointe/pointe/2.0.0/.claude-plugin/plugin.json")  // no bin/
        #expect(box.locator(FakeRunner()).plugin() == nil)
    }

    @Test func theNewerOfThePluginAndTheStandaloneInstallWinsAndTheStandaloneOneOnATie() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.plugin(".claude/plugins/cache/pointe/pointe/1.23.0", version: "1.23.0")
        try box.plugin(".pointe/1.24.0", version: "1.24.0")
        try box.write("standalone 1.24.0\n", to: ".pointe/1.24.0/.pointe-install")
        try box.plugin(".pointe/1.99.0", version: "1.99.0")  // no .pointe-install: install.sh never finished it
        #expect(box.locator(FakeRunner()).plugin()?.root.lastPathComponent == "1.24.0")
        #expect(box.locator(FakeRunner()).plugin()?.root.deletingLastPathComponent().lastPathComponent == ".pointe")
        try box.plugin(".claude/plugins/cache/pointe/pointe/1.25.0", version: "1.25.0")
        #expect(box.locator(FakeRunner()).plugin()?.version == "1.25.0")
        try box.plugin(".pointe/1.25.0", version: "1.25.0")
        try box.write("standalone 1.25.0\n", to: ".pointe/1.25.0/.pointe-install")
        #expect(box.locator(FakeRunner()).plugin()?.root.deletingLastPathComponent().lastPathComponent == ".pointe")
    }

    @Test func aChosenFolderAndClaudesConfigDirAreHonoured() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let chosen = try box.plugin("src/pointe", version: "1.15.0")
        #expect(box.locator(FakeRunner()).plugin(chosen: chosen)?.root == chosen)
        try box.plugin("work/plugins/cache/pointe/pointe/1.14.0", version: "1.14.0")
        let custom = box.locator(FakeRunner(), environment: ["CLAUDE_CONFIG_DIR": box.home.appendingPathComponent("work").path])
        #expect(custom.plugin()?.version == "1.14.0")
    }

    @Test func startingRunsThePluginsOwnScriptWithNoSecretInItsEnvironment() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let root = try box.plugin("src/pointe", version: "1.15.0")
        let plugin = try #require(PluginInstall(root: root))
        let runner = FakeRunner()
        let env = ["CLAUDE_VOICE_STATE": "/tmp/cv-state", "CLAUDE_VOICE_DAEMON_PORT": "7999", "ANTHROPIC_API_KEY": "sk-made-up",
                   "PATH": "/usr/bin:/bin", "HOME": box.home.path]
        try await box.locator(runner, environment: env).ensure(plugin)
        let (executable, arguments, passed) = try #require(runner.ran.last)
        #expect(executable.path.hasSuffix("src/pointe/bin/voice-daemon") && arguments == ["ensure"])
        let sent = try #require(passed)
        #expect(sent["CLAUDE_VOICE_STATE"] == "/tmp/cv-state" && sent["CLAUDE_VOICE_DAEMON_PORT"] == "7999")
        #expect(sent["ANTHROPIC_API_KEY"] == nil)
        #expect(sent["PATH"]?.contains("/.local/bin") == true && sent["PATH"]?.contains("/opt/homebrew/bin") == true)
    }

    @Test func aStartThatFailsSaysTheScriptsLastLines() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        runner.script = CommandResult(status: 1, errors: "\nvoice-daemon: uv is missing. Install it: https://docs.astral.sh/uv/\n")
        await #expect(throws: LocatorError.startFailed("voice-daemon: uv is missing. Install it: https://docs.astral.sh/uv/")) {
            try await box.locator(runner).ensure(plugin)
        }
    }

    @Test func addingAKeyRunsThePluginsDialogAndNeverSeesTheKey() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        runner.script = CommandResult(status: 0, output: "Saved your soniox key in the Keychain as soniox-api-key.\n")
        let said = try await box.locator(runner).addKey(.soniox, plugin: plugin)
        #expect(said.ok && said.line.hasPrefix("Saved your soniox key"))
        #expect(runner.ran.last?.1 == ["key", "soniox"])
        #expect(runner.timeouts.last ?? 0 >= 1800, "the key window waits for a person: it was killed at 300 s while the guide said five minutes")
    }

    /// A key or a setup that failed said nothing (or a line from the wrong stream): its own reason, from stderr, comes
    /// first, then the script's last line.
    @Test func aKeyOrSetupThatFailsSaysWhy() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        runner.script = CommandResult(status: 1, output: "Setup: Two keys. Pointe now uses Soniox and Anthropic.\nNot switched: Pointe keeps running as it was.\n",
                                      errors: "ok   the ears\nfix  The Anthropic key was refused.\nNot restarted: Pointe keeps running as it was.\n")
        let locator = box.locator(runner)
        let setup = try await locator.chooseSetup("two", plugin: plugin, restart: true)
        #expect(!setup.ok)
        #expect(setup.line == "fix  The Anthropic key was refused.\nNot restarted: Pointe keeps running as it was.\nNot switched: Pointe keeps running as it was.")
        runner.script = CommandResult(status: 2)
        let failed = try await locator.addKey(.soniox, plugin: plugin)
        #expect(!failed.ok && failed.line == "It stopped with exit status 2.", "nothing printed: the status at least")
    }

    /// `pointe setup <id> --restart`, one command, when Pointe runs: a restart it refuses puts the setup before back. A
    /// live call ends only when the person said so (--during-call); a stopped Pointe gets the setup alone.
    @Test func aSetupRestartsARunningPointeInOneCommandAndEndsACallOnlyWhenAsked() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        runner.script = CommandResult(status: 0, output: "Pointe runs on Two keys now.\n")
        let locator = box.locator(runner)
        #expect(try await locator.chooseSetup("two", plugin: plugin, restart: true).line == "Pointe runs on Two keys now.")
        #expect(runner.ran.last?.1 == ["setup", "two", "--restart"])
        _ = try await locator.chooseSetup("two", plugin: plugin, restart: true, duringCall: true)
        #expect(runner.ran.last?.1 == ["setup", "two", "--restart", "--during-call"])
        _ = try await locator.chooseSetup("free", plugin: plugin, restart: false)
        #expect(runner.ran.last?.1 == ["setup", "free"])
        _ = try await locator.addKey(.gemini, plugin: plugin, duringCall: true)
        #expect(runner.ran.last?.1 == ["key", "gemini", "--during-call"])
    }

    /// bin/pointe hands the local setups to `pointe local`, which takes neither flag: the restart is a command of its own
    /// after it, as the page's switch does; a setup that failed restarts nothing.
    @Test func aLocalSetupIsChosenThenRestartedInItsOwnCommand() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        let locator = box.locator(runner)
        _ = try await locator.chooseSetup("local", plugin: plugin, restart: true, duringCall: true)
        #expect(runner.ran.suffix(2).map(\.1) == [["setup", "local"], ["restart", "--during-call"]])
        runner.script = CommandResult(status: 1, errors: "The text model needs 32 GB.\n")
        let failed = try await locator.chooseSetup("voice-local", plugin: plugin, restart: true)
        #expect(!failed.ok && runner.ran.last?.1 == ["setup", "voice-local"])
    }

    /// Settings' Restart is `pointe restart`: it keeps a Pointe that could not start again running, says why, and ends a
    /// live call (any machine's: the page's, a phone's) only with --during-call, which the person said yes to.
    @Test func restartIsPointeRestartAndEndsACallOnlyWhenAsked() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        runner.script = CommandResult(status: 3, errors: "A call from the iPhone is live: restarting Pointe now would end it.\n")
        let refused = try await box.locator(runner).restart(plugin)
        #expect(!refused.ok && refused.line.hasPrefix("A call from the iPhone is live"))
        #expect(runner.ran.last?.1 == ["restart"])
        _ = try await box.locator(runner).restart(plugin, duringCall: true)
        #expect(runner.ran.last?.1 == ["restart", "--during-call"])
    }

    /// The keys a vendor refused, as the daemon remembers them in its state folder (vendors.REFUSED_FILE): the vendor and
    /// a time, no key material. An unknown vendor or a broken file is nothing refused.
    @Test func theRefusedKeysAreReadFromTheStateFolder() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let locator = box.locator(FakeRunner())
        #expect(locator.refusedKeys().isEmpty)
        try box.write(#"{"anthropic": 1765000000.5, "nobody": 1, "soniox": "yesterday"}"#, to: ".claude-voice/refused.json")
        #expect(locator.refusedKeys() == [.anthropic])
        try box.write("not json", to: ".claude-voice/refused.json")
        #expect(locator.refusedKeys().isEmpty)
    }

    /// Open the page failed in silence. It says the script's reason, and the script's python3 is the install's own: the
    /// Mac's /usr/bin/python3, on a Mac without the developer tools, asks to install them instead of running.
    @Test func openingThePageSaysWhyItFailedAndRunsOnPointesOwnPython() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let root = try box.plugin("src/pointe", version: "1.15.0")
        try box.write("#!/bin/sh\n", to: "src/pointe/.venv/bin/python3")
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: root.appendingPathComponent(".venv/bin/python3").path)
        let plugin = try #require(PluginInstall(root: root))
        let runner = FakeRunner()
        runner.script = CommandResult(status: 1, errors: "voice-open: no browser opener found; open the page by hand\n")
        let got = try await box.locator(runner, environment: ["PATH": "/usr/bin:/bin", "HOME": box.home.path]).openPage(plugin)
        #expect(!got.ok && got.line == "voice-open: no browser opener found; open the page by hand")
        #expect(runner.ran.last?.2?["PATH"]?.hasPrefix(root.appendingPathComponent(".venv/bin").path + ":") == true)
    }

    /// A Restart, a key or a setup from the app ran the installed copy's scripts, which stopped a checkout's Pointe and
    /// started the installed one in its place, without a word. The commands run from the copy that runs: daemon.root when
    /// it is a Pointe, else the installed one.
    @Test func theCommandsRunFromTheCopyThatRuns() async throws {
        let box = try Sandbox(); defer { box.remove() }
        try box.plugin(".pointe/1.15.0", version: "1.15.0")
        try box.write("", to: ".pointe/1.15.0/.pointe-install")
        let checkout = try box.plugin("code/pointe", version: "1.15.0")
        let locator = box.locator(FakeRunner())
        #expect(locator.commandCopy()?.root.lastPathComponent == "1.15.0", "nothing runs: the installed copy")
        try box.write(checkout.path + "\n", to: ".claude-voice/daemon.root")
        #expect(locator.commandCopy()?.root.standardizedFileURL == checkout.standardizedFileURL, "the checkout that runs")
        try box.write(box.home.appendingPathComponent("gone").path, to: ".claude-voice/daemon.root")
        #expect(locator.commandCopy()?.root.lastPathComponent == "1.15.0", "a folder that is no Pointe now: the installed copy")
    }

    /// The folder the running Pointe started from, as bin/voice-daemon records it (`daemon.root`, which pointe doctor reads
    /// too): a checkout can run while the app would start the installed copy.
    @Test func theRunningCopysFolderIsRead() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let locator = box.locator(FakeRunner())
        #expect(locator.runningRoot() == nil)
        try box.write("/Users/mira/code/pointe\n", to: ".claude-voice/daemon.root")
        #expect(locator.runningRoot()?.path == "/Users/mira/code/pointe")
    }


    /// Every script of the plugin goes through the runner, which starts it disclaimed (CommandRunnerTests).
    @Test func openingThePageRunsThePluginsOwnScriptThroughTheRunner() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        try await box.locator(runner, environment: ["ANTHROPIC_API_KEY": "sk-made-up", "HOME": box.home.path]).openPage(plugin)
        let (executable, arguments, passed) = try #require(runner.ran.last)
        #expect(executable.path.hasSuffix("src/pointe/bin/voice-open") && arguments.isEmpty)
        #expect(passed?["ANTHROPIC_API_KEY"] == nil && passed?["HOME"] == box.home.path)
    }

    /// "Memory paused" opens the page at its Memory section: the anchor goes to the script, which keeps the key path.
    @Test func openingThePageAtASectionNamesItsAnchorToTheScript() async throws {
        let box = try Sandbox(); defer { box.remove() }
        let plugin = try #require(PluginInstall(root: try box.plugin("src/pointe", version: "1.15.0")))
        let runner = FakeRunner()
        try await box.locator(runner, environment: ["HOME": box.home.path]).openPage(plugin, anchor: "memory")
        let (executable, arguments, _) = try #require(runner.ran.last)
        #expect(executable.path.hasSuffix("src/pointe/bin/voice-open") && arguments == ["memory"])
    }

    @Test func eachVendorsKeychainItemIsTheDaemons() {
        #expect(Vendor.allCases.map(\.service) == ["pointe.gemini-api-key", "pointe.openai-api-key", "pointe.anthropic-api-key", "pointe.soniox-api-key", "pointe.elevenlabs-api-key", "pointe.cartesia-api-key", "pointe.deepgram-api-key"])
        #expect(Vendor.allCases.map(\.legacyService) == ["gemini-api-key", "openai-api-key", "anthropic-api-key", "soniox-api-key", "elevenlabs-api-key", "cartesia-api-key", "deepgram-api-key"])
    }
}
#endif

#if os(macOS)
@Suite struct ShortcutTests {
    @Test func theDefaultIsControlOptionSpace() {
        #expect(Shortcut.standard.display == "⌃⌥Space" && Shortcut.standard.spoken == "Control Option Space")
        #expect(Shortcut.standard.problem == nil)
    }

    @Test func aKeyAloneWouldSwallowTypingButAFunctionKeyMay() {
        #expect(Shortcut(keyCode: 0, modifiers: 0).problem == .needsModifier)
        #expect(Shortcut(keyCode: 0, modifiers: Shortcut.shift).problem == .needsModifier)
        #expect(Shortcut(keyCode: 96, modifiers: 0).problem == nil)  // F5
    }

    @Test func whatMacOSAnswersItselfIsRefused() {
        #expect(Shortcut(keyCode: 49, modifiers: Shortcut.command).problem == .system("Spotlight"))
    }

    @Test func theChoiceIsKeptAndNoneStaysNone() throws {
        // One fixed domain, emptied before and after: a new name each run left a preferences file per run, and macOS
        // writes the emptied domain back even after its file is deleted.
        let suite = "io.ballerine.pointe.tests.shortcut"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defer { defaults.removePersistentDomain(forName: suite) }
        #expect(Shortcut.stored(in: defaults) == .standard)
        let chosen = Shortcut(keyCode: 40, modifiers: Shortcut.control | Shortcut.shift)
        Shortcut.store(chosen, in: defaults)
        #expect(Shortcut.stored(in: defaults) == chosen && chosen.display == "⌃⇧K")
        Shortcut.store(nil, in: defaults)
        #expect(Shortcut.stored(in: defaults) == nil)
    }

    @Test func skipHasItsOwnKeysItsOwnPlaceAndNeverTheTalkKeys() throws {
        let skip = Shortcut.Role.skip.standard
        #expect(skip.display == "⌃⌥S" && skip.spoken == "Control Option S")
        #expect(skip.problem == nil && skip != Shortcut.standard, "free on a stock Mac, and not the talk shortcut")
        #expect(Shortcut.Role.talk.standard == .standard && Shortcut.Role.talk.key == Shortcut.key)
        #expect(Set(Shortcut.Role.allCases.map(\.key)).count == Shortcut.Role.allCases.count, "each role keeps its own place")
        let name = "shortcut-roles-\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        #expect(Shortcut.stored(.skip, in: defaults) == skip)
        let chosen = Shortcut(keyCode: 45, modifiers: Shortcut.control | Shortcut.option)
        Shortcut.store(chosen, .skip, in: defaults)
        #expect(Shortcut.stored(.skip, in: defaults) == chosen && Shortcut.stored(.talk, in: defaults) == .standard,
                "changing one leaves the other")
        Shortcut.store(nil, .skip, in: defaults)
        #expect(Shortcut.stored(.skip, in: defaults) == nil && Shortcut.stored(in: defaults) == .standard)
        #expect(Shortcut.standard.clash(with: .standard, .talk) == "⌃⌥Space is the talk shortcut. Choose another.")
        #expect(skip.clash(with: .standard, .talk) == nil && skip.clash(with: nil, .talk) == nil)
    }
}
@Suite struct ReleaseWatchTests {
    /// Feeds the samples in order and says after which one (from 1) the watch called the press released; nil: never.
    func released(after samples: [Bool]) -> Int? {
        var watch = ReleaseWatch()
        for (i, down) in samples.enumerated() where watch.sample(down: down) { return i + 1 }
        return nil
    }

    @Test func aKeySeenDownThenUpThreeTimesIsReleased() {
        #expect(released(after: [true, false, false, false]) == 4)
        #expect(released(after: [true, false, false]) == nil)
    }

    @Test func aBounceStartsTheCountAgain() {
        #expect(released(after: [true, false, false, true, false, false]) == nil)
        #expect(released(after: [true, false, false, true, false, false, false]) == 7)
    }

    @Test func aKeyNeverSeenDownNeverCutsAHold() {
        #expect(released(after: [Bool](repeating: false, count: 100)) == nil)
    }
}
#endif

#if os(macOS)
/// Claude Code's Pointe plugin, through the installed copy's own `bin/pointe-claude-plugin` (tests/test_claude_plugin.py
/// holds the script itself): the app only reads its one line.
@Suite struct ClaudeCodeTests {
    func installed(_ box: Sandbox, script: Bool = true) throws -> PluginInstall {
        let root = try box.plugin(".pointe/1.0.0", version: "1.0.0")
        if script {
            try box.write("#!/bin/sh\n", to: ".pointe/1.0.0/bin/pointe-claude-plugin")
            try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: root.appendingPathComponent("bin/pointe-claude-plugin").path)
        }
        return try #require(PluginInstall(root: root))
    }

    /// The line from the last click stays while it is still true: a new state (added, removed, updated) clears it.
    @Test func theLastClicksLineGoesWhenTheStateChanges() {
        #expect(ClaudeCodeState.missing.keeps("Claude Code did not add Pointe: offline", from: .missing) == "Claude Code did not add Pointe: offline")
        #expect(ClaudeCodeState.added("1.2.3").keeps("Claude Code did not add Pointe: offline", from: .missing) == nil)
        #expect(ClaudeCodeState.missing.keeps("Adding Pointe to Claude Code…", from: .added("1.2.3")) == nil)
    }

    @Test func theScriptsOneLineIsTheState() async throws {
        let box = try Sandbox()
        defer { box.remove() }
        let plugin = try installed(box)
        let runner = FakeRunner()
        let locator = box.locator(runner)
        let table: [(String, ClaudeCodeState)] = [("installed\t1.2.3\tpointe\n", .added("1.2.3")), ("installed\t1.2.3\n", .added("1.2.3")),
                                                  ("stale\t1.2.2\tpointe\n", .stale("1.2.2")),
                                                  ("missing\t/Users/x/.local/bin/claude\n", .missing), ("no-claude\n", .absent), ("", .unknown)]
        for (said, state) in table {
            runner.script = CommandResult(status: 0, output: said)
            #expect(await locator.claudeCode(plugin) == state, "\(said)")
        }
        let (script, arguments, environment) = try #require(runner.ran.last)
        #expect(script.lastPathComponent == "pointe-claude-plugin" && arguments == ["status"])
        #expect(environment?["PATH"]?.contains(".local/bin") == true, "where Claude Code's installer puts claude")
    }

    @Test func aCopyFromBeforeTheScriptIsUnknownAndNothingRuns() async throws {
        let box = try Sandbox()
        defer { box.remove() }
        let plugin = try installed(box, script: false)
        let runner = FakeRunner()
        #expect(await box.locator(runner).claudeCode(plugin) == .unknown)
        #expect(runner.ran.isEmpty)
    }

    @Test func addingSaysTheScriptsLastLineAndWhetherItWorked() async throws {
        let box = try Sandbox()
        defer { box.remove() }
        let plugin = try installed(box)
        let runner = FakeRunner()
        runner.script = CommandResult(status: 0, output: "Pointe is added to Claude Code: /pointe:voice.\n")
        let added = await box.locator(runner).addToClaudeCode(plugin)
        #expect(added.ok && added.line == "Pointe is added to Claude Code: /pointe:voice.")
        #expect(runner.ran.last?.1 == ["add"])
        runner.script = CommandResult(status: 4, output: "Claude Code needs git to add Pointe: run xcode-select --install, then try again.\n")
        let refused = await box.locator(runner).addToClaudeCode(plugin)
        #expect(!refused.ok && refused.line.contains("xcode-select --install"))
    }
}
#endif
