"""What the phone's pairing key proves against code running as the user (SECURITY.md, "Memory"): nothing more than the
page key does. These hold the two facts the claim rests on, so the day either stops being true, this fails and the
claim and memory's rule that phone-typed lines are announced can be revisited."""

import hashlib
import json
import os
import time

from pointe import phone_pairing


def test_a_phone_entry_another_process_writes_is_accepted(tmp_path):
    phones = phone_pairing.Phones(tmp_path)
    assert phones.allowed("Bearer made-up-key") is None
    entry = {"id": "p-other", "name": "Not a phone", "hash": hashlib.sha256(b"made-up-key").hexdigest()}
    (tmp_path / "phones.json").write_text(json.dumps({"paired": [entry]}))
    later = time.time() + 5  # a write within the same clock tick reads as unchanged; another process's is later
    os.utime(tmp_path / "phones.json", (later, later))
    assert phones.allowed("Bearer made-up-key") == "p-other"


def test_a_legacy_phone_key_file_is_a_phone(tmp_path):
    phones = phone_pairing.Phones(tmp_path)
    (tmp_path / "phone_key").write_text("readable-by-the-user\n")
    assert phones.allowed("Bearer readable-by-the-user") == phone_pairing.LEGACY
