"""The agent session's MCP token outlived the session by hours.

It is minted once into the CLI subprocess's environment with a lifetime of the
session's backstop (4h20m), and nothing ended it earlier: after a five-minute
session the bearer token, which reads everything its person may read, stayed
valid for four more hours wherever it had been copied to. It is now revoked
when the session ends, however it ends.
"""

from __future__ import annotations

import asyncio
import inspect

from tests.security.mcp_world import WS_A, mcp_graphs, mcp_world  # noqa: F401
from tests.security.test_mcp_review_fixes import _verify


def test_the_token_dies_when_the_session_ends(mcp_world) -> None:  # noqa: F811
    from src.agent import runner

    token = runner._mint_mcp_token(mcp_world.users["owner"], WS_A, session_id="s-end")
    other = runner._mint_mcp_token(mcp_world.users["owner"], WS_A, session_id="s-other")
    assert _verify(token) is not None
    asyncio.run(runner._revoke_session_grant("s-end"))
    assert _verify(token) is None
    assert _verify(other) is not None, "only that session's token ends"
    asyncio.run(runner._revoke_session_grant("s-other"))


def test_the_session_registers_its_token_and_revokes_it_on_every_exit() -> None:
    from src.agent import runner

    drive = inspect.getsource(runner._drive_agent)
    assert "_mint_mcp_token(row.user_id, row.workspace_id, session_id=session_id)" in drive
    run = inspect.getsource(runner._run_session)
    assert "await _revoke_session_grant(session_id)" in run.split("finally:")[-1]
