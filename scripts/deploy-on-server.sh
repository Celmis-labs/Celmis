#!/usr/bin/env bash
# Pull the published images and bring the stack up — run ON the server.
#
# WHY THIS EXISTS RATHER THAN A GITHUB WORKFLOW. The deploy used to run from a
# GitHub runner over ssh, which meant the repository's secrets held a root key
# to the production box. That was the only way to deliver code while the images
# were built on the server; now they come from a registry, so the server can
# fetch its own updates and the direction of trust reverses. Nothing here needs
# a credential that anyone outside this machine holds.
#
#   ./scripts/deploy-on-server.sh v0.1.0
#   ./scripts/deploy-on-server.sh            # re-deploys whatever .env names
#
# From cron, every ten minutes, deploying whatever `latest` points at:
#   */10 * * * * cd /root/celmis && ./scripts/deploy-on-server.sh >> \
#       /var/log/celmis-deploy.log 2>&1
#
# `docker compose pull` is a no-op when the digest has not moved, so a run that
# finds nothing new costs a registry round-trip and exits.
#
# FOUR THINGS THIS CARRIES that `pull && up -d` does not. Each was learned from
# an outage, and each would disappear silently if this were simplified:
#
#   1. reclaiming disk BEFORE anything writes. On a full disk the pull fails
#      too, so a cleanup step placed after it never runs.
#   2. repairing network aliases AFTER `up -d`. Compose recreates a network
#      whose definition changed and RECONNECTS the containers it is not
#      recreating — and a reconnect does not restore the service-name alias.
#      Postgres keeps its container id and answers only to `celmis-postgres`,
#      so everything that connects to `postgres` fails DNS. This has taken
#      this box down.
#   3. checking `alembic current` is at head. A migration that did not run is
#      invisible until it fails somewhere else, as something unrelated.
#   4. stamping the build, because the running version (`/api/capabilities`, signed in) reads from
#      it — and the AGPL §13 footer links to the source AT THAT VERSION. An
#      unstamped deploy offers the wrong source, which is the one thing that
#      footer exists to get right.

set -euo pipefail

cd "$(dirname "$0")/.."
COMPOSE="docker compose -f docker-compose.yml"
TAG="${1:-}"

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
fail() { log "ERROR: $*"; exit 1; }

[ -f .env ] || fail ".env is missing — run ./scripts/init-env.sh first"

if [ -n "$TAG" ]; then
  if grep -q '^CELMIS_TAG=' .env; then
    sed -i "s|^CELMIS_TAG=.*|CELMIS_TAG=$TAG|" .env
  else
    printf 'CELMIS_TAG=%s\n' "$TAG" >> .env
  fi
  log "deploying tag $TAG"
else
  log "deploying $(grep -m1 '^CELMIS_TAG=' .env || echo 'CELMIS_TAG=(unset → latest)')"
fi

# ─── 1. disk, before anything writes to it ───────────────────────────
#
# NOT `volume prune`, NOT `system prune`: Postgres, Qdrant and the LiteLLM
# database live in volumes on this box, and a cleanup step must never be able
# to take data with it. Images and layers are reproducible; volumes are not.
#
# NOT `builder prune` either, which is what used to be here: measured on this
# server it reclaims 0B, because with the containerd image store the space it
# reports under "build cache" is image layers a builder prune cannot touch. It
# ran three times per deploy and did nothing.
log "--- disk before ---"; df -h / | tail -1
docker image prune -af >/dev/null 2>&1 || true
docker container prune -f >/dev/null 2>&1 || true
log "--- disk after ---"; df -h / | tail -1

avail=$(df -Pk / | awk 'NR==2{print $4}')
if [ "$avail" -lt 2097152 ]; then
  docker system df || true
  fail "only $((avail / 1024))MB free on / after cleanup — refusing to start a deploy that will die halfway"
fi

# ─── 2. fetch and run ────────────────────────────────────────────────
log "pulling images"
$COMPOSE pull api web sandbox

