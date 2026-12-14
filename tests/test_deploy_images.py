"""The images Pointe ships for others to build (the relay, an agent fleet's connector) start from bases pinned by
digest: a tag can be moved to other bytes, a digest cannot. A new base is a deliberate change to the digest."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILES = sorted((ROOT / "deploy").glob("*/Dockerfile"))


def test_every_image_a_deploy_dockerfile_names_is_pinned_by_digest():
    assert len(DOCKERFILES) >= 2
    named = [(f.parent.name, m.group(1)) for f in DOCKERFILES for line in f.read_text().splitlines()
             for m in [re.match(r"\s*(?:FROM|COPY\s+--from=)\s*(\S+)", line)] if m]
    images = [(d, ref) for d, ref in named if "/" in ref or ":" in ref]  # a stage's own name (build) is not an image
    assert images and all(re.search(r"@sha256:[0-9a-f]{64}$", ref) for _, ref in images), images
    bases = {ref for _, ref in images if ref.startswith("python:")}
    assert len(bases) == 1, f"one base for every stage, so the environment's interpreter is where it was made: {bases}"
