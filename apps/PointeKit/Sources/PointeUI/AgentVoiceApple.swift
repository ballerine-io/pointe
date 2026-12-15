#if os(iOS)
@preconcurrency import AVFoundation
import Foundation
@preconcurrency import Speech

// Apple's speech recognition and Apple's voice, behind AgentVoice's two protocols. On the iPhone only. What these do
// with a real microphone, headphones and a phone call is checked by hand on an iPhone: the Simulator has none of them.

extension AgentVoice {
    /// The one for a conversation on this iPhone.
    static func make() -> AgentVoice {
        #if DEBUG  // UI tests: no microphone, no sound, and no question from the system
        let args = ProcessInfo.processInfo.arguments
        if let i = args.firstIndex(of: "-agentVoiceFake"), i + 1 < args.count {
            return AgentVoice(ears: AgentVoiceFakeEars(script: args[i + 1]), mouth: AgentVoiceFakeMouth(takes: .milliseconds(300)))
        }
        #endif
        return AgentVoice(ears: AgentVoiceAppleEars(), mouth: AgentVoiceAppleMouth(), onCall: { PhoneTalk.shared.live })
    }
}

/// The audio session, shared with a call of Pointe's: taken for a press or a sentence, given back a moment after the
/// last one, so other apps' sound does not come up between two sentences.
@MainActor final class AgentVoiceSession {
    static let shared = AgentVoiceSession()
    private var resting: Task<Void, Never>?

    func listen() throws {
        try take(.playAndRecord, .default, [.duckOthers, .allowBluetoothHFP, .defaultToSpeaker])
    }

    func read() throws { try take(.playback, .spokenAudio, [.duckOthers]) }

    private func take(_ category: AVAudioSession.Category, _ mode: AVAudioSession.Mode, _ options: AVAudioSession.CategoryOptions) throws {
        resting?.cancel()
        let audio = AVAudioSession.sharedInstance()
        try audio.setCategory(category, mode: mode, options: options)
        try audio.setActive(true)
    }

