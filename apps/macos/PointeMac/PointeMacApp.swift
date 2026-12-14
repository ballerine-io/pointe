import AppKit
import PointeKit
import PointeMacKit
import PointeUI
import SwiftUI

/// Pointe for the Mac: a menu bar item and a window for the call. The window draws the screens the iPhone app draws
/// (the shared module, docs/design/parity.md); this target is the Mac's shell around them: the menu bar item, the menus
/// and their keys, the call bubble, the talk shortcut, start at login, and finding and starting Pointe on this Mac.
/// With no window open it has no Dock icon.
@main
struct PointeMacApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    private var model: AppModel { AppModel.shared }  // not made at all when the app only unregisters its login items

    init() {
        guard CommandLine.arguments.contains(KeepRunning.unregisterFlag) else { return }
        let failed = LoginItems.unregisterAll()
        failed.forEach { FileHandle.standardError.write(Data(($0 + "\n").utf8)) }
        exit(failed.isEmpty ? 0 : 1)
    }

    var body: some Scene {
        MenuBarExtra {
            MenuContent().environment(model)
        } label: {
            MenuBarLabel().environment(model)
        }
        .menuBarExtraStyle(.menu)
        .commands { PointeCommands(model: model) }
    }
}

/// The menu bar's menus: every main action has a key (docs/design/parity.md, "Keys").
struct PointeCommands: Commands {
    let model: AppModel

    var body: some Commands {
        // A sheet over the window takes the window's commands: one asked for behind it opened nothing, or opened hidden.
        let open = model.ready && !model.sheetUp
        CommandGroup(replacing: .appInfo) {
            Button("About Pointe") { model.ask(.about) }.disabled(model.sheetUp)
        }
        CommandGroup(replacing: .appSettings) {
            Button("Settings…") { model.ask(.settings) }.keyboardShortcut(",").disabled(model.sheetUp)
        }
        CommandGroup(after: .appSettings) {
            Button(MacMenu.uninstall) { Task { await model.uninstallPointe() } }.disabled(model.session.isDemo || model.installRun != nil)
        }
        CommandGroup(replacing: .newItem) {
            Button("Open Pointe") { model.windows.showMain() }.keyboardShortcut("o")
            Button(MacMenu.newSession) { model.ask(.newSession) }.keyboardShortcut("n")
                .disabled(!open)
            Button(MacMenu.addSessions) { model.ask(.addSessions) }.keyboardShortcut("j", modifiers: [.command, .shift])
                .disabled(!open)
        }
        CommandMenu("Call") {
            Button(MacMenu.title(MacSession.connectLabel(phase: model.session.phase, needsVoice: model.session.needsVoice, keyLocked: model.session.keyLocked))) { Task { await model.toggleCall() } }
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(model.session.isDemo)
            Button(model.session.muted ? MacMenu.unmute : MacMenu.mute) { model.session.toggleMute() }
                .keyboardShortcut("a", modifiers: [.command, .shift])
                .disabled(!model.session.live || model.session.pushToTalk)
            Button(MacMenu.title(model.session.dumpLabel)) { model.ask(.brainDump) }
                .keyboardShortcut("b")
                .disabled(!model.session.live || model.sheetUp)
            Button(MacMenu.type) { model.ask(.type) }.keyboardShortcut("t").disabled(!open)
            // A direct conversation with an agent (docs/features/direct-conversation.md): the menu bar item has the same.
            if !model.session.agents.isEmpty {
                Menu(MacMenu.talkTo) {
                    ForEach(model.session.agents, id: \.self) { name in
                        Button(name) { model.talk(to: name) }.disabled(model.session.talkingTo == name)
                    }
                }
                .disabled(!open)
            }
            Divider()
            Button(MacMenu.approve) { model.ask(.approve) }.keyboardShortcut("y").disabled(!open || model.session.waiting.isEmpty)
            Button(MacMenu.deny) { model.ask(.deny) }.keyboardShortcut("d").disabled(!open || model.session.waiting.isEmpty)
            Divider()
            Button(MacMenu.sessions) { model.ask(.sessions) }.keyboardShortcut("s", modifiers: [.command, .shift]).disabled(!open)
            if model.session.meetingShown {  // Settings, Labs
                Button(MacMenu.meeting) { model.ask(.meeting) }.keyboardShortcut("m", modifiers: [.command, .shift]).disabled(!open)
            }
            Button(MacMenu.briefing) { model.ask(.briefing) }.keyboardShortcut("b", modifiers: [.command, .shift]).disabled(!open)
            Button(MacMenu.nightShift) { model.ask(.nightShift) }.keyboardShortcut("n", modifiers: [.command, .shift]).disabled(!open)
            Button(MacMenu.sideChat) { model.ask(.sideChat) }.disabled(!open)
            Button(MacMenu.stopSideChat) { model.ask(.stopSideChat) }.disabled(!open || !model.session.sideChatOn)
            Button(MacMenu.machines) { model.ask(.machines) }.disabled(!open)
            Button(MacMenu.phone) { model.ask(.phone) }.disabled(!open || model.session.isDemo)
            Divider()
            Button(MacMenu.title(MacCopy.openPage)) { model.openPage() }.keyboardShortcut("p", modifiers: [.command, .shift])
                .disabled(model.daemon != .running)
        }
        // Quick settings (QuickSettings.swift), the chips of the title strip with keys: ⌘1–⌘4 reply length, ⌥⌘1–⌥⌘8 this
        // Mac's speaking speed, ⇧⌘K clean up my words. None of these keys was taken.
        CommandMenu(MacMenu.voice) {
            let session = model.session
            let quick = model.ready && session.quickAvailable
            Section(QuickMenu.length) {
                ForEach(Array(QuickMenu.levels.enumerated()), id: \.offset) { index, level in
                    Toggle(level.name, isOn: Binding(get: { session.quickLength == level.value },
                                                     set: { if $0 { session.setQuick(.length(level.value)) } }))
                        .keyboardShortcut(KeyEquivalent(Character("\(index + 1)")), modifiers: .command)
                }
            }
            .disabled(!quick)
            if session.quickSpeedShown {
                Section(QuickMenu.speed) {
                    ForEach(Array(QuickMenu.speeds.enumerated()), id: \.offset) { index, speed in
                        Toggle(speed.name, isOn: Binding(get: { abs(session.quickSpeed - speed.value) < 0.01 },
                                                         set: { if $0 { session.setQuick(.speed(speed.value)) } }))
                            .keyboardShortcut(KeyEquivalent(Character("\(index + 1)")), modifiers: [.command, .option])
                    }
                }
                .disabled(!quick)
            }
            Divider()
            Toggle(MacMenu.title(QuickMenu.polish), isOn: Binding(get: { session.quickPolish }, set: { session.setQuick(.polish($0)) }))
                .keyboardShortcut("k", modifiers: [.command, .shift])
                .disabled(!model.ready)
            if let whisper = session.quickWhisper {
                Toggle(QuickMenu.whisper, isOn: Binding(get: { whisper }, set: { session.setQuick(.whisper($0)) }))
                    .disabled(!model.ready)
            }
        }
        CommandGroup(replacing: .help) {  // macOS's own item looked for a help book the app does not have
            Button(MacMenu.help) { NSWorkspace.shared.open(MacMenu.helpURL) }.keyboardShortcut("?")
        }
    }
}

