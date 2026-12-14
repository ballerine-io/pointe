import SwiftUI
#if os(macOS)
import AppKit
#endif

/// `watching`: a session this person may only watch never waits for them, so it is never orange and never "approve".
private func dot(_ s: API.Session, watching: Bool = false) -> Color {
    s.isOffline ? Brand.raised2 : !watching && (s.waiting || s.needs != nil) ? Brand.orange : s.working || (watching && s.waiting) ? Brand.success : Brand.raised2
}
func sessionState(_ s: API.Session, watching: Bool = false) -> String {
    if watching, !s.isOffline { return s.working || s.waiting ? "working" : "idle" }
    return s.isOffline ? "offline" : s.waiting ? "approve" : s.needs != nil ? "needs you" : s.working ? "working" : "idle"
}

/// Waiting for you first (an approval, then a question), then working, then idle: what to look at, in order.
func byAttention(_ sessions: [API.Session]) -> [API.Session] {
    func rank(_ s: API.Session) -> Int { s.waiting ? 0 : s.needs != nil ? 1 : s.working ? 2 : 3 }
    return sessions.enumerated().sorted { (rank($0.element), $0.offset) < (rank($1.element), $1.offset) }.map(\.element)
}

/// "All" is orchestrator mode: the voice speaks for every session and none is singled out. A session chip focuses on that
/// one (session mode): everything you say goes there. Hold a chip to take it off the voice. One row: with more than one
/// machine the chips are grouped by machine, each group behind a small divider that names it; the machine filter itself
/// is in the Sessions sheet.
struct SessionChips: View {
    let sessions: [API.Session]
    var known = true  // false until the Mac has answered once: "No sessions" would be a guess
    /// Sessions Pointe is starting (a spoken "start a new session" and its yes), shown at once, first after All, before
    /// they join: at the end of a long strip they would be out of sight.
    var starting: [NewSession.Starting] = []
    let active: String?
    let mode: String?
    let focus: (String) -> Void
    let orchestrate: () -> Void
    let disconnect: (String) -> Void
    let showAll: () -> Void
    var rename: ((String, String) -> Void)? = nil
    var machines = MachineView(nil)
    var filter: Binding<String?> = .constant(nil)
    /// Opens the Sessions sheet on that machine's section.
    var showMachine: ((String) -> Void)? = nil
    /// The people invited to this machine (the status's): with them, a session of mine offers Private.
    var people: [API.Person]? = nil
    /// Private (true) or Shared with people, for a session by name.
    var share: ((String, Bool) -> Void)? = nil
    /// The sessions in focus (Focus.swift), and Add to focus or Drop from focus ("add" or "remove") on a Mac with them.
    var inFocus = Focus(entries: [], sets: false)
    var changeFocus: ((String, API.Session) -> Void)? = nil
    @State private var leaving: String?
    @State private var renaming: String?
    @State private var newName = ""

    /// All sessions: no focus chosen. Without focus sets, as before: orchestrator mode.
    private var orchestrating: Bool { inFocus.sets ? inFocus.kind == .all : mode != "session" }
    /// The chip is in focus: One session's pin, or one of Some sessions.
    private func chipOn(_ s: API.Session) -> Bool { inFocus.sets ? inFocus.kind != .all && inFocus.has(s) : !orchestrating && s.name == active }

    var body: some View {
        strip
    }

    /// The strip's groups: one per machine that has sessions to show (the filter narrows it to one), or one unnamed group.
    private var groups: [(machine: String?, sessions: [API.Session])] {
        guard machines.multi else { return [(nil, byAttention(sessions))] }
        return machines.groups(filter.wrappedValue).map { (Optional($0.machine), byAttention($0.sessions)) }.filter { !$0.1.isEmpty }
    }

    /// "devbox" before its chips: a dot (filled while online) and the name, quiet, not a button.
    private func divider(_ name: String) -> some View {
        HStack(spacing: 5) {
            Circle().fill(machines.isOffline(name) ? Color.clear : Brand.success)
                .overlay(Circle().stroke(machines.isOffline(name) ? Brand.dim : Color.clear))
                .frame(width: 5, height: 5)
            Text(name).font(.brand(.caption2, .semibold)).kerning(0.6).textCase(.uppercase).foregroundStyle(Brand.dim)
            if let owner = machines.ownerTag(machine: name) {
                Text(owner).font(.brand(.caption2)).foregroundStyle(Brand.dim)
            }
        }
        .padding(.leading, 6)
        .environment(\.layoutDirection, .leftToRight)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Sessions on \(name)\(machines.ownerTag(machine: name).map { ", \($0) machine" } ?? "")\(machines.watchOnly(machine: name) ? ", \(PeopleCopy.watchOnly)" : "")\(machines.isOffline(name) ? ", offline" : "")")
        .accessibilityIdentifier("machineDivider.\(name)")
    }

