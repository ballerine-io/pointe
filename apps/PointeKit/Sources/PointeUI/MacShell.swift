#if os(macOS)
import AppKit
import LocalAuthentication
import os
import PointeKit
import SwiftUI

/// The Mac app's side of a call, for its shell: the menu bar item, the call bubble, the talk shortcut and the
/// notifications (docs/design/macos-app.md). It holds the one call, which outlives the window, and reads the same
/// status the window does; the window itself is the shared call screen (`PointeMacRoot`), the one the iPhone draws.
@MainActor @Observable
public final class MacSession: CallShell {
    public enum Phase: Sendable { case off, connecting, live, reconnecting }
    /// What the menu bar item shows beside the mark: never by colour alone.
    public enum Glyph: Sendable { case down, off, live, talking, speaking, thinking, needsYou }
    public enum Command: Sendable { case settings, sessions, newSession, addSessions, brainDump, meeting, type, about, briefing, machines, phone, nightShift, sideChat, stopSideChat, approve, deny }

    /// A session that waits for an answer, for the menu.
    public struct Waiting: Identifiable, Equatable, Sendable {
        public let id: String
        public let label: String
    }

    /// The daemon on this Mac: always the first machine.
    let local: DaemonLink
    /// The machine the call goes to: this Mac, or one this app paired with (several machines, Labs).
    private(set) var link: DaemonLink
    private(set) var call: Call
    /// The paired machine the call goes to; nil is this Mac.
    private(set) var remote: Pairing?
    /// The machines this app holds besides this Mac.
    private(set) var machines: [Pairing] = []
    @ObservationIgnored private var tunnel: SSHTunnel?
    /// Counts the machine choices, so a slow one that ends after a later one changes nothing.
    @ObservationIgnored private var selection = 0
    private(set) var demo: Demo?
    private(set) var status: API.Status?
    private(set) var reach = Reach.ok
    private(set) var request: ShellRequest?
    private var requests = 0
    private var heard = Date.distantPast  // when the window last brought a status: while it does, this does not fetch
    private var asked = Date.distantPast  // when check() last asked
    private var refusals = 0  // check()'s refusals of this Mac's key in a row (PollPace)
    /// Chip changes the daemon has not confirmed yet, oldest first: laid over every status that arrives meanwhile, so a
    /// poll that left before the change cannot flip the chip back for a moment.
    private var unconfirmed: [(id: Int, change: QuickChange)] = []
    private var changes = 0
    private var poller: Task<Void, Never>?
    @ObservationIgnored private var beat = PresenceBeat(surface: "mac")
    @ObservationIgnored let presses = CallPresses(center: MacRemoteCommands())
    @ObservationIgnored private var alwaysOnKey = AlwaysOnKey()
    // The inbox in the menu (InboxMenu.swift): what finished since the menu last closed, why the last answer from it
    // did not land, and what was answered from it and is not yet gone from the status.
    var inboxDone: [InboxDone] = []
    var inboxProblem: InboxProblem? {  // a line over the menu's list: the list moves as it comes and goes
        didSet { if (oldValue == nil) != (inboxProblem == nil) { inboxArming.again(now: Date()) } }
    }
    var inboxHidden: Set<String> = []
    var inboxSince: Double = InboxLook.stored()
    var inboxFirstLook = InboxLook.isFirst()
    @ObservationIgnored var inboxFetched = Date.distantPast
    @ObservationIgnored var inboxOpen = false
    @ObservationIgnored var inboxArming = InboxArming()
    // "Tell me when it's done" (Handoffs.swift): the watches this Mac has armed, read while the menu is open, and those
    // stopped from here that the Mac has not dropped from its list yet.
    var handoffs = API.Handoffs()
    var watchesCanceled: Set<String> = []
    // Since you were last here (Since.swift), read with "Done since" while the menu is open. A section that comes or goes
    // above "Needs you" moves the list, as the problem line does.
    var since = SinceMenu() {
        didSet { if oldValue.rows.isEmpty != since.rows.isEmpty { inboxArming.again(now: Date()) } }
    }

