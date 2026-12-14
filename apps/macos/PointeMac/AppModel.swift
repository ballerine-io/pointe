import AppKit
import Observation
import OSLog
import PointeKit
import PointeMacKit
import PointeUI

enum Log {
    static let subsystem = "io.ballerine.pointe.mac"
}

/// Where to reach the daemon, once the locator has checked that the listener is the daemon. Empty until then, and
/// emptied the moment a request cannot connect: the page key is never sent to a port that was not just verified.
final class EndpointBox: @unchecked Sendable {
    private let lock = NSLock()
    private var value: DaemonEndpoint?

    var endpoint: DaemonEndpoint? { lock.withLock { value } }
    func set(_ endpoint: DaemonEndpoint?) { lock.withLock { value = endpoint } }
}

/// The Mac app's shell: the daemon on this Mac (found, checked, started), and what belongs to this Mac alone (the
/// shortcut, the bubble, start at login, the keys' presence). The call and every screen are the shared module's
/// (`MacSession`, `PointeMacRoot`): the same ones the iPhone app draws (docs/design/parity.md).
@MainActor @Observable
final class AppModel {
    enum DaemonPhase: Equatable {
        case checking, noPlugin, node, stopped, squatter, starting, running
        case failed(String)
    }

    static let shared = AppModel()

    let session: MacSession
    let appVersion: String
    /// CFBundleVersion: "<n>.dev.<sha>" for a build from a checkout (apps.py, apps/macos/build.sh).
    let appBuild: String?

    private(set) var daemon: DaemonPhase = .checking
    /// The first look for the daemon has answered. Before it the window shows neither the call screen nor the setup
    /// guide: at every launch the guide flashed "Step 1 of 4" and read the Keychain for each key, then made way.
    private(set) var located = false
    private(set) var plugin: PluginInstall?
    private(set) var keys: [Vendor: Bool] = [:]
    /// Saved keys their vendor refused, as Pointe remembers them (`refused.json`).
    private(set) var refusedKeys: Set<Vendor> = []
    private(set) var keyNote: String?
    private(set) var setupID: String?
    private(set) var setupBusy = false
    private(set) var loginItem = false
    private(set) var loginNote: String?
    /// Keep Pointe running (`KeepRunning`): launchd starts Pointe at login and when it dies.
    private(set) var keepRunning: KeepRunning.Status = .notRegistered
    private(set) var keepRunningNote: String?
    /// The one-time line after the app turned it on by itself; gone once dismissed.
    private(set) var keepRunningNotice = false
    @ObservationIgnored private var keepRunningApplied = false
    /// A demo's switch: it moves, this Mac's launch agents do not.
    private var demoKeepRunning = false
    /// The shortcut arrived since Settings asked for it: proof that nothing else owns it.
    private(set) var shortcutSeen = false
    private(set) var shortcutNote: String?
    /// The folders a new session may start in (the daemon's setting, changed at the Mac only); nil until it answered.
    private(set) var folders: [String]?
    private(set) var foldersNote: String?

    var shortcut: Shortcut? { didSet { Shortcut.store(shortcut, in: defaults); registerShortcut(); registerSkipShortcut() } }
    /// The key that skips what Pointe is saying, from any app (docs/features/skip.md).
    var skipShortcut: Shortcut? {
        didSet {
            Shortcut.store(skipShortcut, .skip, in: defaults)
            registerSkipShortcut()
            if shortcut != nil, hotKey.registered == nil { registerShortcut() }  // a talk shortcut the old skip held is free now
        }
    }
    private(set) var skipNote: String?
    /// What play/pause does during a call: Mute Pointe, Skip or Nothing (AirPods.swift). Taken only while a call is up.
    var playPause: PlayPause {
        didSet {
            if !session.isDemo { PlayPause.store(playPause, defaults) }
            session.syncPresses(playPause)
        }
    }
    /// "Show the call bubble during calls": on a call, and with none when pinned (`BubbleRule.shows`). A demo keeps
    /// none of these.
    var bubbleOn: Bool { didSet { remember(bubbleOn, Keys.bubble); syncBubble() } }
    /// Pinning a bubble that is switched off switches it on: nothing can be kept on screen that never shows.
    var bubblePinned: Bool {
        didSet {
            remember(bubblePinned, Keys.bubblePinned)
            if bubblePinned, !bubbleOn { bubbleOn = true } else { syncBubble() }
        }
    }
    /// The bubble as a small pill; hovering or clicking it shows the whole bubble (`bubbleExpanded`) until the mouse leaves.
    var bubbleSmall: Bool { didSet { remember(bubbleSmall, Keys.bubbleSmall); syncBubble() } }
    var bubbleExpanded = false { didSet { syncBubble() } }

    enum Keys {
        static let bubble = "pointe.bubble"
        static let bubblePinned = "pointe.bubble.pinned"
        static let bubbleSmall = "pointe.bubble.small"
    }