# ─── 2a. what was pulled is what the release workflow built from a tag ──
#
# A registry tag, `latest` included, is a pointer anyone with write access to
# the packages can move, and this script runs every ten minutes as root. With
# CELMIS_VERIFY_IMAGES=1 in .env, each pulled image's DIGEST must carry the
# signed build attestation that release.yml makes, from a run on a v* tag of
# the repository named below; otherwise nothing is started. Off unless set:
# it needs `gh` on this machine, logged in (`gh auth login`, any account), and
# a server without it would stop deploying.
VERIFY_IMAGES="$(grep -E '^CELMIS_VERIFY_IMAGES=' .env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"'"'"' ')"
SOURCE_REPO="${CELMIS_SOURCE_REPO:-celmis-labs/celmis}"
verify_pulled_images() {
  command -v gh >/dev/null 2>&1 \
    || fail "CELMIS_VERIFY_IMAGES=1 but gh is not installed — nothing was started"
  local svc image digest
  for svc in api web sandbox; do
    image="$($COMPOSE config --images 2>/dev/null | grep -m1 "/celmis-$svc:")" \
      || fail "cannot tell which image $svc runs — nothing was started"
    digest="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$image" \
              | grep -m1 "^${image%:*}@sha256:")" \
      || fail "$image has no registry digest — nothing was started"
    gh attestation verify "oci://$digest" \
        --repo "$SOURCE_REPO" \
        --cert-identity-regex "^https://github\.com/$SOURCE_REPO/\.github/workflows/release\.yml@refs/tags/v" \
        --deny-self-hosted-runners >/dev/null \
      || fail "$digest is not an image release.yml built from a v* tag of $SOURCE_REPO — nothing was started"
    log "verified $svc: $digest"
  done
}
if [ "$VERIFY_IMAGES" = "1" ] || [ "$VERIFY_IMAGES" = "true" ]; then
  verify_pulled_images
else
  log "images not verified (CELMIS_VERIFY_IMAGES is not set in .env)"
fi

# `set -e` would stop here on a failed `up -d`, on the SYMPTOM, and the alias
# repair below — the thing that fixes the usual cause — would never run.
UP_FAILED=""
$COMPOSE up -d || UP_FAILED=1

# ─── 3. network aliases ──────────────────────────────────────────────
REPAIRED=""
for svc in postgres qdrant; do
  if ! docker run --rm --network celmis_default alpine:3 \
       getent hosts "$svc" >/dev/null 2>&1; then
    log "WARNING: $svc lost its network alias on reconnect — recreating"
    $COMPOSE up -d --force-recreate "$svc" || true
    REPAIRED=1
  fi
done

# Only now, with DNS actually working, is a failed `up -d` worth retrying: the
# reason it failed has just been removed.
if [ -n "$UP_FAILED" ] || [ -n "$REPAIRED" ]; then
  log "retrying up -d after alias repair"
  $COMPOSE up -d
fi

for svc in postgres qdrant; do
  docker run --rm --network celmis_default alpine:3 \
    getent hosts "$svc" >/dev/null 2>&1 \
    || fail "$svc does not resolve by service name — the stack is up but cannot reach its own database"
done

# ─── 3b. the sandbox must not be able to knock on the host ───────────
#
# Measured from inside the sandbox, running as the code under review would:
# `172.17.0.1:22` was OPEN. That is the docker bridge gateway — the host
# itself, and with it anything the host has bound.
#
# Outbound internet from the sandbox is DELIBERATE and stays: `pip install`
# and `npm ci` need it, and a sandbox that cannot install dependencies cannot
# run a test suite. That is exactly why this cannot live in compose. Docker
# has no switch for "reach the internet but not the router you reach it
# through", because from the container both are the same next hop. Only the
# host firewall sees the difference: traffic TO the host arrives on INPUT,
# traffic THROUGH it to the internet arrives on FORWARD. Dropping the first
# leaves the second alone.
#
# INPUT IS NOT THE WHOLE STORY, and the first version of this said it was.
# Measured from inside the running sandbox on the production box, with the
# INPUT rule in place: `host:22` timed out and `host:80` ANSWERED. A container
# port published on the host is destination-NAT'd in PREROUTING and then
# FORWARDED, so it never passes INPUT at all. Nothing was exposed by it —
# port 80 is Caddy, which the internet reaches anyway, and postgres, the api
# and the web app are all bound to 127.0.0.1 — but the log line said
# "sandbox→host blocked" and that was broader than the rule. The next port
# somebody publishes is the one nobody re-checks.
#
# So a second rule, in DOCKER-USER, matching `--ctstate DNAT`: exactly the
# packets that arrived through a published port. Not the host's address, which
# is a list that changes; not the whole subnet, which would take the sandbox's
# internet with it. Masqueraded egress is SNAT and does not match; the api on
# the sandbox network is not NAT'd at all and does not match. Both were
# re-probed from inside the container afterwards.
#
# Idempotent, and a missing iptables is a warning rather than a failure — a
# deploy must not stop over a hardening rule on a host that does not use
# iptables at all (nftables-only, a managed runtime, a rootless daemon).
# `|| true` because grep exits 1 when the setting is simply absent, and under
# `set -euo pipefail` a failing substitution in an assignment ends the deploy —
# three lines after the comment that says a deploy must not stop over a
# hardening rule, and one line before the default written for exactly this
# case. It aborted AFTER `up -d`: new containers running, version unstamped,
# health never checked.
SANDBOX_SUBNET="$(grep -E '^SANDBOX_NET_SUBNET=' .env 2>/dev/null \
                    | cut -d= -f2- | tr -d '[:space:]' || true)"
