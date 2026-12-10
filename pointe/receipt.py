"""The morning receipt: yesterday's focus and what happened to it, open loops, what
finished, failed and is stuck, and what the night shift decided. Built in code from the continuity block (since.py).

Focus and Goals come from the memory core (`from_memory`), and only while memory may be used: not while it is off,
paused (for good or for this call) or changed outside Pointe. The card and "Hear it" are the user's own screen and
device, so they may hold memory lines and session names. The spoken briefing's lead goes to the brain and into the
notes, and memory reaches a model only behind the vendor rules, so the lead holds no memory line. The share
form and the sink form leave the machine or the user's screen, so they carry counts only: never a memory line, a
session name or a folder name (RV S8). Two nudges, here only: a goal's date has come; yesterday's focus has ended.
"""

from datetime import datetime

import names
import since

HEAR_CAP = 600
MORE = "More is on the screen."


def from_memory(store, since_at: float, now: float) -> dict:
    """The receipt's part of memory (memory.Memory, the daemon's store): the Focus lines that ended since `since_at`,
    the Focus lines that still run, and the Goals with the start of the day their words name ("by Thursday"), or None.
    Nothing while memory is off, paused, paused for this call, or changed outside Pointe."""
    empty = {"focus": [], "ended": [], "goals": []}
    if store is None or not store.enabled() or store.paused or store.call_paused or store.outside is not None:
        return empty
    lines = store.loaded_lines(now)  # moves a Focus line that ended into the history first
    if store.outside is not None:
        return empty
    ended: list[str] = []
    for e in store.history():
        at, text = e.get("at"), e.get("text")
        if (e.get("op") == "expired" and e.get("section") == "focus" and isinstance(at, (int, float))
                and since_at <= at <= now and isinstance(text, str) and text not in ended):
            ended.append(text)
    goals = []
    for line in lines:
        if line.section == "goals":
            day = since.due_date(line.text, line.at)
            goals.append({"text": line.text, "by": datetime(day.year, day.month, day.day).timestamp() if day else None})
    return {"focus": [line.text for line in lines if line.section == "focus"], "ended": ended, "goals": goals}


def card(block: dict, focus=(), ended=(), goals=(), now: float = 0.0) -> dict:
    """`ended`: yesterday's Focus lines that ended; `focus`: the ones that still run; `goals`: {text, by}, `by` the start
    of the day their words name, or None (from_memory). A goal's date is a nudge once: in the receipt after it came."""
    ended = [str(f) for f in ended]
    focus = [*ended, *(str(f) for f in focus if str(f) not in ended)]
    nudges = [f"The date of your goal has come: {g['text']}" for g in goals
              if isinstance(g, dict) and isinstance(g.get("by"), (int, float)) and block["since_at"] < g["by"] <= now]
    nudges += [f"Yesterday's focus has ended: {f}" for f in ended]
    return {"since_label": block["since_label"], "focus": focus, "loops": block["loops"], "finished": block["finished"],
            "failed": block["failed"], "stuck": block["stuck"], "sent": block["sent"], "approved": block["approved"],
            "watching": block["watching"], "armed": block["armed"], "night": block["night"], "nudges": nudges}


def hear(c: dict) -> str:
    """What "Hear it" plays, on the user's own device, at most HEAR_CAP characters. A loop only the notes claim is
    never read out: the screen shows it under the notes' name."""
    out = []
    if c["focus"]:
        out.append(f"Yesterday's focus: {'; '.join(c['focus'])}.")
    out += [s["why"] for s in c["stuck"]]
    out += [names.sentence(f"{name} stopped with an error.") for name in c["failed"]]
    if c["finished"]:
        out.append(f"Finished: {', '.join(c['finished'])}.")
    out += [f"Open loop: {loop['label']}." for loop in c["loops"] if loop["said"]]
    if notes := sum(not loop["said"] for loop in c["loops"]):
        out.append(f"{notes} more open loop{'' if notes == 1 else 's'} from session notes {'is' if notes == 1 else 'are'} "
                   "on the screen.")
    if night := c["night"]:
        out.append(f"The night shift decided {night.get('decided') or 0} and left {night.get('blocked') or 0} blocked.")
    out += [f"{n}." for n in c["nudges"]]
    text = ""
    for s in out:
        if len(text) + len(s) + 1 > HEAR_CAP - len(MORE) - 1:
            return f"{text} {MORE}".strip()
        text = f"{text} {s}".strip()
    return text or "Nothing happened since " + c["since_label"] + "."


def lead(c: dict) -> str:
    """What the spoken morning briefing says first, before its per-session parts: the user's own open loops whose date
    came, and what is stuck. "" when there is none of it. No memory line: the briefing goes to the brain and the notes."""
    out = [f"{loop['label']} about {loop['session']}." for loop in c["loops"] if loop["said"] and loop["due"]]
    out += [s["why"] for s in c["stuck"]]
    return " ".join(out)


def share(c: dict) -> dict:
    """Counts only."""
    return {"sent": len(c["sent"]), "approved": sum(a["allow"] for a in c["approved"]),
            "denied": sum(a["deny"] for a in c["approved"]), "finished": len(c["finished"]), "failed": len(c["failed"]),
            "stuck": len(c["stuck"]), "open_loops": len(c["loops"]), "watching": len(c["armed"]), "armed": len(c["armed"]),
            "night_decided": (c["night"] or {}).get("decided") or 0}


def sink(c: dict) -> str:
    """The words a sink posts (ntfy, Telegram, a webhook): counts only."""
    n = share(c)
    if not (n["finished"] or n["failed"] or n["stuck"]):
        return "Pointe receipt: nothing finished, failed or stuck."
    loops = f", {n['open_loops']} open loop{'' if n['open_loops'] == 1 else 's'}" if n["open_loops"] else ""
    return (f"Pointe receipt: {n['finished']} finished, {n['failed']} failed, {n['stuck']} stuck{loops}. "
            "Open Pointe to see them.")
