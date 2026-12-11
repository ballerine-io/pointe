import AVFAudio
import AudioToolbox
import Foundation
import Network
import Observation
import os
import PointeKit
#if os(iOS)
import MediaPlayer
#else
import AppKit
#endif

/// One call to the Mac: the device's voice processing (echo cancellation) in, the bot's voice out, over one WebSocket.
/// A link that drops is dialled again at once and the Mac puts the phone back on the same call (LinkMachine, phone.py
/// protocol 5), until the user hangs up or, on a phone's link, 2 minutes pass with no answer (LinkMachine). The voice
/// and the socket run off the main thread (CallWire). The same call on the iPhone (to the Mac it paired with) and in
/// the Mac app (to the daemon on its own Mac): what differs is the link and how each system gives a microphone.
@MainActor @Observable
final class Call {
    enum State: Equatable { case off, connecting, live, reconnecting }

    private(set) var state: State = .off
    private(set) var muted = false
    private(set) var problem: String?
    private(set) var botSpeaking = false
    /// The Mac said on this call's link that it took the turn (Thinking.swift): shown until the status says it too.
    private(set) var toldPhase: ThinkingRule.Told?
    /// The last round trip the Mac measured with its pings, in ms; nil before the first.
    private(set) var rttMs: Int?
    /// Whole seconds since anything arrived from the Mac (audio, a ping), while live: a call can die silently, a VPN
    /// dropping or the phone sleeping, and keep looking live. Past `deadAfter` with nothing, the link is given up and
    /// dialled again. Counted twice a second, not on each arrival: what a view reads must not change 50 times a second.
    private(set) var quietSecs = 0
    nonisolated static let deadAfter: TimeInterval = 6
    /// Push to talk (PushToTalk.swift): what holds the microphone open.
    private(set) var talk = TalkGate()
    /// Why the Mac closed the last press by itself ("held too long", "no audio"), until the next press.
    private(set) var talkClosedWhy: String?
    /// Hold or tap (PushToTalk.swift): this phone's choice, kept on it.
    var talkStyle = TalkStyle.stored() { didSet { UserDefaults.standard.set(talkStyle.rawValue, forKey: TalkStyle.key) } }
    /// A word on the state line right after a press closed ("Sent"; or, after a tap in Hold mode, where Tap to talk is).
    private(set) var talkNote: String?
    /// Debug builds: what the last press did, read by the UI tests and apps/ios/e2e/ptt_latency.py: "open" or "held 2480 ms",
    /// then, from the touch, when the gate opened, when the first chunk left and from when its audio was captured.
    private(set) var talkTrace = ""
    private var talkOpenedAt: Date?
    #if DEBUG
    private var pressTouched: TimeInterval = 0  // the touch that opened the gate, on the audio clock
    private var pressTrace = ""                 // "gate +8 ms · first frame +9 ms · audio from -100 ms", from that touch
    private var awaitingFirstFrame = false
    #endif
    private var talkNotes = 0
    /// What became of the last press, from the Mac's status.
    @ObservationIgnored private var report = PressReport()
    /// Drive mode is on (the Mac's word): an AirPods or lock-screen play/pause mutes, when iOS sends it as one.
    var driving = false { didSet { if driving != oldValue { remoteCommands(on: talk.ptt) } } }

    let link: DaemonLink
    @ObservationIgnored private var session: URLSession!  // made in init, once `self` can be captured for the socket's opening
    @ObservationIgnored private var wire: CallWire?
    @ObservationIgnored private var machine = LinkMachine()
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let playFormat = AVAudioFormat(standardFormatWithSampleRate: Wire.downRate, channels: 1)!
    @ObservationIgnored private var playout: Playout!
    @ObservationIgnored private var sender = TalkSender()  // what of the microphone goes; while push to talk is closed, the last moments held
    @ObservationIgnored private var wanted = false
    @ObservationIgnored private var redialTask: Task<Void, Never>?
    /// Gives up a dial the Mac has not answered within LinkMachine.dialTimeout.
    @ObservationIgnored private var dialTimer: Task<Void, Never>?
    @ObservationIgnored private var watchdog: Task<Void, Never>?
    @ObservationIgnored private var pathMonitor: NWPathMonitor?
    @ObservationIgnored private var lastPath: String?
    /// Debug builds: what the link did, read by apps/ios/e2e/bad_network.py through the UI test: dials, resumes, the
    /// speaker's underruns and gaps, the microphone audio dropped, and the main thread's longest stall.
    private(set) var netTrace = ""
    @ObservationIgnored private var dials = 0
    @ObservationIgnored private var resumes = 0
    @ObservationIgnored private var droppedUp: TimeInterval = 0
    @ObservationIgnored private var redialSince: TimeInterval?
    @ObservationIgnored private var redialSecs: TimeInterval = 0
    @ObservationIgnored private var muteObserver: NSObjectProtocol?
    @ObservationIgnored private var mic = MicWatch()
    /// The microphone or the uplink is failing on a live call: said where the call's problem goes, and cleared with it.
    @ObservationIgnored private var audioTrouble: String?
    /// A call this one replaces (another machine), still hanging up: its audio session goes before this one's starts.
    @ObservationIgnored var replacing: Task<Void, Never>?
    #if os(iOS)
    @ObservationIgnored private var sessionObservers: [NSObjectProtocol] = []
    /// Siri or a phone call has the audio: the engine is started again when it ends, not on each change meanwhile.
    @ObservationIgnored private var interrupted = false
    #endif
    #if os(macOS)
    private var deviceObserver: NSObjectProtocol?
    /// The AirPods stem press during a call: the mic off and on (AirPods.swift).
    @ObservationIgnored private var gesture: MuteGesture!
    #endif
    /// False while the call is up on audio that gave no echo cancellation (a Mac device whose voice processing would not
    /// start): the screen says to use headphones.
    private(set) var cancelsEcho = true
    @ObservationIgnored private var keepAlive: Task<Void, Never>?
    /// How often the phone tells the Mac it is there, on its own (protocol 4). Well inside the Mac's 12 s.
    nonisolated static let aliveEvery: Duration = .seconds(2)

