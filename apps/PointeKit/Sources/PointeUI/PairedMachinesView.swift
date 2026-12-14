#if os(iOS)
import SwiftUI

/// How each machine on this phone answers: checked every 15 seconds while the app is in front, each in parallel. A
/// machine's answer also names it (its id and name are kept) and brings its alerts in (AlertCenter).
@MainActor @Observable
final class MachinesWatch {
    static let every: Duration = .seconds(15)
    private(set) var reach: [String: MachineReach] = [:]
    /// Checks begun and ended, and the last one's results kept and cut (a list closed under it). Read by UI tests from the
    /// machine bar in Debug builds: a full UI run once saw "Checking…" a minute in and could not tell why.
    private(set) var trace = (begun: 0, ended: 0, kept: 0, cut: 0)
    private var downSince: [String: Date] = [:]

    func state(_ p: Pairing) -> MachineReach { reach[p.storeKey] ?? .unknown }

    /// The first other route that answers its status, pinned as always; none after a refusal (the caller checks). With
    /// none, why its Tailscale route did not answer, if it has one: off the Mac's Wi-Fi that is the cause to show.
    static func answering(_ p: Pairing) async -> (route: Pairing.Route?, tailscale: ConnectionProblem?) {
        var tailscale: ConnectionProblem?
        for route in RouteOrder.alternatives(p, ssh: false) {
            let link = DaemonLink(p.using(route))
            do {
                _ = try await API.standalone(link).status()
                return (route, nil)
            } catch {
                guard tailscale == nil, PhoneRoute(host: route.host) == .tailscale else { continue }
                tailscale = if case API.Failure.status(let code, _) = error { link.problem(status: code) }
                    else { link.problem(error, pinRefused: false) }
            }
        }
        return (nil, tailscale)
    }

    func run(_ flow: PairingFlow) async {
        while !Task.isCancelled {
            await check(flow)
            try? await Task.sleep(for: Self.every)
        }
    }

    func check(_ flow: PairingFlow) async {
        trace.begun += 1
        defer { trace.ended += 1 }
        let current = flow.pairing?.storeKey
        // Another route is tried inside the machine's own task: in the result loop it held every other row back.
        await withTaskGroup(of: (Pairing, Result<API.Status, Error>, (route: Pairing.Route?, tailscale: ConnectionProblem?)).self) { group in
            for p in flow.pairings {
                group.addTask {
                    do { return (p, .success(try await API.standalone(DaemonLink(p)).status()), (nil, nil)) }
                    catch {
                        if case API.Failure.status = error { return (p, .failure(error), (nil, nil)) }  // it answered, and refused
                        if case API.Failure.waiting = error { return (p, .failure(error), (nil, nil)) }  // it answered: waits for Allow
                        return (p, .failure(error), await Self.answering(p))
                    }
                }
            }
            for await (p, result, other) in group {
                switch result {
                case .success(let status):
                    downSince[p.storeKey] = nil
                    let here = status.machines?.first(where: \.isHere)
                    reach[p.storeKey] = .answering(sessions: status.sessions.count, need: here?.need ?? 0)
                    trace.kept += 1
                    flow.learned(p, id: here?.machine_id, name: here?.name, os: here?.os)
                    let routes = (status.routes ?? []) + (status.doors ?? [])  // a relay's last: tried after the direct ones
                    if !routes.isEmpty { flow.learned(p, routes: routes) }
                    if p.storeKey != current {  // the current machine's alerts come from the call's own poll
                        await AlertCenter.shared.sync(status.attention, api: nil, machines: MachineView(status), from: p)
                    }
                case .failure(let error):
                    if Task.isCancelled { trace.cut += 1; continue }  // the list closed: a check cut short says nothing about the machine
                    if let route = other.route, flow.reroute(p, to: route) {  // another of its routes answers: use it from now on
                        downSince[p.storeKey] = nil
                        reach[p.storeKey] = .unknown
                        continue
                    }
                    let link = DaemonLink(p)
                    let problem: ConnectionProblem? = if case API.Failure.status(let code, _) = error { link.problem(status: code) }
                        else if case API.Failure.waiting(let words) = error { ConnectionProblem(cause: .waitingForAllow(words), host: p.host, port: p.port) }
                        else { link.problem(error, pinRefused: false) }
                    let since = downSince[p.storeKey] ?? Date()
                    downSince[p.storeKey] = since
                    let first = problem ?? ConnectionProblem(cause: .other("no answer"), host: p.host, port: p.port)
                    reach[p.storeKey] = .down(ConnectionProblem.choose(first, tailscale: other.tailscale).on(HubKind(os: p.os)), since: since)
                    trace.kept += 1
                }
            }
        }
    }
}

