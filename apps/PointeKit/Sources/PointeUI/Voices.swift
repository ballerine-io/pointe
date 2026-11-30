import AVFoundation
import SwiftUI

/// Voices (docs/features/voices.md): Pointe's voice for each language and a voice for each agent, and what the vendor
/// in use can do. The Mac decides all of it (`GET /voice/voices`, pointe/voices.py and voice_matrix.py): a feature
/// its voice cannot do arrives greyed, with one line of reason and the key that does it best, and is shown as it came.
extension API {
    struct VoiceInfo: Decodable, Equatable, Identifiable {
        let id: String
        let name: String
        var describe: String = ""       // "Warm · higher pitch": the vendor's word, then what was measured
        var own: Bool? = nil            // one of the person's own voices at the vendor
        var cast: Bool? = nil
        var favourite: Bool? = nil
        var used_by: [String]? = nil    // who speaks with it now: "Pointe, English", an agent's name
        var hebrew: Bool? = nil
        var pitch: String? = nil        // "lower pitch", "mid pitch", "higher pitch": measured; nil or "" when it was not

        enum CodingKeys: String, CodingKey { case id, name, describe, own, cast, favourite, used_by, hebrew, pitch }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            name = try c.decode(String.self, forKey: .name)
            describe = try c.decodeIfPresent(String.self, forKey: .describe) ?? ""
            own = try c.decodeIfPresent(Bool.self, forKey: .own)
            cast = try c.decodeIfPresent(Bool.self, forKey: .cast)
            favourite = try c.decodeIfPresent(Bool.self, forKey: .favourite)
            used_by = try c.decodeIfPresent([String].self, forKey: .used_by)
            hebrew = try c.decodeIfPresent(Bool.self, forKey: .hebrew)
            pitch = try c.decodeIfPresent(String.self, forKey: .pitch)
        }
    }

    struct VoiceSuggestion: Decodable, Equatable {
        let vendor: String
        var command: String? = nil      // "pointe key elevenlabs"; "" when the key is already saved
        let line: String                // "Hebrew voices: add an ElevenLabs key, pointe key elevenlabs"
    }

    struct VoiceFeature: Decodable, Equatable, Identifiable {
        let id: String
        let title: String
        let state: String               // "ok" or "greyed"
        var reason: String? = nil
        var note: String? = nil
        var suggest: VoiceSuggestion? = nil
        var greyed: Bool { state == "greyed" }
    }

    struct VoiceVendor: Decodable, Equatable, Identifiable {
        let id: String                  // "elevenlabs:eleven_v4_turbo"
        let name: String
        var in_use: Bool = false
        var key: Bool = false
        var hebrew: Bool = false
        var first_audio_ms: Int? = nil  // measured by Pointe; nil for a vendor it never ran
        var usd_per_1k: Double? = nil   // nil: free
        var live: Bool = true
        var command: String = ""

        enum CodingKeys: String, CodingKey { case id, name, in_use, key, hebrew, first_audio_ms, usd_per_1k, live, command }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            name = try c.decode(String.self, forKey: .name)
            in_use = try c.decodeIfPresent(Bool.self, forKey: .in_use) ?? false
            key = try c.decodeIfPresent(Bool.self, forKey: .key) ?? false
            hebrew = try c.decodeIfPresent(Bool.self, forKey: .hebrew) ?? false
            first_audio_ms = try c.decodeIfPresent(Int.self, forKey: .first_audio_ms)
            usd_per_1k = try c.decodeIfPresent(Double.self, forKey: .usd_per_1k)
            live = try c.decodeIfPresent(Bool.self, forKey: .live) ?? true
            command = try c.decodeIfPresent(String.self, forKey: .command) ?? ""
        }
    }

    struct VoiceAgent: Decodable, Equatable, Identifiable {
        let name: String
        var voice: VoiceInfo? = nil
        var fallback: String? = nil
        var sample: [String: String]? = nil   // the line a preview says for this agent, by language
        var id: String { name }
    }

    struct VoiceAlike: Decodable, Equatable, Identifiable {
        let a: String
        let b: String
        let line: String
        var id: String { "\(a) \(b)" }
    }

    struct Voices: Decodable, Equatable {
        var vendor: String = ""
        var name: String = ""
        var features: [VoiceFeature] = []
        var vendors: [VoiceVendor] = []
        var pointe: [String: VoiceInfo?] = [:]   // "en", "he"
        var agents: [VoiceAgent] = []
        var voices: [VoiceInfo] = []
        var alike: [VoiceAlike] = []
        var all: Bool? = nil
        var sample: [String: String]? = nil      // the line a preview says for Pointe, by language

        enum CodingKeys: String, CodingKey { case vendor, name, features, vendors, pointe, agents, voices, alike, all, sample }
        /// A key an older Mac does not send reads as nothing, never as an answer that failed to load.
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            vendor = try c.decodeIfPresent(String.self, forKey: .vendor) ?? ""
            name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
            features = try c.decodeIfPresent([VoiceFeature].self, forKey: .features) ?? []
            vendors = try c.decodeIfPresent([VoiceVendor].self, forKey: .vendors) ?? []
            pointe = try c.decodeIfPresent([String: VoiceInfo?].self, forKey: .pointe) ?? [:]
            agents = try c.decodeIfPresent([VoiceAgent].self, forKey: .agents) ?? []
            voices = try c.decodeIfPresent([VoiceInfo].self, forKey: .voices) ?? []
            alike = try c.decodeIfPresent([VoiceAlike].self, forKey: .alike) ?? []
            all = try c.decodeIfPresent(Bool.self, forKey: .all)
            sample = try c.decodeIfPresent([String: String].self, forKey: .sample)
        }
    }
}