/// The menus' own words: each names the sheet it opens by that sheet's title.
enum MacMenu {
    static let newSession = "New Session"
    static let addSessions = "Add Sessions"
    static let type = "Type Instead of Talking"
    /// The agents of this Mac, each a way into a direct conversation with it.
    static let talkTo = "Talk to an Agent"
    static func talkTo(_ name: String) -> String { MacMenu.title(DirectTalkCopy.talkTo(name)) }
    static let sessions = "Sessions and Mode"
    static let meeting = "Start a Meeting"
    static let briefing = "Briefing"
    static let nightShift = title(NightShiftCopy.title)
    /// The side chat's panel (its title, "Side chat"), and its Stop while one is on.
    static let sideChat = "Side Chat"
    static let stopSideChat = "Stop Side Chat"
    static let machines = "Machines"
    static let phone = "Pair a Phone…"
    /// The first waiting request's card, from the keyboard: Approve asks for Touch ID or the password, as its button does.
    static let approve = "Approve Request"
    static let deny = "Deny Request"
    static let mute = "Turn Mic Off"
    static let unmute = "Turn Mic On"
    static let help = "Pointe Help"
    static let voice = "Voice"
    /// `pointe uninstall`, from the app menu: its list first, one question, keys only on their own box.
    static let uninstall = "Uninstall Pointe…"
    /// Help → Pointe Help (⌘?): the Mac app's guide. Without it macOS said "Help isn't available for Pointe."
    static let helpURL = URL(string: "https://github.com/ballerine-io/pointe/blob/main/docs/mac-app.md")!

    /// A label shared with a button ("Hang up", "Open the page"), as a menu item: in title case, like every Mac menu.
    static func title(_ label: String) -> String {
        let minor: Set<String> = ["a", "an", "and", "as", "at", "but", "by", "for", "in", "of", "on", "or", "the", "to"]
        return label.split(separator: " ", omittingEmptySubsequences: false).enumerated().map { index, word in
            let w = String(word)
            if index > 0 && minor.contains(w.lowercased()) { return w.lowercased() }
            return w.prefix(1).uppercased() + w.dropFirst()
        }.joined(separator: " ")
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    /// As the host of its own unit tests the app does nothing by itself: no daemon is looked for, no key is read, no
    /// status is asked. A test builds what it needs.
    static let hostsTests = ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil

    private var menuWatch: [NSObjectProtocol] = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard !Self.hostsTests else { return }
        AppModel.shared.launch(openWindow: Self.opensWindow(asLoginItem: Self.launchedAsLoginItem))
        // The inbox's "Done since" counts from the last time the menu closed; it is read again as the menu opens.
        menuWatch = InboxLook.watch(marker: MenuContent.bubble, opened: { AppModel.shared.session.inboxOpened() },
                                    closed: { AppModel.shared.session.inboxLooked() })
    }

