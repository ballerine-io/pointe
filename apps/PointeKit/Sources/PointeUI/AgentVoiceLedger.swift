import Foundation

/// Every reply of the conversation, one record each, a state per sentence: a port of pointe/direct.py's `Ledger`, held to
/// it by tests/fixtures/direct_contract.json. The mouth takes sentences from here and only from here, so a sentence is
/// said once: again only when it was cut, or when the person asks ("again").
struct AgentVoiceLedger: Equatable {
    enum State: String { case waiting, speaking, heard, cut, shown }

    struct Sentence: Equatable {
        let text: String
        var state = State.waiting
        var said = 0     // how many times it went to the mouth
        var cuts = 0     // how many times it was cut while being said
        var out = false  // handed to the mouth, and its utterance has not ended yet
    }

    struct Record: Equatable, Identifiable {
        let id: String
        let session: String
        var at = Date()
        var text = ""  // the whole reply as the agent wrote it, so far
        var sentences: [Sentence] = []
        var screen = ""
        var how = AgentVoiceParts.How.fit
        var final = false
        var error = false     // Pointe's own words about a failed turn, never the agent's
        var silenced = false  // a stop that could not be confirmed: its answer is shown, never read
        var replays = 0
        fileprivate var confirm: [Unicode.Scalar] = []  // words the mouth reported said that do not complete a sentence yet

        var state: State {
            let states = Set(sentences.map(\.state))
            return [.speaking, .cut, .waiting, .heard].first(where: states.contains) ?? .shown
        }
    }

    static let keep = 60
    private(set) var records: [Record] = []  // oldest first
    private(set) var playing: String?        // the record whose sentences the mouth holds now

    func get(_ id: String) -> Record? { records.first { $0.id == id } }
    func last(_ session: String) -> Record? { records.last { $0.session == session && !$0.error } }

    /// The newest reply of this agent with something not yet heard.
    func unheard(_ session: String) -> Record? {
        records.last { r in r.session == session && !r.silenced && r.sentences.contains { $0.state == .waiting || $0.state == .cut } }
    }

    /// The reply as it stands now: a first look, more of it, or its final text. Sentences that already went to the mouth
    /// stay as they were said; only the ones still waiting follow the new text.
    mutating func sync(_ id: String, session: String, text: String, parts: AgentVoiceParts, final: Bool, error: Bool = false) {
        if get(id) == nil {
            records.append(Record(id: id, session: session, error: error))
            if records.count > Self.keep { records.removeFirst(records.count - Self.keep) }
        }
        change(id) { r in
            if r.final, !final { return }  // a late piece of a reply already whole
            let started = r.sentences.filter { $0.state != .waiting && $0.state != .shown }
            let silenced = r.silenced
            r.sentences = started + parts.spoken.dropFirst(started.count).map { Sentence(text: $0, state: silenced ? .shown : .waiting) }
            (r.text, r.screen, r.how, r.final) = (text, parts.screen, parts.how, final)
        }
    }

    /// The sentences that wait, in order, handed to the mouth now. Each is handed over once.
    mutating func take(_ id: String) -> [String] {
        guard get(id)?.silenced == false else { return [] }
        return hand(id) { $0.state == .waiting }
    }

    /// "Go on": the sentences not heard, from the first.
    mutating func goOn(_ id: String) -> [String] {
        guard get(id)?.silenced == false else { return [] }
        change(id) { r in for i in r.sentences.indices where r.sentences[i].state == .cut { r.sentences[i].state = .waiting } }
        return take(id)
    }

    /// "Again": the one way a heard sentence is said twice. The said part of the reply, whole.
    mutating func again(_ id: String) -> [String] {
        guard get(id)?.silenced == false else { return [] }
        let out = hand(id) { $0.state != .shown }
        if !out.isEmpty { change(id) { r in (r.replays, r.confirm) = (r.replays + 1, []) } }
        return out
    }

    private mutating func hand(_ id: String, _ which: (Sentence) -> Bool) -> [String] {
        var out: [String] = []
        change(id) { r in
            for i in r.sentences.indices where which(r.sentences[i]) {
                (r.sentences[i].state, r.sentences[i].out) = (.speaking, true)
                r.sentences[i].said += 1
                out.append(r.sentences[i].text)
            }
        }
        if !out.isEmpty { playing = id }
        return out
    }

