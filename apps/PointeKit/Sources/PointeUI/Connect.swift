import PointeKit
import SwiftUI

/// Connect: the one control that starts the call. Its words are the page's (`CONNECT_COPY` in ui.html); the parity
/// tests on both sides hold them to the same text.
enum ConnectCopy {
    static let connect = "Connect"
    static let tryAgain = "Try again"
    static let hangUp = "Hang up"
    static let cancel = "Cancel"
    static let connectFirst = "Connect first"
    static let notConnected = "Not connected"
    static let unreachableTitle = "Mac not reachable"
    static let elsewhere = "On a call elsewhere"
    /// A refused key: the page's CONNECT_COPY.cannotHear and cannotAnswer, and the action under them.
    static let cannotHear = "Cannot hear you"
    static let cannotAnswer = "Cannot answer you"
    static let fixKey = "Fix the key"
    /// After Fix the key: the page's CONNECT_COPY.keyWindow (on the Mac) and fixOnMac (anywhere else).
    static let keyWindow = "A window opened on the Mac: paste the new key there. Pointe checks it and restarts."
    static func fixOnMac(_ vendor: String) -> String { "Fix it on the Mac: Settings → Model keys there, or pointe key \(vendor)." }
    /// No key yet (status no_voice): the page's CONNECT_COPY.addVoice, addVoiceOnMac, voiceWindow and voiceNoAnswer.
    static let addVoice = "Add a voice"
    static let voiceWindow = "A window opened on the Mac: paste the key there. Pointe checks it and restarts."
    static let voiceNoAnswer = "Pointe on the Mac did not answer: pointe doctor says why."
    static func addVoiceOnMac(_ vendor: String) -> String {
        "Add a voice on the Mac's Pointe page or in its Pointe app, or run pointe key \(vendor) there."
    }
    /// The key is saved, but the Keychain would not give it (no_voice.keychain): the page's cantRead and stillCantRead.
    static let cantRead = "Pointe can't read its key"
    static let stillCantRead = "Pointe still could not read the key."
    static let does = "Starts the call on this iPhone's microphone"
    static let tapConnect = "Tap Connect to start talking"
    static let redialling = "The connection dropped. The call picks up where it was when it is back; Cancel ends it."
    static let elsewhereWhy = "The call is on the Mac's page or another phone. Hang up there to talk here."
    static let busy = "A call is already up on another page or phone. Hang up there first."
    static let notPaired = "This phone is no longer paired. Pair again from the page: Settings → Phone → Connect your phone."
    static let idleHangup = "The Mac hung up after 30 minutes of quiet. Tap Connect to talk again."
    /// A phone's call that could not get back to its Mac for LinkMachine.phoneGivesUpAfter: the microphone is off.
    static let gaveUp = "The connection did not come back in 2 minutes, so the call ended. Tap Connect to call again."
    static let micDenied = "Pointe needs the microphone: allow it in Settings, then tap Try again."
    /// Under Connect: the type bar opens from the keyboard button, and typing needs the call (the page's typeLaterTap).
    static let typeLaterTap = "Once connected, tap the keyboard to type"
    static func connecting(_ place: String) -> String { "Connecting to \(place)…" }
    static func micFailed(_ why: String) -> String { "The microphone could not start: \(why)" }
    static func failed(_ why: String) -> String { "The call did not connect\(why.isEmpty ? "" : ": " + why)." }
    /// A dial the Mac did not answer within LinkMachine.dialTimeout: the page's CONNECT_COPY.unanswered.
    static var unanswered: String { failed("Pointe did not answer in \(Int(LinkMachine.dialTimeout)) s") }
    /// From the phone, a Mac that does not answer and a Mac whose phone listener is off look the same: say both.
    static func unreachable(_ host: String) -> String {
        "Can't reach your Mac at \(host). Is Twingate or Tailscale on? Is the Mac awake?"
            + " If so, its phone listener may be off: on the Mac, Settings → Phone → Connect your phone."
    }

    /// Pointe answered with a status this app cannot read: one side is newer than the other.
    static let unreadableTitle = "Update the app or Pointe"
    static var unreadable: String {
        Surface.isMac ? "Pointe on this Mac sent a status this app can't read. Update the app or Pointe."
            : "Pointe on your Mac sent a status this app can't read. Update the app, or Pointe on the Mac."
    }