    private var strip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                Button { if !orchestrating { orchestrate() } } label: {
                    Label("All", systemImage: "square.grid.2x2")
                        .font(.brand(.subheadline, orchestrating ? .semibold : .regular))
                        .padding(.horizontal, 12).padding(.vertical, 8)
                        .background(orchestrating ? AnyShapeStyle(Brand.tint) : AnyShapeStyle(Brand.raised), in: Capsule())
                        .overlay(Capsule().stroke(orchestrating ? Brand.orangeLine : Brand.line, lineWidth: 1))
                        .touchTarget(height: 34)
                }
                .buttonStyle(.plain)
                .contextMenu {
                    Button("Sessions and mode", systemImage: "rectangle.stack", action: showAll)
                }
                .accessibilityLabel("All sessions mode\(orchestrating ? ", on" : "")")
                ForEach(starting) { row in
                    HStack(spacing: 7) {
                        Circle().stroke(Brand.dim).frame(width: 7, height: 7)  // a ring: not a session yet
                        Text(row.name).lineLimit(1).truncationMode(.middle).frame(maxWidth: 220)
                        Text(row.tag).font(.brand(.caption2, row.failed ? .semibold : .regular))
                            .foregroundStyle(row.failed ? Brand.accent : Brand.muted)
                    }
                    .font(.brand(.subheadline))
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(Brand.raised, in: Capsule())
                    .overlay(Capsule().stroke(Brand.line, style: StrokeStyle(lineWidth: 1, dash: [3, 3])))
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("\(row.name), \(row.agent), \(row.tag)")
                    .accessibilityIdentifier("startingChip.\(row.name)")
                }
                if sessions.isEmpty && starting.isEmpty && known {
                    Text("No sessions yet").font(.brand(.subheadline)).foregroundStyle(Brand.muted)  // how to join is the line under it: said once
                }
                ForEach(groups, id: \.machine) { group in
                  if let name = group.machine { divider(name) }
                  ForEach(group.sessions) { s in
                    let on = chipOn(s)
                    let machine = machines.of(s)
                    let watching = machines.watchOnly(s)  // nothing may be sent there: it is not a session to focus on
                    let calm = watching || machines.waitsFor(s) != nil  // its prompt is somebody else's to answer now
                    Button { if !(on && inFocus.kind != .some) && !watching { focus(s.name) } } label: {
                        HStack(spacing: 7) {
                            Circle().fill(dot(s, watching: calm)).frame(width: 7, height: 7)
                            Text(machines.short(s)).lineLimit(1).truncationMode(.middle).frame(maxWidth: 220)  // a branch-long name keeps both ends, and the next chip stays in reach
                            HarnessMark(harness: s.harness, tone: TonesCopy.label(s))
                            if s.isPrivate { Image(systemName: "lock.fill").font(.brand(.caption2)).foregroundStyle(Brand.muted).accessibilityHidden(true) }
                            if let owner = machines.ownerTag(s) { Text(owner).font(.brand(.caption2)).foregroundStyle(Brand.muted) }
                            if s.isOffline {
                                Text("offline").font(.brand(.caption2)).foregroundStyle(Brand.muted)
                            } else if let by = machines.usedBy(s) {
                                Text(by).font(.brand(.caption2)).foregroundStyle(Brand.muted)
                            } else if watching {
                                Text(PeopleCopy.watchOnly).font(.brand(.caption2)).foregroundStyle(Brand.muted)
                            } else if let waits = machines.waitsFor(s) {
                                Text(PeopleCopy.askedFirst(waits.name, left: nil)).font(.brand(.caption2)).foregroundStyle(Brand.muted)
                            } else if s.waiting || s.needs != nil {
                                Text(s.waiting ? "approve" : "needs you").font(.brand(.caption2, .semibold)).foregroundStyle(Brand.accent)
                            }
                        }
                        .opacity(s.isOffline ? 0.45 : 1)
                        .font(.brand(.subheadline, on ? .semibold : .regular))
                        .padding(.horizontal, 12).padding(.vertical, 8)
                        .background(on ? AnyShapeStyle(Brand.tint) : AnyShapeStyle(Brand.raised), in: Capsule())
                        .overlay(Capsule().stroke(on ? Brand.orangeLine : Brand.line, lineWidth: 1))
                        .touchTarget(height: 34)
                    }
                    .buttonStyle(.plain)
                    .hoverLift()
                    .contextMenu {
                        if !(on && inFocus.kind != .some) && !watching { Button("Focus on this session", systemImage: "scope") { focus(s.name) } }
                        if !watching, let item = inFocus.menuItem(s), let changeFocus {
                            Button(item, systemImage: item == FocusCopy.add ? "plus.circle" : "minus.circle") {
                                changeFocus(item == FocusCopy.add ? "add" : "remove", s)
                            }
                        }
                        if let makePrivate = machines.privacyOffer(s, people: people), let share {
                            Button(makePrivate ? PeopleCopy.makePrivate : PeopleCopy.makeShared,
                                   systemImage: makePrivate ? "lock" : "person.2") { share(s.name, makePrivate) }
                        }
                        if rename != nil {
                            Button("Rename", systemImage: "pencil") { newName = s.name; renaming = s.name }
                        }
                        if machines.multi, let showMachine {
                            Button("Sessions on \(machine)", systemImage: "desktopcomputer") { showMachine(machine) }
                        }
                        Button("Disconnect from the voice", systemImage: "xmark.circle", role: .destructive) { leaving = s.name }
                    }
                    .accessibilityLabel("\(s.name)\(machines.mixed ? ", on \(machine)" : "")\(machines.spoken(s)), \(sessionState(s, watching: calm))\(on ? ", \(inFocus.kind == .some ? FocusCopy.inFocus : "focused")" : "")")
                    .accessibilityHint((on && inFocus.kind != .some) || watching ? "" : "Focus on this session")
                  }
                }
            }
            .sensoryFeedback(.selection, trigger: (mode ?? "") + (active ?? ""))
            .padding(.vertical, 5)  // the chips' 44-point touch inside the scroll view's bounds: a touch outside them is lost
        }
        .padding(.vertical, -5)  // and the strip laid out at what the chips draw, as before
        .scrollClipDisabled()
        .edgeFade()
        .confirmDisconnect($leaving, disconnect)
        .renameAlert($renaming, $newName) { rename?($0, $1) }
    }
}

