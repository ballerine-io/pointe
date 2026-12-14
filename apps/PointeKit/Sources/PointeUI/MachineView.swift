import SwiftUI

// MARK: machines (docs/multi-machine.md)

/// Which machine each session runs on, as the page shows it. With one machine every answer here is "as before". The
/// machine filter is a view only: it sends nothing and changes no mode. Pure, so it is unit tested.
struct MachineView: Equatable {
    let here: String                // this Mac's name; empty from a Mac without machines
    let names: [String]             // this Mac first, then the paired machines, then any a session names
    let machines: [API.Machine]
    let sessions: [API.Session]
    let attention: [API.Attention]

    init(_ status: API.Status?) {
        machines = status?.machines ?? []
        sessions = status?.sessions ?? []
        attention = status?.attention ?? []
        let here = machines.first(where: \.isHere)?.name ?? ""
        self.here = here
        var names: [String] = []
        for n in [here] + machines.filter { !$0.isHere }.map(\.name) + sessions.map({ Self.of($0, here: here) })
        where !n.isEmpty && !names.contains(n) { names.append(n) }
        self.names = names
    }

    private static func of(_ s: API.Session, here: String) -> String { (s.machine ?? "").isEmpty ? here : s.machine! }
    func of(_ s: API.Session) -> String { Self.of(s, here: here) }
    func info(_ name: String) -> API.Machine? { machines.first { $0.name == name } }
    func isOffline(_ name: String) -> Bool { info(name)?.isOffline == true }

    /// Groups, chips and filter only once there is a second machine.
    var multi: Bool { names.count > 1 }
    /// More than one machine has sessions: each session says where it runs.
    var mixed: Bool { Set(sessions.map(of)).count > 1 }
    /// A filter on a machine that is gone (revoked) falls back to All, and so does Mine once every session is mine.
    func valid(_ filter: String?) -> String? {
        if filter == Self.mineFilter { return hasOwners ? filter : nil }
        return multi && filter.map(names.contains) == true ? filter : nil
    }
    /// The filter as a machine's name: nil for All and for Mine, which is not a machine.
    func machine(_ filter: String?) -> String? { valid(filter).flatMap { $0 == Self.mineFilter ? nil : $0 } }
    /// What waits for you: the items the inbox lists (InboxModel.items) that wait for this person now, its machine up
    /// and nobody else asked first. The call screen's "· 3 need you", the menu bar's, the widget's and the inbox's count.
    func needingYou(_ filter: String? = nil) -> Int {
        InboxModel.items(shown(filter), self).filter(\.waitsForYou).count
    }
    func shown(_ filter: String?) -> [API.Session] {
        guard let f = valid(filter) else { return sessions }
        return f == Self.mineFilter ? sessions.filter(\.isMine) : sessions.filter { of($0) == f }
    }
    func onMachine(_ name: String) -> [API.Session] { sessions.filter { of($0) == name } }
    /// The machines to show under a filter, each with its sessions: one machine, or every machine (Mine keeps only the
    /// sessions that are this person's).
    func groups(_ filter: String?) -> [(machine: String, sessions: [API.Session])] {
        let mine = valid(filter) == Self.mineFilter
        return (machine(filter).map { [$0] } ?? names).map { name in
            (name, onMachine(name).filter { !mine || $0.isMine })
        }.filter { !mine || !$0.1.isEmpty }
    }

    /// "shop · devbox" where the machine needs saying; a name suffixed with its machine ("shop devbox", the second shop
    /// to join) drops the suffix here.
    /// On somebody else's machine it reads "shop on avi-box", as the voice says it.
    func label(_ s: API.Session) -> String {
        let m = of(s), remote = m != here
        guard mixed || remote, !m.isEmpty else { return s.name }
        let theirs = remote && (ownerTag(machine: m) != nil || !s.isMine)
        var base = s.name
        for suffix in [" on " + m, " " + m] where remote && base.hasSuffix(suffix) {
            base = String(base.dropLast(suffix.count))
            break
        }
        return theirs ? "\(base) on \(m)" : "\(base) · \(m)"
    }