    /// `hub`: what the paired hub runs on, from its last status (HubKind).
    static func offTitle(reach: Reach, macOnACall: Bool, hub: HubKind = .mac) -> String {
        switch reach {
        case .rejected: return Surface.isMac ? MacCopy.notConnected : LinkCopy.needsPairing
        case .unreachable: return Surface.isMac ? MacCopy.notAnswering : hub.says(unreachableTitle)
        case .unreadable: return unreadableTitle
        case .waiting: return ProblemCopy.waitingTitle
        case .ok: return macOnACall ? elsewhere : notConnected
        }
    }
}

/// The lines above as each app says them. The Mac app is on the Mac: its words are the page's own (`MacCopy`, held to
/// ui.html by tests/test_macos_parity.py), "press" where a phone says "tap", this Mac's microphone, and Pointe on this
/// Mac where the phone speaks of the Mac it paired with.
extension ConnectCopy {
    static var doesHere: String { Surface.isMac ? MacCopy.does : does }
    static var tapConnectHere: String { Surface.isMac ? MacCopy.pressConnect : tapConnect }
    static var notPairedHere: String { Surface.isMac ? MacCopy.keyRefused : notPaired }
    static var idleHangupHere: String { Surface.isMac ? MacCopy.idleHangup : idleHangup }
    static var micDeniedHere: String { Surface.isMac ? MacCopy.micDenied : micDenied }
    static var elsewhereWhyHere: String { Surface.isMac ? MacCopy.elsewhereWhy : elsewhereWhy }
    static var typeLaterHere: String { Surface.isMac ? MacCopy.typeLater : typeLaterTap }
    static let typeNoVoice = "Once Pointe has a voice, tap the keyboard to type"
    /// Under the stage's button: how typing comes in, and with no key yet, that it waits for one too.
    static func hint(addsVoice: Bool) -> String { addsVoice ? typeNoVoice : typeLaterHere }
    static func unreachableHere(_ host: String, hub: HubKind = .mac) -> String {
        Surface.isMac ? MacCopy.daemonDown : hub.says(unreachable(host))
    }

    /// The line under the call screen's title while the status does not answer, or nil while it does.
    static func linkLine(reach: Reach, hub: HubKind) -> String? {
        if reach == .unreadable { return hub.says(unreadable) }
        if reach == .waiting { return hub.says(ProblemCopy.allowOnTheMac) }
        if Surface.isMac, reach != .ok { return reach == .rejected ? MacCopy.keyRefused : MacCopy.daemonDown }
        if reach == .rejected { return hub.says(ProblemCopy.pairAgainHow) }
        if reach == .unreachable { return "Is Twingate, Tailscale or the same Wi-Fi on for this phone?" }
        return nil
    }
}

/// Whether /voice/status answers: the Mac away, the Mac refusing this phone's key, a status this app cannot read, and
/// a Mac that has not allowed this device yet (it paired through the relay) are different problems, each with its own
/// way out.
enum Reach: Equatable {
    case ok, unreachable, rejected, unreadable, waiting

    /// What a failed status request says.
    static func of(_ error: Error) -> Reach {
        if case API.Failure.waiting = error { return .waiting }
        if case API.Failure.status(let code, _) = error, code == 401 || code == 403 { return .rejected }
        return error is DecodingError ? .unreadable : .unreachable
    }
}

/// How long the status poll waits before it asks again.
enum PollPace {
    /// A paired machine that refuses this device's key (unpaired on the Mac, or its pairing turned over): that key does
    /// not work again, and a new pairing builds a new screen. Asked now and then only, never each second with a dead key.
    static let refused: TimeInterval = 30

    /// Refusals in a row before the key counts as dead: one could be the Mac's passing state.
    static let refusalsToSettle = 2

    /// `paired`: a machine reached through a pairing (the phone, the Mac app's other machines). The Mac app's own daemon
    /// is not: its key is read from disk again, and a refusal there ends when the daemon is set up again. A call that
    /// is up keeps its pace.
    static func wait(live: Bool, refusals: Int, paired: Bool) -> TimeInterval {
        if live { return 0.4 }  // live words need a quick refresh while the call is up
        return paired && refusals >= refusalsToSettle ? refused : 1
    }
}