    func rest() {
        resting?.cancel()
        resting = Task {
            try? await Task.sleep(for: .seconds(1.5))
            guard !Task.isCancelled, !PhoneTalk.shared.live else { return }  // a call holds it now
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    /// The system took the sound away: a phone call or Siri, or the headphones went. nil for any other change.
    nonisolated static func lost(_ note: Notification, reading: Bool) -> AgentVoiceIssue? {
        func value(_ key: String) -> UInt? { note.userInfo?[key] as? UInt }
        switch note.name {
        case AVAudioSession.interruptionNotification:
            return value(AVAudioSessionInterruptionTypeKey) == AVAudioSession.InterruptionType.began.rawValue ? .interrupted(reading: reading) : nil
        case AVAudioSession.routeChangeNotification:
            let gone = AVAudioSession.RouteChangeReason.oldDeviceUnavailable.rawValue
            return value(AVAudioSessionRouteChangeReasonKey) == gone ? .headphones(reading: reading) : nil
        case AVAudioSession.mediaServicesWereResetNotification:
            return reading ? .interrupted(reading: true) : .failed
        default:
            return nil
        }
    }

    static func watch(reading: Bool, _ lost: @escaping @MainActor (AgentVoiceIssue) -> Void) -> [NSObjectProtocol] {
        [AVAudioSession.interruptionNotification, AVAudioSession.routeChangeNotification,
         AVAudioSession.mediaServicesWereResetNotification].map { name in
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { note in
                guard let why = Self.lost(note, reading: reading) else { return }
                MainActor.assumeIsolated { lost(why) }  // queue: .main
            }
        }
    }
}

@MainActor final class AgentVoiceAppleEars: AgentVoiceEars {
    private var recognizers: [AgentVoiceLanguage: SFSpeechRecognizer] = [:]
    private var engine: AVAudioEngine?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var heard: (@MainActor (AgentVoiceHeard) -> Void)?
    private var transcript = AgentVoiceTranscript()
    private var watching: [NSObjectProtocol] = []
    private var tail: Task<Void, Never>?
    private var run = 0  // a result of an earlier press is nobody's

    var permitted: Bool? {
        let mic = AVAudioApplication.shared.recordPermission, speech = SFSpeechRecognizer.authorizationStatus()
        if mic == .denied || speech == .denied || speech == .restricted { return false }
        return mic == .undetermined || speech == .notDetermined ? nil : true
    }

    func permission() async -> AgentVoiceIssue? {
        guard await AVAudioApplication.requestRecordPermission() else { return .micRefused }
        return switch await Self.askForSpeech() {
        case .authorized: nil
        case .restricted: .speechBlocked
        default: .speechRefused
        }
    }

    /// Off the main actor: the system answers on a queue of its own.
    private nonisolated static func askForSpeech() async -> SFSpeechRecognizerAuthorizationStatus {
        await withCheckedContinuation { answer in SFSpeechRecognizer.requestAuthorization { answer.resume(returning: $0) } }
    }

    func support(_ language: AgentVoiceLanguage) -> AgentVoiceSupport {
        guard let recognizer = recognizer(language) else { return .missing }
        if recognizer.supportsOnDeviceRecognition { return .onDevice }
        return recognizer.isAvailable ? .online : .offline
    }

    private func recognizer(_ language: AgentVoiceLanguage) -> SFSpeechRecognizer? {
        if recognizers[language] == nil { recognizers[language] = SFSpeechRecognizer(locale: Locale(identifier: language.locale())) }
        return recognizers[language]
    }

    func start(_ language: AgentVoiceLanguage, onDevice: Bool, heard: @escaping @MainActor (AgentVoiceHeard) -> Void) throws {
        cancel()
        guard let recognizer = recognizer(language) else { throw Call.NoMicrophone() }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        request.requiresOnDeviceRecognition = onDevice
        request.addsPunctuation = true
        request.taskHint = .dictation
        let engine = AVAudioEngine()
        (self.request, self.engine, self.heard, transcript) = (request, engine, heard, AgentVoiceTranscript())
        run += 1
        do {
            try AgentVoiceSession.shared.listen()
            try open(engine, request)
        } catch {
            cancel()
            throw error
        }
        task = recognizer.recognitionTask(with: request, resultHandler: Self.results { [weak self, run] in self?.took($0, run) })
        watching = AgentVoiceSession.watch(reading: false) { [weak self] in self?.heard?(.ended($0)) }
        watching.append(NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.reopen() }  // queue: .main
        })
    }

    private func open(_ engine: AVAudioEngine, _ request: SFSpeechAudioBufferRecognitionRequest) throws {
        let input = engine.inputNode, format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { throw Call.NoMicrophone() }  // a tap at 0 Hz raises
        input.installTap(onBus: 0, bufferSize: 1024, format: format, block: Self.tap(into: request))
        engine.prepare()
        try engine.start()
    }

    /// Headphones that join switch the microphone, and the engine stops itself: opened again in the new format, the
    /// same press goes on.
    private func reopen() {
        guard let engine, let request, !engine.isRunning else { return }
        engine.inputNode.removeTap(onBus: 0)
        do { try open(engine, request) } catch { heard?(.ended(.noMicrophone)) }
    }

    /// On the audio thread.
    private nonisolated static func tap(into request: SFSpeechAudioBufferRecognitionRequest) -> AVAudioNodeTapBlock {
        { buffer, _ in request.append(buffer) }
    }

    private struct Result: Sendable {
        var text: String?
        var pause = false  // the recognizer closed this piece of the text
        var last = false
        var problem: AgentVoiceIssue?
    }

    private nonisolated static func results(_ took: @escaping @MainActor (Result) -> Void) -> @Sendable (SFSpeechRecognitionResult?, (any Error)?) -> Void {
        { result, error in
            let got = Result(text: result?.bestTranscription.formattedString, pause: result?.speechRecognitionMetadata != nil,
                             last: result?.isFinal == true, problem: error.map { issue($0 as NSError) })
            DispatchQueue.main.async { MainActor.assumeIsolated { took(got) } }  // in the order they came
        }
    }

