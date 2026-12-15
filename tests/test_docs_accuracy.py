"""Words that told a reader something untrue, found by the docs review: each is held to what the code does."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]


def test_pointe_pair_help_says_a_cloudflare_tunnel_is_for_the_phones_browser_only():
    """The app pins this Mac's own certificate (PinnedDelegate), and a Cloudflare Tunnel shows Cloudflare's instead."""
    from pointe import pair

    line = next(l for l in pair.__doc__.splitlines() if "Cloudflare" in l)
    assert "browser" in line, line
    assert "browser only" in (ROOT / "docs" / "phone" / "cloudflare.md").read_text()


def test_setup_points_to_where_the_build_failures_table_is():
    setup = " ".join((ROOT / "plugin" / "commands" / "setup.md").read_text().split())
    said = re.search(r"the same table is in (\S+), \"([^\"]+)\"", setup)
    assert said, "setup.md names the file and section of the build-failure table"
    doc, section = said.groups()
    text = (ROOT / doc).read_text()
    assert section in text and "| What you see | What it means | Fix |" in text[text.index(section):]


def test_setup_gives_each_open_app_its_download():
    """/pointe:setup said neither app had a download, after both were out. site/pointe/apps.json holds the links."""
    apps = json.loads((ROOT / "site" / "pointe" / "apps.json").read_text())
    setup = (ROOT / "plugin" / "commands" / "setup.md").read_text()
    for app, link in (("mac", "download_url"), ("iphone", "app_store_url")):
        assert apps[app]["status"] != "open" or apps[app][link] in setup, app


def test_unpair_on_the_iphone_is_said_to_leave_the_macs_key():
    """PairingFlow.unpair deletes the phone's own pairing and asks the Mac nothing, so the Mac still takes that key: each
    place that names the iPhone's Unpair says that a lost phone is unpaired on the Mac."""
    flow = (ROOT / "apps/PointeKit/Sources/PointeUI/PairingFlow.swift").read_text()
    unpair = flow[flow.index("func unpair("):].split("\n    }\n", 1)[0]
    assert "keeper.forget()" in unpair and "phone/unpair" not in flow, "the iPhone now tells the Mac: say so in the docs"
    for doc in ("docs/phone.md", "SECURITY.md", "pointe/product_help.json"):
        assert "Mac still takes its key until you unpair it there" in " ".join((ROOT / doc).read_text().split()), doc


def test_the_docs_give_0_12_the_new_installer_and_the_plugins_own_commands():
    """0.12's updater has no undo and does not know the Claude Code plugin. That plugin came from GitHub, which the new
    installer leaves alone (test_a_marketplace_the_person_chose_is_never_moved): the docs give both steps."""
    updating = " ".join((ROOT / "docs" / "install.md").read_text().split("## Updating", 1)[1].split("\n## ", 1)[0].split())
    said = updating.split("**From 0.12", 1)[1].split("- **", 1)[0]
    assert "curl -fsSLO https://eng.ballerine.com/pointe/install.sh && bash install.sh" in said
    assert "claude plugin marketplace update pointe && claude plugin update pointe@pointe" in said


def test_security_says_unpair_all_replaces_the_pairing_link():
    """tests/test_phone_connect.py proves it: Unpair all gives remote_token, the link's secret, a new value."""
    text = " ".join((ROOT / "SECURITY.md").read_text().split())
    assert "no rotate command" not in text
    limits = text[text.index("Limits: the pairing link is a lasting secret"):]
    assert "Unpair all" in limits[:400], limits[:400]
    assert "def test_unpair_all_also_signs_out_a_phone_browser_paired_by_the_pairing_link" in \
        (ROOT / "tests" / "test_phone_connect.py").read_text()


def test_the_parity_matrix_names_the_talk_shortcut_the_mac_app_sets():
    shortcut = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeMacKit" / "Shortcut.swift").read_text()
    standard = re.search(r"/// (\S+): [^\n]*\n\s*public static let standard", shortcut).group(1)
    assert standard == "⌃⌥Space"
    for path in ("tools/parity.py", "docs/design/parity-matrix.md"):
        text = (ROOT / path).read_text()
        assert f"Hold {standard}" in text and "Hold ⌥Space" not in text, path


