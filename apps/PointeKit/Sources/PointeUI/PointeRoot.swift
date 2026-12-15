import CoreText
import PointeKit
import SwiftUI
#if os(iOS)
import LocalAuthentication
import UIKit
#endif

/// What an app does once, before its first screen (the iPhone app's `init`): the pairing a UI test asked to forget,
/// this device's name for the Mac's list, the alerts, the brand's fonts.
@MainActor
public enum PointeBoot {
    public static func start() {
        #if os(iOS)
        #if DEBUG  // UI tests start unpaired; a Release build takes no pairing change from its launch environment
        if ProcessInfo.processInfo.environment["POINTE_FORGET"] == "1" { PairingStore.forget() }
        #endif
        API.deviceHeader = API.header(for: UIDevice.current.name)
        #endif
        Brand.registerFonts()
        AlertCenter.shared.start()  // before an action that launched the app is handed over
        #if os(iOS)
        PhoneTalk.shared.start()  // before a press from the Lock Screen that launched the app is handed over
        #endif
        Brand.install()
    }

    /// Where the fonts and the logo are.
    nonisolated public static let bundle = Bundle.module

    #if os(iOS)
    /// Background App Refresh: the task's name, and what it does (Alerts.swift).
    public static let refreshTask = AlertCenter.refreshTask
    public static func refresh() async {
        await PhoneTalk.shared.refreshWidget()  // the widget's look at the Mac, when Talk from outside the app is on
        await AlertCenter.shared.refresh()
    }
    #endif
}

#if os(iOS)
/// The iPhone app: the call once a computer is paired. Before that, the choice between a computer and an agent, or the
/// agents this iPhone connected itself.
public struct PointeRoot: View {
    @State private var flow: PairingFlow
    @State private var tried: Demo?  // "Try a demo" on the pairing screen; nothing is paired or saved
    @State private var helping: ConnectionProblem?  // "How to fix" open on a pairing problem
    @State private var machineLine: String?  // a machine invite that opened the app: Add a machine opens on it
    @State private var agentLine: String?  // an agent's line that opened the app: Connect an agent opens on it
    @State private var showAgents = false  // the agents over the call, for that line
    @State private var watch = MachinesWatch()  // how each machine on this phone answers (several machines)
    @State private var showPaired = false
    @State private var pairing = false  // "Connect a computer" on a phone with none: the pairing screen
    @State private var pairAfterList = false
    @AppStorage(SeveralMachines.key) private var severalSetting = SeveralMachines.byDefault
    private var several: Bool { _ = severalSetting; return SeveralMachines.on }  // reading the setting redraws on a change
    @AppStorage(Theme.key) private var theme = Theme.fallback.rawValue  // Settings' Appearance: System, Light or Dark

    public init() {
        _flow = State(initialValue: PairingFlow(keeper: KeychainPairing(), ownerCheck: Self.ownerCheck,
                                                redeem: Self.redeem, answers: Self.answers, live: { PhoneTalk.shared.live },
                                                left: { p, last in await AlertCenter.shared.machineLeft(p, last: last) }))
    }