/// The page's words (ui_voices.html) and voice_matrix.COPY, word for word (tests/test_voices_page.py).
enum VoicesCopy {
    static let title = "Voices"
    static let lede = "Pointe's voice says approvals, status and summaries. An agent's voice says only that agent's own words, so you always know who is talking."
    static let features = "What this voice can do"
    static let vendors = "Where voices come from"
    static let vendorsHint = "Time to the first sound, and the price of 1,000 letters, as measured in Pointe's benchmarks. A vendor Pointe has not run says so."
    static let hebrew = "Hebrew voices"
    static let speed = "Speaking speed"
    static let streaming = "Read as written"
    static let agentVoices = "A voice for each agent"
    static let previews = "Hear a voice before you choose"
    static let ownVoices = "Your own voices"
    static let localVoice = "A voice that stays on this Mac"
    static let alike = "{a} and {b} sound alike. In one call you may not tell them apart."
    static let pickForMe = "Pick for me"
    static let allVoices = "All voices"
    static let favourites = "Favourites"
    static let notMeasured = "not run by Pointe"
    static let pointeEn = "Pointe, English"
    static let pointeHe = "Pointe, Hebrew"
    static let choosing = "Choosing the voice of"
    static let speaksHebrew = "Speaks Hebrew"
    static let notInUse = "Not in use"
    static let search = "Search voices"
    static let play = "Play sample"
    static let use = "Use"
    static let inUse = "In use"
    static let yours = "Yours"
    static let editLine = "Edit the line"
    static let previewNote = "A preview is made with your own key and kept on this Mac, so hearing it again is free. One costs less than a cent."
    static let nextCall = "The next call speaks with it."
    static let englishOnly = "English only"
    static let hebrewToo = "Hebrew"
    static let free = "free"
    static let noAgents = "No agents yet. Each agent you connect gets a voice of its own here."
    static let failed = "The voices did not load from the Mac."
    static let pointesVoice = "Pointe's voice"
    static let agents = "Agents"
    static let english = "English"
    static let hebrewLanguage = "Hebrew"
    static let both = "Both"
    static let higher = "Higher"
    static let lower = "Lower"
    static let voice = "Voice"
    static let stop = "Stop the sample"
    static let useFor = "Use {voice} for {who}"
    static let voiceOf = "Voice of {who}"
    static let previewFailed = "The sample could not be played."

