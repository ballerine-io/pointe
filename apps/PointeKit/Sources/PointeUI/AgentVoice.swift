import Foundation
import Observation
import PointeKit

// Talking to an agent from the iPhone itself, with no computer between them: hold to talk, read the words and change
// them, tap Send; the reply is read aloud as it arrives. Apple's speech recognition and Apple's voice, no vendor key.
//
// The conversation's screen owns the connection. It needs four things of this file:
//   - `AgentVoice.make()`, one per conversation, and `AgentVoiceBar(voice:name:)` under it;
//   - `onSend`, called with the words only when the person taps Send, and `onCommand`, for "stop" and "back";
//   - `reply(id, text, final:)`, called with the whole text so far each time more of a reply arrives;
//   - `shown(reply)`, the same reply with the state of each sentence, for DirectReplyCard.
// The rules are AgentVoiceRules.swift's and AgentVoiceLedger.swift's; what touches the microphone and the loudspeaker is
// behind the two protocols here, so tests and UI tests run with AgentVoiceFake.swift's.

enum AgentVoiceLanguage: String, CaseIterable, Identifiable {
    case english = "en", hebrew = "he"

    var id: String { rawValue }
    var name: String { self == .hebrew ? "Hebrew" : "English" }

    /// The first of the phone's languages that is one of these.
    static func first(of preferred: [String] = Locale.preferredLanguages) -> AgentVoiceLanguage {
        preferred.lazy.compactMap(spoken).first ?? .english
    }

    /// The region of the phone's own English, where it has one.
    func locale(of preferred: [String] = Locale.preferredLanguages) -> String {
        self == .hebrew ? "he-IL" : preferred.first { Self.spoken($0) == .english && $0.contains("-") } ?? "en-US"
    }

    private static func spoken(_ tag: String) -> AgentVoiceLanguage? {
        Locale(identifier: tag).language.languageCode.flatMap { $0 == "iw" ? .hebrew : AgentVoiceLanguage(rawValue: $0.identifier) }
    }

    /// The language a sentence is read in: direct.py's `hebrew`, any Hebrew letter in it.
    static func of(_ text: String) -> AgentVoiceLanguage {
        text.unicodeScalars.contains { (0x0590...0x05FF).contains($0.value) } ? .hebrew : .english
    }
}

/// Where speech in a language becomes text on this iPhone, now.
enum AgentVoiceSupport { case onDevice, online, offline, missing }

/// What the person is told, each with its own plain line (AgentVoiceCopy). `reading`: it stopped the reply, not a press.
enum AgentVoiceIssue: Equatable {
    case micRefused, speechRefused, speechBlocked, noMicrophone, missing(AgentVoiceLanguage), offline, dictationOff
    case noSpeech, tooShort, tooLong, interrupted(reading: Bool), headphones(reading: Bool), onCall, ready, failed
    case goesToApple(AgentVoiceLanguage), voiceMissing(AgentVoiceLanguage), notTaken(String)
}

enum AgentVoiceHeard: Equatable {
    case words(String)           // all the words of this press, so far
    case ended(AgentVoiceIssue?) // nothing more comes; why, when it was not the finger
}

@MainActor protocol AgentVoiceEars: AnyObject {
    /// nil: the system has not asked the person yet.
    var permitted: Bool? { get }
    /// Asks for the microphone and for speech recognition where the system has not yet. nil: both are allowed.
    func permission() async -> AgentVoiceIssue?
    func support(_ language: AgentVoiceLanguage) -> AgentVoiceSupport
    /// Opens the microphone. `onDevice`: the sound must not leave the iPhone.
    func start(_ language: AgentVoiceLanguage, onDevice: Bool, heard: @escaping @MainActor (AgentVoiceHeard) -> Void) throws
    /// The finger lifted: the last words still come, then `.ended`.
    func finish()
    /// Closes the microphone now.
    func cancel()
}

@MainActor protocol AgentVoiceMouth: AnyObject {
    /// One sentence was said to its end (nil), or the system took the sound away and nothing more is said.
    var ended: (@MainActor (AgentVoiceIssue?) -> Void)? { get set }
    func speaks(_ language: AgentVoiceLanguage) -> Bool
    /// After the sentences it already has.
    func say(_ sentence: String, in language: AgentVoiceLanguage)
    /// At once, and what waits is dropped. `ended` is not called.
    func stop()
}

