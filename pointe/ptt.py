"""Push to talk: the daemon's input gate. With the microphone set to "ptt", audio passes only while a press holds the
gate open (plus a short tail), so nothing reaches the ears or any vendor otherwise. One exception: while a meeting is
on, the room's audio goes to the meeting stream without a press (starting a meeting took consent and shows a recording
indicator); the conversation still hears only a press. The clients stop sending too, but
this gate is the rule: the daemon is what talks to vendors. Pure state, driven by the call's PttGate with the clock.

A press is one message, as a voice message is (docs/design/push-to-talk-modes.md): what the ears hear while it is on is
kept here, shown as a draft, and sent as one turn once the press has closed and the ears have given its last words."""

TAIL_SECS = 0.4  # kept after a release, so the last word is not cut; the clients send the same tail
LINK_SLACK_SECS = 0.2  # the tail's audio arrives after the release message, by up to the link's jitter
MAX_OPEN_SECS = 90.0  # a thumb on the phone in a pocket: the press ends itself
QUIET_LINK_SECS = 2.0  # open but no audio arriving: the release was lost with the link
FINAL_WAIT_SECS = 2.0  # after the finalize, the longest a send waits for the last words: Soniox says when (its <fin>),
# well inside this; Gemini is asked for them then too; words after this are their own turn
COMMIT_WAIT_SECS = 5.0  # the same for ears with no finalize (OpenAI, ElevenLabs): they commit the audio when the voice
# detector calls the speech over (up to 1 s after the tail), and the press goes once that commit's words are in; this
# only when they never come


GATE_ENDED = ("held too long", "no audio")  # closed_why when the gate ended a press itself, not a release


