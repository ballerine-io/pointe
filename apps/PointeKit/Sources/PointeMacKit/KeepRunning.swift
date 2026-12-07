#if os(macOS)
import Foundation

/// Keep Pointe running (docs/design/mac-login-item.md): launchd runs the installed Pointe's `serve` at login, and again
/// when it dies, through the launch agent the app carries in Contents/Library/LaunchAgents and registers with
/// `SMAppService.agent`. The app's decisions about it, made here so they are tested without launchd.
public enum KeepRunning {
    /// The launch agent's label and file (apps/macos/LaunchAgents), and the job `voice-daemon ensure` starts through.
    public static let label = "io.ballerine.pointe.daemon"
    public static let plistName = "\(label).plist"
    /// `pointe uninstall` starts the app's executable with this before it deletes the app (pointe/footprint.py): Open at
    /// login and Keep Pointe running are unregistered, so System Settings no longer lists them, and the app exits at once.
    public static let unregisterFlag = "--unregister-login-items"
    /// The line in bin/voice-daemon of a copy that has `serve`. An older copy would answer launchd with a usage error,
    /// a non-zero exit, and launchd would start it again every ThrottleInterval.
    public static let capability = "# capability: serve"
    /// Set once the app has turned it on by itself, or the person chose: the default is applied once, never again.
    public static let decidedKey = "pointe.keepRunning.decided"
    /// The one-time notice after the app turned it on by itself, until it is dismissed.
    public static let noticeKey = "pointe.keepRunning.notice"

    /// `SMAppService.Status`, as this module sees it (ServiceManagement is the app's).
    public enum Status: Sendable, Equatable {
        case notRegistered, enabled, requiresApproval
        /// The app has no launch agent in its bundle.
        case notFound
    }

    public enum Row: Sendable, Equatable {
        case on, off
        /// Registered, and the person turned Pointe off in System Settings, General, Login Items.
        case needsApproval
        case unavailable(String)
    }

    /// Why this Mac's Pointe cannot be kept running from here; nil when it can.
    public static func unavailable(install: PluginInstall?, paths: DaemonPaths, status: Status) -> String? {
        if status == .notFound { return Copy.noAgent }
        guard let install else { return Copy.notInstalled }
        guard paths.isDefault else { return Copy.notDefault }
        guard install.canServe else { return Copy.tooOld(install.version) }
        return nil
    }

    /// What Settings, This Mac shows.
    public static func row(status: Status, install: PluginInstall?, paths: DaemonPaths) -> Row {
        switch status {
        case .enabled: return .on
        case .requiresApproval: return .needsApproval
        case .notRegistered, .notFound:
            return unavailable(install: install, paths: paths, status: status).map(Row.unavailable) ?? .off
        }
    }

    /// The first launch that finds a Pointe able to run under launchd turns it on, once (lowest friction by default; the
    /// switch turns it off). Never in a demo, never again after the person chose, never over an existing registration.
    public static func registersAtLaunch(status: Status, decided: Bool, install: PluginInstall?, paths: DaemonPaths, demo: Bool) -> Bool {
        !demo && !decided && status == .notRegistered && unavailable(install: install, paths: paths, status: status) == nil
    }

    /// The words, kept here so the tests hold them (no em-dash: docs/brand).
    public enum Copy {
        public static let toggle = "Keep Pointe running"
        public static let help = "Pointe starts when you log in, and again if it stops unexpectedly, so your phone reaches this Mac without the app open. Off, Pointe runs only while something has started it."
        public static let turnedOn = "Pointe now keeps running in the background, so your phone reaches this Mac after a restart."
        public static let turnOff = "Turn Off"
        public static let off = "Off"
        public static let ok = "OK"
        public static let needsApproval = "macOS keeps Pointe from running in the background. Allow it in System Settings, General, Login Items."
        public static let openLoginItems = "Open Login Items…"
        public static let noAgent = "This copy of the app has no launch agent. Install Pointe.dmg, or build the app again."
        public static let notInstalled = "Install Pointe first."
        public static let notDefault = "This app uses another state folder or port (CLAUDE_VOICE_STATE, CLAUDE_VOICE_DAEMON_PORT): launchd keeps only the default Pointe running."
        public static func tooOld(_ version: String) -> String { "Pointe \(version) cannot be kept running. Update it first: pointe update, or the plugin through Claude Code." }
    }
}

extension PluginInstall {
    /// This copy's `voice-daemon` has `serve`, the mode launchd runs (`KeepRunning.capability`).
    public var canServe: Bool {
        (try? String(contentsOf: daemon, encoding: .utf8))?.contains(KeepRunning.capability) == true
    }
}
#endif
