import SwiftUI

/// When a request's Deny and Approve take a tap: a moment after they came on screen, live, where they now are. A tap
/// under way was meant for what stood there before. Drawn again in the same place they neither wait anew nor wait less.
/// The page's rule (holdTaps in ui.html).
struct TapHold: Equatable {
    static let wait: TimeInterval = 0.7
    static let slack: CGFloat = 10
    private var place: CGPoint?
    /// When taps count again; nil while the buttons are not on screen.
    private(set) var until: Date?

    mutating func seen(at now: CGPoint, now time: Date) {
        if until != nil, let place, abs(place.x - now.x) <= Self.slack, abs(place.y - now.y) <= Self.slack { return }
        place = now
        until = time.addingTimeInterval(Self.wait)
    }

    /// Off the screen: the app in the background, the card gone.
    mutating func left() { until = nil }

    mutating func back(now: Date) {
        if until == nil { until = now.addingTimeInterval(Self.wait) }
    }

    /// Come back to: the app in front again, a phone unlocked. What came meanwhile was seen by nobody.
    mutating func again(now: Date) { until = now.addingTimeInterval(Self.wait) }

    func ready(_ now: Date) -> Bool { until.map { now >= $0 } ?? false }
}

/// The buttons it is on take no tap while they wait (TapHold).
struct HeldTaps: ViewModifier {
    @State private var hold = TapHold()
    @State private var live = false
    #if os(iOS)
    @Environment(\.scenePhase) private var scene
    #endif

    func body(content: Content) -> some View {
        content
            .disabled(!live)
            .onGeometryChange(for: CGPoint.self) { $0.frame(in: .global).origin } action: { place in
                hold.seen(at: place, now: Date())
                live = hold.ready(Date())
            }
            .onAppear { hold.back(now: Date()) }
            #if os(iOS)
            .onChange(of: scene) { _, now in
                guard now == .active else { return }
                hold.again(now: Date())
                live = false
            }
            #else  // a window of AppKit's, whose scene phase says nothing sure: the app brought to the front
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                hold.again(now: Date())
                live = false
            }
            #endif
            .task(id: hold.until) {
                guard let until = hold.until else { return live = false }
                live = hold.ready(Date())
                try? await Task.sleep(for: .seconds(max(0, until.timeIntervalSinceNow)))
                if !Task.isCancelled { live = true }
            }
    }
}