@MainActor @Observable
final class AgentVoice {
    enum Phase { case idle, starting, listening, finishing }

    private(set) var phase = Phase.idle
    /// The words of the press under way.
    private(set) var hearing = ""
    /// The words to send, spoken or typed: the person's to change. Only `send` sends them.
    var draft = ""
    private(set) var sending = false
    private(set) var issue: AgentVoiceIssue?
    /// A command Pointe caught instead of writing it in the field; `sendCaught` sends the words after all.
    private(set) var caught: API.DirectCaught?
    private(set) var ledger = AgentVoiceLedger()

    var language: AgentVoiceLanguage { didSet { defaults.set(language.rawValue, forKey: Self.languageKey) } }

    /// The words, when the person tapped Send. nil: the agent has them; else why not, and they stay in the field.
    @ObservationIgnored var onSend: (String) async -> String? = { _ in nil }
    /// `.stop` (stop the agent's work, if it works) or `.back` (leave the conversation). nil, or why not.
    @ObservationIgnored var onCommand: (AgentVoiceCommand.Kind) async -> String? = { _ in nil }

    static let languageKey = "pointe.agentVoice.language", agreedKey = "pointe.agentVoice.toApple"
    private static let agent = "agent"  // one conversation, one session in the ledger

    private let ears: AgentVoiceEars
    private let mouth: AgentVoiceMouth
    private let defaults: UserDefaults
    private let longest: Duration, settle: Duration
    private let onCall: () -> Bool
    /// Replies are read from the first words the person speaks here; nil until then, and their own choice after it.
    private var wants: Bool?
    /// The sound was taken away (a call, the headphones): nothing is read by itself until the person asks again.
    private var paused = false
    /// Replies the person talked over while they were still arriving: the rest of them is not read either.
    @ObservationIgnored private var hushed: Set<String> = []
    @ObservationIgnored private var latest: (id: String, text: String, final: Bool)?
    @ObservationIgnored private var press_ = 0  // a late word of an earlier press is nobody's
    @ObservationIgnored private var down = false
    @ObservationIgnored private var since = ContinuousClock.now
    @ObservationIgnored private var clock: Task<Void, Never>?

    /// `longest`: Apple takes a minute of sound at most for a press it turns into text on its servers. `settle`: how long
    /// the last words may take after the finger lifted.
    init(ears: AgentVoiceEars, mouth: AgentVoiceMouth, defaults: UserDefaults = .standard, longest: Duration = .seconds(58),
         settle: Duration = .seconds(3), onCall: @escaping () -> Bool = { false }) {
        (self.ears, self.mouth, self.defaults, self.longest, self.settle, self.onCall) = (ears, mouth, defaults, longest, settle, onCall)
        language = defaults.string(forKey: Self.languageKey).flatMap(AgentVoiceLanguage.init) ?? .first()
        mouth.ended = { [weak self] in self?.mouthEnded($0) }
    }

    var notice: String? { issue.map(AgentVoiceCopy.line) }
    var speaking: Bool { ledger.playing != nil }
    /// A reply was cut, and nothing is being read: "continue" reads on from the first sentence not heard.
    var canContinue: Bool { !speaking && ledger.unheard(Self.agent)?.state == .cut }
    var readsAloud: Bool {
        get { wants == true && !paused }
        set {
            (wants, paused) = (newValue, false)
            if !newValue { quiet() }
        }
    }

    // MARK: hold to talk

    func press() {
        guard phase == .idle, !sending else { return }
        quiet()
        (issue, caught, paused) = (nil, nil, false)
        guard !onCall() else { return issue = .onCall }
        (phase, down, since, hearing) = (.starting, true, .now, "")
        press_ += 1
        let mine = press_
        Task { await open(mine) }
    }

    private func open(_ mine: Int) async {
        let asks = ears.permitted == nil  // the system's question takes the touch away
        let refused = await ears.permission()
        guard press_ == mine, phase == .starting else { return }
        let support = ears.support(language)
        let problem: AgentVoiceIssue? = if let refused { refused }
            else if support == .missing { .missing(language) }
            else if support == .offline { .offline }
            else if support == .online, !agreed { .goesToApple(language) }
            else if asks { .ready }
            else if !down { .tooShort }
            else { nil }
        if let problem { return finished(problem) }
        do {
            try ears.start(language, onDevice: support == .onDevice) { [weak self] heard in self?.heard(heard, mine) }
        } catch {
            return finished(.noMicrophone)
        }
        phase = .listening
        after(longest, mine) { $0.finished(.tooLong) }
    }