    /// `daemon`: where the app verified Pointe to be on this Mac. A demo given at launch (`-demo call`) needs none.
    public init(daemon: LocalDaemon) {
        local = DaemonLink(local: daemon)
        link = local
        call = Call(link: local)
        if SeveralMachines.on {
            #if DEBUG  // UI tests: machines given at launch, beside this Mac
            for line in (ProcessInfo.processInfo.environment["POINTE_PAIR_MORE"] ?? "").split(separator: " ") {
                if let p = Pairing(link: String(line)) { KeychainPairing().add(p) }
            }
            #endif
            machines = PairingStore.all()
        }
        demo = Demo.fromLaunch()
        status = demo?.status
        AlertCenter.shared.local = link
        if let demo { call.follow(demo.status.ptt) }
        presses.perform = { [weak self] choice in self?.playPaused(choice) }
    }

    /// Moves the call to another machine (nil: this Mac). A call that was up is dialled again there; an SSH route opens
    /// its tunnel first. The same machine again opens a tunnel that died (sleep, a network change). Only the last
    /// choice is kept: a slower tunnel opened for an earlier one is closed.
    func use(_ p: Pairing?) async {
        guard p?.storeKey != remote?.storeKey || (p?.ssh != nil && tunnel?.isAlive != true) else { return }
        selection += 1
        let mine = selection
        let wasLive = call.state != .off
        if wasLive { call.hangUp() }
        tunnel?.close()
        tunnel = nil
        let leaving = p?.storeKey != remote?.storeKey
        var target = p.map(DaemonLink.init) ?? local
        var opened: SSHTunnel?
        if let p, let ssh = p.ssh {
            do {
                opened = try await SSHTunnel.open(target: ssh, remote: p.port)
                target = DaemonLink(p.through(port: opened!.port))
            } catch {
                DaemonLink.log.error("machines: \(String(describing: error))")  // the call screen then says the machine cannot be reached
            }
        }
        // The notifications posted for the machine being left: Approve or Deny on one would go to the new machine.
        if leaving { await AlertCenter.shared.sync([], api: nil) }
        guard mine == selection else { opened?.close(); return }
        let redial = wasLive || call.state != .off  // Connect pressed while the tunnel opened
        if call.state != .off { call.hangUp() }  // the machine left is told: its held prompts go back to the terminal
        tunnel?.close()
        tunnel = opened
        remote = p
        link = target
        call = Call(link: target)
        status = nil
        refusals = 0  // another machine: the last one's refusals say nothing about it
        asked = .distantPast
        unconfirmed = []
        demo = nil
        AlertCenter.shared.local = target
        if redial { await call.start() }
    }