/// What the Connect control shows, from what the screen knows. Pure, so the parity tests can read every state.
struct ConnectFace: Equatable {
    let why: String
    let bad: Bool          // the why line is a problem, not a description
    let button: String     // the empty stage's button
    let pill: String       // the header pill
    let dialling: Bool
    /// The microphone was refused: the panel offers the system's own switch for it.
    var opensSettings = false
    /// The phone could not get through, and why: the stage shows it with its fix and actions (ProblemCard) until the
    /// Mac answers or the person acts.
    var trouble: ConnectionProblem? = nil
    /// No key on the Mac yet: a tap adds one there (the Mac app) instead of dialling. On the phone there is no button:
    /// `button` and `pill` are empty, and the line says where to add it.
    var addsVoice = false
    /// No voice because the Keychain would not give the key: the Mac reads it again (Try again), no key window.
    var readsKey = false

    /// `noVoice`: the status's no_voice; `note`: what the last Add a voice did (the key window opened), on the Mac;
    /// `hub`: what the paired hub runs on, which the reason and the problem card name.
    static func make(phase: Call.State, reach: Reach, host: String, problem: String?, macOnACall: Bool,
                     trouble: ConnectionProblem? = nil, noVoice: API.NoVoice? = nil, note: String? = nil, hub: HubKind = .mac) -> ConnectFace {
        let trouble = trouble?.on(hub)
        let issue: String? = trouble?.detail ?? (reach == .rejected ? ConnectCopy.notPairedHere
            : reach == .unreachable ? ConnectCopy.unreachableHere(host, hub: hub)
            : reach == .unreadable ? hub.says(ConnectCopy.unreadable)
            : (problem?.isEmpty == false ? problem : nil))
        let dialling = phase == .connecting || phase == .reconnecting
        if let noVoice, issue == nil, phase == .off, !macOnACall, noVoice.locked {
            let button = Surface.isMac ? ConnectCopy.tryAgain : ""
            return ConnectFace(why: Surface.isMac ? note ?? noVoice.line : noVoice.line, bad: false, button: button, pill: button,
                               dialling: false, addsVoice: true, readsKey: true)
        }
        if let noVoice, issue == nil, phase == .off, !macOnACall {  // a step, never red
            let button = Surface.isMac ? ConnectCopy.addVoice : ""
            return ConnectFace(why: Surface.isMac ? note ?? noVoice.line : ConnectCopy.addVoiceOnMac(noVoice.vendor), bad: false,
                               button: button, pill: button, dialling: false, addsVoice: true)
        }
        let why = issue ?? (phase == .reconnecting ? ConnectCopy.redialling
                            : phase == .off && macOnACall ? ConnectCopy.elsewhereWhyHere : ConnectCopy.doesHere)
        let button = dialling ? ConnectCopy.cancel : issue != nil ? ConnectCopy.tryAgain : ConnectCopy.connect
        return ConnectFace(why: why, bad: issue != nil, button: button, pill: phase == .live ? ConnectCopy.hangUp : button, dialling: dialling,
                           opensSettings: issue == ConnectCopy.micDeniedHere, trouble: trouble)
    }
}

/// The empty stage: nothing said yet, no call up. One primary button, the title the status line shows, and the reason
/// in plain words when the last attempt failed.
struct ConnectPanel: View {
    let title: String
    let face: ConnectFace
    let tap: () -> Void
    /// A connection problem's buttons (ProblemCard); none where there is nothing to pair again.
    var act: ((ConnectionProblem.Action) -> Void)? = nil

    var body: some View {
        VStack(spacing: 14) {
            ZStack {
                Circle().fill(Brand.raised).frame(width: 72, height: 72)
                    .overlay(Circle().stroke(Brand.line))
                Image(systemName: face.addsVoice ? "key.fill" : "phone.fill").font(.system(size: 26, weight: .semibold)).foregroundStyle(Brand.muted)
            }
            if let trouble = face.trouble, !face.dialling, let act {
                ProblemCard(problem: trouble) { act($0) }
            } else {
                stage
            }
            Text(ConnectCopy.hint(addsVoice: face.addsVoice)).font(.brand(.caption)).foregroundStyle(Brand.dim)
                .accessibilityIdentifier("connectHint")
        }
        .padding(.horizontal, 28)
        .frame(maxWidth: 360)
        .motion(.easeInOut(duration: 0.2), value: face)
    }