    static func use(_ voice: String, for who: String) -> String {
        useFor.replacingOccurrences(of: "{voice}", with: voice).replacingOccurrences(of: "{who}", with: who)
    }
    static func voice(of who: String) -> String { voiceOf.replacingOccurrences(of: "{who}", with: who) }
}

/// Why a change was not kept: the Mac's own words when it gave any ("No agent is called mika.").
struct VoicesFailure: Error, Equatable {
    let message: String

    static func from(_ error: Error) -> VoicesFailure {
        if case API.Failure.status(_, let detail) = error, !detail.hasPrefix("HTTP") { return VoicesFailure(message: detail) }
        return VoicesFailure(message: VoicesCopy.failed)
    }
}

/// What the sheet works out from the Mac's answer; no rule of its own about any vendor.
enum VoicesRule {
    /// Who a voice is chosen for: Pointe in a language, or an agent.
    enum Who: Hashable, Identifiable {
        case pointe(String), agent(String)
        var id: String { switch self { case .pointe(let l): "pointe.\(l)"; case .agent(let n): "agent.\(n)" } }
        var label: String {
            switch self {
            case .pointe(let l): l == "he" ? VoicesCopy.pointeHe : VoicesCopy.pointeEn
            case .agent(let n): n
            }
        }
        /// What `POST /voice/voices` is sent to keep `voice` for this one.
        func body(_ voice: String) -> [String: any Sendable] {
            switch self {
            case .pointe(let l): ["who": "pointe", "language": l, "voice": voice]
            case .agent(let n): ["who": n, "voice": voice]
            }
        }
    }

    static func feature(_ voices: API.Voices, _ id: String) -> API.VoiceFeature? { voices.features.first { $0.id == id } }

    /// The greyed feature that stands in the way of choosing for `who`, if any: Hebrew for Pointe's Hebrew voice.
    static func blocked(_ voices: API.Voices, _ who: Who) -> API.VoiceFeature? {
        if case .pointe("he") = who, let hebrew = feature(voices, "hebrew"), hebrew.greyed { return hebrew }
        return nil
    }

    static func current(_ voices: API.Voices, _ who: Who) -> API.VoiceInfo? {
        switch who {
        case .pointe(let l): voices.pointe[l] ?? nil
        case .agent(let n): voices.agents.first { $0.name == n }?.voice
        }
    }

    /// The list for `who`, favourites first; only voices that speak Hebrew for Pointe's Hebrew voice.
    static func listed(_ voices: API.Voices, _ who: Who) -> [API.VoiceInfo] {
        var rows = voices.voices
        if case .pointe("he") = who { rows = rows.filter { $0.hebrew == true } }
        return rows.filter { $0.favourite == true } + rows.filter { $0.favourite != true }
    }

    /// What narrows the picker's list: the chips above it, and the words typed in the search.
    struct Filter: Equatable {
        var hebrew = false
        var favourites = false
        var pitch = ""      // "higher", "lower" or "" for any
        var search = ""
    }

    static func listed(_ voices: API.Voices, _ who: Who, _ filter: Filter) -> [API.VoiceInfo] {
        let words = filter.search.trimmingCharacters(in: .whitespaces).lowercased()
        return listed(voices, who).filter { v in
            (!filter.hebrew || v.hebrew == true) && (!filter.favourites || v.favourite == true)
                && (filter.pitch.isEmpty || (v.pitch ?? "").hasPrefix(filter.pitch))
                && (words.isEmpty || "\(v.name) \(v.describe)".lowercased().contains(words))
        }
    }

    /// The line a preview says for `who` in a language, as the Mac wrote it.
    static func sample(_ voices: API.Voices, _ who: Who, _ language: String) -> String {
        switch who {
        case .pointe: voices.sample?[language] ?? ""
        case .agent(let n): voices.agents.first { $0.name == n }?.sample?[language] ?? ""
        }
    }

    /// The language a preview for `who` is in: Pointe's own for a Pointe voice; for an agent the one picked, English
    /// when the voice in use has no Hebrew.
    static func language(_ voices: API.Voices, _ who: Who, picked: String) -> String {
        if case .pointe(let l) = who { return l }
        return picked == "he" && feature(voices, "hebrew")?.greyed != true ? "he" : "en"
    }

