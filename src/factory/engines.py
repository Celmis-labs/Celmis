"""Agent engines, and where each may use which model source (design §5.4, §16.1).

Two independent axes. The ENGINE is the agent program (Claude Code, Codex,
Antigravity, Gemini CLI, Grok Build, OpenCode). The MODEL SOURCE is whose
model access pays for it: the developer's own vendor subscription, an API key,
or a local model behind LiteLLM.

The table :data:`ENGINES` is the product's reading of each vendor's terms, and
it is enforced, not advisory: :func:`check` refuses a combination before a run
is queued. Two rules hold for every engine, whatever its vendor allows:

  * a vendor SUBSCRIPTION is used only on the developer's own machine, by the
    vendor's own unmodified program signed in by the developer; never on the
    server, never through a token Celmis stores;
  * where a vendor's terms for third-party use are not confirmed, the engine
    runs on an API key only, until they are.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from src.factory.engine_image import CLAUDE_CODE_ACP_COMMAND, OPENCODE_ACP_COMMAND
from src.factory.protocol import Claim, Event, ModelSource, Placement


class Launch(StrEnum):
    CLAUDE_SDK = "claude_sdk"   # claude-agent-sdk in-process (the agent path; no factory engine)
    CLAUDE_CLI = "claude_cli"   # local: `claude -p --output-format stream-json`
    ACP = "acp"                 # Agent Client Protocol over stdio


@dataclass(frozen=True)
class EngineSpec:
    name: str
    title: str
    #: How it is started, per placement. A placement absent here is not offered.
    launch: dict[Placement, Launch]
    #: The command for ACP engines (argv[0] and its fixed arguments).
    acp_command: tuple[str, ...] = ()
    #: Model sources per placement.
    sources: dict[Placement, frozenset[ModelSource]] = field(default_factory=dict)
    #: Why this engine runs on no subscription of its vendor's, or on which
    #: one it does. Shown only when a SUBSCRIPTION is refused on the
    #: developer's own machine; every other refusal has its own reason.
    terms_note: str = ""


L, S = Placement.LOCAL, Placement.SERVER
SUB, KEY, LOCAL_MODEL = ModelSource.SUBSCRIPTION, ModelSource.API_KEY, ModelSource.LOCAL_MODEL

ENGINES: dict[str, EngineSpec] = {
    spec.name: spec
    for spec in (
        EngineSpec(
            name="claude-code", title="Claude Code",
            launch={L: Launch.CLAUDE_CLI, S: Launch.ACP}, acp_command=CLAUDE_CODE_ACP_COMMAND,
            sources={L: frozenset({SUB, KEY}), S: frozenset({KEY})},
            terms_note=(
                "Your own unmodified claude, signed in by you, on your machine. On "
                "the server Celmis runs Claude Code through Anthropic's ACP adapter, "
                "which is built on the Agent SDK, in the run's own container; the "
                "Agent SDK runs on an API key (the workspace's, behind a key made for "
                "the run alone), never on a Claude subscription."),
        ),
        EngineSpec(
            name="antigravity", title="Antigravity CLI",
            launch={L: Launch.ACP, S: Launch.ACP}, acp_command=("agy", "acp"),
            sources={L: frozenset({SUB, KEY}), S: frozenset({KEY})},
            terms_note="Antigravity, signed in by you, on your machine.",
        ),
        EngineSpec(
            name="gemini-cli", title="Gemini CLI",
            launch={L: Launch.ACP, S: Launch.ACP}, acp_command=("gemini", "--acp"),
            sources={L: frozenset({KEY}), S: frozenset({KEY})},
            terms_note=(
                "Gemini CLI no longer serves consumer Google sign-in; use an API "
                "key, or Antigravity for a Google subscription."),
        ),
        EngineSpec(
            name="codex", title="Codex",
            launch={L: Launch.ACP, S: Launch.ACP}, acp_command=("codex-acp",),
            sources={L: frozenset({KEY}), S: frozenset({KEY})},
            terms_note=(
                "ChatGPT sign-in for a paid third-party product is not confirmed; "
                "an OpenAI API key only."),
        ),
        EngineSpec(
            name="grok-build", title="Grok Build",
            launch={L: Launch.ACP, S: Launch.ACP}, acp_command=("grok", "agent", "stdio"),
            sources={L: frozenset({SUB, KEY}), S: frozenset({KEY})},
            terms_note="Grok Build, signed in by you, on your machine.",
        ),
        EngineSpec(
            name="opencode", title="OpenCode",
            launch={L: Launch.ACP, S: Launch.ACP}, acp_command=OPENCODE_ACP_COMMAND,
            sources={L: frozenset({KEY, LOCAL_MODEL}), S: frozenset({KEY, LOCAL_MODEL})},
            terms_note="No subscription of its own: an API key or a local model.",
        ),
    )
}


class EngineNotAllowed(ValueError):
    """This engine may not run here on this model source. The message says why."""


#: The reason for every server + subscription cell, whatever the engine.
SERVER_NEVER_SUBSCRIPTION = (
    "A subscription is used only on your own machine, in the vendor's own program "
    "signed in by you. A server runner uses an API key or a local model.")


def _local_model_engines() -> str:
    names = [s.title for s in ENGINES.values()
             if any(LOCAL_MODEL in sources for sources in s.sources.values())]
    return ", ".join(names) or "none"


def check(engine: str, placement: Placement | str, source: ModelSource | str) -> EngineSpec:
    """The spec, if ``engine`` may run at ``placement`` on ``source``; else
    EngineNotAllowed, whose message gives the reason for that refused cell."""
    spec = ENGINES.get(engine)
    if spec is None:
        raise EngineNotAllowed(f"unknown engine {engine!r}")
    try:
        where = Placement(placement)
    except ValueError:
        raise EngineNotAllowed(f"unknown placement {placement!r}") from None
    try:
        what = ModelSource(source)
    except ValueError:
        raise EngineNotAllowed(f"unknown model source {source!r}") from None
    if where not in spec.launch:
        raise EngineNotAllowed(f"{spec.title} does not run on a {where} runner")
    if what in spec.sources.get(where, frozenset()):
        return spec
    if what is SUB and where is S:
        raise EngineNotAllowed(f"{spec.title} on the server: {SERVER_NEVER_SUBSCRIPTION}")
    if what is SUB:
        raise EngineNotAllowed(f"{spec.title} does not run on a subscription. {spec.terms_note}")
    if what is LOCAL_MODEL:
        raise EngineNotAllowed(
            f"{spec.title} does not run on a local model; these do: {_local_model_engines()}")
    raise EngineNotAllowed(f"{spec.title} on a {where} runner cannot use {what}")


# ─── the runtime contract ────────────────────────────────────────────


@dataclass(frozen=True)
class EngineStart:
    claim: Claim
    workdir: Path
    #: The whole environment the engine process gets: built with
    #: src.agent.cli_env-style allowlisting, never the runner's own.
    env: dict[str, str]
    model: str = ""


@runtime_checkable
class EngineSession(Protocol):
    def events(self) -> AsyncIterator[Event]:
        """Normalised events, in order, until the engine stops."""
        ...

    async def answer(self, text: str) -> None:
        """A person's reply to a QUESTION or PERMISSION event."""
        ...

    async def stop(self) -> None:
        """Stop now. Idempotent."""
        ...


@runtime_checkable
class Engine(Protocol):
    name: str

    async def start(self, start: EngineStart) -> EngineSession: ...


__all__ = [
    "ENGINES",
    "Engine",
    "EngineNotAllowed",
    "EngineSession",
    "EngineSpec",
    "EngineStart",
    "SERVER_NEVER_SUBSCRIPTION",
    "Launch",
    "ModelSource",
    "check",
]
