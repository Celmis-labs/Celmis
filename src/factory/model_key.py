"""The model key of one run (design §17.4 items 4, 5, 7). The sibling of
:mod:`src.factory.run_token`, for the model instead of the code index.

A SERVER run on an API key never holds a provider key. With its claim it gets

    model_base_url  the model forwarder (src/factory_forwarder), the only place
                    the engine's container may send model requests; it passes
                    two routes on to LiteLLM and nothing else
    model_key       a LiteLLM virtual key made for this run alone
                    (src/llm/run_keys.py): ``models`` = the run's one
                    deployment, ``max_budget`` = the run's budget,
                    ``duration`` = the claim's deadline, alias
                    ``celmis-run-<run id>``, the workspace's LiteLLM team
    model           the deployment's name, which the engine asks for

The deployment behind the key holds the WORKSPACE's own provider key for the
workspace's agent model (Settings → LLM, the ``agent`` profile): its stored
key, never the operator's environment key, which a multi-organisation
installation shares between organisations (§17.4 item 7). Any provider LiteLLM
speaks to is taken (Anthropic, OpenAI, Gemini, Mistral, Groq, Qwen through
DashScope, Kimi through Moonshot, …), and so is a workspace's own LiteLLM
proxy: then the deployment is ``litellm_proxy/<model>`` at the proxy's
address (re-checked by :func:`src.llm.litellm_proxy.require_api_base` when the
key is minted) with the workspace's virtual key behind it. Both engines take
every one of them: Claude Code speaks Anthropic Messages to the forwarder,
which LiteLLM serves for every provider by translating (its ``/v1/messages``),
and OpenCode speaks OpenAI chat completions.

Any OpenAI-compatible server (``openai_compatible``: the profile's base URL,
a hosted one or Ollama, vLLM, LM Studio on the operator's network) is the
deployment ``openai/<model>`` at that address (design §17.5, D17). The address
is resolved when the key is minted: a public https one is taken as it is; one
that resolves to a private address, or is plain http, only when the operator
lists its host in :data:`ENV_MODEL_HOSTS` (never link-local, multicast or
unspecified). Its key is the workspace's stored one, else the keyless
sentinel a local server ignores. A run whose model source is ``local_model``
(OpenCode on a local model, shown with the quality note) needs exactly such a
profile (:data:`NOT_LOCAL`).

A workspace without its own key gets no run key, and its server runs are
cancelled with :data:`NO_OWN_KEY`. So are server runs on an instance without the LiteLLM
gateway or without a forwarder, and a run with no budget: a definite "no"
that configuration, not a retry, changes.

Also refused, as definite: a forwarder address that is not
``http(s)://host[:port]`` (:data:`BAD_FORWARDER`), an engine the forwarder
does not serve (:data:`ENGINE_NOT_SERVED`: it passes Anthropic Messages and
OpenAI chat completions, nothing else), and a LiteLLM that is not known to
sign in to Postgres as a role of its own (:data:`NO_LITELLM_ROLE`): the proxy
parses what the agent writes, and as the main role a flaw in it would be the
whole database (design §17.4 item 5).

The key is deleted when the run ends (a result, a cancel, the lease sweeper,
a revoked runner or a revoked access: :func:`forget_run_keys`, after the
commit, whenever the gateway is configured) and replaced when a lost claim
answer is delivered again; LiteLLM refuses it at its deadline whatever
happens here. What a deletion missed (the proxy was down, the run's task was
deleted), :func:`sweep_orphans` finds from LiteLLM's side: a run deployment
whose run is finished or gone. The key itself exists only in the claim's
answer: not in the run row, not in an event, not in a log line (``repr``
leaves it out too).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

ENV_FORWARDER = "CELMIS_FACTORY_FORWARDER_URL"
#: The workspace's profile whose provider and model a server run uses.
SURFACE = "agent"
#: Any OpenAI-compatible server, at the agent profile's base URL.
OPENAI_COMPATIBLE = "openai_compatible"
#: The operator's list of model hosts (comma-separated, exact host or a
#: subdomain of one) that a server run may reach on a private address or over
#: plain http: Ollama, vLLM, LM Studio on the operator's network.
ENV_MODEL_HOSTS = "CELMIS_FACTORY_MODEL_HOSTS"
#: A workspace's own LiteLLM proxy: its key and address are one credential.
WORKSPACE_PROXY = "litellm"
CLAUDE_CODE = "claude-code"

NO_GATEWAY = ("the instance has no LiteLLM gateway (LITELLM_PROXY_URL, LITELLM_MASTER_KEY): "
              "a server run reaches its model only through it")
NO_FORWARDER = (f"the instance has no model forwarder for server runs ({ENV_FORWARDER}, the "
                "factory-forwarder service)")
NO_BUDGET = "the run has no budget, so its model key could spend nothing"
NO_OWN_KEY = ("the workspace has no {provider} key of its own: a server run is never paid for "
              "with the instance's shared key. A workspace admin adds one on the Connections "
              "page")
NOT_LOCAL = ("the run is set to a local model, but the workspace's agent profile is on "
             "{provider}; give the agent profile an OpenAI-compatible server (its base URL) on "
             "the LLM settings page, or set the factory's engine to an API key")
NO_BASE_URL = ("the workspace's agent profile is an OpenAI-compatible server with no base URL; "
               "a workspace admin sets it on the LLM settings page")
BAD_MODEL_HOST = ("the agent profile's server {host} is not one a server run may reach: {why}. "
                  f"The operator lists a private or plain-http model host in {ENV_MODEL_HOSTS}")
NO_PROXY_ADDRESS = ("the workspace's LiteLLM proxy has no address and key stored; a workspace "
                    "admin connects it on the LLM settings page")
BAD_PROXY_ADDRESS = "the workspace's LiteLLM proxy is not an address a server run may use: {why}"
NO_MODEL = "the workspace's agent profile names no model"
BAD_FORWARDER = (f"{ENV_FORWARDER} is not the model forwarder's root: http(s)://host[:port], no "
                 "path (no /v1), no credentials, query or fragment")
#: Engines whose API the forwarder passes: Anthropic Messages (Claude Code),
#: OpenAI chat completions (OpenCode, Grok Build).
SERVED_ENGINES = frozenset({"claude-code", "opencode", "grok-build"})
ENGINE_NOT_SERVED = ("{engine} on the server needs an API the model forwarder does not pass (it "
                     "passes Anthropic Messages and OpenAI chat completions): run it on a laptop, "
                     "or pick Claude Code, OpenCode or Grok Build")
#: The Postgres URL LiteLLM itself signs in with, as compose gives it to the
#: proxy (its DATABASE_URL) and, by the same YAML anchor, to the api: what the
#: api can see of the role the proxy really uses. The proxy's own role is
#: ``litellm`` with the password LITELLM_DB_PASSWORD (litellm-init makes it).
ENV_LITELLM_DATABASE_URL = "LITELLM_DATABASE_URL"
#: Role names that are never the proxy's own: the bootstrap superuser.
_NOT_OWN_ROLES = frozenset({"postgres"})
NO_LITELLM_ROLE = ("LiteLLM does not sign in to Postgres as a role of its own (LITELLM_DATABASE_URL, "
                   "the proxy's DATABASE_URL, names neither POSTGRES_USER nor postgres and has a "
                   "password of its own, LITELLM_DB_PASSWORD, not POSTGRES_PASSWORD): server "
                   "runs hand it what the agent writes, so it may not be able to sign in as the "
                   "main role")
#: Shorter than this is not a generated password (init-env.sh makes 48 hex).
_MIN_PASSWORD = 16
#: A run deployment of a run that is still pending is left alone this long
#: after it was minted (a claim may be minting it right now).
ORPHAN_GRACE = timedelta(minutes=10)


class Unsure(Exception):
    """Something the decision needs could not be read just now."""


class KeyDenied(Exception):
    """A definite no, with the reason a person can act on."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Upstream:
    provider: str
    #: Provider-qualified (``anthropic/claude-…``, ``litellm_proxy/<alias>``).
    model: str
    key: str = field(repr=False)
    #: The workspace's own LiteLLM proxy's root; None for a provider LiteLLM
    #: knows the address of.
    api_base: str | None = None


