import SwiftUI

/// "Memory paused" under the call's state, as the page's chip says it (memory.py, /voice/status `memory_paused`): the
/// lines the user asked Pointe to remember are not used now, for good ("all") or for this call ("call").
enum MemoryCopy {
    static let paused = "Memory paused"
    static let pausedForCall = "Memory paused for this call"
    static let why = "Pointe is not using the lines you asked it to remember."
    static let whereOnPhone = "Memory is on your Mac: open Pointe's page there, then Settings, Memory."

    /// The chip's words: only on a call, only for a pause this app knows; nothing from an older Mac.
    static func chip(_ status: API.Status?) -> String? {
        guard let status, status.connected else { return nil }
        switch status.memory_paused {
        case "all": return paused
        case "call": return pausedForCall
        default: return nil
        }
    }
}

extension EnvironmentValues {
    /// Opens Pointe's page on this Mac at its Memory section (/voice#memory; an older page shows its top). Nil where
    /// there is no such page: the phone, a demo, a call on another machine.
    @Entry public var openMemory: (() -> Void)? = nil
}

/// The chip itself. On the Mac it opens the page, where Memory is; the phone cannot open this Mac's page, so it says
/// where Memory is.
struct MemoryPausedChip: View {
    let line: String
    @Environment(\.openMemory) private var openPage
    @State private var explain = false

    var body: some View {
        Button {
            if let openPage { openPage() } else { explain = true }
        } label: {
            Label(line, systemImage: "pause.circle")
                .font(.brand(.caption)).foregroundStyle(Brand.muted)
                .underline(color: Brand.lineStrong)
                .lineLimit(1)
                .touchTarget(height: 16)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(line)
        .accessibilityHint(openPage == nil ? MemoryCopy.whereOnPhone : MemoryCopy.why)
        .accessibilityIdentifier("memoryPaused")
        .alert(line, isPresented: $explain) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("\(MemoryCopy.why) \(MemoryCopy.whereOnPhone)")
        }
    }
}