    func release() {
        guard down else { return }
        down = false
        guard phase == .listening else { return }  // still starting: `open` sees the finger is gone
        if hearing.isEmpty, since.duration(to: .now) < .seconds(TalkStyle.shortPress) { return finished(.tooShort) }
        phase = .finishing
        after(settle, press_) { $0.finished(nil) }
        ears.finish()
    }

    /// VoiceOver's activate: opens, then closes.
    func toggle() { phase == .idle ? press() : release() }

    private func heard(_ heard: AgentVoiceHeard, _ mine: Int) {
        guard press_ == mine, phase == .listening || phase == .finishing else { return }
        switch heard {
        case .words(let words): hearing = words
        case .ended(let why): finished(why)
        }
    }

    /// The press is over, however it ended. Its words go to the field, unless they are a command said to its end.
    private func finished(_ why: AgentVoiceIssue?) {
        let lifted = phase == .finishing, words = PythonText.strip(hearing)
        clock?.cancel()
        ears.cancel()
        press_ += 1
        (phase, down, hearing) = (.idle, false, "")
        if words.isEmpty {
            issue = why ?? .noSpeech
        } else {
            if wants == nil { wants = true }
            // After the lift a recognizer's own complaint says nothing the person can use: the words are there.
            issue = why == .noSpeech || (lifted && why == .failed) ? nil : why
            if why != nil && issue != nil || !caughtCommand(words) { draft = PythonText.strip("\(draft) \(words)") }
        }
        pump()
    }

    private func after(_ time: Duration, _ mine: Int, _ then: @escaping @MainActor (AgentVoice) -> Void) {
        clock?.cancel()
        clock = Task { [weak self] in
            try? await Task.sleep(for: time)
            if !Task.isCancelled, let self, press_ == mine { then(self) }
        }
    }

    // MARK: the sound that goes to Apple

    private var agreed: Bool { (defaults.stringArray(forKey: Self.agreedKey) ?? []).contains(language.rawValue) }

    /// The person read that speech in this language is sent to Apple, and uses it.
    func agree() {
        guard case .goesToApple(let language) = issue else { return }
        defaults.set((defaults.stringArray(forKey: Self.agreedKey) ?? []) + [language.rawValue], forKey: Self.agreedKey)
        issue = nil
    }

    func dismiss() { issue = nil }

    // MARK: what Pointe catches itself

    /// Whether the words were a command that could be carried out. One that could not ("go on", with nothing cut) is
    /// words for the agent, and so are words for Pointe by name: only a computer's Pointe answers those.
    private func caughtCommand(_ words: String) -> Bool {
        var command = AgentVoiceCommand.of(words)
        if command?.kind == .pointe { command = AgentVoiceCommand.of(command?.rest ?? "") }  // "Pointe, go back"
        let did: String
        switch command?.kind {
        case .again where again(): did = "Said the last reply again"
        case .go_on where goOn(): did = "Went on with the reply"
        case .stop: did = "Stopped"
        case .back: did = "Left the conversation"
        default: return false
        }
        caught = API.DirectCaught(kind: command?.kind.rawValue, said: words, did: did)
        if let kind = command?.kind, kind == .stop || kind == .back {
            Task { if let why = await onCommand(kind) { issue = .notTaken(why) } }
        }
        return true
    }

    /// The conversation's buttons, as DirectActions names them: "continue", "again", "stop", "back". nil, or why not.
    func act(_ action: String) async -> String? {
        switch action {
        case "continue": return goOn() ? nil : "There is nothing more to read."
        case "again": return again() ? nil : "There is no reply to say again yet."
        case "stop":
            quiet()
            return await onCommand(.stop)
        default:
            quiet()
            return await onCommand(.back)
        }
    }

    // MARK: send

    func send() async {
        let words = PythonText.strip(draft)
        if !words.isEmpty, await deliver(words) { draft = "" }
    }

    /// "Send to mika instead": the caught words, as they were said.
    func sendCaught() async {
        if let caught { _ = await deliver(caught.said) }
    }

