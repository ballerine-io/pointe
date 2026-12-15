import Foundation

// The rules of a direct conversation, for an iPhone that talks to an agent with no computer between them: a port of
// pointe/direct.py (`command`, `split`). Both run the cases of tests/fixtures/direct_contract.json, and
// tests/test_direct_contract.py compares the phrases themselves. Change direct.py, the cases and this file together.

/// What the words ask of Pointe itself ("stop", "again"). Only a whole short utterance is a command; the same words
/// inside a sentence ("go back to the second option") are for the agent.
struct AgentVoiceCommand: Equatable {
    enum Kind: String, CaseIterable { case back, stop, again, go_on, pointe, relay }
    let kind: Kind
    var rest = ""  // pointe: the words after the name

    /// Anything longer is words for the agent.
    static let wordsAtMost = 6

    static func of(_ text: String) -> AgentVoiceCommand? {
        let said = PythonText.strip(text)
        guard !said.isEmpty else { return nil }
        if let rest = pointe.group(1, in: said) { return AgentVoiceCommand(kind: .pointe, rest: PythonText.strip(rest)) }
        if relay.matches(said) { return AgentVoiceCommand(kind: .relay) }
        guard word.count(in: said) <= wordsAtMost else { return nil }
        return phrases.first { $0.pattern.matches(said) }.map { AgentVoiceCommand(kind: $0.kind) }
    }