class Ptt:
    def __init__(self) -> None:
        # What became of the last press: {at, sent, why, bytes}. why: "sent", "nothing_heard" (sound, no words),
        # "no_audio" (no bytes, or only zeros: a muted or dead microphone), "ears_reconnecting" (the ears dropped during
        # it), "timeout" (the gate ended it: held too long, or the release was lost), "call_ended" (the call ended before
        # its words were sent: they never are). Outlives a reconnect: the screens compare its time with their own release.
        self.last: dict | None = None
        self.reset()

    def reset(self) -> None:
        """A new call starts closed."""
        self.open = False
        self.opened_at = 0.0
        self.closed_at = 0.0
        self.closed_why = ""
        self.until = 0.0  # after a release, audio still passes until then (the tail)
        self.finalize_due = False
        self.last_audio_at = 0.0
        self.passed_bytes = 0
        self.dropped_bytes = 0
        self.room_bytes = 0  # passed for the meeting stream only, with the gate closed
        self._mode = None  # the mode last seen, to notice a switch to push to talk mid-sentence
        self.collecting = False  # a press's words are being kept: from the press until they are sent
        self.said: list[str] = []  # its final transcripts, in order
        self.live = ""  # the words being heard now, not final yet
        self.speakers: list = []  # the voice lock's verdict on each final; the weakest answers for the message
        self.own_words = False  # a final repeated the bot's own suggestion: the message answers no permission
        self.finalized = False  # the tail is over and the ears were asked for the last words
        self.final_due = 0.0  # the send goes without them then
        self.final_wait = FINAL_WAIT_SECS  # how long after the finalize that is: the call's ears set it
        self.press_bytes = 0  # the audio the press's message passed, and whether any of it was not silence
        self.press_loud = False
        self.press_trouble = False  # the ears failed during it
        self.first_audio_at = 0.0  # this call's first microphone audio, in any mode
        self.heard_loud = False  # and whether any of it was not silence (a sample other than zero)

    def press(self, now: float, collect: bool = True) -> bool:
        """True when this opened the gate; a second input pressing while it is open is not a new press. collect=False:
        no ears of Pointe's own in the call (a realtime model hears the audio and ends its own turns)."""
        if self.open:
            return False
        self.open, self.opened_at, self.last_audio_at = True, now, now
        self.closed_why, self.until, self.finalize_due = "", 0.0, False
        if collect and not self.collecting:  # pressed again before the last one was sent: the same message goes on
            self.said, self.live, self.speakers, self.own_words = [], "", [], False
            self.press_bytes, self.press_loud, self.press_trouble = 0, False, False
        self.collecting = self.collecting or collect
        self.finalized, self.final_due = False, 0.0
        return True

    def hear(self, text: str, speaker=None, own_words: bool = False) -> None:
        """A final transcript inside the press: kept for the message, never a turn of its own."""
        self.said.append(text)
        self.speakers.append(speaker)
        self.own_words = self.own_words or own_words
        self.live = ""

    def draft(self) -> str:
        return " ".join(p for p in self.said + [self.live] if p)

    def sendable(self) -> bool:
        """Closed, and the ears were asked for the last words: the message may go."""
        return self.collecting and not self.open and self.finalized

    def take(self) -> str:
        """The message, once: everything said in the press, as one turn ("" when nothing was heard)."""
        text = " ".join(self.said).strip()
        self.collecting, self.said, self.live, self.finalized, self.final_due = False, [], "", False, 0.0
        return text

    def ears_trouble(self) -> None:
        """The ears failed or reconnected while a press's words were being kept: what they heard may be lost."""
        if self.collecting:
            self.press_trouble = True

    def settle(self, sent: bool, now: float) -> dict:
        """The press's outcome, once its message went or was found empty: what every screen says after "Sending…"."""
        why = ("sent" if sent else "no_audio" if not self.press_bytes or not self.press_loud
               else "ears_reconnecting" if self.press_trouble else "timeout" if self.closed_why in GATE_ENDED
               else "nothing_heard")
        self.last = {"at": now, "sent": sent, "why": why, "bytes": self.press_bytes}
        return self.last

    def call_ended(self, now: float) -> dict | None:
        """The call ended while a press's words were kept (still held, or its last words not in): they are never a turn
        (a hang-up must not send them), and the screens are told so rather than left on "Sending…"."""
        if not self.collecting:
            return None
        self.collecting, self.said, self.live = False, [], ""
        self.last = {"at": now, "sent": False, "why": "call_ended", "bytes": self.press_bytes}
        return self.last

    def release(self, now: float, why: str = "released") -> bool:
        if not self.open:
            return False
        self.open, self.closed_at, self.closed_why = False, now, why
        self.until, self.finalize_due = now + TAIL_SECS + LINK_SLACK_SECS, True
        return True

    def _follow(self, mode: str, now: float) -> bool:
        """True when a setting change ended a press: a press belongs to the setting it was made in, and the clients
        forget theirs on a change, so it would otherwise stay open with no thumb on it."""
        released = self._mode is not None and mode != self._mode and self.release(now, "the microphone setting changed")
        if self._mode in ("always", "addressed") and mode == "ptt" and not self.open:  # the sentence under way is finished, not cut
            self.closed_at, self.closed_why = now, "switched to push to talk"
            self.until, self.finalize_due = now + TAIL_SECS + LINK_SLACK_SECS, True
        self._mode = mode
        return released

    def passes(self, mode: str, now: float) -> bool:
        self._follow(mode, now)
        return mode != "ptt" or self.open or now < self.until

    def audio(self, nbytes: int, mode: str, now: float, room: bool = False, loud: bool = True) -> bool:
        """One chunk of microphone audio arrived: True if it may go on. With room=True (a meeting is on) it always may,
        but only the meeting stream may take it unless passes() also holds. loud=False: every sample was zero."""
        self.last_audio_at = now
        self.first_audio_at = self.first_audio_at or now
        self.heard_loud = self.heard_loud or loud
        ok = self.passes(mode, now)
        if ok:
            self.passed_bytes += nbytes
            if self.collecting:
                self.press_bytes += nbytes
                self.press_loud = self.press_loud or loud
        elif room:
            self.room_bytes += nbytes
            return True
        else:
            self.dropped_bytes += nbytes
        return ok

    def only_zeros_for(self, now: float) -> float:
        """How long this call's microphone has sent audio with every sample zero, from its first audio (a wrong input,
        volume 0, a dead device); 0 once anything louder came. A microphone turned off after speaking is not this."""
        return 0.0 if self.heard_loud or not self.first_audio_at else now - self.first_audio_at

    def tick(self, mode: str, now: float) -> list[str]:
        """Run often. "closed" when the gate closed by itself (closed_why says why); "finalize" once the tail is over;
        "send" when the last words of a press did not come within final_wait of the finalize."""
        events = ["closed"] if self._follow(mode, now) else []
        if mode == "ptt" and self.open:
            if now - self.opened_at > MAX_OPEN_SECS:
                self.release(now, "held too long")
                events.append("closed")
            elif now - self.last_audio_at > QUIET_LINK_SECS:
                self.release(now, "no audio")
                events.append("closed")
        if self.finalize_due and now >= self.until:
            self.finalize_due = False
            events.append("finalize")
            if self.collecting and not self.open:
                self.finalized, self.final_due = True, now + self.final_wait
        if self.final_due and now >= self.final_due and self.sendable():
            self.final_due = 0.0
            events.append("send")  # the ears never said the last words were in: what was heard goes now
        return events

    def speech_began(self, now: float, mode: str) -> float:
        """When the user's words began, for the consent rules: in push to talk, at the press."""
        if mode == "ptt" and self.opened_at and (self.open or now < self.until):
            return min(self.opened_at, now)
        return now

    def status(self, mode: str, room: bool = False) -> dict:
        """room_heard: a meeting is on, so the room is heard without a press (the conversation is not)."""
        return {"mode": mode, "open": self.open, "opened_at": self.opened_at or None,
                "closed_at": self.closed_at or None, "closed_why": self.closed_why,
                "sent_bytes": self.passed_bytes, "room_heard": mode == "ptt" and room, "room_bytes": self.room_bytes,
                "draft": self.collecting,  # "hearing" is then the press's words so far, not sent yet
                "last": self.last}
