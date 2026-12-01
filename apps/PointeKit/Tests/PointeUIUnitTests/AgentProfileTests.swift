import XCTest
@testable import PointeUI

/// An agent's conversation profile on the iPhone and the Mac (docs/features/direct-conversation.md, "The agent's
/// profile"): the same fields as the page and `pointe agent set`, saved one at a time, with the Mac's own labels,
/// choices, refusals and brief.
@MainActor
final class AgentProfileTests: XCTestCase {
    private let json = #"""
    {"agent": "mika",
     "profile": {"say_as": {"en": "Mika", "he": "מיקה"}, "refer": "she", "voice": "", "voice_fallback": {}, "speed": null, "language": "follow",
                 "length": "concise", "style": "", "call_me": "", "long_replies": "short", "code": "screen", "pipe": "word",
                 "read_back": false, "after_pointe": false, "leave_after": 0, "notes": true},
     "fields": {"say_as": "Say the name as", "refer": "Refer to as", "length": "Reply length"},
     "sent": ["language", "length", "style", "call_me", "long_replies", "code"],
     "brief": "[Pointe voice brief v1 #a41c]\nDana is talking to you by voice and hears your reply read aloud. Their name is Dana: use it now and then, not to open every reply.",
     "hash": "a41c", "how": "In front of the first message of the conversation, and again when it changes. Visible in its history.",
     "agents_md": "## Voice (Pointe)\n\nReply in the language of their message.\n", "adherence": "Followed in 9 of her last 10 replies",
     "choices": {"refer": ["she", "he", "they", "it"], "language": {"follow": "follows me", "he": "Hebrew", "en": "English"},
                 "length": ["brief", "concise", "detailed", "thorough"],
                 "long_replies": {"short": "The short part aloud, the rest on screen", "summarize": "Summarize long replies", "all": "Read all"},
                 "code": {"screen": "Screen only", "describe": "Describe"},
                 "pipe": {"word": "Word for word", "clean": "Cleaned up", "brief": "As a brief"}, "speed": [0.8, 0.9, 1.0, 1.1, 1.2]}}
    """#

    private func view() throws -> API.AgentProfileView { try JSONDecoder().decode(API.AgentProfileView.self, from: Data(json.utf8)) }

    /// A Mac that keeps what it is sent, and refuses when told to.
    private final class Mac: @unchecked Sendable {
        var view: API.AgentProfileView
        var refuse: String?
        var down = false
        var saved: [(String, AgentProfileValue)] = []
        init(_ view: API.AgentProfileView) { self.view = view }
    }

    private func model(_ mac: Mac) -> AgentProfileModel {
        AgentProfileModel(name: "mika", actions: AgentProfileActions(load: { _ in
            if mac.down { throw URLError(.cannotConnectToHost) }
            return mac.view
        }, save: { _, field, value in
            if mac.down { throw URLError(.cannotConnectToHost) }
            if let refuse = mac.refuse { throw API.Failure.status(409, refuse) }
            mac.saved.append((field, value))
            if field == "length", case .text(let v) = value { mac.view.profile.length = v; mac.view.brief = "[Pointe voice brief v1 #b7e2]\n\(v)" }
            if field == "notes", case .flag(let v) = value { mac.view.profile.notes = v }
            return mac.view
        }))
    }

    func testTheProfileDecodesWithEveryFieldTheBriefAndHowSheGetsIt() throws {
        let v = try view()
        XCTAssertEqual(v.profile.say_as, ["en": "Mika", "he": "מיקה"])
        XCTAssertNil(v.profile.speed, "null: your device's speed")
        XCTAssertEqual([v.profile.refer, v.profile.language, v.profile.length, v.profile.long_replies, v.profile.code, v.profile.pipe],
                       ["she", "follow", "concise", "short", "screen", "word"])
        XCTAssertTrue(v.profile.notes && !v.profile.read_back && !v.profile.after_pointe)
        XCTAssertTrue(v.brief.hasPrefix("[Pointe voice brief v1 #a41c]\n"))
        XCTAssertEqual(v.adherence, "Followed in 9 of her last 10 replies")
        XCTAssertEqual(v.choices.speed, [0.8, 0.9, 1.0, 1.1, 1.2])
    }

    func testAnOlderMacsProfileKeepsTheDefaultsTheMacWouldGive() throws {
        let v = try JSONDecoder().decode(API.AgentProfileView.self, from: Data(#"{"agent": "mika", "profile": {"refer": "he"}}"#.utf8))
        XCTAssertEqual(v.profile.refer, "he")
        XCTAssertEqual([v.profile.language, v.profile.length, v.profile.pipe], ["follow", "concise", "word"])
        XCTAssertTrue(v.profile.notes, "Keep notes is on unless turned off")
        XCTAssertEqual(v.sent, [])
        // The defaults are agent_profile.Profile's.
        let python = try Repo.text("pointe/agent_profile.py")
        for line in [#"refer: str = "it""#, #"language: str = "follow""#, #"length: str = "concise""#, #"long_replies: str = "short""#,
                     #"code: str = "screen""#, #"pipe: str = "word""#, "notes: bool = True", "leave_after: int = 0"] {
            XCTAssertTrue(python.contains(line), line)
        }
        XCTAssertEqual(API.AgentProfile().refer, "it")
    }

    func testEveryFieldThePageAndTheCommandLineHaveIsOnTheForm() throws {
        let python = try Repo.text("pointe/agent_profile.py"), form = try Repo.source("AgentProfile.swift")
        let fields = ["say_as", "refer", "voice", "voice_fallback", "speed", "language", "length", "style", "call_me", "long_replies", "code", "pipe",
                      "read_back", "after_pointe", "leave_after", "notes"]
        XCTAssertEqual(Set(AgentProfileCopy.fields.keys), Set(fields))
        for field in fields {
            XCTAssertTrue(python.contains("\"\(field)\": \"\(AgentProfileCopy.fields[field]!)\""), "\(field): the Mac's own label")
            XCTAssertTrue(form.contains("\"\(field)\""), "\(field) has a row")
        }
        XCTAssertEqual(AgentProfileRule.styleMax, 300)
        XCTAssertTrue(python.contains("STYLE_MAX = 300") && python.contains("NAME_MAX = 40") && python.contains("0 <= secs <= 3600"))
    }

    func testChoicesKeepTheMacsOrderWhichJSONDoesNot() throws {
        let v = try view(), python = try Repo.text("pointe/agent_profile.py")
        XCTAssertEqual(AgentProfileRule.options("language", v.choices).map(\.value), ["follow", "he", "en"])
        XCTAssertEqual(AgentProfileRule.options("language", v.choices).map(\.label), ["Follows me", "Hebrew", "English"])
        XCTAssertEqual(AgentProfileRule.options("long_replies", v.choices).map(\.value), ["short", "summarize", "all"])
        XCTAssertEqual(AgentProfileRule.options("pipe", v.choices).map(\.label), ["Word for word", "Cleaned up", "As a brief"])
        XCTAssertEqual(AgentProfileRule.options("code", v.choices).map(\.label), ["Screen only", "Describe"])
        XCTAssertEqual(AgentProfileRule.options("length", v.choices).map(\.label), ["Brief", "Concise", "Detailed", "Thorough"])
        XCTAssertEqual(AgentProfileRule.options("refer", v.choices).map(\.label), ["she", "he", "they", "it"])
        for line in [#"LANGUAGES = {"follow": "follows me", "he": "Hebrew", "en": "English"}"#,
                     #"LONG = {"short": "The short part aloud, the rest on screen", "summarize": "Summarize long replies", "all": "Read all"}"#,
                     #"CODE = {"screen": "Screen only", "describe": "Describe"}"#,
                     #"PIPES = {"word": "Word for word", "clean": "Cleaned up", "brief": "As a brief"}"#] {
            XCTAssertTrue(python.contains(line), "the order here is this line's: \(line)")
        }
        var newer = v.choices
        newer.pipe["sung"] = "sung to it"
        XCTAssertEqual(AgentProfileRule.options("pipe", newer).map(\.value), ["word", "clean", "brief", "sung"], "a choice from a newer Mac comes last")
        XCTAssertEqual(AgentProfileRule.speed(0.8), "0.8×")
        XCTAssertEqual(AgentProfileRule.speed(1.0), "1×")
    }

    func testAChangeSendsOneFieldAndTheBriefIsTheMacsNewOne() async throws {
        let mac = Mac(try view()), model = model(mac)
        await model.load()
        XCTAssertEqual(model.view?.profile.length, "concise")
        let before = model.version
        await model.set("length", .text("brief"))
        XCTAssertEqual(mac.saved.count, 1)
        XCTAssertEqual(mac.saved[0].0, "length")
        XCTAssertEqual(mac.saved[0].1, .text("brief"))
        XCTAssertEqual(model.view?.profile.length, "brief")
        XCTAssertEqual(model.view?.brief, "[Pointe voice brief v1 #b7e2]\nbrief", "the exact text she receives, as the Mac now writes it")
        XCTAssertNil(model.refusal)
        XCTAssertGreaterThan(model.version, before)
    }

    func testARefusalShowsTheMacsOwnWordsAndAChoiceGoesBackWhileTypedWordsStay() async throws {
        let mac = Mac(try view()), model = model(mac)
        await model.load()
        mac.refuse = "The style note is up to 300 letters; that one has 301."
        var version = model.version
        await model.set("style", .text(String(repeating: "a", count: 301)), typed: true)
        XCTAssertEqual(model.refusal?.field, "style")
        XCTAssertEqual(model.refusal?.line, "The style note is up to 300 letters; that one has 301.")
        XCTAssertEqual(model.version, version, "typed words stay in the field, to be fixed")
        XCTAssertEqual(model.view?.profile.style, "", "the profile is still what the Mac holds")
        mac.refuse = "Reply length is one of: brief, concise, detailed, thorough."
        version = model.version
        await model.set("length", .text("epic"))
        XCTAssertGreaterThan(model.version, version, "a choice goes back to what the Mac holds")
        mac.refuse = nil
        await model.set("notes", .flag(false))
        XCTAssertNil(model.refusal, "the next change that is taken clears it")
        XCTAssertEqual(model.view?.profile.notes, false)
    }

    func testAMacThatDoesNotAnswerIsSaidInThePagesWords() async throws {
        let mac = Mac(try view()), model = model(mac)
        mac.down = true
        await model.load()
        XCTAssertNil(model.view)
        XCTAssertEqual(model.problem, "The profile did not load: the Mac did not answer.")
        mac.down = false
        await model.load()
        XCTAssertNil(model.problem)
        mac.down = true
        await model.set("notes", .flag(false))
        XCTAssertEqual(model.refusal?.line, "Not saved: the Mac did not answer.")
        let page = try Repo.text("pointe/ui_direct.html")
        XCTAssertTrue(page.contains("notLoaded: '\(AgentProfileCopy.notLoaded)', notSaved: '\(AgentProfileCopy.notSaved)'"))
    }

    func testWhatEachKindOfValueSends() {
        XCTAssertEqual(AgentProfileRule.perLanguage(english: " Mika ", hebrew: ""), .perLanguage(["en": "Mika"]))
        XCTAssertEqual(AgentProfileRule.perLanguage(english: "", hebrew: "  "), .unset, "none filled in: the default, as the page's null")
        XCTAssertTrue(AgentProfileValue.unset.json is NSNull)
        XCTAssertEqual(AgentProfileValue.number(0.9).json as? Double, 0.9)
        XCTAssertEqual(AgentProfileValue.flag(true).json as? Bool, true)
        XCTAssertEqual(AgentProfileRule.leaveAfter(""), 0)
        XCTAssertEqual(AgentProfileRule.leaveAfter(" 90 "), 90)
        XCTAssertNil(AgentProfileRule.leaveAfter("3601"))
        XCTAssertNil(AgentProfileRule.leaveAfter("soon"), "the Mac says why, in its own words")
        let data = try? JSONSerialization.data(withJSONObject: ["speed": AgentProfileValue.unset.json])
        XCTAssertEqual(data.map { String(decoding: $0, as: UTF8.self) }, #"{"speed":null}"#)
    }

    func testTheWordsAreThePages() throws {
        let page = try Repo.text("pointe/ui_direct.html")
        XCTAssertTrue(page.contains("profileTitle: name => `${name}'s profile`") && AgentProfileCopy.title("mika") == "mika's profile")
        XCTAssertTrue(page.contains("sent: name => `Sent to ${name}`") && AgentProfileCopy.sent("mika") == "Sent to mika")
        XCTAssertTrue(page.contains("sentFoot: name => `The fields marked “Sent to ${name}” make up the brief. The rest stay with Pointe.`"))
        XCTAssertEqual(AgentProfileCopy.sentFoot("mika"), "The fields marked “Sent to mika” make up the brief. The rest stay with Pointe.")
        XCTAssertTrue(page.contains("receives: name => `What ${name} receives`") && AgentProfileCopy.receives("mika") == "What mika receives")
        XCTAssertTrue(page.contains("briefLabel: name => `The exact brief ${name} receives`"))
        XCTAssertTrue(page.contains("profileHint: name => `How ${name} talks with you: name, voice, language, reply length, and the brief it receives`"))
        XCTAssertTrue(page.contains("copy: '\(AgentProfileCopy.copy)', copied: '\(AgentProfileCopy.copied)', done: '\(AgentProfileCopy.done)'"))
        XCTAssertTrue(page.contains("deviceSpeed: \"\(AgentProfileCopy.deviceSpeed)\", english: '\(AgentProfileCopy.english)', hebrew: '\(AgentProfileCopy.hebrew)', seconds: '\(AgentProfileCopy.seconds)'"))
        XCTAssertTrue(page.contains("voiceHint: '\(AgentProfileCopy.voiceHint)'"))
        XCTAssertFalse([AgentProfileCopy.who, AgentProfileCopy.answers, AgentProfileCopy.stricter, AgentProfileCopy.chooseVoice, AgentProfileCopy.assigned]
            .contains { $0.contains("\u{2014}") })
    }

    func testTheDemosProfileSavesAndRefusesAsTheMacDoes() async throws {
        let actions = Demo.agentProfileActions()
        let model = AgentProfileModel(name: "mika", actions: actions)
        await model.load()
        XCTAssertEqual(model.view?.profile.say_as, ["en": "Mika", "he": "מיקה"])
        XCTAssertTrue(model.view?.brief.contains("Aloud: about 30 words, 2 sentences") == true)
        await model.set("length", .text("brief"))
        XCTAssertTrue(model.view?.brief.contains("Aloud: about 15 words, 1 sentence") == true, "the brief follows the change")
        await model.set("style", .text(String(repeating: "a", count: 301)), typed: true)
        XCTAssertEqual(model.refusal?.line, "The style note is up to 300 letters; that one has 301.")
        XCTAssertTrue(try Repo.text("pointe/agent_profile.py").contains(#"raise ValueError(f"The style note is up to {STYLE_MAX} letters; that one has {len(text)}.")"#))
    }

    func testTheVoiceIsChosenInTrackBsVoicesSheetThroughOneSeam() throws {
        // The profile does not draw a voice picker of its own: it opens the Voices sheet (Voices.swift), where a voice is
        // heard before it is chosen.
        let form = try Repo.source("AgentProfile.swift"), call = try Repo.source("CallView.swift")
        XCTAssertTrue(form.contains("if let voices = model.actions.voices"))
        XCTAssertTrue(call.contains("case .voices: showVoices = true"))
        XCTAssertFalse(form.contains("VoicesSheet("), "one component draws the voices")
    }
}