@dataclass(frozen=True)
class RunKey:
    base_url: str
    key: str = field(repr=False)
    model: str = ""
    expires_at: datetime | None = None

    def claim_fields(self) -> dict[str, str]:
        return {"model_base_url": self.base_url, "model_key": self.key, "model": self.model}


def needed(run) -> bool:  # noqa: ANN001
    """Whether ``run`` gets a model key with its claim: a server run on an API
    key or on a local model through the proxy; a VERIFY run starts no agent,
    so it gets none."""
    return (run.placement == "server" and run.model_source in ("api_key", "local_model")
            and run.stage != "verify")


def forwarder_url() -> str:
    """The forwarder's root as engine containers reach it, or ""."""
    return (os.environ.get(ENV_FORWARDER) or "").strip().rstrip("/")


def configured() -> bool:
    """The gateway and the forwarder are both configured: run keys can be made."""
    from src.llm.gateway import is_enabled

    return is_enabled() and bool(forwarder_url())


def forwarder_problem(url: str) -> str | None:
    """Why ``url`` is not a forwarder root an engine can be given, or None."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return BAD_FORWARDER
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or parts.path not in ("", "/")
            or (port is not None and not 0 < port < 65536)):
        return BAD_FORWARDER
    return None


def _url(value: str):  # noqa: ANN202
    try:
        from sqlalchemy.engine import make_url

        return make_url(value) if value else None
    except Exception:  # noqa: BLE001 — no URL: nothing to compare with
        return None


def _main_db_role() -> tuple[str, str]:
    """The main role's name and password: POSTGRES_USER / POSTGRES_PASSWORD,
    else the api's own DATABASE_URL's."""
    url = _url(os.environ.get("DATABASE_URL") or "")
    user = os.environ.get("POSTGRES_USER") or (url.username if url is not None else "") or ""
    password = (os.environ.get("POSTGRES_PASSWORD")
                or (url.password if url is not None else "") or "")
    return str(user), str(password)


def litellm_role_problem() -> str | None:
    """Why LiteLLM is not known to sign in to Postgres as a role of its own,
    or None. Read from the URL the proxy itself is given
    (:data:`ENV_LITELLM_DATABASE_URL`), not from a variable that could be set
    while the proxy still signs in as the main role: its user must be neither
    the main role nor ``postgres``, and its password a generated one that is
    not the main role's."""
    url = _url(os.environ.get(ENV_LITELLM_DATABASE_URL) or "")
    if url is None or not url.username:
        return NO_LITELLM_ROLE
    main_user, main_password = _main_db_role()
    password = str(url.password or "")
    if (url.username in _NOT_OWN_ROLES or url.username == main_user
            or len(password) < _MIN_PASSWORD or password == main_password):
        return NO_LITELLM_ROLE
    return None


