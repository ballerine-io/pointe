import Foundation
import SwiftUI

/// Hold without a call (pointe/presence.py): an app tells the Mac it can answer a held request, about every
/// `every` seconds, so a request with no call waits for it instead of going to its terminal. The Mac app reports while it
/// runs; the iPhone app only while it is in the foreground, and says so once when it leaves.
public struct PresenceBeat: Sendable {
    /// The Mac counts a screen live for 30 s after its last report (presence.LIVE_SECS): three chances.
    public static let every: TimeInterval = 10
    public let surface: String
    public let id: String
    private var last: Date?
    private var shown = false

    public init(surface: String, id: String = UUID().uuidString) {
        self.surface = surface
        self.id = id
    }

    /// The report to send now, if any: one when the screen comes up, then every `every` seconds while it stays; one
    /// `foreground: false` when it goes. Nil when nothing is due.
    public mutating func due(_ now: Date, foreground: Bool) -> [String: any Sendable]? {
        if foreground {
            if shown, let last, now.timeIntervalSince(last) < Self.every { return nil }
            shown = true
            last = now
            return body(true)
        }
        guard shown else { return nil }
        shown = false
        last = nil
        return body(false)
    }

    /// In front unless in the background: Face ID, the passcode, Notification Center or a banner make the app
    /// `.inactive` for a moment, and a request held for the phone must not be handed back for that.
    public static func inFront(_ phase: ScenePhase) -> Bool { phase != .background }

    private func body(_ on: Bool) -> [String: any Sendable] { ["surface": surface, "foreground": on, "id": id] }
}