: "${SANDBOX_SUBNET:=172.28.90.0/24}"
# THIS STEP IS NOT OPTIONAL, and it used to say so while behaving otherwise:
# both failure branches logged a WARNING and carried on, five lines after a
# real `fail` on a missing .env. A deploy that cannot isolate the sandbox and
# proceeds anyway ships a container that runs a tenant's own build commands
# with a route to this host.
#
# Two backends, then a stop. `iptables` first because that is what the rule is
# written in; `nft` because a modern host may have nothing else — measured on
# this box: nftables v1.0.9 present. If neither works the deploy fails, and an
# operator who has thought about it says so out loud with
# CELMIS_ALLOW_UNFIREWALLED_SANDBOX=1 — a typed decision rather than a warning
# nobody reads.
_nft_celmis_table() {
  nft list table inet celmis >/dev/null 2>&1 && return 0
  nft add table inet celmis 2>/dev/null
}

# The host's own sockets: ssh, and anything bound to the public address.
_block_host_sockets() {
  local subnet="$1"
  if command -v iptables >/dev/null 2>&1; then
    if iptables -C INPUT -s "$subnet" -j DROP 2>/dev/null; then
      return 0
    fi
    if iptables -I INPUT 1 -s "$subnet" -j DROP 2>/dev/null; then
      return 0
    fi
  fi
  if command -v nft >/dev/null 2>&1 && _nft_celmis_table; then
    nft list chain inet celmis input >/dev/null 2>&1 || \
      nft "add chain inet celmis input { type filter hook input priority 0; }" \
        2>/dev/null || true
    if nft list chain inet celmis input 2>/dev/null | grep -q "$subnet"; then
      return 0
    fi
    if nft add rule inet celmis input ip saddr "$subnet" drop 2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

# Container ports published on the host. DNAT'd and forwarded, so INPUT never
# sees them; DOCKER-USER is consulted before docker's own rules and is the one
# chain docker leaves alone. `--ctstate DNAT` is the qualifier that keeps this
# from being a blanket drop: without it the same rule would take the sandbox's
# internet access with it, which is the thing the sandbox exists to have.
_block_published_ports() {
  local subnet="$1"
  if command -v iptables >/dev/null 2>&1; then
    iptables -N DOCKER-USER 2>/dev/null || true
    if iptables -C DOCKER-USER -s "$subnet" -m conntrack --ctstate DNAT -j DROP \
         2>/dev/null; then
      return 0
    fi
    if iptables -I DOCKER-USER 1 -s "$subnet" -m conntrack --ctstate DNAT -j DROP \
         2>/dev/null; then
      return 0
    fi
  fi
  if command -v nft >/dev/null 2>&1 && _nft_celmis_table; then
    nft list chain inet celmis published >/dev/null 2>&1 || \
      nft "add chain inet celmis published { type filter hook forward priority -150; }" \
        2>/dev/null || true
    if nft list chain inet celmis published 2>/dev/null | grep -q "$subnet"; then
      return 0
    fi
    if nft add rule inet celmis published ip saddr "$subnet" ct status dnat drop \
         2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

# Addresses that are not the internet. A cloud VM answers 169.254.169.254
# with its own credentials or its cloud-init user-data, and the private
# ranges are the operator's LAN or VPC: an on-prem GitLab, an admin panel, the
# next server on a private network. The two rules above leave all of them
# routed, because forwarded, masqueraded traffic matches neither. The api's
# own egress policy refuses these addresses (src/security/egress.py); this is
# the same refusal for the container that runs a repository's code.
#
# The metadata range is dropped always. The private ranges are dropped unless
# the operator says the sandbox needs them (a package mirror on the LAN) with
# CELMIS_SANDBOX_REACHES_PRIVATE_NETWORK=1 in .env.
SANDBOX_LINK_LOCAL="169.254.0.0/16"
SANDBOX_PRIVATE_RANGES="10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10"
SANDBOX_PRIVATE_OK="$(grep -E '^CELMIS_SANDBOX_REACHES_PRIVATE_NETWORK=' .env 2>/dev/null \
                        | cut -d= -f2- | tr -d '[:space:]' || true)"
: "${SANDBOX_PRIVATE_OK:=${CELMIS_SANDBOX_REACHES_PRIVATE_NETWORK:-}}"

# DNS is the one thing the sandbox may still send to a private or link-local
# address, and only to the resolver itself: an exemption for port 53 to ANY
# destination opened every internal resolver to name enumeration and
# tunnelling, and every service on tcp/53 in the VPC. Inside the container
# `127.0.0.11` answers (docker's embedded DNS); what leaves it through the
# bridge is dockerd forwarding to the resolvers it was given — `dns` in
# daemon.json, else the host's own resolv.conf (systemd-resolved's upstream
# list when that is a 127.0.0.53 stub). Loopback never crosses the bridge, so
# it is left out; a public resolver is reachable anyway. Set
# CELMIS_SANDBOX_DNS_RESOLVERS=10.0.0.2,169.254.169.253 in .env to name them
# instead. Only dotted IPv4 is taken: the values end up in a systemd unit.
SANDBOX_DNS_SET="$(grep -E '^CELMIS_SANDBOX_DNS_RESOLVERS=' .env 2>/dev/null \
                     | cut -d= -f2- | tr -d '[:space:]' || true)"
: "${SANDBOX_DNS_SET:=${CELMIS_SANDBOX_DNS_RESOLVERS:-}}"
: "${SANDBOX_DOCKER_DAEMON_JSON:=/etc/docker/daemon.json}"
: "${SANDBOX_RESOLV_FILES:=/etc/resolv.conf /run/systemd/resolve/resolv.conf}"

_sandbox_resolvers() {
  local found="" file
  if [ -n "$SANDBOX_DNS_SET" ]; then
    found="$(printf '%s\n' "$SANDBOX_DNS_SET" | tr ',' '\n')"
  elif [ -r "$SANDBOX_DOCKER_DAEMON_JSON" ] \
       && grep -q '"dns"[[:space:]]*:' "$SANDBOX_DOCKER_DAEMON_JSON" 2>/dev/null; then
    found="$(tr -d '\n' < "$SANDBOX_DOCKER_DAEMON_JSON" \
               | grep -oE '"dns"[[:space:]]*:[[:space:]]*\[[^]]*\]' \
               | grep -oE '[0-9]+(\.[0-9]+){3}' || true)"
  else
    for file in $SANDBOX_RESOLV_FILES; do
      [ -r "$file" ] || continue
      found="$found
$(awk '$1 == "nameserver" { print $2 }' "$file" 2>/dev/null || true)"
    done
  fi
  printf '%s\n' "$found" \
    | grep -E '^([0-9]{1,3}\.){3}[0-9]{1,3}$' | grep -v '^127\.' \
    | sort -u | tr '\n' ' ' || true
}

_inward_ranges() {
  if [ "$SANDBOX_PRIVATE_OK" = "1" ]; then
    echo "$SANDBOX_LINK_LOCAL"
  else
    echo "$SANDBOX_LINK_LOCAL $SANDBOX_PRIVATE_RANGES"
  fi
}

# One chain, rebuilt whole on every deploy so a narrowed range or resolver
# list takes effect. Its own subnet comes first (api ↔ sandbox is the same
# bridge and is forwarded too), then DNS to the resolvers and nowhere else
# (a VPC resolver lives at a private or link-local address), then the drops.
# Everything else, the internet, falls through untouched.
_block_inward_destinations() {
  local subnet="$1" range listed="" resolver proto resolvers
  resolvers="$(_sandbox_resolvers)"
  if command -v iptables >/dev/null 2>&1; then
    iptables -N DOCKER-USER 2>/dev/null || true
    if { iptables -N CELMIS-SANDBOX-OUT 2>/dev/null \
           || iptables -F CELMIS-SANDBOX-OUT 2>/dev/null; } \
       && iptables -A CELMIS-SANDBOX-OUT -d "$subnet" -j RETURN 2>/dev/null; then
      local ok=1
      for resolver in $resolvers; do
        for proto in udp tcp; do
          iptables -A CELMIS-SANDBOX-OUT -d "$resolver" -p "$proto" --dport 53 -j RETURN \
            2>/dev/null || ok=""
        done
      done
      for range in $(_inward_ranges); do
        iptables -A CELMIS-SANDBOX-OUT -d "$range" -j DROP 2>/dev/null || ok=""
      done
      if [ -n "$ok" ] && { iptables -C DOCKER-USER -s "$subnet" -j CELMIS-SANDBOX-OUT \
                             2>/dev/null \
                           || iptables -I DOCKER-USER 1 -s "$subnet" -j CELMIS-SANDBOX-OUT \
                             2>/dev/null; }; then
        return 0
      fi
    fi
  fi
  if command -v nft >/dev/null 2>&1 && _nft_celmis_table; then
    nft list chain inet celmis inward >/dev/null 2>&1 || \
      nft "add chain inet celmis inward { type filter hook forward priority -150; }" \
        2>/dev/null || true
    for range in $(_inward_ranges); do
      listed="${listed:+$listed, }$range"
    done
    local dns_ok=1
    if nft flush chain inet celmis inward 2>/dev/null \
       && nft add rule inet celmis inward ip saddr "$subnet" ip daddr "$subnet" return \
            2>/dev/null; then
      for resolver in $resolvers; do
        for proto in udp tcp; do
          nft add rule inet celmis inward ip saddr "$subnet" ip daddr "$resolver" \
            "$proto" dport 53 return 2>/dev/null || dns_ok=""
        done
      done
      if [ -n "$dns_ok" ] \
         && nft "add rule inet celmis inward ip saddr $subnet ip daddr { $listed } drop" \
              2>/dev/null; then
        return 0
      fi
    fi
  fi
  return 1
}

block_sandbox_to_host() {
  local subnet="$1" missing=""
  _block_host_sockets "$subnet"   || missing="$missing host-sockets"
  _block_published_ports "$subnet" || missing="$missing published-ports"
  _block_inward_destinations "$subnet" || missing="$missing metadata-and-private-network"
  if [ -n "$missing" ]; then
    log "could not block:$missing"
    return 1
  fi
  log "sandbox→host blocked ($subnet): host sockets, published container \
ports, cloud metadata and $( [ "$SANDBOX_PRIVATE_OK" = "1" ] && echo "NOT the" || echo "the") \
private network; internet egress and the api on the sandbox network untouched; \
DNS to private addresses only via: $(_sandbox_resolvers | grep . || echo "none (public resolvers only)")"
  return 0
}

if ! block_sandbox_to_host "$SANDBOX_SUBNET"; then
  if [ "${CELMIS_ALLOW_UNFIREWALLED_SANDBOX:-}" = "1" ]; then
    log "WARNING: sandbox→host is NOT blocked and CELMIS_ALLOW_UNFIREWALLED_SANDBOX=1 \
was set — continuing on the operator's explicit decision"
  else
    fail "could not block sandbox→host ($SANDBOX_SUBNET) with iptables or nft. \
The execution sandbox runs a tenant's own build and test commands; without \
this rule it can reach this host. Install one of them, or set \
CELMIS_ALLOW_UNFIREWALLED_SANDBOX=1 if this host isolates it another way."
  fi
fi

# THE RULE DOES NOT SURVIVE A REBOOT. Measured on the production box: the rule
# was present, `iptables-persistent` was not, and crontab was EMPTY — so
# nothing would reinstate it. The window after a restart is not "until the next
# scheduled deploy", it is until somebody deploys by hand.
#
# Before=docker.service so the rules exist before anything can be started into
# that subnet. DOCKER-USER does not exist before docker does, so the unit
# creates it — docker adds the FORWARD jump on start and leaves the chain's
# contents alone, which is what that chain is for.
# The metadata and private-network chain, spelled out with the ranges this
# deploy chose, so a reboot reinstates the same list rather than a default.
INWARD_UNIT="iptables -N CELMIS-SANDBOX-OUT 2>/dev/null || iptables -F CELMIS-SANDBOX-OUT; \
iptables -A CELMIS-SANDBOX-OUT -d ${SANDBOX_SUBNET} -j RETURN;"
for resolver in $(_sandbox_resolvers); do
  for proto in udp tcp; do
    INWARD_UNIT="$INWARD_UNIT iptables -A CELMIS-SANDBOX-OUT -d $resolver -p $proto --dport 53 -j RETURN;"
  done
done
for range in $(_inward_ranges); do
  INWARD_UNIT="$INWARD_UNIT iptables -A CELMIS-SANDBOX-OUT -d $range -j DROP;"
done
INWARD_UNIT="$INWARD_UNIT iptables -C DOCKER-USER -s ${SANDBOX_SUBNET} -j CELMIS-SANDBOX-OUT \
2>/dev/null || iptables -I DOCKER-USER 1 -s ${SANDBOX_SUBNET} -j CELMIS-SANDBOX-OUT"
if command -v systemctl >/dev/null 2>&1; then
  cat > /etc/systemd/system/celmis-sandbox-firewall.service <<UNIT
[Unit]
Description=Block the Celmis execution sandbox from reaching this host
Before=docker.service
After=network-pre.target
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c 'iptables -C INPUT -s ${SANDBOX_SUBNET} -j DROP 2>/dev/null || iptables -I INPUT 1 -s ${SANDBOX_SUBNET} -j DROP'
ExecStart=/bin/sh -c 'iptables -N DOCKER-USER 2>/dev/null; iptables -C DOCKER-USER -s ${SANDBOX_SUBNET} -m conntrack --ctstate DNAT -j DROP 2>/dev/null || iptables -I DOCKER-USER 1 -s ${SANDBOX_SUBNET} -m conntrack --ctstate DNAT -j DROP'
ExecStart=/bin/sh -c 'iptables -N DOCKER-USER 2>/dev/null; ${INWARD_UNIT}'

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload >/dev/null 2>&1 || true
  if systemctl enable celmis-sandbox-firewall.service >/dev/null 2>&1; then
    log "sandbox firewall will be reinstated at boot (systemd unit enabled)"
  else
    log "WARNING: could not enable celmis-sandbox-firewall.service — the rule \
is in place now but will not survive a reboot"
  fi
else
  log "WARNING: no systemctl — the sandbox firewall rule will not survive a reboot"
fi

# ─── 4. the stamp, and the migration ─────────────────────────────────
#
# The COMMIT the running image was built from, not the tag that was asked for:
# a tag can be moved, and "which build is this" has to survive that. It comes
# from the image's own `revision` label, which `release.yml` sets.
#
# The first version stamped the image DIGEST — equally immutable and useless
# here. `src/ops/build.py` shortens this value to seven characters, so
# `sha256:150805…` displayed as the string "sha256:", and the AGPL §13 footer
# offered source at `…/tree/sha256:`, which 404s. A digest names an image; the
# footer needs something a git host can resolve. Reading the code, the digest
# looked right; the first real run on the server is what showed it was not.
rev=$(docker inspect \
        --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' \
        "$($COMPOSE images -q api | head -1)" 2>/dev/null || true)
# An image built before those labels existed carries none — fall back to the
# digest rather than stamping nothing, and accept that its short form is noise.
digest=${rev:-$(docker inspect --format '{{index .RepoDigests 0}}' \
         "$($COMPOSE images -q api | head -1)" 2>/dev/null | sed 's/.*@sha256://' || true)}
sed -i '/^CELMIS_GIT_SHA=/d;/^CELMIS_DEPLOYED_AT=/d' .env
printf 'CELMIS_GIT_SHA=%s\nCELMIS_DEPLOYED_AT=%s\n' \
  "${digest:-unknown}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> .env
$COMPOSE up -d api >/dev/null

log "waiting for the api to report healthy"
for _ in $(seq 1 60); do
  status=$(docker inspect --format '{{.State.Health.Status}}' celmis-api 2>/dev/null || echo starting)
  [ "$status" = "healthy" ] && break
  sleep 5
done
[ "${status:-}" = "healthy" ] || fail "the api never became healthy — check: docker compose logs api"

docker exec celmis-api alembic current 2>&1 | tail -1 | grep -q "(head)" \
  || fail "the database is not at head — a migration did not run"

# /api/capabilities no longer names the version to an anonymous caller (it is a
# fingerprint), so ask the running container instead.
log "deployed: $(docker exec celmis-api python -c \
  'from src.api.main import _version; print(_version())' 2>/dev/null \
  || echo 'version unavailable')"
