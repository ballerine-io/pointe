import XCTest
@testable import PointeUI

/// Settings → Labs (pointe/labs.py, Labs.swift): what a new Mac, a Mac that uses them and an older Mac show, and that
/// a meeting or a challenge that runs, or a person already invited, keeps its way out. No screen: the rules and the
/// Settings model, from the status a Mac sends.
@MainActor
final class LabsTests: XCTestCase {
    private func status(_ labs: String?, extra: String = "") -> API.Status {
        let json = """
        {"connected": true, "mode": "orchestrator", "talk": [], "hearing": "",
         "sessions": [{"name": "billing", "working": true, "waiting": false, "needs": null}],
         "agents": {"count": 0}, "agents_setting": {"on": true, "forced": false}\(labs.map { #", "labs": \#($0)"# } ?? "")\(extra)}
        """
        return try! JSONDecoder().decode(API.Status.self, from: Data(json.utf8))
    }

    private let new = #"{"meeting": false, "people": false, "challenge": false}"#
    private let old = #"{"meeting": true, "people": true, "challenge": true}"#

    private func model(_ s: API.Status) -> CallSettingsModel {
        CallSettingsModel(status: s, prefs: nil, microphone: "always", talkStyle: .hold, live: true, dumping: false,
                          driving: false, driveSuggest: false, demo: false)
    }

    func testANewMacHidesAllThreeWaysIn() {
        let s = status(new)
        XCTAssertFalse(LabsRule.meeting(s))
        XCTAssertFalse(LabsRule.challenge(s))
        XCTAssertFalse(LabsRule.invite(s))
        XCTAssertFalse(LabsRule.people(s))
        let m = model(s)
        XCTAssertFalse(m.meetingShown)
        XCTAssertFalse(m.challengeShown)
        XCTAssertEqual(m.labs, API.Labs(meeting: false, people: false, challenge: false), "the Labs switches, off")
    }

    func testAMacThatUsesThemAndAnOlderMacShowThemAsBefore() {
        for s in [status(old), status(nil)] {
            XCTAssertTrue(LabsRule.meeting(s) && LabsRule.challenge(s) && LabsRule.invite(s) && LabsRule.people(s))
            XCTAssertTrue(model(s).meetingShown && model(s).challengeShown)
        }
        XCTAssertNil(model(status(nil)).labs, "an older Mac: no Labs switches")
    }

    func testWhatRunsKeepsItsButtonAndPeopleInvitedStayListed() {
        let meeting = status(new, extra: #", "meeting": {"on": true, "mode": "listening"}"#)
        XCTAssertTrue(LabsRule.meeting(meeting), "a meeting that runs ends from its button")
        let challenge = status(new, extra: #", "challenge": {"id": "c1", "on": true, "plan": "", "sessions": [], "objections": 0, "evidence": 0, "items": []}"#)
        XCTAssertTrue(LabsRule.challenge(challenge), "so does a challenge")
        let people = status(new, extra: #", "people": [{"name": "dana", "grant": "watch"}]"#)
        XCTAssertTrue(LabsRule.people(people), "Dana stays listed, and removable")
        XCTAssertFalse(LabsRule.invite(people), "nobody new is invited")
    }

    func testACodeOutWhenPeopleGoesOffKeepsItsSectionAndCancel() {
        let s = status(new, extra: #", "people_invite": {"code": "K7PQ-2MXD", "name": "Dana", "grant": "send"}"#)
        XCTAssertTrue(LabsRule.invite(s) && LabsRule.people(s), "the code stays on screen with its Cancel until it ends")
    }

    func testAMachineOfOnesOwnIsNotAPersonToList() {
        let s = status(new, extra: #", "people": [{"name": "studio", "grant": "mine"}]"#)
        XCTAssertFalse(LabsRule.people(s))
    }

    func testASwitchMovesOnlyItsOwnFeature() {
        var labs = API.Labs(meeting: false, people: false, challenge: false)
        labs.set("meeting", true)
        XCTAssertEqual(labs, API.Labs(meeting: true, people: false, challenge: false))
        labs.set("nonsense", true)
        XCTAssertEqual(labs, API.Labs(meeting: true, people: false, challenge: false))
    }

    func testAgentsAreOutOfLabsAndTheRowSaysConnectAnAgentWhileNoneIs() {
        let m = model(status(new))
        XCTAssertTrue(m.agents && m.agentCount == 0, "Settings, Agents: Connect an agent")
        XCTAssertNotNil(m.agentsSetting)
        XCTAssertEqual(AgentsCopy.add, "Connect an agent")
    }

    /// The words a person reads: plain, with no dash standing in for a comma.
    func testTheWordsHaveNoEmDash() {
        for words in [LabsCopy.title, LabsCopy.foot, LabsCopy.meeting, LabsCopy.meetingHint, LabsCopy.meetingOff, LabsCopy.people,
                      LabsCopy.peopleHint, LabsCopy.peopleOff, LabsCopy.challenge, LabsCopy.challengeHint, LabsCopy.challengeOff,
                      AgentsCopy.setting, AgentsCopy.settingHelp] {
            XCTAssertFalse(words.contains("\u{2014}"), words)
        }
    }
}
