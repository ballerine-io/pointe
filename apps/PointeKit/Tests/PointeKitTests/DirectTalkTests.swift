import Foundation
import Testing
@testable import PointeKit

/// The ways into a direct conversation with an agent from outside the call screen
/// (docs/features/direct-conversation.md): what a link names, which of them may enter by itself, and what the Live
/// Activity says and offers in a conversation.
@Suite struct DirectTalkTests {
    typealias Now = DirectEntry.Now

    @Test func aTalkLinkNamesOneAgentAndNothingElse() {
        #expect(DirectLink.agent(URL(string: "pointe://talk/mika")!) == "mika")
        #expect(DirectLink.agent(URL(string: "POINTE://Talk/Mika")!) == "Mika", "the name keeps its case: the Mac matches it")
        #expect(DirectLink.agent(URL(string: "pointe://talk/night%20owl")!) == "night owl", "a name may have a space (agents.py)")
        #expect(DirectLink.agent(URL(string: "pointe://talk/%D7%9E%D7%99%D7%A7%D7%94")!) == "מיקה")
        for other in ["pointe://talk", "pointe://talk/", "pointe://talk/mika/again", "pointe://talk/mika?then=approve",
                      "pointe://talk/mika#yes", "pointe://machine?line=x", "https://talk/mika", "pointe://pair/mika",
                      "pointe://talk/mi%2Fka", "pointe://talk/%0Amika%0Ayes", "pointe://talk/mika;rm",
                      "pointe://talk/" + String(repeating: "a", count: 41)] {
            #expect(DirectLink.agent(URL(string: other)!) == nil, "\(other)")
        }
    }

    @Test func aLinkIsBuiltForANameAnAgentCanHave() {
        #expect(DirectLink.url(for: "mika")?.absoluteString == "pointe://talk/mika")
        #expect(DirectLink.url(for: "night owl").flatMap(DirectLink.agent) == "night owl")
        #expect(DirectLink.url(for: "") == nil && DirectLink.url(for: "a/b") == nil)
    }

    @Test func aLinkOnlyAsksAndNeverEntersOrDialsByItself() {
        // Any app or web page can open a link, and entering changes who hears the next words.
        for call in [TalkLaunch.Phase.off, .connecting, .live, .reconnecting] {
            #expect(DirectEntry.step(.link, agent: "mika", now: Now(call: call, agents: ["mika"])) == .ask("mika"))
        }
        #expect(DirectEntry.step(.link, agent: "mika", now: Now(paired: false)) == .refuse(.notPaired))
        #expect(DirectEntry.step(.link, agent: "nobody", now: Now(call: .live, agents: ["mika"])) == .refuse(.unknown("nobody")))
    }

    @Test func aTapOnAReplyNotificationEntersOnACallAndOnlyReadsWithout() {
        #expect(DirectEntry.step(.notification, agent: "mika", now: Now(call: .live, agents: ["mika"])) == .enter("mika"),
                "the reply that waited is then played in her voice")
        for call in [TalkLaunch.Phase.off, .connecting, .reconnecting] {
            #expect(DirectEntry.step(.notification, agent: "mika", now: Now(call: call, agents: ["mika"])) == .read("mika"),
                    "a notification never starts a call: its microphone would be open")
        }
    }

    @Test func aTapAnIntentAndTheMenuEnterOnACallAndDialWithout() {
        for source in [DirectEntry.Source.tap, .intent, .menu] {
            #expect(DirectEntry.step(source, agent: "mika", now: Now(call: .live, agents: ["mika", "luke"])) == .enter("mika"))
            #expect(DirectEntry.step(source, agent: "mika", now: Now(call: .off, agents: ["mika"])) == .dial("mika"))
            #expect(DirectEntry.step(source, agent: "mika", now: Now(call: .connecting)) == .dial("mika"), "it enters once the call is up")
            #expect(DirectEntry.step(source, agent: "mika", now: Now(paired: false, call: .off)) == .refuse(.notPaired))
        }
    }

    @Test func theAgentIsMatchedByItsOwnSpellingAndNeverGuessed() {
        #expect(DirectEntry.match("Mika", in: ["mika", "luke"]) == "mika", "Siri capitalises a name")
        #expect(DirectEntry.match("mika", in: ["Mika", "mika"]) == "mika", "the exact one first")
        #expect(DirectEntry.match("mik", in: ["mika"]) == nil, "never a near match: the words would reach somebody else")
        #expect(DirectEntry.match("mika", in: nil) == "mika", "the Mac has not listed its agents yet: it decides")
        #expect(DirectEntry.match("mika", in: []) == nil)
        #expect(DirectEntry.step(.intent, agent: "Mika", now: Now(call: .live, agents: ["mika"])) == .enter("mika"))
    }

    @Test func theLiveActivitySaysWhoYouAreWithAndWhatSheIsDoing() {
        let speaking = TalkActivityState.with(DirectNow(name: "mika", state: "speaking"), ptt: true, pressOpen: false,
                                              talkLabel: "Hold to talk", needs: 1, mac: "studio")
        #expect(speaking == TalkActivityState(kind: .with, title: "With mika", detail: "Speaking", needs: 1, mac: "studio",
                                              agent: "mika", talk: "Hold to talk"))
        let working = TalkActivityState.with(DirectNow(name: "mika", state: "working", workingFor: 42.6, activity: "reading the calendar"),
                                             ptt: false, pressOpen: false, talkLabel: "Hold to talk", needs: 0, mac: "studio")
        #expect(working.detail == "Working · 0:42 · reading the calendar")
        #expect(working.talk == nil, "the microphone is always on: it is already listening, so no talk button")
        let listening = TalkActivityState.with(DirectNow(name: "mika", state: "listening"), ptt: true, pressOpen: false,
                                               talkLabel: "Tap to talk", needs: 0, mac: "studio")
        #expect(listening.detail == "Listening" && listening.talk == "Tap to talk")
        let open = TalkActivityState.with(DirectNow(name: "mika", state: "listening"), ptt: true, pressOpen: true,
                                          talkLabel: "Hold to talk", needs: 0, mac: "studio")
        #expect(open.kind == .talking && open.detail == "With mika", "an open press keeps Send and Cancel, and says who hears it")
    }

    @Test func theTimeSheHasWorkedReadsAsAClock() {
        #expect(DirectTalkCopy.clock(0) == "0:00" && DirectTalkCopy.clock(8.9) == "0:08" && DirectTalkCopy.clock(75) == "1:15")
        #expect(DirectTalkCopy.detail(state: "working", workingFor: nil, activity: "") == "Working")
        #expect(DirectTalkCopy.detail(state: "something new", workingFor: nil, activity: nil) == "Listening")
    }

    @Test func aCallFromBeforeTheConversationDecodesAsItDid() throws {
        // The activity's state is kept by iOS across an update of the app: the new fields are optional.
        let old = #"{"kind": "ready", "title": "On a call", "detail": "Press again to talk", "needs": 0, "mac": "studio"}"#
        let state = try JSONDecoder().decode(TalkActivityState.self, from: Data(old.utf8))
        #expect(state.kind == .ready && state.agent == nil && state.talk == nil)
    }

    @Test func noWordHereHasAnEmDash() {
        let words = [DirectTalkCopy.talkTo("mika"), DirectTalkCopy.ask("mika"), DirectTalkCopy.askWhy("mika"), DirectTalkCopy.entered("mika"),
                     DirectTalkCopy.noAgent("mika"), DirectTalkCopy.notEntered("mika", DirectTalkCopy.noAnswer), DirectTalkCopy.intentAbout]
        #expect(!words.contains { $0.contains("\u{2014}") })
    }
}