    /// Title, reason and the one button: when nothing failed, or while a Try again dials.
    @ViewBuilder private var stage: some View {
        Text(title).font(.brand(.title2)).multilineTextAlignment(.center)
            .accessibilityIdentifier("connectTitle")
        Text(face.why).font(.brand(.subheadline)).foregroundStyle(face.bad ? Brand.accent : Brand.muted)
            .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("connectWhy")
        if !face.button.isEmpty {  // none on the phone while the Mac has no voice: the key is added there
            Button(action: tap) {
                HStack(spacing: 8) {
                    if face.dialling { ProgressView().tint(Brand.muted) } else { Image(systemName: face.addsVoice ? "key.fill" : "phone.fill") }
                    Text(face.button).font(.brand(.headline))
                }
                .foregroundStyle(face.dialling ? Brand.text : Brand.onOrange)
                .padding(.horizontal, 24).frame(height: 48)
                .background(face.dialling ? Brand.raised : Brand.orange, in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(face.dialling ? Brand.lineStrong : Color.clear))
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("connectButton")
            .padding(.top, 4)
        }
        if face.opensSettings {
            Button(Surface.isMac ? "Open Microphone settings…" : "Open Settings") { SystemSettings.openMicrophone() }
                .font(.brand(.subheadline, .semibold)).tint(Brand.accent)
                .accessibilityIdentifier("connectOpenSettings")
        }
    }
}

/// The small Connect in the header: the way back once the conversation covers the stage, and Hang up while live.
struct ConnectPill: View {
    let phase: Call.State
    let face: ConnectFace
    let tap: () -> Void

    private var live: Bool { phase == .live }

    var body: some View {
        if !face.pill.isEmpty || live { pill }
    }

    private var pill: some View {
        Button(action: tap) {
            HStack(spacing: 6) {
                if face.dialling { ProgressView().controlSize(.mini) } else { Image(systemName: live ? "phone.down.fill" : face.addsVoice ? "key.fill" : "phone.fill") }
                Text(face.pill)
            }
            .font(.brand(.subheadline, .semibold))
            .foregroundStyle(live ? Brand.dangerText : face.dialling ? Brand.muted : Brand.text)
            .padding(.horizontal, 12).frame(height: 36)
            .background(face.dialling ? Brand.raised : Color.clear, in: Capsule())
            .overlay(Capsule().stroke(live ? Brand.danger.opacity(0.5) : Brand.lineStrong))
            .touchTarget(height: 36)
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("topConnect")
    }
}

/// Fix the key: the one way out of a refused key, for the call screen's button and the Mac's Settings row. On the Mac,
/// its key window for that vendor (`pointe key <vendor>`, through the daemon); on the phone, where to fix it, since a
/// key is never typed there. Returns the line to show: what happened, or why not.
@MainActor
enum Connect {
    static func fixKey(vendor: String, api: API) async -> String {
        guard Surface.isMac else { return ConnectCopy.fixOnMac(vendor) }
        do {
            try await api.addVoice(vendor: vendor)
            return ConnectCopy.keyWindow
        } catch {
            return VoiceNote.after(error)
        }
    }
}

/// What the stage says after Add a voice, asked from the window, the menu bar item or the Call menu: the key window
/// opened, or why not (the Mac's own words, a 403 from elsewhere, or no answer). Never silence.
enum VoiceNote {
    /// After Try again: nil once the key is read (Connect is back), else why not.
    static func afterRecheck(_ still: API.NoVoice?, _ error: Error?) -> String? {
        if let error { return after(error) }
        return still?.locked == true ? ConnectCopy.stillCantRead : nil
    }

    static func after(_ error: Error?) -> String {
        guard let error else { return ConnectCopy.voiceWindow }
        if case API.Failure.status(_, let detail) = error, !detail.isEmpty, !detail.hasPrefix("HTTP ") {
            let t = detail.trimmingCharacters(in: .whitespaces)
            let body = t.prefix(1).uppercased() + t.dropFirst()
            return ".!?".contains(body.last ?? ".") ? body : body + "."
        }
        return ConnectCopy.voiceNoAnswer
    }
}