/// Every session, with the routing mode. Swipe one away to disconnect it: it keeps running in its terminal.
struct SessionsSheet: View {
    let status: API.Status?
    let switchTo: (String) -> Void
    let disconnect: (String) -> Void
    let setMode: (String) -> Void
    /// The machine to open on (a chip's "Sessions on devbox"): its section comes first.
    var section: String? = nil
    /// All · studio · devbox: which machine's sessions show, here and in the strip behind. A view only: nothing is sent.
    var filter: Binding<String?> = .constant(nil)
    /// Starting a new session from here; nil hides the button.
    var starter: NewSessionActions? = nil
    /// Adding sessions already open, or reopening one from this week; nil hides the button.
    var adder: AddSessionsActions? = nil
    /// The Mac's wide window: this list is the window's left column (the page's), always there, not a sheet.
    var docked: Docked? = nil
    /// Private (true) or Shared with people, for a session by name; nil hides the item.
    var share: ((String, Bool) -> Void)? = nil
    /// Takes a machine this voice was invited to off the voice (after the confirm here): nil when it went, else why not.
    var removeMachine: ((String) async -> String?)? = nil
    /// The Sessions manager (SessionsManager.swift): as a sheet, each row with its fields and menu, select several, and
    /// the sessions that left. Nil: the sheet as before.
    var manager: ManagerActions? = nil
    /// Opened by Some sessions with nothing chosen: in select mode.
    var selectAtOpen = false
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var leaving: String?
    @State private var showNewSession = false
    @State private var showAddSessions = false
    @State private var renaming: String?
    @State private var newName = ""
    @State private var removing: String?
    @State private var removeProblem: String?
    @State private var selecting: Bool?
    @State private var selected: [String] = []  // names, in the order they were ticked
    @State private var departed: [API.Departed]?
    @State private var managerProblem: String?
    @State private var forgetting: API.Departed?
    @State private var leavingMany: [String]?
    @State private var chatting: [String]?  // Side chat…: the two whose topic is asked
    @State private var chatStarted = false
    @State private var sideChats = false  // the Mac answers /voice/side-chat: Side chat… is offered

    struct Docked {
        let settings: () -> Void
        let rename: (String, String) -> Void
        /// Manage: the manager over the window; `true` opens it in select mode.
        var manage: ((Bool) -> Void)? = nil
    }

    private var machines: MachineView { MachineView(status) }
    private var focusNow: Focus { Focus(status) }
    /// The manager's rows and actions: as a sheet with actions, from a Mac with focus sets (an older one gets the sheet as
    /// before), never the docked column, which stays compact.
    private var managing: Bool { manager != nil && docked == nil && focusNow.sets }
    private var isSelecting: Bool { selecting ?? (selectAtOpen && managing) }

    /// The mode control's value: orchestrator, session, or some.
    private var modeValue: String {
        guard focusNow.sets else { return status?.mode ?? "orchestrator" }
        return switch focusNow.kind { case .all: "orchestrator"; case .one: "session"; case .some: "some" }
    }

    /// Some sessions with none chosen opens select mode (here, or the manager from the docked column); the others are
    /// the Mac's own modes, as before.
    private func pickMode(_ value: String) {
        guard value == "some" else { return setMode(value) }
        guard focusNow.kind != .some else { return }
        if managing {
            selected = focusNow.names
            selecting = true
        } else {
            docked?.manage?(true)
        }
    }

    /// Short in the Mac window's 288-point column: the whole words of three segments ran past both of its edges.
    private var modeSegments: [(value: String, label: String, spoken: String)] { FocusCopy.segments(focusNow, compact: docked != nil) }

    private func foot<Style: LabelStyle>(_ docked: Docked, _ style: Style) -> some View {
        HStack(spacing: 8) {
            if starter != nil {
                Button { showNewSession = true } label: { Label(NewSessionCopy.title, systemImage: "plus") }
                    .buttonStyle(.brandQuiet).controlSize(.small).help(NewSessionCopy.title).accessibilityIdentifier("newSession")
            }
            if adder != nil {
                Button { showAddSessions = true } label: { Label(AddSessionsCopy.title, systemImage: "rectangle.stack.badge.plus") }
                    .buttonStyle(.brandQuiet).controlSize(.small).help(AddSessionsCopy.title).accessibilityIdentifier("addSessions")
            }
            Spacer(minLength: 0)
            Button(action: docked.settings) { Label("Settings", systemImage: "gearshape") }
                .buttonStyle(.brandQuiet).controlSize(.small).help("Settings").accessibilityIdentifier("sideSettings")
        }
        .labelStyle(style)
        .lineLimit(1)
        .fixedSize(horizontal: false, vertical: true)
    }

