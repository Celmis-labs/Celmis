"""A LiteLLM virtual key for one job: one deployment, one model, a budget, a lifetime.

The gateway (src/llm/gateway.py) gives each WORKSPACE a long-lived virtual key
over its per-surface deployments. A job that runs code nobody reviewed (a
Software Factory run on the server, design §17.4) gets something narrower,
made for it alone and deleted when it ends:

    deployment  ``model_name = <name>--<alias>`` — the job's one model, with the
                provider key the caller resolved (the workspace's own; this
                module never looks one up)
    key         ``sk-celmis-run-<43 url-safe chars>``, a value this module
                picks, so a forwarder can tell a job key from every other
                key on the proxy by its shape alone; ``models = [<name>]``,
                ``max_budget``, ``duration``, ``key_alias = <alias>``, the
                workspace's team, metadata naming the job
    lifetime    LiteLLM refuses the key after ``duration`` whatever happens
                here; :func:`delete` takes it (and the deployment) away sooner

What LiteLLM does with each field was checked against the pinned image
(``ghcr.io/berriai/litellm-database:v1.96.0``) on a stand: a custom ``key``
starting ``sk-`` is kept as given, ``key_alias`` is unique among live keys,
``/key/delete`` takes ``key_aliases`` (404 when no live key has the alias),
``duration`` sets ``expires``, an exhausted ``max_budget`` answers 429
``budget_exceeded``, a model off the key's list answers 403, and a deleted
key answers 401.

Every call is an admin call with the master key, through the gateway's own
plumbing (``gateway._call``: egress-checked client, secret-scrubbed logs).
:func:`mint` makes all of its calls within :data:`MINT_SECONDS` together (its
caller holds database rows locked meanwhile), and the provider key and the
job key are redacted by value from anything the proxy echoes. No key and no
provider key is ever logged here. Nothing here starts a program.

The key also carries ``max_parallel_requests`` and ``rpm_limit``: LiteLLM
checks ``max_budget`` before a request, so requests sent side by side all
pass that check, and the budget can be overshot by at most what that many
requests cost at once.
"""

from __future__ import annotations

import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from src.llm import gateway

logger = logging.getLogger(__name__)

#: Every job key starts with this; the forwarder accepts nothing else.
RUN_KEY_PREFIX = "sk-celmis-run-"
#: secrets.token_urlsafe(32) is 43 characters.
RUN_KEY_PATTERN = re.compile(r"^sk-celmis-run-[A-Za-z0-9_-]{43}$")
MIN_SECONDS = 60
MAX_SECONDS = 24 * 3600
#: All of :func:`mint`'s admin calls together; and what cleaning up after a
#: failed one may take on top.
MINT_SECONDS = 10.0
CLEANUP_SECONDS = 5.0
#: Requests at once on one job key (the model forwarder allows as many per
#: key) and requests a minute.
MAX_PARALLEL_REQUESTS = 8
RPM_LIMIT = 240
#: Answers that say nothing about the request itself: the master key is wrong
#: or rotated (401, 403), the proxy timed out, conflicted or is throttled
#: (408, 409, 429). Asking again later may well work.
NOT_DEFINITE = frozenset({401, 403, 408, 409, 429})


class RunKeyError(RuntimeError):
    """The key could not be made. ``definite``: LiteLLM (or the request
    itself) said no, and asking again will not change that; otherwise the
    proxy could not be reached or failed, and a later attempt may work."""

    def __init__(self, message: str, *, definite: bool) -> None:
        super().__init__(message)
        self.definite = definite


@dataclass(frozen=True)
class MintedKey:
    key: str = field(repr=False)
    #: The deployment name: what the job asks LiteLLM for.
    model: str
    expires_at: datetime


def new_key_value() -> str:
    return RUN_KEY_PREFIX + secrets.token_urlsafe(32)


def looks_like_run_key(value: str) -> bool:
    return bool(RUN_KEY_PATTERN.match(value or ""))


def _refused(resp, what: str) -> RunKeyError:  # noqa: ANN001
    if resp.status == 0:
        return RunKeyError(f"LiteLLM could not be reached for {what}", definite=False)
    if resp.status >= 500 or resp.status in NOT_DEFINITE:
        return RunKeyError(f"LiteLLM failed {what} (HTTP {resp.status})", definite=False)
    return RunKeyError(f"LiteLLM refused {what} (HTTP {resp.status})", definite=True)