def alias(run_id: str) -> str:
    return f"celmis-run-{run_id}"


_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def deployment(run_id: str, model: str) -> str:
    """The run's deployment name: the bare model first, so an engine that
    reads capabilities from the model's name still recognises it, then the
    run, so no two runs (and no two workspaces) ever share a deployment."""
    bare = _UNSAFE.sub("-", model.rsplit("/", 1)[-1]).strip("-")[:80] or "model"
    return f"{bare}--{alias(run_id)}"


def _stored_key(provider: str, workspace_id: str) -> str | None:
    from src.llm.keys import LLMCredentialError, resolve_api_key

    names = ("google", "gemini") if provider in ("google", "gemini") else (provider,)
    for name in names:
        try:
            return resolve_api_key(name, workspace_id=workspace_id, env_fallback=False)
        except LLMCredentialError as exc:
            if "corrupted" in str(exc):
                raise KeyDenied(f"the workspace's {provider} key could not be read; re-add it "
                                "on the Connections page") from None
            continue
        except Exception as exc:  # noqa: BLE001 — the store could not be read just now
            logger.warning("factory_model_key_store_unreadable ws=%s err=%s", workspace_id,
                           type(exc).__name__)
            raise Unsure("the workspace's keys could not be read") from None
    return None


def upstream(run) -> Upstream:  # noqa: ANN001
    """What the run's key stands for: the workspace's agent model and its own
    stored key. :class:`KeyDenied` with the reason, or :class:`Unsure`."""
    from src.llm.gateway import is_enabled, qualify_model
    from src.llm.profiles import resolve_profile

    if not is_enabled():
        raise KeyDenied(NO_GATEWAY)
    if not forwarder_url():
        raise KeyDenied(NO_FORWARDER)
    if (problem := forwarder_problem(forwarder_url())) is not None:
        raise KeyDenied(problem)
    if (problem := litellm_role_problem()) is not None:
        raise KeyDenied(problem)
    if run.engine not in SERVED_ENGINES:
        raise KeyDenied(ENGINE_NOT_SERVED.format(engine=run.engine))
    if not float(run.budget_usd or 0) > 0:
        raise KeyDenied(NO_BUDGET)
    try:
        profile = resolve_profile(SURFACE, run.workspace_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("factory_model_profile_unreadable ws=%s err=%s", run.workspace_id,
                       type(exc).__name__)
        raise Unsure("the workspace's agent profile could not be read") from None
    provider = (profile.provider or "").lower()
    if run.model_source == "local_model" and provider != OPENAI_COMPATIBLE:
        raise KeyDenied(NOT_LOCAL.format(provider=provider))
    if not (profile.model or "").strip():
        raise KeyDenied(NO_MODEL)
    if provider == OPENAI_COMPATIBLE:
        if not profile.api_base:
            raise KeyDenied(NO_BASE_URL)
        from src.llm.keys import LOCAL_NO_KEY

        # Always prefixed, as the chat path does (Profile.litellm_model): a
        # served model's own name often has a slash in it (Qwen/Qwen3-Coder).
        return Upstream(provider=provider, model=f"openai/{profile.model.strip()}",
                        key=_stored_key(provider, run.workspace_id) or LOCAL_NO_KEY,
                        api_base=profile.api_base)
    if provider == WORKSPACE_PROXY:
        endpoint = _workspace_proxy(run.workspace_id)
        return Upstream(provider=provider, model=qualify_model(provider, profile.model),
                        key=endpoint.api_key, api_base=endpoint.base_url)
    key = _stored_key(provider, run.workspace_id)
    if not key:
        raise KeyDenied(NO_OWN_KEY.format(provider=provider))
    return Upstream(provider=provider, model=qualify_model(provider, profile.model),
                    key=key)


def _workspace_proxy(workspace_id: str):  # noqa: ANN202
    """The workspace's own LiteLLM proxy (address and key), or KeyDenied."""
    from src.llm.litellm_proxy import resolve_endpoint

    try:
        endpoint = resolve_endpoint(workspace_id)
    except Exception as exc:  # noqa: BLE001 — the store could not be read just now
        logger.warning("factory_model_proxy_unreadable ws=%s err=%s", workspace_id,
                       type(exc).__name__)
        raise Unsure("the workspace's LiteLLM proxy could not be read") from None
    if endpoint is None or not endpoint.base_url or not endpoint.api_key:
        raise KeyDenied(NO_PROXY_ADDRESS)
    return endpoint


def _check_proxy_address(api_base: str) -> str:
    """The proxy's root, re-checked now (it is resolved again: an address
    that turned private since it was saved is refused)."""
    from src.llm.litellm_proxy import LiteLLMProxyError, require_api_base

    try:
        return require_api_base(api_base)
    except LiteLLMProxyError as exc:
        if isinstance(exc.__cause__, OSError):
            raise Unsure("the workspace's LiteLLM proxy's host could not be resolved") from None
        raise KeyDenied(BAD_PROXY_ADDRESS.format(why=exc)) from None


def _model_hosts() -> list[str]:
    return [h.strip().lower() for h in (os.environ.get(ENV_MODEL_HOSTS) or "").split(",")
            if h.strip()]


def _check_model_server(api_base: str) -> str:
    """An OpenAI-compatible server's address, resolved now: https to public
    addresses, or a host the operator listed (which may be private or plain
    http, never link-local, multicast or unspecified)."""
    from src.llm.litellm_proxy import _resolve, address_is_blocked
    from src.security.egress import host_is_allowed

    try:
        parts = urlsplit(api_base)
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise KeyDenied(BAD_MODEL_HOST.format(host="?", why="not a URL")) from None
    host = (parts.hostname or "").lower()
    if (parts.scheme not in ("http", "https") or not host or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment):
        raise KeyDenied(BAD_MODEL_HOST.format(
            host=host or "?", why="not http(s)://host[:port][/path] without credentials"))
    listed = host_is_allowed(host, _model_hosts(), allow_private_network=False)
    if parts.scheme != "https" and not listed:
        raise KeyDenied(BAD_MODEL_HOST.format(host=host, why="plain http and not listed"))
    try:
        addresses = _resolve(host, port)
    except (OSError, UnicodeError):
        raise Unsure(f"the agent profile's server {host} could not be resolved") from None
    blocked = [a for a in addresses if address_is_blocked(a, allowlisted=listed)]
    if blocked or not addresses:
        why = (f"it resolves to {', '.join(blocked[:3]) or 'nothing'}"
               + ("" if listed else ", a private address, and is not listed"))
        raise KeyDenied(BAD_MODEL_HOST.format(host=host, why=why))
    return api_base


def why_not(run) -> str | None:  # noqa: ANN001
    """Why ``run`` can get no model key (a definite reason), or None. Raises
    :class:`Unsure`. Asks nothing of LiteLLM."""
    try:
        upstream(run)
    except KeyDenied as exc:
        return exc.reason
    return None


def mint_run_key(run, *, lifetime_seconds: int, now: datetime | None = None) -> RunKey:  # noqa: ANN001
    """Make the run's key on LiteLLM. Whatever key the run held before (a
    lost answer delivered again) is deleted first. Raises :class:`KeyDenied`
    (definite) or :class:`Unsure` (the proxy could not be reached or failed)."""
    from src.llm.run_keys import RunKeyError, mint

    up = upstream(run)
    if up.provider == OPENAI_COMPATIBLE:
        api_base = _check_model_server(up.api_base or "")
    else:
        api_base = _check_proxy_address(up.api_base) if up.api_base is not None else None
    try:
        minted = mint(
            workspace_id=run.workspace_id, name=deployment(run.id, up.model),
            alias=alias(run.id), model=up.model, upstream_key=up.key, api_base=api_base,
            max_budget=float(run.budget_usd), seconds=int(lifetime_seconds),
            metadata={"celmis_run_id": str(run.id), "celmis_task_id": str(run.task_id),
                      "celmis_kind": "factory_run"},
            now=now)
    except RunKeyError as exc:
        if exc.definite:
            raise KeyDenied(f"the run's model key: {exc}") from None
        raise Unsure(str(exc)) from None
    return RunKey(base_url=forwarder_url(), key=minted.key, model=minted.model,
                  expires_at=minted.expires_at)


#: How long reading a run's spend from LiteLLM may take, at its result.
SPEND_SECONDS = 3.0
#: What LiteLLM, and an engine that passes its answer on, say when a key's
#: ``max_budget`` is spent (HTTP 429 ``budget_exceeded``), and what the
#: runner says when the cost an engine reported passed the budget.
_BUDGET_REFUSED = re.compile(r"budget_exceeded|ExceededBudget|budget has been exceeded|"
                             r"reached its budget", re.IGNORECASE)


def budget_reason(budget_usd: float) -> str:
    """Why a run that spent its budget ended, in the words the task shows."""
    return f"the run reached its budget of {float(budget_usd):g} USD"


def budget_refused(text: str) -> bool:
    """Whether ``text`` (a run's error) is a budget refusal."""
    return bool(_BUDGET_REFUSED.search(text or ""))


#: What an engine says when the model provider could not be reached or was
#: down (a connection that failed, a 5xx, 429 or 529 from its API): the
#: machine's failure, not the agent's.
_UNREACHABLE = re.compile(
    r"Cannot connect to host|Connection (?:error|refused|reset)|ECONNRESET|ECONNREFUSED|"
    r"ETIMEDOUT|ENOTFOUND|getaddrinfo|API Error: (?:5\d\d|429)\b|overloaded_error|"
    r"\bOverloaded\b|Service Unavailable|Bad Gateway|Gateway Time-?out", re.IGNORECASE)


def provider_unreachable(text: str) -> bool:
    """Whether ``text`` (a run's error) says the model provider could not be
    reached or was down, and not that the run's budget refused it."""
    return bool(_UNREACHABLE.search(text or "")) and not budget_refused(text)


def spent(run) -> float | None:  # noqa: ANN001
    """What the run's own model key spent, as LiteLLM counted it, or None for
    a run without one or when LiteLLM did not say. Read at the result,
    before the key is deleted."""
    from src.llm.gateway import admin_scope, is_enabled
    from src.llm.run_keys import spend

    if not needed(run) or not is_enabled():
        return None
    with admin_scope(seconds=SPEND_SECONDS):
        return spend(alias=alias(run.id))


def _forget(run_ids: list[str]) -> None:
    from src.llm.run_keys import delete

    for run_id in run_ids:
        try:
            if not delete(alias=alias(run_id)):
                logger.warning("factory_model_key_not_deleted run=%s (it expires at its "
                               "deadline)", run_id)
        except Exception as exc:  # noqa: BLE001 — never undo the run's end over this
            logger.warning("factory_model_key_delete_failed run=%s err=%s", run_id,
                           type(exc).__name__)


def forget_run_keys(run_ids, *, background: bool = False) -> None:  # noqa: ANN001
    """After the commit that ended these runs: delete their model keys and
    deployments on LiteLLM. Nothing when the gateway is not configured (with
    or without a forwarder: a key made before the forwarder was unset is
    still deleted). Never raises. ``background`` does it on a thread, for a
    caller on the event loop."""
    from src.llm.gateway import is_enabled

    ids = [str(r) for r in (run_ids or ()) if r]
    if not ids or not is_enabled():
        return
    if background:
        import threading

        threading.Thread(target=_forget, args=(ids,), name="factory-model-key-forget",
                         daemon=True).start()
        return
    _forget(ids)


def _minted_at(info: dict) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(info.get("celmis_minted_at") or ""))
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def sweep_orphans(session, *, now: datetime | None = None) -> list[str]:  # noqa: ANN001
    """Delete, on LiteLLM, the key and deployments of every run whose run is
    finished or no longer exists (its task or workspace deleted), and of a
    run still pending :data:`ORPHAN_GRACE` after its key was minted (a claim
    that failed half-way). Each such deployment holds a copy of a workspace's
    provider key and has no expiry of its own. Returns the run ids cleaned.
    Never raises; nothing when the gateway is not configured."""
    import sqlalchemy as sa

    from src.db.models import FactoryRun
    from src.factory.states import RUN_HELD
    from src.llm.gateway import is_enabled
    from src.llm.run_keys import job_deployments

    if not is_enabled():
        return []
    now = now or datetime.now(UTC)
    try:
        found = job_deployments(alias(""))
    except Exception as exc:  # noqa: BLE001
        logger.warning("factory_model_key_sweep_failed err=%s", type(exc).__name__)
        return []
    if not found:
        return []
    by_run: dict[str, list] = {}
    for d in found:
        by_run.setdefault(d.alias[len(alias("")):], []).append(d)
    statuses = dict(session.execute(sa.select(FactoryRun.id, FactoryRun.status).where(
        FactoryRun.id.in_(list(by_run)))).all())
    held = {s.value for s in RUN_HELD}
    orphans = []
    for run_id, deployments in by_run.items():
        status = statuses.get(run_id)
        if status in held:
            continue
        if status == "pending":
            minted = [_minted_at(d.info) for d in deployments]
            if any(m is not None and now - m < ORPHAN_GRACE for m in minted):
                continue
        orphans.append(run_id)
    if orphans:
        _forget(orphans)
        logger.info("factory_model_keys_swept count=%d runs=%s", len(orphans),
                    ",".join(orphans))
    return orphans


__all__ = ["BAD_FORWARDER", "BAD_MODEL_HOST", "BAD_PROXY_ADDRESS", "ENGINE_NOT_SERVED",
           "ENV_MODEL_HOSTS", "NO_BASE_URL", "NO_LITELLM_ROLE", "NOT_LOCAL", "NO_PROXY_ADDRESS",
           "OPENAI_COMPATIBLE", "SERVED_ENGINES", "forwarder_problem",
           "litellm_role_problem", "sweep_orphans", "ENV_FORWARDER", "NO_BUDGET", "NO_FORWARDER",
           "NO_GATEWAY", "NO_MODEL", "NO_OWN_KEY", "KeyDenied", "RunKey", "Unsure",
           "Upstream", "alias", "configured", "deployment", "forget_run_keys", "forwarder_url",
           "mint_run_key", "needed", "upstream", "why_not", "SPEND_SECONDS", "budget_reason",
           "budget_refused", "spent"]