    var body: some View {
        if let docked {
            VStack(spacing: 0) {
                if let manage = docked.manage, focusNow.sets {
                    HStack {
                        Text(SessionsCopy.title).brandKicker().accessibilityAddTraits(.isHeader)
                        Spacer()
                        Button(SessionsManagerCopy.manage) { manage(false) }
                            .buttonStyle(.brandQuiet).controlSize(.small).fixedSize()
                            .help(SessionsManagerCopy.manage).accessibilityIdentifier("manageSessions")
                    }
                    .padding(.horizontal, 12).padding(.top, 10)
                }
                list.accessibilityElement(children: .contain).accessibilityIdentifier("sessionsColumn")
                // The page's foot of the column: New session, Add sessions and Settings, with their words while the
                // column has room for them on one line, else as their symbols (named on hover): a narrow column broke
                // the words inside themselves ("sessi/on").
                ViewThatFits(in: .horizontal) {
                    foot(docked, .titleAndIcon)
                    foot(docked, .iconOnly)
                }
                .padding(12)
                .overlay(alignment: .top) { Rectangle().fill(Brand.line).frame(height: 1) }
            }
            .background(Brand.surface.ignoresSafeArea())
            .confirmDisconnect($leaving, disconnect)
            .sheet(isPresented: $showNewSession) { if let starter { NewSessionSheet(actions: starter).sheetSurface() } }
            .sheet(isPresented: $showAddSessions) { if let adder { AddSessionsSheet(actions: adder).sheetSurface() } }
            .renameAlert($renaming, $newName, rename: docked.rename)
        } else {
            sheet
        }
    }

    private var sheet: some View {
        NavigationStack {
            list
            .scrollContentBackground(.hidden)
            .confirmDisconnect($leaving, disconnect)
            .sheetTitle(SessionsCopy.title)
            .toolbar {
                #if os(iOS)
                // New session, Add sessions and Done leave the bar no room: the title truncated to "Ses…". It is the
                // list's first row instead (`list`); the bar keeps the name for VoiceOver, with nothing drawn in its slot.
                ToolbarItem(placement: .principal) { Color.clear.frame(width: 1, height: 1).accessibilityHidden(true) }
                #endif
                if starter != nil && !managing {
                    ToolbarItem(placement: .sheetLeading) {
                        Button(NewSessionCopy.title) { showNewSession = true }.accessibilityIdentifier("newSession")
                    }
                }
                if adder != nil && !managing {
                    ToolbarItem(placement: .sheetLeading) {
                        Button(AddSessionsCopy.title) { showAddSessions = true }.accessibilityIdentifier("addSessions")
                    }
                }
                if managing && !(status?.sessions ?? []).isEmpty {
                    ToolbarItem(placement: .sheetLeading) {
                        Button(isSelecting ? SessionsManagerCopy.cancel : SessionsManagerCopy.select) {
                            withAnimation(.snappy) { selecting = !isSelecting; selected = []; managerProblem = nil }
                        }
                        .accessibilityIdentifier("managerSelect")
                    }
                }
                ToolbarItem(placement: .sheetDone) { Button("Done") { dismiss() } }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if managing && isSelecting { selectBar.transition(.move(edge: .bottom).combined(with: .opacity)) }
            }
            // The topic, then the read-back card on the call screen: this sheet goes once the Mac has it.
            .sheet(isPresented: Binding(get: { chatting != nil }, set: { if !$0 { chatting = nil } }),
                   onDismiss: { if chatStarted { chatStarted = false; dismiss() } }) {
                if let chatting, let actions = manager?.sideChat {
                    SideChatStartSheet(sessions: chatting, actions: actions, started: { chatStarted = true }).sheetSurface()
                }
            }
            .task(id: "\(managing)|\((status?.sessions ?? []).map(\.name))") {  // again when one leaves or joins
                if let manager, managing { departed = await manager.departed() }
            }
            .task(id: managing) {  // a Mac without side chats answers 404: no Side chat… then
                guard managing, let actions = manager?.sideChat else { return }
                do { sideChats = try await actions.page() != nil } catch { sideChats = true }  // only a 404 says there are none
            }
            .onAppear { if selectAtOpen, selected.isEmpty { selected = focusNow.names } }
            .onChange(of: (status?.sessions ?? []).map(\.name)) { _, names in selected.removeAll { !names.contains($0) } }
            .confirmationDialog(forgetting.map { SessionsManagerCopy.forgetAsk($0.name) } ?? "",
                                isPresented: Binding(get: { forgetting != nil }, set: { if !$0 { forgetting = nil } }),
                                titleVisibility: .visible, presenting: forgetting) { row in
                Button(SessionsManagerCopy.yesForget, role: .destructive) { Task { await forget(row) } }
                    .accessibilityIdentifier("confirmForget")
                Button("Cancel", role: .cancel) {}
            }
            .confirmationDialog(leavingMany.map { SessionsManagerCopy.disconnectAsk($0) } ?? "",
                                isPresented: Binding(get: { leavingMany != nil }, set: { if !$0 { leavingMany = nil } }),
                                titleVisibility: .visible, presenting: leavingMany) { names in
                Button(SessionsManagerCopy.yesDisconnect, role: .destructive) {
                    names.forEach(disconnect)
                    selecting = false; selected = []
                }
                .accessibilityIdentifier("confirmDisconnectMany")
                Button("Cancel", role: .cancel) {}
            }
            .renameAlert($renaming, $newName) { manager?.rename($0, $1) }
            .sheet(isPresented: $showNewSession) {
                if let starter {
                    NewSessionSheet(actions: starter)
                        .presentationDetents([.large])
                        .sheetSurface()
                }
            }
            .sheet(isPresented: $showAddSessions) {
                if let adder {
                    AddSessionsSheet(actions: adder)
                        .presentationDetents([.large])
                        .sheetSurface()
                }
            }
        }
    }