def deployment_suffix(alias: str) -> str:
    """Every deployment of a job is named ``<anything>--<alias>``, so it can be
    found again from the alias alone, whatever model it was made for."""
    return f"--{alias}"


def _deployment_ids(alias: str) -> list[str] | None:
    existing = gateway._existing_deployments()
    if existing is None:
        return None
    suffix = deployment_suffix(alias)
    return [mid for name, ids in existing.items() if name.endswith(suffix) for mid in ids]


@dataclass(frozen=True)
class JobDeployment:
    alias: str
    id: str
    #: The ``metadata`` the job was minted with (``celmis_*``).
    info: dict


def job_deployments(alias_prefix: str) -> list[JobDeployment] | None:
    """Every deployment of a job whose alias starts with ``alias_prefix``, or
    None when the proxy did not list them."""
    rows = gateway._deployments()
    if rows is None:
        return None
    marker = deployment_suffix(alias_prefix)
    out = []
    for row in rows:
        _, sep, alias = row.name.rpartition("--")
        if sep and f"--{alias}".startswith(marker):
            out.append(JobDeployment(alias=alias, id=row.id, info=row.info))
    return out


def delete(*, alias: str) -> bool:
    """Delete the job's key (by alias) and its deployments. True when nothing
    of the job is left on the proxy as far as it answered; never raises."""
    if not gateway.is_enabled():
        return False
    try:
        return _delete(alias)
    except Exception as exc:  # noqa: BLE001
        logger.warning("litellm_job_key_delete_failed alias=%s err=%s", alias,
                       type(exc).__name__)
        return False


def _delete(alias: str) -> bool:
    clean = True
    resp = gateway._call("POST", "/key/delete", {"key_aliases": [alias]})
    if not resp.ok and resp.status not in (400, 404):
        # 404: no live key has that alias (never made, or gone already).
        clean = False
    ids = _deployment_ids(alias)
    if ids is None:
        return False
    for mid in ids:
        if not gateway._call("POST", "/model/delete", {"id": mid}).ok:
            clean = False
    return clean


def spend(*, alias: str) -> float | None:
    """What LiteLLM has counted against the job's key so far, in USD, read
    from the proxy (``/key/list`` by alias, the full rows), or None when it
    did not say: the key is gone, the proxy is down, the gateway is off. The
    proxy counts what it forwarded, so an engine that reports no cost of its
    own still has this. Never raises."""
    if not gateway.is_enabled():
        return None
    try:
        resp = gateway._call("GET", f"/key/list?key_alias={quote(alias, safe='')}"
                                    "&return_full_object=true")
        rows = resp.data.get("keys") if resp.ok and isinstance(resp.data, dict) else None
        mine = [r for r in rows or [] if isinstance(r, dict) and r.get("key_alias") == alias]
        return sum(float(r.get("spend") or 0) for r in mine) if mine else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("litellm_job_key_spend_unread alias=%s err=%s", alias, type(exc).__name__)
        return None


def mint(*, workspace_id: str, name: str, alias: str, model: str, upstream_key: str,
         max_budget: float, seconds: int, metadata: dict[str, str],
         now: datetime | None = None, api_base: str | None = None) -> MintedKey:
    """Make the job's deployment and key. Whatever the proxy holds under
    ``name`` or ``alias`` already (an earlier delivery of the same job) is
    deleted first, so the job has one key at a time. All of it within
    :data:`MINT_SECONDS`. Raises :class:`RunKeyError`; on failure nothing of
    this attempt is left behind, as far as the proxy answers within
    :data:`CLEANUP_SECONDS` (what is left, a sweep finds: the deployment
    carries ``celmis_minted_at``). ``api_base`` is the upstream's address when
    LiteLLM does not know it (a workspace's own LiteLLM proxy, checked by the
    caller); it goes into the deployment and nowhere else."""
    key = new_key_value()
    redact = (upstream_key, key, *((api_base,) if api_base else ()))
    try:
        with gateway.admin_scope(seconds=MINT_SECONDS, redact=redact):
            return _mint(workspace_id=workspace_id, name=name, alias=alias, model=model,
                         upstream_key=upstream_key, max_budget=max_budget, seconds=seconds,
                         metadata=metadata, now=now, key=key, api_base=api_base)
    except RunKeyError:
        with gateway.admin_scope(seconds=CLEANUP_SECONDS, redact=redact):
            delete(alias=alias)
        raise