    convenience init(pairing: Pairing) { self.init(link: DaemonLink(pairing)) }

    init(link: DaemonLink) {
        self.link = link
        (machine.giveUpAfter, machine.gaveUpLine) = LinkMachine.giveUp(local: link.isLocal)
        engine.attach(player)  // wired when the call starts: asking for the mixer reaches the audio server, which may not be up yet
        playout = Playout(player: player, format: playFormat) { [weak self] speaking in
            Task { @MainActor in if self?.botSpeaking != speaking { self?.botSpeaking = speaking } }
        }
        session = link.session { [weak self] socket in
            Task { @MainActor in self?.opened(socket: socket) }
        }
        #if os(macOS)
        gesture = MuteGesture(system: SystemInputMute()) { [weak self] press in
            Task { @MainActor in self?.gestured(press) }
        }
        #endif
    }

    var api: API { API(link: link, session: session) }

    /// What the last Add a voice did, for the stage (VoiceNote): kept until Pointe looks for the key again.
    private(set) var voiceNote: String?

    /// Add a voice from the window, the menu bar item or the Call menu: one path, so each says what happened.
    func addVoice(vendor: String) async {
        do { try await api.addVoice(vendor: vendor); voiceNote = VoiceNote.after(nil) } catch { voiceNote = VoiceNote.after(error) }
    }

    /// Try again, with the key saved but the Keychain not giving it: the Mac reads it again.
    func readKeyAgain() async {
        voiceNote = nil
        do { voiceNote = VoiceNote.afterRecheck(try await api.recheckVoice(), nil) } catch { voiceNote = VoiceNote.afterRecheck(nil, error) }
    }

    /// Back in front with no voice: the key window has closed, so its note goes, and a key saved meanwhile is found.
    func recheckVoice() async {
        voiceNote = nil
        try? await api.recheckVoice()
    }
    /// The mute requests of this call's device, one at a time (MuteRequests.swift).
    let muteRequests = MuteRequests()
    /// Where the Mac is dialled, for a reason that names it.
    var place: String { link.place }

    /// "Call kite" was said: the machine to move to (its id, else its name). The phone's shell switches and dials.
    var onHandoff: ((String) -> Void)?

    /// The machines this phone holds, for the hello: only with several machines on, and never from the Mac's loopback.
    static func handoffMachines(_ link: DaemonLink) -> [[String: String]] {
        #if os(iOS)
        guard SeveralMachines.on, !link.isLocal else { return [] }
        return PairingStore.all().compactMap { p in p.id.map { ["id": $0, "name": p.label] } }
        #else
        return []
        #endif
    }

