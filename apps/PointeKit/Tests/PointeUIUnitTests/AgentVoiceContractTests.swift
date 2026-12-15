import XCTest
@testable import PointeUI

/// The rules of a direct conversation, held to pointe/direct.py: the cases of tests/fixtures/direct_contract.json, which
/// tests/test_direct_contract.py runs in Python.
final class AgentVoiceContractTests: XCTestCase {
    struct Contract: Decodable {
        struct Command: Decodable { let said: String, kind: String?, rest: String? }
        struct Split: Decodable {
            struct Gives: Decodable { let spoken: [String], screen: String, how: String, closed: Bool }
            let name: String, text: String, limit: [Int], final: Bool, clean: String, gives: Gives
        }
        struct Step: Decodable {
            struct After: Decodable { let playing: String?, replies: [String: [String]] }
            let `do`: String
            let id: String?, session: String?, text: String?, limit: [Int]?
            let final: Bool?, error: Bool?, interrupted: Bool?, heard_chars: Int?
            let gives: Gives?
            let after: After?
        }
        /// What a step hands back: sentences, or a reply's id.
        enum Gives: Decodable, Equatable {
            case sentences([String]), id(String)
            init(from decoder: Decoder) throws {
                let c = try decoder.singleValueContainer()
                self = if let many = try? c.decode([String].self) { .sentences(many) } else { .id(try c.decode(String.self)) }
            }
        }
        struct Ledger: Decodable { let name: String, steps: [Step] }
        let command: [Command], split: [Split], ledger: [Ledger]
    }

    private func contract() throws -> Contract {
        try JSONDecoder().decode(Contract.self, from: Data(Repo.text("tests/fixtures/direct_contract.json").utf8))
    }

    func testWhatPointeCatchesItself() throws {
        let cases = try contract().command
        XCTAssertGreaterThan(cases.count, 50)
        for c in cases {
            let got = AgentVoiceCommand.of(c.said)
            XCTAssertEqual(got?.kind.rawValue, c.kind, c.said)
            XCTAssertEqual(got?.rest ?? "", c.rest ?? "", c.said)
        }
        XCTAssertEqual(Set(cases.compactMap(\.kind)), Set(AgentVoiceCommand.Kind.allCases.map(\.rawValue)))
    }

    func testWhichPartOfAReplyIsSaid() throws {
        let cases = try contract().split
        XCTAssertGreaterThan(cases.count, 25)
        for c in cases {
            let got = AgentVoiceParts.split(c.text, words: c.limit[0], sentences: c.limit[1], final: c.final) { sentence in
                switch c.clean {
                case "as_written": sentence
                case "no_links": sentence.contains("http") || sentence.contains("```") ? nil : sentence
                default: nil
                }
            }
            // Compared as code points: Swift calls two spellings of one letter equal, and Python does not.
            XCTAssertEqual(got.spoken.map(Self.points), c.gives.spoken.map(Self.points), c.name)
            XCTAssertEqual(Self.points(got.screen), Self.points(c.gives.screen), c.name)
            XCTAssertEqual(got.how.rawValue, c.gives.how, c.name)
            XCTAssertEqual(got.closed, c.gives.closed, c.name)
        }
    }

    func testTheLedger() throws {
        let cases = try contract().ledger
        XCTAssertGreaterThan(cases.count, 15)
        for c in cases {
            var ledger = AgentVoiceLedger()
            for (n, step) in c.steps.enumerated() {
                XCTAssertEqual(try run(&ledger, step), step.gives, "\(c.name), step \(n): \(step.do)")
                guard let after = step.after else { continue }
                XCTAssertEqual(ledger.playing, after.playing, "\(c.name), step \(n): \(step.do)")
                let states = Dictionary(uniqueKeysWithValues: ledger.records.map { r in
                    (r.id, [r.state.rawValue] + r.sentences.map(\.state.rawValue))
                })
                XCTAssertEqual(states, after.replies, "\(c.name), step \(n): \(step.do)")
            }
            XCTAssertTrue(ledger.saidTwice.isEmpty, c.name)
        }
    }

    private func run(_ ledger: inout AgentVoiceLedger, _ step: Contract.Step) throws -> Contract.Gives? {
        let id = step.id ?? "", session = step.session ?? "mika"
        switch step.do {
        case "sync":
            let text = try XCTUnwrap(step.text), final = try XCTUnwrap(step.final), limit = step.limit ?? [60, 8]
            let parts = AgentVoiceParts.split(text, words: limit[0], sentences: limit[1], final: final)
            ledger.sync(id, session: session, text: text, parts: parts, final: final, error: step.error ?? false)
        case "take": return .sentences(ledger.take(id))
        case "go_on": return .sentences(ledger.goOn(id))
        case "again": return .sentences(ledger.again(id))
        case "cut": ledger.cut(id)
        case "silence": ledger.silence(id)
        case "said": ledger.mouthSaid(try XCTUnwrap(step.text))
        case "stopped": ledger.mouthStopped(interrupted: step.interrupted ?? false, heardChars: step.heard_chars)
        case "last": return ledger.last(session).map { .id($0.id) }
        case "unheard": return ledger.unheard(session).map { .id($0.id) }
        default: XCTFail("no such step: \(step.do)")
        }
        return nil
    }

    private static func points(_ text: String) -> [UInt32] { text.unicodeScalars.map(\.value) }
}
