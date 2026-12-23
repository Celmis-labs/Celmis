"""LLM API key resolver (Stage 11 — BYOK).

Three-tier fallback per provider:

    1. User-scoped     — credentials_v2 row with (user_id, provider, "default")
    2. Default-user    — credentials_v2 row with ("default", provider, "default")
                         (CLI convention — `analyzer review ...` uses this path)
    3. Environment     — ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY /
                         OPENROUTER_API_KEY / GROQ_API_KEY / etc.

Placeholder values from `.env.example` (`replace-me`, `change-me`, empty string)
are blacklisted at env-lookup so a copy-pasted template is treated as "no key".

Errors are always `LLMCredentialError`. The message never contains the secret
itself, only its provenance and a hint to Settings › Models and providers
(/settings/llm), where provider keys are kept. It never names the workspace
id either: the message reaches people, and a UUID tells them nothing.
"""

from __future__ import annotations

import logging
import os
from typing import Final

logger = logging.getLogger(__name__)


# ─── Public exception ────────────────────────────────────────────────


class LLMCredentialError(RuntimeError):
    """Provider key missing, corrupted, or explicitly placeholder-blacklisted."""


class LLMCredentialUnreadable(LLMCredentialError):
    """A key IS stored for the provider, and it cannot be decrypted.

    Still an `LLMCredentialError` for every caller that only asks "is there a
    usable key". A caller that tells the person what happened needs the
    difference: "add a key" is the wrong thing to say to somebody who has one,
    and the assistant says "save it again" for this one
    (`src.sync.handlers._failure_code`)."""


# Legacy credentials-store `user_id` under which single-tenant provider keys
# lived before per-workspace isolation. Still readable, but ONLY for the
# "default" transition tenant — see `_slot_chain`.
WORKSPACE_KEY_USER: Final[str] = "workspace"

# Per-workspace credential slots are keyed `ws:{workspace_id}`. This is the
# authoritative slot: an isolated tenant resolves ONLY its own row (then env),
# never a sibling's — otherwise an empty new workspace would silently spend on,
# and leak private code through, another tenant's provider account.
WORKSPACE_SLOT_PREFIX: Final[str] = "ws:"


def workspace_slot(workspace_id: str) -> str:
    """The credentials-store `user_id` for a workspace's own keys."""
    return f"{WORKSPACE_SLOT_PREFIX}{workspace_id}"


def _slot_chain(workspace_id: str, user_id: str) -> list[str]:
    """Ordered credential slots to try for this workspace.

    The default/transition tenant keeps reading the legacy shared (`workspace`),
    personal (`user_id`) and CLI (`default`) slots so pre-isolation keys keep
    working. Every other workspace is strictly isolated to its own `ws:{id}`
    slot; env is the only shared fallback (the operator's house key), applied by
    the caller after this chain is exhausted.
    """
    primary = workspace_slot(workspace_id)
    if workspace_id == "default":
        return list(dict.fromkeys((primary, WORKSPACE_KEY_USER, user_id, "default")))
    return [primary]


# ─── Provider registry ───────────────────────────────────────────────

# Provider slug → env-var fallback name. Additions here need one line in the
# Connections UI select and one line in `_KNOWN_PROVIDERS`.
_ENV_FALLBACK: Final[dict[str, str]] = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "google": "GEMINI_API_KEY",       # LiteLLM uses "google", we've historically used GEMINI_API_KEY
    "gemini": "GEMINI_API_KEY",       # alias — same underlying key
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "together_ai": "TOGETHER_API_KEY",
    # Qwen (Alibaba Cloud Model Studio) and Kimi, by LiteLLM's names for them.
    "dashscope": "DASHSCOPE_API_KEY",
    "moonshot": "MOONSHOT_API_KEY",
    "xai": "XAI_API_KEY",
    # Self-hosted OpenAI-compatible server (vLLM, llama.cpp, LM Studio, …).
    # Same slug the embeddings side uses in src/config.py. The env var is for
    # servers started WITH auth (vLLM --api-key); a keyless server resolves to
    # the LOCAL_NO_KEY sentinel below instead of failing.
    "openai_compatible": "OPENAI_COMPATIBLE_API_KEY",
}

#: Providers with NO env fallback: configured only through the UI.
#: "litellm" = a workspace's own LiteLLM proxy; its key and URL are one
#: credential, resolved as a pair in src/llm/litellm_proxy.py.
_UI_ONLY_PROVIDERS: Final[frozenset[str]] = frozenset({"litellm"})

