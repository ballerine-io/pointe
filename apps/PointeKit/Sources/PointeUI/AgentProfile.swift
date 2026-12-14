import Observation
import PointeKit
import SwiftUI

// An agent's conversation profile (docs/features/direct-conversation.md, "The agent's profile"): how Pointe says its
// name, its voice, the language and length it should answer in, your style note, how your words reach it, and the
// stricter choices. The same fields as the page (ui_direct.html) and `pointe agent set`, kept by the Mac in
// agents.json (agent_profile.py) and saved one at a time as they change. The Mac's labels, choices and refusals are
// shown as they came, and so is the exact brief the agent receives.

extension API {
    struct AgentProfile: Decodable, Equatable {
        var say_as: [String: String] = [:]
        var refer = "it"
        var voice = ""
        var voice_fallback: [String: String] = [:]
        var speed: Double? = nil
        var language = "follow"
        var length = "concise"
        var style = ""
        var call_me = ""
        var long_replies = "short"
        var code = "screen"
        var pipe = "word"
        var read_back = false
        var after_pointe = false
        var leave_after = 0
        var notes = true

        enum CodingKeys: String, CodingKey {
            case say_as, refer, voice, voice_fallback, speed, language, length, style, call_me, long_replies, code, pipe, read_back,
                 after_pointe, leave_after, notes
        }

        init() {}

        /// A field a Mac does not send keeps the default the Mac itself would give it.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            say_as = (try? c.decode([String: String].self, forKey: .say_as)) ?? [:]
            refer = (try? c.decode(String.self, forKey: .refer)) ?? "it"
            voice = (try? c.decode(String.self, forKey: .voice)) ?? ""
            voice_fallback = (try? c.decode([String: String].self, forKey: .voice_fallback)) ?? [:]
            speed = try? c.decode(Double.self, forKey: .speed)
            language = (try? c.decode(String.self, forKey: .language)) ?? "follow"
            length = (try? c.decode(String.self, forKey: .length)) ?? "concise"
            style = (try? c.decode(String.self, forKey: .style)) ?? ""
            call_me = (try? c.decode(String.self, forKey: .call_me)) ?? ""
            long_replies = (try? c.decode(String.self, forKey: .long_replies)) ?? "short"
            code = (try? c.decode(String.self, forKey: .code)) ?? "screen"
            pipe = (try? c.decode(String.self, forKey: .pipe)) ?? "word"
            read_back = (try? c.decode(Bool.self, forKey: .read_back)) ?? false
            after_pointe = (try? c.decode(Bool.self, forKey: .after_pointe)) ?? false
            leave_after = (try? c.decode(Int.self, forKey: .leave_after)) ?? 0
            notes = (try? c.decode(Bool.self, forKey: .notes)) ?? true
        }
    }

    /// What the Mac offers for a field: a list, or values with the words that name them.
    struct AgentProfileChoices: Decodable, Equatable {
        var refer: [String] = []
        var language: [String: String] = [:]
        var length: [String] = []
        var long_replies: [String: String] = [:]
        var code: [String: String] = [:]
        var pipe: [String: String] = [:]
        var speed: [Double] = []

        enum CodingKeys: String, CodingKey { case refer, language, length, long_replies, code, pipe, speed }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            refer = (try? c.decode([String].self, forKey: .refer)) ?? []
            language = (try? c.decode([String: String].self, forKey: .language)) ?? [:]
            length = (try? c.decode([String].self, forKey: .length)) ?? []
            long_replies = (try? c.decode([String: String].self, forKey: .long_replies)) ?? [:]
            code = (try? c.decode([String: String].self, forKey: .code)) ?? [:]
            pipe = (try? c.decode([String: String].self, forKey: .pipe)) ?? [:]
            speed = (try? c.decode([Double].self, forKey: .speed)) ?? []
        }
    }

    /// `GET /voice/agents/<name>/profile`: every field, which of them the brief carries, the brief itself, and how the
    /// agent's framework receives it.
    struct AgentProfileView: Decodable, Equatable {
        let agent: String
        var profile = AgentProfile()
        var fields: [String: String] = [:]
        var sent: [String] = []
        var brief = ""
        var how = ""
        var agents_md = ""
        var adherence = ""
        var choices = AgentProfileChoices()

        enum CodingKeys: String, CodingKey { case agent, profile, fields, sent, brief, how, agents_md, adherence, choices }

        init(agent: String) { self.agent = agent }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            agent = try c.decode(String.self, forKey: .agent)
            profile = try c.decode(AgentProfile.self, forKey: .profile)
            fields = (try? c.decode([String: String].self, forKey: .fields)) ?? [:]
            sent = (try? c.decode([String].self, forKey: .sent)) ?? []
            brief = (try? c.decode(String.self, forKey: .brief)) ?? ""
            how = (try? c.decode(String.self, forKey: .how)) ?? ""
            agents_md = (try? c.decode(String.self, forKey: .agents_md)) ?? ""
            adherence = (try? c.decode(String.self, forKey: .adherence)) ?? ""
            choices = (try? c.decode(AgentProfileChoices.self, forKey: .choices)) ?? AgentProfileChoices()
        }
    }

    /// The profile routes answer a refusal as plain text, the Mac's one sentence ("The style note is up to 300 letters").
    private func profileCall(_ name: String, method: String, body: [String: Any]? = nil) async throws -> AgentProfileView {
        let escaped = name.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? name
        var r = request("voice/agents/\(escaped)/profile", method: method, body: body)
        r.timeoutInterval = 15
        let (data, response) = try await send(r)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            let text = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            throw Failure.status(code, text.isEmpty || text.hasPrefix("{") || text.hasPrefix("<") ? "HTTP \(code)" : text)
        }
        return try JSONDecoder().decode(AgentProfileView.self, from: data)
    }

    func agentProfile(_ name: String) async throws -> AgentProfileView { try await profileCall(name, method: "GET") }

    /// One field. The answer is the profile as the Mac now holds it.
    func setAgentProfile(_ name: String, _ field: String, _ value: AgentProfileValue) async throws -> AgentProfileView {
        try await profileCall(name, method: "POST", body: [field: value.json])
    }
}

