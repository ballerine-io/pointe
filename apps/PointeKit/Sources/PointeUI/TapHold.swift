import SwiftUI

/// When a request's Deny and Approve take a tap: a moment after they came on screen, live, where they now are. A tap
/// under way was meant for what stood there before. Drawn again in the same place they neither wait anew nor wait less.
/// The page's rule (holdTaps in ui.html).
struct TapHold: Equatable {
    static let wait: TimeInterval = 0.7
    static let slack: CGFloat = 10
    private var place: CGPoint?
    /// What the buttons answer (a proposal's id), when they say: another in its place waits anew.
    private var key: String?
    /// When taps count again; nil while the buttons are not on screen.
    private(set) var until: Date?
    /// The app does not have the screen (a system sheet over it, presenting or closing; another app or window in
    /// front): nothing arms the wait until it is given back, not a move, not the card coming on screen.
    private(set) var away = false

    /// The buttons answer `key` now. Another thing than before waits anew, though it stands where the last one stood
    /// and never left the screen; the same one drawn again does not; nil answers nothing, so nothing is live.
    mutating func answers(_ key: String?, now: Date) {
        guard key != self.key else { return }
        self.key = key
        left()
        if key != nil { back(now: now) }
    }

    mutating func seen(at now: CGPoint, now time: Date) {
        if until != nil, let place, abs(place.x - now.x) <= Self.slack, abs(place.y - now.y) <= Self.slack { return }
        place = now
        if !away { until = time.addingTimeInterval(Self.wait) }
    }

    /// Off the screen: the app in the background, the card gone.
    mutating func left() { until = nil }

    mutating func back(now: Date) {
        if until == nil, !away { until = now.addingTimeInterval(Self.wait) }
    }

    /// Come back to: the app in front again, a phone unlocked. What came meanwhile was seen by nobody.
    mutating func again(now: Date) {
        if !away { until = now.addingTimeInterval(Self.wait) }
    }

    /// Whether the app has the screen. A system sheet over it (Face ID, the passcode, Touch ID), while it presents and
    /// while it closes, takes it away: a tap then was not aimed at the card. Given back, the card waits again.
    mutating func scene(active: Bool, now: Date) {
        away = !active
        until = active ? now.addingTimeInterval(Self.wait) : nil
    }

    func ready(_ now: Date) -> Bool { until.map { now >= $0 } ?? false }
}

/// The buttons it is on take no tap while they wait (TapHold).
struct HeldTaps: ViewModifier {
    var needed = true
    /// What the buttons answer, when another can take its place under them (a voice's proposals): TapHold.answers.
    var key: String? = nil
    @State private var hold = TapHold()
    @State private var live = false

    func body(content: Content) -> some View {
        content
            .disabled(needed && !live)
            .background(HoldWatch(hold: $hold, live: $live, key: key))
    }
}

/// Where the buttons it is behind are, and whether they can be seen: what their wait goes by.
private struct HoldWatch: View {
    @Binding var hold: TapHold
    @Binding var live: Bool
    let key: String?
    @State private var probe = ShownProbe()
    #if os(iOS)
    @Environment(\.scenePhase) private var scene
    #endif

