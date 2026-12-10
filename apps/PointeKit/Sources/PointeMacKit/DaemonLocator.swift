#if os(macOS)
import Foundation
import PointeKit

/// Where the daemon keeps its state and which port it listens on: the same two variables its scripts read.
public struct DaemonPaths: Sendable, Equatable {
    public let stateDir: URL
    public let port: Int

    public static let defaultPort = 7860

    public init(stateDir: URL, port: Int) {
        self.stateDir = stateDir
        self.port = port
    }

    public init(environment: [String: String], home: URL) {
        let state = environment["CLAUDE_VOICE_STATE"].flatMap { $0.isEmpty ? nil : $0 }
        stateDir = state.map { URL(fileURLWithPath: ($0 as NSString).expandingTildeInPath) } ?? home.appendingPathComponent(".claude-voice")
        port = environment["CLAUDE_VOICE_DAEMON_PORT"].flatMap(Int.init).flatMap { (1...65535).contains($0) ? $0 : nil } ?? Self.defaultPort
    }

    public var isDefault: Bool { port == Self.defaultPort && stateDir.lastPathComponent == ".claude-voice" }
    var pageKey: URL { stateDir.appendingPathComponent("page_key") }
    /// Written anew at each daemon start (`bin/voice-daemon`): a proof made for one start is refused by the next.
    var token: URL { stateDir.appendingPathComponent("token") }
    var pid: URL { stateDir.appendingPathComponent("daemon.pid") }
    var node: URL { stateDir.appendingPathComponent("node.json") }
    public var log: URL { stateDir.appendingPathComponent("daemon.log") }
}

/// An installed copy of Pointe (the Claude Code plugin, or the standalone install from install.sh): the folder with
/// `bin/voice-daemon`, and its version.
public struct PluginInstall: Sendable, Equatable {
    public let root: URL
    public let version: String

    var daemon: URL { root.appendingPathComponent("bin/voice-daemon") }
    var cli: URL { root.appendingPathComponent("bin/pointe") }
    /// install.sh's folder (it wrote `.pointe-install` once the release's SHA-256 matched), not the Claude Code plugin
    /// or a checkout: the one copy this app may update.
    public var isStandalone: Bool { FileManager.default.fileExists(atPath: root.appendingPathComponent(".pointe-install").path) }

    /// A folder counts only if it is the Pointe plugin and can start the daemon.
    public init?(root: URL, files: FileManager = .default) {
        let manifest = root.appendingPathComponent(".claude-plugin/plugin.json")
        guard let data = try? Data(contentsOf: manifest),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              json["name"] as? String == "pointe", let version = json["version"] as? String,
              files.isExecutableFile(atPath: root.appendingPathComponent("bin/voice-daemon").path) else { return nil }
        self.root = root
        self.version = version
    }
}

/// Claude Code and Pointe's plugin on this Mac (`bin/pointe-claude-plugin status`).
public enum ClaudeCodeState: Equatable, Sendable {
    /// The plugin is in Claude Code, at this version.
    case added(String)
    /// The plugin is in Claude Code at this version, older than the installed copy: one click updates it.
    case stale(String)
    /// Claude Code is here, without the plugin: one click adds it.
    case missing
    /// No Claude Code on this Mac.
    case absent
    /// The installed copy cannot tell (it predates the script).
    case unknown

    /// The line from the last click, kept only while the state it was said in holds.
    public func keeps(_ note: String?, from before: ClaudeCodeState) -> String? { self == before ? note : nil }
}

public enum DaemonState: Equatable, Sendable {
    /// `node.json` names a hub: this machine has no call.
    case node
    case stopped
    /// Something listens on the port and it is not the daemon the pid file names: it gets nothing.
    case squatter
    case running(pid: Int32)
}

public enum LocatorError: Error, Equatable, Sendable {
    case node, stopped, squatter
    /// The key file is missing or empty: the daemon has not started yet.
    case noKey
    case noPlugin
    /// `voice-daemon ensure` failed: its last lines, which name the reason.
    case startFailed(String)
}