    /// "Jessica, Playful · higher pitch, in use by mika": what VoiceOver reads for a row.
    static func spoken(_ v: API.VoiceInfo) -> String {
        let used = (v.used_by ?? []).isEmpty ? "in use by nobody" : "in use by " + (v.used_by ?? []).joined(separator: ", ")
        return [v.name, v.describe, used].filter { !$0.isEmpty }.joined(separator: ", ")
    }

    /// "Hebrew · 0.2 s · $0.04": a vendor's row, as the page's table says it.
    static func vendorLine(_ v: API.VoiceVendor) -> String {
        [v.hebrew ? VoicesCopy.hebrewToo : VoicesCopy.englishOnly,
         v.first_audio_ms.map { String(format: "%.1f s", Double($0) / 1000) } ?? (v.live ? "" : VoicesCopy.notMeasured),
         v.usd_per_1k.map { "$\(String(format: "%g", $0))" } ?? VoicesCopy.free].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// What the Voices screens ask of the Mac. One value, so any screen with a voice in it (the Voices sheet, an agent's
/// profile) hands the same four calls to `VoicePicker` or `VoiceField`.
struct VoicesActions {
    /// `GET /voice/voices`; nil when it did not load.
    var load: () async -> API.Voices?
    /// One change (`VoicesRule.Who.body`, a favourite, "pick for me", another vendor); the Mac's new answer, or why not.
    var change: ([String: any Sendable]) async -> Result<API.Voices, VoicesFailure>
    /// "All voices": the same answer after the Mac read the vendor's own list with the owner's key.
    var all: () async -> Result<API.Voices, VoicesFailure>
    /// A voice saying the sample line (voice id, language, the agent's name or ""): a WAV file, made by the Mac.
    var preview: (String, String, String) async -> Result<Data, VoicesFailure>
}

/// Plays one preview at a time on this device, never into the call.
@MainActor
final class VoicePlayer: ObservableObject {
    @Published private(set) var playing: String?   // the voice id being heard
    @Published private(set) var loading: String?
    private var player: AVAudioPlayer?
    private var turn = 0

    func stop() {
        player?.stop()
        player = nil
        playing = nil
        loading = nil
        turn += 1
    }

    /// Plays `id`'s sample, or stops it when it is the one playing. Returns why not, when it could not.
    func toggle(_ id: String, fetch: () async -> Result<Data, VoicesFailure>) async -> String? {
        if playing == id || loading == id { stop(); return nil }
        stop()
        loading = id
        let mine = turn
        let got = await fetch()
        guard mine == turn else { return nil }   // another voice was asked for meanwhile
        loading = nil
        switch got {
        case .failure(let why): return why.message
        case .success(let data):
            guard let made = try? AVAudioPlayer(data: data), made.play() else { return VoicesCopy.previewFailed }
            player = made
            playing = id
            let seconds = made.duration
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(seconds + 0.15))
                guard let self, self.turn == mine else { return }
                self.stop()
            }
            return nil
        }
    }
}

/// A row that names somebody's voice and opens the picker for it. For a screen that edits an agent (its profile):
/// put `VoiceField(agent: name, actions: actions)` in a form inside a NavigationStack. It loads the voices itself and
/// keeps the Mac's answer current; `chosen` is told the voice the Mac kept.
struct VoiceField: View {
    let agent: String
    let actions: VoicesActions
    var chosen: ((API.VoiceInfo) -> Void)? = nil
    @State private var voices: API.Voices?

    var body: some View {
        let who = VoicesRule.Who.agent(agent)
        NavigationLink {
            if voices != nil {
                VoicePicker(who: who, voices: Binding(get: { voices ?? API.Voices.empty }, set: { voices = $0 }), actions: actions, chosen: chosen)
            } else {
                ProgressView()
            }
        } label: {
            HStack {
                Text(VoicesCopy.voice)
                Spacer(minLength: 8)
                Text(voices.flatMap { VoicesRule.current($0, who) }.map { [$0.name, $0.describe].filter { !$0.isEmpty }.joined(separator: " · ") } ?? "")
                    .font(.brand(.footnote)).foregroundStyle(Brand.muted)
            }
        }
        .accessibilityIdentifier("voiceField")
        .task { if voices == nil { voices = await actions.load() } }
    }
}