    // direct.py's own patterns, letter for letter: the test looks for each one here.
    private static let lead = #"^\W*(?:(?:ok(?:ay)?|so|and|please|now|אוקיי|אוקי|טוב|בבקשה)\W+)*"#
    private static let tail = #"(?:\W+(?:please|now|בבקשה|עכשיו))*\W*$"#
    private static let commands: [(Kind, String)] = [
        (.back, #"back|go back|orchestrator mode|all sessions(?: mode)?|back to (?:pointe|the orchestrator|orchestrator mode|all sessions(?: mode)?)|ת?חזו?רי?|ת?חזו?רי? (?:לפוינט|אחורה|למצב מתזמר|למתזמר)|מצב מתזמר"#),
        (.stop, #"stop|stop it|stop that|quiet|be quiet|enough|hush|ת?עצרי|ת?עצור|די|שקט|מספיק|תפסיקי?"#),
        (.again, #"again|say (?:that|it) again|repeat (?:that|it)|one more time|come again|שוב|עוד פעם|ת?חזו?רי? על זה|תגידי? (?:את זה )?שוב"#),
        (.go_on, #"go on|continue|keep going|carry on|go ahead and continue|ת?משיכי|ת?משיך|המשך|המשיכי"#),
    ]
    private static let phrases = commands.map { (kind: $0.0, pattern: PythonText.Pattern(lead + "(?:" + $0.1 + ")" + tail)) }
    private static let pointe = PythonText.Pattern(#"^\W*(?:hey\W+|היי\W+)?(?:pointe|פוינט)\b\W*(\S.*)$"#, dotAll: true)
    private static let relay = PythonText.Pattern(#"^\W*(?:(?:please|now)\W+)*(?:send|give|pass|forward|relay|tell)\s+(?:that|this|it|(?:her|his|its|their|the)\s+(?:answer|reply))\s+to\s+\S|^\W*(?:ת?עבירי?|ת?שלחי?|שלח|העבר)\s+את\s+(?:זה|התשובה)\s+ל"#)
    private static let word = PythonText.Pattern(#"[\w']+"#)
}

/// The said part of a reply and the part that is only shown. In order: the agent's own `[[tts:text]]` block; else what
/// stands before a `---` line; else the leading sentences that fit its reply length. The same text always gives the same
/// parts, and a longer text of the same reply only adds sentences.
struct AgentVoiceParts: Equatable {
    enum How: String { case tts, rule, fit, screen }

    var spoken: [String]  // the sentences to say, cleaned for speech, in order
    var screen: String    // what is only shown; "" when everything is said
    var how: How
    var closed = true     // the spoken part is whole: no later text of this reply can add to it

    private static let open = "[[tts:text]]", close = "[[/tts:text]]"
    private static let rule = PythonText.Pattern(#"^[ \t]*-{3,}[ \t]*$"#, multiline: true)
    private static let end = PythonText.Pattern(#"(?<=[.!?…])["'”’)]*\s+|\n{2,}"#)
    private static let word = PythonText.Pattern(#"[^\W_]+(?:['’][^\W_]+)*"#)
    /// The agent may run this far over its length before the reading stops and the rest is shown.
    private static let over = 1.5

    /// `final` false: the reply is still arriving, so its last sentence is held back. `clean` makes a sentence speakable,
    /// or gives nil for one that cannot be read: the reading stops there.
    static func split(_ text: String, words most: Int, sentences limit: Int, final: Bool = true,
                      clean: (String) -> String? = { $0 }) -> AgentVoiceParts {
        var (how, source, closed, shown) = (How.fit, text, final, "")
        if let (head, rest) = PythonText.partition(text, open) {
            let ended = PythonText.partition(rest, close)
            (how, source, closed) = (.tts, ended?.0 ?? rest, ended != nil || final)
            shown = PythonText.strip(closed ? head + (ended?.1 ?? "") : head)
        } else if let (before, after) = rule.around(text) {
            (how, source, closed, shown) = (.rule, before, true, PythonText.strip(after))
        }
        var found = sentences(source)
        if !closed, !found.isEmpty { found.removeLast() }  // it may still grow, or be corrected
        var spoken: [String] = []
        var count = 0, at = 0
        while at < found.count {
            let said = clean(found[at]).map(PythonText.strip) ?? ""
            let n = words(said)
            let tooLong = Double(count + n) > Double(most) * over || spoken.count >= limit * (how == .fit ? 1 : 2)
            if said.isEmpty || (!spoken.isEmpty && tooLong) || (spoken.isEmpty && n > most * 3) { break }
            spoken.append(said)
            count += n
            at += 1
        }
        if closed {
            shown = [PythonText.strip(found[at...].joined(separator: " ")), shown].filter { !$0.isEmpty }.joined(separator: "\n\n")
            if spoken.isEmpty {
                how = .screen
                if shown.isEmpty { shown = PythonText.strip(text) }
            }
        }
        return AgentVoiceParts(spoken: spoken, screen: shown, how: how, closed: closed)
    }

    static func sentences(_ text: String) -> [String] {
        end.split(PythonText.strip(text)).map(PythonText.strip).filter { !$0.isEmpty }
    }

    static func words(_ text: String) -> Int { word.count(in: text) }
}

/// Python's text rules, where Foundation's differ: what `\w`, `\s` and `strip` take. With points under its letters a
/// Hebrew word is several words to Python and one to ICU, and the two sides must count the same.
enum PythonText {
    private static let letters = #"\p{L}\p{N}_"#
    private static let spaces = #"\t-\r\x1C-\x20\x85\p{Z}"#

    static func isSpace(_ c: Unicode.Scalar) -> Bool {
        switch c.value {
        case 0x09...0x0D, 0x1C...0x20, 0x85: true
        default: [.spaceSeparator, .lineSeparator, .paragraphSeparator].contains(c.properties.generalCategory)
        }
    }

    /// A letter or a digit, not an underscore: what `[\W_]` leaves.
    static func isLetter(_ c: Unicode.Scalar) -> Bool {
        switch c.properties.generalCategory {
        case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter, .decimalNumber, .letterNumber, .otherNumber: true
        default: false
        }
    }

    static func strip(_ text: String) -> String {
        let all = text.unicodeScalars
        guard let first = all.firstIndex(where: { !isSpace($0) }), let last = all.lastIndex(where: { !isSpace($0) }) else { return "" }
        return String(all[first...last])
    }

    /// The text before and after the first `mark`; nil when it is not there.
    static func partition(_ text: String, _ mark: String) -> (String, String)? {
        text.range(of: mark, options: .literal).map { (String(text[..<$0.lowerBound]), String(text[$0.upperBound...])) }
    }

    /// A pattern as Python's `re` reads it, case ignored.
    struct Pattern: @unchecked Sendable {  // NSRegularExpression is immutable, and documented as safe on any thread
        private let regex: NSRegularExpression

        init(_ python: String, dotAll: Bool = false, multiline: Bool = false) {
            var options: NSRegularExpression.Options = [.caseInsensitive, .useUnixLineSeparators]
            if dotAll { options.insert(.dotMatchesLineSeparators) }
            if multiline { options.insert(.anchorsMatchLines) }
            let icu = python.replacingOccurrences(of: #"[\w']"#, with: "[\(letters)']")
                .replacingOccurrences(of: #"\W"#, with: "[^\(letters)]")
                .replacingOccurrences(of: #"\b"#, with: "(?:(?<=[\(letters)])(?![\(letters)])|(?<![\(letters)])(?=[\(letters)]))")
                .replacingOccurrences(of: #"\s"#, with: "[\(spaces)]")
                .replacingOccurrences(of: #"\S"#, with: "[^\(spaces)]")
            regex = try! NSRegularExpression(pattern: icu, options: options)  // a constant of this file: the tests compile each
        }

        private func all(_ text: String) -> [NSTextCheckingResult] { regex.matches(in: text, range: NSRange(text.startIndex..., in: text)) }

        func matches(_ text: String) -> Bool { regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil }
        func count(in text: String) -> Int { all(text).count }

        func group(_ n: Int, in text: String) -> String? {
            regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text))
                .map { (text as NSString).substring(with: $0.range(at: n)) }
        }

        /// The text before and after the first match.
        func around(_ text: String) -> (String, String)? {
            regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)).map {
                ((text as NSString).substring(to: $0.range.location), (text as NSString).substring(from: $0.range.upperBound))
            }
        }

        func split(_ text: String) -> [String] {
            var out: [String] = [], at = 0
            for match in all(text) {
                out.append((text as NSString).substring(with: NSRange(location: at, length: match.range.location - at)))
                at = match.range.upperBound
            }
            return out + [(text as NSString).substring(from: at)]
        }
    }
}