def test_the_features_index_lists_clean_up_my_words():
    index = (ROOT / "docs" / "features" / "README.md").read_text()
    row = next((l for l in index.splitlines() if "(clean-up-my-words.md)" in l), "")
    assert row.startswith("| [Clean up my words](clean-up-my-words.md) | "), row
    assert (ROOT / "docs" / "features" / "clean-up-my-words.md").exists()


def _flat(path: str) -> str:
    return " ".join((ROOT / path).read_text().split())


def test_the_docs_say_invited_people_may_answer_prompts_after_the_owner_first_time():
    """Since 0.10.2 a person who may send can answer a shared session's prompt (guests.Host.offer); docs said they
    could not. The owner-first time the limits page states is the code's default."""
    from pointe import guests

    assert guests.DEFAULTS["approve"] != "off"
    secs = f"{guests.OWNER_FIRST_SECS:g} seconds"
    for path in ("README.md", "docs/architecture.md", "docs/multi-machine.md", "SECURITY.md"):
        text = _flat(path)
        assert "cannot approve its prompts" not in text and "owner's voice and terminal only" not in text, path
    assert secs in _flat("docs/limits.md") and secs in _flat("docs/architecture.md")


def test_the_docs_say_a_request_with_no_short_form_is_read_word_for_word():
    """guards.spoken_request falls back to verbatim_request: only a credential-like request goes to a tap."""
    from pointe import guards

    command = {"command": "python3 -c 'print(1)'"}
    assert guards.readable_request("Bash", command) is None and guards.verbatim_request("Bash", command)
    for path in ("README.md", "docs/architecture.md"):
        text = _flat(path)
        assert "A command it cannot read out waits for a tap" not in text, path
        assert "Anything else waits for a tap" not in text, path
    assert "word for word" in _flat("docs/architecture.md")


def test_the_mac_app_design_names_the_call_protocol_the_daemon_speaks():
    from pointe import phone

    text = (ROOT / "docs" / "design" / "macos-app.md").read_text()
    current = text[:text.index("## Verification")]  # the dated record below says what was true that day
    said = set(re.findall(r"protocol (\d+)", current))
    assert said == {str(phone.PROTOCOL)}, said
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeKit" / "Wire.swift").read_text()
    assert f"protocolVersion = {phone.PROTOCOL}" in swift


def test_the_multi_machine_design_does_not_call_the_built_hub_unbuilt():
    status = next(l for l in (ROOT / "docs" / "design" / "multi-machine.md").read_text().splitlines()
                  if l.startswith("Status:"))
    assert "not built;" not in status and (ROOT / "pointe" / "hub_nodes.py").exists(), status


def test_the_people_guides_say_a_person_who_may_send_can_answer_prompts_and_start_sessions():
    """guests.Host.offer puts a prompt to people after the owner-first time, and `start` is on by default."""
    from pointe import guests

    assert guests.DEFAULTS["start"] == "on"
    stale = ("No approval by an invited person yet", "and no approvals.", "the prompt is the owner's",
             "offered to Avi's voice and the session's terminal only", "cannot approve a permission prompt or start a session",
             "not its permission requests", "No new session on another machine.", "An invited person cannot approve a prompt")
    for path in ("docs/multi-machine.md", "docs/linux.md", "docs/limits.md", "SECURITY.md"):
        text = _flat(path)
        assert not [s for s in stale if s in text], path
    for setting in ("approvals on|off", "starts on|off", "window <seconds>", "hold <seconds>"):
        assert setting in guests.__doc__ and setting.replace("|", "\\|") in _flat("docs/multi-machine.md"), setting


def test_install_names_every_claude_code_hook_the_plugin_adds():
    import json

    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    words = {2: "two", 3: "three", 4: "four", 5: "five"}
    text = _flat("docs/install.md")
    assert f"Adds {words[len(hooks)]} Claude Code hooks" in text
    line = text[text.index("Claude Code hooks"):][:700]
    assert all(f"`{name}`" in line for name in hooks), line


def test_the_iphone_app_is_not_described_as_built_from_source_only():
    for path in ("docs/README.md", "docs/comparison.md", "docs/releases.md"):
        text = _flat(path)
        assert "until it is in the App Store" not in text and "built from source for now" not in text, path
        assert "Until the iPhone app has a download" not in text, path


