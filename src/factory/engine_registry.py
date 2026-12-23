"""Which :class:`~src.factory.engines.Engine` runs a claim, and how it reaches its model.

THE REGISTRY
------------
:func:`engine_for` refuses through :func:`src.factory.engines.check` first, so a
combination the vendor terms table refuses (a subscription on the server,
a Codex or Gemini CLI subscription anywhere) never gets as far as an engine.
On the server Claude Code runs through ACP (``claude-agent-acp``, the Agent
SDK, on an API key only: the server takes no subscription), in the run's own
engine container. On a developer's machine it keeps its own path (``claude
-p``, signed in by the developer), because the adapter is not used for
subscriptions (design §15.5); asking for it there raises :class:`NotAnAcpEngine`.

THE MODEL SOURCE
----------------
On the server, and wherever the source is API_KEY or LOCAL_MODEL through
Celmis, the engine does not hold a real key: it gets the LiteLLM proxy's URL and
a per-run virtual key (design §5.3), through its environment and, where the
engine cannot take a custom endpoint from the environment alone, a config file
under the run's own HOME. :func:`model_setup` returns both; :func:`engine_env`
builds the engine's whole environment from an allowlist (never the runner's
own environment). A SUBSCRIPTION (local only) gets nothing from here: the
developer's own program signs itself in.

What each engine reads, checked 2026-12-21/22. "verified" = the vendor's docs say
so (or its code on the default branch, marked "source"); everything under
TO VERIFY ON THE STAND is an assumption until a run on the stand shows it.

The SERVER engines (src.factory.engine_image.IMAGE_ENGINES) are set up by
their environment alone: only the environment crosses into the run's engine
container (its HOME is the container's own tmpfs), so a setup with files is
not started there (src/factory/runner_work.py). The endpoint is the model
forwarder's root; the key is the run's own LiteLLM key, allowed one model.

Claude Code — ``claude-agent-acp`` (the Agent SDK; the server's default engine)
    sets      ANTHROPIC_BASE_URL=<forwarder root, no /v1>, ANTHROPIC_API_KEY=<run key>;
              ANTHROPIC_MODEL, ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL,
              ANTHROPIC_SMALL_FAST_MODEL and CLAUDE_CODE_SUBAGENT_MODEL all = the run's
              model (the key allows that one deployment, so every slot asks for it);
              CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC, DISABLE_TELEMETRY,
              DISABLE_ERROR_REPORTING, DISABLE_AUTOUPDATER = 1 (the image sets them too);
              CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1 (a gateway in between)
    verified  code.claude.com/docs/en/llm-gateway (ANTHROPIC_BASE_URL with the
              Anthropic Messages format, x-api-key from ANTHROPIC_API_KEY) and the
              model-configuration variables (code.claude.com/docs/en/model-config).
              A model on another provider goes through LiteLLM's Anthropic-format
              route (/v1/messages, which LiteLLM serves for every provider it
              translates to), the one the forwarder passes
    TO VERIFY ON THE STAND  the names against the pinned adapter
              (scripts/engine_nightcheck.py), and a non-Anthropic model's tool calls
              through LiteLLM's /v1/messages translation

OpenCode — ``opencode acp`` (V2; spawns ``opencode serve`` with the env it got, source)
    sets      OPENCODE_CONFIG_CONTENT: a provider ``celmis`` of its own on
              ``@ai-sdk/openai-compatible`` (bundled with opencode, nothing is
              downloaded) with ``baseURL`` = <forwarder>/v1 and ``apiKey`` = the run
              key, the run's one model, ``model`` and ``small_model`` = celmis/<model>,
              ``enabled_providers`` = [celmis], no autoupdate, no sharing
    verified  custom providers through ``@ai-sdk/openai-compatible`` with
              options.baseURL / options.apiKey and ``models``, opencode.ai/docs/providers;
              OPENCODE_CONFIG_CONTENT is read (V1 docs; V2 source)
    TO VERIFY ON THE STAND  ``enabled_providers`` and ``small_model`` in V2

Codex — ``codex-acp`` (now agentclientprotocol/codex-acp) → ``codex app-server``
    sets      $CODEX_HOME/config.toml: model_provider="litellm", [model_providers.litellm]
              base_url=<proxy>/v1, env_key="LITELLM_API_KEY", wire_api="responses";
              env CODEX_HOME, MODEL_PROVIDER=litellm, LITELLM_API_KEY=<virtual key>
    verified  model_providers / base_url / env_key / wire_api (learn.chatgpt.com config
              reference); "responses" is the only wire_api left (source); codex-acp honours
              MODEL_PROVIDER and CODEX_HOME (its README). Codex reads NO OPENAI_BASE_URL
              for inference (source), so the endpoint has to be in the file.
    TO VERIFY ON THE STAND  LiteLLM's /v1/responses with Codex's tool calls

Gemini CLI — ``gemini --acp``
    sets      GEMINI_API_KEY=<virtual key>, GOOGLE_GEMINI_BASE_URL=<proxy root, no path>,
              GEMINI_MODEL, GEMINI_CLI_HOME=<run HOME> (so no cached sign-in choice wins)
    verified  github.com/google-gemini/gemini-cli docs/reference/configuration.md; the base
              URL alone selects the gateway auth type and must be HTTPS unless localhost /
              127.0.0.1 / [::1] (source), so a plain ``http://llm-proxy:4000`` is refused
              here up front; LiteLLM documents the same recipe
              (docs.litellm.ai/docs/tutorials/litellm_gemini_cli)
    TO VERIFY ON THE STAND  nothing beyond giving the proxy TLS

Antigravity CLI — ``agy acp``
    sets      GEMINI_API_KEY=<virtual key>, GOOGLE_GEMINI_BASE_URL=<proxy root>;
              $HOME/.gemini/antigravity-cli/settings.json {"modelProvider": "gemini"}
    verified  antigravity.google/docs/cli/install: the key works only with that setting;
              GOOGLE_GEMINI_BASE_URL sends model requests to a Gemini-compatible endpoint;
              ACP's API-key method reads GEMINI_API_KEY (antigravity.google/docs/ide/
              extensions/acp)
    TO VERIFY ON THE STAND  that ACP mode honours the base URL; whether Gemini CLI's HTTPS
              rule applies; how to pick the model

Grok Build — ``grok agent stdio``
    sets      $GROK_HOME/config.toml [model.litellm] model, base_url=<proxy>/v1,
              env_key="LITELLM_API_KEY", api_backend="chat_completions";
              env GROK_HOME, GROK_DEFAULT_MODEL=litellm, LITELLM_API_KEY=<virtual key>
    verified  docs.grok.com/build/settings/reference: [model.<id>] with base_url / env_key /
              api_backend, GROK_HOME, GROK_DEFAULT_MODEL
    TO VERIFY ON THE STAND  that ACP mode reads the config file, and that
              GROK_DEFAULT_MODEL takes the [model.<id>] id
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from src.agent.cli_env import BASE_KEEP
from src.factory.acp_engine import AcpEngine
from src.factory.engines import EngineNotAllowed, Launch, ModelSource, check
from src.factory.protocol import Placement


class NotAnAcpEngine(LookupError):
    """The engine exists but does not run through ACP (Claude Code)."""


def engine_for(name: str, placement: Placement | str, source: ModelSource | str,
               **options: Any) -> AcpEngine:
    """The engine for ``name`` at ``placement`` on ``source``; refused through
    :func:`~src.factory.engines.check` first. ``options`` go to :class:`AcpEngine`
    (``permissions``, ``commands``, ``prompt``, timeouts)."""
    spec = check(name, placement, source)
    if spec.launch[Placement(placement)] is not Launch.ACP:
        raise NotAnAcpEngine(
            f"{spec.title} keeps its own path (src/agent/runner.py), not ACP")
    return AcpEngine(spec, **options)


# ─── model source → environment ──────────────────────────────────────


@dataclass(frozen=True)
class ModelEndpoint:
    """Where the engine's model requests go: the LiteLLM proxy, a per-run key."""

    #: The proxy's root, e.g. ``https://llm-proxy:4000`` (no ``/v1``).
    base_url: str
    #: The per-run virtual key (budget and expiry live in the proxy).
    key: str
    model: str = ""

    def __post_init__(self) -> None:
        parts = urlsplit(self.base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("the proxy URL is http(s)://host[:port]")
        if not self.key:
            raise ValueError("a per-run virtual key is required")

    @property
    def root(self) -> str:
        return self.base_url.rstrip("/")

    @property
    def v1(self) -> str:
        return self.root if self.root.endswith("/v1") else self.root + "/v1"


@dataclass(frozen=True)
class EngineSetup:
    #: Variables for the engine's environment (on top of :func:`engine_env`'s base).
    env: dict[str, str] = field(default_factory=dict)
    #: Files to write under the run's HOME before start: relative path → text.
    files: dict[str, str] = field(default_factory=dict)


def model_setup(engine: str, placement: Placement | str, source: ModelSource | str,
                endpoint: ModelEndpoint | None, home: Path) -> EngineSetup:
    """How ``engine`` reaches its model for this run. Refuses through
    :func:`check` first, like :func:`engine_for`."""
    spec = check(engine, placement, source)
    where, what = Placement(placement), ModelSource(source)
    if spec.launch[where] is not Launch.ACP:
        raise NotAnAcpEngine(f"{spec.title} keeps its own path, not ACP")
    if what is ModelSource.SUBSCRIPTION:
        # The developer's own program, signed in by the developer. Nothing from us.
        return EngineSetup()
    if endpoint is None:
        if where is Placement.SERVER:
            raise EngineNotAllowed(
                "on the server an engine reaches its model only through the proxy")
        # Local, the developer's own key and configuration.
        return EngineSetup()
    return _SETUPS[engine](endpoint, home)


#: The model slots of Claude Code, all set to the run's one model.
CLAUDE_CODE_MODEL_VARS: tuple[str, ...] = (
    "ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")
#: What Claude Code is told not to reach for besides its model.
CLAUDE_CODE_QUIET: dict[str, str] = {
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_TELEMETRY": "1",
    "DISABLE_ERROR_REPORTING": "1", "DISABLE_AUTOUPDATER": "1",
    "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1"}
#: OpenCode's provider id for the forwarder.
OPENCODE_PROVIDER = "celmis"


def _claude_code(ep: ModelEndpoint, home: Path) -> EngineSetup:
    if not ep.model:
        raise EngineNotAllowed("Claude Code through the forwarder needs the run's model name")
    env = {"ANTHROPIC_BASE_URL": ep.root, "ANTHROPIC_API_KEY": ep.key, **CLAUDE_CODE_QUIET}
    env.update(dict.fromkeys(CLAUDE_CODE_MODEL_VARS, ep.model))
    return EngineSetup(env=env)


def _opencode(ep: ModelEndpoint, home: Path) -> EngineSetup:
    if not ep.model:
        raise EngineNotAllowed("OpenCode through the forwarder needs the run's model name")
    model = f"{OPENCODE_PROVIDER}/{ep.model}"
    config = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {OPENCODE_PROVIDER: {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Celmis model forwarder",
            "options": {"baseURL": ep.v1, "apiKey": ep.key},
            "models": {ep.model: {"name": ep.model}},
        }},
        "enabled_providers": [OPENCODE_PROVIDER],
        "model": model,
        "small_model": model,
        "autoupdate": False,
        "share": "disabled",
        # No command runs in the agent's container, and no fetch leaves it:
        # OpenCode's own shell and web tools are refused there.
        "permission": {"bash": "deny", "webfetch": "deny"},
    }
    return EngineSetup(env={"OPENCODE_CONFIG_CONTENT": json.dumps(config)})


