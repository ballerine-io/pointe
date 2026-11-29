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

        enum CodingKeys: String, CodingKey { case id, name, describe, own, cast, favourite, used_by, hebrew }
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

        enum CodingKeys: String, CodingKey { case vendor, name, features, vendors, pointe, agents, voices, alike, all }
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

struct VoicesSheet: View {
    let load: () async -> API.Voices?
    /// Sends one change (`VoicesRule.Who.body`, a favourite, "pick for me") and gives the Mac's new answer, or its words for why not.
    let change: ([String: any Sendable]) async -> Result<API.Voices, VoicesFailure>
    @Environment(\.dismiss) private var dismiss
    @State private var voices: API.Voices?
    @State private var failed = false
    @State private var said = ""

    var body: some View {
        NavigationStack {
            BrandForm {
                if failed {
                    Section { Text(VoicesCopy.failed).font(.brand(.footnote)).foregroundStyle(Brand.accent).accessibilityIdentifier("voicesFailed") }
                } else if let voices {
                    Section {
                        who(voices, .pointe("en"))
                        who(voices, .pointe("he"))
                    } header: { Text(VoicesCopy.lede).textCase(nil).brandFootnote() }
                    Section {
                        if voices.agents.isEmpty {
                            Text(VoicesCopy.noAgents).font(.brand(.footnote)).foregroundStyle(Brand.muted)
                        }
                        ForEach(voices.agents) { who(voices, .agent($0.name)) }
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
                    }
                    Section {
                        ForEach(voices.features) { feature($0) }
                    } header: { Text(VoicesCopy.features).brandKicker() }
                    Section {
                        ForEach(voices.vendors) { vendor($0) }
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
            if let loaded = await load() { voices = loaded } else { failed = true }
        }
    }

    private func send(_ body: [String: any Sendable]) {
        Task {
            switch await change(body) {
            case .success(let now): voices = now; said = ""
            case .failure(let why): said = why.message
            }
        }
    }

    /// One whose voice can be chosen: its voice now, and the list behind it. Greyed, with the reason and the key that
    /// unlocks it, when the vendor in use cannot do it (Pointe's Hebrew voice on a voice with no Hebrew).
    @ViewBuilder private func who(_ voices: API.Voices, _ who: VoicesRule.Who) -> some View {
        let now = VoicesRule.current(voices, who)
        if let blocked = VoicesRule.blocked(voices, who) {
            VStack(alignment: .leading, spacing: 3) {
                Text(who.label).foregroundStyle(Brand.muted)
                Text(blocked.reason ?? "").font(.brand(.caption)).foregroundStyle(Brand.muted)
                if let suggest = blocked.suggest { Text(suggest.line).font(.brand(.caption)).foregroundStyle(Brand.text).textSelection(.enabled) }
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("voicesGreyed.\(who.id)")
        } else {
            NavigationLink {
                picker(who)
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(who.label)
                    Text([now?.name, now?.describe].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                        .font(.brand(.caption)).foregroundStyle(Brand.muted)
                }
            }
            .accessibilityIdentifier("voicesWho.\(who.id)")
        }
    }

    /// The voices to choose from for one of them: a tap keeps it, the star keeps a favourite. Hearing a voice before
    /// choosing is on the page for now.
    private func picker(_ who: VoicesRule.Who) -> some View {
        BrandForm {
            Section {
                ForEach(voices.map { VoicesRule.listed($0, who) } ?? []) { voice in
                    HStack(spacing: 10) {
                        Button { send(who.body(voice.id)) } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(voice.name + (voice.own == true ? " · \(VoicesCopy.yours)" : "")).foregroundStyle(Brand.text)
                                    Text(([voice.describe] + (voice.used_by ?? [])).filter { !$0.isEmpty }.joined(separator: " · "))
                                        .font(.brand(.caption)).foregroundStyle(Brand.muted)
                                }
                                Spacer(minLength: 8)
                                if voices.flatMap({ VoicesRule.current($0, who) })?.id == voice.id {
                                    Image(systemName: "checkmark").foregroundStyle(Brand.accent).accessibilityLabel(VoicesCopy.inUse)
                                }
                            }
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(VoicesRule.spoken(voice))
                        .accessibilityIdentifier("voice.\(voice.id)")
                        Button { send(["favourite": voice.id, "on": voice.favourite != true]) } label: {
                            Image(systemName: voice.favourite == true ? "star.fill" : "star")
                                .foregroundStyle(voice.favourite == true ? Brand.accent : Brand.muted)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("\(VoicesCopy.favourites): \(voice.name)")
                        .accessibilityAddTraits(voice.favourite == true ? .isSelected : [])
                    }
                }
            } footer: {
                if !said.isEmpty { Text(said).font(.brand(.footnote)).foregroundStyle(Brand.accent) }
            }
        }
        .sheetTitle(who.label)
        .accessibilityIdentifier("voicesPicker")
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

    private func vendor(_ v: API.VoiceVendor) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline) {
                Text(v.name).font(.brand(.body, v.in_use ? .semibold : .regular))
                Spacer(minLength: 8)
                Text(v.in_use ? VoicesCopy.inUse : v.key ? "" : v.command).font(.brand(.caption)).foregroundStyle(Brand.muted).textSelection(.enabled)
            }
            Text(VoicesRule.vendorLine(v)).font(.brand(.caption)).foregroundStyle(Brand.muted)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("voiceVendor.\(v.id)")
    }
}