    var body: some View {
        ShownProbeView(probe: probe)
            .accessibilityHidden(true)
            .allowsHitTesting(false)
            .onGeometryChange(for: CGPoint.self) { $0.frame(in: .global).origin } action: { place in
                hold.seen(at: place, now: Date())
                live = hold.ready(Date())
            }
            .onAppear {
                #if os(iOS)
                if scene != .active { hold.scene(active: false, now: Date()) }  // came on screen under a system sheet
                #endif
                hold.back(now: Date())
            }
            .onChange(of: key, initial: true) { _, now in
                hold.answers(now, now: Date())
                live = hold.ready(Date())
            }
            #if os(iOS)
            .onChange(of: scene) { _, now in  // inactive: Face ID or the passcode over the app, coming or going
                hold.scene(active: now == .active, now: Date())
                live = false
            }
            #else  // a window of AppKit's, whose scene phase says nothing sure: the app brought to the front
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                hold.scene(active: probe.front, now: Date())
                live = false
            }
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.didResignActiveNotification).merge(with: NotificationCenter.default.publisher(for: NSWindow.didResignKeyNotification))) { note in
                guard note.name == NSApplication.didResignActiveNotification || probe.isIn(note.object) else { return }
                hold.scene(active: false, now: Date())  // another app, or another window (Touch ID's), in front
                live = false
            }
            .onReceive(NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)) { note in  // another over it gone
                guard probe.isIn(note.object) else { return }
                hold.scene(active: probe.front, now: Date())
                live = false
            }
            #endif
            .task {  // under a sheet, or in a window nobody sees, they are not on screen
                var was = false
                #if os(macOS)
                var wasFront: Bool?  // read again here too: a notice missed, the card would stay held
                #endif
                while !Task.isCancelled {
                    let shown = probe.shown
                    if !shown { hold.left() } else if !was { hold.again(now: Date()); live = false }
                    was = shown
                    #if os(macOS)
                    let front = probe.front
                    if front != (wasFront ?? true) { hold.scene(active: front, now: Date()); live = false }
                    wasFront = front
                    #endif
                    try? await Task.sleep(for: .milliseconds(150))
                }
            }
            .task(id: hold.until) {
                guard let until = hold.until else { return live = false }
                live = hold.ready(Date())
                try? await Task.sleep(for: .seconds(max(0, until.timeIntervalSinceNow)))
                if !Task.isCancelled { live = true }
            }
    }
}

/// When the Call menu's Approve and Deny may answer: the same wait, for the request `answer` names. A view of its own,
/// off CallView's chain of modifiers, which an iPhone's main thread must hold (ViewStackTests).
struct KeysWatch: View {
    let answer: String?
    @Binding var hold: TapHold
    let probe: ShownProbe

    var body: some View {
        ShownProbeView(probe: probe)
            .accessibilityHidden(true)
            .allowsHitTesting(false)
            .onChange(of: answer, initial: true) { _, now in
                hold.left()
                if now != nil { hold.back(now: Date()) }
            }
            #if os(macOS)
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in again() }
            .onReceive(NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)) { note in
                if probe.isIn(note.object) { again() }  // reopened, or its sheet gone
            }
            .onReceive(NotificationCenter.default.publisher(for: NSWindow.didChangeOcclusionStateNotification)) { note in
                if probe.isIn(note.object) { again() }
            }
            #endif
    }

    private func again() {
        if answer != nil { hold.again(now: Date()) }
    }
}

/// Whether a view can be seen: its window is, and no sheet is over it.
@MainActor final class ShownProbe {
    #if os(iOS)
    weak var view: UIView?

    var shown: Bool {
        guard let view, view.window != nil else { return false }
        var next = view.next
        while let responder = next {
            if let screen = responder as? UIViewController { return screen.presentedViewController == nil }
            next = responder.next
        }
        return true
    }
    #else
    weak var view: NSView?

    /// Its own window's notice: a menu's window, as the menu opens, posts them too.
    func isIn(_ window: Any?) -> Bool { view?.window.map { $0 === window as AnyObject? } ?? false }

    var shown: Bool {
        guard let window = view?.window else { return false }
        return window.occlusionState.contains(.visible) && window.attachedSheet == nil
    }

    /// The app in front and this window its key one: what a click on the card goes to.
    var front: Bool { NSApp.isActive && view?.window?.isKeyWindow == true }
    #endif
}

#if os(iOS)
struct ShownProbeView: UIViewRepresentable {
    let probe: ShownProbe

    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        view.isUserInteractionEnabled = false
        probe.view = view
        return view
    }

    func updateUIView(_ view: UIView, context: Context) { probe.view = view }
}
#else
struct ShownProbeView: NSViewRepresentable {
    let probe: ShownProbe

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        probe.view = view
        return view
    }

    func updateNSView(_ view: NSView, context: Context) { probe.view = view }
}
#endif