def _codex(ep: ModelEndpoint, home: Path) -> EngineSetup:
    lines = []
    if ep.model:
        lines.append(f"model = {_toml(ep.model)}")
    lines += [
        'model_provider = "litellm"',
        "",
        "[model_providers.litellm]",
        'name = "Celmis LiteLLM proxy"',
        f"base_url = {_toml(ep.v1)}",
        'env_key = "LITELLM_API_KEY"',
        'wire_api = "responses"',
        "",
    ]
    return EngineSetup(
        env={"CODEX_HOME": str(home / ".codex"), "MODEL_PROVIDER": "litellm",
             "LITELLM_API_KEY": ep.key},
        files={".codex/config.toml": "\n".join(lines)})


def _gemini_cli(ep: ModelEndpoint, home: Path) -> EngineSetup:
    parts = urlsplit(ep.root)
    if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise EngineNotAllowed(
            "Gemini CLI refuses a plain-http endpoint other than localhost: give the "
            "proxy TLS for it")
    env = {"GEMINI_API_KEY": ep.key, "GOOGLE_GEMINI_BASE_URL": ep.root,
           "GEMINI_CLI_HOME": str(home)}
    if ep.model:
        env["GEMINI_MODEL"] = ep.model
    return EngineSetup(env=env)


def _antigravity(ep: ModelEndpoint, home: Path) -> EngineSetup:
    return EngineSetup(
        env={"GEMINI_API_KEY": ep.key, "GOOGLE_GEMINI_BASE_URL": ep.root},
        files={".gemini/antigravity-cli/settings.json":
               json.dumps({"modelProvider": "gemini"}, indent=2) + "\n"})


