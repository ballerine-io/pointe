"""The relay's container (deploy/relay/Dockerfile), built and run as docs/relay.md says: it answers its health check,
runs as a user with no privilege, prints its line only when asked and never logs the admission secret, and a hub
registered on it passes a client through to its door with the door's own certificate. Skipped where Docker is not."""

import asyncio
import json
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(ROOT / "tests")]
from pointe import relay_client  # noqa: E402
from pointe import relay_server as rs  # noqa: E402
from page_rig import free_port  # noqa: E402
from test_relay_server import Door, peer_fp, tls_client, until  # noqa: E402

pytestmark = [pytest.mark.slow, pytest.mark.skipif(
    not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True).returncode != 0,
    reason="Docker is not running here")]


def docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def test_the_container_serves_a_hub_and_its_clients_and_keeps_its_secret_out_of_the_log(tmp_path):
    tag, name, port = f"pointe-relay-test:{uuid.uuid4().hex[:8]}", f"pointe-relay-test-{uuid.uuid4().hex[:8]}", free_port()
    built = docker("build", "-q", "-f", "deploy/relay/Dockerfile", "-t", tag, str(ROOT), timeout=900)
    assert built.returncode == 0, built.stderr[-3000:]
    try:
        ran = docker("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:8443", tag)
        assert ran.returncode == 0, ran.stderr
        end = time.monotonic() + 60
        while docker("exec", name, "pointe-relay", "health").returncode != 0:
            assert time.monotonic() < end, docker("logs", name).stderr
            time.sleep(0.5)
        assert docker("exec", name, "id", "-u").stdout.strip() == "10001"
        line = docker("exec", name, "pointe-relay", "line", "--host", "127.0.0.1").stdout.strip()
        relay = rs.parse_line(line)
        assert relay["port"] == 443, "the line names the port docker run publishes, not the one inside"
        logs = docker("logs", name)
        assert relay["admit"] not in logs.stdout + logs.stderr and "certificate" in logs.stderr

        async def through() -> None:
            door = await Door(tmp_path).start()
            hub = tmp_path / "hub"
            (hub / "door").mkdir(parents=True)
            (hub / "link.json").write_text(json.dumps({"relay": {"host": "127.0.0.1", "port": port, "fp": relay["fp"]}}))
            (hub / "door" / "relay_admit").write_text(relay["admit"])
            link = relay_client.RelayLink(hub, door.port)
            link.start()
            try:
                await until("the hub registers on the container", lambda: link.state == "online", 20)
                reader, writer = await tls_client(port)
                assert peer_fp(writer) == door.fp != relay["fp"]
                writer.write(b"through the container")
                assert await reader.readexactly(21) == b"through the container"
                writer.close()
            finally:
                await link.stop()
                door.server.close()

        asyncio.run(asyncio.wait_for(through(), 60))
    finally:
        docker("rm", "-f", name)
        docker("rmi", "-f", tag)
