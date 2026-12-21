# syntax=docker/dockerfile:1.7
# Next.js 16 + pnpm — production build (standalone output).
# Stage 9 (containerization).

# pnpm is pinned to one exact release, and corepack checks the download against
# the SHA-512 below (the `dist.integrity` of the npm tarball, in hex). `latest`
# meant a pnpm release published tomorrow, good or bad, went into the next image
# with no change in this repository. Bump the three together:
#   - PNPM_VERSION and PNPM_SHA512 here,
#   - "packageManager" in package.json (CI reads its pnpm from there;
#     tests/ci/test_the_build_tools_are_pinned.py fails when they disagree).
# The hex: `npm view pnpm@<version> dist.integrity`, base64-decoded.
#
# The base image `node:24-alpine` is left on its floating tag on purpose: this
# repository has no tool that proposes digest bumps, so a digest pin would stop
# Node and Alpine security fixes from reaching the image until someone noticed.
# If such a tool is added, pin by the multi-arch index digest, as the Go builder
# in the API Dockerfile is.
ARG PNPM_VERSION=12.23.0
ARG PNPM_SHA512=02da94ffaf133f46074322afe552f90d40b5f71ae259aefbccdacc5085b1d617e98d65e0131f5748b9b67445978ee5055d7d59a473f1eef0d504854fefcd5975

# ============================================================================
# STAGE 1 — deps (pnpm install)
# ============================================================================
FROM node:24-alpine AS deps

ARG PNPM_VERSION
ARG PNPM_SHA512
RUN corepack enable && corepack prepare "pnpm@${PNPM_VERSION}+sha512.${PNPM_SHA512}" --activate

WORKDIR /app

COPY package.json pnpm-lock.yaml* pnpm-workspace.yaml* ./
# pnpm 10+ blocks postinstall scripts by default (sharp, unrs-resolver).
# Until pnpm 12 this was a CLI flag: --config.dangerouslyAllowAllBuilds=true.
# v12 stopped reading it — silently, no warning, no error, just ignored —
# and moved the same switch into pnpm-workspace.yaml. A flag that no longer
# does anything is worse than a missing one: this broke a `--frozen-lockfile`
# CI build 14 days after the toolchain last touched it, because `corepack
# prepare pnpm@latest` re-resolved on every build (pnpm is pinned now, see the
# top of this file). The whitelist now lives in
# ./pnpm-workspace.yaml, copied in above — safe here because we control the
# dependency tree.
RUN pnpm install --frozen-lockfile

# ============================================================================
# STAGE 2 — builder
# ============================================================================
FROM node:24-alpine AS builder

ARG PNPM_VERSION
ARG PNPM_SHA512
RUN corepack enable && corepack prepare "pnpm@${PNPM_VERSION}+sha512.${PNPM_SHA512}" --activate

WORKDIR /app

COPY --from=deps /app/node_modules ./node_modules
COPY . .

# NEXT_PUBLIC_* baked into client bundle at build time.
# Default points at host-published API (localhost:8000) — overridable.
# EMPTY BY DEFAULT, on purpose. Whatever is set here is baked into the client
# bundle and cannot be changed by the person running the image, so a default of
# `http://localhost:8000` made every published image work on one machine and
# fail everywhere else. Left empty, the browser side falls back to the relative
# `/backend`, which resolves against whatever host the app is served from.
#
# Set it only to build an image for a deployment that does NOT proxy the API on
# the same origin.
ARG NEXT_PUBLIC_API_BASE=
ENV NEXT_PUBLIC_API_BASE=$NEXT_PUBLIC_API_BASE
# Which navigation a person sees before they have chosen one in the account
# menu: empty (the default) is the classic sidebar, `1` is the new one, for
# everybody on this image. Build-time, like every NEXT_PUBLIC_ variable; a
# person's own choice (the celmis-ui-v2 cookie) wins either way.
ARG NEXT_PUBLIC_CELMIS_UI_V2=
ENV NEXT_PUBLIC_CELMIS_UI_V2=$NEXT_PUBLIC_CELMIS_UI_V2
ENV NEXT_TELEMETRY_DISABLED=1

RUN pnpm build

# ============================================================================
# STAGE 3 — runtime
# ============================================================================
FROM node:24-alpine AS runtime

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

RUN apk add --no-cache curl tini

# Non-root user
RUN addgroup -g 1001 -S nodejs \
    && adduser -S -u 1001 -G nodejs nextjs

WORKDIR /app

# Copy standalone server + static assets (Next.js 16 standalone output mode)
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs

EXPOSE 3000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=4 \
    CMD curl -fsS http://localhost:3000/login >/dev/null || exit 1

ENTRYPOINT ["/sbin/tini", "--"]
CMD ["node", "server.js"]
