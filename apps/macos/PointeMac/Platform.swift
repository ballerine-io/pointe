import AppKit
import PointeMacKit
import ServiceManagement

/// Start at login, through `SMAppService`: the user sees and can remove it in System Settings → General → Login Items.
@MainActor
enum LoginItem {
    static var isOn: Bool { SMAppService.mainApp.status == .enabled }

    /// Returns what went wrong, or nil.
    static func set(_ on: Bool) -> String? {
        do {
            if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
            return nil
        } catch {
            return error.localizedDescription
        }
    }
}

/// Keep Pointe running: the launch agent in Contents/Library/LaunchAgents (`KeepRunning`), registered with
/// `SMAppService.agent`. macOS lists it under System Settings → General → Login Items, "Allow in the Background".
@MainActor
enum DaemonAgent {
    private static var service: SMAppService { SMAppService.agent(plistName: KeepRunning.plistName) }

    static var status: KeepRunning.Status {
        switch service.status {
        case .enabled: .enabled
        case .requiresApproval: .requiresApproval
        case .notFound: .notFound
        case .notRegistered: .notRegistered
        @unknown default: .notRegistered
        }
    }

    /// Returns what went wrong, or nil. Registering loads the job at once, and launchd starts `serve` (RunAtLoad);
    /// unregistering stops it.
    static func set(_ on: Bool) -> String? {
        do {
            if on { try service.register() } else { try service.unregister() }
            return nil
        } catch {
            return status == .requiresApproval ? nil : error.localizedDescription  // the row says it, with its button
        }
    }

    static func openLoginItems() { SMAppService.openSystemSettingsLoginItems() }
}

/// Both login items at once, for `pointe uninstall` (`KeepRunning.unregisterFlag`): Apple does not document whether
/// macOS drops a deleted app's login items, so they are unregistered while the app is still there. Returns what failed.
@MainActor
enum LoginItems {
    static func unregisterAll() -> [String] {
        [SMAppService.mainApp, SMAppService.agent(plistName: KeepRunning.plistName)].compactMap { service in
            guard service.status == .enabled || service.status == .requiresApproval else { return nil }
            do {
                try service.unregister()
                return nil
            } catch {
                return error.localizedDescription
            }
        }
    }
}
