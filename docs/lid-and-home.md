# Lid closed, and a Mac at home

Pointe runs on your computer. Your phone, the page on another device and your other machines all reach that computer
directly, or through a [relay you run yourself](relay.md), which only passes bytes on: nothing answers for it while it
sleeps. This page says what sleep does to the call,
what Pointe does about it, and how to keep a voice up while your laptop is closed.

## What the phone says

Every surface (the iPhone app, the page, the Mac app and `pointe doctor`) names the link's state in the same words:

| State | What it means | What to do |
|---|---|---|
| **Connected** | The phone reaches Pointe | Nothing |
| **Mac asleep** | The connection timed out on a route that works from where the phone is: most often the Mac sleeps | Wake it (open the lid, or press a key). If it is awake, check the route ([Connect your phone](phone.md#troubleshooting)) |
| **Wrong network** | The phone is not on the network the route needs: another Wi-Fi, cellular, or Tailscale off on the phone | Join the Mac's Wi-Fi, or turn Tailscale on in the phone ([Tailscale](phone/tailscale.md)) |
| **Needs pairing** | The Mac's certificate changed or does not name the route, the code expired, or the phone was unpaired | Settings → Phone → Connect your phone, and scan the new code (app 0.12.6 and earlier, with a certificate that does not name the route: `pointe pair rotate` first) |
| **Pointe stopped** | The Mac answered, and Pointe does not listen | Start Pointe: the Mac app's Start, `/pointe:voice`, or `pointe open` (on a Linux hub, `/pointe:voice` or `pointe open`) |
| **Needs an update** | Pointe on the Mac and the app speak different versions | `pointe update` on the Mac, or update the app |

A sleeping Mac and a Mac on another network look the same from the phone (nothing answers). The app says "Wrong
network" when it can see the cause: a Wi-Fi route while the phone is on another network, or a Tailscale route while
the phone has no VPN tunnel up. It says "Mac asleep" only when the connection timed out on a route the phone can use
from there. Anything else it says as "Your Mac is not answering", with the error and the route's fix, and no state
([Troubleshooting](phone.md#troubleshooting)). The page on the Mac itself says **Pointe stopped** when nothing listens,
and "Pointe is not answering" when Pointe does not reply in time. On a Linux hub, once it has heard from the hub, the
page's connection lines say computer where they say Mac ("Computer not reachable"), and `pointe open` where they name
the Pointe app; the state words above stay as they are.

## What a closed lid does

A closed lid sleeps a MacBook. While it sleeps, Pointe does not run: the phone cannot connect, a call in progress
drops, and the sessions on that Mac stop until it wakes. Pointe does not change that, and asks for no permission to.

The one exception is macOS's own closed-display mode: a MacBook on its power adapter, with an external display and an
external keyboard or mouse, keeps running with the lid closed. Pointe then runs as usual.

## What Pointe keeps awake

While a call from another device (the phone, or the page opened elsewhere) is up and the Mac is on AC power, Pointe runs
`caffeinate -i -w <its pid>`. That holds off idle sleep only, for that call only:

- It stops when the call ends, or when the Mac goes to battery (checked every 5 seconds). It is never on battery, and
  never when the power source cannot be read.
- The display may still sleep. A closed lid still sleeps the Mac.
- Between calls, the Mac sleeps when its own Energy settings say so. The phone then shows **Mac asleep**.

`/voice/status` says whether it holds the Mac awake, and why, in `keep_awake`. On a Linux hub Pointe does the same with
`systemd-inhibit`, where it is installed.

## A voice that stays up: the always-on path

To reach your sessions from the phone at any hour, run your voice on a machine that does not sleep, and make your
laptop one of its machines:

1. **Pick the always-on machine.** A Mac mini or another desktop Mac, on power, with sleep turned off: System Settings,
   Energy (on a laptop, Battery, Options), "Prevent automatic sleeping when the display is off" (the name differs a
   little between macOS versions). Or a Linux machine: [A Linux hub](linux.md).
2. **Install Pointe there**, set it up, and pair your phone with it ([Connect your phone](phone.md)). For a phone away
   from home, use Tailscale on both.
3. **Keep Pointe running there.** On a Mac: the Mac app's Settings, This Mac, Keep Pointe running, and Open Pointe at
   login ([The Mac app](mac-app.md)). On Linux: `pointe service install`, lingering on, and the key in the key file
   ([Keep Pointe running](keep-running.md)).
4. **Make your laptop one of its machines**, so the laptop's sessions join the same voice while it is open
   ([Your own other machines](multi-machine.md#your-own-other-machines)).

When the laptop closes, its sessions show "offline since 14:02" and its held prompts go back to its own terminal; the
voice, your notes and the sessions on the always-on machine stay reachable. Work you want to go on overnight belongs in
sessions on the always-on machine (or on a cloud machine of your own: [Cloud sessions](cloud-sessions.md)).

## Not checked yet

A real lid-close run with a real phone (the call drops, the app says **Mac asleep**, it reconnects after the lid opens)
is not part of the automated tests. The words above are held to the code by `tests/test_phone_check.py` and
`tests/test_docs_accuracy.py`; the keep-awake rules by `tests/test_keep_awake.py`.
