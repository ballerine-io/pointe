# The connector of an agent fleet (docs/fleets.md): dials out to your Pointe hub and carries its connections to the agent
# Services the fleet's ConfigMap lists, and to nothing else. pointe add fleet writes the manifest that runs it.
#   docker build -f deploy/connector/Dockerfile -t <your registry>/pointe-connector .
# Python, aiohttp and loguru only, locked like every install; uv stays in the build stage.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.21 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock /build/
RUN cd /build && UV_PROJECT_ENVIRONMENT=/opt/connector uv sync --locked --quiet --no-install-project --only-group connector

FROM python:3.12-slim
COPY --from=build /opt/connector /opt/connector
COPY pointe/__init__.py pointe/connector.py pointe/agent_fleet.py pointe/nodelink.py /app/pointe/
RUN printf '#!/bin/sh\nexec /opt/connector/bin/python -I /app/pointe/connector.py "$@"\n' > /usr/local/bin/pointe-connector \
    && chmod 755 /usr/local/bin/pointe-connector \
    && useradd --system --uid 10001 --no-create-home connector
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1 POINTE_TARGETS=/etc/pointe/targets
ENTRYPOINT ["pointe-connector"]
CMD ["serve"]
