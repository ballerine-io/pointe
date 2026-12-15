import PointeKit
import SwiftUI

/// What the Settings sheet (the ••• button at the top) shows: values only, compared as a whole. A status poll that
/// changes none of them leaves the sheet alone. It replaced a Menu of some twenty items that SwiftUI built again on every
/// poll: the open menu jumped back to its top with a fade while you scrolled it.
struct CallSettingsModel: Equatable, Sendable {
    var microphone = "always"
    var talkStyle = TalkStyle.hold
    var patience = TurnsCopy.defaultLevel
    var waitCue: Bool?  // nil: this Mac has no waiting sound
    var progressSpoken: Bool?  // nil: this Mac has no progress updates
    var sessionTones: Bool?  // nil: this Mac has no session tones
    var newSessionPermissions: String?  // "skip" or "ask"; nil: this Mac has no such setting
    var neverForSession: Bool?  // Settings → Permissions; nil: this Mac has no scoped yes
    var autoJoin: Bool?  // Settings → New sessions → Join every Claude Code session; nil: this Mac has no such setting
    var polish = false
    var whisper: Bool?  // nil: this Mac has no whisper mode
    var machines = false
    var agents = false  // the Mac runs agents: Settings → Agents
    var agentCount = 0  // none yet: the row says Connect an agent
    var agentsSetting: API.AgentsSetting?  // Settings → Agents, the switch; nil from an older Mac or a screen not the owner's
    var labs: API.Labs?  // Settings → Labs; nil from an older Mac
    var meetingShown = true  // LabsRule: Start a meeting and Meeting settings
    var challengeShown = true  // LabsRule: Challenge
    var meetingOn = false
    var meetingEnded = false
    var challengeOn = false
    var challengeOpen = false  // a challenge can start or end now: a call up, no meeting, brain dump or drive
    var dictionary = false
    var voiceLock = false
    var conflicts = false
    var showOnPhone = false
    var drive = false
    var driveSuggest = false
    var local: String?
    var demo = false  // "Try a demo": the last row leaves it instead of unpairing
    var outside: Bool?  // the iPhone's "Talk from outside the app" (PhoneTalk); nil on the Mac

    init() {}

    init(status: API.Status?, prefs: API.Prefs?, microphone: String, talkStyle: TalkStyle, live: Bool, dumping: Bool,
         driving: Bool, driveSuggest: Bool, demo: Bool, outside: Bool? = nil) {
        self.microphone = microphone
        self.talkStyle = talkStyle
        patience = prefs?.patience ?? TurnsCopy.defaultLevel
        waitCue = prefs?.waitCue
        progressSpoken = prefs?.progressSpoken
        sessionTones = prefs?.sessionTones
        newSessionPermissions = prefs?.newSessionPermissions
        neverForSession = prefs?.neverForSession
        autoJoin = prefs?.autoJoin
        polish = status?.polish ?? false
        whisper = status?.whisper.map { $0.on }
        machines = status?.machines != nil
        agents = status?.agents != nil
        agentCount = status?.agents?.count ?? 0
        agentsSetting = status?.agents_setting
        labs = status?.labs
        meetingShown = LabsRule.meeting(status)
        challengeShown = LabsRule.challenge(status)
        meetingOn = status?.meeting?.isOn == true
        meetingEnded = status?.meeting?.isEnded == true
        challengeOn = status?.challenge?.on == true
        challengeOpen = live && !meetingOn && !dumping && !driving  // never both: driving wins
        dictionary = status?.dictionary != nil
        voiceLock = status?.voice_lock != nil
        conflicts = status?.conflicts != nil
        showOnPhone = status?.show_on_phone != nil
        drive = status?.drive != nil
        self.driveSuggest = driveSuggest
        local = status?.local?.short
        self.demo = demo
        self.outside = outside
    }
}

/// A sheet of its own, opened from Settings once Settings has closed (one sheet at a time).
enum CallSettingsLink: Equatable {
    case sessions, machines, meetingStart, meetingEnd, briefing, briefingSettings, meetingSettings, alerts, dictionary,
         voiceLock, conflicts, show, about, phone, nightShift, approvals, agents, phoneAgents, voices, pairMachine
}

