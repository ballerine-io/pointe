#if os(macOS)
import Foundation
import Testing
@testable import PointeMacKit

/// Keep Pointe running: when the app turns the launch agent on by itself, and what Settings shows.
@Suite struct KeepRunningTests {
    let defaults = DaemonPaths(environment: [:], home: URL(fileURLWithPath: "/Users/mira"))

    /// An installed copy whose voice-daemon has `serve` (or not, like 0.12.4 and older).
    func install(_ sandbox: Sandbox, serves: Bool = true, version: String = "0.13.0") throws -> PluginInstall {
        let root = try sandbox.plugin(".pointe/\(version)", version: version)
        try sandbox.write("#!/usr/bin/env bash\n" + (serves ? "\(KeepRunning.capability)  (the Mac app)\n" : "") + "exit 0\n",
                          to: ".pointe/\(version)/bin/voice-daemon")
        return try #require(PluginInstall(root: root))
    }

    @Test func theFirstLaunchWithAnAbleInstallTurnsItOnOnce() throws {
        let sandbox = try Sandbox()
        defer { sandbox.remove() }
        let able = try install(sandbox)
        #expect(KeepRunning.registersAtLaunch(status: .notRegistered, decided: false, install: able, paths: defaults, demo: false))
        // the person chose, or it was applied once: never again, even when they turned it off
        #expect(!KeepRunning.registersAtLaunch(status: .notRegistered, decided: true, install: able, paths: defaults, demo: false))
        // already registered, or turned off in Login Items: left as it is
        #expect(!KeepRunning.registersAtLaunch(status: .enabled, decided: false, install: able, paths: defaults, demo: false))
        #expect(!KeepRunning.registersAtLaunch(status: .requiresApproval, decided: false, install: able, paths: defaults, demo: false))
        // a demo keeps nothing on this Mac
        #expect(!KeepRunning.registersAtLaunch(status: .notRegistered, decided: false, install: able, paths: defaults, demo: true))
    }

    @Test func nothingIsRegisteredThatLaunchdCouldNotRun() throws {
        let sandbox = try Sandbox()
        defer { sandbox.remove() }
        let old = try install(sandbox, serves: false, version: "0.12.4")
        #expect(!old.canServe)
        #expect(!KeepRunning.registersAtLaunch(status: .notRegistered, decided: false, install: old, paths: defaults, demo: false))
        #expect(KeepRunning.row(status: .notRegistered, install: old, paths: defaults) == .unavailable(KeepRunning.Copy.tooOld("0.12.4")))
        #expect(!KeepRunning.registersAtLaunch(status: .notRegistered, decided: false, install: nil, paths: defaults, demo: false))
        #expect(KeepRunning.row(status: .notRegistered, install: nil, paths: defaults) == .unavailable(KeepRunning.Copy.notInstalled))
        // launchd runs the default state folder and port: an app started with others does not register it
        let other = DaemonPaths(environment: ["CLAUDE_VOICE_DAEMON_PORT": "7870"], home: sandbox.home)
        let able = try install(sandbox)
        #expect(!KeepRunning.registersAtLaunch(status: .notRegistered, decided: false, install: able, paths: other, demo: false))
        #expect(KeepRunning.row(status: .notRegistered, install: able, paths: other) == .unavailable(KeepRunning.Copy.notDefault))
        // a bundle without the plist
        #expect(KeepRunning.row(status: .notFound, install: able, paths: defaults) == .unavailable(KeepRunning.Copy.noAgent))
    }

    @Test func settingsShowsTheSwitchAndWhenMacOSWantsApproval() throws {
        let sandbox = try Sandbox()
        defer { sandbox.remove() }
        let able = try install(sandbox)
        #expect(KeepRunning.row(status: .enabled, install: able, paths: defaults) == .on)
        #expect(KeepRunning.row(status: .notRegistered, install: able, paths: defaults) == .off)
        #expect(KeepRunning.row(status: .requiresApproval, install: able, paths: defaults) == .needsApproval)
        // on stays on even if the install changed under it: the switch can still turn it off
        #expect(KeepRunning.row(status: .enabled, install: nil, paths: defaults) == .on)
    }

    @Test func theWordsHaveNoEmDash() {
        let words = [KeepRunning.Copy.toggle, KeepRunning.Copy.help, KeepRunning.Copy.turnedOn, KeepRunning.Copy.needsApproval,
                     KeepRunning.Copy.noAgent, KeepRunning.Copy.notDefault, KeepRunning.Copy.tooOld("1.0.0")]
        #expect(words.allSatisfy { !$0.contains("\u{2014}") })
    }
}
#endif