/// What one field of the profile is set to. `unset` is the Mac's default for it (JSON null, the page's "default").
enum AgentProfileValue: Equatable, Sendable {
    case text(String)
    case flag(Bool)
    case number(Double)
    case whole(Int)
    case perLanguage([String: String])
    case unset

    var json: Any {
        switch self {
        case .text(let v): v
        case .flag(let v): v
        case .number(let v): v
        case .whole(let v): v
        case .perLanguage(let v): v
        case .unset: NSNull()
        }
    }
}

/// The page's words (pointe/ui_direct.html, DIRECT_COPY), word for word, and the Mac's own labels as the fallback for
/// a Mac that sent none.
enum AgentProfileCopy {
    static let profile = "Profile"
    static func title(_ name: String) -> String { "\(name)'s profile" }
    static func hint(_ name: String) -> String { "How \(name) talks with you: name, voice, language, reply length, and the brief it receives" }
    static func sent(_ name: String) -> String { "Sent to \(name)" }
    static func sentFoot(_ name: String) -> String { "The fields marked “Sent to \(name)” make up the brief. The rest stay with Pointe." }
    static func receives(_ name: String) -> String { "What \(name) receives" }
    static func briefLabel(_ name: String) -> String { "The exact brief \(name) receives" }
    static let copy = "Copy for AGENTS.md"
    static let copied = "Copied"
    static let done = "Done"
    static let deviceSpeed = "Your device's speed"
    static let english = "English"
    static let hebrew = "Hebrew"
    static let seconds = "seconds (0: never)"
    static let voiceHint = "A voice id of your mouth"
    static let notLoaded = "The profile did not load: the Mac did not answer."
    static let notSaved = "Not saved: the Mac did not answer."