extension API.Voices {
    static var empty: API.Voices { (try? JSONDecoder().decode(API.Voices.self, from: Data("{}".utf8)))! }
}

/// The picker (design: voices-iphone, right): every voice says the sample line in the language chosen, with the name
/// of who it is for in it; a star keeps a favourite; a tap marks a voice and the button at the foot keeps it. What the
/// vendor in use cannot do arrives greyed from the Mac, with its reason.
struct VoicePicker: View {
    let who: VoicesRule.Who
    @Binding var voices: API.Voices
    let actions: VoicesActions
    var chosen: ((API.VoiceInfo) -> Void)? = nil
    @StateObject private var player = VoicePlayer()
    @State private var filter = VoicesRule.Filter()
    @State private var picked = "en"          // an agent's preview language: "he", "en", or "both" (both lists every voice)
    @State private var marked: String?        // the voice tapped, not yet kept
    @State private var said = ""
    @State private var searching = false
    @State private var readingAll = false

    private var language: String { VoicesRule.language(voices, who, picked: picked == "both" ? "en" : picked) }
    private var noPreview: API.VoiceFeature? { VoicesRule.feature(voices, "previews").flatMap { $0.greyed ? $0 : nil } }
    private var noHebrew: API.VoiceFeature? { VoicesRule.feature(voices, "hebrew").flatMap { $0.greyed ? $0 : nil } }
    private var name: String { if case .agent(let n) = who { return n } else { return "Pointe" } }