    /// {"type": "handoff", "machine": {"id", "name"}}: the id, else the name.
    static func handoff(_ message: [String: Any]) -> String? {
        guard message["type"] as? String == "handoff", let m = message["machine"] as? [String: Any] else { return nil }
        return (m["id"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? m["name"] as? String
    }

    func start() async {
        guard state == .off || state == .reconnecting else { return }
        if state == .off { setMuted(false) }  // a new call starts listening (the iPhone's input mute outlives a call); one that comes back keeps its mute
        wanted = true
        remoteCommands(on: talk.ptt)
        machine.start()
        sync()
        if let replacing {
            await replacing.value
            self.replacing = nil
        }
        let allowed = Call.synthetic ? true : await AVAudioApplication.requestRecordPermission()
        guard wanted else { return }  // hung up while the system asked: the microphone stays off
        guard allowed else {
            apply(machine.end(ConnectCopy.micDeniedHere))
            return
        }
        do { try startAudio() } catch {
            apply(machine.end(ConnectCopy.micFailed(error.localizedDescription)))
            return
        }
        watch()
        dial()
    }

    /// A new socket for the call: the first, or one that brings the call back (the hello carries its token).
    private func dial() {
        redialTask?.cancel()
        redialTask = nil
        guard wanted else { return }
        guard let request = link.callRequest(reading: MuteChoice.stored()) else {  // the Mac app, and no daemon is verified on this Mac
            linkEnded(code: URLSessionWebSocketTask.CloseCode.invalid.rawValue, http: nil, reason: "")
            return
        }
        dials += 1
        wire?.close(.goingAway)  // a dial still opening (back from the background mid-redial): this one replaces it
        let wire = CallWire(socket: session.webSocketTask(with: request), playout: playout) { [weak self] wire, event in
            Task { @MainActor in self?.wireEvent(event, from: wire) }
        }
        self.wire = wire
        machine.dialling(socket: wire.socket.taskIdentifier)
        wire.start(hello: Wire.hello(device: link.device, resume: machine.token, machines: Self.handoffMachines(link)))
        dialTimer?.cancel()
        dialTimer = Task { @MainActor [weak self, weak wire] in
            try? await Task.sleep(for: .seconds(LinkMachine.dialTimeout))
            guard let self, !Task.isCancelled, let wire, wire === self.wire, self.state != .live else { return }
            DaemonLink.log.notice("the Mac did not answer the call in \(Int(LinkMachine.dialTimeout)) s")
            self.apply(self.machine.dialTimedOut(place: self.place, random: .random(in: 0..<1)), close: .goingAway)
        }
        trace()
    }

    func hangUp() {
        wanted = false
        let token = machine.token
        machine.hungUp()
        Task { try? await api.hungUp(token: token) }  // a held prompt goes back to the terminal
        stop(state: .off, close: .normalClosure)
    }

    /// Hang up for a caller that iOS may suspend as soon as it returns (a Live Activity's button): the Mac is told
    /// before the socket closes and the audio session goes, which is what kept the app running. A Mac that does not
    /// answer (asleep, a VPN that dropped) is waited for 2 s at most, not the request's 10 s: the microphone and its
    /// orange dot stayed on that long after the Live Activity had gone.
    func hangUpAndWait() async {
        wanted = false
        let token = machine.token
        machine.hungUp()
        let (told, tell) = AsyncStream<Void>.makeStream()
        Task { try? await self.api.hungUp(token: token); tell.yield() }  // not cancelled at the limit: a slow Mac is still told
        Task { try? await Task.sleep(for: Self.hangUpWait); tell.yield() }
        for await _ in told { break }
        stop(state: .off, close: .normalClosure)
    }

    static let hangUpWait: Duration = .seconds(2)

    func toggleMute() { setMuted(!muted) }

    /// Pointe was muted mid-sentence: what this device still holds to play stops now, before the Mac's own cut arrives.
    func hush() {
        guard state != .off else { return }
        playout.flush()
    }

    func setMuted(_ value: Bool) {
        muted = value
        #if os(iOS)
        try? AVAudioApplication.shared.setInputMuted(value)
        #else  // on the Mac a muted call sends nothing (`send`); the system's mute only follows, for the AirPods press
        gesture.sync(muted: value)
        #endif
    }

    // MARK: push to talk

    /// The Mac's "microphone" setting. In push to talk the input stays unmuted: the gate decides what is sent.
    func setMicrophone(_ mode: String) {
        guard mode != talk.mode else { return }
        let was = talk.isOpen
        talk.mode = mode
        talk.reset()
        if was { sendTalk(false) }
        if talk.ptt && muted { setMuted(false) }
        remoteCommands(on: talk.ptt)
        #if os(macOS)
        gesture.set(pushToTalk: talk.ptt)
        #endif
    }

    /// `touched`: when the finger came down, on the audio clock (`systemUptime`); nil when it is now.
    func talkPress(_ input: TalkGate.Input, touched: TimeInterval? = nil) {
        if takesPress() { changeTalk(touched: touched) { $0.press(input) } }
    }
    func talkRelease(_ input: TalkGate.Input) { changeTalk { $0.release(input) } }
    func talkToggle(touched: TimeInterval? = nil) {
        if takesPress() { changeTalk(touched: touched) { $0.toggle() } }
    }

    /// A press while the call is placed or dialled again is said (TalkGate.notReady) and nothing opens. With no call
    /// at all the screen has no talk button, except a demo's, which is drawn live on a call that is off.
    private func takesPress() -> Bool {
        guard let line = TalkGate.notReady(state) else { return true }
        note(line, for: TalkGate.notReadyFor)
        return false
    }

    #if DEBUG
    /// Tests: the link's decisions made by hand, with no microphone and no socket, and carried out as a socket's would be.
    func drive(_ decide: (inout LinkMachine) -> LinkMachine.Action) {
        apply(decide(&machine))
    }
    #endif

    /// The Mac's status: a press it closed by itself closes here too, with a chime.
    func follow(_ status: API.PTTStatus?) {
        if let mode = status?.mode { setMicrophone(mode) }
        if let last = report.follow(status) {
            note(PressReport.line(last, style: talkStyle), for: last.sent == true ? TalkStyle.sentFor : PressReport.problemFor)
        }
        if let why = talk.follow(status) {
            talkClosedWhy = why
            #if os(iOS)
            AudioServicesPlaySystemSound(1113)
            #else
            NSSound(named: "Tink")?.play()
            #endif
        }
    }

    private func changeTalk(touched: TimeInterval? = nil, _ change: (inout TalkGate) -> Void) {
        let was = talk.isOpen
        change(&talk)
        guard talk.isOpen != was else { return }
        if talk.isOpen {
            talkClosedWhy = nil
            talkNote = nil
            report.opened()
            talkOpenedAt = Date()
            #if DEBUG
            let now = ProcessInfo.processInfo.systemUptime
            pressTouched = touched ?? now
            pressTrace = "gate +\(Call.ms(now - pressTouched)) ms"
            awaitingFirstFrame = true
            talkTrace = "open · \(pressTrace)"
            #endif
        } else {
            let held = talkOpenedAt.map { Date().timeIntervalSince($0) } ?? 0
            let now = ProcessInfo.processInfo.systemUptime
            if held >= TalkStyle.shortPress, mic.pressEnded(openedAt: now - held, at: now) { checkHealth() }
            #if DEBUG
            talkTrace = "held \(Int(held * 1000)) ms · \(pressTrace)"
            #endif
            if talkStyle == .hold && held < TalkStyle.shortPress {
                note(TalkStyle.shortPressLine, for: TalkStyle.shortPressFor)
            } else if report.closed() {
                note(PressReport.sending, for: PressReport.waitAtMost)
            } else {
                note(TalkStyle.sentLine, for: TalkStyle.sentFor)
            }
        }
        sendTalk(talk.isOpen)
        if talk.isOpen { sendHeld(touched: touched ?? ProcessInfo.processInfo.systemUptime) }
    }

    /// Right after the press message, on the same socket: the audio from the touch on, held while the gate was closed.
    private func sendHeld(touched: TimeInterval) {
        let held = sender.opened(touched: touched)
        guard state == .live, let wire else { return }
        wire.send(audio: held.chunks)
        #if DEBUG
        if let from = held.from, !held.chunks.isEmpty { traceFirstFrame(from: from) }
        #endif
    }

    private func note(_ line: String, for secs: TimeInterval) {
        talkNotes += 1
        let n = talkNotes
        talkNote = line
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(secs))
            if let self, talkNotes == n { talkNote = nil }
        }
    }