    // The apps' own: the sections of the form, and the way to the voices.
    static let who = "Who it is"
    static let answers = "How it answers"
    static let style = "Style, in your words"
    static let words = "My words"
    static let speech = "Speech and screen"
    static let stricter = "Stricter, if you want it"
    static let assigned = "The one assigned to it"
    static let chooseVoice = "Choose in Voices"
    static func styleCount(_ n: Int) -> String { "\(n) of \(AgentProfileRule.styleMax)" }
    static let loading = "Reading the profile…"

    /// agent_profile.FIELDS: what a Mac that sent no labels would have sent.
    static let fields: [String: String] = [
        "say_as": "Say the name as", "refer": "Refer to as", "voice": "Voice", "voice_fallback": "Fallback voice",
        "speed": "Speed", "language": "Language", "length": "Reply length", "style": "Style", "call_me": "Call me",
        "long_replies": "Long replies", "code": "Code, tables, links", "pipe": "My words reach it",
        "read_back": "Read my words back before sending", "after_pointe": "Commands only after Pointe",
        "leave_after": "Leave after silence", "notes": "Keep notes",
    ]

    static func refusal(_ error: Error) -> String {
        guard case API.Failure.status(_, let detail) = error, !detail.hasPrefix("HTTP ") else { return notSaved }
        return detail
    }
}

/// The form's rules, with no view: the order of each field's choices (a JSON object keeps none), their words, and what
/// a change sends.
enum AgentProfileRule {
    static let styleMax = 300
    static let nameMax = 40
    static let leaveMax = 3600
    /// agent_profile.py's own order: LANGUAGES, LONG, CODE and PIPES are dictionaries there, and JSON keeps no order.
    static let order: [String: [String]] = [
        "language": ["follow", "he", "en"], "long_replies": ["short", "summarize", "all"], "code": ["screen", "describe"],
        "pipe": ["word", "clean", "brief"],
    ]

    static func capital(_ words: String) -> String { words.prefix(1).uppercased() + words.dropFirst() }

    /// A field's choices in the Mac's order, each with the words the Mac names it by (a value it does not name is shown
    /// as it is; one this app does not know comes last).
    static func options(_ field: String, _ choices: API.AgentProfileChoices) -> [(value: String, label: String)] {
        switch field {
        case "refer": return choices.refer.map { ($0, $0) }
        case "length": return choices.length.map { ($0, capital($0)) }
        default:
            let named: [String: String] = switch field {
            case "language": choices.language
            case "long_replies": choices.long_replies
            case "code": choices.code
            case "pipe": choices.pipe
            default: [:]
            }
            let known = (order[field] ?? []).filter { named[$0] != nil }
            return (known + named.keys.filter { !known.contains($0) }.sorted()).map { ($0, capital(named[$0] ?? $0)) }
        }
    }

    static func speed(_ value: Double) -> String { "\(String(format: "%g", value))×" }

    /// A spelling per language, as the page sends it: only the ones filled in, and null when none is (the default).
    static func perLanguage(english: String, hebrew: String) -> AgentProfileValue {
        var both: [String: String] = [:]
        let en = english.trimmingCharacters(in: .whitespaces), he = hebrew.trimmingCharacters(in: .whitespaces)
        if !en.isEmpty { both["en"] = en }
        if !he.isEmpty { both["he"] = he }
        return both.isEmpty ? .unset : .perLanguage(both)
    }

    /// Seconds of silence, typed: a whole number up to an hour; empty is never (0). Nil for words that are no number.
    static func leaveAfter(_ typed: String) -> Int? {
        let text = typed.trimmingCharacters(in: .whitespaces)
        if text.isEmpty { return 0 }
        guard let n = Int(text), (0...leaveMax).contains(n) else { return nil }
        return n
    }
}