    /// A launch the person made opens the window, so the app is always in reach: the menu bar item can sit behind the
    /// notch, and the bubble shows only on a call. A launch at login stays in the menu bar.
    static func opensWindow(asLoginItem: Bool) -> Bool { !asLoginItem }

    /// macOS marks the open-application event of a login item's launch.
    static var launchedAsLoginItem: Bool {
        guard let event = NSAppleEventManager.shared().currentAppleEvent, event.eventID == kAEOpenApplication else { return false }
        return event.paramDescriptor(forKeyword: keyAEPropData)?.enumCodeValue == keyAELaunchedAsLogInItem
    }

    /// Clicking the app in Finder or the Dock again opens the window: the menu bar item may be hidden behind a notch.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        AppModel.shared.windows.showMain()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    /// Quitting (⌘Q, log out, restart) with a call up waits until the daemon is told, briefly: once AppKit is in
    /// applicationWillTerminate the app exits before a request can leave, and the daemon holds the call for its grace.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard !Self.hostsTests, AppModel.shared.session.phase != .off, !AppModel.shared.session.isDemo else { return .terminateNow }
        Task { @MainActor in
            await AppModel.shared.session.hangUpBeforeQuit()
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }

    /// What is left on the way out (a call the wait above did not end): its socket closes.
    func applicationWillTerminate(_ notification: Notification) {
        guard !Self.hostsTests else { return }
        AppModel.shared.session.hangUp()
    }
}

/// The menu bar item: the small Chorus mark in the menu bar's one ink (dimmed with no call), and the state beside it:
/// a microphone while talking, the number of sessions that wait. Never colour alone, and the mark is never redrawn.
struct MenuBarLabel: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let session = model.session
        let glyph = session.glyph
        HStack(spacing: 3) {
            Image(Self.image(glyph))
            if glyph == .talking { Image(systemName: "mic.fill") }
            if glyph == .thinking { Image(systemName: BubbleRule.thinkingGlyph) }  // never by the mark's strength alone
            if glyph == .needsYou { Text("\(session.needCount)").monospacedDigit() }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(MacCopy.appName): \(session.menuTitle)")
        .help(session.menuTitle)
    }

    static func image(_ glyph: MacSession.Glyph) -> String {
        switch glyph {
        case .down, .off: "MenuOff"
        case .live, .talking, .speaking, .thinking, .needsYou: "MenuLive"
        }
    }
}

/// The menu: the state, the call, who needs you, and the ways in.
struct MenuContent: View {
    /// An item only this menu has: how the app tells it apart from its own menus as it opens and closes (InboxLook).
    static let bubble = "Show Call Bubble During Calls"
    @Environment(AppModel.self) private var model

    var body: some View {
        let session = model.session
        let inbox = model.ready && session.reachable
        let call = session.phase != .off
        Text(session.menuTitle)
        if let note = model.versionNote { Text(note.line) }
        // The inbox (docs/features/inbox.md): with no call up it comes first, with Deny and Approve; during a call the
        // window's card owns the answer, and the inbox comes after the call's controls, without them.
        if inbox, !call {
            Divider()
            InboxMenu(session: session) { model.showMain(saying: $0) }
        }
        Divider()
        Button(MacMenu.title(MacSession.connectLabel(phase: session.phase, needsVoice: session.needsVoice, keyLocked: session.keyLocked))) { Task { await model.toggleCall() } }
            .disabled(model.daemon == .node || model.daemon == .noPlugin || model.daemon == .squatter || session.isDemo)
        if session.live {
            Button(MacMenu.title(session.dumpLabel)) { model.ask(.brainDump) }
        }
        if !session.agents.isEmpty, model.ready {  // straight into a conversation with an agent, from any app
            Divider()
            ForEach(session.agents, id: \.self) { name in
                Button(MacMenu.talkTo(name)) { model.talk(to: name) }.disabled(session.talkingTo == name)
            }
        }
        if inbox, call {
            Divider()
            InboxMenu(session: session, answers: false) { model.showMain(saying: $0) }
        }
        Divider()
        Button("Open Pointe") { model.windows.showMain() }.keyboardShortcut("o")
        Button(MacMenu.newSession) { model.ask(.newSession) }.disabled(!model.ready || model.sheetUp)  // as the app menu's
        Toggle(MenuContent.bubble, isOn: Binding(get: { model.bubbleOn }, set: { model.bubbleOn = $0 }))
        Button("Settings…") { model.ask(.settings) }.keyboardShortcut(",").disabled(model.sheetUp)
        Divider()
        Button("Quit Pointe") { NSApp.terminate(nil) }.keyboardShortcut("q")
    }
}