_KNOWN_PROVIDERS: Final[frozenset[str]] = (
    frozenset(_ENV_FALLBACK.keys()) | _UI_ONLY_PROVIDERS
)

#: What "openai_compatible" resolves to when nobody stored a key. Local
#: servers usually run without auth, but every layer between here and litellm
#: treats an empty key as "not configured" and refuses the call — so the
#: keyless state needs a non-empty value. litellm will pass it as a Bearer
#: token; a keyless local server ignores the header. Our own code must never
#: treat it as a real credential: in particular it must not make a local
#: surface eligible for LiteLLM-gateway provisioning (refused in
#: profiles._attach_gateway and gateway._plan — see those for the WHY).
LOCAL_NO_KEY: Final[str] = "local-no-key"

# Placeholder values that must never be treated as valid credentials.
# These come from `.env.example` — copy-paste boo-boos are common.
_PLACEHOLDER_VALUES: Final[frozenset[str]] = frozenset({
    "", "replace-me", "change-me", "your-key-here",
    "replace-with-strong-random-password",
    "replace-with-openssl-rand-hex-32",
    "your-api-key", "sk-your-key-here",
})


# ─── Resolver ────────────────────────────────────────────────────────


def _is_placeholder(value: str) -> bool:
    stripped = value.strip()
    if stripped in _PLACEHOLDER_VALUES:
        return True
    # Also skip anything under 8 chars — no real API key is that short.
    return len(stripped) < 8


#: The operator's typed decision to fund every workspace on a multi-tenant
#: install with the house keys. Off by default.
HOUSE_KEYS_ENV: Final[str] = "LLM_HOUSE_ACCOUNT_FOR_EVERY_WORKSPACE"


