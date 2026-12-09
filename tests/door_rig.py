"""Stand-ins for what sits between a client and the hub's listener on a public route, for tests/test_door_proof.py.

- BytePipe passes TCP bytes both ways and keeps a copy of what went through: Tailscale Funnel in raw TCP mode, or the
  Pointe relay, as a client sees them. TLS runs through it from the client to the hub, so the pin must still match.
- TlsTerminator ends TLS with a certificate of its own and opens a second TLS session to the hub: a reverse proxy, a
  CDN, or a company proxy that re-signs. A client that pins the hub must refuse it before it sends a byte, so the copy
  of the plain text it would have read stays empty.

Each runs on an event loop of its own in a thread, so a blocking client (http.client, a `pointe node join` subprocess)
and an asyncio one can both use it.
"""

import asyncio
import datetime
import ssl
import tempfile
import threading
from pathlib import Path


def self_signed(folder: Path, name: str = "proxy.example") -> tuple[Path, Path]:
    """A throwaway certificate and key, as PEM files in `folder`."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = folder / "proxy-cert.pem", folder / "proxy-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cert_path, key_path


class _Threaded:
    """A server on its own loop in a daemon thread: start() returns once it listens; stop() closes it."""

    def __init__(self, upstream: tuple[str, int]):
        self.upstream = upstream
        self.port = 0
        self.connections = 0
        self.seen = bytearray()  # every byte a client sent, as this middle box read it
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._server = None

    def start(self):
        self._thread.start()
        assert self._ready.wait(10), "the stand-in did not start"
        return self

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._server = self._loop.run_until_complete(self._listen())
        self.port = self._server.sockets[0].getsockname()[1]
        self._ready.set()
        self._loop.run_forever()

    async def _listen(self):
        raise NotImplementedError

    def stop(self) -> None:
        def close():
            self._server.close()
            for task in asyncio.all_tasks(self._loop):
                task.cancel()
            self._loop.call_later(0.2, self._loop.stop)

        if self._loop.is_running():
            self._loop.call_soon_threadsafe(close)
            self._thread.join(5)

    async def _pump(self, reader, writer, keep: bool) -> None:
        try:
            while data := await reader.read(65536):
                if keep:
                    self.seen += data
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            try:
                writer.close()
            except (ConnectionError, OSError, RuntimeError):
                pass

    async def _splice(self, client: tuple, hub: tuple) -> None:
        (c_reader, c_writer), (h_reader, h_writer) = client, hub
        await asyncio.gather(self._pump(c_reader, h_writer, True), self._pump(h_reader, c_writer, False))


class BytePipe(_Threaded):
    """Raw TCP to the hub's listener: reads nothing, changes nothing."""

    async def _listen(self):
        return await asyncio.start_server(self._client, "127.0.0.1", 0)

    async def _client(self, reader, writer) -> None:
        self.connections += 1
        try:
            hub = await asyncio.open_connection(*self.upstream)
        except OSError:
            writer.close()
            return
        await self._splice((reader, writer), hub)


class TlsTerminator(_Threaded):
    """Ends TLS here with its own certificate, then speaks TLS to the hub: `seen` is the plain text a client sent it."""

    def __init__(self, upstream: tuple[str, int]):
        super().__init__(upstream)
        self._folder = Path(tempfile.mkdtemp(prefix="pointe-proxy-"))
        self.cert, self.key = self_signed(self._folder)

    async def _listen(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.key)
        return await asyncio.start_server(self._client, "127.0.0.1", 0, ssl=context)

    async def _client(self, reader, writer) -> None:
        self.connections += 1
        upstream = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        upstream.check_hostname, upstream.verify_mode = False, ssl.CERT_NONE  # a proxy trusts whatever it reaches
        try:
            hub = await asyncio.open_connection(*self.upstream, ssl=upstream)
        except OSError:
            writer.close()
            return
        await self._splice((reader, writer), hub)
