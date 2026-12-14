import AppKit
import PointeKit
import PointeUI
import SwiftUI

/// The call bubble's rules, apart from its drawing, so the unit tests can read each one.
enum BubbleRule {
    /// On screen while a call is up or being placed. With no call only when the person pinned it ("Keep it on screen
    /// with no call"), and never while "Show the call bubble during calls" is off: a bubble that says "Not connected" for hours is
    /// clutter, not a control.
    static func shows(on: Bool, pinned: Bool, phase: MacSession.Phase) -> Bool { on && (pinned || phase != .off) }

    /// "Always on", "Say “Pointe”" when only words that name Pointe or a session count, or in push to talk the shortcut
    /// that talks from any app ("Hold ⌥Space"); "Push to talk" with no working shortcut.
    static func talkMode(pushToTalk: Bool, addressed: Bool, hold: Bool, shortcut: String?) -> String {
        guard pushToTalk else { return addressed ? AddressedCopy.short : "Always on" }
        guard let shortcut else { return "Push to talk" }
        return "\(hold ? "Hold" : "Tap") \(shortcut)"
    }

    /// The bubble's talk line: in Always on, what the talk key does there ("⌃⌥Space: mic on/off", AlwaysOnKey); else the
    /// talk mode. The window's microphone chip keeps the mode's name.
    static func bubbleMode(pushToTalk: Bool, addressed: Bool, hold: Bool, shortcut: String?) -> String {
        if !pushToTalk, !addressed, let shortcut { return AlwaysOnKey.hint(shortcut: shortcut) }
        return talkMode(pushToTalk: pushToTalk, addressed: addressed, hold: hold, shortcut: shortcut)
    }

    enum TalkStep: Equatable { case call, down, up }

    /// VoiceOver's one action on the talk button, which can hold nothing down: with no call it places one; in Hold to
    /// talk the first action holds the button and the next lets go and sends (a press and its release at once sent
    /// nothing); in Tap to talk it is a tap; in Always on a tap of the key, the microphone on or off.
    static func voiceOverSteps(off: Bool, pushToTalk: Bool, hold: Bool, talking: Bool) -> [TalkStep] {
        if off { return [.call] }
        if !pushToTalk { return [.down, .up] }
        if !hold { return [.down] }
        return [talking ? .up : .down]
    }

    static func talkModeGlyph(pushToTalk: Bool) -> String { pushToTalk ? "hand.tap" : "waveform" }

    /// "Skip ⌃⌥S": the key that skips what Pointe is saying, said the way the talk shortcut is. Nil with no working one.
    static func skipHint(shortcut: String?) -> String? { shortcut.map { "Skip \($0)" } }
    static let skipGlyph = "forward.end"
    static let thinkingGlyph = "ellipsis"

    /// What the bubble's circle shows: a phone with no call; while Pointe thinks, three dots (the turn was taken, and
    /// the microphone is not what matters now); else the microphone as it is, also while the call is placed or its link
    /// is dialled again: the phone would say Connect on a press that cannot place a call.
    static func stateGlyph(phase: MacSession.Phase, thinking: Bool, pushToTalk: Bool, talking: Bool, muted: Bool) -> String {
        guard phase != .off else { return "phone.fill" }
        if talking { return "mic.fill" }
        if thinking { return thinkingGlyph }
        return pushToTalk ? "mic" : (muted ? "mic.slash.fill" : "mic.fill")
    }

    /// The bubble's third line: the talk mode, and while Pointe speaks the key that skips it (what the keys do now).
    static func modeLine(talkMode: String, speaking: Bool, skipHint: String?) -> (text: String, skip: Bool) {
        if speaking, let skipHint { return (skipHint, true) }
        return (talkMode, false)
    }

    /// The small bubble, laid out: the state's circle, the talk mode's glyph, and the dot that says a session waits,
    /// inside the pill (its two-point margin taken off). The dot belongs to the glyph, never to the circle: the circle
    /// turns orange while you talk in push to talk, and an orange dot on it could not be told from it.
    struct Pill: Equatable {
        static let circle: CGFloat = 28, glyph: CGFloat = 16, dot: CGFloat = 9, gap: CGFloat = 6
        /// How far the dot stands out past the glyph's top trailing corner.
        static let dotOut = CGSize(width: 4, height: 4)

        let circle: CGRect, glyph: CGRect, dot: CGRect, bounds: CGRect