def _grok_build(ep: ModelEndpoint, home: Path) -> EngineSetup:
    lines = [
        "[model.litellm]",
        f"model = {_toml(ep.model or 'default')}",
        f"base_url = {_toml(ep.v1)}",
        'env_key = "LITELLM_API_KEY"',
        'api_backend = "chat_completions"',
        "",
    ]
    return EngineSetup(
        env={"GROK_HOME": str(home / ".grok"), "GROK_DEFAULT_MODEL": "litellm",
             "LITELLM_API_KEY": ep.key},
        files={".grok/config.toml": "\n".join(lines)})


_SETUPS = {
    "claude-code": _claude_code,
    "opencode": _opencode,
    "codex": _codex,
    "gemini-cli": _gemini_cli,
    "antigravity": _antigravity,
    "grok-build": _grok_build,
}


def _toml(value: str) -> str:
    # A TOML basic string accepts JSON's escapes for everything json.dumps emits
    # with ensure_ascii.
    return json.dumps(value, ensure_ascii=True)


def engine_env(home: Path, setup: EngineSetup, *,
               source: Mapping[str, str] | None = None) -> dict[str, str]:
    """The engine's WHOLE environment: the base allowlist of
    :mod:`src.agent.cli_env` taken from ``source`` (default: this process),
    ``HOME``, and the setup's variables. Nothing else from the runner."""
    source = os.environ if source is None else source
    env = {k: v for k, v in source.items() if k in BASE_KEEP or k.startswith("LC_")}
    env["HOME"] = str(home)
    env.update(setup.env)
    return env


def write_setup_files(home: Path, setup: EngineSetup) -> None:
    """Write the setup's files under ``home`` (owner-only)."""
    for rel, text in setup.files.items():
        path = PurePosixPath(rel)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"not a path under HOME: {rel}")
        target = home.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)


__all__ = [
    "CLAUDE_CODE_MODEL_VARS",
    "OPENCODE_PROVIDER",
    "EngineSetup",
    "ModelEndpoint",
    "NotAnAcpEngine",
    "engine_env",
    "engine_for",
    "model_setup",
    "write_setup_files",
]