    private func took(_ got: Result, _ of: Int) {
        guard of == run, let heard else { return }
        if let text = got.text {
            transcript.take(text, ended: got.pause || got.last)
            heard(.words(transcript.text))
        }
        if got.problem != nil || got.last { heard(.ended(got.problem)) }
    }

    /// Apple documents no list of these codes; one that is not known says only that it stopped.
    nonisolated static func issue(_ error: NSError) -> AgentVoiceIssue {
        switch (error.domain, error.code) {
        case ("kAFAssistantErrorDomain", 1110): .noSpeech
        case ("kLSRErrorDomain", 201): .dictationOff
        case (NSURLErrorDomain, _): .offline
        default: .failed
        }
    }

    /// The sound of a moment after the lift goes too, so the last word is not cut.
    func finish() {
        tail = Task { [weak self] in
            try? await Task.sleep(for: .seconds(TalkGate.tail))
            guard !Task.isCancelled, let self else { return }
            close()
            request?.endAudio()
        }
    }

    func cancel() {
        tail?.cancel()
        close()
        task?.cancel()
        (task, request, heard) = (nil, nil, nil)
    }

    private func close() {
        for w in watching { NotificationCenter.default.removeObserver(w) }
        watching = []
        guard let engine else { return }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        self.engine = nil
        AgentVoiceSession.shared.rest()
    }
}

@MainActor final class AgentVoiceAppleMouth: NSObject, AgentVoiceMouth, AVSpeechSynthesizerDelegate {
    var ended: (@MainActor (AgentVoiceIssue?) -> Void)?
    private let synthesizer = AVSpeechSynthesizer()
    private var voices: [AgentVoiceLanguage: AVSpeechSynthesisVoice] = [:]
    private var queue: [AVSpeechUtterance] = []
    private var watching: [NSObjectProtocol] = []

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    func speaks(_ language: AgentVoiceLanguage) -> Bool { voice(language) != nil }

    /// The iPhone's own voice for the language; a better one of the same region where the person downloaded it.
    private func voice(_ language: AgentVoiceLanguage) -> AVSpeechSynthesisVoice? {
        if let voice = voices[language] { return voice }
        let own = AVSpeechSynthesisVoice(language: language.locale())
        let better = AVSpeechSynthesisVoice.speechVoices().filter { $0.language == own?.language && $0.quality != .default && $0.voiceTraits.isEmpty }
        voices[language] = better.max { $0.quality.rawValue < $1.quality.rawValue } ?? own
        return voices[language]
    }

    func say(_ sentence: String, in language: AgentVoiceLanguage) {
        if queue.isEmpty {
            do { try AgentVoiceSession.shared.read() } catch { return lost(.interrupted(reading: true)) }
            watching = AgentVoiceSession.watch(reading: true) { [weak self] in self?.lost($0) }
        }
        let utterance = AVSpeechUtterance(string: sentence)
        utterance.voice = voice(language)
        queue.append(utterance)
        synthesizer.speak(utterance)
    }

    func stop() {
        queue = []
        synthesizer.stopSpeaking(at: .immediate)
        rest()
    }

    private func lost(_ why: AgentVoiceIssue) {
        stop()
        ended?(why)
    }

    private func rest() {
        for w in watching { NotificationCenter.default.removeObserver(w) }
        watching = []
        AgentVoiceSession.shared.rest()
    }

    /// Apple does not say on which thread this comes. One that was stopped is not in the queue any more.
    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        let said = ObjectIdentifier(utterance)
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                guard let i = self.queue.firstIndex(where: { ObjectIdentifier($0) == said }) else { return }
                self.queue.remove(at: i)
                self.ended?(nil)
                if self.queue.isEmpty { self.rest() }
            }
        }
    }
}
#endif