    /// The mouth reports words it played: each sentence they complete is heard.
    mutating func mouthSaid(_ text: String) {
        let said = Self.plain(text)
        guard let playing, !said.isEmpty else { return }
        change(playing) { r in
            let speaking = r.sentences.indices.filter { r.sentences[$0].state == .speaking }
            var buffer = r.confirm.isEmpty ? said : r.confirm + [" "] + said
            guard let first = speaking.first.map({ Self.plain(r.sentences[$0].text) }),
                  first.starts(with: buffer) || buffer.starts(with: first) else { return }  // not this reply's words
            for i in speaking {
                let words = Self.plain(r.sentences[i].text)
                guard buffer.starts(with: words) else { break }
                r.sentences[i].state = .heard
                buffer = Array(buffer.dropFirst(words.count).drop { $0 == " " })
            }
            r.confirm = buffer
        }
    }

    /// The mouth went quiet. Not interrupted: one utterance ended, so the first sentence still out was heard.
    /// Interrupted: what it had not reported said is cut (`heardChars`, where the mouth reports no words: how far it got).
    mutating func mouthStopped(interrupted: Bool = false, heardChars: Int? = nil) {
        guard let id = playing else { return }
        guard get(id) != nil else { return playing = nil }
        guard interrupted else {
            change(id) { r in
                guard let i = r.sentences.firstIndex(where: \.out) else { return }
                r.sentences[i].out = false
                if r.sentences[i].state == .speaking { r.sentences[i].state = .heard }
            }
            if get(id)?.sentences.contains(where: \.out) != true {
                playing = nil
                change(id) { $0.confirm = [] }
            }
            return
        }
        playing = nil
        change(id) { r in
            let estimate = r.sentences.contains { $0.state == .heard } ? nil : heardChars
            var at = 0
            for i in r.sentences.indices where r.sentences[i].state == .speaking {
                at += r.sentences[i].text.unicodeScalars.count + 1
                if let estimate, at <= estimate {
                    r.sentences[i].state = .heard
                } else {
                    r.sentences[i].state = .cut
                    r.sentences[i].cuts += 1
                }
            }
            for i in r.sentences.indices { r.sentences[i].out = false }
            r.confirm = []
        }
    }

    /// The person spoke over it: what was not heard stays on the screen, and is said only if they ask.
    mutating func cut(_ id: String) {
        guard get(id) != nil else { return }
        change(id) { r in
            for i in r.sentences.indices {
                if r.sentences[i].state == .speaking { r.sentences[i].cuts += 1 }
                if [.speaking, .waiting].contains(r.sentences[i].state) { r.sentences[i].state = .cut }
                r.sentences[i].out = false
            }
            r.confirm = []
        }
        if playing == id { playing = nil }
    }

    /// A stop the agent did not confirm: its answer is shown and never read.
    mutating func silence(_ id: String) {
        change(id) { r in
            r.silenced = true
            for i in r.sentences.indices {
                if r.sentences[i].state != .heard { r.sentences[i].state = .shown }
                r.sentences[i].out = false
            }
        }
    }

    /// Every sentence that went to the mouth more often than the rules allow: once, once more for each time it was cut,
    /// and once per "again". Empty by construction; the tests check it.
    var saidTwice: [String] {
        records.flatMap { r in r.sentences.filter { $0.said > 1 + $0.cuts + r.replays }.map(\.text) }
    }

    private mutating func change(_ id: String, _ how: (inout Record) -> Void) {
        if let i = records.firstIndex(where: { $0.id == id }) { how(&records[i]) }
    }

    /// The words alone, lower case, one space between: what the mouth's report is compared by.
    private static func plain(_ text: String) -> [Unicode.Scalar] {
        var out: [Unicode.Scalar] = [], gap = false
        for c in text.lowercased().unicodeScalars {
            guard PythonText.isLetter(c) else { gap = true; continue }
            if gap, !out.isEmpty { out.append(" ") }
            gap = false
            out.append(c)
        }
        return out
    }
}
