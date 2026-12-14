"""The connector's container (deploy/connector/Dockerfile), built where Docker is: it runs as a user with no privilege,
says what is missing when started with no join line, and its liveness probe fails until it has been linked."""

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = [pytest.mark.slow, pytest.mark.skipif(
    not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True).returncode != 0,
    reason="Docker is not running here")]


def docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def test_the_connector_image_runs_unprivileged_and_refuses_to_start_without_its_line():
    tag = f"pointe-connector-test:{uuid.uuid4().hex[:8]}"
    built = docker("build", "-q", "-f", "deploy/connector/Dockerfile", "-t", tag, str(ROOT), timeout=900)
    assert built.returncode == 0, built.stderr[-3000:]
    try:
        assert docker("run", "--rm", "--entrypoint", "id", tag, "-u").stdout.strip() == "10001"
        bare = docker("run", "--rm", "--read-only", tag)
        assert bare.returncode == 2 and "cannot start" in bare.stderr, bare.stderr
        assert docker("run", "--rm", "--read-only", tag, "alive").returncode == 1, "not alive before it ever linked"
        assert docker("run", "--rm", "--entrypoint", "sh", tag, "-c", "command -v uv || true").stdout.strip() == ""
    finally:
        docker("rmi", "-f", tag)
