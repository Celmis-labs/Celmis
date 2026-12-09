---
name: celmis-mcp
description: Connect Claude Code (or any MCP client) to a running Celmis instance and query the code index — symbols, callers, cross-repo edges, dependency audits — instead of grepping a checkout. Use when setting up the MCP connection, when an MCP call fails, or when deciding which Celmis tool answers a question.
---

# Querying Celmis over MCP

Celmis indexes repositories into a symbol graph and exposes it over MCP. An
agent connected to it can ask **which symbols exist**, **who calls this**, and
**what breaks if I change it** — across repositories it has never cloned.

Prefer these tools to `grep` when the question is about structure. Grep finds a
string; the graph finds the callers, including the ones that reach a symbol
under an alias or through a re-export.

**THE TWO TRANSPORTS EXPOSE DIFFERENT TOOLS.** This is the first thing to know
and it surprises everyone: the HTTP mount at `/mcp/` serves **64** tools built
for multi-repo work and administration (projects, API surfaces, ownership,
incident routing, repository and review settings; the 18 read tools a developer
reaches for first are tabled below);
`analyzer mcp serve` over stdio serves **13** older, graph-shaped ones
(`find_symbol`, `find_callers`, `query_graph`). Neither is a subset of the
other. Sections 4 and 5 below describe the HTTP set, which is what a
Claude Code client normally connects to.

---

## 1. Is the stack running?

```bash
curl -s localhost:8000/healthz
```

`{"status":"ok",…}` means the API is up. If it is not, start it:

```bash
docker compose --env-file .env up -d
```

MCP is mounted at `/mcp/` on the same port.

---

## 2. Get a token

A token belongs to one person and names the repositories it reaches. There is
no anonymous or shared token, and `issue-token` no longer takes a subject, a
scope list or a duration in seconds.

**From the UI** — Administration, MCP tokens (superadmin only): pick the person,
the workspace, the repositories (exact slugs and/or globs such as `acme/shop-*`;
`*` is every repository of the workspace), the lifetime and whether writing is
allowed.

**From the CLI** — on the server:

```bash
docker compose exec api analyzer mcp issue-token \
  --user dev@example.com --workspace acme --repos 'acme/shop-*,acme/ui' --days 30
```

`--profile dev` (the default) mints a read-only token (scope `read:code`);
`--profile full --write` adds the write tools. Both connect to `/mcp/`. The token is
printed once and never stored; the grant behind it (person, workspace,
repositories, expiry) can be listed, narrowed and revoked without reissuing.
Requires `MCP_JWT_SECRET` (or `CELMIS_JWT_SECRET`) and the database; the command
fails loudly if the secret is missing rather than issuing something unsigned.

**Self-service** — `POST /api/mcp/token` answers 403 unless the operator set
`CELMIS_MCP_SELF_SERVICE=true`. Such a token carries `*` and is capped by what
its holder may reach.

**Default-deny.** A token only ever reaches repositories its holder may read as
code: a repository nobody gave a grant or an access rule is invisible to it, and
an unreachable repository answers exactly like one that does not exist. If a
repo you expect is missing, ask `get_my_access`, then ask the operator for the
repository to be added to the token's list (see `docs/mcp-access.md`).

**One endpoint.** `/mcp/` is the full mount (64 tools); a token sees only the ones its
scopes open. The compact code-reading tools (`repos`, `find`, `outline`, `read_symbol`,
`refs`, `grep`, `map`, `ask`, `inspect_external`, `docs`, with `howto`, `brief`, `skills`)
need `read:code`, which `read:graph` includes; a dev token holds only that. `/mcp/dev/`
remains as a legacy alias with the same tools.

### Scopes

The scope names come from the stdio server's decorators and are what
`issue-token` accepts:

| Scope | Opens |
|---|---|
| `read:graph` | the symbol and caller lookups |
| `read:groups` | listing repositories and projects |
| `read:reviews` | past reviews, review policy and settings (`get_review_settings`), review usage (`get_usage`, owner/admin/editor) |
| `write:repos` | registering a repository, starting or cancelling an audit, docs, auto-review, acknowledging alerts, retrying and cancelling jobs |
| `write:config` | the budget (`set_budget`) and review configuration (`update_review_setting`, `propose_review_rules`, `generate_review_rules`) |
| `write:reviews` | cross-repository migration PRs (`migrate_consumers`) |
| `review:pr` | reading and running reviews |

Operations reads sit under `read:graph`: `get_spend`, `get_budget`,
`list_alerts`, `list_jobs`, `audit_delta`, `export_sbom` (returns a download
URL, not the file) and `list_members`.

Ask for the narrowest set that answers your question. A read-only token cannot
register a repository or spend money on a review, which is the point.

A self-service token (when the operator enabled it) is read-only unless writing
is ticked on the MCP settings page or `scopes` is sent to `POST /api/mcp/token`.
Only the write scopes your workspace role allows are issued — `write:config`
and `write:repos` need owner or admin, `write:reviews` editor or above — and
exactly those are stored, nothing wider. Each tool still applies your role on
top of the scope. `admin` and unknown scopes are refused.

---

## 3. Configure the client

### HTTP (recommended — the stack is already serving it)

