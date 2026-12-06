# Wrist approvals and desktop alerts

A session needs you: your watch taps, it shows what the session wants to run, and you deny or, if you allow it, approve
from the wrist. On the desktop, the same event is a notification that brings the page forward.

This is version 1: iPhone notifications that iOS mirrors to an Apple Watch, and browser notifications on the Mac. There
is no native watchOS app yet. The rules live in `pointe/alerts.py`; `pointe/daemon.py` builds the attention list from them and checks
an Approve that comes from a notification.

## Use it

- **Page:** Settings → Alerts → "Desktop alerts" (per browser; the browser asks for permission when you tick it). An
  item that appears while the tab is hidden becomes one notification. It closes when the item is answered or the tab is
  shown; a click brings the page forward. Approving stays a click on the card.
- **iPhone:** Settings (•••) → Alerts → "Alerts on this iPhone" (off until you turn it on). The app posts a local notification
  when a session needs you and the app is not on screen, and withdraws it when the item is answered. iOS mirrors it to
  a watch on your wrist while the iPhone is locked.
- **Mac app:** Settings (••• at the top, or ⌘,) → Alerts → "Alerts on this Mac". A notification when a session needs
  you and the window is not in front, with Deny on it. The app keeps checking from the menu bar, so alerts arrive with
  the window closed. A click opens the window.
- **"Approve from notifications"** (one setting for every client, off by default; the iPhone app asks for Face ID and the
  Mac app for Touch ID or your password to turn it on) adds Approve to a notification. On the Mac, a locked Mac asks to
  be unlocked first.
- **Voice:** no phrase; these are settings. On a call the voice itself reads a request out, and tells you when a
  session waits at a prompt in its terminal (below).

What raises an alert: a permission request, a Claude Code session stopped for 15 seconds at a prompt of its own in its
terminal (a permission prompt, a question, a sandbox request: the ones the voice does not hold, for example with no call
up), a session that ended its turn waiting on you, a raised hand in a
[meeting](meeting-mode.md), a [conflict](conflict-alarm.md), a scheduled [briefing](briefings.md) that is ready, and
an [agent](../agents.md) that replied while no call was up (only with agents on: Settings, Labs, Agents).

## Rules

- **What a notification shows** is the read-out form of a request (the read-out allowlist), never its full text or the
  model's description. That text may hold a secret. A request that cannot be read out shows only
  `"<Tool>: open Pointe to see the exact request"`. A credential-like value is never shown or said.
- **Approve from a notification** is offered only when the setting is on and the request is one Pointe can read out:
  exactly what a spoken yes could approve. It needs an unlocked iPhone, or a watch on the wrist, instead of Face ID. The
  daemon accepts it (`via: "notification"`) only for that request's id. Anything else needs the app (Face ID) or the page.
- **Deny** is always offered for a permission, and is the first action.
- **A prompt in a session's terminal** has no actions and fixed words ("A permission prompt in its terminal. Answer it
  there."): Pointe does not hold that prompt, so nothing here could answer it. One you answer at the keyboard within 15
  seconds never alerts, and a dialog you may have opened yourself never does. On a call, in orchestrator mode, the voice
  says it once the room is quiet, like any session stuck on you.
- **Quiet while you are at the Mac.** The phone, and the page opened on another device, post nothing while this Mac had
  keyboard, mouse or trackpad input in the last 60 seconds (IOKit's HIDIdleTime, read with `ioreg` at most every 5
  seconds while a client asks). The item is held, not dropped: it is posted on the first check after you leave the Mac.
  An approval within 60 seconds of going back to its terminal is never held. A minute covers reading between
  keystrokes and lets the next alert through soon after you walk away; a missed approval costs more than one extra buzz.
  The page on this Mac is never held: its desktop alerts are for the person at the Mac. An idle time that could not be
  read, or is over 15 seconds old, counts as away.
- **An agent's reply** (only with agents on) with no call up is one notification, "hermes replied", and only the agent's name: its words may
  hold anything, so they stay in the app and the page, as a conflict's claims do. More replies from that agent add no
  notification until you hear the first on a call or read it. A tap (a click on the page) opens its replies; reading
  them counts as hearing them, so the next call does not read them again. Only the machine the agent is connected to
  alerts, and only its owner: an agent is private (people you invite never see it), and the replies route answers this
  Mac's page and the owner's phone alone.
- A stale request answers "Already answered"; a refused Approve answers "Approve it in the app"; anything else answers
  "Mac not reachable", and the notification is posted again on the next check.

## ntfy, Telegram and webhooks

Settings → Alerts, under the alerts above: a message on your phone when something needs you and you are away from your
Mac, with the Pointe app closed. No server of Ballerine's is involved: the daemon posts straight to the service you
choose. The code is `pointe/sinks.py`; the tests are `tests/test_sinks.py`.

- **ntfy** (first choice): tick it and Pointe makes a long random topic on `https://ntfy.sh`, or on your own ntfy
  server. In the ntfy app (iPhone or Android), subscribe to the server and topic the card shows. A server that needs a
  login takes an access token.