/// Finds the daemon on this Mac, checks that the listener is really it before any key is sent, and starts it through
/// the plugin's own script. It never reads a vendor key and never logs the page key.
public struct DaemonLocator: Sendable {
    public let paths: DaemonPaths
    private let home: URL
    private let environment: [String: String]
    private let runner: any CommandRunning

    public init(environment: [String: String] = ProcessInfo.processInfo.environment,
                home: URL = FileManager.default.homeDirectoryForCurrentUser, runner: any CommandRunning = ProcessRunner()) {
        self.environment = environment
        self.home = home
        self.runner = runner
        paths = DaemonPaths(environment: environment, home: home)
    }

    // MARK: is it there, and is it ours

    static let lsof = URL(fileURLWithPath: "/usr/sbin/lsof")
    static let pgrep = URL(fileURLWithPath: "/usr/bin/pgrep")

    static func pids(_ text: String) -> Set<Int32> {
        Set(text.split(whereSeparator: \.isNewline).compactMap { Int32($0.trimmingCharacters(in: .whitespaces)) })
    }

    func recordedPid() -> Int32? {
        guard let text = try? String(contentsOf: paths.pid, encoding: .utf8),
              let pid = Int32(text.trimmingCharacters(in: .whitespacesAndNewlines)), pid > 1 else { return nil }
        return pid
    }

    public var isNode: Bool {
        guard let data = try? Data(contentsOf: paths.node),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
        return json["hub"] != nil
    }

    /// Who listens on the port, against the pid the daemon wrote: the listener must be that process or its child
    /// (`uv run` is the parent of the Python that listens), as `bin/voice-daemon` checks before it trusts the port.
    public func state() async -> DaemonState {
        if isNode { return .node }
        let listening = (try? await runner.run(Self.lsof, ["-nP", "-iTCP:\(paths.port)", "-sTCP:LISTEN", "-t"], environment: nil, timeout: 5))
            .map { Self.pids($0.output) } ?? []
        guard !listening.isEmpty else { return .stopped }
        guard let pid = recordedPid() else { return .squatter }
        var family: Set<Int32> = [pid]
        if let kids = try? await runner.run(Self.pgrep, ["-P", String(pid)], environment: nil, timeout: 5) {
            family.formUnion(Self.pids(kids.output))
        }
        return listening.isSubset(of: family) ? .running(pid: pid) : .squatter
    }