    public var body: some View {
        Group {
            if let demo = Demo.fromLaunch() {
                CallView(pairing: Demo.pairing, unpair: {}, demo: demo, incoming: $machineLine)
            } else if let tried {
                CallView(pairing: Demo.pairing, unpair: { self.tried = nil }, demo: tried)
            } else if let pairing = flow.pairing {
                // The call is PhoneTalk's, so a press from the Lock Screen can dial it with no screen up.
                CallView(link: DaemonLink(pairing), call: PhoneTalk.shared.call(for: pairing), shell: PhoneTalk.shared,
                         unpair: unpair, pairAgain: { flow.pairAgain() }, incoming: $machineLine)
                    .id(pairing.connection)  // a new pairing is a new call: the old one pins the old certificate
                    .safeAreaInset(edge: .top) {
                        // With one machine the call screen is as it was (its layout is tested at the largest type);
                        // a second one comes from Settings, Add a machine.
                        if several && flow.pairings.count > 1 { MachineBar(flow: flow, watch: watch) { showPaired = true }.padding(.top, 4) }
                    }
                    .sheet(isPresented: $showPaired, onDismiss: { if pairAfterList { pairAfterList = false; flow.pairAgain() } }) {
                        PairedMachinesSheet(flow: flow, watch: watch, pairAfter: { pairAfterList = true }) { p in
                            flow.select(p)  // the call screen follows, and a call that is up goes along (PhoneTalk.call(for:))
                        }
                    }
                    .task(id: several) {
                        PhoneTalk.shared.handoff = { target in moveCall(to: target) }
                        PhoneTalk.shared.learnedOS = { p, os in flow.learned(p, id: nil, name: nil, os: os) }
                        if several { await watch.run(flow) }
                    }
            } else if pairing {
                NavigationStack {
                    PairView(flow: flow, tryDemo: { tried = Demo.tryIt }, help: { helping = $0 })
                        .toolbar {
                            ToolbarItem(placement: .cancellationAction) {
                                Button { pairing = false } label: { Image(systemName: "chevron.left") }
                                    .accessibilityLabel("Back").accessibilityIdentifier("pairBack")
                            }
                        }
                }
                .onDisappear { pairing = tried != nil }  // paired: the next time there is no computer starts at the choice
            } else {
                // Only here: a phone with a computer reads no agent until its owner opens Agents on this iPhone.
                AgentsHome(book: .shared, computer: { pairing = true }, tryDemo: { tried = Demo.tryIt }, line: $agentLine)
            }
        }
        .overlay(alignment: .top) {
            if let problem = flow.problem, flow.pairing != nil, tried == nil {
                // Over a call that still works: the new code failed, and the pairing it would have replaced stays.
                ProblemCard(problem: problem, kept: flow.kept, close: { flow.dismissProblem() }) { act($0, problem) }
                    .padding(.horizontal, 16).padding(.top, 8)
            } else if let note = flow.note {
                PairingBanner(note: note) { flow.note = nil }
            }
        }
        .task(id: flow.note) {  // only a pairing that went through goes by itself (PairingFlow.dismissAfter)
            guard let note = flow.note, let after = PairingFlow.dismissAfter(note) else { return }
            try? await Task.sleep(for: after)
            if flow.note == note { flow.note = nil }
        }
        .sheet(isPresented: Binding(get: { helping != nil }, set: { if !$0 { helping = nil } })) {
            if let helping { ConnectionHelpSheet(problem: helping) { self.helping = nil } }
        }
        .preferredColorScheme(Theme.stored(theme).scheme)
        .tint(Brand.accent)
        .font(.brand(.body))
        .foregroundStyle(Brand.text)
        // A pointe:// link from another app, a web page or the Camera pairs nothing: any of them can open one
        // (SECURITY.md, "The iPhone app"). It only says to scan the code inside Pointe. A machine invite
        // (pointe://machine?…) changes no pairing: on a paired phone it opens Add a machine with the line in it, and
        // nothing is sent until the owner chooses Add and passes Face ID (AddMachineModel).
        .onOpenURL { url in
            if OpenLink.matches(url) { return }  // a sink's message (pointe/sinks.py): opening the app was the whole ask
            // pointe://agent/openclaw?… fills the form and says it came from outside; the person enters the token and
            // taps Connect before anything is kept or sent.
            if let line = AgentLines.link(url) {
                if flow.pairing == nil { (tried, pairing) = (nil, false) } else { showAgents = true }
                agentLine = line
                return
            }
            // pointe://talk/<agent> only asks ("Talk to mika?"): any app or page can open a link, and entering changes
            // who hears the next words. On a phone with no Mac it does nothing.
            if let agent = DirectLink.agent(url) {
                if flow.pairing != nil || Demo.fromLaunch() != nil || tried != nil { DirectOpener.shared.want(agent, .link) }
            } else if let invite = Self.machineInvite(url, paired: flow.pairing != nil || Demo.fromLaunch() != nil) { machineLine = invite }
            else { flow.opened(url) }
        }
        .sheet(isPresented: Binding(get: { flow.fromOutside || flow.scanning },
                                    set: { if !$0 { flow.fromOutside = false; flow.scanning = false } })) {
            if flow.fromOutside {
                ScanInsideSheet(scan: { tried = nil; pairing = flow.pairing == nil; flow.scanInside() }, close: { flow.fromOutside = false })
            } else {
                NavigationStack {
                    PairView(flow: flow, tryDemo: nil)
                        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { flow.scanning = false } } }
                }
            }
        }
        .sheet(isPresented: $showAgents) {
            AgentsHome(book: .shared, close: { showAgents = false }, line: $agentLine).presentationDetents([.large]).sheetSurface()
        }
        .onChange(of: AgentReplyOpener.shared.elsewhere, initial: true) { _, wish in
            guard let wish else { return }
            AgentReplyOpener.shared.elsewhere = nil
            // A machine no longer on this phone opens nothing: its agent of that name is not this one's.
            guard let p = PairedMachines.entry(wish.machine, in: flow.pairings) else { return }
            if p.storeKey != flow.pairing?.storeKey { flow.select(p) }  // a call that is up goes along
            DirectOpener.shared.want(wish.agent, .notification)
        }
        .task {  // UI tests in a Debug build: a link given at launch replaces any earlier pairing, with no confirm
            #if DEBUG
            if let link = ProcessInfo.processInfo.environment["POINTE_PAIR"], let p = Pairing(link: link), p != flow.pairing {
                flow.adopt(p)
            }
            // Several machines: more lines, space-separated, added after it; calls stay on the first.
            if SeveralMachines.on, let first = flow.pairing, let more = ProcessInfo.processInfo.environment["POINTE_PAIR_MORE"] {
                for line in more.split(separator: " ") { if let p = Pairing(link: String(line)) { flow.adopt(p) } }
                flow.select(first)
            }
            #endif
        }
    }

    /// "Call kite": once the voice has said its line, the call moves to that machine (by its id, else its name).
    private func moveCall(to target: String) {
        guard let p = flow.pairings.first(where: { $0.id == target }) ?? flow.pairings.first(where: { $0.label == target }),
              let from = flow.pairing?.storeKey, p.storeKey != from else { return }
        Task {
            try? await Task.sleep(for: .seconds(2))  // the line "Moving you to kite." plays out first
            // Hung up, or moved by hand, while the line played: a call that ended is not dialled again.
            guard PhoneTalk.shared.live, flow.pairing?.storeKey == from else { return }
            flow.select(p)  // the call goes along (PhoneTalk.call(for:))
        }
    }

    /// Settings → Unpair this phone: the call ends only once the owner passed Face ID. The last machine gone, nothing
    /// outside the app names it any more.
    private func unpair() {
        Task {
            await flow.unpair { _ = await PhoneTalk.shared.cancel() }
            if flow.pairing == nil { PhoneTalk.shared.unpaired() }
        }
    }

    /// The line of a machine invite that opened the app, on a phone that has a Mac to add it to; nil for any other link.
    static func machineInvite(_ url: URL, paired: Bool) -> String? {
        guard paired, let invite = MachineLine(url.absoluteString) else { return nil }
        return invite.line
    }

    private func act(_ action: ConnectionProblem.Action, _ problem: ConnectionProblem) {
        switch action {
        case .tryAgain: flow.retryTapped()
        case .pairAgain: flow.pairAgain()
        case .howToFix: helping = problem
        }
    }

    /// Face ID or the passcode, as for Approve: replacing the Mac this phone talks to.
    private static func ownerCheck(_ reason: String) async throws -> Bool {
        try await LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)
    }

    private static func redeem(_ invite: PairingInvite) async throws -> (Pairing, String) {
        let (device, id) = await MainActor.run { (UIDevice.current.name, UIDevice.current.identifierForVendor?.uuidString ?? "") }
        return try await invite.redeem(device: device, id: id)
    }

    /// The new Mac answers its status with the new key, over a connection pinned to its certificate: nil, or why not.
    private static func answers(_ pairing: Pairing) async -> ConnectionProblem? {
        let link = DaemonLink(pairing)
        let session = link.session(onOpen: { _ in })
        defer { session.finishTasksAndInvalidate() }
        do {
            let (_, response) = try await session.data(for: link.request("voice/status"))
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            if code == 200 { return nil }
            return link.problem(status: code) ?? ConnectionProblem(cause: .other("HTTP \(code)"), host: pairing.host, port: pairing.port)
        } catch {
            return link.problem(error, pinRefused: (session.delegate as? PinnedDelegate)?.refused ?? false)
        }
    }
}

#endif

struct PairingNote: Equatable {
    enum State { case working, done, failed }
    let text: String
    let state: State
}

/// What became of a pairing code, over whatever the app shows.
struct PairingBanner: View {
    let note: PairingNote
    let dismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            switch note.state {
            case .working: ProgressView()
            case .done: Image(systemName: "checkmark.circle.fill").foregroundStyle(Brand.successText)
            case .failed: Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Brand.accent)
            }
            Text(note.text).font(.brand(.callout, .semibold)).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("pairing-note")
            Spacer(minLength: 0)
        }
        .padding(14)
        .background(Brand.card, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(note.state == .failed ? Brand.orangeLine : Brand.lineStrong))
        .padding(.horizontal, 16).padding(.top, 8)
        .onTapGesture(perform: dismiss)
        .accessibilityAddTraits(.updatesFrequently)
    }
}
