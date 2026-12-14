# The connector of an agent fleet (docs/fleets.md): dials out to your Pointe hub and carries its connections to the agent
# Services the fleet's ConfigMap lists, and to nothing else. pointe add fleet writes the manifest that runs it.
#   docker build -f deploy/connector/Dockerfile -t <your registry>/pointe-connector:<Pointe's version> .
# Python, aiohttp and loguru only, locked like every install; uv stays in the build stage.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.21@sha256:a7aed3216253ee804de3e2d8afa5073baa1a177335345d43845cd4165e43b711 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock /build/
RUN cd /build && UV_PROJECT_ENVIRONMENT=/opt/connector uv sync --locked --quiet --no-install-project --only-group connector

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
COPY --from=build /opt/connector /opt/connector
COPY pointe/__init__.py pointe/connector.py pointe/agent_fleet.py pointe/nodelink.py /app/pointe/
RUN printf '#!/bin/sh\nexec /opt/connector/bin/python -I /app/pointe/connector.py "$@"\n' > /usr/local/bin/pointe-connector \
    && chmod 755 /usr/local/bin/pointe-connector \
    && useradd --system --uid 10001 --no-create-home connector
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1 POINTE_TARGETS=/etc/pointe/targets
ENTRYPOINT ["pointe-connector"]
CMD ["serve"]