    /// The page's key and this daemon start's token, from the 0600 files the daemon wrote. In memory only: the caller
    /// must not log or store them, and neither is ever sent (`LocalProof`).
    func secret(_ file: URL) throws -> String {
        guard let value = try? String(contentsOf: file, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
              !value.isEmpty else { throw LocatorError.noKey }
        return value
    }

    /// Where to connect, once the listener is known to be the daemon. Throws rather than talk to anything else.
    public func endpoint() async throws -> DaemonEndpoint {
        switch await state() {
        case .node: throw LocatorError.node
        case .stopped: throw LocatorError.stopped
        case .squatter: throw LocatorError.squatter
        case .running: return DaemonEndpoint(port: paths.port, credential: .pageKey(try secret(paths.pageKey), token: try secret(paths.token)))
        }
    }

    // MARK: the installed plugin

    /// Claude Code's folders: `CLAUDE_CONFIG_DIR` when set, then `~/.claude`.
    var configDirs: [URL] {
        var dirs: [URL] = []
        if let custom = environment["CLAUDE_CONFIG_DIR"], !custom.isEmpty { dirs.append(URL(fileURLWithPath: (custom as NSString).expandingTildeInPath)) }
        dirs.append(home.appendingPathComponent(".claude"))
        return dirs
    }

    /// A folder the user chose; otherwise the newer of the Claude Code plugin and the standalone install, the standalone
    /// one on a tie, as `bin/pointe-installs` picks. A candidate that is not Pointe is skipped.
    public func plugin(chosen: URL? = nil) -> PluginInstall? {
        if let chosen, let install = PluginInstall(root: chosen) { return install }
        return [standalone(), claudePlugin()].compactMap { $0 }
            .max(by: { VersionCheck.compare(app: $0.version, daemon: $1.version) == .appOlder })
    }

    /// install.sh's folders: `$POINTE_HOME` (else `~/.pointe`)/<version>, each with the `.pointe-install` file written
    /// once its SHA-256 matched. The newest.
    func standalone() -> PluginInstall? {
        let base = environment["POINTE_HOME"].flatMap { $0.isEmpty ? nil : URL(fileURLWithPath: ($0 as NSString).expandingTildeInPath) }
            ?? home.appendingPathComponent(".pointe")
        let folders = (try? FileManager.default.contentsOfDirectory(at: base, includingPropertiesForKeys: nil)) ?? []
        return folders.filter { FileManager.default.fileExists(atPath: $0.appendingPathComponent(".pointe-install").path) }
            .compactMap { PluginInstall(root: $0) }
            .max(by: { VersionCheck.compare(app: $0.version, daemon: $1.version) == .appOlder })
    }

    /// The install path Claude Code recorded for `pointe@pointe`; else the newest version in its plugin cache.
    func claudePlugin() -> PluginInstall? {
        for dir in configDirs {
            let record = dir.appendingPathComponent("plugins/installed_plugins.json")
            if let data = try? Data(contentsOf: record),
               let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let plugins = json["plugins"] as? [String: Any], let entries = plugins["pointe@pointe"] as? [[String: Any]] {
                for entry in entries {
                    if let path = entry["installPath"] as? String, let install = PluginInstall(root: URL(fileURLWithPath: path)) { return install }
                }
            }
            let cache = dir.appendingPathComponent("plugins/cache/pointe/pointe")
            let versions = (try? FileManager.default.contentsOfDirectory(at: cache, includingPropertiesForKeys: nil)) ?? []
            let installs = versions.compactMap { PluginInstall(root: $0) }
            if let newest = installs.max(by: { VersionCheck.compare(app: $0.version, daemon: $1.version) == .appOlder }) { return newest }
        }
        return nil
    }

    /// What the plugin's scripts need that a GUI app's environment lacks: `uv` in `~/.local/bin` or Homebrew, and the
    /// state, port and install folder when they are not the defaults. Nothing else is added, and no key is passed: the daemon reads its
    /// own from the Keychain.
    public func scriptEnvironment() -> [String: String] {
        var env: [String: String] = [:]
        for name in ["HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "SHELL", "CLAUDE_VOICE_STATE", "CLAUDE_VOICE_DAEMON_PORT", "POINTE_HOME"] {
            if let value = environment[name] { env[name] = value }
        }
        env["HOME"] = env["HOME"] ?? home.path
        let extra = ["\(home.path)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin"]
        let base = environment["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"
        env["PATH"] = (base.split(separator: ":").map(String.init) + extra.filter { !base.contains($0) }).joined(separator: ":")
        return env
    }

    /// Starts the daemon if it is not running: the plugin's own `voice-daemon ensure`, unchanged. The first run
    /// downloads its dependencies, so this can take minutes.
    public func ensure(_ plugin: PluginInstall) async throws {
        let result = try await runner.run(plugin.daemon, ["ensure"], environment: scriptEnvironment(), timeout: 600)
        guard result.status == 0 else { throw LocatorError.startFailed(Self.lastLines(result.errors.isEmpty ? result.output : result.errors)) }
    }

    /// Whether Claude Code has Pointe's plugin (its /pointe:voice and the hooks that join a session and let the voice
    /// answer its prompts), from the installed copy's `bin/pointe-claude-plugin status`. A copy from before that script:
    /// `.unknown`, and nothing runs.
    public func claudeCode(_ plugin: PluginInstall) async -> ClaudeCodeState {
        let script = plugin.root.appendingPathComponent("bin/pointe-claude-plugin")
        guard FileManager.default.isExecutableFile(atPath: script.path),
              let result = try? await runner.run(script, ["status"], environment: scriptEnvironment(), timeout: 30) else { return .unknown }
        let fields = Self.lastLines(result.output, 1).split(separator: "\t").map(String.init)
        switch fields.first {
        case "installed": return .added(fields.count > 1 ? fields[1] : "")
        case "stale": return .stale(fields.count > 1 ? fields[1] : "")
        case "missing": return .missing
        case "no-claude": return .absent
        default: return .unknown
        }
    }

    /// `pointe-claude-plugin add`: adds the plugin from the installed folder, or updates an older one. Its one line says what changed, or why not.
    public func addToClaudeCode(_ plugin: PluginInstall) async -> (ok: Bool, line: String) {
        let script = plugin.root.appendingPathComponent("bin/pointe-claude-plugin")
        guard let result = try? await runner.run(script, ["add"], environment: scriptEnvironment(), timeout: 300) else {
            return (false, "Claude Code could not be asked.")
        }
        return (result.status == 0, Self.lastLines(result.output.isEmpty ? result.errors : result.output, 1))
    }

    /// The page in the browser, as `bin/voice-open` opens it: the browser then holds its own key. `anchor`: a section of
    /// the page ("memory"); an older script or page opens the top. Its `python3` (it reads the default browser) is the
    /// install's own: /usr/bin/python3 on a Mac without the developer tools asks to install them instead of running.
    /// Returns whether it worked, and why not.
    @discardableResult
    public func openPage(_ plugin: PluginInstall, anchor: String? = nil) async throws -> (ok: Bool, line: String) {
        var env = scriptEnvironment()
        let own = plugin.root.appendingPathComponent(".venv/bin")
        if FileManager.default.isExecutableFile(atPath: own.appendingPathComponent("python3").path) {
            env["PATH"] = own.path + ":" + (env["PATH"] ?? "")
        }
        let result = try await runner.run(plugin.root.appendingPathComponent("bin/voice-open"), anchor.map { [$0] } ?? [],
                                          environment: env, timeout: 30)
        return (result.status == 0, Self.said(result, 1))
    }

    public func stop(_ plugin: PluginInstall) async throws {
        _ = try await runner.run(plugin.daemon, ["stop"], environment: scriptEnvironment(), timeout: 60)
    }

    /// `pointe key <vendor>`: the plugin's hidden-input dialog, which saves the key through `security -i` and reads it back,
    /// then restarts a running Pointe on it. The key never passes through this app. The window waits for a person, who
    /// may be making the key at the vendor's page. `duringCall`: the person said a live call may end for the restart.
    /// Returns whether it worked, and what it said ("The Soniox key works…", "Cancelled…", or why it failed).
    public func addKey(_ vendor: Vendor, plugin: PluginInstall, duringCall: Bool = false) async throws -> (ok: Bool, line: String) {
        let result = try await runner.run(plugin.cli, ["key", vendor.rawValue] + (duringCall ? ["--during-call"] : []),
                                          environment: scriptEnvironment(), timeout: 1800)
        return (result.status == 0, Self.said(result, 1))
    }

    /// `pointe key check <vendor>`: one tiny live call with the saved key. Returns its one line ("The gemini key works.").
    public func checkKey(_ vendor: Vendor, plugin: PluginInstall) async throws -> String {
        let result = try await runner.run(plugin.cli, ["key", "check", vendor.rawValue], environment: scriptEnvironment(), timeout: 60)
        return Self.lastLines(result.output, 1)
    }

    /// `pointe setup <id>`: from now on the daemon uses exactly that setup's vendors. `restart`: a running Pointe restarts
    /// on it in the same command, which puts the setup before back when the restart is refused, so the running Pointe and
    /// config.json never disagree. `duringCall`: the person said a live call may end. The local setups download their
    /// models first, so this can take minutes.
    public func chooseSetup(_ id: String, plugin: PluginInstall, restart: Bool, duringCall: Bool = false) async throws -> (ok: Bool, line: String) {
        // bin/pointe hands the local setups to `pointe local`, which takes neither flag: their restart is its own command.
        let local = SetupChoice.named(id)?.local.isEmpty == false
        let arguments = ["setup", id] + (restart && !local ? ["--restart"] + (duringCall ? ["--during-call"] : []) : [])
        let result = try await runner.run(plugin.cli, arguments, environment: scriptEnvironment(), timeout: 1200)
        guard result.status == 0, restart, local else { return (result.status == 0, Self.said(result, 2)) }
        return try await self.restart(plugin, duringCall: duringCall)
    }

    /// `pointe restart`: Pointe stopped and started again on the current keys, setup and code, only once the new start
    /// can talk; a live call (any machine's) ends only with `duringCall`, which the person said yes to. Returns whether it
    /// restarted, and why not.
    public func restart(_ plugin: PluginInstall, duringCall: Bool = false) async throws -> (ok: Bool, line: String) {
        let result = try await runner.run(plugin.cli, ["restart"] + (duringCall ? ["--during-call"] : []), environment: scriptEnvironment(), timeout: 1200)
        return (result.status == 0, Self.said(result, 2))
    }

    /// What a script said: its last lines; on a failure its reason from stderr first, then its own last line, so the
    /// words that say why are never lost to the other stream. A script that printed nothing gives its exit status.
    static func said(_ result: CommandResult, _ n: Int) -> String {
        guard result.status != 0 else { return lastLines(result.output, n) }
        let lines = [lastLines(result.errors, 2), lastLines(result.output, 1)].filter { !$0.isEmpty }
        return lines.isEmpty ? "It stopped with exit status \(result.status)." : lines.joined(separator: "\n")
    }

    /// `pointe uninstall`'s own script, run by the install's own Python: macOS's /usr/bin/python3 asks to install the
    /// command line developer tools on a Mac that has none. `--dry-run` lists, `--yes` removes (keys only with
    /// `--delete-keys`). Returns what it printed.
    public func uninstall(_ plugin: PluginInstall, _ arguments: [String]) async throws -> CommandResult {
        let own = plugin.root.appendingPathComponent(".venv/bin/python3")
        let python = FileManager.default.isExecutableFile(atPath: own.path) ? own : URL(fileURLWithPath: "/usr/bin/python3")
        return try await runner.run(python, ["-I", plugin.root.appendingPathComponent("pointe/uninstall.py").path] + arguments,
                                    environment: scriptEnvironment(), timeout: 300)
    }

    /// The setup in config.json ("setup"), nil when none was chosen. The file holds no secret.
    public func chosenSetup() -> String? {
        guard let data = try? Data(contentsOf: paths.stateDir.appendingPathComponent("config.json")),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        return json["setup"] as? String
    }

    /// The folder the running Pointe started from (`daemon.root`, written by bin/voice-daemon at each start, removed at a
    /// stop): nil when none is recorded.
    public func runningRoot() -> URL? {
        guard let text = try? String(contentsOf: paths.stateDir.appendingPathComponent("daemon.root"), encoding: .utf8) else { return nil }
        let path = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return path.isEmpty ? nil : URL(fileURLWithPath: path)
    }


    /// The copy whose scripts a start, restart, key or setup runs: the one that runs (daemon.root) when it is a Pointe, so
    /// a checkout is never swapped for the installed copy behind the person's back; else the installed one (`plugin()`).
    public func commandCopy() -> PluginInstall? {
        plugin(chosen: runningRoot())
    }

    /// The saved keys their vendor refused, as the daemon remembers them (vendors.REFUSED_FILE: the vendor and a time, no
    /// key material) until a new key is saved or a check finds it works.
    public func refusedKeys() -> Set<Vendor> {
        guard let data = try? Data(contentsOf: paths.stateDir.appendingPathComponent("refused.json")),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [] }
        return Set(json.compactMap { name, at in at is NSNumber ? Vendor(rawValue: name) : nil })
    }

    public static func lastLines(_ text: String, _ n: Int = 4) -> String {
        text.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            .suffix(n).joined(separator: "\n")
    }
}

/// The model vendors a key can be stored for, and each one's Keychain item: `vendors.KEYS`, held to it by
/// tests/test_macos_parity.py.
public enum Vendor: String, CaseIterable, Identifiable, Sendable {
    case gemini, openai, anthropic, soniox, elevenlabs, cartesia, deepgram

    public var id: String { rawValue }
    public var service: String { "pointe.\(rawValue)-api-key" }
    /// The item's name in pre-release builds (`vendors.LEGACY_ITEMS`): still read, never written.
    public var legacyService: String { "\(rawValue)-api-key" }
    public var label: String {
        switch self {
        case .gemini: "Google Gemini"
        case .openai: "OpenAI"
        case .anthropic: "Anthropic"
        case .soniox: "Soniox"
        case .elevenlabs: "ElevenLabs"
        case .cartesia: "Cartesia"
        case .deepgram: "Deepgram"
        }
    }
}
#endif