    private func deliver(_ words: String) async -> Bool {
        guard phase == .idle, !sending else { return false }
        quiet()
        hushed = []  // what the agent says from here on is its answer to these words
        (sending, issue) = (true, nil)
        let why = await onSend(words)
        sending = false
        if let why { issue = .notTaken(why) } else { caught = nil }
        return why == nil
    }

    // MARK: the reply, read aloud

    /// A reply of the agent's, as it stands now: its whole text so far. Never Pointe's own line about a failed turn.
    func reply(_ id: String, _ text: String, final: Bool) {
        latest = (id, text, final)
        guard readsAloud || ledger.get(id) != nil else { return }  // one it knows is kept whole for the screen
        sync(id, text, final)
        if !readsAloud || hushed.contains(id) { ledger.cut(id) }
        pump()
    }

    /// The agent did not confirm a stop: its answer is shown and never read.
    func silence(_ id: String) {
        if ledger.get(id) == nil { ledger.sync(id, session: Self.agent, text: "", parts: AgentVoiceParts(spoken: [], screen: "", how: .fit), final: false) }
        ledger.silence(id)
    }

    /// The reply with the state of each sentence; as it came when it is not one that is read.
    func shown(_ reply: API.DirectReply) -> API.DirectReply {
        guard let r = ledger.get(reply.id) else { return reply }
        var out = reply
        (out.state, out.screen, out.silenced) = (r.state.rawValue, r.screen, r.silenced)
        out.sentences = r.sentences.map { API.DirectSentence(text: $0.text, state: $0.state.rawValue) }
        return out
    }

    /// The screen is gone: the microphone closes, the reading stops. The words stay, and are not sent.
    func leave() {
        paused = true
        if phase != .idle { finished(hearing.isEmpty ? .tooShort : .interrupted(reading: false)) }
        issue = nil
        quiet()
    }

    private func sync(_ id: String, _ text: String, _ final: Bool) {
        var missing: AgentVoiceLanguage?
        // All that can be read: the agent was given no length to keep to, as it is on a call with a computer.
        let parts = AgentVoiceParts.split(text, words: 100_000, sentences: 10_000, final: final) { [mouth] sentence in
            guard let said = AgentVoiceText.speakable(sentence) else { return nil }
            let language = AgentVoiceLanguage.of(said)
            guard mouth.speaks(language) else { missing = language; return nil }
            return said
        }
        if let missing { issue = .voiceMissing(missing) }
        ledger.sync(id, session: Self.agent, text: text, parts: parts, final: final)
    }

    /// What may be said now, to the mouth: never over the person, a call, or another reply.
    private func pump() {
        guard phase == .idle, readsAloud, !onCall() else { return }
        let next = ledger.playing ?? ledger.records.first { r in !r.silenced && r.sentences.contains { $0.state == .waiting } }?.id
        if let next { say(ledger.take(next)) }
    }

    private func say(_ sentences: [String]) {
        for s in sentences where speaking { mouth.say(s, in: .of(s)) }  // the mouth may say at once that it cannot
    }

    private func mouthEnded(_ why: AgentVoiceIssue?) {
        guard speaking else { return }
        if let why {
            quiet()
            (paused, issue) = (true, why)
        } else {
            ledger.mouthStopped()
            pump()
        }
    }

    /// The reading stops at once. What was not heard stays on the screen, and is read only if the person asks.
    private func quiet() {
        if speaking {
            mouth.stop()
            ledger.mouthStopped(interrupted: true)
        }
        if let latest, !latest.final { hushed.insert(latest.id) }
        for r in ledger.records where r.sentences.contains(where: { $0.state == .waiting }) { ledger.cut(r.id) }
    }

    private func goOn() -> Bool {
        guard phase == .idle, !onCall(), !speaking, let id = ledger.unheard(Self.agent)?.id else { return false }
        (paused, wants) = (false, true)
        hushed.remove(id)
        say(ledger.goOn(id))
        return speaking
    }

    private func again() -> Bool {
        guard phase == .idle, !onCall(), let latest, !(ledger.get(latest.id)?.silenced ?? false) else { return false }
        quiet()
        (paused, wants) = (false, true)
        hushed.remove(latest.id)
        sync(latest.id, latest.text, latest.final)
        say(ledger.again(latest.id))
        return speaking
    }
}