    private func sendTalk(_ open: Bool) {
        wire?.send(text: TalkGate.message(open: open, at: Date()))
    }

    /// A new link: the press starts closed. The hello went out with the socket; the Mac answers it with the call, and
    /// only then is the call live (`wireEvent`). The dial's timer runs until that answer.
    private func opened(socket: Int) {
        guard wanted, wire != nil, machine.opened(socket: socket) else { return }
        talk.reset()
        keepAlive?.cancel()
        keepAlive = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: Call.aliveEvery)
                guard let self, self.state != .off, let wire = self.wire else { return }
                wire.sendAlive()
            }
        }
    }

    /// The phone is here, sent every 2 s whatever arrives (protocol 4). The Mac's pings come in order behind its audio,
    /// so on a path slower than the bot's voice they wait behind seconds of it, and the pong with them: the Mac took the
    /// phone for gone after 12 s and closed a call that was only behind. This goes the other way, which the audio does
    /// not fill. Shaped as a pong for the newest ping already answered, so a Mac before protocol 4 counts it as one and
    /// measures no round trip from it.
    nonisolated static func alive(answered id: Int) -> String {
        let body: [String: Any] = ["type": "pong", "id": id, "alive": true]
        guard let data = try? JSONSerialization.data(withJSONObject: body, options: .sortedKeys) else { return "" }
        return String(decoding: data, as: UTF8.self)
    }

    /// An AirPods press as play/pause, when iOS sends it as a remote command: toggle to talk, during a call only. The
    /// Mac's play/pause is the shell's, and only during a call (`CallPresses`): taking it makes the app Now Playing,
    /// with the media keys. Outside a call (drive mode aside) the commands are given back: a press after hang-up
    /// resumes the music or podcast the call paused, not a call that is over.
    private func remoteCommands(on: Bool) {
        #if os(iOS)
        let center = MPRemoteCommandCenter.shared()
        let talks = on && wanted
        for command in [center.togglePlayPauseCommand, center.playCommand, center.pauseCommand] {
            command.removeTarget(nil)
            command.isEnabled = talks || driving
            if talks {
                command.addTarget { [weak self] _ in
                    Task { @MainActor in self?.talkToggle() }
                    return .success
                }
            } else if driving {
                command.addTarget { [weak self] _ in
                    Task { @MainActor in self?.toggleMute() }
                    return .success
                }
            }
        }
        #endif
    }

    // MARK: audio

    /// Debug builds, for apps/ios/e2e/bad_network.py: a voice-like tone in place of the microphone and a silent speaker, so a
    /// run in the simulator never opens the Mac's microphone or plays into the room. Release builds have neither.
    #if DEBUG
    #if os(iOS)
    nonisolated static let synthetic = ProcessInfo.processInfo.environment["POINTE_SYNTHETIC_MIC"] == "1"
    @ObservationIgnored private var syntheticMic: Task<Void, Never>?

    private func startSynthetic() throws {
        try AVAudioSession.sharedInstance().setCategory(.playback, mode: .spokenAudio)
        try AVAudioSession.sharedInstance().setActive(true)
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        engine.mainMixerNode.outputVolume = 0
        engine.prepare()
        try engine.start()
        player.play()
        syntheticMic?.cancel()
        syntheticMic = Task { @MainActor [weak self] in
            var n = 0
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(20))
                let samples = (0..<Wire.chunk).map { i in Float(sin(Double(n * Wire.chunk + i) * 0.06)) * 0.2 }
                n += 1
                self?.send(samples, end: ProcessInfo.processInfo.systemUptime)
            }
        }
    }
    #else
    nonisolated static let synthetic = false
    #endif
    #else
    nonisolated static let synthetic = false
    #endif

    #if os(iOS)
    private func startAudio() throws {
        guard !engine.isRunning else { return }
        #if DEBUG && os(iOS)
        if Call.synthetic { return try startSynthetic() }
        #endif
        let audio = AVAudioSession.sharedInstance()
        try audio.setCategory(.playAndRecord, mode: .voiceChat, options: [.defaultToSpeaker, .allowBluetoothHFP])
        try audio.setActive(true)
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        watchSession()
        let input = engine.inputNode
        try input.setVoiceProcessingEnabled(true)  // the iPhone removes the bot's own voice from the mic
        // An AirPods press (or Control Center) mutes the input; follow it, so "Listening" is never a lie.
        if muteObserver == nil {
            muteObserver = NotificationCenter.default.addObserver(
                forName: AVAudioApplication.inputMuteStateChangeNotification, object: nil, queue: .main) { [weak self] note in
                let isMuted = note.userInfo?[AVAudioApplication.muteStateKey] as? Bool
                Task { @MainActor in self?.inputMuteChanged(isMuted ?? AVAudioApplication.shared.isInputMuted) }
            }
        }
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { throw NoMicrophone() }  // a tap at 0 Hz raises
        input.removeTap(onBus: 0)  // the engine the system stopped kept its tap: a second one on the bus raises
        input.installTap(onBus: 0, bufferSize: 1024, format: format,
                         block: Call.tap(rate: format.sampleRate) { [weak self] down, end in Task { @MainActor in self?.send(down, end: end) } })
        engine.prepare()
        try engine.start()
        player.play()
        interrupted = false
    }

    /// Siri, a phone call, AirPods or CarPlay taking the route, or the media services restarting stop the engine
    /// without a word: the call would go on showing Listening to nothing. Each starts the audio again.
    private func watchSession() {
        guard sessionObservers.isEmpty else { return }
        let center = NotificationCenter.default
        sessionObservers = [
            center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
                let began = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt) == AVAudioSession.InterruptionType.began.rawValue
                Task { @MainActor in self?.interruption(began: began) }
            },
            center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.restartAudio() }
            },
            center.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.configurationChanged() }
            },
        ]
    }

    private func interruption(began: Bool) {
        interrupted = began
        if !began { restartAudio() }
    }

    private func configurationChanged() {
        guard !interrupted, !engine.isRunning else { return }  // a change our own start made leaves it running
        restartAudio()
    }
    #endif

    /// No input to tap: the format reads 0 Hz (an iPhone mid-interruption, a Mac with no microphone).
    struct NoMicrophone: LocalizedError {
        var errorDescription: String? { Surface.isMac ? MacCopy.noMic : "no microphone is available right now" }
    }

    #if os(macOS)
    /// How the engine is wired, best first. macOS's voice-processing unit refuses to initialise (-10875) when the mixer
    /// feeds it the output device's own stereo format: it takes one channel at the device's rate. Found on a MacBook
    /// Pro's built-in devices (macOS 27); the others are kept so a device that differs still gets a call
    /// (docs/design/macos-app.md, "Audio").
    private enum Wiring: CaseIterable {
        /// Echo cancellation on, the mixer feeding the output one channel.
        case voiceMono
        /// Echo cancellation on, the engine's own connection to the output.
        case voiceDefault
        /// No voice processing: the call works, and the bot can hear itself through loudspeakers.
        case plain
    }

    private func startAudio() throws {
        guard !engine.isRunning else { return }
        var last: Error = NoMicrophone()
        for wiring in Wiring.allCases {
            do {
                try startAudio(wiring)
                cancelsEcho = wiring != .plain
                watchDevices()
                gesture.start(muted: muted, pushToTalk: talk.ptt)
                return
            } catch let error as NoMicrophone {
                throw error
            } catch {
                last = error
                engine.inputNode.removeTap(onBus: 0)
                engine.stop()
                engine.reset()
            }
        }
        throw last
    }

    private func startAudio(_ wiring: Wiring) throws {
        let input = engine.inputNode
        try input.setVoiceProcessingEnabled(wiring != .plain)
        if wiring != .plain {
            // Other apps' audio is ducked as little as the system allows while the call is up.
            input.voiceProcessingOtherAudioDuckingConfiguration = .init(enableAdvancedDucking: false, duckingLevel: .min)
        }
        // The output's format is read before the mixer exists: asking for the mixer connects it to the output in stereo.
        let out = engine.outputNode.inputFormat(forBus: 0)
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        let mono = wiring == .voiceMono ? AVAudioFormat(standardFormatWithSampleRate: out.sampleRate, channels: 1) : nil
        engine.connect(engine.mainMixerNode, to: engine.outputNode, format: mono)
        let format = input.outputFormat(forBus: 0)  // voice processing decides the rate and the channel count; channel 0 is the voice
        guard format.sampleRate > 0, format.channelCount > 0 else { throw NoMicrophone() }
        input.installTap(onBus: 0, bufferSize: 1024, format: format,
                         block: Call.tap(rate: format.sampleRate) { [weak self] down, end in Task { @MainActor in self?.send(down, end: end) } })
        engine.prepare()
        try engine.start()
        player.play()
    }

    /// AirPods joined or left, the default device or its sample rate changed: the engine stopped itself. It is started
    /// again with the new format while the socket stays up; a restart that fails ends the call with the reason.
    private func watchDevices() {
        guard deviceObserver == nil else { return }
        deviceObserver = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.restartAudio() }
        }
    }

    /// A stem press (AirPods.swift): in Always on the mic, in push to talk the talk button. Also while the link is
    /// dialled again: the system already took the mute, and the mic must agree with it.
    private func gestured(_ press: AirPodsPress.Gesture) {
        guard state != .off else { return }
        switch press {
        case .mic(let off): setMuted(off)
        case .talk: talkToggle()
        }
    }
    #endif

    /// The engine stopped under the call, or its microphone went silent: started again with the current format while the
    /// socket stays up. On the Mac a restart that fails ends the call with the reason; on the iPhone the call stays (the
    /// interruption may still hold the audio) and MicWatch says the microphone is silent.
    private func restartAudio() {
        guard state != .off else { return }
        engine.inputNode.removeTap(onBus: 0)
        playout.flush()
        engine.stop()
        do { try startAudio() } catch {
            DaemonLink.audio.error("the audio could not start again: \(error.localizedDescription, privacy: .public)")
            #if os(macOS)
            wanted = false
            let token = machine.token
            Task { try? await api.hungUp(token: token) }
            apply(machine.end(ConnectCopy.micFailed(error.localizedDescription)), close: .normalClosure)
            #endif
        }
    }

    /// In push to talk an AirPods press (which mutes the input) toggles talking instead, and the input is unmuted again.
    private func inputMuteChanged(_ value: Bool) {
        guard talk.ptt else { muted = value; return }
        if value {
            talkToggle()
            setMuted(false)
        }
    }

    private func send(_ samples: [Float], end: TimeInterval) {
        mic.heard(at: ProcessInfo.processInfo.systemUptime, peak: samples.reduce(0) { max($0, abs($1)) })
        guard state == .live, !muted, let wire else {  // muted or no call: nothing is sent, and nothing is held
            sender.reset()
            return
        }
        let chunks = sender.capture(samples, end: end, sending: talk.sends())
        wire.send(audio: chunks)
        #if DEBUG
        if !chunks.isEmpty { traceFirstFrame(from: end - Double(samples.count) / Wire.upRate) }
        #endif
    }

    #if DEBUG
    /// The first chunk of a press left: when, and from when its audio was captured, both from the touch.
    private func traceFirstFrame(from: TimeInterval) {
        guard awaitingFirstFrame, talk.isOpen else { return }
        awaitingFirstFrame = false
        let now = ProcessInfo.processInfo.systemUptime
        pressTrace += " · first frame +\(Call.ms(now - pressTouched)) ms · audio from \(Call.ms(from - pressTouched)) ms"
        talkTrace = "open · \(pressTrace)"
    }

    nonisolated static func ms(_ seconds: TimeInterval) -> Int { Int((seconds * 1000).rounded()) }
    #endif

    /// Built outside the main actor: AVFoundation calls these on its audio thread, and a closure written inside a
    /// @MainActor method would assert that it runs on the main thread, and crash.
    /// `end`: when the buffer's last sample was captured, on the audio clock (`systemUptime`).
    nonisolated private static func tap(rate: Double, _ deliver: @escaping @Sendable ([Float], TimeInterval) -> Void) -> AVAudioNodeTapBlock {
        { buffer, when in
            guard let data = buffer.floatChannelData?[0] else { return }
            let samples = Array(UnsafeBufferPointer(start: data, count: Int(buffer.frameLength)))
            let end = when.isHostTimeValid ? AVAudioTime.seconds(forHostTime: when.hostTime) + Double(buffer.frameLength) / rate
                                           : ProcessInfo.processInfo.systemUptime
            deliver(Wire.resample(samples, from: rate, to: Wire.upRate), end)
        }
    }

    // MARK: link

    private func wireEvent(_ event: CallWire.Event, from wire: CallWire) {
        guard wire === self.wire else { return }  // a socket the call already left
        switch event {
        case .rtt(let ms):
            rttMs = ms
        case .control(.ptt(let open)):  // a system-wide shortcut on the Mac pressed the gate: this phone sends as if its own press held it
            changeTalk { $0.set(open: open) }
        case .control(.call(let token, let resumed, _, _)):
            dialTimer?.cancel()
            dialTimer = nil
            machine.answered(token: token)
            sync()
            if resumed {
                resumes += 1
                if talk.ptt { sendTalk(false) }  // the press starts closed on a new link, here and on the Mac
            }
            trace()
        case .control:
            break
        case .text(let text):  // the owner said "stop talking, I'll read" or "talk again": this device keeps it for its next call
            guard let data = text.data(using: .utf8), let message = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { break }
            if message["type"] as? String == "reading", let on = MuteChoice.message(message) {
                MuteChoice.store(on)
            }
            if let target = Self.handoff(message) { onHandoff?(target) }  // "call kite": this call ends, the shell dials kite
            if let phase = ThinkingRule.message(message) {  // the turn was taken: Thinking… now, not at the next status
                toldPhase = ThinkingRule.Told(phase: phase, at: Date())
            }
        case .ended(let code, let http, let reason):
            linkEnded(code: code, http: http, reason: reason)
        }
    }

    /// Checked every second while a call is wanted (the screens call it too): a live call that went quiet is given up
    /// and dialled again, not left showing "Listening".
    func checkHealth() {
        let now = ProcessInfo.processInfo.systemUptime
        // A stopped engine plays nothing, whatever the voice's last word was: only a running one is waited for.
        if mic.check(listening: wanted && state == .live && !muted, speaking: botSpeaking && engine.isRunning, at: now) == .restart {
            DaemonLink.audio.notice("nothing from the microphone for \(Int(MicWatch.silentFor)) s: starting the audio again")
            restartAudio()
        }
        let trouble = state != .live ? nil
            : mic.silent ? Call.micSilent
            : mic.flat && !muted ? Call.micFlat(InputDevice.name())
            : wire?.upStuck == true ? Call.voiceNotReaching(link.pairing?.label ?? "Pointe on this Mac") : nil
        if trouble != audioTrouble {
            audioTrouble = trouble
            sync()
        }
        guard wanted, state == .live, let wire else {
            if quietSecs != 0 { quietSecs = 0 }
            return
        }
        let quiet = wire.quiet
        if Int(quiet) != quietSecs { quietSecs = Int(quiet) }
        if quiet > Call.deadAfter {
            DaemonLink.log.notice("nothing from the Mac for \(Int(Call.deadAfter)) s: dialling again")
            apply(machine.quiet(random: .random(in: 0..<1)), close: .goingAway)
        }
    }

    /// The call's own clock while it is wanted: health twice a second, whatever the screen is busy with.
    private func watch() {
        guard watchdog == nil else { return }
        watchdog = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(500))
                guard let self, self.wanted else { return }
                self.checkHealth()
                self.trace()
            }
        }
        watchPath()
    }

    /// The phone's network changed (Wi-Fi to cellular, a VPN coming up): a socket on the old one can hang for seconds
    /// before anything says so. The call is dialled on the new one at once, and the Mac moves it there.
    private func watchPath() {
        guard pathMonitor == nil, !link.isLocal else { return }
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { [weak self] path in
            let name = Call.pathName(path)
            Task { @MainActor in self?.pathChanged(name) }
        }
        monitor.start(queue: DispatchQueue(label: "io.ballerine.pointe.path"))
        pathMonitor = monitor
    }

    nonisolated static func pathName(_ path: NWPath) -> String {
        guard path.status == .satisfied else { return "none" }
        return path.availableInterfaces.first.map { "\($0.type)/\($0.name)" } ?? "some"
    }

    private func pathChanged(_ path: String) {
        defer { lastPath = path }
        guard let last = lastPath, last != path, path != "none", wanted else { return }
        DaemonLink.log.notice("the network changed (\(last, privacy: .public) to \(path, privacy: .public)): moving the call to it")
        apply(machine.networkChanged(), close: .goingAway)
    }

    /// The app came back to the foreground: dial now a call that dropped while it was away (not a redial the Mac is
    /// answering), and start again a microphone left silent by an interruption that never said it ended.
    func resume() async {
        if state == .live, mic.silent { restartAudio() }
        guard wanted, machine.dialsOnResume else { return }
        dial()
    }

    private func linkEnded(code: Int, http: Int?, reason: String) {
        apply(machine.dropped(code: code, http: http, reason: reason, place: place, random: .random(in: 0..<1)), close: .goingAway,
              hungUpByMac: code == URLSessionWebSocketTask.CloseCode.normalClosure.rawValue)
    }

    /// Do what the machine decided: the link given up is closed; then dial again, or end the call.
    private func apply(_ action: LinkMachine.Action, close: URLSessionWebSocketTask.CloseCode = .goingAway, hungUpByMac: Bool = false) {
        switch action {
        case .none:
            sync()
        case .stop:
            wanted = false
            stop(state: .off, close: close)
        case .dial(let after):
            stop(state: .reconnecting, close: close)
            redialTask = Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(after))
                guard let self, !Task.isCancelled, self.wanted else { return }
                // The Mac's idle timer closes the link like a hang-up (1000): ask it before calling back, as the page
                // does. A link that was lost is dialled at once: the Mac holds that call for the phone.
                if hungUpByMac || self.machine.token == nil {
                    let status = try? await self.api.status()
                    guard !Task.isCancelled, self.wanted else { return }  // hung up while it asked: nothing to end or dial
                    if let status, !Call.redials(idleHangup: status.idle_hangup) {
                        self.apply(self.machine.end(Call.idleHangupNote))
                        return
                    }
                }
                self.dial()
            }
        }
    }

    private func sync() {
        if state != machine.state { state = machine.state }
        let shown = machine.problem ?? (state == .live ? audioTrouble : nil)
        if problem != shown { problem = shown }
    }

    private func trace() {
        #if DEBUG
        droppedUp = max(droppedUp, wire?.droppedUp ?? 0)
        let stall = MainStall.shared
        if state == .reconnecting, redialSince == nil { redialSince = ProcessInfo.processInfo.systemUptime }
        if state != .reconnecting, let since = redialSince {
            redialSecs += ProcessInfo.processInfo.systemUptime - since
            redialSince = nil
        }
        let line = "dials=\(dials) resumes=\(resumes) underruns=\(playout.underruns) gapMs=\(playout.gapMs) "
            + "upDroppedMs=\(Int(droppedUp * 1000)) stalls=\(stall.count) maxStallMs=\(stall.maxMs) "
            + "reconnectingMs=\(Int(redialSecs * 1000)) shown=\(NetProbe.shownLine) sent=\(NetProbe.sentLine)"
        if line != netTrace { netTrace = line }
        #endif
    }

    nonisolated static let idleHangupNote = ConnectCopy.idleHangupHere
    nonisolated static let micSilent = "Pointe isn't getting audio from the microphone."
    /// The tap delivers, and all of it is silence: the input device, named when the system names it.
    nonisolated static func micFlat(_ device: String?) -> String {
        "The microphone gives only silence\(device.map { " (\($0))" } ?? ""). Check the input and its volume\(Surface.isMac ? " in System Settings, Sound" : "")."
    }
    /// The call's problem is the microphone's silence: the screen offers the system's Sound settings.
    var micGivesSilence: Bool { state == .live && !muted && mic.flat && !mic.silent }
    nonisolated static func voiceNotReaching(_ machine: String) -> String { "Your voice isn't reaching \(machine)." }

    /// Why a dropped link is not called back, in the words Connect shows; nil for a live call that dropped, which is
    /// redialled by itself. The Mac turning this phone away (its key unpaired: 401/403 at the upgrade, or a 4401 or 1008
    /// close), a call already up when the user tapped Connect (4409), or a first dial that never opened: that one stays
    /// off and says why, instead of redialling for ever against a Mac that is away. `firstDial` is the user's own dial,
    /// whatever the socket did: a redial that opened and then met the Mac's 4409 (its dead call, or a moment before it
    /// knows this phone is back) keeps trying, where 1.23 counted the open as a first try and ended the call as busy.
    nonisolated static func refusal(code: Int, http: Int?, reason: String, firstDial: Bool, place: String) -> String? {
        if code == 4403 { return ProblemCopy.waiting(String(reason.prefix(80))) }  // paired through the relay, not allowed yet: the words
        if code == 4401 || code == 1008 || http == 401 || http == 403 { return ConnectCopy.notPairedHere }
        // The Mac could not start the call (a refused key, a setup it cannot build): a redial would fail the same way.
        if code == Call.failedCode { return ConnectCopy.failed(reason) }
        guard firstDial else { return nil }
        if code == 4409 { return ConnectCopy.busy }
        if http == nil && code <= 0 { return ConnectCopy.unreachableHere(place) }  // never answered: no upgrade, no close frame
        return ConnectCopy.failed(reason.isEmpty ? (http.map { "HTTP \($0)" } ?? "code \(code)") : reason)
    }

    /// The Mac's close for a call it cannot start, with the reason to show (daemon.CALL_FAILED).
    nonisolated static let failedCode = 4500

    /// A link that dropped is called back; a call the Mac's idle timer ended is not (nil: the Mac did not say).
    nonisolated static func redials(idleHangup: Bool?) -> Bool { idleHangup != true }

    /// The link is closed (1000 for a hang-up, 1001 when it is given up and the call goes on over a new one); off also
    /// stops the audio.
    private func stop(state: State, close: URLSessionWebSocketTask.CloseCode) {
        keepAlive?.cancel()
        keepAlive = nil
        dialTimer?.cancel()
        dialTimer = nil
        redialTask?.cancel()
        redialTask = nil
        wire?.close(close)
        wire = nil
        playout.flush()
        sender.reset()
        // A press open, or released and still "Sending…": its words may not have reached the Mac.
        if talk.isOpen || talkNote == PressReport.sending, state == .reconnecting { note(TalkGate.droppedMidPress, for: PressReport.problemFor) }
        talk.reset()
        if quietSecs != 0 { quietSecs = 0 }
        mic = MicWatch()
        audioTrouble = nil
        if state == .off {
            remoteCommands(on: talk.ptt)  // `wanted` is false here: play/pause goes back to the music
            #if DEBUG && os(iOS)
            syntheticMic?.cancel()
            syntheticMic = nil
            if Call.synthetic {
                engine.stop()
                sync()
                if self.state != state { self.state = state }
                return
            }
            #endif
            watchdog?.cancel()
            watchdog = nil
            pathMonitor?.cancel()
            pathMonitor = nil
            lastPath = nil
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
            #if os(iOS)
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
            #else
            if let deviceObserver { NotificationCenter.default.removeObserver(deviceObserver) }
            deviceObserver = nil
            gesture.stop()
            try? engine.inputNode.setVoiceProcessingEnabled(false)  // gives the microphone back: the orange dot goes out
            #endif
        }
        sync()
        if self.state != state { self.state = state }
        trace()
    }
}