    private var list: some View {
            BrandList {
                Section {
                    #if os(iOS)
                    if docked == nil {  // the sheet's title (`sheet`); the Mac's docked column has none
                        Text(SessionsCopy.title).font(.brand(.title2))
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .accessibilityAddTraits(.isHeader).accessibilityIdentifier("sessionsTitle")
                            .listRowBackground(Color.clear).listRowInsets(EdgeInsets()).listRowSeparator(.hidden)
                    }
                    #endif
                    Segments(selection: Binding(get: { modeValue }, set: { pickMode($0) }), options: modeSegments.map { ($0.value, $0.label) },
                             spoken: modeSegments.map(\.spoken)) {
                    Picker("Mode", selection: Binding(get: { modeValue }, set: { pickMode($0) })) {
                        if focusNow.sets {  // three states on a phone's width: the short words
                            Text(FocusCopy.allShort).tag("orchestrator").accessibilityLabel(FocusCopy.all)
                            Text(FocusCopy.oneShort).tag("session").accessibilityLabel(FocusCopy.one)
                            Text(FocusCopy.someShort(focusNow.kind == .some ? focusNow.entries.count : 0)).tag("some")
                                .accessibilityLabel(FocusCopy.some)
                        } else {
                            Text("All sessions").tag("orchestrator")
                            Text("One session").tag("session")
                        }
                    }
                    .pickerStyle(.segmented)
                    }
                    .accessibilityIdentifier("modePicker")
                    .listRowBackground(Color.clear).listRowInsets(EdgeInsets())  // edge to edge with the cards below
                    if managing, let counts = SessionsManagerCopy.counts(need: machines.needingYou(), watching: watchCount) {
                        Text(counts).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                            .listRowBackground(Color.clear).listRowInsets(EdgeInsets(top: 2, leading: 4, bottom: 0, trailing: 4))
                            .accessibilityIdentifier("managerCounts")
                    }
                    if managing, let managerProblem, !isSelecting {  // where the eye is, not under Left the voice
                        Text(managerProblem).font(.brand(.footnote)).foregroundStyle(Brand.accent)
                            .listRowBackground(Color.clear).listRowInsets(EdgeInsets(top: 2, leading: 4, bottom: 0, trailing: 4))
                            .accessibilityIdentifier("managerProblem")
                    }
                } footer: {
                    Group {
                        Text(focusNow.kind == .some ? FocusCopy.someFooter(focusNow.names)
                             : focusNow.kind == .one
                             ? "One session: focused on \(focusNow.names.first ?? status?.active ?? "one session"). Everything you say goes there."
                             : "All sessions: the voice keeps track of every session, gives you each one's status, and sends each request to the session it is about.")
                    }.brandFootnote()
                }
                if machines.multi {
                    Section {
                        MachineFilter(machines: machines, filter: filter)
                            .listRowBackground(Color.clear).listRowInsets(EdgeInsets())
                    }
                    ForEach(machines.groups(filter.wrappedValue).sorted { $0.machine == section && $1.machine != section }, id: \.machine) { group in
                        let name = group.machine
                        Section {
                            if let notice = machines.info(name)?.notice, !notice.isEmpty {
                                gone(name, notice, remove: machines.removable(name) != nil)
                            }
                            rows(group.sessions)
                            startingRows(on: name)
                        } header: {
                            Group {
                                HStack(spacing: 6) {  // a small dot: filled while the machine is online, a ring while it is not
                                    Circle().fill(machines.isOffline(name) ? Color.clear : Brand.success)
                                        .overlay(Circle().stroke(machines.isOffline(name) ? Brand.dim : Color.clear))
                                        .frame(width: 6, height: 6).accessibilityHidden(true)
                                    Text(machines.header(name))
                                        .foregroundStyle(machines.isOffline(name) ? Brand.accent : Brand.muted)
                                        .accessibilityIdentifier("machineSection.\(name)")
                                }
                            }.brandFootnote()
                        }
                        .opacity(machines.isOffline(name) ? 0.6 : 1)
                    }
                } else if managing, status != nil, (status?.sessions ?? []).isEmpty, (status?.starting ?? []).isEmpty {
                    Section { emptyManager.listRowBackground(Color.clear) }  // never before the Mac answered: no guess
                } else {
                    KickerSection("On the voice") {
                        if (status?.sessions ?? []).isEmpty {
                            Text("No sessions yet. Join one: /pointe:voice in Claude Code, or pointe join opencode in its folder.".unbrokenCommands).foregroundStyle(Brand.muted)
                        }
                        rows(status?.sessions ?? [])
                        startingRows(on: nil)
                    }
                }
                if managing { managerFoot }
                recentAndContext
            }
    }

    // MARK: the manager (SessionsManager.swift)

    /// The watches the counts line names: each row's on the Mac, the status's count on the phone (it never gets the list).
    private var watchCount: Int {
        let marked = (status?.sessions ?? []).filter { $0.watching == true }.count
        return Surface.isMac && marked > 0 ? marked : status?.watching ?? 0
    }

    private var emptyManager: some View {
        VStack(spacing: 14) {
            EmptyNote(title: SessionsManagerCopy.emptyTitle, symbol: "rectangle.stack", text: SessionsManagerCopy.emptyLine.unbrokenCommands)
            startButtons
        }
        .frame(maxWidth: .infinity).padding(.vertical, 20)
        .accessibilityIdentifier("managerEmpty")
    }