def test_harnesses_counts_the_capabilities_its_table_lists():
    text = (ROOT / "docs" / "harnesses.md").read_text()
    table = text[text.index("| Capability |"):].split("\n\n", 1)[0].splitlines()[2:]
    words = {5: "five", 6: "six", 7: "seven"}
    assert f"It needs {words[len(table)]} things from the agent" in " ".join(text.split())


def test_the_commands_the_architecture_docs_name_exist():
    assert (ROOT / "plugin" / "commands" / "voice-review.md").exists()
    assert "`/pointe:voice-review`" in _flat("docs/how-it-works.md")
    assert "`pointe share <name> --shared`" in _flat("docs/agents.md")  # a bare `pointe share` makes it private


def test_security_says_pair_rotate_removes_the_invited_people():
    """pair.rotate and pair.off call _sign_everyone_out, which empties people.json's people."""
    import inspect

    from pointe import pair

    assert "_sign_everyone_out()" in inspect.getsource(pair.rotate)
    text = _flat("SECURITY.md")
    assert "It does not remove the people invited to this machine" not in text
    assert "since 1.30.0" not in text  # no such version: verbatim read-outs shipped in 0.8.4


def test_design_docs_name_functions_and_keys_that_exist():
    daemon = (ROOT / "pointe" / "daemon.py").read_text()
    assert "_attach_line" not in daemon and "_attach_line" not in _flat("docs/design/attach-by-voice.md")
    assert '"agent_disclosure"' in daemon and "`agent_disclosure`" in _flat("docs/design/agents.md")


def test_the_mac_app_guide_names_every_call_menu_item_with_a_key():
    swift = (ROOT / "apps" / "macos" / "PointeMac" / "PointeMacApp.swift").read_text()
    menu = swift[swift.index('CommandMenu("Call")'):]
    menu = menu[:menu.index("\n        }\n")]
    labels = dict(re.findall(r'static let (\w+) = "([^"]+)"', swift))
    keyed = [m for m in re.findall(r"Button\(MacMenu\.(\w+)\)[^\n]*keyboardShortcut", menu) if m in labels]
    assert {"approve", "deny", "sessions", "meeting", "briefing"} <= set(keyed), keyed  # the regex still finds them
    guide = _flat("docs/mac-app.md")
    missing = [labels[k] for k in keyed + ["mute"] if labels[k] not in guide]  # mute's Button picks its label by state
    assert not missing, missing
    assert "Settings, This Mac, \"Open Pointe at login\"" in guide
    assert 'Text("This Mac")' in (ROOT / "apps" / "macos" / "PointeMac" / "MacSettings.swift").read_text()


def test_push_to_talk_lists_every_microphone_setting_and_close_reason():
    from pointe import prefs

    names = list(prefs.SCHEMA["microphone"][1])
    doc = _flat("docs/features/push-to-talk.md")
    assert '`"microphone": ' + " | ".join(f'"{v}"' for v in names) + "`" in doc
    ptt = (ROOT / "pointe" / "ptt.py").read_text()
    for why in ("the microphone setting changed", "switched to push to talk"):
        assert why in ptt and f"`{why}`" in doc, why


def test_briefings_and_challenge_state_the_limits_in_code():
    from pointe import briefing
    from pointe import challenge

    assert f"at most {briefing.MAX_SESSIONS} sessions" in _flat("docs/features/briefings.md")
    assert challenge.PLAN_TURNS == 6 and "last six things you said" in _flat("docs/features/challenge.md")


def test_the_site_says_what_a_tap_is_needed_for_and_where_the_iphone_app_is():
    page = _flat("site/pointe/index.html")
    assert "cannot read out whole" not in page and "iPhone beta on TestFlight" not in page
    assert "91.9% for Sonnet" not in page  # withdrawn: no report or raw rows behind it (docs/benchmarks.md)
    assert "A TestFlight beta, or from source" not in _flat("site/pointe/features/index.html")