    var body: some View {
        let current = VoicesRule.current(voices, who)
        var narrowed = filter
        if case .agent = who, picked == "he" { narrowed.hebrew = true }
        let rows = VoicesRule.listed(voices, who, narrowed)
        return BrandForm {
            Section {
                if case .agent = who {
                    Picker(VoicesCopy.hebrewLanguage, selection: $picked) {
                        Text(VoicesCopy.hebrewLanguage).tag("he")
                        Text(VoicesCopy.english).tag("en")
                        Text(VoicesCopy.both).tag("both")
                    }
                    .pickerStyle(.segmented)
                    .disabled(noHebrew != nil)
                    .accessibilityIdentifier("voicesLanguage")
                    if let noHebrew { greyed(noHebrew, "voicesLanguageGreyed") }
                }
                Text(VoicesRule.sample(voices, who, language)).font(.brand(.callout))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("voicesSample")
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        chip(VoicesCopy.speaksHebrew, on: filter.hebrew, id: "voicesFilter.hebrew") { filter.hebrew.toggle() }
                            .disabled(noHebrew != nil)
                        chip(VoicesCopy.favourites, symbol: "star.fill", on: filter.favourites, id: "voicesFilter.favourites") { filter.favourites.toggle() }
                        chip(VoicesCopy.higher, on: filter.pitch == "higher", id: "voicesFilter.higher") { filter.pitch = filter.pitch == "higher" ? "" : "higher" }
                        chip(VoicesCopy.lower, on: filter.pitch == "lower", id: "voicesFilter.lower") { filter.pitch = filter.pitch == "lower" ? "" : "lower" }
                    }
                }
                if searching {
                    TextField(VoicesCopy.search, text: $filter.search).textFieldStyle(.roundedBorder)
                        .autocorrectionDisabled().accessibilityIdentifier("voicesSearch")
                }
                if let noPreview { greyed(noPreview, "voicesPreviewGreyed") }
            }
            Section {
                ForEach(rows) { row($0, current: current) }
                if voices.all == true {
                    Button {
                        searching = true
                        readingAll = true
                        Task {
                            switch await actions.all() {
                            case .success(let now): voices = now; said = ""
                            case .failure(let why): said = why.message
                            }
                            readingAll = false
                        }
                    } label: {
                        HStack { Text(VoicesCopy.allVoices); if readingAll { Spacer(); ProgressView() } }
                    }
                    .disabled(readingAll)
                    .accessibilityIdentifier("voicesAll")
                }
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    if !said.isEmpty { Text(said).foregroundStyle(Brand.accent).accessibilityIdentifier("voicesSaid") }
                    Text(VoicesCopy.previewNote)
                }
                .font(.brand(.footnote)).foregroundStyle(Brand.muted)
            }
        }
        .accessibilityIdentifier("voicesPicker")  // on the list itself: set outside the inset below, it would name the button in it too
        .safeAreaInset(edge: .bottom) {
            if let marked, marked != current?.id, let voice = voices.voices.first(where: { $0.id == marked }) {
                Button {
                    Task {
                        switch await actions.change(who.body(voice.id)) {
                        case .success(let now): voices = now; said = ""; self.marked = nil; chosen?(voice)
                        case .failure(let why): said = why.message
                        }
                    }
                } label: {
                    Text(VoicesCopy.use(voice.name, for: name)).font(.brand(.headline)).frame(maxWidth: .infinity).padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent).tint(Brand.accent)
                .padding(.horizontal, 16).padding(.bottom, 8)
                .accessibilityIdentifier("voicesUse")
            }
        }
        .sheetTitle(VoicesCopy.voice(of: who.label))
        .onDisappear { player.stop() }
    }

    private func greyed(_ f: API.VoiceFeature, _ id: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(f.reason ?? "").font(.brand(.caption)).foregroundStyle(Brand.muted)
            if let suggest = f.suggest { Text(suggest.line).font(.brand(.caption)).foregroundStyle(Brand.text).textSelection(.enabled) }
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(id)
    }

    private func chip(_ words: String, symbol: String? = nil, on: Bool, id: String, _ flip: @escaping () -> Void) -> some View {
        Button(action: flip) {
            HStack(spacing: 4) {
                if let symbol { Image(systemName: symbol).imageScale(.small) }
                Text(words)
            }
            .font(.brand(.footnote, .semibold))
            .padding(.horizontal, 12).padding(.vertical, 7)
            .foregroundStyle(on ? Brand.accent : Brand.text)
            .overlay(Capsule().stroke(on ? Brand.accent : Brand.muted.opacity(0.35), lineWidth: 1))
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
        .accessibilityIdentifier(id)
    }

    private func row(_ voice: API.VoiceInfo, current: API.VoiceInfo?) -> some View {
        let mine = (marked ?? current?.id) == voice.id
        let playing = player.playing == voice.id, loading = player.loading == voice.id
        return HStack(spacing: 10) {
            Button {
                Task {
                    let agent: String = { if case .agent(let n) = who { return n } else { return "" } }()
                    if let why = await player.toggle(voice.id, fetch: { await actions.preview(voice.id, language, agent) }) { said = why }
                }
            } label: {
                ZStack {
                    Circle().fill(playing ? Brand.accent : Brand.muted.opacity(0.15)).frame(width: 34, height: 34)
                    if loading { ProgressView().controlSize(.small) } else {
                        Image(systemName: playing ? "pause.fill" : "play.fill").imageScale(.small).foregroundStyle(playing ? Color.white : Brand.text)
                    }
                }
            }
            .buttonStyle(.plain)
            .disabled(noPreview != nil)
            .opacity(noPreview != nil ? 0.4 : 1)
            .accessibilityLabel("\(VoicesRule.spoken(voice)), \(playing ? VoicesCopy.stop : VoicesCopy.play)")
            .accessibilityIdentifier("voicePlay.\(voice.id)")
            Button { marked = voice.id } label: {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(voice.name + (voice.own == true ? " · \(VoicesCopy.yours)" : "")).font(.brand(.body, .semibold)).foregroundStyle(Brand.text)
                        Text(([voice.describe] + (voice.used_by ?? [])).filter { !$0.isEmpty }.joined(separator: " · "))
                            .font(.brand(.caption)).foregroundStyle(Brand.muted)
                    }
                    Spacer(minLength: 8)
                    if mine { Image(systemName: "checkmark").foregroundStyle(Brand.accent).accessibilityHidden(true) }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(VoicesRule.spoken(voice))
            .accessibilityAddTraits(mine ? .isSelected : [])
            .accessibilityIdentifier("voice.\(voice.id)")
            Button {
                Task {
                    switch await actions.change(["favourite": voice.id, "on": voice.favourite != true]) {
                    case .success(let now): voices = now; said = ""
                    case .failure(let why): said = why.message
                    }
                }
            } label: {
                Image(systemName: voice.favourite == true ? "star.fill" : "star").foregroundStyle(voice.favourite == true ? Brand.accent : Brand.muted)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(VoicesCopy.favourites): \(voice.name)")
            .accessibilityAddTraits(voice.favourite == true ? .isSelected : [])
            .accessibilityIdentifier("voiceStar.\(voice.id)")
        }
    }
}

/// Settings, Voices (design: voices-iphone, left): Pointe's voice for each language, each agent's voice, who sounds
/// alike, what the voice in use can do, and where voices come from.
struct VoicesSheet: View {
    let actions: VoicesActions
    @Environment(\.dismiss) private var dismiss
    @StateObject private var player = VoicePlayer()
    @State private var voices: API.Voices?
    @State private var failed = false
    @State private var said = ""
    @State private var done = ""

    var body: some View {
        NavigationStack {
            BrandForm {
                if failed {
                    Section { Text(VoicesCopy.failed).font(.brand(.footnote)).foregroundStyle(Brand.accent).accessibilityIdentifier("voicesFailed") }
                } else if let voices {
                    Section {
                        who(voices, .pointe("en"), label: VoicesCopy.english)
                        who(voices, .pointe("he"), label: VoicesCopy.hebrewLanguage)
                    } header: { Text(VoicesCopy.pointesVoice).brandKicker() } footer: {
                        Text(VoicesCopy.lede).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                    }
                    Section {
                        if voices.agents.isEmpty {
                            Text(VoicesCopy.noAgents).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                        }
                        ForEach(voices.agents) { who(voices, .agent($0.name), label: $0.name) }
                        ForEach(voices.alike) { pair in
                            HStack(alignment: .firstTextBaseline) {
                                Label(pair.line, systemImage: "exclamationmark.triangle").font(.brand(.footnote)).foregroundStyle(Brand.accent)
                                Spacer(minLength: 8)
                                Button(VoicesCopy.pickForMe) { send(["pick_for": pair.b == "Pointe" ? pair.a : pair.b]) }
                                    .font(.brand(.footnote, .semibold)).accessibilityIdentifier("voicesPickForMe")
                            }
                            .accessibilityIdentifier("voicesAlike")
                        }
                        if !said.isEmpty { Text(said).font(.brand(.footnote)).foregroundStyle(Brand.accent).accessibilityIdentifier("voicesSaid") }
                    } header: { Text(VoicesCopy.agents).brandKicker() }
                    Section {
                        ForEach(voices.features) { feature($0) }
                    } header: { Text(VoicesCopy.features).brandKicker() }
                    Section {
                        ForEach(voices.vendors) { vendor($0) }
                        if !done.isEmpty { Text(done).font(.brand(.footnote)).foregroundStyle(Brand.successText).accessibilityIdentifier("voicesNextCall") }
                    } header: { Text(VoicesCopy.vendors).brandKicker() } footer: {
                        Text(VoicesCopy.vendorsHint).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                    }
                } else {
                    Section { ProgressView().frame(maxWidth: .infinity) }
                }
            }
            .sheetTitle(VoicesCopy.title)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
            .accessibilityIdentifier("voicesSheet")
        }
        .task {
            if let loaded = await actions.load() { voices = loaded } else { failed = true }
        }
        .onDisappear { player.stop() }
    }

    private func send(_ body: [String: any Sendable], then: String = "") {
        Task {
            switch await actions.change(body) {
            case .success(let now): voices = now; said = ""; done = then
            case .failure(let why): said = why.message; done = ""
            }
        }
    }

    /// One whose voice can be chosen: a button that plays its voice now, its voice in words, and the picker behind
    /// it. Greyed, with the reason and the key that unlocks it, when the vendor in use cannot do it (Pointe's Hebrew
    /// voice on a voice with no Hebrew).
    @ViewBuilder private func who(_ voices: API.Voices, _ who: VoicesRule.Who, label: String) -> some View {
        let now = VoicesRule.current(voices, who)
        if let blocked = VoicesRule.blocked(voices, who) {
            VStack(alignment: .leading, spacing: 3) {
                Text(label).foregroundStyle(Brand.muted)
                Text(blocked.reason ?? "").font(.brand(.caption)).foregroundStyle(Brand.muted)
                if let suggest = blocked.suggest { Text(suggest.line).font(.brand(.caption)).foregroundStyle(Brand.text).textSelection(.enabled) }
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("voicesGreyed.\(who.id)")
        } else {
            HStack(spacing: 10) {
                if let now, VoicesRule.feature(voices, "previews")?.greyed != true {
                    let key = "\(who.id).\(now.id)"
                    Button {
                        Task {
                            let agent: String = { if case .agent(let n) = who { return n } else { return "" } }()
                            let language = VoicesRule.language(voices, who, picked: "en")
                            if let why = await player.toggle(key, fetch: { await actions.preview(now.id, language, agent) }) { said = why }
                        }
                    } label: {
                        Image(systemName: player.playing == key ? "pause.circle.fill" : "play.circle").font(.title2)
                            .foregroundStyle(player.playing == key ? Brand.accent : Brand.text)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("\(label), \(now.name), \(player.playing == key ? VoicesCopy.stop : VoicesCopy.play)")
                    .accessibilityIdentifier("voicesPlay.\(who.id)")
                }
                NavigationLink {
                    VoicePicker(who: who, voices: Binding(get: { self.voices ?? voices }, set: { self.voices = $0 }), actions: actions)
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(label)
                        Text([now?.name, now?.describe].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                            .font(.brand(.caption)).foregroundStyle(Brand.muted)
                    }
                }
                .accessibilityIdentifier("voicesWho.\(who.id)")
            }
        }
    }

    /// A feature of the voice in use. Greyed: why, and the vendor key that does it best, as the Mac wrote them.
    private func feature(_ f: API.VoiceFeature) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline) {
                Text(f.title).foregroundStyle(f.greyed ? Brand.muted : Brand.text)
                Spacer(minLength: 8)
                Image(systemName: f.greyed ? "minus.circle" : "checkmark.circle").foregroundStyle(f.greyed ? Brand.muted : Brand.success)
                    .accessibilityHidden(true)
            }
            if let note = f.note { Text(note).font(.brand(.caption)).foregroundStyle(Brand.muted) }
            if f.greyed {
                Text(f.reason ?? "").font(.brand(.caption)).foregroundStyle(Brand.muted)
                if let suggest = f.suggest { Text(suggest.line).font(.brand(.caption)).foregroundStyle(Brand.text).textSelection(.enabled) }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("voiceFeature.\(f.id)")
    }

    /// A vendor Pointe can speak with. On the Mac, one whose key is saved can be used from the next call: the Mac
    /// writes its own configuration, so the iPhone only shows the key's command.
    private func vendor(_ v: API.VoiceVendor) -> some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                Text(v.name).font(.brand(.body, v.in_use ? .semibold : .regular))
                Text(VoicesRule.vendorLine(v)).font(.brand(.caption)).foregroundStyle(Brand.muted)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("voiceVendor.\(v.id)")
            Spacer(minLength: 8)
            if v.in_use {
                Text(VoicesCopy.inUse).font(.brand(.caption)).foregroundStyle(Brand.muted)
            } else if !v.key {
                Text(v.command).font(.brand(.caption)).foregroundStyle(Brand.muted).textSelection(.enabled)
            } else {
                #if os(macOS)
                Button(VoicesCopy.use) { send(["mouth": v.id], then: VoicesCopy.nextCall) }
                    .accessibilityLabel("\(VoicesCopy.use) \(v.name)")
                    .accessibilityIdentifier("voiceVendorUse.\(v.id)")
                #endif
            }
        }
    }
}