    @ViewBuilder private var startButtons: some View {
        HStack(spacing: 10) {
            if starter != nil {
                Button { showNewSession = true } label: { Label(NewSessionCopy.title, systemImage: "plus") }
                    .buttonStyle(.brandQuiet).controlSize(.small).fixedSize().accessibilityIdentifier("newSession")
            }
            if adder != nil {
                Button { showAddSessions = true } label: { Label(AddSessionsCopy.title, systemImage: "rectangle.stack.badge.plus") }
                    .buttonStyle(.brandQuiet).controlSize(.small).fixedSize().accessibilityIdentifier("addSessions")
            }
        }
    }

    /// The sessions that left the voice, then New session and Add sessions, and why the last action did not land.
    @ViewBuilder private var managerFoot: some View {
        if let departed, !departed.isEmpty {
            KickerSection(SessionsManagerCopy.leftVoice) {
                ForEach(departed.map { API.DepartedLine($0) }) { line in
                    DepartedRowView(row: line, reopen: { Task { await reopen(line.departed) } }, forget: { forgetting = line.departed })
                }
            }
        }
        if !(status?.sessions ?? []).isEmpty, starter != nil || adder != nil {
            Section { startButtons.listRowBackground(Color.clear).listRowInsets(EdgeInsets()) }
        }
    }

    private var selectBar: some View {
        // A side chat is between two of your sessions on this Mac (one machine, the owner's: v1).
        SelectBarView(bar: SelectBar(count: picks.count),
                      sideChat: manager?.sideChat != nil && sideChats && picks.allSatisfy { ($0.machine ?? "").isEmpty && $0.isMine },
                      focus: { Task { await focusSelected() } },
                      chat: {
                          chatting = picks.map(\.name)
                          selecting = false; selected = []
                      },
                      disconnect: { leavingMany = picks.map(\.name) },
                      problem: managerProblem)
    }

    private var picks: [API.Session] { selected.compactMap { name in status?.sessions.first { $0.name == name } } }

    private func focusSelected() async {
        guard let manager else { return }
        managerProblem = await manager.focus("set", picks)
        if managerProblem == nil { withAnimation(.snappy) { selecting = false; selected = [] } }
    }

    private func reopen(_ row: API.Departed) async {
        managerProblem = await manager?.reopen(row)
        if managerProblem == nil, let manager { departed = await manager.departed() }
    }

    private func forget(_ row: API.Departed) async {
        managerProblem = await manager?.forget(row)
        if managerProblem == nil { departed?.removeAll { $0.id == row.id } }
    }

    private func tapRow(_ s: API.Session, watching: Bool) {
        #if os(macOS)
        if NSEvent.modifierFlags.contains(.command) {  // ⌘-click selects, as on the page
            if !isSelecting { selected = [] }
            selecting = true
        }
        #endif
        if isSelecting {
            if let i = selected.firstIndex(of: s.name) { selected.remove(at: i) } else { selected.append(s.name) }
            return
        }
        if !watching { switchTo(s.name); dismiss() }
    }

    private func act(_ item: ManagerMenu, _ s: API.Session, _ manager: ManagerActions) {
        switch item {
        case .focus(let add): Task { managerProblem = await manager.focus(add ? "add" : "remove", [s]) }
        case .history: manager.history(s); dismiss()
        case .rename: newName = s.name; renaming = s.name
        case .quiet(let on): Task { managerProblem = await manager.quiet(s, on) }
        case .watch(let on): Task { managerProblem = await manager.watch?(s, on) }
        case .share:
            if let makePrivate = machines.privacyOffer(s, people: status?.people) { share?(s.name, makePrivate) }
        case .disconnect: leaving = s.name
        }
    }

    private func managerRows(_ sessions: [API.Session], _ manager: ManagerActions) -> some View {
        let focus = focusNow
        return ForEach(byAttention(sessions)) { s in
            let watching = machines.watchOnly(s)
            let offer = share == nil ? nil : machines.privacyOffer(s, people: status?.people)
            ManagerRowView(session: s, row: ManagerRow(s, focus: focus, isMac: Surface.isMac), shown: machines.short(s),
                           owner: machines.ownerTag(s), selecting: isSelecting, selected: selected.contains(s.name),
                           menu: ManagerMenu.items(s, focus: focus, isMac: manager.watch != nil, people: offer != nil, renames: true),
                           tap: { tapRow(s, watching: watching) }, act: { act($0, s, manager) },
                           share: offer.map { ($0, $0 ? PeopleCopy.makePrivate : PeopleCopy.makeShared) })
                .swipeActions(edge: .trailing) {
                    if !isSelecting { Button("Disconnect", systemImage: "xmark.circle", role: .destructive) { leaving = s.name } }
                }
                .opacity(s.isOffline ? 0.5 : 1)
        }
    }

    /// Sessions Pointe is starting, or that did not start: under the sessions, with no actions.
    /// Under the machine each starts on: this Mac's when the row names none. With one machine, all of them.
    private func startingRows(on machine: String?) -> some View {
        ForEach((status?.starting ?? []).filter { row in
            machine == nil || ((row.machine ?? "").isEmpty ? machines.here : row.machine) == machine
        }) { StartingRow(row: $0) }
    }

    @ViewBuilder
    private func rows(_ sessions: [API.Session]) -> some View {
        if managing, let manager { managerRows(sessions, manager) } else { compactRows(sessions) }
    }