/// What the rows do. Not compared: the closures are new on every render of the call and change nothing that shows.
struct CallSettingsActions {
    var setMicrophone: (String) -> Void = { _ in }
    var setTalkStyle: (TalkStyle) -> Void = { _ in }
    var setPatience: (String) -> Void = { _ in }
    var setWaitCue: (Bool) -> Void = { _ in }
    var setProgress: (Bool) -> Void = { _ in }
    var setSessionTones: (Bool) -> Void = { _ in }
    var setNewSessionPermissions: (String) -> Void = { _ in }
    var setNeverForSession: (Bool) -> Void = { _ in }
    var setAutoJoin: (Bool) -> Void = { _ in }
    var setPolish: (Bool) -> Void = { _ in }
    var setWhisper: (Bool) -> Void = { _ in }
    var setDriveSuggest: (Bool) -> Void = { _ in }
    var setOutside: (Bool) -> Void = { _ in }
    var setAgents: (Bool) async -> Bool = { _ in true }  // false: not saved, the switch goes back
    /// Settings → Labs: "meeting", "people" or "challenge", on or off.
    var setLab: (String, Bool) async -> Bool = { _, _ in true }  // false: not saved, the switch goes back
    var open: (CallSettingsLink) -> Void = { _ in }
    var challenge: () -> Void = {}
    /// Out of a demo it is the owner's (PointeRoot): the call ends only once Face ID passed.
    var unpair: () -> Void = {}
    /// The machine Unpair takes off this phone, by its name.
    var unpairs: String? = nil
    /// Several machines: the scanner, to add one beside this (PairingFlow.pairAgain).
    var addMachine: (() -> Void)? = nil
}

/// Every setting and screen the call has, grouped, in a list that scrolls like any other: the microphone first.
struct CallSettingsSheet: View, Equatable {
    let model: CallSettingsModel
    var act = CallSettingsActions()
    @AppStorage(Theme.key) private var theme = Theme.fallback.rawValue
    @Environment(\.dismiss) private var dismiss
    @State private var polishWanted: Bool?  // a switch moves at the tap; the Mac's word replaces it on the next status
    @State private var whisperWanted: Bool?
    @State private var cueWanted: Bool?
    @State private var progressWanted: Bool?
    @State private var tonesWanted: Bool?
    @State private var permissionsWanted: String?
    @State private var neverWanted: Bool?
    @State private var autoJoinWanted: Bool?
    @State private var outsideWanted: Bool?
    @State private var agentsWanted: Bool?
    @State private var labsWanted: [String: Bool] = [:]
    @State private var unpairAsked = false
    @AppStorage(SeveralMachines.key) private var severalMachines = SeveralMachines.byDefault
    #if os(macOS)
    @Environment(\.macSettings) private var macSections
    #endif

    nonisolated static func == (a: Self, b: Self) -> Bool { a.model == b.model }