    /// The Add sheet's line: kept after Touch ID or the password; nil when added, else why not, in one sentence.
    func add(_ line: String) async -> String? {
        guard let parsed = PairingLink(line) else { return "That is not a Pointe pairing line." }
        let context = LAContext()
        guard (try? await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "Add a machine to Pointe")) == true
        else { return "Not added: Touch ID or the password is needed." }
        let pairing: Pairing
        switch parsed {
        case .ready(let p): pairing = p
        case .invite(var invite):
            var opened: SSHTunnel?
            if let ssh = invite.ssh {
                do { opened = try await SSHTunnel.open(target: ssh, remote: invite.port) } catch { return "\(error)" }
                invite = PairingInvite(host: "127.0.0.1", port: opened!.port, fingerprint: invite.fingerprint, code: invite.code,
                                       via: "ssh", ssh: ssh)
            }
            defer { opened?.close() }
            do {
                let (p, _) = try await invite.redeem(device: Host.current().localizedName ?? "Mac", id: "")
                pairing = invite.ssh == nil ? p : p.using(.init(kind: "ssh", host: invite.ssh ?? "", port: 7443))
            } catch let why as ConnectionProblem {
                return why.detail
            } catch {
                return error.localizedDescription
            }
        }
        KeychainPairing().add(pairing)
        machines = PairingStore.all()
        return nil
    }

    func remove(_ p: Pairing) async {
        if remote?.storeKey == p.storeKey { await use(nil) }
        KeychainPairing().remove(p)
        machines = PairingStore.all()
    }

    /// Invented sessions on screen: nothing is fetched, sent or heard.
    public var isDemo: Bool { demo != nil }

    // MARK: what the shell shows

    public var phase: Phase {
        if let demo { return demo.noCall ? .off : .live }
        switch call.state {
        case .off: return .off
        case .connecting: return .connecting
        case .live: return .live
        case .reconnecting: return .reconnecting
        }
    }

    public var live: Bool { phase == .live }
    public var pushToTalk: Bool { call.talk.ptt }
    /// "Only when I say Pointe" is on (Addressed.swift).
    public var addressed: Bool { status?.addressed?.on == true }
    public var talking: Bool { call.talk.ptt && call.talk.shows(macOpen: status?.ptt?.open == true) }
    public var muted: Bool { demo == nil ? call.muted : demo?.screen == .muted }
    public var speaking: Bool { demo == nil ? call.botSpeaking : demo?.screen == .speaking && !demoSkipped }
    var demoSkipped = false
    /// The owner's turn was taken and nothing is said yet: the state line says "Thinking…" (Thinking.swift).
    public var thinking: Bool { live && stateTitle == ThinkingCopy.thinking }
    public var hearing: String { status?.hearing ?? "" }
    public var activeSession: String? { status?.active }
    /// A side chat is on (SideChat.swift): the Call menu's Stop Side Chat, and the bubble's "Side chat: 3 of 6".
    public var sideChatOn: Bool { SideChatCopy.bubbleLine(status?.side_chat) != nil }
    public var sideChatLine: String? { SideChatCopy.bubbleLine(status?.side_chat) }
    public var sessionCount: Int { status?.sessions.count ?? 0 }
    /// The daemon's version, once it has answered.
    public var daemonVersion: String? { status?.version }
    /// Which build of it runs: its version and build ("0.12.6+gabc1234"), as `AppVersion.identity` says this app's.
    public var daemonBuild: String? { status?.macBuild }
    /// A call is up on the machine the call goes to: this app's own (being placed too), or the page's or a phone's. A
    /// restart of Pointe would end it.
    public var callUp: Bool { demo == nil && (phase != .off || status?.connected == true) }
    /// The daemon answers this app (false: stopped, or the key was refused).
    public var reachable: Bool { reach == .ok }
    /// The call goes to this Mac's own daemon, not to a paired machine.
    public var onThisMac: Bool { remote == nil }
    /// Why the last call ended or did not start, in the words Connect shows.
    public var callProblem: String? { call.problem }
    public var talkLabel: String { call.talkStyle.label }
    public var holdToTalk: Bool { call.talkStyle == .hold }
    /// False while the call is up on audio that gave no echo cancellation.
    public var cancelsEcho: Bool { call.cancelsEcho }

    private var macName: String { status?.machines?.first { $0.here == true }?.name ?? link.host }

    /// The call screen's own state line.
    public var stateTitle: String {
        CallTitle.line(phase: demo.map { $0.noCall ? .off : .live } ?? call.state, reach: reach, status: status, call: call, macName: macName,
                       dumping: status?.dumping ?? false, talking: talking, speaking: speaking, muted: muted)
    }

    /// Sessions that wait on the person: a request to approve, or a question.
    public var needCount: Int {
        MachineView(status).needingYou()
    }

    public var waiting: [Waiting] {
        let machines = MachineView(status)
        return (status?.sessions ?? []).compactMap { s in
            guard s.waiting, s.canApprove, !machines.watchOnly(s), machines.waitsFor(s) == nil, let id = s.request_id else { return nil }
            return Waiting(id: id, label: machines.label(s))
        }
    }

    public var glyph: Glyph {
        if reach != .ok && phase != .live { return .down }
        if needCount > 0 { return .needsYou }
        guard phase == .live else { return .off }
        return talking ? .talking : speaking ? .speaking : thinking ? .thinking : .live
    }

    /// The menu bar item's help tag and what VoiceOver reads.
    public var menuTitle: String {
        if reach != .ok && phase != .live {
            guard reach == .rejected else { return reach == .unreadable ? ConnectCopy.unreadableTitle : MacCopy.notAnswering }
            return remote.map { MacCopy.machineRefused($0.label) } ?? MacCopy.keyRefused
        }
        return needCount > 0 ? MacCopy.needYou(needCount) : stateTitle
    }

    /// Start a Meeting in the Call menu: while meeting mode is on in Settings, Labs (Labs.swift).
    public var meetingShown: Bool { LabsRule.meeting(status) }

    /// The agents of this Mac, for the menus' "Talk to <agent>" (Direct.swift).
    public var agents: [String] { DirectRule.agents(status) }
    /// The agent the call is in a direct conversation with; nil outside one.
    public var talkingTo: String? { status?.direct?.agent }

    /// "Talk to <agent>" from the menu bar item or the Call menu: the call screen dials if no call is up, then enters
    /// the conversation (DirectEntry). The caller brings the window forward first. Nothing is sent to the agent.
    public func talk(to agent: String) { DirectOpener.shared.want(agent, .menu) }

    /// The one brain dump button's words: start, done, or back to the review.
    public var dumpLabel: String { BrainDumpCopy.buttonLabel(status?.brain_dump) }

    // MARK: what the shell does

    /// Begins the status check that runs while the window is closed. The window's own check feeds this while it is open.
    public func start() {
        guard poller == nil else { return }
        let asks = demo == nil  // the demo asks no Mac: only its menu is kept up
        poller = Task { [weak self] in
            while !Task.isCancelled {
                if asks { await self?.check() }
                await self?.inboxTick()
                if asks { await self?.report() }
                try? await Task.sleep(for: .milliseconds(700))
            }
        }
    }

    private func check() async {
        guard Date().timeIntervalSince(heard) > 1.5 else { return }  // the window is fetching
        // A paired machine that refuses this Mac's key is asked at the window's slow pace, never every 0.7 s.
        if remote != nil, refusals >= PollPace.refusalsToSettle, Date().timeIntervalSince(asked) < PollPace.refused { return }
        asked = Date()
        call.checkHealth()
        do {
            let fresh = try await call.api.status()
            take(fresh)
            call.follow(fresh.ptt)
            await AlertCenter.shared.sync(fresh.attention, api: call.api, machines: MachineView(fresh))
            if reach != .ok { reach = .ok }
            refusals = 0
        } catch {
            let now = Reach.of(error)
            refusals = now == .rejected ? refusals + 1 : 0
            if now == .unreadable, reach != now { DaemonLink.log.error("status unreadable at \(API.codingPath(error) ?? "?", privacy: .public)") }
            if reach != now { reach = now }
        }
    }

    /// Hold without a call: while this app runs, a held request waits for it instead of going to its terminal.
    private func report() async {
        guard demo == nil, let body = beat.due(Date(), foreground: true) else { return }
        try? await call.api.presence(body)
    }

    /// Right now, after something changed that the next check should not wait for (the daemon just started).
    public func refresh() async {
        heard = .distantPast
        asked = .distantPast
        await check()
    }

    func polled(_ status: API.Status?, reach: Reach) {
        heard = Date()
        take(status)
        if reach != self.reach { self.reach = reach }
    }

    private func take(_ fresh: API.Status?) {
        var fresh = fresh
        for pending in unconfirmed { pending.change.apply(to: &fresh) }
        if fresh != status { status = fresh }
    }

    public func connect() async {
        guard demo == nil, call.state == .off else { return }
        if let p = remote, p.ssh != nil, tunnel?.isAlive != true { await use(p) }  // its tunnel died: open it again first
        guard call.state == .off else { return }
        await call.start()
    }

    public func hangUp() {
        guard demo == nil else { return }
        call.hangUp()
    }

    /// Quitting with a call up: the daemon is told before the app exits, so a held prompt goes back to its terminal now
    /// and a quick relaunch is not refused as busy. A machine that does not answer holds the quit for `limit` at most.
    public func hangUpBeforeQuit(limit: Duration = .milliseconds(1500)) async {
        guard demo == nil, call.state != .off else { return }
        let call = call
        await withTaskGroup(of: Void.self) { group in
            group.addTask { await call.hangUpAndWait() }
            group.addTask { try? await Task.sleep(for: limit) }
            await group.next()
            group.cancelAll()
        }
    }

    public func toggleCall() async {
        if call.state == .off, let missing = noVoice {
            if missing.locked { if demo == nil { await call.readKeyAgain() } } else { await addVoice(missing) }
            return
        }
        if call.state == .off { await connect() } else { hangUp() }
    }

    /// No model key on the machine the call goes to (status `no_voice`): Connect is Add a voice, in the menus and the window.
    var noVoice: API.NoVoice? { call.state == .off && reach == .ok && status?.connected != true ? status?.no_voice : nil }
    public var needsVoice: Bool { noVoice != nil }
    public var keyLocked: Bool { noVoice?.locked == true }

    /// The Connect item's words, in the menu bar item's menu and the Call menu.
    public static func connectLabel(phase: Phase, needsVoice: Bool, keyLocked: Bool = false) -> String {
        phase != .off ? MacCopy.hangUp : needsVoice ? (keyLocked ? MacCopy.tryAgain : MacCopy.addVoice) : MacCopy.connect
    }

    /// Fix the key, as the call screen says it: Settings' row for a refused key.
    public static let fixKeyLabel = ConnectCopy.fixKey

    /// The key window on the Mac (`pointe key`, through the daemon, as the window's Add a voice does).
    func addVoice(_ missing: API.NoVoice) async {
        guard demo == nil else { return }
        await call.addVoice(vendor: missing.vendor)  // the window, which the app brings forward, says what happened
    }

    public func toggleMute() { if live, !call.talk.ptt { call.toggleMute() } }

    /// The talk shortcut or the bubble went down. On a call in push to talk it is the talk button (a hold, or a tap in
    /// Tap to talk); in Always on a tap turns the microphone off or on, and a hold talks (AlwaysOnKey). While the call is
    /// placed or dialled again the press is said, not lost, and no window comes forward. False with no call: the caller
    /// brings the window forward instead.
    @discardableResult
    public func talkDown() -> Bool {
        guard TalkGate.shortcutIsTheCalls(call.state) else { return false }
        let touched = ProcessInfo.processInfo.systemUptime
        if !call.talk.ptt { call.setMuted(alwaysOnKey.down(at: touched, muted: call.muted)) }
        else if call.talkStyle == .tap { call.talkToggle(touched: touched) }
        else { call.talkPress(.shortcut, touched: touched) }
        return true
    }

    public func talkUp() {
        let muted = alwaysOnKey.up(at: ProcessInfo.processInfo.systemUptime)
        guard TalkGate.shortcutIsTheCalls(call.state) else { return }
        if !call.talk.ptt { if let muted { call.setMuted(muted) } }
        else if call.talkStyle == .hold { call.talkRelease(.shortcut) }
    }

    /// The skip shortcut, or the bubble's skip button: what Pointe is saying stops, here at once and on the Mac's side,
    /// and it goes on to the next line that waits. False with nothing being said: the key does nothing then.
    @discardableResult
    public func skip() -> Bool {
        guard speaking else { return false }
        if demo != nil { demoSkipped = true; return true }
        call.hush()
        let api = call.api
        Task { try? await api.skip() }
        return true
    }

    /// Mute Pointe from outside the window (play/pause): what the status line's button does (CallView `setMute`).
    public func toggleVoice() {
        guard demo == nil, call.state == .live else { return }
        let on = !MuteChoice.on(status: status, stored: MuteChoice.stored())
        MuteChoice.store(on)
        if on, status?.reading?.held == nil { call.hush() }
        let call = call
        Task { try? await call.muteRequests.send(on, with: call.api) }
    }

    /// Play/pause is Pointe's on a real call only, never a demo's, and given back at hang-up (AirPods.swift). A link
    /// being dialled again is still the call: the key is not handed to the music and back.
    public func syncPresses(_ choice: PlayPause) {
        presses.update(onCall: onRealCall, choice: choice)
    }

    private var onRealCall: Bool { demo == nil && (call.state == .live || call.state == .reconnecting) }

    private func playPaused(_ choice: PlayPause) {
        switch choice {
        case .mutePointe: toggleVoice()
        case .skip: skip()
        case .nothing: break
        }
    }

    /// "AirPods: press for mic off", beside the talk mode during a real call; nil with none.
    public var airPodsHint: String? {
        guard onRealCall else { return nil }
        return AirPodsPress.hint(pushToTalk: call.talk.ptt, micOff: call.muted)
    }

    /// Asks the call screen for a sheet or an action; the caller brings the window forward first.
    public func ask(_ command: Command) {
        requests += 1
        let wanted: ShellRequest.Command = switch command {
        case .settings: .settings
        case .sessions: .sessions
        case .newSession: .newSession
        case .addSessions: .addSessions
        case .brainDump: .brainDump
        case .meeting: .meeting
        case .type: .type
        case .about: .about
        case .briefing: .briefing
        case .machines: .machines
        case .phone: .phone
        case .nightShift: .nightShift
        case .sideChat: .sideChat
        case .stopSideChat: .stopSideChat
        case .approve: .approve
        case .deny: .deny
        }
        request = ShellRequest(id: requests, command: wanted)
    }

    func took(_ taken: ShellRequest) {
        if request == taken { request = nil }
    }

    // MARK: quick settings (QuickSettings.swift)

    /// What the title strip's row shows.
    var quick: QuickModel { QuickModel(status: status, microphone: call.talk.mode) }

    /// A chip, or the Voice menu: the row moves at once, and the daemon keeps it. A demo changes its own copy only.
    public func setQuick(_ change: QuickChange) {
        if case .microphone(let mode) = change {
            let before = call.talk.mode
            call.setMicrophone(mode)
            guard demo == nil else { return }
            let call = call
            Task {
                do { try await call.api.setPrefs(change.prefs) } catch { call.setMicrophone(before) }  // the Mac's gate is the rule
            }
            return
        }
        change.apply(to: &status)
        guard demo == nil else { return }
        let api = call.api
        changes += 1
        let id = changes
        unconfirmed.append((id, change))
        Task { [weak self] in
            try? await api.setPrefs(change.prefs)
            await self?.refresh()
            self?.unconfirmed.removeAll { $0.id == id }  // from the next status on, the daemon's value: a refused change goes back
        }
    }

    /// The Voice menu's state: reply length, this Mac's speed, and whether the voice takes a speed at all.
    public var quickLength: String { quick.length }
    public var quickSpeed: Double { quick.speed }
    public var quickAvailable: Bool { quick.available }
    public var quickSpeedShown: Bool { quick.speedShown }
    public var quickPolish: Bool { quick.polish }
    public var quickWhisper: Bool? { quick.whisper }

    // MARK: the demo

    /// "Try a demo", from the setup panel: invented sessions, with a request waiting. Nothing is fetched or sent.
    public func tryDemo() {
        guard demo == nil, call.state == .off else { return }
        demo = Demo.tryIt
        status = demo?.status
        reach = .ok
        if let demo { call.follow(demo.status.ptt) }
    }

    public func exitDemo() {
        guard demo?.tried == true else { return }
        demo = nil
        status = nil
        heard = .distantPast
    }

    // MARK: settings that are the daemon's and are set at the Mac only

    /// The folders a new session may start in, beside those of current and recent sessions; nil when the daemon did not say.
    public func sessionFolders() async -> [String]? {
        guard demo == nil, let (data, _) = try? await call.api.send(call.api.request("voice/prefs")),
              let prefs = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        return prefs["sessions.folders"] as? [String] ?? []
    }

    /// Nil when the daemon took them; otherwise why not, in its words.
    public func setSessionFolders(_ paths: [String]) async -> String? {
        do {
            try await call.api.setPrefs(["sessions.folders": paths])
            return nil
        } catch API.Failure.status(_, let detail) {
            return detail
        } catch {
            return MacCopy.unreachable(MacCopy.thisMac)
        }
    }

    // MARK: alerts

    public var alertsOn: Bool { AlertCenter.shared.enabled }
    /// Asks macOS the first time; the result is whether alerts are on now.
    public func setAlerts(_ on: Bool) async -> Bool { await AlertCenter.shared.setEnabled(on) }
    /// Whether the call window is the one the person is looking at (no notification then), and what a click on a
    /// notification does.
    public func alerts(isFront: @escaping @MainActor () -> Bool, opened: @escaping @MainActor () -> Void) {
        AlertCenter.shared.isFront = isFront
        AlertCenter.shared.opened = opened
    }
}

