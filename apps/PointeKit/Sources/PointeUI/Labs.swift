import SwiftUI

// Settings → Labs (pointe/labs.py): meeting mode, people on a shared machine and challenge, each off until turned on.
// While one is off its way in is hidden: Start a meeting (the top bar, Settings, the Mac's Call menu), Meeting settings,
// Challenge in Settings and in a brain dump's review, People in Machines and its Invite. What is already on screen
// stays: a meeting or a challenge that runs ends from its own button. Turning people off signs out everyone invited;
// an older Mac kept them, listed until removed. A Mac that sends no `labs` (an older one) shows everything, as before.

extension API {
    /// Each one on or off, as the Mac decided (labs.py). Nil from an older Mac.
    struct Labs: Decodable, Equatable, Sendable {
        var meeting = true
        var people = true
        var challenge = true

        /// A switch moved on this screen: "meeting", "people" or "challenge".
        mutating func set(_ name: String, _ on: Bool) {
            switch name {
            case "meeting": meeting = on
            case "people": people = on
            case "challenge": challenge = on
            default: break
            }
        }
    }
}

/// The page says the same words (LABS_COPY in pointe/ui_labs.html; tests/test_labs.py).
enum LabsCopy {
    static let title = "Labs"
    static let foot = "Features still taking shape. Each stays off until you turn it on here, and the setting is saved on your computer."
    static let meeting = "Meeting mode"
    static let meetingHint = "Pointe sits in on a meeting, takes notes, and speaks only when you let it."
    static let meetingOff = "Meeting mode is off. Turn it on in Settings, Labs, on your computer's Pointe page or in an updated app."
    static let people = "People on this machine"
    static let peopleHint = "Invite someone to talk to the sessions on this machine, or only to watch them. Turning it off signs out everyone you invited, and turning it on again brings nobody back."
    static let peopleOff = "People on this machine is off. To invite a person, turn it on in Settings, Labs, on your computer's Pointe page or in an updated app."
    static let challenge = "Challenge me"
    static let challengeHint = "The voice argues against your plan, one objection at a time. Nothing is sent while it is on."
    static let challengeOff = "Challenge me is off. Turn it on in Settings, Labs, on your computer's Pointe page or in an updated app."
    static let failed = "Not changed: the Mac did not answer."
}

/// Where each way in shows. Every rule is true for a status with no `labs`.
enum LabsRule {
    /// Start a meeting: while meeting mode is on, or a meeting runs (its button ends it).
    static func meeting(_ status: API.Status?) -> Bool {
        status?.labs?.meeting != false || status?.meeting?.isOn == true
    }

    /// Challenge: while it is on in Labs, or a challenge runs.
    static func challenge(_ status: API.Status?) -> Bool {
        status?.labs?.challenge != false || status?.challenge?.on == true
    }

    /// Invite a person: while people is on in Labs, or a code is out (shown with its Cancel until it ends).
    static func invite(_ status: API.Status?) -> Bool { status?.labs?.people != false || status?.people_invite != nil }

    /// People in Machines: while one may be invited, or anyone is listed. A machine of the owner's own (grant "mine")
    /// has the owner's powers and is listed only there, so it stays, to see and remove, whatever Labs says.
    static func people(_ status: API.Status?) -> Bool { invite(status) || !(status?.people ?? []).isEmpty }

    /// What is about people, not one's own machines: the warning and what people can do. While one may be invited, or
    /// a person is (an older Mac keeps them while People is off).
    static func persons(_ status: API.Status?) -> Bool {
        invite(status) || (status?.people ?? []).contains { $0.grant != "mine" }
    }
}