```jsonc
// ~/.claude.json for every project, or .mcp.json in one
{
  "mcpServers": {
    "celmis": {
      "type": "http",
      "url": "http://localhost:8000/mcp/",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

The **trailing slash on `/mcp/` is required**. Without it Starlette answers
307, and a redirected POST is not something the streamable-HTTP client is
guaranteed to follow.

### stdio (no HTTP hop)

```jsonc
{
  "mcpServers": {
    "celmis": {
      "command": "docker",
      "args": ["compose", "exec", "-T", "api", "analyzer", "mcp", "serve"]
    }
  }
}
```

`-T` matters: without it Compose allocates a TTY and the JSON-RPC framing
breaks.

Restart the client after editing the config, then confirm with `/mcp`.

---

## 4. The tools

The HTTP mount serves 64 tools in all; the 18 below are the ones a developer
uses first (the rest are operator tools for repositories, reviews and
settings; list them with `tools/list`). Verified against a live instance on
2026-08-25 and recounted against the tool registry on 2026-10-06.

For day-to-day development the same endpoint serves a compact set of code-reading
tools (`repos`, `find`, `outline`, `read_symbol`, `refs`, `grep`, `map`, `ask`,
`inspect_external`, `docs`, among them `brief` and `skills` for the workspace's knowledge
packs; the legacy `/mcp/dev` alias serves them alone), and a Claude Code
plugin that wires it up: `packaging/claude-plugin/celmis-code`. This skill is
for operators; the plugin carries its own search-workflow skill.

### Finding your way in

| Tool | Answers |
|---|---|
| `list_workspace_repos` | the OPERATIONAL state of every repository: indexed, documented, auto-review on or off, which branch |
| `list_projects` | which repositories are grouped as one product |
| `get_project` | one project's repos, roles and description |
| `list_accessible_repos` | what THIS caller may research, and at what visibility |
| `get_my_access` | the caller's effective access to one repository |

Start with `list_workspace_repos`. It returns a `repo_slug` for each — every
other tool takes that slug, never a path.

### Reading the graph

| Tool | Answers |
|---|---|
| `search_symbols` | does a function/class/endpoint by this name exist, and where (needs `project_id`) |
| `find_consumers` | which repositories call a given fully-qualified symbol |
| `get_api_surface` | the HTTP/RPC handlers detected in a repository — paths, methods, handlers |
| `get_architecture` | the cached architecture summary, as markdown |
| `get_owner` | who owns a file, falling back to its nearest owned ancestor |
| `list_deprecations` | every tracked deprecated symbol and who still consumes it |

`find_consumers` is the one with no local equivalent: it is how you learn that
a backend handler is called by a mobile client in a repository you have never
cloned. `get_architecture` returns `{"note": "no summary yet — trigger
rebuild"}` rather than an empty string pretending to be an answer.

### Integration and incidents

| Tool | Does |
|---|---|
| `bootstrap_client` | given a project and a target repository, what a client needs to call it |
| `start_integration_walk` | an ordered checklist for a cross-team integration |
| `route_incident` | given a stack trace, which repository and owner it belongs to |

### Review and dependencies

| Tool | Does |
|---|---|
| `get_review` | the latest review run for a PR reference like `github:owner/repo#42` |
| `get_review_policy` | the effective policy for a repository — which agents run, which models |
| `get_dep_audit` | status and summary of an audit; **omit `run_id`** for the latest |
| `list_dep_findings` | findings of one run, worst severity first. `run_id` is REQUIRED here — unlike `get_dep_audit` |

That asymmetry catches people, including this document's first draft: the
"omit run_id" sentence belongs to `get_dep_audit` alone.

---

## 5. Using it well

**Ask the graph, not the filesystem.** "Who calls this?" is `find_consumers`,
not a grep. The grep misses aliased imports and finds every mention in a
comment.

**Slug, not path.** Every tool takes the `repo_slug` from
`list_workspace_repos` (`github_owner-name`), never a directory.

**An empty result is an answer.** `find_consumers` returning nothing means
nothing calls it — that is the fact you wanted. Do not fall back to grep to
disagree with it; check `analyzer graph-stats <repo>` if you suspect the file
was never parsed.

**`search_symbols` needs a `project_id`, not a repo.** It searches every
repository in a project at once, which is the point of it. Get the id from
`list_projects`.

**Cross-repo answers need a project.** Repositories have to be grouped into one
before `find_consumers` can see an edge that crosses between them.

---

## 6. When it fails

| Symptom | Cause |
|---|---|
| `421 Invalid Host header` | the host you reached it at is not declared — set `MCP_ALLOWED_HOSTS` (or `PUBLIC_BASE_URL`) in `.env` and restart. It hides behind the 401: without a valid token the same request answers `401`, so fix the token first or you will chase the wrong one |
| `401` | the token is expired, forged or unknown — mint another |
| `403` with a reason | the token is recognised but refused, and the body says why: issued before per-person grants (`token predates per-person grants`, reissue it), revoked, or its holder left the workspace. A tool whose scope the token lacks is absent from `tools/list` and refused if called by name — see the scope table above |
| a repository is "not found" | default-deny: the token's list, a team grant or a rule does not cover it; `get_my_access` says why |
| `307` then nothing | the trailing slash is missing from `/mcp/` |
| server never starts (stdio) | `-T` missing from `docker compose exec` |
| `mcp_auth_unavailable` in the API log | neither `MCP_JWT_SECRET` nor `CELMIS_JWT_SECRET` is set |
| `search_symbols` finds nothing | wrong `project_id`, wrong spelling, or the language has no parser |
| `Field required [type=missing]` | the tool needs an argument you omitted — the message names it |
| a tool you expected is absent | you are on the other transport; see the note at the top |
| tools missing from `/mcp` | client not restarted after the config edit |

Read the API's own account of it:

```bash
docker compose logs api | grep -i mcp | tail -20
```