/// The Mac app's window: the call screen the iPhone app draws, on this Mac's daemon.
public struct PointeMacRoot: View {
    private let session: MacSession
    @AppStorage(Theme.key) private var theme = Theme.fallback.rawValue

    private let settings: AnyView?
    private let openMemory: (() -> Void)?

    /// `settings`: the sections of Settings that belong to this Mac alone (the shortcut, the bubble, Pointe on this Mac),
    /// which the app draws: they come after the ones every surface has. `openMemory`: the page, at its Memory section.
    public init<Sections: View>(session: MacSession, openMemory: (() -> Void)? = nil, @ViewBuilder settings: () -> Sections) {
        self.session = session
        self.openMemory = openMemory
        self.settings = AnyView(settings())
    }

    public init(session: MacSession) {
        self.session = session
        openMemory = nil
        settings = nil
    }

    public var body: some View {
        CallView(link: session.link, call: session.call, shell: session, unpair: { session.exitDemo() }, demo: session.demo)
            // The demo, or a new call (another machine, or its tunnel opened again): another screen, as CallView keeps its call.
            .id("\(session.demo?.tried == true)|\(ObjectIdentifier(session.call).hashValue)")
            .safeAreaInset(edge: .top) {
                if SeveralMachines.on { MacMachineMenu(session: session).padding(.top, 4) }
            }
            .environment(\.macSettings, settings)
            // This Mac's page, for a call on this Mac only: another machine's Memory is on that machine
            .environment(\.openMemory, session.remote == nil && !session.isDemo ? openMemory : nil)
            .preferredColorScheme(Theme.stored(theme).scheme)
            .tint(Brand.accent)
            .font(.brand(.body))
            .foregroundStyle(Brand.text)
    }
}

