"""Who may see which repository, for the dev tools.

The dev tools never call `caller_access` / `resolve_access` themselves: they
ask :func:`mcp_scope` for the repositories the current caller can research and
go through :meth:`DevScope.get` for every one they touch. A repository the
caller may not research is simply ABSENT — the same words
(:data:`NOT_ACCESSIBLE`) for "does not exist" and "not yours", so a name cannot
be probed for existence.

:func:`mcp_scope` resolves through ``src.access.effective.mcp_scope``: a
repository without a rule is closed, a token lists exactly which repos it may
read (the superadmin's list is authoritative), and only repositories of the
token's workspace exist for the caller.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal

from src.access.effective import NOT_ACCESSIBLE, RepoNotAccessible, note_touched  # noqa: F401

logger = logging.getLogger(__name__)

Need = Literal["metadata", "code"]


@dataclass
class DevScope:
    """The repositories one MCP call may research, and how deeply."""

    decisions: dict = field(default_factory=dict)  # slug -> RepoAccessDecision
    user_id: str = ""
    workspace_id: str = ""
    #: Slugs touched by this call, in first-touch order (for the audit hook).
    touched: list[str] = field(default_factory=list)
    #: Who the caller is, for the audit and for write gating (read-only here).
    token_id: str | None = None
    kind: str = ""
    allow_write: bool = False

    def slugs(self, *, need: Need = "metadata", shared_first: bool = False) -> list[str]:
        """The repositories the caller may use at ``need``, sorted by name.

        ``shared_first`` puts the ones another workspace shares ahead of the rest
        (each group still sorted). A tool that fans out over every repository and
        must cut the list (``find``, ``grep``) asks for it, so that the cut falls
        on the caller's own repositories and not silently on the shared one that
        the person was given this token for."""
        out = []
        for slug, dec in sorted(self.decisions.items()):
            if need == "code" and not dec.code_visible:
                continue
            out.append(slug)
        if shared_first:
            out.sort(key=lambda s: 0 if self.is_shared(s) else 1)
        return out

    def is_shared(self, slug: str) -> bool:
        """Is ``slug`` a repository another workspace shares with the caller's?"""
        return bool(getattr(self.decisions.get(slug), "via_share", None))

    def note_shared(self, slugs) -> None:  # noqa: ANN001
        """Record, in the call log, the shares a search over ``slugs`` reads.

        A tool that searches every repository does not call :meth:`get` for each
        one, and the log of a caller who can read many repositories does not list
        them (``caller_access`` notes only small sets). The owner reads the usage
        of a share from that log, so a search that went through a shared
        repository must say so itself. By share id, never by name."""
        for slug in slugs:
            dec = self.decisions.get(slug)
            if dec is not None and getattr(dec, "via_share", None) and slug not in self.touched:
                self.touched.append(slug)
                note_touched(slug, dec)

    def get(self, slug: str, *, need: Need = "code"):  # noqa: ANN201
        dec = self.decisions.get(slug)
        if dec is None or (need == "code" and not dec.code_visible):
            raise RepoNotAccessible
        if slug not in self.touched:
            self.touched.append(slug)
            # By name for the caller's own repository, by share id for a shared
            # one: the call log is the receiving workspace's and never names it.
            note_touched(slug, dec)
        return dec

    def level(self, slug: str) -> str:
        dec = self.decisions.get(slug)
        return "code" if dec is not None and dec.code_visible else "metadata"

    def listable(self, slug: str, path: str) -> bool:
        """May the NAME of `path` be shown (outlines, hit lists)?

        Code-visible repos follow `path_visible`; metadata-only repos show
        every path a deny rule does not conceal. A secret file's name is never
        shown either way.
        """
        from src.mcp_server.dev_profile.paths import is_secret_path

        dec = self.decisions.get(slug)
        if dec is None or is_secret_path(path):
            return False
        if dec.code_visible:
            return dec.path_visible(path)
        return not dec.path_denied(path)

    def readable(self, slug: str, path: str) -> bool:
        """May the CONTENT of `path` be shown (bodies, grep lines)?"""
        from src.mcp_server.dev_profile.paths import is_secret_path

        dec = self.decisions.get(slug)
        return (dec is not None and dec.code_visible
                and not is_secret_path(path) and dec.path_visible(path))

    def resolve(self, name: str, *, need: Need = "metadata") -> str:
        """The indexed slug a caller's spelling of a repository means.

        Exact slug, then a punctuation-insensitive match (`acme/shop` for
        `github_acme-shop`), then a unique suffix match (`shop`). Candidates
        are only repositories the caller can research, so an ambiguous answer
        cannot disclose a neighbour's repo. Raises :class:`RepoNotAccessible`
        for nothing matching AND for several matching.
        """
        pool = self.slugs(need="metadata")
        want = (name or "").strip()
        if want in pool:
            self.get(want, need=need)
            return want

        def norm(v: str) -> str:
            return "".join(ch for ch in v.lower() if ch.isalnum())

        n = norm(want)
        if not n:
            raise RepoNotAccessible
        hits = [s for s in pool if norm(s) == n]
        if not hits:
            hits = [s for s in pool if norm(s).endswith(n) or n.endswith(norm(s))]
        if len(hits) != 1:
            raise RepoNotAccessible
        self.get(hits[0], need=need)
        return hits[0]

    def similar(self, name: str, limit: int = 3) -> list[str]:
        """Accessible repository names close to `name` (for the error line)."""
        import difflib

        return difflib.get_close_matches(name, self.slugs(), n=limit, cutoff=0.4)


