# Connect your phone

You can join the call from your phone in two ways: the iPhone app, or Pointe's page in the phone's browser. Both reach
Pointe on your computer (a Mac, or [Linux](linux.md)) through a second listener, on port 7443, that uses HTTPS. Your
phone needs a private way to reach that port.

## Which should I pick?

- **[Wi-Fi](phone/wifi.md):** the phone and the computer are on the same network. Nothing to set up.
- **[Tailscale](phone/tailscale.md):** the easiest for personal use. Works anywhere both have internet.
- **[Twingate](phone/twingate.md):** if your company already uses it.

Ballerine hosts no relay or server, so away from home you need Tailscale (or your own VPN). You can run
[your own relay](relay.md), which is experimental: not yet tested on real networks. The page asks "Where will you use your
phone?" before it shows the code, and gives the steps for your answer. **At home, on this Wi-Fi** pairs over the Wi-Fi
only. **Anywhere** pairs over the Wi-Fi and adds your computer's Tailscale route beside it (the computer signed in to
Tailscale), so the phone tries the Wi-Fi first and Tailscale when the Wi-Fi does not answer (app 0.11 or newer). The app trusts the
computer's pinned certificate on every route. App builds 0.12.6 and earlier also check that the certificate names the address
they dial: a Wi-Fi or Tailscale certificate Pointe makes names the computer's Wi-Fi and Tailscale addresses, so they use the
Tailscale route too; with an older certificate they may need a new pairing to use it away from home, and the page says
so. The phone also needs your computer awake: a Mac with its lid closed sleeps
([Lid closed, and a Mac at home](lid-and-home.md)).

Each guide is a few numbered steps for a Mac and for Linux, and ends with a check you run on the phone.