extension EnvironmentValues {
    @Entry var macSettings: AnyView? = nil
}

/// What the setup guide opens itself: before Pointe runs on this Mac there is no call screen to host Settings and About,
/// and the guide's own words send people to Settings, Model keys. Every other command waits for the call screen.
public enum MacSetupSheet: String, Identifiable, Sendable {
    case settings, about

    public var id: String { rawValue }

    public init?(_ command: MacSession.Command) {
        switch command {
        case .settings: self = .settings
        case .about: self = .about
        default: return nil
        }
    }
}

/// The setup guide's Settings (Appearance and this Mac's own sections, its keys among them) and About.
public struct MacSetupSheetView: View {
    let sheet: MacSetupSheet
    let version: String?
    let sections: AnyView
    @AppStorage(Theme.key) private var theme = Theme.fallback.rawValue
    @Environment(\.dismiss) private var dismiss

    public init<Sections: View>(sheet: MacSetupSheet, version: String?, @ViewBuilder sections: () -> Sections) {
        self.sheet = sheet
        self.version = version
        self.sections = AnyView(sections())
    }

    public var body: some View {
        Group {
            switch sheet {
            case .about: AboutSheet(mac: version)
            case .settings:
                NavigationStack {
                    BrandForm {
                        Section {
                            Picker(selection: $theme) {
                                ForEach(Theme.allCases) { Text($0.label).tag($0.rawValue) }
                            } label: { Label(Theme.setting, systemImage: "circle.lefthalf.filled") }
                                .pickerStyle(.menu)
                                .accessibilityIdentifier("appearanceSetting")
                        }
                        sections
                    }
                    .sheetTitle("Settings")
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
                }
            }
        }
        .preferredColorScheme(Theme.stored(theme).scheme)
        .font(.brand(.body))
        .foregroundStyle(Brand.text)
        .sheetSurface()
    }
}