/// Over the call: the machine it goes to, and a tap opens the list.
struct MachineBar: View {
    let flow: PairingFlow
    let watch: MachinesWatch
    let open: () -> Void

    var body: some View {
        if let p = flow.pairing {
            Button(action: open) {
                HStack(spacing: 6) {
                    Circle().fill(watch.state(p).answers ? Brand.accent : Brand.muted).frame(width: 7, height: 7)
                    Text(p.label).font(.brand(.subheadline).weight(.semibold))
                    if flow.pairings.count > 1 { Text("· \(flow.pairings.count) machines").font(.brand(.footnote)).foregroundStyle(Brand.muted) }
                    Image(systemName: "chevron.down").font(.caption2)
                }
                .padding(.horizontal, 12).padding(.vertical, 6)
                .background(.thinMaterial, in: Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("machineBar")
            .accessibilityLabel("\(p.label), \(MachineCopy.state(watch.state(p))). Machines")
            #if DEBUG  // what a UI test that waits on a machine's state says when the wait runs out (MachinesUITests)
            .accessibilityValue("checks \(watch.trace.begun) begun, \(watch.trace.ended) ended; \(watch.trace.kept) kept, \(watch.trace.cut) cut")
            #endif
        }
    }
}

/// The machines on this phone: which way each is reached and whether it answers. A tap moves calls there (and the call
/// with it, when one is up); Remove takes one off this phone; Pair a machine opens the scanner.
struct PairedMachinesSheet: View {
    let flow: PairingFlow
    let watch: MachinesWatch
    /// Pair a machine: the scanner opens once this sheet has gone (opened as it closed, it never showed).
    let pairAfter: () -> Void
    let switchTo: (Pairing) -> Void
    @State private var removing: Pairing?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section {
                    ForEach(flow.pairings, id: \.storeKey) { p in
                        Button {
                            if p.storeKey != flow.pairing?.storeKey { switchTo(p) }
                            dismiss()
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(p.label).font(.brand(.body).weight(.semibold))
                                    Text(MachineCopy.line(p, watch.state(p))).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                                        .accessibilityIdentifier("machineState-\(p.label)")
                                }
                                Spacer()
                                if p.storeKey == flow.pairing?.storeKey {
                                    Image(systemName: "checkmark").foregroundStyle(Brand.accent).accessibilityLabel(MachineCopy.current)
                                }
                            }
                        }
                        .accessibilityIdentifier("machineRow-\(p.label)")
                        .swipeActions { Button(MachineCopy.remove, role: .destructive) { removing = p } }
                    }
                } footer: {
                    Text(MachineCopy.footer)
                }
                Section {
                    Button(MachineCopy.add, systemImage: "plus") { pairAfter(); dismiss() }
                        .accessibilityIdentifier("addMachine")
                }
            }
            .navigationTitle(MachineCopy.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
            .task { await watch.check(flow) }
            .confirmationDialog("Remove \(removing?.label ?? "")?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
                                titleVisibility: .visible) {
                Button(MachineCopy.remove, role: .destructive) {
                    let gone = removing
                    removing = nil
                    Task {
                        if let gone { await flow.remove(gone) }
                        // The last machine went: the call screen goes with it, so its call ends, as Unpair's does.
                        if flow.pairing == nil { PhoneTalk.shared.unpaired() }
                    }
                }
                .accessibilityIdentifier("confirmRemovePairedMachine")  // the row's swipe action is "Remove" too
            } message: {
                Text("This phone stops talking to it until you scan its code again.")
            }
        }
    }
}
#endif
