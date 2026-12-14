# The Pointe relay (docs/relay.md): one small process that joins a hub's clients to it and cannot read what passes.
#   docker build -f deploy/relay/Dockerfile -t pointe-relay .
#   docker run -d --name pointe-relay --restart=always -p 443:8443 -v pointe-relay:/state pointe-relay
#   docker exec pointe-relay pointe-relay line --host <this server's public address>
# Python and cryptography only (the relay's certificate and the hubs' Ed25519 keys), locked like every install.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.21@sha256:a7aed3216253ee804de3e2d8afa5073baa1a177335345d43845cd4165e43b711 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock /build/
RUN cd /build && UV_PROJECT_ENVIRONMENT=/opt/relay uv sync --locked --quiet --no-install-project --only-group relay

# The same base, so the environment's interpreter is where it was made; uv and the lock stay behind.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
COPY --from=build /opt/relay /opt/relay
COPY pointe/relay_server.py /app/relay_server.py
RUN printf '#!/bin/sh\nexec /opt/relay/bin/python -I /app/relay_server.py "$@"\n' > /usr/local/bin/pointe-relay \
    && chmod 755 /usr/local/bin/pointe-relay \
    && useradd --system --uid 10001 --no-create-home relay && mkdir /state && chown relay /state && chmod 700 /state
USER relay
# 8443 inside, so it needs no privilege; the line names 443, the port docker run publishes.
ENV POINTE_RELAY_STATE=/state POINTE_RELAY_PORT=8443 POINTE_RELAY_PUBLIC_PORT=443
VOLUME /state
EXPOSE 8443
HEALTHCHECK --interval=30s --timeout=5s CMD ["pointe-relay", "health"]
ENTRYPOINT ["pointe-relay"]
CMD ["serve"]