/// The brand's colours and type, for what the Mac app draws itself (the bubble, the setup panel, its own settings).
public enum PointeLook {
    public static var bg: Color { Brand.bg }
    /// The brand's mark, as the call screen's header draws it.
    public static var mark: Image { Image("ChorusMark", bundle: .module) }
    public static var card: Color { Brand.card }
    public static var raised: Color { Brand.raised }
    public static var group: Color { Brand.group }
    public static var text: Color { Brand.text }
    public static var muted: Color { Brand.muted }
    public static var dim: Color { Brand.dim }
    public static var line: Color { Brand.line }
    public static var lineStrong: Color { Brand.lineStrong }
    public static var orange: Color { Brand.orange }
    public static var onOrange: Color { Brand.onOrange }
    public static var accent: Color { Brand.accent }
    public static var successText: Color { Brand.successText }
    public static var primary: Color { Brand.primary }
    public static var onPrimary: Color { Brand.onPrimary }
    public static func font(_ style: Font.TextStyle = .body, _ weight: Font.Weight = .regular) -> Font { .brand(style, weight) }
    public static func display(_ size: CGFloat) -> Font { .display(size) }
    /// The Chorus mark, for the Mac target's own screens (the setup guide), as the call screen's header draws it.
    public static func mark(_ size: CGFloat) -> some View {
        Image("ChorusMark", bundle: .module).resizable().frame(width: size, height: size).accessibilityHidden(true)
    }
    /// The key Appearance is stored under ("system", "light", "dark"), so the app's own windows follow it.
    public static let themeKey = Theme.key
}
#endif