def test_the_lid_page_says_what_keep_awake_does_and_does_not_do():
    """mac.KeepAwake: caffeinate -i (idle sleep only) during a call from another device, on AC power, never on battery.
    phone_check.ASLEEP sends doctor's reader to this page."""
    from pointe import mac
    from pointe import phone_check

    text = " ".join((ROOT / "docs" / "lid-and-home.md").read_text().split())
    assert '"-i"' in Path(mac.__file__).read_text() and "caffeinate -i" in text
    for fact in ("closed lid sleeps", "never on battery", "nothing answers for it while it sleeps", "relay.md", "always-on", "linux.md", "multi-machine.md"):
        assert fact in text, fact
    assert "docs/lid-and-home.md" in phone_check.ASLEEP
    for name in phone_check.STATES.values():
        assert f"**{name}**" in text, f"the page explains the state {name!r} the surfaces show"


def test_the_docs_say_the_truth_about_safari():
    """Chrome is the browser the page is tested in, and setup asks for it (terminal_setup.chrome). Nothing in this
    repository checks Safari, so no doc may say it was checked."""
    for doc in ("getting-started.md", "install.md"):
        text = " ".join((ROOT / "docs" / doc).read_text().split())
        assert "Safari is not checked" in text, doc
        assert "headless check" not in text and "loads and connects in current Safari" not in text, doc


def test_the_phone_docs_lead_with_wifi_and_tailscale_and_say_there_is_no_relay():
    phone = " ".join((ROOT / "docs" / "phone.md").read_text().split())
    pick = phone[phone.index("## Which should I pick?"):]
    assert pick.index("Wi-Fi") < pick.index("Tailscale") < pick.index("Twingate")
    assert "Ballerine hosts no relay or server" in pick[:1500] and "Tailscale (or your own VPN)" in pick[:1500]
    assert "relay.md" in pick[:1500]
    wifi = " ".join((ROOT / "docs" / "phone" / "wifi.md").read_text().split())
    assert "pointe pair tailscale --add" in wifi, "pair.add_tailnet, said where the Wi-Fi reader looks"
    readme = " ".join((ROOT / "README.md").read_text().split())
    assert "Ballerine hosts no relay or server, so away from home you need Tailscale (or your own VPN)" in readme


def test_the_relay_wording_says_who_hosts_none_and_that_yours_is_experimental():
    """"We run no relay" left open who "we" is, while a relay the person runs exists (docs/relay.md). Each page that
    says it names Ballerine and the relay you run yourself, and "relay" means only that relay, never a send between
    sessions."""
    pages = [ROOT / "README.md", ROOT / "docs" / "limits.md", ROOT / "docs" / "phone.md", ROOT / "docs" / "comparison.md",
             ROOT / "site" / "pointe" / "index.html"]
    for page in pages:
        text = " ".join(page.read_text().split())
        assert "Ballerine hosts no relay or server" in text, page.name
        assert "We run no relay" not in text and "relay or server of ours" not in text, page.name
    multi = " ".join((ROOT / "docs" / "multi-machine.md").read_text().split())
    assert "No relay to or from a session" not in multi
    assert "Pointe does not yet pass a reply from a session on one machine to a session on another" in multi


def test_the_linux_page_says_a_hub_is_kept_awake_during_a_call():
    """mac.py: Linux reads its power from /sys and holds off sleep with systemd-inhibit; only the idle time is Mac-only."""
    text = " ".join((ROOT / "docs" / "linux.md").read_text().split())
    assert "on Linux they are off" not in text and "systemd-inhibit" in text


def test_one_pairing_for_home_and_away_is_said_only_with_its_condition():
    """The answer to "Where will you use your phone?" is the consent to a Tailscale listener (phone_pairing._beside).
    The app trusts the pinned certificate on any route (Pairing.trusts); builds up to 0.12.6 also check the name, and
    try a second route from 0.11 on."""
    for doc in ("phone.md", "phone/wifi.md"):
        text = " ".join((ROOT / "docs" / doc).read_text().split())
        assert "Anywhere" in text and "App builds 0.12.6 and earlier" in text and "0.11 or newer" in text, doc
        assert "The App Store app also checks" not in text and "The App Store app checks" not in text, doc
        assert "one pairing does both" not in text and "so one pairing works at home and away" not in text, doc
    wifi = " ".join((ROOT / "docs" / "phone" / "wifi.md").read_text().split())
    assert "adds its Tailscale route beside the Wi-Fi" not in wifi, "pair wifi adds no Tailscale listener by itself"