    let windows = Windows()
    private let defaults = UserDefaults.standard
    private let locator = DaemonLocator()
    private let box = EndpointBox()
    private let hotKey = HotKey(id: 1)
    private let skipKey = HotKey(id: 2)
    private var watcher: Task<Void, Never>?
    private var themeObserver: NSObjectProtocol?
    /// A call the person placed and that has not started yet: if it ends with a reason, the window opens on it.
    @ObservationIgnored private var dialing = false
    @ObservationIgnored private var launched = false

    private init() {
        appVersion = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0"
        appBuild = Bundle.main.infoDictionary?["CFBundleVersion"] as? String
        let box = box
        session = MacSession(daemon: LocalDaemon(endpoint: { box.endpoint }, lost: { box.set(nil) }))
        shortcut = Shortcut.stored(in: defaults)
        skipShortcut = Shortcut.stored(.skip, in: defaults)
        playPause = PlayPause.stored(defaults)
        bubbleOn = defaults.bool(forKey: Keys.bubble)
        bubblePinned = defaults.bool(forKey: Keys.bubblePinned)
        bubbleSmall = defaults.bool(forKey: Keys.bubbleSmall)
        if session.isDemo { daemon = .running }  // a demo given at launch: nothing is looked for on this Mac
    }

    /// Restart, from Settings: the daemon is down for a moment, by the person's own hand.
    private(set) var restarting = false

    /// Pointe answered in this launch: from then on a stop keeps the call screen, with `stoppedLine` over it.
    private(set) var ran = false

    /// The call screen shows: Pointe runs on this Mac (or is being restarted from here, or stopped after it ran in this
    /// launch), or a demo is on. Otherwise the window is the setup guide. A restart that swapped in the whole checklist
    /// read as if setup had been lost; a crash did the same, with the call still redialling.
    var ready: Bool { Self.showsCall(daemon: daemon, restarting: restarting, demo: session.isDemo, live: session.live, ran: ran) }

    /// Launched, and the first look has not answered yet: the window is the brand's empty stage.
    var undecided: Bool { !ready && daemon == .checking && !located }

    static func showsCall(daemon: DaemonPhase, restarting: Bool, demo: Bool, live: Bool, ran: Bool = false) -> Bool {
        let down = daemon == .starting || daemon == .stopped || daemon == .checking
        if case .failed = daemon, ran { return true }
        return daemon == .running || demo || live || (restarting && down) || (ran && down)
    }

    /// The line over the call screen while Pointe that ran in this launch is down; nil while it runs. The app starts nothing
    /// by itself: it cannot tell a crash from pointe stop, a restart or an update in a terminal, and Keep Pointe running
    /// (launchd) starts a crashed one again.
    static func stoppedLine(_ phase: DaemonPhase) -> String? {
        switch phase {
        case .running, .noPlugin, .node, .squatter: nil
        case .starting, .checking: MacCopy.starting
        case .stopped: MacCopy.daemonDown
        case .failed(let why): "Pointe did not start: \(why)"
        }
    }

    /// Over the call screen: what became of Pointe after it ran here, while it is down and not being restarted from here.
    var stoppedNote: String? { ran && !restarting ? Self.stoppedLine(daemon) : nil }

    /// A line over the window from the menu bar's inbox: why an answer or a switch from it did not happen, which the menu
    /// said only while it was open. Gone when dismissed, or with the next one.
    private(set) var windowNote: String?

    /// The window forward, saying `note` over it when there is one.
    func showMain(saying note: String?) {
        if let note { windowNote = note }
        windows.showMain()
    }

    func dismissWindowNote() { windowNote = nil }

    /// The daemon's log in Console (`daemon.log` in the state folder): why a start failed or Pointe stopped.
    func showLog() {
        let log = locator.paths.log
        if FileManager.default.fileExists(atPath: log.path) { NSWorkspace.shared.open(log) }
        else { NSWorkspace.shared.activateFileViewerSelecting([locator.paths.stateDir]) }
    }

    // MARK: launch

