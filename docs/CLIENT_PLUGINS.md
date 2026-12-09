# The Celmis code plugin for Codex, Cursor and other clients

The Claude Code plugin is in `packaging/claude-plugin/celmis-code` and installs from
this repository's marketplace (see its README). Three more packages carry the same
skills, and where the client supports them the same hooks and subagent, to:

| Package | For | Standard or format |
|---|---|---|
| `codex` | Codex (CLI and desktop app) | [Agent Plugins](https://agent-plugins.org/specification) v1.0.0 plus Codex's `hooks/hooks.json` |
| `cursor` | Cursor | `.cursor-plugin/plugin.json`, `hooks/hooks.json`, `agents/` |
| `agent-plugins` | any other client that reads the standard | `plugin.json`, `skills/`, `mcp.json` only |

All facts about the clients below were read in their published documentation on
2026-12-09. Where the documentation does not say, this page says **unconfirmed**.

## Get a package

A package carries the address of one Celmis server in its `mcp.json`: the Agent Plugins
standard allows no variable in that address, and this public repository must not name any
instance. So a package is built for your server, in one of two ways.

**Download it from your server.** No sign-in is needed: the zip holds only public content
(the skills, the hook script and the manifests) and the server's own address, never a token.

```text
https://celmis.example.com/backend/client-plugins/codex.zip
https://celmis.example.com/backend/client-plugins/cursor.zip
https://celmis.example.com/backend/client-plugins/agent-plugins.zip
```

`codex` and `cursor` come as a marketplace folder (`celmis-marketplace/`, holding the plugin
in `plugins/celmis-code/`), which is what both clients' install commands take. Add
`?layout=plugin` for the plugin folder alone. The address in the zip is the one in
`PUBLIC_BASE_URL` or `MCP_OAUTH_ISSUER` (the address every sign-in document uses). The
server refuses to build a package for an address that is not https (409), because the
standard forbids it. The answer has an `ETag`, and a shared cache may keep it for five minutes
only when the operator declared the address.

**Build it yourself.** With a clone of this repository:

```bash
python packaging/build_plugins.py --client codex --url https://celmis.example.com/backend --out ./celmis-codex --marketplace
python packaging/build_plugins.py --client cursor --url https://celmis.example.com/backend --out ./celmis-cursor --marketplace
python packaging/build_plugins.py --client agent-plugins --url https://celmis.example.com/backend --out ./celmis-plugin
```

`--url` is the address the web app's MCP settings show, without `/mcp/`.

## What is in each package

| | `agent-plugins` | `codex` | `cursor` |
|---|---|---|---|
| Manifest | `plugin.json` | `plugin.json` + `extensions.com.openai.interface` | `.cursor-plugin/plugin.json` |
| Skills (`celmis-search`, `celmis-docs`) | yes | yes | yes |
| MCP server `celmis` (`mcp.json`) | yes | yes | yes |
| Hooks (`hooks/hooks.json`, `hooks/celmis_hook.py`) | no | yes | yes |
| Subagent `celmis-explore` | no | no | yes, `readonly: true` |
| Marketplace file (with `--marketplace`) | no | `.agents/plugins/marketplace.json` | `.cursor-plugin/marketplace.json` |

No package has a token, a header or an auth setting. Each client signs in to the server
itself, in the browser (OAuth). The server must allow browser connections (see "Who may
connect" in `docs/mcp-access.md`); a client whose administrator turned that off needs a
token in the client's own MCP settings, which this page does not describe.

### What does not port

* **Agent Plugins has no hooks and no agents.** The standard defines only skills and MCP
  servers, so the `agent-plugins` package has neither: no start-up note, no dirty-guard.
* **Codex has no subagent here.** Its custom agents are TOML files in `~/.codex/agents/`; its
  documentation does not say a plugin may bundle one (unconfirmed), so the package has none.
  Codex documents no tool allowlist for an agent either (only `features.*` switches), so
  the Claude plugin's list of allowed tools has no equivalent.
* **Cursor's subagent has no tool list**, only `readonly: true`. It inherits the MCP tools
  of the session, so it can call any tool the session can, though it cannot write.
* **Codex's search is the shell** (`Bash`), not a Grep tool: the one-time "this looks like a
  symbol, try `find`" note reads the command line of `rg`, `grep` and `git grep` and says
  nothing about other commands.
* **No client but Claude Code has plugin options.** The Claude plugin warns when its server
  address or token is not set. The other packages cannot know that; their start-up note
  names the tools and says how to sign in if they are missing.
* **The skills are the same files**, written for any client. Tool names in them are the short
  ones (`find`, `outline`), which is how Celmis names its tools.

## Install

### Codex

Confirmed in the documentation ([plugins](https://developers.openai.com/plugins/build/plugins.md),
[plugins in the app](https://learn.chatgpt.com/docs/plugins),
[hooks](https://learn.chatgpt.com/docs/hooks)):

```bash
unzip celmis-code-codex.zip            # gives celmis-marketplace/
codex plugin marketplace add ./celmis-marketplace
codex                                   # then type /plugins, install celmis-code, start a new session
```

In the desktop app, open the Plugins tab instead. Then review and trust the plugin's hooks
(`/hooks` in the CLI, Settings, Hooks in the app): Codex does not run a plugin hook before
that, and a changed script needs a new review. The hooks need `python3` on the `PATH` and a
POSIX shell; on Windows this is unconfirmed (the package sets no `commandWindows`).

One document says plugin hooks work only for plugins installed manually in the desktop app
and make the plugin ineligible for the public directory; another does not mention the
limit. If the hooks do not run, the skills and the MCP server still work.

**Sign in.** A plugin may ask during install or at first use. If the Celmis tools answer
that you are not signed in, run `codex mcp login <server>` (the command is in Codex's
MCP documentation; the server name a plugin's server gets is unconfirmed, so use the name
Codex shows for it).

### Cursor

Confirmed ([plugins](https://docs.grok.com/build/agents-window/reference/plugins.md),
[hooks](https://docs.grok.com/build/agents-window/hooks),
[subagents](https://docs.grok.com/build/agents-window/subagents.md),
[MCP](https://docs.grok.com/build/agents-window/mcp.md)): a plugin comes from a marketplace,
a Git repository that holds `.cursor-plugin/marketplace.json`. Put the unzipped
`celmis-marketplace/` folder at the root of a repository your team controls (it holds your
server's address and nothing secret; keep the repository private if the address is not
public), import it or add it as a team marketplace, and install `celmis-code`.

Installing a plugin from a local folder is **unconfirmed**: the plugin reference does not
document it.

**Sign in.** Cursor connects with OAuth (authorization code with PKCE) in the browser.

### Other Agent Plugins clients

The standard says where a client looks for `plugin.json`, `skills/` and `mcp.json` in a
plugin folder; it does not define how a plugin is installed. Follow your client's own
documentation for adding a plugin from a folder. Which clients besides Codex and Cursor
read the standard was not checked here (unconfirmed).

## What the hooks do

`hooks/celmis_hook.py` is one script (standard library only, run with `python3 -I`) for
three clients, chosen by `--client claude|codex|cursor`. It always exits 0 and prints
nothing when anything goes wrong: a hook must never be the reason a session stops.

| Hook | Codex | Cursor |
|---|---|---|
| Session start | one note: the tools, how to sign in, which checkout this is | the same, as `additional_context` |
| Before a search | `Bash`: a one-time nudge when `rg`/`grep` looks for a symbol | `Grep` and `Shell`: the same, as `agent_message` of an *allow* answer, which never blocks. Cursor treats a permission hook with no answer as a block, so the hook always answers. Whether Cursor shows an allowing answer's message to the model is unconfirmed |
| After a Celmis tool | the dirty-guard: names the files an answer cites that differ in your checkout | the same |

The dirty-guard reads the `idx:` line and the `slug path:line` hits of a Celmis answer and,
when the answer is about the repository you have open, names the hit files that differ
locally so the agent reads them from disk.

Unconfirmed in the documentation, so handled defensively: the shape of an MCP tool's result in
Codex's `PostToolUse` (a list, a dict, a string or a JSON string are all read), the shape of
the shell tool's input, how Cursor names an MCP tool in a hook (`MCP:find`, `MCP:celmis-find`
and a payload with `mcp_server_name` are all read), and the shape of Cursor's `Grep` input.
Cursor runs a plugin hook from the plugin's own folder, so the hook takes the workspace from
the payload (`cwd`, else `workspace_roots`, else `CURSOR_PROJECT_DIR`) and never from the folder
it runs in.

## For maintainers

Everything the server serves is under `src/`, the only folder the Docker image copies:

| What | Source of truth | Copies |
|---|---|---|
| Skills | `src/mcp_server/builtin_skills/<name>/` | `packaging/claude-plugin/celmis-code/skills/` |
| Hook script | `src/client_plugins/assets/celmis_hook.py` | `packaging/claude-plugin/celmis-code/hooks/` |
| Subagent | `src/client_plugins/assets/celmis-explore.md` | `packaging/claude-plugin/celmis-code/agents/` |
| Manifests, `mcp.json`, hooks files | `src/client_plugins/builder.py` | none: built per instance |

Claude Code installs from the repository, so it needs the copies. Edit a source, then:

```bash
python packaging/build_plugins.py --sync    # writes the copies
python packaging/build_plugins.py --check   # CI: exit 1 when a copy differs from its source
```

`--check` also fails for a skill folder that is in the plugin but not in the source. The
tests for all of this are in `tests/client_plugins/`.