def test_mac_asleep_is_said_only_for_a_timeout_on_a_route_that_works_from_there():
    text = " ".join((ROOT / "docs" / "lid-and-home.md").read_text().split())
    assert "Your Mac is not answering" in text and "timed out" in text
    assert "so the app says \"Mac asleep\" when it cannot tell" not in text


def test_install_says_where_the_plugin_and_the_python_of_a_standalone_install_live():
    """bin/pointe-claude-plugin: the marketplace is ~/.pointe/.claude-marketplace, a link install.sh moves to each
    version, with no git; install.sh --activate: the Python is in ~/.pointe/.venvs/<version>."""
    text = " ".join((ROOT / "docs" / "install.md").read_text().split())
    assert "~/.pointe/.claude-marketplace" in text and "~/.pointe/.venvs/<version>" in text
    assert "Claude Code needs git for it" not in text
    assert "The plugin updates through Claude Code: `claude plugin marketplace update pointe`" not in text


def test_the_install_page_names_the_image_the_readme_links_and_sends_linux_readers_on():
    """Every release carries `Pointe.dmg` (docs/releases.md), the name the README and the site link; the README sends
    Linux readers here, so the page names Linux and links its page."""
    install = _flat("docs/install.md")
    assert "releases/latest/download/Pointe.dmg" in (ROOT / "README.md").read_text()
    assert "Download `Pointe.dmg`" in install and "Pointe-<version>.dmg" not in install
    assert "(linux.md)" in (ROOT / "docs" / "install.md").read_text() and "Linux" in install


def test_the_mac_app_docs_name_no_signer():
    """macOS shows the Developer ID's own name (Gatekeeper, `codesign -dv`), so the docs say only what is checkable:
    Developer ID, and notarized by Apple. They match docs/limits.md."""
    said = "The app and the disk image are signed with Developer ID and notarized by Apple"
    for doc in ("mac-app.md", "install.md"):
        text = " ".join((ROOT / "docs" / doc).read_text().split())
        assert said in text, doc
    stale = re.compile(r"signed (?:by|with) Ballerine|Ballerine's Developer ID", re.I)
    pages = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md"), *(ROOT / "site" / "pointe").rglob("*.html")]
    found = sorted(str(p.relative_to(ROOT)) for p in pages if stale.search(" ".join(p.read_text().split())))
    assert not found, found


def test_the_privacy_policy_says_which_machines_the_iphone_app_contacts():
    """The app pairs with several computers, a hub can be Linux (docs/linux.md), and a relay the person runs passes the
    TLS session without reading it (docs/relay.md): the policy the App Store links says so, and who publishes the app."""
    text = " ".join((ROOT / "PRIVACY.md").read_text().split())
    assert "exactly one machine" not in text
    app = text[text.index("## The iPhone app"):text.index("## The Mac app")]
    for said in ("only the computers you paired it with", "a Mac or a Linux machine", "pinned to that computer's certificate",
                 "your own relay", "cannot read"):
        assert said in app, said
    assert "your Mac" not in app, "the hub can be Linux: your computer"
    assert "the personal Apple developer account of a Ballerine engineer" in text


def test_the_privacy_policy_says_what_the_mac_app_downloads_when_it_installs_pointe():
    """The Mac app installs and updates Pointe by running the install.sh built into it (Installer.swift), and that
    script downloads the release from github.com, then uv and the Python packages: the policy says so."""
    text = " ".join((ROOT / "PRIVACY.md").read_text().split())
    mac = text[text.index("## The Mac app"):text.index("## The daemon on your computer")]
    assert "When it installs or updates Pointe, it downloads the release from github.com" in mac
    assert "(docs/security/egress-allowlist.txt)" in mac
    installer = (ROOT / "apps/PointeKit/Sources/PointeMacKit/Installer.swift").read_text()
    assert '[copy.path, "--yes", "--version", appVersion]' in installer
    assert 'REPO="https://github.com/ballerine-io/pointe"' in (ROOT / "install.sh").read_text()