        init(size: NSSize = BubbleRule.small) {
            bounds = CGRect(x: 0, y: 0, width: size.width - 4, height: size.height - 4)
            let width = Self.circle + Self.gap + Self.glyph
            let left = (bounds.width - width) / 2
            circle = CGRect(x: left, y: (bounds.height - Self.circle) / 2, width: Self.circle, height: Self.circle)
            glyph = CGRect(x: circle.maxX + Self.gap, y: (bounds.height - Self.glyph) / 2, width: Self.glyph, height: Self.glyph)
            dot = CGRect(x: glyph.maxX + Self.dotOut.width - Self.dot, y: glyph.minY - Self.dotOut.height, width: Self.dot, height: Self.dot)
        }
    }

    /// The second line: why the last call did not start, else what is being heard, else how far a side chat is ("Side
    /// chat: 3 of 6"), else the session the voice talks to.
    /// Heard words keep their end (the newest words); a reason or a session's name keeps its start, so it reads.
    static func detail(problem: String?, phase: MacSession.Phase, hearing: String, session: String?,
                       sideChat: String? = nil) -> (text: String, keepsEnd: Bool, bad: Bool) {
        if phase == .off, let problem, !problem.isEmpty { return (problem, false, true) }
        if !hearing.isEmpty { return (hearing, true, false) }
        if let sideChat, !sideChat.isEmpty { return (sideChat, false, false) }
        return (session ?? MacCopy.appName, false, false)
    }

    /// Heard words cut to fit from their start, at a word: the whole line, then "…" and fewer of its last words, so the
    /// bubble never shows half a word ("…ntern whether the retry").
    static func tails(_ text: String) -> [String] {
        let words = text.split(separator: " ", omittingEmptySubsequences: true)
        guard words.count > 1 else { return [text] }
        return [text] + (1..<words.count).map { "…" + words[$0...].joined(separator: " ") }
    }

    /// A call the person placed ended before it started, with a reason: the window opens on it, where Connect shows the
    /// reason and its fix. Nil while the call is still being placed.
    static func failedDial(phase: MacSession.Phase, problem: String?) -> Bool? {
        switch phase {
        case .connecting, .reconnecting: nil
        case .live: false
        case .off: problem?.isEmpty == false
        }
    }

    /// The panel's size, its two-point margin for the shadow included.
    static let full = NSSize(width: 264, height: 80)
    static let small = NSSize(width: 80, height: 44)

    /// The frame for a new size: the corner nearest the screen's edges stays put, so the bubble grows into the screen.
    static func resized(_ frame: NSRect, to size: NSSize, in screen: NSRect) -> NSRect {
        let x = frame.midX > screen.midX ? frame.maxX - size.width : frame.minX
        let y = frame.midY > screen.midY ? frame.maxY - size.height : frame.minY
        return NSRect(origin: NSPoint(x: x, y: y), size: size)
    }

    /// Where the bubble starts, and where Reset Position puts it: the top right of the screen, under the menu bar.
    static func home(size: NSSize, in screen: NSRect) -> NSPoint {
        NSPoint(x: screen.maxX - size.width - 20, y: screen.maxY - size.height - 32)
    }

    /// A remembered place is kept only while its middle is on a screen: a display that went away must not take the
    /// bubble with it.
    static func reachable(_ frame: NSRect, screens: [NSRect]) -> Bool {
        screens.contains { $0.contains(NSPoint(x: frame.midX, y: frame.midY)) }
    }
}

/// The bubble's talk button as presses sent: one down per press, and its up exactly once, from the gesture's end or, when
/// the bubble went small mid-press and the button left the screen, from its leaving.
struct BubblePress {
    private(set) var down = false

    /// True when this is a new press, to be sent.
    mutating func press() -> Bool {
        defer { down = true }
        return !down
    }

    /// True when a press was sent and its release is now due.
    mutating func release() -> Bool {
        defer { down = false }
        return down
    }
}

/// The bubble's view host. The panel never becomes key and the app is usually not active, so AppKit hands a click to
/// the view only if the view takes the first mouse; without this every click on the bubble was swallowed, Connect
/// included.
/// Hover is watched here too: SwiftUI's `onHover` never fires in a panel of an app that is not active.
final class BubbleHost<Content: View>: NSHostingView<Content> {
    var hovered: ((Bool) -> Void)?
    private var area: NSTrackingArea?

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let area { removeTrackingArea(area) }
        let watch = NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self, userInfo: nil)
        addTrackingArea(watch)
        area = watch
    }

    override func mouseEntered(with event: NSEvent) {
        super.mouseEntered(with: event)
        if event.trackingArea === area { hovered?(true) }
    }

    override func mouseExited(with event: NSEvent) {
        super.mouseExited(with: event)
        if event.trackingArea === area { hovered?(false) }
    }
}

