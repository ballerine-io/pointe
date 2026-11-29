import XCTest
@testable import PointeUI

/// Voices (docs/features/voices.md): the Mac decides what the vendor in use can do; the apps show its answer, greyed
/// features with their reason and the key that does it best, and send one choice at a time.
final class VoicesTests: XCTestCase {
    private func answer(_ json: String) throws -> API.Voices { try JSONDecoder().decode(API.Voices.self, from: Data(json.utf8)) }

    func testTheSampleAnswerIsWhatTheMacWrites() throws {
        let voices = try XCTUnwrap(Demo.voices, "Demo.voices is the Mac's own answer and must decode")
        XCTAssertEqual(voices.vendor, "elevenlabs")
        XCTAssertEqual(voices.voices.filter { $0.cast == true }.count, 12)
        XCTAssertEqual(voices.agents.map(\.name), ["juniper", "hermes"])
        XCTAssertEqual(VoicesRule.current(voices, .pointe("en"))?.name, "Eric")
        XCTAssertEqual(voices.features.filter(\.greyed).map(\.id), ["localVoice"])
        XCTAssertNil(VoicesRule.blocked(voices, .pointe("he")), "this voice speaks Hebrew")
        XCTAssertEqual(voices.vendors.first.map(VoicesRule.vendorLine), "Hebrew · 0.2 s · $0.04")
    }

    func testAGreyedFeatureCarriesItsReasonAndTheKeyThatDoesItBest() throws {
        let voices = try answer(#"""
        {"vendor": "local", "name": "This Mac (Kokoro)",
         "features": [{"id": "hebrew", "title": "Hebrew voices", "state": "greyed", "reason": "The voice on this Mac speaks English only.",
                       "suggest": {"vendor": "elevenlabs", "command": "pointe key elevenlabs", "line": "Hebrew voices: add an ElevenLabs key, pointe key elevenlabs"}},
                      {"id": "speed", "title": "Speaking speed", "state": "ok"}],
         "vendors": [{"id": "local:kokoro-mlx", "name": "This Mac (Kokoro)", "in_use": true, "key": true, "hebrew": false, "first_audio_ms": 185, "usd_per_1k": null},
                     {"id": "cartesia:sonic-3.6", "name": "Cartesia Sonic", "hebrew": true, "first_audio_ms": null, "usd_per_1k": 0.05, "live": false, "command": "pointe key cartesia"}],
         "pointe": {"en": {"id": "af_heart", "name": "Heart", "describe": "American"}, "he": {"id": "af_heart", "name": "Heart"}},
         "agents": [], "voices": [{"id": "af_heart", "name": "Heart", "describe": "American", "hebrew": false, "used_by": ["Pointe, English"]}], "alike": []}
        """#)
        let blocked = try XCTUnwrap(VoicesRule.blocked(voices, .pointe("he")), "Pointe's Hebrew voice cannot be chosen with this voice")
        XCTAssertEqual(blocked.reason, "The voice on this Mac speaks English only.")
        XCTAssertEqual(blocked.suggest?.line, "Hebrew voices: add an ElevenLabs key, pointe key elevenlabs")
        XCTAssertNil(VoicesRule.blocked(voices, .pointe("en")))
        XCTAssertEqual(VoicesRule.vendorLine(voices.vendors[0]), "English only · 0.2 s · free")
        XCTAssertEqual(VoicesRule.vendorLine(voices.vendors[1]), "Hebrew · not run by Pointe · $0.05")
        XCTAssertEqual(VoicesRule.listed(voices, .pointe("he")), [], "no voice here speaks Hebrew")
        XCTAssertEqual(VoicesRule.spoken(voices.voices[0]), "Heart, American, in use by Pointe, English")
    }

    func testAChoiceIsSentForTheOneItIsFor() {
        XCTAssertEqual(VoicesRule.Who.pointe("he").body("v1") as NSDictionary, ["who": "pointe", "language": "he", "voice": "v1"])
        XCTAssertEqual(VoicesRule.Who.agent("mika").body("v2") as NSDictionary, ["who": "mika", "voice": "v2"])
        XCTAssertEqual(VoicesRule.Who.pointe("he").label, "Pointe, Hebrew")
    }

    func testFavouritesComeFirstAndAnOlderMacsAnswerStillReads() throws {
        let voices = try answer(#"{"voices": [{"id": "a", "name": "A"}, {"id": "b", "name": "B", "favourite": true}]}"#)
        XCTAssertEqual(VoicesRule.listed(voices, .agent("mika")).map(\.id), ["b", "a"])
        XCTAssertTrue(voices.features.isEmpty && voices.alike.isEmpty)
    }

    func testASpeedTheVoiceCannotDoIsGreyedWithItsReasonNotHidden() throws {
        let status = try JSONDecoder().decode(API.Status.self, from: Data(#"""
        {"connected": true, "sessions": [], "quick": {"length": "concise", "speeds": {}, "speed_shown": false, "by_voice": null,
         "speed_why": {"reason": "Gemini Flash-Lite has no speed number, only a style prompt, so a speed would be a guess.",
                       "line": "Speaking speed: add an ElevenLabs key, pointe key elevenlabs"}}}
        """#.utf8))
        let model = QuickModel(status: status, microphone: "always")
        XCTAssertFalse(model.speedShown)
        XCTAssertEqual(model.speedWhy?.line, "Speaking speed: add an ElevenLabs key, pointe key elevenlabs")
        XCTAssertEqual(model.speedWhy?.spoken, "Gemini Flash-Lite has no speed number, only a style prompt, so a speed would be a guess. Speaking speed: add an ElevenLabs key, pointe key elevenlabs.")
        let realtime = try JSONDecoder().decode(API.Status.self, from: Data(#"{"connected": true, "sessions": [], "quick": {"length": "concise", "speeds": {}, "speed_shown": false, "by_voice": null}}"#.utf8))
        XCTAssertNil(QuickModel(status: realtime, microphone: "always").speedWhy, "a realtime model's own voice: nothing to unlock, so nothing shown")
    }

    func testARefusalIsSaidInTheMacsOwnWords() {
        XCTAssertEqual(VoicesFailure.from(API.Failure.status(404, "No agent is called mika.")).message, "No agent is called mika.")
        XCTAssertEqual(VoicesFailure.from(API.Failure.status(502, "HTTP 502")).message, VoicesCopy.failed)
    }
}