- **Telegram:** make a bot with BotFather, start a chat with it, and paste its token and the chat id.
- **Webhook:** any https URL, posted JSON `{source: "pointe", item, kind, title, body, link, at, text}` (`text` is what
  Slack and Mattermost show). With a signing secret, `X-Pointe-Signature: sha256=<HMAC-SHA-256 of the body, hex>`.
- **Send a test** on the card, or `pointe notify test`, sends one message through each sink that is on, at once.

The rules:

- **One message per thing that needs you**: when it opens (the attention store's `opened` event,
  [attention-items.md](../design/attention-items.md)). Seen again, answered, or after a restart: no new message. The item
  ids already handled are kept in `sinks.json` in the state folder, with the last sequence number seen.
- **Fixed words by default**: "billing needs approval", "Bash: open Pointe to see the exact request", "billing needs
  you". **Add what Pointe would read out** puts the read-out form in place of the second line, never anything
  credential-like or hidden (the rule above): such a request sends only the fixed words.
- **Quiet while you are at the Mac**: nothing while this Mac had input in the last 60 seconds. The item is held, and
  posted once you have left if it still waits. Unlike the phone app, an approval about to go back to its terminal is
  held too: you are at the Mac, where its terminal is. A night shift's blocker waits for the morning, as on the phone.
- **No way back.** A message is never an answer path: a tap opens Pointe (`pointe://open` opens the iPhone app; set A
  tap opens to an https address of your page, or leave it empty). Pointe reads nothing back from a sink: no Telegram
  updates, no ntfy subscription, not even the body of the reply to its post. A deny from Telegram does not exist either.
- **Secrets in the Keychain**: the ntfy token, the bot token, the webhook URL (a Slack or Discord webhook URL is itself
  the credential) and the signing secret. `prefs.json` holds only the switches, the ntfy server and topic, the chat id
  and the link. `pointe uninstall` removes the Keychain items.
- **A failed post** is tried again after 2, 5, 15, 45 and 120 seconds (a network error, a 408, 429 or 5xx), in its own
  task: the daemon never waits for a sink. A refusal (another 4xx) is not tried again; the log names the sink and the
  status, never the URL or the token.
- **Egress:** `ntfy.sh` or your ntfy server, `api.telegram.org`, or your webhook's host, each only while its sink is on
  (`docs/security/egress-allowlist.txt`). Every sink is off by default.

## Limits

- **No push server.** Without a sink, the phone learns about a request from its own status checks. This works while the app is alive:
  open, or in the background with a call up. With the call down and the app in the background, iOS checks only when it
  grants a Background App Refresh: rarely, never in Low Power Mode, never after you swipe the app away.
- Checked by hand on a real iPhone and watch (the simulator has no watch); the steps are in [The iPhone app](../iphone-app.md#alerts-and-the-apple-watch).
- Not built: per-event switches, sound and lock-screen preview settings (iOS's own settings cover them), Touch ID on the
  page, and the Time Sensitive entitlement.

## API

- Status `attention: [{id, kind: permission|terminal|question|hand|conflict|briefing|agent_reply, session?, request_id?, title, body,
  text, approvable, quiet, at}]`. `quiet`: the user is at this Mac and the client asking is not on it, so it posts
  nothing for the item yet. Status `mac_idle_secs`: seconds since the Mac's last input, or null when unknown. A `terminal` item is a prompt in the session's own terminal, id `terminal:<session>:<since>`. `title` and `body` are what a notification may show. `approvable`: a notification may offer
  Approve. A `question` is a session that ended its turn waiting on you, id `question:<session>:<since>`.
- `POST /voice/approve` takes `via: "notification"`: an Allow is refused (403) unless the setting is on and the request
  is `approvable`; a stale `request_id` is 409. Deny needs neither.
An `agent_reply` is an agent's unheard reply with no call up, id `agent_reply:<session>:<how far its record was
  heard>`: every later reply shares it until the user hears or reads them.
- `POST /voice/agents/{name}/replies` (owner only): `{agent, replies: [{text, at}]}`, the replies not heard yet, or the
  last one when none waits. They count as heard once read.
- `POST /voice/attention {id}` dismisses one item for this call.
- Pref `alerts.watch_approve` (default false) in `GET/POST /voice/prefs`.
- `GET /voice/sinks` (owner only): `{ntfy: {on, server, topic, subscribe, token}, telegram: {on, chat, token}, webhook:
  {on, host, secret}, readout, link, hosts}`. `token` and `secret` say whether one is saved (null while that sink is
  off: its Keychain item is not read); `hosts`: what the sinks contact now.
- `POST /voice/sinks` (owner only) takes the same shape, plus `ntfy.new_topic`, `telegram.token`, `webhook.url` and
  `webhook.secret`; an empty secret removes it. Checked whole before anything is saved: 400 or 409 with the reason.
- `POST /voice/sinks/test` (owner only): `{results: {<sink>: "sent" | "refused (<status>)" | "not reached"}}`, 409 when
  no sink is on.
- Prefs `sinks.ntfy`, `sinks.ntfy_server`, `sinks.ntfy_topic`, `sinks.telegram`, `sinks.telegram_chat`, `sinks.webhook`,
  `sinks.readout`, `sinks.link`.