/// The call in a corner of the screen: the state, what is being heard or why the call did not start, the talk mode, a
/// talk button and who waits. Click it to open Pointe, drag it anywhere; − makes it small, × hides it. It floats over
/// other apps and never takes the keyboard from them.
struct BubbleView: View {
    @Environment(AppModel.self) private var model
    /// Down while the talk button is held: a GestureState goes back to false however the gesture ends.
    @GestureState private var held = false
    @State private var press = BubblePress()

    var body: some View {
        let small = model.bubbleSmall && !model.bubbleExpanded
        // The panel's size is the window's to set (`Windows.setBubble`, which keeps the corner nearest the screen's
        // edge): content that sized the panel itself would grow it from its top left, off the screen.
        Group { if small { pill } else { card } }
            .padding(2)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 3)
                .onChanged { model.windows.dragBubble(moved: $0.translation, ended: false) }
                .onEnded { model.windows.dragBubble(moved: $0.translation, ended: true) }
                .exclusively(before: TapGesture().onEnded {
                    if small { model.bubbleExpanded = true } else { model.windows.showMain() }
                }))
            .contextMenu {
                Button("Open Pointe") { model.windows.showMain() }
                Toggle("Keep on Screen with No Call", isOn: Binding(get: { model.bubblePinned }, set: { model.bubblePinned = $0 }))
                Button(model.bubbleSmall ? "Full Size" : "Make Small") { model.bubbleSmall.toggle() }
                Button("Reset Position") { model.windows.resetBubblePosition() }
                Divider()
                Button("Hide the Bubble") { model.bubbleOn = false }
            }
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Pointe call bubble")
            .accessibilityAction(named: "Open Pointe") { model.windows.showMain() }
            .accessibilityIdentifier(small ? "bubble.small" : "bubble")
    }

    private var card: some View {
        let session = model.session
        let detail = BubbleRule.detail(problem: session.callProblem, phase: session.phase, hearing: session.hearing, session: session.activeSession,
                                       sideChat: session.sideChatLine)
        return HStack(spacing: 10) {
            talkButton
            VStack(alignment: .leading, spacing: 1) {
                Text(session.stateTitle).font(PointeLook.font(.callout, .medium)).foregroundStyle(PointeLook.text).lineLimit(1)
                    .accessibilityIdentifier("bubble.state")
                Group {
                    if detail.keepsEnd {
                        ViewThatFits(in: .horizontal) {
                            ForEach(BubbleRule.tails(detail.text), id: \.self) { Text($0).lineLimit(1) }
                        }
                        .truncationMode(.head)  // one word longer than the bubble: the last resort
                    } else {
                        Text(detail.text).lineLimit(1).truncationMode(.tail)
                    }
                }
                .font(PointeLook.font(.caption)).foregroundStyle(detail.bad ? PointeLook.accent : PointeLook.muted)
                .help(detail.text)
                .accessibilityLabel(detail.text)
                .accessibilityIdentifier("bubble.detail")
                let mode = BubbleRule.modeLine(talkMode: model.bubbleMode, speaking: session.speaking, skipHint: model.skipHint)
                HStack(spacing: 6) {
                    Label(mode.text, systemImage: mode.skip ? BubbleRule.skipGlyph : BubbleRule.talkModeGlyph(pushToTalk: session.pushToTalk))
                        .lineLimit(1)
                        .accessibilityIdentifier("bubble.mode")
                    if let airPods = session.airPodsHint {  // the window says it in words; here the glyph, with them on hover
                        Image(systemName: AirPodsPress.glyph)
                            .help(airPods)
                            .accessibilityLabel(airPods)
                            .accessibilityIdentifier("bubble.airPods")
                    }
                }
                .font(PointeLook.font(.caption2)).foregroundStyle(PointeLook.dim)
            }
            Spacer(minLength: 0)
            VStack(alignment: .trailing, spacing: 6) {
                HStack(spacing: 2) {
                    if session.speaking {
                        control(BubbleRule.skipGlyph, help: MacCopy.skip(shortcut: model.skipHint == nil ? nil : model.skipShortcut?.display), id: "bubble.skip") {
                            session.skip()
                        }
                    }
                    control(model.bubbleSmall ? "arrow.up.left.and.arrow.down.right" : "minus",
                            help: model.bubbleSmall ? "Keep the bubble full size" : "Make the bubble small", id: "bubble.small.toggle") {
                        model.bubbleSmall.toggle()
                    }
                    control("xmark", help: "Hide the bubble (Show Call Bubble During Calls, in the menu, brings it back)", id: "bubble.close") {
                        model.bubbleOn = false
                    }
                }
                if session.needCount > 0 {
                    Button { model.windows.showMain() } label: {
                        Text("\(session.needCount)").font(PointeLook.font(.caption, .semibold)).monospacedDigit()
                            .frame(minWidth: 20, minHeight: 20).foregroundStyle(PointeLook.onOrange).background(PointeLook.orange, in: Capsule())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(MacCopy.needYou(session.needCount))
                    .help(MacCopy.needYou(session.needCount))
                }
            }
        }
        .padding(.leading, 12).padding(.trailing, 6)
        .frame(width: BubbleRule.full.width - 4, height: BubbleRule.full.height - 4)
        .background(PointeLook.card, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(PointeLook.lineStrong))
    }

    /// Small: the state in its circle and the talk mode's glyph. Hover or click shows the whole bubble.
    private var pill: some View {
        let session = model.session
        let layout = BubbleRule.Pill.self
        return HStack(spacing: layout.gap) {
            Image(systemName: glyph)
                .font(.system(size: 12, weight: .semibold))
                .frame(width: layout.circle, height: layout.circle)
                .foregroundStyle(session.talking ? PointeLook.onOrange : PointeLook.text)
                .background(session.talking ? PointeLook.orange : PointeLook.raised, in: Circle())
            Image(systemName: BubbleRule.talkModeGlyph(pushToTalk: session.pushToTalk))
                .font(.system(size: 12)).foregroundStyle(PointeLook.muted)
                .frame(width: layout.glyph, height: layout.glyph)
                .overlay(alignment: .topTrailing) {  // a session waits: on the glyph, clear of the state's circle (BubbleRule.Pill)
                    if session.needCount > 0 {
                        Circle().fill(PointeLook.orange).frame(width: layout.dot, height: layout.dot)
                            .overlay(Circle().stroke(PointeLook.card, lineWidth: 1.5))
                            .offset(x: layout.dotOut.width, y: -layout.dotOut.height)
                            .accessibilityIdentifier("bubble.small.need")
                    }
                }
        }
        .frame(width: BubbleRule.small.width - 4, height: BubbleRule.small.height - 4)
        .background(PointeLook.card, in: Capsule())
        .overlay(Capsule().stroke(PointeLook.lineStrong))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(session.stateTitle), \(model.talkMode)\(session.needCount > 0 ? ", \(MacCopy.needYou(session.needCount))" : "")")
    }

    private var glyph: String {
        let session = model.session
        return BubbleRule.stateGlyph(phase: session.phase, thinking: session.thinking, pushToTalk: session.pushToTalk,
                                     talking: session.talking, muted: session.muted)
    }

    private var talkButton: some View {
        let session = model.session
        let off = session.phase == .off, ptt = session.pushToTalk, open = session.talking
        return Image(systemName: glyph)
            .font(.system(size: 15, weight: .semibold))
            .frame(width: 36, height: 36)
            .foregroundStyle(open ? PointeLook.onOrange : PointeLook.text)
            .background(open ? PointeLook.orange : PointeLook.raised, in: Circle())
            .contentShape(Circle())
            .gesture(DragGesture(minimumDistance: 0).updating($held) { _, state, _ in state = true })
            .onChange(of: held) { _, now in now ? pressDown() : letGo() }
            .onDisappear(perform: letGo)  // the bubble went small mid-press: the gesture's end never comes
            .accessibilityElement()
            .accessibilityAddTraits(.isButton)
            .accessibilityLabel(off ? MacCopy.connect : ptt ? (open ? "Talking" : session.talkLabel) : (session.muted ? MicCopy.turnOn : MicCopy.turnOff))
            .accessibilityHint(ptt && session.holdToTalk && open ? "Activate again to send" : "")
            .accessibilityAction {
                for step in BubbleRule.voiceOverSteps(off: off, pushToTalk: ptt, hold: session.holdToTalk, talking: open) {
                    switch step {
                    case .call: Task { await model.toggleCall() }
                    case .down: session.talkDown()
                    case .up: session.talkUp()
                    }
                }
            }
            .accessibilityIdentifier("bubble.talk")
    }

    /// Placing the call or dialling its link again: a press is not a hang-up (talkDown does nothing then).
    private func pressDown() {
        guard press.press() else { return }
        if model.session.phase == .off { Task { await model.toggleCall() } } else { model.session.talkDown() }
    }

    private func letGo() {
        if press.release() { model.session.talkUp() }
    }

    private func control(_ symbol: String, help: String, id: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 9, weight: .bold)).foregroundStyle(PointeLook.muted)
                .frame(width: 18, height: 18).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(help)
        .accessibilityLabel(help)
        .accessibilityIdentifier(id)
    }
}
