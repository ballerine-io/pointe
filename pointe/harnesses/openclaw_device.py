"""OpenClaw's device identity: what lets a gateway that Pointe reaches over a tunnel or a network grant it scopes.

A gateway keeps the scopes a device-less `gateway-client` backend asks for only on a direct loopback connection; any
other path (an SSH tunnel to a Docker-published port, a LAN, a VPN) gets none, so `chat.send` fails with "missing scope:
operator.write". A client that signs the connect with a device key the gateway's owner approved once
(`openclaw devices approve <requestId>`) keeps the scopes approved for it. Checked against the shipped code of OpenClaw
2026.9.36 and 2026.11.10 (packages/gateway-client/src/device-auth.ts, src/infra/ed25519-signature.ts, device-identity.ts):

    key          Ed25519; the gateway sees the raw 32-byte public key in base64url (no padding)
    device.id    sha256(raw public key), lowercase hex
    signedAt     the `ts` of the gateway's connect.challenge (its own clock: no skew to fail on)
    signature    Ed25519 over the UTF-8 "v3" payload below, base64url:
                 v3|deviceId|clientId|clientMode|role|scope,scope|signedAt|token|nonce|platform|deviceFamily
                 token = connect.params.auth.token; platform and deviceFamily lowercased, "" when absent

The private key is kept as its 32 bytes in base64url, in the Keychain item pointe.agent.<name>.device (agents.py).
"""

from __future__ import annotations

import base64
import hashlib
import string

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

RAW = (serialization.Encoding.Raw, serialization.PublicFormat.Raw)
ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)  # normalizeDeviceMetadataForAuth: A-Z only


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def new_key() -> str:
    """A fresh private key, as it is saved."""
    key = Ed25519PrivateKey.generate()
    return _b64u(key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                   serialization.NoEncryption()))


class Identity:
    def __init__(self, saved: str):
        """`saved`: the 32 private-key bytes in base64url. ValueError when it is not one."""
        seed = base64.urlsafe_b64decode(saved + "=" * (-len(saved) % 4))
        if len(seed) != 32:
            raise ValueError("not an Ed25519 private key")
        self._key = Ed25519PrivateKey.from_private_bytes(seed)
        raw = self._key.public_key().public_bytes(*RAW)
        self.public_key = _b64u(raw)
        self.device_id = hashlib.sha256(raw).hexdigest()

    def sign(self, payload: str) -> str:
        return _b64u(self._key.sign(payload.encode()))

    def block(self, *, client: dict, role: str, scopes: list[str], token: str | None, nonce: str, signed_at: int) -> dict:
        """connect.params.device for this connect."""
        return {"id": self.device_id, "publicKey": self.public_key, "signedAt": signed_at, "nonce": nonce,
                "signature": self.sign(payload(device_id=self.device_id, client=client, role=role, scopes=scopes,
                                               token=token, nonce=nonce, signed_at=signed_at))}


def payload(*, device_id: str, client: dict, role: str, scopes: list[str], token: str | None, nonce: str,
            signed_at: int) -> str:
    """buildDeviceAuthPayloadV3."""
    lower = lambda value: value.strip().translate(ASCII_LOWER) if isinstance(value, str) else ""  # noqa: E731
    return "|".join(["v3", device_id, client["id"], client["mode"], role, ",".join(scopes), str(signed_at), token or "",
                     nonce, lower(client.get("platform")), lower(client.get("deviceFamily"))])
