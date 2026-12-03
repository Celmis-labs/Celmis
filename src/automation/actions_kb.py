"""Knowledge-base verbs for the automation surface (MCP with a token).

`import_repo_docs` is "make this repository's own markdown its knowledge base,
and keep it so after every index" — the same thing the documentation page does
with POST /api/kb/{slug}/import-repo, through the same function
(`src.api.routers.kb.import_repo_as`), so both doors have the same gates:
the repository is registered in the workspace (and in the token's list),
the caller may research it, and holds a member's role.

There is deliberately no verb to VERIFY a card: that is a person's decision on
the documentation page, so an agent that writes cards can never make them read
as checked.
"""

from __future__ import annotations

from typing import Any

from src.automation.actions import ActionError, Actor, _user_for, resolve_repo

#: Where a service keeps the cards it wants Celmis to serve, unless told otherwise.
DEFAULT_PREFIX = "docs/kb"


async def import_repo_docs(
    actor: Actor,
    session: Any,  # noqa: ARG001 — every action takes one; this one needs none
    *,
    repo: str,
    prefix: str | None = None,
    follow: bool = True,
) -> dict[str, Any]:
    """Import the markdown under ``prefix`` of ``repo``'s indexed checkout as
    its knowledge base (a snapshot: cards no longer there are removed), and
    with ``follow`` again after every index of the repository."""
    import asyncio

    from fastapi import HTTPException

    from src.api.routers.kb import import_repo_as

    user = await asyncio.to_thread(_user_for, actor)
    slug = resolve_repo(actor, repo)
    folder = DEFAULT_PREFIX if prefix is None else prefix.strip().strip("/")
    if len(folder) > 240:
        raise ActionError("The folder is longer than 240 characters.")
    try:
        report = await asyncio.to_thread(
            import_repo_as, slug, prefix=folder, code_repo="", follow=bool(follow),
            user=user, workspace_id=actor.workspace_id)
    except HTTPException as exc:
        raise ActionError(str(exc.detail)) from None
    return {
        "repo": slug,
        "prefix": folder,
        "follow": bool(follow),
        "created": len(report.get("created") or []),
        "updated": len(report.get("updated") or []),
        "unchanged": report.get("unchanged", 0),
        "deleted": len(report.get("deleted") or []),
        "skipped": (report.get("skipped") or [])[:20],
        "warnings": (report.get("warnings") or [])[:20],
    }