    /// `openWindow`: the person opened the app (not macOS at login), so the window comes up: the menu bar item may be
    /// hidden behind the notch, and the bubble shows only on a call.
    func launch(openWindow: Bool) {
        PointeBoot.start()
        applyTheme()
        themeObserver = NotificationCenter.default.addObserver(forName: UserDefaults.didChangeNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.applyTheme() }
        }
        let launchedForDemo = session.isDemo
        loginItem = !launchedForDemo && LoginItem.isOn
        if !launchedForDemo, Self.preview == nil {
            keepRunning = DaemonAgent.status
            keepRunningNotice = defaults.bool(forKey: KeepRunning.noticeKey)
        }
        session.alerts(isFront: { [windows] in windows.mainIsFront }, opened: { [windows] in windows.showMain() })
        hotKey.onDown = { [weak self] in self?.shortcutDown() }
        hotKey.onUp = { [weak self] in self?.session.talkUp() }
        skipKey.onDown = { [weak self] in self?.session.skip() }
        registerShortcut()
        registerSkipShortcut()
        if Self.preview != nil {
            showPreview()
        } else {
            if !launchedForDemo { watcher = Task { [weak self] in await self?.watch() } }
            session.start()
        }
        launched = true
        watchCall()
        if openWindow || UserDefaults.standard.bool(forKey: "PointeOpenWindow") { windows.showMain() }
    }

    private func remember(_ value: Bool, _ key: String) {
        if !session.isDemo { defaults.set(value, forKey: key) }
    }

    /// The talk mode as the bubble and the window say it: "Always on", or "Hold ⌥Space" in push to talk.
    var talkMode: String {
        BubbleRule.talkMode(pushToTalk: session.pushToTalk, addressed: session.addressed, hold: session.holdToTalk, shortcut: shortcutNote == nil ? shortcut?.display : nil)
    }

    /// The bubble's talk line: in Always on, what the talk key does ("⌃⌥Space: mic on/off").
    var bubbleMode: String {
        BubbleRule.bubbleMode(pushToTalk: session.pushToTalk, addressed: session.addressed, hold: session.holdToTalk, shortcut: shortcutNote == nil ? shortcut?.display : nil)
    }

    /// Keeps the bubble and the window in step with the call: the bubble shows or hides, a call the person placed that
    /// ended with a reason opens the window on that reason, and play/pause is Pointe's only while the call is up.
    private func watchCall() {
        withObservationTracking {
            syncBubble()
            settleDial()
            session.syncPresses(playPause)
        } onChange: { [weak self] in
            Task { @MainActor in self?.watchCall() }
        }
    }

    /// At once on the person's own change, so the panel's size and its content change together.
    private func syncBubble() {
        guard launched else { return }
        windows.setBubble(BubbleRule.shows(on: bubbleOn, pinned: bubblePinned, phase: session.phase), small: bubbleSmall && !bubbleExpanded)
    }

    private func settleDial() {
        guard dialing, let failed = BubbleRule.failedDial(phase: session.phase, problem: session.callProblem) else { return }
        dialing = false
        if failed, !windows.mainIsFront { windows.showMain() }
    }

    // MARK: the daemon on this Mac

    /// While the daemon is not verified or does not answer: find it, check who listens, read the key again. Each look
    /// runs lsof and pgrep: while nothing changes the looks space out to `Self.lookAtMost`, and a daemon that answers
    /// starts them over. The app's own Start, Install and Restart look at once.
    private func watch() async {
        var wait = Self.lookFirst
        while !Task.isCancelled {
            if box.endpoint == nil || (session.onThisMac && !session.reachable) {  // a paired machine's refusal is not this Mac's
                await locate()
                try? await Task.sleep(for: wait)
                wait = Self.nextLook(after: wait)
            } else {
                wait = Self.lookFirst
                try? await Task.sleep(for: Self.lookFirst)
            }
        }
    }

    static let lookFirst = Duration.seconds(1)
    static let lookAtMost = Duration.seconds(30)
    static func nextLook(after wait: Duration) -> Duration { min(wait * 2, lookAtMost) }

    func locate() async {
        defer { if !located { located = true } }
        let locator = locator
        let found = await Task.detached { locator.plugin() }.value
        if found != plugin {
            plugin = found
            keepRunningApplied = false  // installed or updated meanwhile: the copy found now may be able to serve
        }
        applyKeepRunningDefault()
        guard daemon != .starting else { return }
        do {
            box.set(try await locator.endpoint())
            if daemon != .running { refusedKeys = locator.refusedKeys() }  // a key fixed meanwhile is no longer said refused
            set(.running)
            ran = true
        } catch LocatorError.node {
            box.set(nil); set(.node)
        } catch LocatorError.squatter {
            box.set(nil); set(.squatter)
        } catch {
            box.set(nil)
            if case .failed = daemon { return }  // keep the reason on screen until the next try
            set(plugin == nil ? .noPlugin : .stopped)
        }
    }

    private func set(_ phase: DaemonPhase) {
        if daemon != phase { daemon = phase }
    }

    /// Starts the daemon through the plugin's own `voice-daemon ensure`. The first run downloads, so this can take a while.
    func startDaemon() async {
        guard let plugin = commandPlugin, daemon != .starting else { return }
        daemon = .starting
        do {
            try await locator.ensure(plugin)
            daemon = .checking
        } catch LocatorError.startFailed(let why) {
            daemon = .failed(why)
            return
        } catch {
            daemon = .failed(error.localizedDescription)
            return
        }
        await locate()
        await session.refresh()
    }

    var daemonLine: String { Self.stateLine(daemon, build: session.daemonBuild) }

    /// Settings' State: a running Pointe by its build ("Running, version 0.12.6+gabc1234"), so a checkout, main and the
    /// release, which share a version, can be told apart.
    static func stateLine(_ phase: DaemonPhase, build: String?) -> String {
        switch phase {
        case .checking: "Looking for Pointe on this Mac…"
        case .noPlugin: MacCopy.noPlugin
        case .node: MacCopy.node
        case .stopped: MacCopy.daemonDown
        case .squatter: MacCopy.squatter
        case .starting: MacCopy.starting
        case .running: build.map { "Running, version \($0)" } ?? "Running"
        case .failed(let why): why
        }
    }

    /// Settings' Plugin row: the copy this app starts and restarts, and where it is.
    static func pluginLine(root: URL, version: String, home: URL = FileManager.default.homeDirectoryForCurrentUser) -> String {
        "version \(version), in \(shortPath(root, home: home))"
    }

    /// A folder as Settings says it: under the home folder with "~".
    static func shortPath(_ url: URL, home: URL = FileManager.default.homeDirectoryForCurrentUser) -> String {
        let path = url.standardizedFileURL.path, mine = home.standardizedFileURL.path
        return path.hasPrefix(mine + "/") ? "~" + path.dropFirst(mine.count) : path
    }

    /// The copy a start, restart, key or setup runs: the one that runs (a checkout stays a checkout), else the installed
    /// one. Nil with no Pointe at all.
    var commandPlugin: PluginInstall? { plugin == nil ? nil : locator.commandCopy() ?? plugin }

    /// The folder the running Pointe started from: a checkout can run while the app would start the installed copy.
    var runningFrom: String? { daemon == .running ? locator.runningRoot().map { Self.shortPath($0) } : nil }

    /// "Pointe on this Mac is 1.14.8; this app is 1.15.0", and how to bring the older side up; nil when they agree.
    var versionNote: (line: String, fix: String)? { VersionCheck.note(app: appVersion, daemon: session.daemonVersion) }

    var pageURL: URL { DaemonEndpoint(port: locator.paths.port, credential: .token("")).pageURL }

    /// The page, opened the way `bin/voice-open` does, so the browser has its own key; at `anchor` ("memory") when given.
    /// A page that did not open says why.
    func openPage(anchor: String? = nil) {
        guard let plugin else {
            var url = URLComponents(url: pageURL, resolvingAgainstBaseURL: false)
            url?.fragment = anchor
            NSWorkspace.shared.open(url?.url ?? pageURL)
            return
        }
        let locator = locator
        Task {
            let opened: (ok: Bool, line: String)
            do { opened = try await Task.detached { try await locator.openPage(plugin, anchor: anchor) }.value }  // through the runner: started disclaimed
            catch { opened = (false, error.localizedDescription) }
            guard !opened.ok else { return }
            windows.activate()
            let alert = NSAlert()
            alert.messageText = MacCopy.pageNotOpened
            alert.informativeText = opened.line
            alert.runModal()
        }
    }

    // MARK: installing Pointe (install.sh, built into the app)

    struct InstallRun: Equatable {
        var fraction: Double
        var line: String
        var slow: Bool
    }

    private let installer = Installer()
    /// While install.sh runs: how far, and its last step in words.
    private(set) var installRun: InstallRun?
    private(set) var installProblem: String?
    /// "Also add Pointe to Claude Code", ticked by default: install.sh adds the plugin when Claude Code is here.
    var installClaudePlugin = true
    /// Claude Code and Pointe's plugin on this Mac; `.unknown` until the installed copy is asked.
    private(set) var claudeCode: ClaudeCodeState = .unknown
    private(set) var claudeCodeNote: String?
    private(set) var claudeCodeBusy = false

    /// A released app installs its own version, checked; a build between releases, or one from a checkout, has no
    /// release to install.
    var canInstall: Bool { Self.preview != nil || (!session.isDemo && installer.canInstall(appVersion: appVersion, build: appBuild)) }

    /// `-PointeSetupPreview fresh|installing|setup|key`, Debug builds only: the setup guide in that state, for
    /// screenshots and apps/macos/e2e/smoke.py. Nothing is looked for, installed, started or read from the Keychain.
    static var preview: String? {
        #if DEBUG
        UserDefaults.standard.string(forKey: "PointeSetupPreview")
        #else
        nil
        #endif
    }

    private func showPreview() {
        daemon = .noPlugin
        keys = Dictionary(uniqueKeysWithValues: Vendor.allCases.map { ($0, false) })
        switch Self.preview {
        case "installing":
            installRun = InstallRun(fraction: 0.42, line: "Installing Pointe's Python: about 180 MB the first time, under a minute on a fast connection…", slow: false)
        case "setup", "key":
            let root = FileManager.default.temporaryDirectory.appendingPathComponent("pointe-preview/\(appVersion)")
            try? FileManager.default.createDirectory(at: root.appendingPathComponent(".claude-plugin"), withIntermediateDirectories: true)
            try? FileManager.default.createDirectory(at: root.appendingPathComponent("bin"), withIntermediateDirectories: true)
            try? #"{"name": "pointe", "version": "\#(appVersion)"}"#.write(to: root.appendingPathComponent(".claude-plugin/plugin.json"), atomically: true, encoding: .utf8)
            FileManager.default.createFile(atPath: root.appendingPathComponent("bin/voice-daemon").path, contents: Data("#!/bin/sh\nexit 1\n".utf8), attributes: [.posixPermissions: 0o755])
            FileManager.default.createFile(atPath: root.appendingPathComponent(".pointe-install").path, contents: Data())
            plugin = PluginInstall(root: root)
            daemon = .stopped
            if Self.preview == "key" { setupID = "free" }
        default: break
        }
    }

    /// The standalone install is older than this app, which can bring it to its own version (`pointe update` still
    /// works too). The Claude Code plugin updates through Claude Code: the app never puts a second copy beside it.
    var canUpdate: Bool {
        guard let plugin, plugin.isStandalone, VersionCheck.compare(app: appVersion, daemon: plugin.version) == .daemonOlder else { return false }
        return canInstall
    }

    /// Installs Pointe, or updates the standalone install, with install.sh: the app's own version, checked against the
    /// SHA-256 pinned in the script, which is itself checked against the hash built into the app. install.sh restarts
    /// a Pointe that ran from the folder it replaces.
    func installPointe() async {
        guard Self.preview == nil, installRun == nil, plugin == nil || canUpdate else { return }
        installProblem = nil
        installRun = InstallRun(fraction: 0.01, line: "Starting…", slow: false)
        let creep = Task { [weak self] in  // the Python packages take a minute: the bar moves while they download
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                guard let self, var run = self.installRun, run.slow else { continue }
                run.fraction += (0.92 - run.fraction) * 0.04
                self.installRun = run
            }
        }
        defer { creep.cancel() }
        do {
            try await installer.install(appVersion: appVersion, build: appBuild, environment: locator.scriptEnvironment(),
                                        claudePlugin: installClaudePlugin) { step in
                Task { @MainActor [weak self] in
                    guard let self, let run = self.installRun else { return }
                    self.installRun = InstallRun(fraction: max(run.fraction, step.fraction), line: step.line, slow: step.slow)
                }
            }
        } catch let problem as Installer.Problem {
            installProblem = problem.line
        } catch {
            installProblem = error.localizedDescription
        }
        installRun = nil
        await locate()
        await refreshClaudeCode()
    }

    // MARK: Claude Code (bin/pointe-claude-plugin)

    /// Asks the installed copy whether Claude Code has Pointe's plugin. Its sessions join and are approved by voice
    /// only through the plugin's command and hooks.
    func refreshClaudeCode() async {
        guard Self.preview == nil, !session.isDemo, let plugin else { return }
        let now = await locator.claudeCode(plugin)
        claudeCodeNote = now.keeps(claudeCodeNote, from: claudeCode)
        claudeCode = now
    }

    /// One click: the installed copy's script adds the plugin, or updates an older one.
    func addClaudeCode() async {
        guard let plugin, !claudeCodeBusy else { return }
        claudeCodeBusy = true
        claudeCodeNote = "Adding Pointe to Claude Code…"
        let added = await locator.addToClaudeCode(plugin)
        claudeCodeNote = added.line
        claudeCodeBusy = false
        await locate()
        await refreshClaudeCode()
    }

    // MARK: uninstalling (pointe uninstall)

    /// Pointe → Uninstall Pointe…: `pointe uninstall`'s own list, one question (and the keys only on their own box),
    /// then `pointe uninstall --yes`. The app quits once its own copy is gone.
    func uninstallPointe() async {
        windows.activate()
        guard let plugin else {
            let alert = NSAlert()
            alert.messageText = "Pointe is not installed on this Mac."
            alert.informativeText = "To remove this app too, move it to the Trash."
            alert.runModal()
            return
        }
        let listed = (try? await locator.uninstall(plugin, ["--dry-run"]))?.output ?? ""
        let items = listed.split(separator: "\n").filter { $0.hasPrefix("  - ") }.map { "• " + $0.dropFirst(4) }
        let alert = NSAlert()
        alert.messageText = "Uninstall Pointe?"
        alert.informativeText = "This removes:\n\(items.joined(separator: "\n"))\n\nuv stays: other tools use it. The same as pointe uninstall in a terminal."
        let keys = NSButton(checkboxWithTitle: "Also delete Pointe's keys from the Keychain", target: nil, action: nil)
        alert.accessoryView = keys
        alert.addButton(withTitle: "Uninstall").hasDestructiveAction = true
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        session.hangUp()
        if keepRunning != .notRegistered, keepRunning != .notFound { _ = DaemonAgent.set(false) }  // launchd would find nothing to run
        let result = try? await locator.uninstall(plugin, ["--yes"] + (keys.state == .on ? ["--delete-keys"] : []))
        let done = NSAlert()
        done.messageText = result?.status == 0 ? "Pointe is removed." : "Some items were not removed."
        let failed = (result?.output ?? "").split(separator: "\n").filter { $0.contains("failed") }.joined(separator: "\n")
        done.informativeText = result.map { failed.isEmpty ? DaemonLocator.lastLines($0.output, 1) : failed } ?? "pointe uninstall did not run."
        done.runModal()
        if !FileManager.default.fileExists(atPath: Bundle.main.bundlePath) { NSApp.terminate(nil) }
        await locate()
    }

    // MARK: keys (never read: only whether one is there)

    @discardableResult
    func refreshKeys() -> Task<Void, Never>? {
        if Self.preview != nil { return nil }
        guard !session.isDemo else { keys = [.gemini: true, .anthropic: true, .soniox: true, .elevenlabs: false, .openai: false]; setupID = "two"; return nil }
        setupID = locator.chosenSetup()
        refusedKeys = locator.refusedKeys()
        return Task {
            let found = await Task.detached { Dictionary(uniqueKeysWithValues: Vendor.allCases.map { ($0, KeychainPresence.has($0)) }) }.value
            keys = found
        }
    }

    /// Which roles the Keychain's keys fill under the chosen setup; nil until the first look.
    var keyPlan: KeyPlan? {
        keys.isEmpty ? nil : KeyPlan(present: Set(keys.filter(\.value).map(\.key)), setup: SetupChoice.named(setupID), refused: refusedKeys)
    }

    /// After Add…, one tiny live call says whether the saved key works (`pointe key check`): the app never sees the key.
    /// Fix the key on a refused key's row is this too: `pointe key` says whether the key was saved, so the call is hung up
    /// only when Pointe did restart on it.
    func addKey(_ vendor: Vendor) async {
        guard let plugin = commandPlugin else { keyNote = MacCopy.noPlugin; return }
        let said = await Self.restarting(callUp: session.callUp, ask: confirmEndingCall, run: { duringCall in
            self.keyNote = "Paste the key in the window that opened. Pointe checks it, saves it and \(self.daemon == .running ? "restarts" : "starts")."
            // `pointe key` checks the key with one tiny call, asks again when it is refused, and restarts a running Pointe on it.
            return await self.restartingAround {
                do { return try await self.locator.addKey(vendor, plugin: plugin, duringCall: duringCall) }
                catch { return (false, "The key window did not open: \(error.localizedDescription)") }
            }
        }, hangUp: session.hangUp)
        guard let said else { return }
        keyNote = said.line
        await keysChanged()
    }

    /// The keys are read again; once they are enough and Pointe is stopped it starts (`pointe key` and `pointe setup`
    /// restart only a running one), so the setup guide's last press is Connect.
    private func keysChanged() async {
        await refreshKeys()?.value
        if !session.isDemo, keyPlan?.ready == true, daemon == .stopped { await startDaemon() }
    }

    /// `pointe setup <id>`: the daemon uses exactly that setup's vendors. A running one restarts on it in the same
    /// command (`--restart`), which keeps the setup before when the restart is refused.
    func chooseSetup(_ id: String) async {
        guard let plugin = commandPlugin else { keyNote = MacCopy.noPlugin; return }
        let restart = daemon == .running
        let said = await Self.restarting(callUp: restart && session.callUp, ask: confirmEndingCall, run: { duringCall in
            self.setupBusy = true
            self.keyNote = Self.setupNote(id, restart: restart)
            return await self.restartingAround {
                do { return try await self.locator.chooseSetup(id, plugin: plugin, restart: restart, duringCall: duringCall) }
                catch { return (false, "The setup could not be saved: \(error.localizedDescription)") }
            }
        }, hangUp: session.hangUp)
        setupBusy = false
        guard let said else { return }
        keyNote = said.line
        setupID = locator.chosenSetup()
        await keysChanged()
    }

    /// What a setup switch is doing while it runs: a local setup downloads its models first, for minutes.
    static func setupNote(_ id: String, restart: Bool) -> String {
        let choice = SetupChoice.named(id)
        let name = choice?.name ?? id
        if choice?.local.isEmpty == false { return "Downloading the models \(name) runs on this Mac: this can take several minutes…" }
        return restart ? "Switching to \(name): Pointe restarts on it…" : "Saving \(name)…"
    }

    // MARK: a live call

    /// A key, a setup or Restart restarts Pointe, which ends a live call (this app's, the page's or a phone's): the person
    /// is asked first. False with no call, true once they said Continue, nil when they said Cancel.
    static func duringCall(callUp: Bool, ask: () -> Bool) -> Bool? {
        guard callUp else { return false }
        return ask() ? true : nil
    }

    /// Every command that restarts Pointe (a key, a setup, Restart, Keep Pointe running off) goes through here: asked
    /// first while a call is up, nothing on Cancel (nil). The call this app holds is hung up after a restart that worked,
    /// and only then, as the question said: its link would dial the new Pointe and begin a new call, while a refused
    /// restart leaves the call as it was.
    static func restarting(callUp: Bool, ask: () -> Bool, run: (Bool) async -> (ok: Bool, line: String),
                           hangUp: () -> Void) async -> (ok: Bool, line: String)? {
        guard let duringCall = duringCall(callUp: callUp, ask: ask) else { return nil }
        let done = await run(duringCall)
        if duringCall, done.ok { hangUp() }
        return done
    }

    private func confirmEndingCall() -> Bool {
        let alert = NSAlert()
        alert.messageText = MacCopy.endsCall
        alert.informativeText = MacCopy.endsCallWhy
        alert.addButton(withTitle: "Continue")
        alert.addButton(withTitle: "Cancel")
        return alert.runModal() == .alertFirstButtonReturn
    }

    /// Why Settings' Restart, or Keep Pointe running turned off, did not restart (pointe restart's own words); nil after
    /// one that did.
    private(set) var restartNote: String?

    /// Settings' Restart: `pointe restart`, which keeps a Pointe that could not start again running and says why. A live
    /// call ends only once the person said so; one this app cannot see (another machine's screen is up) the command
    /// refuses to end, in its own words.
    func restartAsked() async {
        guard let plugin = commandPlugin, daemon != .starting else { return }
        let said = await Self.restarting(callUp: session.callUp, ask: confirmEndingCall, run: { duringCall in
            await self.pointeRestart(plugin, duringCall: duringCall)
        }, hangUp: session.hangUp)
        guard said != nil else { return }
        await locate()
        await session.refresh()
    }

    private func pointeRestart(_ plugin: PluginInstall, duringCall: Bool) async -> (ok: Bool, line: String) {
        restartNote = nil
        let said: (ok: Bool, line: String) = await restartingAround {
            (try? await self.locator.restart(plugin, duringCall: duringCall)) ?? (false, "pointe restart did not run.")
        }
        restartNote = said.ok ? nil : said.line
        return said
    }

    /// While a command the person started here restarts Pointe: the call screen stays, with no "Pointe stopped" line.
    private func restartingAround<T>(_ work: () async -> T) async -> T {
        let was = restarting
        restarting = daemon == .running || was
        defer { restarting = was }
        return await work()
    }

    // MARK: where a new session may start

    func loadFolders() async {
        guard !session.isDemo else { folders = ["/Users/dana/work/shop"]; return }
        if let fresh = await session.sessionFolders() { folders = fresh }
    }

    func setFolders(_ paths: [String]) async {
        foldersNote = await session.setSessionFolders(paths)
        await loadFolders()
    }

    // MARK: the call

    /// From the bubble, the menu or ⌘↩. A call that does not start never fails silently: the window opens on Connect's
    /// reason and fix (`settleDial`).
    func toggleCall() async {
        if session.needsVoice { windows.showMain() }  // Add a voice: the window says what happens next
        dialing = session.phase == .off && !session.needsVoice
        if !session.live, daemon == .stopped { await startDaemon() }
        await session.toggleCall()
        settleDial()
    }

    /// Settings or About while the window is the setup guide: it hosts them itself, as it has no call screen.
    var setupSheet: MacSetupSheet?

    /// From a menu or a key: the sheet is the window's, so the window comes first.
    func ask(_ command: MacSession.Command) {
        windows.showMain()
        if ready { session.ask(command) } else { setupSheet = MacSetupSheet(command) }
    }

    /// "Talk to <agent>" from the menu bar item or the Call menu: the window first, then the conversation.
    func talk(to agent: String) {
        windows.showMain()
        if ready { session.talk(to: agent) }
    }

    /// A sheet is over the main window (`Windows`): the menus' commands for the window wait until it closes.
    var sheetUp = false

    /// The setup guide has no call screen to open a sheet from: Settings and About open over the guide instead.
    static func setupAnswers(_ command: MacSession.Command) -> Bool { MacSetupSheet(command) != nil }

    func openMicrophoneSettings() {
        SystemSettings.openMicrophone()
    }

    // MARK: the shortcut

    /// Each shortcut is checked against the other one's registered keys, not its stored ones: the shortcut just chosen
    /// is the one refused, and the one already working keeps working. Asked first, macOS refused the second
    /// registration of the same keys, and the clash check then dropped the other one too.
    private func registerShortcut() {
        shortcutSeen = false
        shortcutNote = Self.problem(shortcut, besides: skipKey.registered, .skip)
        guard let shortcut, shortcutNote == nil else { hotKey.register(nil); return }
        if !hotKey.register(shortcut) { shortcutNote = "macOS refused \(shortcut.display). Choose another." }
    }

    private func registerSkipShortcut() {
        skipNote = Self.problem(skipShortcut, besides: hotKey.registered, .talk)
        guard let skipShortcut, skipNote == nil else { skipKey.register(nil); return }
        if !skipKey.register(skipShortcut) { skipNote = "macOS refused \(skipShortcut.display). Choose another." }
    }

    /// Why a shortcut cannot be used beside the other role's, in Settings' words; nil when it can.
    static func problem(_ shortcut: Shortcut?, besides other: Shortcut?, _ otherRole: Shortcut.Role) -> String? {
        guard let shortcut else { return nil }
        if let clash = shortcut.clash(with: other, otherRole) { return clash }
        switch shortcut.problem {
        case .needsModifier: return "Add ⌃, ⌥ or ⌘: a key alone would be taken from every app."
        case .system(let owner): return "macOS uses \(shortcut.display) for \(owner). Choose another."
        case nil: return nil
        }
    }

    /// "Skip ⌃⌥S", as the bubble and the window say it beside the talk mode; nil with no working skip shortcut.
    var skipHint: String? { BubbleRule.skipHint(shortcut: skipNote == nil ? skipShortcut?.display : nil) }

    /// From any app. On a call in push to talk it is the talk button; in Always on it mutes; with no call it brings
    /// Pointe forward, so the key always does something you can see.
    private func shortcutDown() {
        shortcutSeen = true
        if !session.talkDown() { windows.showMain() }
    }

    // MARK: this Mac's settings

    /// Turns Keep Pointe running on by itself, once, the first time a Pointe that launchd can run is found
    /// (`KeepRunning.registersAtLaunch`), and says so in the window until dismissed.
    private func applyKeepRunningDefault() {
        guard !keepRunningApplied, plugin != nil, !session.isDemo, Self.preview == nil else { return }
        keepRunningApplied = true
        keepRunning = DaemonAgent.status
        guard KeepRunning.registersAtLaunch(status: keepRunning, decided: defaults.bool(forKey: KeepRunning.decidedKey),
                                            install: plugin, paths: locator.paths, demo: session.isDemo) else { return }
        defaults.set(true, forKey: KeepRunning.decidedKey)
        keepRunningNote = DaemonAgent.set(true)
        keepRunning = DaemonAgent.status
        if keepRunning == .enabled {
            keepRunningNotice = true
            defaults.set(true, forKey: KeepRunning.noticeKey)
        }
    }

    var keepRunningRow: KeepRunning.Row {
        session.isDemo ? (demoKeepRunning ? .on : .off) : KeepRunning.row(status: keepRunning, install: plugin, paths: locator.paths)
    }

    /// Settings → This Mac → Keep Pointe running. Off unregisters the agent, and launchd stops the Pointe it ran: it is
    /// started again here, outside launchd (pointe restart), so the switch never leaves Pointe down. That ends a call in
    /// progress: asked first, and Cancel keeps the switch on.
    func setKeepRunning(_ on: Bool) async {
        if session.isDemo { demoKeepRunning = on; return }
        guard !on, daemon == .running, let plugin = commandPlugin else { applyKeepRunning(on); return }
        let said = await Self.restarting(callUp: session.callUp, ask: confirmEndingCall, run: { duringCall in
            self.applyKeepRunning(false)
            return await self.pointeRestart(plugin, duringCall: duringCall)
        }, hangUp: session.hangUp)
        if said == nil { keepRunning = DaemonAgent.status }  // Cancel: nothing changed
        await locate()
    }

    private func applyKeepRunning(_ on: Bool) {
        defaults.set(true, forKey: KeepRunning.decidedKey)
        dismissKeepRunningNotice()
        keepRunningNote = DaemonAgent.set(on)
        keepRunning = DaemonAgent.status
    }

    func dismissKeepRunningNotice() {
        keepRunningNotice = false
        defaults.removeObject(forKey: KeepRunning.noticeKey)
    }

    func openLoginItems() { DaemonAgent.openLoginItems() }

    /// macOS's answer can change in System Settings while the app runs: read again when Settings shows.
    func refreshKeepRunning() {
        if !session.isDemo, Self.preview == nil { keepRunning = DaemonAgent.status }
    }

    func setLoginItem(_ on: Bool) {
        if session.isDemo { loginItem = on; return }  // a demo keeps nothing: the switch moves, this Mac's login items do not
        loginNote = LoginItem.set(on)
        loginItem = LoginItem.isOn
    }

    /// The window's chrome follows Appearance (System, Light, Dark), which the shared Settings keeps in the defaults.
    private func applyTheme() {
        let wanted: NSAppearance? = switch defaults.string(forKey: PointeLook.themeKey) {
        case "light": NSAppearance(named: .aqua)
        case "dark": NSAppearance(named: .darkAqua)
        default: nil
        }
        if NSApp.appearance?.name != wanted?.name { NSApp.appearance = wanted }
    }
}