/// What the profile asks of the call.
struct AgentProfileActions {
    let load: (String) async throws -> API.AgentProfileView
    let save: (String, String, AgentProfileValue) async throws -> API.AgentProfileView
    /// The Voices sheet (Voices.swift): where an agent's voice is chosen by ear. Nil where there is none to open.
    var voices: (() -> Void)? = nil
    /// "Talk to <agent>" from its profile.
    var talk: ((String) -> Void)? = nil
}

@MainActor @Observable
final class AgentProfileModel {
    let name: String
    private(set) var view: API.AgentProfileView?
    private(set) var problem: String?   // the profile did not load
    /// The Mac's own words for a change it did not take, and the field it was about.
    private(set) var refusal: (field: String, line: String)?
    private(set) var saving: String?
    /// Counts up at each answer of the Mac's: a field showing typed words takes the Mac's value again.
    private(set) var version = 0
    let actions: AgentProfileActions

    init(name: String, actions: AgentProfileActions) {
        self.name = name
        self.actions = actions
    }

    func load() async {
        do { view = try await actions.load(name); problem = nil; version += 1 } catch {
            problem = { if case API.Failure.status(_, let detail) = error, !detail.hasPrefix("HTTP ") { return detail }; return AgentProfileCopy.notLoaded }()
        }
    }

    func label(_ field: String) -> String { view?.fields[field] ?? AgentProfileCopy.fields[field] ?? field }
    func isSent(_ field: String) -> Bool { view?.sent.contains(field) == true }

    /// One field to the Mac. Taken: the profile and the brief are the Mac's new ones. Refused: its words show, and a
    /// choice goes back to what the Mac holds (`version` moves), while typed words stay to be fixed.
    func set(_ field: String, _ value: AgentProfileValue, typed: Bool = false) async {
        refusal = nil
        saving = field
        defer { saving = nil }
        do {
            view = try await actions.save(name, field, value)
            version += 1
        } catch {
            refusal = (field, AgentProfileCopy.refusal(error))
            if !typed { version += 1 }
        }
    }
}

/// A text field that sends its words when the person is done with them (Return, or leaving the field), as the page's
/// `change` does: never on each letter.
struct CommitField: View {
    let prompt: String
    let value: String
    var limit = 80
    var multiline = false
    /// The words start at the reading edge, as in a box of their own; otherwise at the trailing edge, as a row's value.
    var leading = false
    var count: ((Int) -> String)? = nil
    let commit: (String) -> Void
    @State private var text = ""
    @State private var sent: String?
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .trailing, spacing: 4) {
            field
                .focused($focused)
                .readingDirection(of: text.isEmpty ? prompt : text)
                .onChange(of: value, initial: true) { if !focused { text = value } }
                .onChange(of: text) { if text.count > limit { text = String(text.prefix(limit)) } }
                .onChange(of: focused) { _, now in if !now { done() } }
                .onSubmit { done() }
                // The Mac's Done takes no focus from the field: leaving the sheet is leaving the field.
                .onDisappear { done() }
            if let count { Text(count(text.count)).font(.brand(.caption2)).foregroundStyle(Brand.dim).monospacedDigit() }
        }
    }

    @ViewBuilder private var field: some View {
        if multiline {
            TextField(prompt, text: $text, axis: .vertical).lineLimit(2...6).multilineTextAlignment(.leading)
        } else {
            TextField(prompt, text: $text).plainEntry().multilineTextAlignment(leading ? .leading : .trailing)
                .textFieldStyle(.plain)
        }
    }

    /// Once per edit: the field going away right after a Return or a blur sends nothing twice.
    private func done() {
        guard text != value, text != sent else { return }
        sent = text
        commit(text)
    }
}

struct AgentProfileSheet: View {
    @State private var model: AgentProfileModel
    @State private var copied = false
    @Environment(\.dismiss) private var dismiss

    init(name: String, actions: AgentProfileActions) {
        _model = State(initialValue: AgentProfileModel(name: name, actions: actions))
    }