    var body: some View {
        NavigationStack {
            BrandForm {
                KickerSection("Microphone") {
                    Picker(selection: Binding(get: { model.microphone }, set: { act.setMicrophone($0) })) {
                        Text("Always on").tag("always")
                        Text("Only when I say Pointe").tag(AddressedCopy.mode)  // AddressedCopy.setting, written out for tools/product_help.py
                        Text("Push to talk").tag("ptt")
                    } label: { Label("Microphone", systemImage: "mic") }
                        .pickerStyle(.menu)
                        .accessibilityIdentifier("microphoneSetting")
                    if model.microphone == AddressedCopy.mode {
                        Text(AddressedCopy.hint).font(.brand(.footnote)).foregroundStyle(Brand.muted).accessibilityIdentifier("addressedHint")
                    }
                    if model.microphone == "ptt" {
                        Picker(selection: Binding(get: { model.talkStyle }, set: { act.setTalkStyle($0) })) {
                            ForEach(TalkStyle.allCases, id: \.self) { Text($0.label).tag($0) }
                        } label: { Label("Talk button", systemImage: "hand.tap") }
                            .pickerStyle(.menu)
                            .accessibilityIdentifier("talkStyleSetting")
                    }
                    Picker(selection: Binding(get: { model.patience }, set: { act.setPatience($0) })) {
                        ForEach(TurnsCopy.levels, id: \.value) { level in Text(level.label).tag(level.value) }
                    } label: { Label(TurnsCopy.setting, systemImage: "hourglass") }
                        .pickerStyle(.menu)
                        .accessibilityIdentifier("patienceSetting")
                }
                if model.waitCue != nil || model.progressSpoken != nil {
                    Section {
                        if let cue = model.waitCue {
                            Toggle(isOn: Binding(get: { cueWanted ?? cue }, set: { cueWanted = $0; act.setWaitCue($0) })) {
                                Label(ThinkingCopy.cue, systemImage: "bell")
                            }
                            .help(ThinkingCopy.cueHint)
                            .accessibilityHint(ThinkingCopy.cueHint)
                            .accessibilityIdentifier("waitCueSetting")
                        }
                        if let posted = model.progressSpoken {
                            Toggle(isOn: Binding(get: { progressWanted ?? posted }, set: { progressWanted = $0; act.setProgress($0) })) {
                                Label(ThinkingCopy.progress, systemImage: "text.bubble")
                            }
                            .help(ThinkingCopy.progressHint)
                            .accessibilityHint(ThinkingCopy.progressHint)
                            .accessibilityIdentifier("progressSetting")
                        }
                        if let tones = model.sessionTones {
                            Toggle(isOn: Binding(get: { tonesWanted ?? tones }, set: { tonesWanted = $0; act.setSessionTones($0) })) {
                                Label(TonesCopy.setting, systemImage: "music.note")
                            }
                            .help(TonesCopy.hint)
                            .accessibilityHint(TonesCopy.hint)
                            .accessibilityIdentifier("sessionTonesSetting")
                        }
                    } header: { Text(ThinkingCopy.section).brandKicker() } footer: {
                        Text([ThinkingCopy.cueHint, ThinkingCopy.progressHint, model.sessionTones == nil ? nil : TonesCopy.hint]
                                .compactMap { $0 }.joined(separator: " ")).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                            .accessibilityIdentifier("waitFooter")
                    }
                }
                #if os(iOS)
                if let outside = model.outside {
                    Section {
                        Toggle(isOn: Binding(get: { outsideWanted ?? outside }, set: { outsideWanted = $0; act.setOutside($0) })) {
                            Label(TalkLaunchCopy.setting, systemImage: "button.programmable")
                        }
                        .accessibilityIdentifier("talkOutsideSetting")
                    } header: { Text(TalkLaunchCopy.name).brandKicker() } footer: {
                        Text(TalkLaunchCopy.settingFooter).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                    }
                }
                #endif
                KickerSection("Your words") {
                    Toggle(isOn: Binding(get: { polishWanted ?? model.polish }, set: { polishWanted = $0; act.setPolish($0) })) {
                        Label("Clean up my words", systemImage: "wand.and.sparkles")
                    }
                    .accessibilityIdentifier("polishSetting")
                    if let whisper = model.whisper {
                        Toggle(isOn: Binding(get: { whisperWanted ?? whisper }, set: { whisperWanted = $0; act.setWhisper($0) })) {
                            Label(WhisperCopy.button, systemImage: "waveform.badge.minus")
                        }
                        .accessibilityIdentifier("whisperItem")
                    }
                    if model.dictionary {
                        row(VocabularyCopy.menuItem, "text.book.closed", .dictionary).accessibilityIdentifier("dictionaryItem")
                    }
                }
                if model.newSessionPermissions != nil || model.autoJoin != nil {
                    Section {
                        if let auto = model.autoJoin {
                            Toggle(isOn: Binding(get: { autoJoinWanted ?? auto }, set: { autoJoinWanted = $0; act.setAutoJoin($0) })) {
                                Label(AutoJoinCopy.setting, systemImage: "person.crop.circle.badge.plus")
                            }
                            .accessibilityHint(AutoJoinCopy.hint)
                            .accessibilityIdentifier("autoJoinSetting")
                        }
                        if let permissions = model.newSessionPermissions {
                            Picker(selection: Binding(get: { permissionsWanted ?? permissions },
                                                      set: { permissionsWanted = $0; act.setNewSessionPermissions($0) })) {
                                Text(NewSessionCopy.permissionsSkip).tag("skip")
                                Text(NewSessionCopy.permissionsAsk).tag("ask")
                            } label: { Label(NewSessionCopy.permissionsSetting, systemImage: "lock.open") }
                                .pickerStyle(.menu)
                                .accessibilityHint(NewSessionCopy.permissionsHint)
                                .accessibilityIdentifier("newSessionPermissionsSetting")
                        }
                    } header: { Text(NewSessionCopy.foldersTitle).brandKicker() } footer: {
                        VStack(alignment: .leading, spacing: 6) {
                            if model.autoJoin != nil {
                                Text(AutoJoinCopy.hint).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                                    .accessibilityIdentifier("autoJoinFooter")
                            }
                            if model.newSessionPermissions != nil {
                                Text(NewSessionCopy.permissionsHint).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                                    .accessibilityIdentifier("newSessionPermissionsFooter")
                            }
                        }
                    }
                }
                if let never = model.neverForSession {
                    Section {
                        Toggle(isOn: Binding(get: { neverWanted ?? never }, set: { neverWanted = $0; act.setNeverForSession($0) })) {
                            Label(ScopedYesCopy.setting, systemImage: "checkmark.shield")
                        }
                        .accessibilityHint(ScopedYesCopy.hint)
                        .accessibilityIdentifier("neverForSessionSetting")
                    } header: { Text(ScopedYesCopy.section).brandKicker() } footer: {
                        Text(ScopedYesCopy.hint).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                            .accessibilityIdentifier("neverForSessionFooter")
                    }
                }
                KickerSection("Call") {
                    row("Sessions and mode", "rectangle.stack", .sessions)
                    if model.machines { row(MachinesCopy.title, "desktopcomputer", .machines).accessibilityIdentifier("machinesItem") }
                    #if os(macOS)  // the Mac is the side that shows the code a phone pairs with
                    if !model.demo { row(PhoneCopy.title, "iphone", .phone).accessibilityIdentifier("phoneItem") }
                    #endif
                    if !model.meetingOn && model.meetingShown { row("Start a meeting", "person.3", .meetingStart) }
                    if model.meetingEnded { row("The meeting that ended", "doc.text", .meetingEnd).accessibilityIdentifier("reopenMeetingEnd") }
                    row(BriefingCopy.title, "sun.horizon", .briefing)
                    row(NightShiftCopy.title, "moon.stars", .nightShift).accessibilityIdentifier("nightShiftItem")
                    if model.challengeShown {
                        Button { dismiss(); act.challenge() } label: {
                            Label(model.challengeOn ? ChallengeCopy.end : ChallengeCopy.menuItem, systemImage: "figure.fencing")
                        }
                        .disabled(!model.challengeOpen)
                        .accessibilityIdentifier("menu.challenge")
                    }
                }
                if model.agents || (model.agentsSetting != nil && !model.demo) {
                    Section {
                        if let agents = model.agentsSetting, !model.demo {
                            Toggle(isOn: Binding(get: { agentsWanted ?? agents.on }, set: { on in
                                agentsWanted = on
                                Task { if !(await act.setAgents(on)) { agentsWanted = nil } }
                            })) {
                                Label(AgentsCopy.setting, systemImage: "person.crop.circle.badge.checkmark")
                            }
                            .disabled(agents.forced)
                            .accessibilityHint(AgentsCopy.settingHelp)
                            .accessibilityIdentifier("agentsSetting")
                        }
                        if model.agents {
                            row(model.agentCount == 0 ? AgentsCopy.add : AgentsCopy.title, "plus.bubble", .agents).accessibilityIdentifier("agentsItem")
                        }
                    } header: { Text(AgentsCopy.title).brandKicker() } footer: {
                        Text(model.agentsSetting?.forced == true ? AgentsCopy.forced(model.agentsSetting?.on == true) : AgentsCopy.settingHelp)
                            .font(.brand(.footnote)).foregroundStyle(Brand.muted).accessibilityIdentifier("agentsFooter")
                    }
                }
                #if os(iOS)
                if !model.demo {
                    Section {
                        row(AgentCopy.onPhone, "iphone.radiowaves.left.and.right", .phoneAgents).accessibilityIdentifier("phoneAgentsItem")
                    } footer: { Text(AgentCopy.onPhoneNote).font(.brand(.footnote)).foregroundStyle(Brand.muted) }
                }
                #endif
                KickerSection("More settings") {
                    row(BriefingCopy.settingsItem, "clock", .briefingSettings)
                    if model.meetingShown { row("Meeting settings", "gearshape", .meetingSettings) }
                    row(AlertCopy.section, "bell.badge", .alerts)
                    if model.voiceLock { row(VoiceLockCopy.title, "lock.shield", .voiceLock) }
                    row(VoicesCopy.title, "waveform", .voices).accessibilityIdentifier("voicesItem")
                    row(ApprovalsCopy.title, "checklist", .approvals).accessibilityIdentifier("approvalsItem")
                    if model.conflicts { row(ConflictCopy.settingsTitle, "exclamationmark.triangle", .conflicts) }
                    if model.showOnPhone { row(ShowCopy.setting, "doc.text.magnifyingglass", .show).accessibilityIdentifier("showSettingItem") }
                    #if os(iOS)  // a Mac has no motion sensor and no car's audio route: nothing to suggest from
                    if model.drive {
                        Toggle(isOn: Binding(get: { model.driveSuggest }, set: { act.setDriveSuggest($0) })) {
                            Label(DriveCopy.suggestSetting, systemImage: "car")
                        }
                        .accessibilityIdentifier("driveSuggestSetting")
                    }
                    #endif
                    Picker(selection: $theme) {
                        ForEach(Theme.allCases) { Text($0.label).tag($0.rawValue) }
                    } label: { Label(Theme.setting, systemImage: "circle.lefthalf.filled") }
                        .pickerStyle(.menu)
                        .accessibilityIdentifier("appearanceSetting")
                }
                Section {
                    if let line = model.local { Label(line, systemImage: "desktopcomputer").accessibilityIdentifier("localMode") }  // read-only
                    row(AboutCopy.title, "info.circle", .about).accessibilityIdentifier("aboutSetting")
                }
                if !model.demo && (labsOnPhone || model.labs != nil) {
                    Section {
                        #if os(iOS)
                        Toggle(MachineCopy.labs, isOn: Binding(get: { severalMachines }, set: { severalMachines = $0 }))
                            .accessibilityIdentifier("severalMachines")
                        if severalMachines, act.addMachine != nil {  // the scanner opens once Settings has gone
                            Button(MachineCopy.add, systemImage: "plus") { act.open(.pairMachine) }.accessibilityIdentifier("settingsAddMachine")
                        }
                        #endif
                        if let labs = model.labs {
                            lab("meeting", LabsCopy.meeting, LabsCopy.meetingHint, "person.3", labs.meeting)
                            lab("people", LabsCopy.people, LabsCopy.peopleHint, "person.2", labs.people)
                            lab("challenge", LabsCopy.challenge, LabsCopy.challengeHint, "figure.fencing", labs.challenge)
                        }
                    } header: { Text(LabsCopy.title) } footer: {
                        Text(labsFooter).font(.brand(.footnote)).foregroundStyle(Brand.muted).accessibilityIdentifier("labsFooter")
                    }
                }
                #if os(macOS)
                macSections  // what belongs to this Mac alone: the shortcut, the bubble, Pointe on this Mac, its keys
                if model.demo {
                    Section { Button(DemoBadge.exit, systemImage: "xmark.circle") { dismiss(); act.unpair() } }
                }
                #else
                Section {
                    if model.demo {
                        Button(DemoBadge.exit, systemImage: "xmark.circle") { dismiss(); act.unpair() }
                    } else {
                        Button("Unpair this phone", systemImage: "iphone.slash", role: .destructive) { unpairAsked = true }
                            // Then Face ID or the passcode (PairingFlow.unpair): a first pairing asks for neither.
                            .confirmationDialog("Unpair this phone from \(act.unpairs ?? "your Mac")?", isPresented: $unpairAsked, titleVisibility: .visible) {
                                Button("Unpair", role: .destructive) { dismiss(); act.unpair() }
                            } message: {
                                Text("It stops talking to \(act.unpairs ?? "your Mac") until you scan its code again.")
                            }
                    }
                }
                #endif
            }
            .buttonStyle(BrandRowButtonStyle())
            .onChange(of: model.polish) { polishWanted = nil }
            .onChange(of: model.whisper) { whisperWanted = nil }
            .onChange(of: model.outside) { outsideWanted = nil }
            .onChange(of: model.newSessionPermissions) { permissionsWanted = nil }
            .onChange(of: model.neverForSession) { neverWanted = nil }
            .onChange(of: model.autoJoin) { autoJoinWanted = nil }
            .onChange(of: model.agentsSetting) { agentsWanted = nil }
            .onChange(of: model.labs) { labsWanted = [:] }
            .sheetTitle("Settings")
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() }.buttonStyle(.automatic) } }
        }
    }

    #if os(iOS)
    private let labsOnPhone = true  // Several machines is the phone's own
    #else
    private let labsOnPhone = false
    #endif

    private var labsFooter: String {
        var lines: [String] = []
        #if os(iOS)
        lines.append(MachineCopy.labsHelp)
        #endif
        if model.labs != nil { lines.append(LabsCopy.foot) }
        return lines.joined(separator: " ")
    }

    /// One switch of Settings → Labs: moves at the tap; the Mac's word replaces it on the next status.
    private func lab(_ name: String, _ title: String, _ hint: String, _ symbol: String, _ on: Bool) -> some View {
        Toggle(isOn: Binding(get: { labsWanted[name] ?? on }, set: { want in
            labsWanted[name] = want
            Task { if !(await act.setLab(name, want)) { labsWanted[name] = nil } }
        })) {
            Label {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                    Text(hint).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                }
            } icon: { Image(systemName: symbol) }
        }
        .accessibilityIdentifier("lab.\(name)")
    }

    /// A row that opens its own sheet: this one closes first.
    private func row(_ title: String, _ symbol: String, _ link: CallSettingsLink) -> some View {
        Button { act.open(link) } label: { Label(title, systemImage: symbol) }
    }
}