def _mint(*, workspace_id: str, name: str, alias: str, model: str, upstream_key: str,
          max_budget: float, seconds: int, metadata: dict[str, str], now: datetime | None,
          key: str, api_base: str | None = None) -> MintedKey:
    if not gateway.is_enabled():
        raise RunKeyError("the LiteLLM gateway is not configured", definite=True)
    if not name.endswith(deployment_suffix(alias)):
        raise RunKeyError("a job's deployment is named after its alias", definite=True)
    if not model or "/" not in model:
        raise RunKeyError("a job key needs a provider-qualified model", definite=True)
    if model.startswith("litellm_proxy/") and not api_base:
        # Without it LiteLLM reads LITELLM_PROXY_API_BASE: itself.
        raise RunKeyError("a key on a workspace's LiteLLM proxy needs the proxy's address",
                          definite=True)
    if not (upstream_key or "").strip():
        raise RunKeyError("a job key needs the provider key behind it", definite=True)
    if not max_budget > 0:
        raise RunKeyError("a job key needs a budget above zero", definite=True)
    seconds = max(MIN_SECONDS, min(int(seconds), MAX_SECONDS))
    now = now or datetime.now(UTC)
    metadata = {**metadata, "celmis_workspace_id": workspace_id,
                "celmis_minted_at": now.astimezone(UTC).isoformat()}

    resp = gateway._call("POST", "/key/delete", {"key_aliases": [alias]})
    if not resp.ok and resp.status not in (400, 404):
        raise _refused(resp, "deleting the job's earlier key")
    ids = _deployment_ids(alias)
    if ids is None:
        raise RunKeyError("LiteLLM did not list its deployments", definite=False)
    for mid in ids:
        resp = gateway._call("POST", "/model/delete", {"id": mid})
        if not resp.ok:
            raise _refused(resp, "deleting the job's earlier deployment")
    if not gateway._ensure_team(workspace_id):
        raise RunKeyError("LiteLLM did not make the workspace's team", definite=False)

    params = {"model": model, "api_key": upstream_key}
    if api_base:
        params["api_base"] = api_base
    resp = gateway._call("POST", "/model/new", {
        "model_name": name,
        "litellm_params": params,
        "model_info": metadata,
    })
    if not resp.ok:
        raise _refused(resp, "the job's deployment")

    resp = gateway._call("POST", "/key/generate", {
        "key": key,
        "models": [name],
        "max_budget": float(max_budget),
        "duration": f"{seconds}s",
        "key_alias": alias,
        "team_id": gateway.team_id(workspace_id),
        "max_parallel_requests": MAX_PARALLEL_REQUESTS,
        "rpm_limit": RPM_LIMIT,
        "metadata": metadata,
    })
    returned = (resp.data or {}).get("key") if isinstance(resp.data, dict) else None
    if not resp.ok or returned != key:
        error = (_refused(resp, "the job's key") if not resp.ok else
                 RunKeyError("LiteLLM did not keep the job key's value", definite=True))
        if resp.ok and isinstance(returned, str) and returned:
            gateway._call("POST", "/key/delete", {"keys": [returned]})
        raise error
    logger.info("litellm_job_key_minted alias=%s model=%s seconds=%d", alias, name, seconds)
    return MintedKey(key=key, model=name, expires_at=now + timedelta(seconds=seconds))


__all__ = ["MAX_PARALLEL_REQUESTS", "MINT_SECONDS", "NOT_DEFINITE", "RPM_LIMIT",
           "RUN_KEY_PATTERN", "RUN_KEY_PREFIX", "JobDeployment", "MintedKey", "RunKeyError",
           "delete", "deployment_suffix", "job_deployments", "looks_like_run_key", "mint",
           "new_key_value", "spend"]