    private func compactRows(_ sessions: [API.Session]) -> some View {
        ForEach(byAttention(sessions)) { s in
            let watching = machines.watchOnly(s)  // nothing may be sent there: it is not a session to focus on
            Button { if !watching { switchTo(s.name); if docked == nil { dismiss() } } } label: {
                // One line while it fits; in a narrow column (the Mac's sidebar) the state goes under the name, and a
                // name longer than the column loses its middle, never breaking inside a word.
                ViewThatFits(in: .horizontal) {
                    HStack {
                        // A short name is never squeezed to fit the line: with an owner tag and "watch only" beside
                        // it, "shop" was drawn as nothing. If the line is too narrow, the state goes under the name.
                        name(s).fixedSize(horizontal: machines.short(s).count <= 16, vertical: false)
                        Spacer()
                        rowState(s).fixedSize()
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        name(s)
                        rowState(s).padding(.leading, 17)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .hoverLift()
            .accessibilityIdentifier("session.\(s.name)")
            .accessibilityValue(s.isPrivate ? PeopleCopy.privateMark : "")  // the lock is a picture: said in words
            .swipeActions(edge: .trailing) {
                Button("Disconnect", systemImage: "xmark.circle", role: .destructive) { leaving = s.name }
            }
            .contextMenu {  // a pointer has no swipe: the same actions as a session's chip
                if !watching { Button("Focus on this session", systemImage: "scope") { switchTo(s.name); if docked == nil { dismiss() } } }
                if let makePrivate = machines.privacyOffer(s, people: status?.people), let share {
                    Button(makePrivate ? PeopleCopy.makePrivate : PeopleCopy.makeShared,
                           systemImage: makePrivate ? "lock" : "person.2") { share(s.name, makePrivate) }
                }
                if docked != nil { Button("Rename", systemImage: "pencil") { newName = s.name; renaming = s.name } }
                Button("Disconnect from the voice", systemImage: "xmark.circle", role: .destructive) { leaving = s.name }
            }
            .opacity(s.isOffline ? 0.5 : 1)
        }
    }

    private func name(_ s: API.Session) -> some View {
        HStack {
            Circle().fill(dot(s, watching: machines.watchOnly(s) || machines.waitsFor(s) != nil)).frame(width: 9, height: 9)
            Text(machines.short(s)).foregroundStyle(!focusNow.sets || focusNow.has(s) ? AnyShapeStyle(.primary) : AnyShapeStyle(Brand.dim))  // out of focus: dim, never faded
                .lineLimit(typeSize.isAccessibilitySize ? 3 : 1).truncationMode(.middle).help(s.name)
            HarnessMark(harness: s.harness, tone: TonesCopy.label(s))
            if s.isPrivate {
                Image(systemName: "lock.fill").font(.brand(.caption)).foregroundStyle(Brand.muted)
                    .help(PeopleCopy.privateMark).accessibilityHidden(true)
                    .accessibilityIdentifier("sessionPrivate.\(s.name)")
            }
            if let owner = machines.ownerTag(s) {
                Text(owner).font(.brand(.caption2, .semibold)).foregroundStyle(Brand.muted)
                    .padding(.horizontal, 5).padding(.vertical, 1)
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Brand.line))
                    .fixedSize()
                    .accessibilityIdentifier("sessionOwner.\(s.name)")
            }
        }
    }

    /// What a machine's link has to say, under the machine: "avi-box removed you", with the way to take the machine off
    /// this voice, or that it runs an older Pointe.
    private func gone(_ name: String, _ notice: String, remove: Bool) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(notice).font(.brand(.footnote)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("machineGone.\(name)")
            if remove, removeMachine != nil {
                Button("\(PeopleCopy.remove) \(name)", role: .destructive) { removing = name }
                    .buttonStyle(.brandQuiet).controlSize(.small)
                    .accessibilityIdentifier("removeMachine.\(name)")
            }
            if let removeProblem {
                Text(removeProblem).font(.brand(.caption)).foregroundStyle(Brand.accent)
            }
        }
        .confirmationDialog(removing.map { PeopleCopy.removeMachineAsk($0, owner: machines.info($0)?.owner) } ?? "",
                            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
                            titleVisibility: .visible, presenting: removing) { name in
            Button("\(PeopleCopy.remove) \(name)", role: .destructive) {
                Task { removeProblem = await removeMachine?(name) }
            }
            .accessibilityIdentifier("confirmRemoveMachine")
            Button("Cancel", role: .cancel) {}
        }
    }

    @ViewBuilder
    private func rowState(_ s: API.Session) -> some View {
        if s.isOffline {
            Text("offline since \(MachinesCopy.since(machines.info(machines.of(s))?.since))")
                .font(.brand(.caption)).foregroundStyle(Brand.muted)
        } else if focusNow.kind != .all && focusNow.has(s) {
            Text(focusNow.kind == .some ? FocusCopy.inFocus : "focused").font(.brand(.caption, .semibold)).foregroundStyle(Brand.accent)
        } else if let waits = machines.waitsFor(s) {
            Text(PeopleCopy.askedFirst(waits.name, left: nil)).font(.brand(.caption)).foregroundStyle(Brand.muted)
        } else if let done = machines.resolvedLine(s) {
            Text(done).font(.brand(.caption)).foregroundStyle(Brand.muted)
        } else if let by = machines.usedBy(s) {
            Text(by).font(.brand(.caption)).foregroundStyle(Brand.muted).accessibilityIdentifier("sessionBy.\(s.name)")
        } else if machines.watchOnly(s) {
            Text(s.working || s.waiting ? "working · \(PeopleCopy.watchOnly)" : PeopleCopy.watchOnly).font(.brand(.caption)).foregroundStyle(Brand.muted)
        } else {
            Text(sessionState(s)).font(.brand(.caption)).foregroundStyle(Brand.muted)
        }
    }