def house_key_reaches(provider: str, workspace_id: str) -> bool:
    """May ``workspace_id`` call ``provider`` on the operator's env key?

    The "default" workspace always may: it is the operator's own.

    ``openai_compatible`` never for any other workspace. Its base URL is typed
    by that workspace's administrator, and every account administers one, so
    the operator's OPENAI_COMPATIBLE_API_KEY went as a Bearer token to
    whatever host they named.

    The hosted providers on a single-tenant install, where every workspace
    belongs to the one customer the key was bought for. On a multi-tenant
    install the workspaces are different customers: the operator would pay for,
    and stand between a vendor and, other organisations' use of its key, which
    vendors' terms (Anthropic's among them) do not allow. There a workspace
    brings its own key unless the operator sets HOUSE_KEYS_ENV=true.
    """
    if workspace_id == "default":
        return True
    if provider == "openai_compatible":
        return False
    from src.deployment import is_multi_tenant

    if not is_multi_tenant():
        return True
    return os.environ.get(HOUSE_KEYS_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def resolve_api_key(
    provider: str, user_id: str = "default", *, workspace_id: str = "default",
    env_fallback: bool = True,
) -> str:
    """Resolve an LLM API key for `provider` scoped to `workspace_id`.

    Never returns None or empty. On failure raises `LLMCredentialError` with a
    message that points the user (or CLI operator) at Models and providers.
    Secret values are guaranteed to be absent from the exception text.

    `workspace_id` selects the authoritative `ws:{id}` slot. Non-default
    workspaces resolve strictly their own slot then env — never another
    tenant's. `user_id` only matters for the legacy "default" transition tenant.

    `env_fallback=False` answers with the workspace's OWN stored key or
    raises: never the operator's environment key, never the keyless-local
    sentinel. A Software Factory run on the server is paid for by the
    workspace whose people run it, never by a key the operator shares between
    organisations (design §17.4 item 7).
    """
    if provider not in _KNOWN_PROVIDERS:
        raise LLMCredentialError(
            f"unsupported provider {provider!r}; known: "
            f"{sorted(_KNOWN_PROVIDERS)}"
        )

    if provider == "litellm":
        # Resolved as (base URL, key) together: a key without its address is
        # not a usable credential, and must not make has_key() say otherwise.
        from src.llm.litellm_proxy import resolve_endpoint

        ep = resolve_endpoint(workspace_id, user_id)
        if ep is not None:
            return ep.api_key
        raise LLMCredentialError(
            "no LiteLLM proxy (URL + key) is set up for this workspace. "
            "A workspace admin sets it in Settings › Models and providers."
        )

    # ── Tier 1 + 2: credentials store (user-scoped, then default user) ──
    try:
        from src.credentials import get_credential_store
        from src.credentials.store import CredentialStoreError

        store = get_credential_store()
    except Exception as exc:  # noqa: BLE001
        logger.debug("credential_store_unavailable err=%s", exc)
        store = None

    if store is not None:
        # Authoritative slot is `ws:{workspace_id}`. Only the default/transition
        # tenant falls through to the legacy shared/personal/default rows; every
        # other workspace is isolated to its own slot (see `_slot_chain`).
        primary_slot = workspace_slot(workspace_id)
        for lookup_user in _slot_chain(workspace_id, user_id):
            try:
                stored = store.load(
                    provider=provider,
                    user_id=lookup_user,
                    account_label="default",
                )
            except CredentialStoreError as exc:
                # Fernet decryption failure → corrupted row. Surface a clear
                # message so operator knows to re-add it in Models and
                # providers (or rotate master key). The slot is in the log.
                logger.warning(
                    "llm_key_decrypt_failed provider=%s user=%s err=%s",
                    provider, lookup_user, exc,
                )
                raise LLMCredentialUnreadable(
                    f"credentials corrupted for provider={provider!r}. Add the "
                    f"key again in Settings › Models and providers "
                    f"(or run `analyzer credentials verify`)."
                ) from exc
            if stored is not None and stored.secret:
                if _is_placeholder(stored.secret):
                    # Ignore placeholder — fall through to next tier.
                    logger.debug(
                        "llm_key_placeholder_ignored provider=%s user=%s",
                        provider, lookup_user,
                    )
                    continue
                if lookup_user != primary_slot:
                    logger.warning(
                        "llm_key_legacy_slot provider=%s workspace=%s slot=%s — "
                        "resolved via a legacy shared slot; re-save this key in "
                        "Models and providers to isolate it to this workspace",
                        provider, workspace_id, lookup_user,
                    )
                return stored.secret

    # ── Tier 3: environment fallback (the operator's house key) ──
    env_name = _ENV_FALLBACK[provider]
    if not env_fallback:
        raise LLMCredentialError(
            f"workspace {workspace_id!r} has no {provider!r} key of its own. "
            "Add it on the Connections page."
        )
    env_value = os.environ.get(env_name, "")
    if env_value and not _is_placeholder(env_value) and house_key_reaches(
            provider, workspace_id):
        return env_value

    # ── Tier 4 (openai_compatible only): the keyless-local sentinel ──
    # A self-hosted server with no auth has no key to store; refusing here
    # would make "no key" mean "no local LLM", and keyless is the NORMAL
    # state for a local server. A stored token or the env var above still
    # wins (tiers 1-3), so an authenticated vLLM/TEI keeps working.
    if provider == "openai_compatible":
        return LOCAL_NO_KEY

    # The workspace id stays in the log, not in the message: this text reaches
    # the person (the assistant showed "no 'gemini' key for workspace
    # '<uuid>'"), and it used to send them to the Connections page, which
    # holds no model keys.
    # Debug, not info: `has_key` asks this for every provider the UI lists.
    logger.debug("llm_key_missing provider=%s workspace=%s", provider, workspace_id)
    raise LLMCredentialError(
        f"no {provider!r} key is set up for this workspace. "
        f"Add it in Settings › Models and providers, or set {env_name} in your .env."
    )


def has_key(
    provider: str, user_id: str = "default", *, workspace_id: str = "default",
) -> bool:
    """Convenience — returns True if `resolve_api_key` would succeed for this
    (provider, workspace). Never raises. Useful for UI ("is provider enabled")."""
    try:
        resolve_api_key(provider, user_id, workspace_id=workspace_id)
        return True
    except LLMCredentialError:
        return False


def list_configured_providers(
    user_id: str = "default", *, workspace_id: str = "default",
) -> list[str]:
    """Return providers that have a resolvable key for this workspace. Sorted.

    `openai_compatible` counts only with a REAL key: the keyless sentinel makes
    `has_key` answer True for every workspace, and "configured" here feeds the
    model catalog's `available` flag — every install used to report a
    self-hosted server it never had.
    """
    out: list[str] = []
    for p in _KNOWN_PROVIDERS:
        try:
            key = resolve_api_key(p, user_id, workspace_id=workspace_id)
        except LLMCredentialError:
            continue
        if p == "openai_compatible" and key == LOCAL_NO_KEY:
            continue
        out.append(p)
    return sorted(out)


__all__ = [
    "LLMCredentialError",
    "LOCAL_NO_KEY",
    "resolve_api_key",
    "has_key",
    "list_configured_providers",
    "workspace_slot",
    "WORKSPACE_SLOT_PREFIX",
    "WORKSPACE_KEY_USER",
]
