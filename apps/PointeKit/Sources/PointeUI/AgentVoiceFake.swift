import Foundation

// The microphone and the voice with neither, for tests of the screens: what a test says is heard, and what would be
// read is kept. A Debug build started with `-agentVoiceFake "<words>"` uses them (AgentVoice.make): each press hears
// those words.

@MainActor final class AgentVoiceFakeEars: AgentVoiceEars {
    var permitted: Bool? = true
    var refusal: AgentVoiceIssue?
    var has: [AgentVoiceLanguage: AgentVoiceSupport] = [:]  // a language not named is heard on the device
    var opens = true
    /// Heard on every press, with no test to say it.
    var script: String?
    private(set) var starts = 0
    private(set) var lastOnDevice: Bool?
    private var heard: (@MainActor (AgentVoiceHeard) -> Void)?
    private var closed: (@MainActor (AgentVoiceHeard) -> Void)?

    var isOpen: Bool { heard != nil }

    init(script: String? = nil) { self.script = script }

    func permission() async -> AgentVoiceIssue? {
        await Task.yield()
        permitted = refusal == nil
        return refusal
    }

    func support(_ language: AgentVoiceLanguage) -> AgentVoiceSupport { has[language] ?? .onDevice }

    func start(_ language: AgentVoiceLanguage, onDevice: Bool, heard: @escaping @MainActor (AgentVoiceHeard) -> Void) throws {
        struct Closed: Error {}
        guard opens else { throw Closed() }
        (starts, lastOnDevice, self.heard) = (starts + 1, onDevice, heard)
        if let script { heard(.words(script)) }
    }

    func finish() { if script != nil { end() } }
    func cancel() { (heard, closed) = (nil, heard ?? closed) }

    func hear(_ words: String) { heard?(.words(words)) }
    func end(_ why: AgentVoiceIssue? = nil) { heard?(.ended(why)) }
    /// The recognizer of an earlier press, still talking.
    func hearLate(_ words: String) { closed?(.words(words)); closed?(.ended(nil)) }
}

@MainActor final class AgentVoiceFakeMouth: AgentVoiceMouth {
    var ended: (@MainActor (AgentVoiceIssue?) -> Void)?
    var speaks: Set<AgentVoiceLanguage> = [.english, .hebrew]
    /// Each sentence ends by itself after this long, with no test to end it.
    var takes: Duration?
    /// The system does not give the sound for the next sentence: told at once, as Apple's voice does.
    var broken = false
    private(set) var said: [String] = []
    private(set) var languages: [AgentVoiceLanguage] = []
    private(set) var stops = 0
    private var left = 0

    init(takes: Duration? = nil) { self.takes = takes }

    func speaks(_ language: AgentVoiceLanguage) -> Bool { speaks.contains(language) }

    func say(_ sentence: String, in language: AgentVoiceLanguage) {
        if broken {
            broken = false
            return lose(.interrupted(reading: true))
        }
        said.append(sentence)
        languages.append(language)
        left += 1
        guard let takes, left == 1 else { return }
        let before = stops
        Task {
            while true {
                try? await Task.sleep(for: takes)
                guard stops == before, left > 0 else { return }
                let last = left == 1
                endOne()
                if last { return }
            }
        }
    }

    func stop() { (stops, left) = (stops + 1, 0) }

    func endOne() {
        left = max(0, left - 1)
        ended?(nil)
    }
    func lose(_ why: AgentVoiceIssue) { ended?(why) }
}