    @ViewBuilder
    private var recentAndContext: some View {
        KickerSection("Recent requests") {
            let recent = Array((status?.recent ?? []).reversed())
            if recent.isEmpty { Text("Each request shows here with where it went.").foregroundStyle(Brand.muted) }
            ForEach(Array(recent.enumerated()), id: \.offset) { _, r in
                VStack(alignment: .leading, spacing: 3) {
                    Text("\u{201C}\(TextDirection.isolated(r.said ?? ""))\u{201D}").lineLimit(2)
                    Text(SessionsCopy.routed(r)).font(.brand(.caption)).foregroundStyle((r.to ?? []).isEmpty ? Brand.accent : Brand.muted)
                }
                .accessibilityElement(children: .combine)
            }
        }
        if let line = SessionsCopy.context(status?.tokens) {
            Section {
                Text(line).font(.brand(.footnote)).foregroundStyle(Brand.muted).accessibilityIdentifier("contextTokens")
            } header: { Group { Text("What the voice holds") }.brandKicker() } footer: {
                Group {
                    Text("The voice model's own count, after its last reply. The messages themselves stay on your Mac: the page there shows them.")
                }.brandFootnote()
            }
        }
        Section {
        } footer: {
            Group {
                Text("\(Surface.isMac ? "Right-click" : "Swipe") a session to take it off the voice. It keeps running in its terminal; /pointe:voice (or pointe join) there joins it again.".unbrokenCommands)
            }.brandFootnote()
        }
    }
}


enum SessionsCopy {
    static let title = "Sessions"
    static let renameHelp = "A name you can say: letters, digits, spaces, dots, slashes or dashes."

    /// The Mac's refusal of a rename (taken, not a name voice can pick), as a sentence.
    static func renameRefused(_ detail: String) -> String {
        let d = detail.trimmingCharacters(in: .whitespaces)
        if d.isEmpty || d.hasPrefix("HTTP ") { return "Not renamed: the Mac did not answer." }
        let said = CallView.sentence(d)
        return "Not renamed: \(said.prefix(1).lowercased())\(said.dropFirst())"
    }

    /// "12:03:04 → billing/main (named)", or why it went nowhere, as the page's Recent requests.
    static func routed(_ r: API.Dispatch) -> String {
        let to = r.to ?? []
        let at = r.at.map { "\($0) " } ?? ""
        return to.isEmpty ? at + (r.how ?? "") : at + "→ " + to.joined(separator: " + ") + (r.how.map { " \($0)" } ?? "")
    }

    static func context(_ t: API.Tokens?) -> String? {
        guard let n = t?.context else { return nil }
        return "\(n.formatted()) tokens" + (t?.at.map { " as of \($0)" } ?? "")
    }
}

extension View {
    /// Rename: the session's name in a field, with the name rules under it. Nothing is sent for an empty or same name.
    func renameAlert(_ renaming: Binding<String?>, _ newName: Binding<String>, rename: @escaping (String, String) -> Void) -> some View {
        alert("Rename \(renaming.wrappedValue ?? "")", isPresented: Binding(get: { renaming.wrappedValue != nil },
                                                                           set: { if !$0 { renaming.wrappedValue = nil } })) {
            TextField("Name", text: newName)
            Button("Rename") {
                let fresh = newName.wrappedValue.trimmingCharacters(in: .whitespaces)
                if let old = renaming.wrappedValue, !fresh.isEmpty, fresh != old { rename(old, fresh) }
                renaming.wrappedValue = nil
            }
            Button("Cancel", role: .cancel) { renaming.wrappedValue = nil }
        } message: { Text(SessionsCopy.renameHelp) }
    }

    /// Asks before a session leaves the voice, as the page's second click does: it keeps running in its terminal.
    func confirmDisconnect(_ leaving: Binding<String?>, _ disconnect: @escaping (String) -> Void) -> some View {
        confirmationDialog("Disconnect \(leaving.wrappedValue ?? "") from the voice? It keeps running in its terminal.",
                           isPresented: Binding(get: { leaving.wrappedValue != nil }, set: { if !$0 { leaving.wrappedValue = nil } }),
                           titleVisibility: .visible, presenting: leaving.wrappedValue) { name in
            Button("Disconnect", role: .destructive) { disconnect(name) }
                .accessibilityIdentifier("confirmDisconnect")
            Button("Cancel", role: .cancel) {}
        }
    }
}

/// The coding agent behind a session, shown only when the voice mixes agents: one kind needs no label.
struct AgentBadge: View {
    let session: API.Session
    var body: some View {
        Text(session.agent)
            .font(.brand(.caption2, .semibold)).foregroundStyle(Brand.muted)
            .padding(.horizontal, 5).padding(.vertical, 1)
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Brand.line))
            .accessibilityLabel("runs on \(session.agent)")
    }
}

extension Array where Element == API.Session {
    var mixesAgents: Bool { contains { ($0.harness ?? "claude-code") != "claude-code" } }
}