    /// "devbox · Linux · 23 ms", "laptop · macOS · offline since 14:02", "studio · this Mac", "avi-box · Avi's · Linux ·
    /// 23 ms · watch only".
    func header(_ name: String, now: Date = Date()) -> String {
        guard let m = info(name) else { return name }
        if m.isHere { return "\(name) · this Mac" }
        let state = m.isOffline ? "offline since \(MachinesCopy.since(m.since, now: now))" : m.rtt_ms.map { "\($0) ms" } ?? "online"
        return [name, ownerTag(machine: name) ?? "", m.osName, state, m.isWatchOnly ? PeopleCopy.watchOnly : ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

enum MachinesCopy {
    static let title = "Machines"

    /// "The invite was cancelled after 20 wrong codes, from …." while no new invite is out; nil otherwise.
    static func ended(_ status: API.Status?) -> String? {
        guard status?.invite == nil, let why = status?.invite_ended, let first = why.first else { return nil }
        return first.uppercased() + why.dropFirst() + "."
    }
    static let invite = "Invite a machine"
    /// Beside People: "2", or nothing with none.
    static func peopleCount(_ people: [API.Person]?) -> String { (people ?? []).isEmpty ? "" : "\((people ?? []).count)" }
    static let inviteReason = "Show a code that pairs another machine with this voice"
    static let revokeReason = "Revoke a machine"
    static let help = "Sessions on your other Macs and Linux machines join this voice through a small Pointe there. Their "
        + "transcripts, with credentials masked, come to your Mac and go to the same services as its own."
    static let codeHelp = "On the other machine, run pointe node join with this code. It works once."
    static let offlineCard = "offline: answer it in its terminal"
    static func revokeAsk(_ name: String) -> String {
        "Revoke \(name)? Its sessions leave the voice, and it needs a new code to come back."
    }

    /// "14:02" today, "Mon 14:02" before (with a 12-hour clock "2:02 PM"); "a while" when the Mac did not say.
    static func since(_ t: Double?, now: Date = Date(), twelveHour: Bool = ClockStyle.twelveHour()) -> String {
        guard let t else { return "a while" }
        let d = Date(timeIntervalSince1970: t), f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = (Calendar.current.isDate(d, inSameDayAs: now) ? "" : "EEE ") + ClockStyle.time(twelveHour)
        return f.string(from: d)
    }

    /// "9:58" left on a code; nil once it lapsed.
    static func countdown(_ seconds: Double) -> String? {
        let s = Int(seconds.rounded(.down))
        return s > 0 ? "\(s / 60):\(String(format: "%02d", s % 60))" : nil
    }

    /// The line the other machine pastes: the host, port and fingerprint this phone paired with, and the code.
    static func joinLine(_ invite: API.Invite, pairing: Pairing?) -> String {
        if let link = invite.link, !link.isEmpty { return "pointe node join '\(link)'" }
        guard let pairing else { return "pointe node join \(invite.code)" }  // the Mac app, and a daemon too old to send the line
        var c = URLComponents()
        c.scheme = "pointe"; c.host = "hub"
        c.queryItems = [.init(name: "v", value: "1"), .init(name: "host", value: pairing.host),
                        .init(name: "port", value: String(pairing.port)), .init(name: "fp", value: pairing.fingerprint),
                        .init(name: "code", value: invite.code)]
        return "pointe node join '\(c.string ?? "")'"
    }
}

/// All · studio · devbox, at the top of the Sessions sheet: which machine's sessions the sheet and the strip show. One
/// tap, nothing sent.
struct MachineFilter: View {
    let machines: MachineView
    @Binding var filter: String?

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                chip(nil, "All")
                if machines.hasOwners { chip(MachineView.mineFilter, PeopleCopy.mine) }
                ForEach(machines.names, id: \.self) { chip($0, $0) }
            }
        }
        .scrollClipDisabled()
        .sensoryFeedback(.selection, trigger: filter ?? "")
    }

    private func chip(_ name: String?, _ label: String) -> some View {
        let on = machines.valid(filter) == name
        let away = name.map(machines.isOffline) == true
        let mine = name == MachineView.mineFilter
        return Button { filter = name } label: {
            Text(label).font(.brand(.caption, on ? .semibold : .regular))
                .padding(.horizontal, 12).padding(.vertical, 7)
                .background(on ? AnyShapeStyle(Brand.tint) : AnyShapeStyle(Brand.raised), in: Capsule())
                .overlay(Capsule().stroke(on ? Brand.orangeLine : Brand.line, lineWidth: 1))
                .opacity(away ? 0.5 : 1)
                .touchTarget(height: 30)
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("machineChip.\(mine ? "mine" : name ?? "all")")
        .accessibilityLabel(name == nil ? "All machines" : mine ? "My sessions" : "\(label)\(away ? ", offline" : "")")
        .accessibilityValue(on ? "selected" : "")
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}