def test_where_the_linux_key_is_kept_the_key_file_is_named_beside_the_login_keyring():
    """Where no keyring answers, `pointe key --file` keeps the key in ~/.config/pointe/keys.env, mode 0600 (keys.py):
    the policy and the landing page name that file, not only the login keyring."""
    assert "~/.config/pointe/keys.env (0600)" in (ROOT / "pointe" / "keys.py").read_text()
    for page in ("PRIVACY.md", "site/pointe/index.html"):
        text = " ".join((ROOT / page).read_text().split())
        assert "the login keyring or a key file only you can read" in text, page


def test_the_release_page_names_the_tools_the_tarball_leaves_out():
    """.gitattributes leaves the release tool, its secrets script and the recording tools out of the tarball, but the
    other maintainers' scripts (the site deploy, the disk image, the signing) still ship in it."""
    text = " ".join((ROOT / "docs" / "releases.md").read_text().split())
    assert "the release tool, its secrets script and the recording tools" in text
    assert "the maintainers' release and recording tools" not in text
    attrs = (ROOT / ".gitattributes").read_text().splitlines()
    for left_out in ("/tools/release", "/tools/release_secrets.sh", "/tools/demo-video/**"):
        assert f"{left_out} export-ignore" in attrs, left_out
    for kept in ("deploy_site.sh", "build_dmg.sh", "ci_signing.sh", "export_identity.swift"):
        assert (ROOT / "tools" / kept).exists() and not any(line.startswith(f"/tools/{kept}") for line in attrs), kept


PRE_RELEASE = re.compile(r"(?<![\w.])v?1\.(?:1[3-9]|2\d|30)\.\d+\b|\b(?:[Ss]ince|[Ff]rom|for) v?1\.(?:1[3-9]|2\d|30)\b")


def test_the_docs_name_no_pre_release_version():
    """Public versions start at 0.8; builds numbered 1.13 to 1.30 came before and were never released, so a reader
    finds no such release. Dated review records say "a pre-release build", and the benchmark pages quote their runs."""
    skip = ("docs/benchmarks/", "docs/security/reviews/", "docs/design/multi-machine-clients.md")
    pages = [*(ROOT / "docs").rglob("*.md"), ROOT / "tools" / "security_review.sh"]
    found = [f"{p.relative_to(ROOT)}:{n}: {line.strip()[:80]}" for p in pages
             if not str(p.relative_to(ROOT)).startswith(skip)
             for n, line in enumerate(p.read_text().splitlines(), 1) if PRE_RELEASE.search(line)]
    assert not found, "\n".join(found)


def test_security_says_a_yes_to_a_file_write_approves_only_its_path_heard():
    """A write or edit is read out as its verb and path (guards.readable_request): the text it writes is never said.
    SECURITY.md once said nothing is approved that was not said in full, which a yes to "edit conftest.py" breaks."""
    from pointe import guards

    text = _flat("SECURITY.md")
    assert "nothing that was not said in full" not in text
    assert "read out in full" not in _flat("docs/security/bypasses.md")
    said = re.search(r"For a file write or edit \(([^)]*)\) only the verb and the file's path are read", text)
    assert said and "a yes approves whatever text it writes" in text, text[text.index("Everything can be"):][:600]
    path_only = {tool for tool, verb in guards._FILE_VERBS.items() if verb != "read"}
    assert set(said.group(1).split(", ")) == path_only, (said.group(1), path_only)
    body = "import os  # runs at the next test run"
    for tool, tool_input, verb in (
            ("Write", {"file_path": "/work/shop/conftest.py", "content": body}, "write"),
            ("Edit", {"file_path": "/work/shop/conftest.py", "old_string": "x = 1", "new_string": body}, "edit"),
            ("MultiEdit", {"file_path": "/work/shop/conftest.py", "edits": [{"old_string": "x", "new_string": body}]},
             "edit"),
            ("NotebookEdit", {"notebook_path": "/work/shop/n.ipynb", "new_source": body}, "edit")):
        out = guards.spoken_request(tool, tool_input, cwd="/work/shop")
        assert out is not None and out.startswith(f"{verb} ") and "import" not in out, (tool, out)
    assert "nothing that was not said in full" not in guards.spoken_request.__doc__