    private var name: String { model.name }

    var body: some View {
        NavigationStack {
            Group {
                if let view = model.view {
                    #if os(macOS)
                    HStack(alignment: .top, spacing: 0) {
                        BrandForm { fields(view) }
                        Rectangle().fill(Brand.line).frame(width: 1)
                        BrandForm { receives(view) }.frame(width: 340)
                    }
                    #else
                    BrandForm { fields(view); receives(view) }
                    #endif
                } else {
                    BrandForm {
                        Section {
                            if let problem = model.problem {
                                Text(problem).foregroundStyle(Brand.accent).accessibilityIdentifier("agentProfileProblem")
                            } else {
                                Text(AgentProfileCopy.loading).foregroundStyle(Brand.muted)
                            }
                        }
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .sheetTitle(AgentProfileCopy.title(name))
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(AgentProfileCopy.done) { dismiss() }.accessibilityIdentifier("agentProfileDone") } }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if let refusal = model.refusal {  // the Mac's own words, always in view, whatever is scrolled
                    Label("\(model.label(refusal.field)): \(refusal.line)", systemImage: "exclamationmark.triangle.fill")
                        .font(.brand(.footnote)).foregroundStyle(Brand.accent).fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 20).padding(.vertical, 10)
                        .background(Brand.card)
                        .overlay(alignment: .top) { Rectangle().fill(Brand.orangeLine).frame(height: 1) }
                        .accessibilityIdentifier("agentProfileRefusal")
                }
            }
            .task { await model.load() }
        }
    }

    // MARK: the fields

    @ViewBuilder private func fields(_ view: API.AgentProfileView) -> some View {
        let p = view.profile
        Section {
            HStack(spacing: 12) {
                AgentInitial(name: name, size: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).font(.display(24)).accessibilityIdentifier("agentProfileName")
                    Text(AgentProfileCopy.hint(name)).font(.brand(.caption)).foregroundStyle(Brand.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            if let talk = model.actions.talk {
                Button { dismiss(); talk(name) } label: { Label(DirectTalkCopy.talkTo(name), systemImage: "mic.fill") }
                    .accessibilityIdentifier("agentProfileTalk")
            }
        }
        Section {
            perLanguage("say_as", p.say_as)
            row("refer") { choice("refer", p.refer, view.choices) }
            LabeledContent {
                HStack(spacing: 8) {
                    Text(p.voice.isEmpty ? AgentProfileCopy.assigned : p.voice).foregroundStyle(Brand.muted).lineLimit(1)
                        .environment(\.layoutDirection, .leftToRight)
                    if let voices = model.actions.voices {  // the voices sheet: where a voice is heard and chosen
                        Button(AgentProfileCopy.chooseVoice) { dismiss(); voices() }.buttonStyle(.brandQuiet).controlSize(.small)
                            .accessibilityIdentifier("agentProfileVoices")
                    }
                }
            } label: { label("voice") }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("agentProfile.voice")
            perLanguage("voice_fallback", p.voice_fallback)
            row("speed") {
                Picker(model.label("speed"), selection: Binding(get: { p.speed ?? 0 }, set: { new in
                    save("speed", new == 0 ? .unset : .number(new)) })) {
                    Text(AgentProfileCopy.deviceSpeed).tag(0.0)
                    ForEach(view.choices.speed, id: \.self) { Text(AgentProfileRule.speed($0)).tag($0) }
                }
                .labelsHidden()
            }
        } header: { Text(AgentProfileCopy.who).brandKicker() }
        Section {
            row("language") { choice("language", p.language, view.choices) }
            row("length") { choice("length", p.length, view.choices) }
            LabeledContent {
                CommitField(prompt: model.label("call_me"), value: p.call_me) { save("call_me", .text($0.trimmingCharacters(in: .whitespaces)), typed: true) }
                    .id("call_me.\(p.call_me)")  // its own value: another field's save left typed words here alone
                    .accessibilityIdentifier("agentProfileField.call_me")
            } label: { label("call_me") }
        } header: { Text(AgentProfileCopy.answers).brandKicker() }
        Section {
            CommitField(prompt: model.label("style"), value: p.style, limit: AgentProfileRule.styleMax, multiline: true,
                        count: AgentProfileCopy.styleCount) { save("style", .text($0), typed: true) }
                .accessibilityIdentifier("agentProfileField.style")
        } header: {
            HStack(spacing: 8) { Text(AgentProfileCopy.style).brandKicker(); sentTag("style") }
        }
        Section {
            row("long_replies") { menu("long_replies", p.long_replies, view.choices) }
            row("code") { menu("code", p.code, view.choices) }
        } header: { Text(AgentProfileCopy.speech).brandKicker() }
        Section {
            row("pipe") { menu("pipe", p.pipe, view.choices) }
        } header: { Text(AgentProfileCopy.words).brandKicker() }
        Section {
            toggle("read_back", p.read_back)
            toggle("after_pointe", p.after_pointe)
            LabeledContent {
                HStack(spacing: 6) {
                    CommitField(prompt: "0", value: p.leave_after == 0 ? "" : "\(p.leave_after)", limit: 4) { typed in
                        save("leave_after", AgentProfileRule.leaveAfter(typed).map(AgentProfileValue.whole) ?? .text(typed), typed: true)
                    }
                    .frame(width: 64)
                    .id("leave_after.\(p.leave_after)")
                    .accessibilityIdentifier("agentProfileField.leave_after")
                    Text(AgentProfileCopy.seconds).font(.brand(.caption)).foregroundStyle(Brand.muted)
                }
            } label: { label("leave_after") }
            toggle("notes", p.notes)
        } header: { Text(AgentProfileCopy.stricter).brandKicker() } footer: {
            Group { Text(AgentProfileCopy.sentFoot(name)) }.brandFootnote()
        }
    }

    // MARK: what she receives

    @ViewBuilder private func receives(_ view: API.AgentProfileView) -> some View {
        Section {
            Text(view.brief).font(.system(.footnote, design: .monospaced)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .environment(\.layoutDirection, .leftToRight)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityLabel("\(AgentProfileCopy.briefLabel(name)): \(view.brief)")
                .accessibilityIdentifier("agentProfileBrief")
            if !view.how.isEmpty {
                Text(view.how).font(.brand(.footnote)).foregroundStyle(Brand.muted).fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("agentProfileHow")
            }
            Button {
                Clipboard.copy(view.agents_md)
                copied = true
                Task { try? await Task.sleep(for: .seconds(2)); copied = false }
            } label: { Label(copied ? AgentProfileCopy.copied : AgentProfileCopy.copy, systemImage: copied ? "checkmark" : "doc.on.doc") }
                .accessibilityIdentifier("agentProfileCopy")
            if !view.adherence.isEmpty {
                Text(view.adherence).font(.brand(.footnote, .medium)).foregroundStyle(Brand.successText)
                    .accessibilityIdentifier("agentProfileAdherence")
            }
        } header: { Text(AgentProfileCopy.receives(name)).brandKicker() }
    }

    // MARK: rows

    private func save(_ field: String, _ value: AgentProfileValue, typed: Bool = false) {
        Task { await model.set(field, value, typed: typed) }
    }

    @ViewBuilder private func sentTag(_ field: String) -> some View {
        if model.isSent(field) {
            Text(AgentProfileCopy.sent(name)).font(.brand(.caption2, .semibold)).foregroundStyle(Brand.accent).textCase(nil)
                .padding(.horizontal, 6).padding(.vertical, 1).background(Brand.tint, in: Capsule())
                .accessibilityIdentifier("agentProfileSent.\(field)")
        }
    }

    private func label(_ field: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(model.label(field))
            sentTag(field)
        }
    }

    /// A row whose control goes under its label when the two do not fit side by side (four lengths, on a phone).
    private func row<Control: View>(_ field: String, @ViewBuilder _ control: () -> Control) -> some View {
        let made = control()
        return ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { label(field); Spacer(minLength: 8); made.fixedSize() }
            VStack(alignment: .leading, spacing: 8) { label(field); made }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("agentProfile.\(field)")
    }

    /// A few choices side by side: she, he, they, it.
    private func choice(_ field: String, _ value: String, _ choices: API.AgentProfileChoices) -> some View {
        let options = AgentProfileRule.options(field, choices)
        let selection = Binding(get: { value }, set: { new in if new != value { save(field, .text(new)) } })
        return Segments(selection: selection, options: options) {
            Picker(model.label(field), selection: selection) {
                ForEach(options, id: \.value) { Text($0.label).tag($0.value) }
            }
            .pickerStyle(.segmented).labelsHidden()
        }
        .id("\(field).\(model.version)")
        .accessibilityIdentifier("agentProfileChoice.\(field)")
    }

    /// Choices with long names: a menu.
    private func menu(_ field: String, _ value: String, _ choices: API.AgentProfileChoices) -> some View {
        let options = AgentProfileRule.options(field, choices)
        return Picker(model.label(field), selection: Binding(get: { value }, set: { new in if new != value { save(field, .text(new)) } })) {
            ForEach(options, id: \.value) { Text($0.label).tag($0.value) }
        }
        .labelsHidden()
        .id("\(field).\(model.version)")
        .accessibilityIdentifier("agentProfileChoice.\(field)")
    }

    private func toggle(_ field: String, _ on: Bool) -> some View {
        Toggle(isOn: Binding(get: { on }, set: { save(field, .flag($0)) })) { Text(model.label(field)) }
            .id("\(field).\(model.version)")
            .accessibilityIdentifier("agentProfileToggle.\(field)")
    }

    /// A spelling per language: English and Hebrew, each its own field.
    private func perLanguage(_ field: String, _ value: [String: String]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            label(field)
            HStack(spacing: 10) {
                ForEach([("en", AgentProfileCopy.english), ("he", AgentProfileCopy.hebrew)], id: \.0) { lang, langName in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(langName).font(.brand(.caption2)).foregroundStyle(Brand.dim)
                        CommitField(prompt: field == "say_as" ? name : AgentProfileCopy.voiceHint, value: value[lang] ?? "", limit: AgentProfileRule.nameMax, leading: true) { typed in
                            var both = value
                            both[lang] = typed
                            save(field, AgentProfileRule.perLanguage(english: both["en"] ?? "", hebrew: both["he"] ?? ""), typed: true)
                        }
                        .padding(.horizontal, 8).padding(.vertical, 6)
                        .background(Brand.raised, in: RoundedRectangle(cornerRadius: 8))
                        .id("\(field).\(lang).\(value[lang] ?? "")")
                        .accessibilityLabel("\(model.label(field)), \(langName)")
                        .accessibilityIdentifier("agentProfileField.\(field).\(lang)")
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("agentProfile.\(field)")
    }
}

extension View {
    /// The profile's sheet: on the Mac wide enough for the fields beside the brief they make, as the design draws it.
    @ViewBuilder func agentProfileSurface() -> some View {
        #if os(macOS)
        frame(minWidth: 820, idealWidth: 880, maxWidth: 940, minHeight: 480, idealHeight: 640, maxHeight: 720)
            .background(Brand.group)
            .presentationBackground(Brand.group)
            .tint(Brand.primary)
            .modifier(EscCloses())
        #else
        presentationDetents([.large]).sheetSurface()
        #endif
    }
}

// MARK: demo: a made-up agent's profile, kept only while the sheet is open

extension Demo {
    /// The Mac's own words for a style note that is too long (agent_profile.py), for the demo's refusal.
    static func styleRefusal(_ n: Int) -> String { "The style note is up to 300 letters; that one has \(n)." }

    @MainActor static func agentProfileActions(voices: (() -> Void)? = nil, talk: ((String) -> Void)? = nil) -> AgentProfileActions {
        let kept = DemoAgentProfile()
        return AgentProfileActions(load: { name in kept.view(name) }, save: { name, field, value in
            try kept.apply(field, value)
            return kept.view(name)
        }, voices: voices, talk: talk)
    }
}

@MainActor final class DemoAgentProfile {
    private var profile: [String: Any] = [
        "say_as": ["en": "Mika", "he": "מיקה"], "refer": "she", "voice": "", "voice_fallback": [String: String](), "speed": NSNull(),
        "language": "follow", "length": "concise", "style": "Talk like a friend who knows my week. No lists. Numbers the way you would say them.",
        "call_me": "Dana", "long_replies": "short", "code": "screen", "pipe": "word", "read_back": false, "after_pointe": false,
        "leave_after": 0, "notes": true,
    ]

    func apply(_ field: String, _ value: AgentProfileValue) throws {
        if field == "style", case .text(let style) = value, style.count > 300 { throw API.Failure.status(409, Demo.styleRefusal(style.count)) }
        if field == "leave_after", case .text = value { throw API.Failure.status(409, "Leave after silence is a number of seconds up to 3600, or 0 for never.") }
        if value == .unset, field == "say_as" || field == "voice_fallback" { profile[field] = [String: String]() } else { profile[field] = value.json }
    }

    /// The brief as agent_profile.brief writes it, for the fields the demo changes.
    func view(_ name: String) -> API.AgentProfileView {
        let length = profile["length"] as? String ?? "concise"
        let limit = ["brief": "about 15 words, 1 sentence", "concise": "about 30 words, 2 sentences", "detailed": "about 60 words, 4 sentences",
                     "thorough": "about 120 words, 8 sentences"][length] ?? "about 30 words, 2 sentences"
        let me = (profile["call_me"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "Dana"
        let language = ["he": "Reply in Hebrew.", "en": "Reply in English."][profile["language"] as? String ?? ""] ?? "Reply in the language of their message."
        var lines = ["\(me) is talking to you by voice and hears your reply read aloud. Their name is \(me): use it now and then, not to open every reply.", language,
                     "Aloud: \(limit), plain speech, no markdown, lists, links or code.",
                     "More than that goes after a line \"---\": they see it on their screen, it is not read."]
        if let style = profile["style"] as? String, !style.isEmpty { lines.append("Style they asked for: \(style)") }
        let body = lines.joined(separator: "\n")
        let raw: [String: Any] = [
            "agent": name, "profile": profile, "fields": AgentProfileCopy.fields,
            "sent": ["language", "length", "style", "call_me", "long_replies", "code"],
            "brief": "[Pointe voice brief v1 #a41c]\n\(body)",
            "how": "In front of the first message of the conversation, and again when it changes. Visible in its history.",
            "agents_md": "## Voice (Pointe)\n\n\(body)\n", "adherence": "Followed in 9 of her last 10 replies",
            "choices": ["refer": ["she", "he", "they", "it"], "language": ["follow": "follows me", "he": "Hebrew", "en": "English"],
                        "length": ["brief", "concise", "detailed", "thorough"],
                        "long_replies": ["short": "The short part aloud, the rest on screen", "summarize": "Summarize long replies", "all": "Read all"],
                        "code": ["screen": "Screen only", "describe": "Describe"],
                        "pipe": ["word": "Word for word", "clean": "Cleaned up", "brief": "As a brief"], "speed": [0.8, 0.9, 1.0, 1.1, 1.2]],
        ]
        let data = (try? JSONSerialization.data(withJSONObject: raw)) ?? Data()
        return (try? JSONDecoder().decode(API.AgentProfileView.self, from: data)) ?? API.AgentProfileView(agent: name)
    }
}
