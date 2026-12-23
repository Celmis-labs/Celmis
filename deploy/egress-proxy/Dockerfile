# The factory's egress proxy (deploy/egress-proxy/squid.conf, design §9.3):
# Squid with a domain allowlist of package registries, no cache, its access
# log on stdout. Built on the host that runs engine-host, under the name
# docker-compose.yml gives it:
#
#     docker build -f deploy/egress-proxy/Dockerfile -t celmis-egress-proxy:local .
FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends squid \
    && rm -rf /var/lib/apt/lists/*
COPY deploy/egress-proxy/squid.conf /etc/squid/squid.conf
USER proxy
EXPOSE 3128
CMD ["squid", "-N", "-f", "/etc/squid/squid.conf"]
