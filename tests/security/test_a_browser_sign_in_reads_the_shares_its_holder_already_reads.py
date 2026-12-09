"""A sign-in through the browser reads the shares its holder already reads.

Signing in to MCP through the browser mints a ``self`` token: the person's own
access, ``*``. A shared repository was never part of that, so a member of a workspace
that has nothing of its own but a share saw "no repositories you can read" while the
token the superadmin had issued them, unused, would have read the share.

A ``self`` token now carries, on every call, the shares its holder reads
with their own rights there and nothing else: every live share to the workspace they
are a member of. Membership opens it; nobody has to name the share on a token, and
the share's ceiling on people (``max_people``) only limits how many people the
superadmin can name it for, not who reads it.

Everything else about a share still holds on the call (C3-C7): switched-off people,
the end of the share, the repository still the owner's. A token that can write reads the
share too (the browser sign-in ticks `write:docs` by default): the share stays
read-only, because every write verb resolves its repository from the workspace's own
registry (see test_a_write_never_reaches_a_shared_repository).
"""

from __future__ import annotations

import pytest

from tests.security.mcp_world import SHARED, WILD
from tests.security.share_world import end_share, holder_token, make_share


def _readable(world, bearer: str) -> set[str]:
    from src.mcp_server.identity import caller_access

    world.as_(bearer)
    _caller, access = caller_access([SHARED, WILD])
    return {s for s, d in access.items() if d.researchable}


def _revoke(world, token_id: str) -> None:
    from src.mcp_server import token_store

    with world.session() as s:
        token_store.revoke(s, token_id, by=world.users["su"])
        s.commit()
    token_store.invalidate(token_id)


# ─── membership opens it ────────────────────────────────────────────


@pytest.mark.parametrize("max_people", [1, 2, 5, 25])
def test_every_member_reads_it_whatever_the_ceiling_on_people(mcp_world, max_people):
    make_share(mcp_world, max_people=max_people)  # the five members of A
    for who in ("owner", "admin", "mg", "mr", "mn"):
        assert SHARED in _readable(mcp_world, mcp_world.self_token(who)[0]), who


def test_a_member_reads_it_with_or_without_the_share_named_on_a_developer_token(mcp_world):
    s1 = make_share(mcp_world, max_people=2)
    holder_token(mcp_world, [s1], own=["*"], who="mn")
    assert SHARED in _readable(mcp_world, mcp_world.self_token("mn")[0])
    assert SHARED in _readable(mcp_world, mcp_world.self_token("mg")[0])


def test_the_share_does_not_go_with_a_developer_token_that_named_it(mcp_world):
    s1 = make_share(mcp_world, max_people=2)
    _bearer, pat = holder_token(mcp_world, [s1], own=["*"], who="mn")
    browser = mcp_world.self_token("mn")[0]
    assert SHARED in _readable(mcp_world, browser)
    _revoke(mcp_world, pat.id)
    assert SHARED in _readable(mcp_world, browser), "membership still opens it"
    end_share(mcp_world, s1)
    assert SHARED not in _readable(mcp_world, browser)


def test_another_persons_developer_token_does_not_help_a_person_it_is_switched_off_for(mcp_world):
    s1 = make_share(mcp_world, max_people=2, blocked=[mcp_world.users["mn"]])
    holder_token(mcp_world, [s1], own=["*"], who="mg")
    assert SHARED not in _readable(mcp_world, mcp_world.self_token("mn")[0])
    assert SHARED in _readable(mcp_world, mcp_world.self_token("mg")[0])


def test_a_developer_token_that_names_the_share_does_not_help_a_person_it_is_switched_off_for(
        mcp_world):
    s1 = make_share(mcp_world, blocked=[mcp_world.users["mn"]])
    holder_token(mcp_world, [s1], own=["*"], who="mn")
    assert SHARED not in _readable(mcp_world, mcp_world.self_token("mn")[0])


def test_a_superadmin_who_is_not_a_member_does_not_read_it(mcp_world):
    make_share(mcp_world, max_people=25)
    assert SHARED not in _readable(mcp_world, mcp_world.self_token("su")[0])


def test_somebody_of_the_owner_who_is_not_a_member_does_not_read_it(mcp_world):
    make_share(mcp_world, max_people=25)
    assert SHARED not in _readable(mcp_world, mcp_world.self_token("outsider")[0])


def test_a_person_the_owner_switched_off_does_not_and_the_others_still_do(mcp_world):
    make_share(mcp_world, max_people=4, blocked=[mcp_world.users["mr"]])
    assert SHARED not in _readable(mcp_world, mcp_world.self_token("mr")[0])
    assert SHARED in _readable(mcp_world, mcp_world.self_token("mn")[0])


def test_an_ended_share_is_refused_on_the_next_call(mcp_world):
    s1 = make_share(mcp_world, max_people=5)
    browser = mcp_world.self_token("mn")[0]
    assert SHARED in _readable(mcp_world, browser)
    end_share(mcp_world, s1)
    assert SHARED not in _readable(mcp_world, browser)


def test_a_share_made_after_the_sign_in_is_read_on_the_next_call(mcp_world):
    browser = mcp_world.self_token("mn")[0]
    assert SHARED not in _readable(mcp_world, browser)
    make_share(mcp_world, max_people=1)
    assert SHARED in _readable(mcp_world, browser)


# ─── what it does not change ────────────────────────────────────────


def test_a_self_token_that_can_write_reads_the_share_like_any_other(mcp_world):
    s1 = make_share(mcp_world, max_people=5)
    holder_token(mcp_world, [s1], own=["*"], who="mn")
    assert SHARED in _readable(mcp_world, mcp_world.self_token("mn", write=True)[0])


def test_a_self_token_that_can_write_still_loses_the_share_when_it_ends(mcp_world):
    s1 = make_share(mcp_world, max_people=5)
    writer = mcp_world.self_token("mn", write=True)[0]
    assert SHARED in _readable(mcp_world, writer)
    end_share(mcp_world, s1)
    assert SHARED not in _readable(mcp_world, writer)


def test_the_repository_list_names_it(mcp_world):
    from src.mcp_server.dev_profile import tools_repos

    make_share(mcp_world, max_people=1)
    mcp_world.as_(mcp_world.self_token("mn", profile="dev")[0])
    assert SHARED in tools_repos.run()