def indexed_slugs() -> list[str]:
    """Every repository with its files on disk (a clone or an unpacked upload)
    AND a graph on this installation."""
    from src.config import InvalidRepoSlug, get_settings
    from src.repos.upload import is_checked_out

    settings = get_settings()
    root = settings.repos_dir
    if not root.exists():
        return []
    out: list[str] = []
    for sub in sorted(root.iterdir()):
        if not is_checked_out(sub):
            continue
        try:
            if settings.repo_graph_path(sub.name).exists():
                out.append(sub.name)
        except InvalidRepoSlug:
            continue
    return out


def mcp_scope(candidates=None) -> DevScope:  # noqa: ANN001
    """The current MCP caller's research scope over the indexed repositories."""
    from src.access.effective import mcp_scope as effective_scope

    slugs = list(candidates) if candidates is not None else indexed_slugs()
    base = effective_scope(slugs)
    return DevScope(
        decisions=dict(base.decisions),
        user_id=base.user_id or "",
        workspace_id=base.workspace_id or "",
        token_id=base.token_id,
        kind=base.kind,
        allow_write=base.allow_write,
    )


def require_dev_scope(scope: str = "") -> None:
    """Refuse a token that may not read code.

    The transport of `/mcp/dev` already demands `read:code` (see
    `build_dev_mcp`) and the call gate of `/mcp/` does the same for the tools it
    serves; this is the same check inside the tool, for a call that reaches it
    another way. ``read:graph`` includes ``read:code`` (`scopes.IMPLIED_SCOPES`),
    so an ordinary full-endpoint token passes. No token at all (stdio, in-process)
    is the trusted local case, as everywhere else in this server. A token with no
    scopes is the legacy full-access kind, which the full endpoint lets through
    everywhere; it is let through here only when the call came in on that
    endpoint (`/mcp/dev` refuses it at the transport, and so does this check, in
    case a call reaches the tool without one). A tool the full endpoint serves
    under another scope names it (`scope`), and that one is checked instead.
    """
    from mcp.server.fastmcp.exceptions import ToolError

    from src.mcp_server.dev_contract import SCOPE_DEV
    from src.mcp_server.scopes import with_implied

    try:
        from mcp.server.auth.middleware.auth_context import get_access_token

        token = get_access_token()
    except Exception:  # noqa: BLE001
        return
    if token is None:
        return
    scopes = set(with_implied(token.scopes or []))
    if not scopes and _on_full_endpoint():
        return
    if scope and scope != SCOPE_DEV:
        if scope not in scopes and "admin" not in scopes:
            raise ToolError(f"this token has no '{scope}' scope")
        return
    if SCOPE_DEV not in scopes and "admin" not in scopes:
        raise ToolError(
            f"this token has no '{SCOPE_DEV}' scope; ask the superadmin for a "
            "developer token")


def _on_full_endpoint() -> bool:
    """Is the call in flight on the full `/mcp/` endpoint (its call record says so)?"""
    from src.mcp_server import callctx

    rec = callctx.current()
    return rec is not None and rec.profile == "full"