The iPhone app is on the [App Store](https://apps.apple.com/app/id6838678047) (next versions early on [TestFlight](https://testflight.apple.com/join/gkRJccpc)). You can also build it from source
([The iPhone app](iphone-app.md#getting-the-app)), or use the page in the phone's browser, which needs nothing on the
phone.

## All the routes

| Route | Works when | You install | iPhone app | Phone browser | Guide |
|---|---|---|---|---|---|
| **Wi-Fi** | The phone and your computer are on the same Wi-Fi, or the computer is on the iPhone's hotspot. Only while both stay on it. | Nothing | Yes | Yes, after a certificate warning | [Wi-Fi](phone/wifi.md) |
| **Tailscale** | Anywhere both have internet | Tailscale on the computer and the phone, one account | Yes | Yes, after a certificate warning | [Tailscale](phone/tailscale.md) |
| **Twingate** | Anywhere the phone's Twingate client is on | A Twingate network, a connector in Docker on the computer (Colima on a Mac), the Twingate client on the phone | Yes | Yes, after a certificate warning, or with [a certificate the phone trusts](#a-certificate-the-phone-trusts) | [Twingate](phone/twingate.md) |
| **Cloudflare Tunnel with Access** | Anywhere, through a public name that only you can open | A Cloudflare account with a domain, `cloudflared` on the Mac | No | Yes | [Cloudflare](phone/cloudflare.md) |

- **Start with Tailscale** if you have no preference. It works away from home, needs no server, and is what the page
  recommends when it finds it (`pair.routes` in `pointe/pair.py` orders the route in use, then Tailscale, then a name you set
  up, then the Wi-Fi).
- **Wi-Fi** is the quickest to try, at home or with the Mac on the iPhone's hotspot. When either device leaves that
  network, or the Mac's address changes, pair again.
- **Twingate** suits a team that already runs it. It is the route the iPhone app was tested on with a real iPhone.
- **Cloudflare Tunnel** is for the phone's browser only. The iPhone app trusts only the Mac's own certificate, and a
  Cloudflare tunnel shows Cloudflare's certificate instead (see [why](phone/cloudflare.md#why-not-the-iphone-app)).

Each route keeps the same rule: the phone listener answers only HTTPS requests for the name you paired, and only from a
paired phone. The threat model for this path is in [SECURITY.md](../SECURITY.md#phone-access-experimental-off-by-default).

### Several routes to one machine

`pointe pair <route> --add` adds a route beside the ones there are, with the same certificate, so no phone or machine
pairs again: for example Wi-Fi at home and Twingate away. A paired phone or Mac app learns the new route from the
machine itself and tries its routes in order when the one in use does not connect. Two more kinds of route:

- `pointe pair host <name> --public`: a name on the internet whose port 7443 reaches Pointe directly. The pinned
  certificate and the one-time pairing code are what guard it. A front door that ends TLS itself (a Cloudflare Tunnel, an
  HTTPS proxy) shows its own certificate, so the app refuses it: that route is for the phone's browser only.
- `pointe pair ssh <user@host>`: the Mac app runs your own `ssh` (your `~/.ssh/config` and agent) to that target and
  forwards a local port to the machine's `127.0.0.1:7443`. Nothing else has to be open but SSH. The iPhone app has no
  SSH route.

## Pairing

Pairing tells the phone where the Mac is and which certificate to trust, and gives the phone its own key. Choose the
route first (the guides above), then pair in one of these places.

### From the page

On the Mac, open Pointe's page: **Settings → Phone → Connect your phone**. The page lists the ways your phone can reach
this Mac (Tailscale, a name you set up such as a Twingate alias, the same Wi-Fi), marks one **Recommended**, and has a
field, "Or a name you set up (Twingate, a VPN)", with **Check**. Choose a route, then **Show the code**.

On the iPhone, scan the code in the Pointe app's pairing screen, and confirm the Mac it names (its address and the
start of its certificate's fingerprint). "Can't scan? Copy the link" copies the same `pointe://pair` link, which you can
paste in the app ("or paste the pointe:// link"). A `pointe://` link opened from the Camera, another app or a web page
pairs nothing: it only opens Pointe and says to scan the code inside the app, because any app can open such a link.
Replacing the Mac a phone is paired with asks for Face ID, and the old pairing stays until the new Mac answers. The page
turns to "Connected: &lt;phone&gt;" when the app has paired.

The code works once, for 5 minutes, and holds no lasting secret: the app checks the Mac's certificate first, then
trades the code for its own key (`pointe/phone_pairing.py`). Choosing a route that the current certificate does not cover
makes a new certificate, and the page says so first: every phone and machine paired before must pair again.

### From the Mac app

In the Mac app: **Call → Pair a Phone…**. It opens the same Phone sheet as the page, with the same routes, code and
buttons.

### From the terminal

`pointe pair` sets up the route and prints a QR code for the app. It also opens the code as a picture, because a chat
window cannot show the terminal's. Run by an agent (its output is not a terminal), `pair show` and `pair link` print no
secret: the codes open only as pictures on the Mac, so the phone key and the pairing secret stay out of the transcript.

| Command | Does |
|---|---|
| `pointe pair tailscale` | Listens on this Mac's Tailscale address, under its Tailscale name |
| `pointe pair wifi` | Listens on this Mac's address on the current Wi-Fi |
| `pointe pair host <name>` | Listens on `127.0.0.1` for a name you route yourself (Twingate, Cloudflare Tunnel). `--listen <address>` adds another address of this computer (repeat it, or a comma list), such as `docker` for Docker's bridge |
| `pointe pair show` | Shows the QR code again |
| `pointe pair link` | Prints the address that pairs a phone's browser |
| `pointe pair rotate` | Makes a new certificate (see below) |
| `pointe pair off` | Stops the phone listener |

The terminal's QR code carries the phone key itself, not a one-time code: show it only to your own phone, and scan it
inside the app, not with the Camera. After `pointe pair tailscale`, `wifi` or `host`, a running Pointe starts the
listener within a few seconds (otherwise at its next start).

### Rotate and unpair

- **Unpair one phone:** Settings → Phone on the page or in the Mac app, **Unpair** beside the phone, then click it again
  to confirm. That phone's call ends, its key stops working, and it needs a new code to come back.
- **Unpair this phone**, in the iPhone app's menu, works on the phone only: it asks first, then for Face ID or the
  passcode, ends the call and deletes the phone's own key. The Mac is not told: the Mac still takes its key until you
  unpair it there.
- **A lost phone:** unpair it on the Mac, as above. If someone may have its key, `pointe pair rotate` (below) signs
  everything out.
- **Unpair all:** signs out every phone, including a phone browser paired with `pointe pair link`. That link stops
  working; `pointe pair link` prints the new one.
- **A new certificate:** `pointe pair rotate`. It signs out every phone, phone browser, paired machine and invited person at once (a
  running Pointe ends their calls and links within seconds), and makes a new pairing secret. Each must pair again, and
  a browser that trusted the old certificate must trust the new one. The command prints the steps for each paired
  machine. Use it when a phone is lost or a pairing code or link was seen by someone else.
  [Agent fleets](fleets.md) stay signed in, and the command says so in one line with `pointe fleet rotate <fleet>` for
  each: that signs the fleet out, and writes the new manifest a connector needs to reach this Mac directly, since its
  line checks the old certificate.
- **Stop the listener:** `pointe pair off` signs out every phone, browser and machine the same way, and removes the
  certificate and the pairing secret. A Twingate connector started with `voice-connector` keeps running; stop it in
  Docker. Agent fleets stay signed in here too; the command prints `pointe fleet remove <fleet>` for each, to sign it
  out (`pointe fleet rotate` needs an address paired again).
- **Deleting the app does not unpair it:** the pairing stays in the iPhone's Keychain and the Mac still takes its key.
  Unpair it on the Mac.

## In the phone's browser

The page works in the phone's browser like on the Mac, with nothing installed on the phone.

1. Set up a route (the guides above). In Claude Code, `/pointe:setup phone` walks you through it.
2. Run `pointe pair link` in your own terminal. It prints an address that holds a secret: send it only to your own
   phone (AirDrop or Notes), and open it once in the phone's browser. The browser keeps a pairing cookie, and the
   address it lands on can be added to the Home Screen.

The listener's certificate is made on your Mac, so the phone's browser warns about it on the first visit, except
through Cloudflare, which shows its own certificate. To make the phone trust this one name instead, see
[A certificate the phone trusts](#a-certificate-the-phone-trusts). Not measured: how each phone browser treats the
certificate on a first visit.

### A certificate the phone trusts

For a name routed to this Mac's loopback, such as a Twingate alias. Call audio is one WebSocket on the same HTTPS port,
so no UDP route is needed.

1. Set up the route ([Twingate](phone/twingate.md)), with an alias such as `phone.example.internal`.
2. Run `voice-remote setup phone.example.internal` from Pointe's `bin` folder (in a clone, `bin/voice-remote`). It makes a
   certificate authority that can vouch only for that one name, signs the listener's certificate with it, and destroys
   the authority's key.
3. AirDrop `~/.claude-voice/tls/pointe-ca.crt` to the phone, install it, and turn it on in Settings, General, About,
   Certificate Trust Settings.
4. Restart Pointe (`pointe restart`), then open the address from `pointe pair link` on the phone once.

The certificate is new, so a paired iPhone app must pair again, as after `pointe pair rotate`.

Remote requests need HTTPS, the configured name and the pairing cookie; anything else gets 403.

## Getting the app

Get the iPhone app on the [App Store](https://apps.apple.com/app/id6838678047), or build it from source with one command,
`pointe apps ios`. The App Store build can be older than the Mac's version. If the app says Update the Pointe app, use
the [TestFlight](https://testflight.apple.com/join/gkRJccpc) build. The steps, the free Apple Account and what to do when a build fails:
[The iPhone app](iphone-app.md#getting-the-app).

## Alerts with the app closed: ntfy

The iPhone app's own alerts come while the app is alive. For a message on the phone with the app closed, or with only
the phone's browser, turn on **ntfy** on the computer: Settings → Alerts on the page or in the Mac app. Pointe makes a
long random topic on ntfy.sh (or uses your own ntfy server); subscribe to it in the free ntfy app, and run
`pointe notify test` to check. Anyone who knows an ntfy.sh topic can read it, and the messages name your sessions:
for a private one use your own server, Telegram or a webhook ([ntfy, Telegram and webhooks](features/alerts.md#ntfy-telegram-and-webhooks)).

## On a weak network

The call is one WebSocket over TCP, so a weak cellular or VPN path shows up as delay, stalls and cut connections, not
as lost words. The phone, the page and the Mac app handle that:

- **A dropped connection does not end the call.** The Mac holds the call for 30 seconds after its connection drops
  without a hang-up, and the app dials again at once (then backing off to 8 seconds, with jitter). The new connection
  carries a token for the call, and the Mac puts it back on the same call: the conversation, the voice and the press go
  on, and Pointe does not greet you again. While it does, the state line says "Reconnecting…". A Wi-Fi to cellular
  switch is noticed at once on the iPhone; a connection that goes silent, after 6 seconds. A connection that does not
  open within 10 seconds is tried again. After 2 minutes with no answer from the Mac the iPhone ends the call and turns
  its microphone off, and says to tap Connect.
- **The audio is a quarter of the size.** The apps send and receive IMA ADPCM (96 kbit/s down, 64 up, against 384 and
  256 for raw PCM). The page in a browser keeps PCM.
- **Nothing falls minutes behind.** Each side measures what is still on the way: the Mac drops new bot audio while the
  phone is far behind and has nothing left to play, and the phone drops new microphone audio once more than 1.5 seconds
  of it are on the way. You may hear a gap; you do not hear a reply minutes late.
- **The voice plays smoothly.** Since 0.10.1 the Mac sends the first half second of each reply at once and the rest at
  the speed it plays, so the phone, the Mac app and the page each hold half a second of it while it plays: a late or
  resent packet on a VPN path no longer breaks the voice between words. A client waits for 300 ms of a reply before
  playing it (the apps up to 600 ms after a gap on that path, down to 200 ms once it is calm), and the apps play it off
  the main thread, so a busy screen never stutters it. Before 0.10.1 the voice left the Mac at the speed it plays, the
  apps held 100 ms and the page nothing, and on a relayed VPN path it broke several times a minute.
- **A typed line shows at once**, marked Sending, then Sent. The page and the apps send it with an id of its own, and
  again with the same id if the Mac did not answer, after 0.5, 1, 2 and 4 seconds: the Mac takes it once, and a copy
  that arrives while the first is still being taken gets that copy's answer, never an early Sent. The answer names the
  line's own turn and its id. A line still not taken stays in the apps with Retry and the reason beside Not sent; the
  page puts it back in its box with the reason, and sent again unchanged it keeps its id. A client that sends no id (a
  page from before 0.13) has each copy taken, as before.
- **The status the app polls is gzipped** off the Mac: it was about as large as the voice itself.

The wire format is `pointe/phone.py`'s protocol 5; the rules are `pointe/calllink.py` on the Mac and `LinkPolicy.swift`,
`CallWire.swift` in the app. Measured with `tests/net_bench.py` and `apps/ios/e2e/bad_network.py` (a shaped network on this
Mac, a stand-in voice, the app in the Simulator with a synthetic microphone), two pre-release builds, before (2026-11-23) and after (2026-11-24) the call link:

| Path (one way) | What | Before | After |
|---|---|---|---|
| 150 ms, 1% loss, a Wi-Fi to cellular switch | the call | dropped, a new call; a line typed meanwhile lost | the same call, back in 1.0 s on a new connection |
| 150 ms, 1% loss, a 7 s outage | the call | held by TCP, a line typed during it shows after 8.3 s | the same call; every line shows within 12 ms |
| 600 ms ± 200, 3% loss, 400/200 kbit/s | a typed line on screen | 3.2 to 6.2 s | 3 to 10 ms |
| | the voice's gaps in 50 s | 16 gaps, 7.3 s silent | 3 gaps, 0.15 s |
| | your words reaching the Mac (stand-in phone) | 11.3 s behind | 1.1 s |
| 200 ms, 1% loss, 160/120 kbit/s | the voice's gaps in 50 s | 343 gaps, 22.5 s silent, the call dropped once | 3 gaps, 0.8 s |
| | a reply finishing, against a clean path (stand-in phone) | 5.0 to 6.4 s late | 0.8 s |
| | your words reaching the Mac (stand-in phone) | 24.5 s behind | 0.2 s |
| 400 ms, 2% loss, 80/60 kbit/s | the reply heard (stand-in phone) | 8 of 20 s, 10 s late | 19.1 of 20 s, 2.7 to 3.7 s late |
| clean | everything | the same | the same |

The voice's gaps on a relayed VPN path, 0.10.0 against 0.10.1: `tests/net_bench.py relay` (the daemon's own transport
through `tests/netshaper.py`'s `relay` profile: 70 ms one way, up to 80 ms of jitter, one segment in 200 lost; 50 s of
speech), then `tests/test_playout_gaps.py` (the same path on a fake clock, about 27 minutes of speech):

| Per minute of speech | 0.10.0 | 0.10.1 |
|---|---|---|
| the page: gaps, and silence inside replies | 13.2 / 16.8 gaps, 1458 / 1223 ms | 0 / 0 gaps, 0 / 0 ms |
| the apps: gaps, and silence inside replies | 3.6 / 1.7 gaps, 443 / 247 ms | 0 / 0.25 gaps, 0 / 14 ms |
| first sound after the reply begins: page, apps | 126 / 123 ms, 364 / 399 ms | 269 / 217 ms, 252 / 189 ms |

A row marked "stand-in phone" is `tests/net_bench.py`, the others the app in the Simulator. The app's main thread was
never late by more than 130 ms in any run of 1.26 (70 ms with nothing else running on the Mac). Not measured: a real
cellular network; the numbers above are a shaped path on one Mac.

## The Mac stays awake during a call

While a call from the phone (or from the page on another device) is up and the Mac is on AC power, the daemon runs
`caffeinate -i -w <its pid>`, so the Mac does not idle-sleep and drop the call. It stops when the call ends or the Mac
goes to battery (checked every 5 seconds), and never runs on battery or when the power source cannot be read. Only idle
sleep is held off: the display may still sleep, and closing a laptop's lid still sleeps it. `/voice/status` says which,
in `keep_awake: {on, why}`.

## Troubleshooting

Start with the route's own guide, which has the checks for that network. These hold for every route.

Every surface names the link's state in the same words: **Connected**, **Mac asleep**, **Wrong network**, **Needs
pairing**, **Pointe stopped** or **Needs an update** (the app's problem card and its machines list, the page's check of
a route, and `pointe doctor` under "Phone"). With a Linux hub, the app says "computer" where this section says "Mac"
(**Computer asleep**, "Can't find your computer") and starts Pointe with `pointe open`; the page says it in its own
lines ("Computer not reachable"). When the app can't reach the Mac, it says why, from what the phone saw, with the address and route it tried
("Tried pointe.example.internal:7443 · a name you route yourself"). The message stays until you press Try again,
Pair again or How to fix; How to fix opens the route's guide. On the Mac, the page and the Mac app check the chosen
route before they show the code, and `pointe doctor` checks the route paired now, under "Phone".

| What the app says | Why | Fix |
|---|---|---|
| "Can't find your Mac": "This phone can't look up &lt;name&gt;." | The name does not resolve on the phone. With Twingate, its client is off, or the connector on the Mac is down | Is your VPN app on, on both devices? Is the connector on the Mac running? With Docker or Colima it stops after a restart: run `colima start` |
| "Your Mac did not answer": "Nothing answered at &lt;name&gt;:7443." | The Mac sleeps (a closed lid sleeps it), or no path to the Mac's port 7443 | Wake the Mac. If it is awake, the route's own check: Tailscale connected on both; the connector running; the same Wi-Fi |
| "Pointe is not answering": "&lt;name&gt; answered, but nothing listens on port 7443." | Pointe is not running on the Mac, or its phone listener is off | Start Pointe: `/pointe:voice` in a Claude Code session, then Try again |
| "Not on your Mac's Wi-Fi" | A Wi-Fi route, and the phone is on another network | Both must be on the same Wi-Fi. Away from that Wi-Fi, use Tailscale on both (`pointe pair tailscale --add` on the Mac) |
| "Tailscale is off on this phone" | A Tailscale route, and the phone has no Tailscale address now | Open the Tailscale app on the phone and connect, then Try again |
| "This phone is offline" | No network on the phone | Turn off Airplane Mode or join a network |
| "Your Mac's certificate changed" | `pointe pair rotate`, or another route was chosen | Pair again: Settings → Phone → Connect your phone |
| "Not paired" (state **Needs pairing**): "This phone is no longer paired with your Mac." | The phone was unpaired | Pair again: Settings → Phone → Connect your phone |
| "Pointe on your Mac is too old" or "This app is too old" | Pointe on the Mac and the app speak different versions of the call | Update Pointe on the Mac (`pointe update`; the plugin updates through Claude Code), or the app from the App Store or TestFlight |
| "The code was used": "This code has expired or was already used." | The page's code lasts 5 minutes and works once | Press Connect your phone again and scan the new code |
| "Too many tries" | Too many wrong codes from this address | Wait a minute, then scan |
| "That code is not a Pointe pairing code." | The camera read another QR code | Scan the code on Pointe's Phone screen |
| "That is an invite to someone's machine." | The pairing camera read a machine invite | Pair your own Mac first, then add the invite in Settings, Machines, Add a machine |
| The app worked yesterday on Wi-Fi, and not today | The Mac's Wi-Fi address changed, or one device left that network | Join the same network, then pair again with the Wi-Fi route |
| On Wi-Fi only, the app cannot reach the Mac ("Pointe can't use your local network") | The app's Local Network access is off (iOS asks once, the first time) | iPhone: Settings, Privacy & Security, Local Network, turn Pointe on |
| The phone's browser shows "This browser is no longer paired with the Mac. On the Mac, run: pointe pair link…" | The browser has no pairing cookie, or Unpair all replaced the pairing secret | Run `pointe pair link` and open the new address once |
| The page on the phone says **Needs pairing**: "This phone is no longer paired with this Mac. On the Mac, run pointe pair link and open the new address here." | Unpair all signed this browser out | The same: `pointe pair link`, then open the new address |
| The page on the phone says "Mac not reachable": "Can't reach your Mac at &lt;address&gt;." | The Mac sleeps, or the phone is on another network: a browser cannot tell which | Wake the Mac; away from its Wi-Fi, Tailscale must be on |
| The phone's browser shows "forbidden" | The address's name is not the one paired, or the request was not HTTPS | Open the exact address `pointe pair link` prints |
| The page says "Your phone cannot reach this Mac yet: Settings → Phone → Connect your phone." | No phone listener is set up | Set up a route, then pair |
| The page lists no route and says what to install | Neither Tailscale nor a Wi-Fi address was found, and no name was set | Install Tailscale on both, or join a Wi-Fi, or type a name you set up and press Check |
| The call drops when the Mac sleeps | On battery, or the lid closed | Use AC power and keep the lid open ([above](#the-mac-stays-awake-during-a-call), [Lid closed](lid-and-home.md)) |

On a Linux hub, once it has heard from the hub, the page's connection lines (the title and the reason under it) say
computer where they say Mac ("Computer not reachable", "Pointe on this computer is not running"), and `pointe open`
where they name the Pointe app.

