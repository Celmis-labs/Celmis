"""A repository another workspace shares is readable by exactly the members of the receiver.

Workspace B (the owner) shares ``SHARED`` with workspace A (the receiver). The
rows below (T1 to T18 of the sharing design) put a credential, or a state of the
share, through the real identity resolver and the real dev tools, in both
deployment modes, and assert two things each time:

  * the readable set is exact: ``SHARED`` is in it for a member of A with a
    read-only token and for nobody else;
  * for everybody else, ``SHARED`` answers like a repository that does not exist,
    and no listing names it.

A share is the owner's consent to the receiving workspace, not a grant of more
than reading: membership opens it, through any token of the person (a ``self``
sign-in, a ``pat`` or an ``oauth_grant``, of any profile, with or without the right
to write; a write never reaches the share, which is the writing paths' own rule),
and only while every condition still holds on the call (the 30 s token cache holds
the list of ids and nothing else). A person the owner switched off, somebody who is
not a member of A, a share that ended, and B's repositories that nobody shared get
no access. The ids the superadmin names on a token (and the ceiling on people,
which only limits how many may be named) do not decide what is read. Anything
missing, odd or unreadable is "no access".
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from tests.security.mcp_world import (
    ALL_A,
    FOREIGN,
    GHOST,
    GRANTED,
    RULED,
    SHARED,
    SHARED_MARKER,
    WILD,
    WS_A,
    WS_B,
    past,
    set_env,
)
from tests.security.share_world import (
    change_share,
    end_share,
    holder_token,
    make_share,
    register_in,
    tamper_token,
    unregister,
)

EVERY = sorted(ALL_A | {FOREIGN, SHARED})


@pytest.fixture(params=["single_tenant", "multi_tenant"])
def world(request, mcp_world, monkeypatch):
    """The world, in one of the two deployment modes."""
    set_env(monkeypatch, CELMIS_DEPLOYMENT_MODE=request.param)
    mcp_world.mode = request.param
    return mcp_world


def _decisions(world, bearer: str | None):
    from src.mcp_server.identity import caller_access

    world.as_(bearer)
    return caller_access([*EVERY, GHOST])


def _readable(world, bearer: str | None) -> set[str]:
    _caller, access = _decisions(world, bearer)
    return {s for s, d in access.items() if d.researchable}


def _holder(world, share_id: str, **kw):
    return holder_token(world, [share_id], **kw)[0]


# ─── T1: a holder reads it, beside what the token lists for itself ───


def test_a_token_that_lists_a_repository_and_a_share_reads_both(world):
    s1 = make_share(world)
    assert _readable(world, _holder(world, s1, own=[WILD])) == {WILD, SHARED}


def test_what_a_holder_reads_is_code_of_the_owners_repository_by_explicit_rule(world):
    s1 = make_share(world)
    _caller, access = _decisions(world, _holder(world, s1))
    dec = access[SHARED]
    assert dec.code_visible and dec.researchable
    assert dec.via_share == s1 and dec.data_workspace == WS_B
    assert dec.open_default is False and dec.rules, "never the 'no rule, so everything' reading"
    assert dec.ask_ok is False, "asking is off unless the owner allowed it"


def test_a_holders_own_repositories_are_the_receivers_and_say_so(world):
    s1 = make_share(world)
    _caller, access = _decisions(world, _holder(world, s1, own=[WILD]))
    own = access[WILD]
    assert own.via_share is None and own.data_workspace is None and own.ask_ok is True


def test_a_share_on_a_token_leaves_what_its_repository_list_matches_as_it_was(world):
    s1 = make_share(world)
    assert _readable(world, _holder(world, s1, own=["github_aco-*"])) == ALL_A | {SHARED}
    assert _readable(world, _holder(world, s1, own=["github_aco-app"])) == {GRANTED, SHARED}


#: The credentials the matrix runs a share through: (kind, profile). A share works on
#: all of them: a ``self`` token (a sign-in through the browser) has no list of its own,
#: a ``pat`` or an ``oauth_grant`` has one; the profile does not matter.
READ_ONLY = [("self", "full"), ("self", "dev"), ("pat", "dev"), ("oauth_grant", "dev"),
             ("pat", "full"), ("oauth_grant", "full")]
READ_ONLY_IDS = [f"{kind}-{profile}" for kind, profile in READ_ONLY]
#: The ones that reach the dev tools (they need the ``read:code`` scope of that profile).
DEV_TOOLS = [(k, p) for k, p in READ_ONLY if p == "dev"]
DEV_TOOLS_IDS = [f"{kind}-{profile}" for kind, profile in DEV_TOOLS]


def _bearer(world, who: str, kind: str, *, profile: str = "dev", write: bool = False,
            own=("*",), workspace: str = WS_A) -> str:
    """A signed token of ``who`` of the given kind. ``self`` reaches what its holder
    reaches and carries no list, so ``own`` is for the other kinds only."""
    if kind == "self":
        return world.self_token(who, profile=profile, write=write, workspace=workspace)[0]
    return world.issue(who, list(own), kind=kind, profile=profile, write=write,
                       workspace=workspace)[0]


# ─── T2, T3: no pattern reaches it ───────────────────────────────────

GLOBS = [
    ["*"], ["github_*"], ["github_bco-*"], ["github_bco-shared"], ["bco/shared"], ["bco/*"],
    ["*shared*"], ["??????_bco-shared"], [SHARED, FOREIGN],
]


def _dead_share(world, state: str) -> str:
    """A share of ``SHARED`` that holds for nobody: ended, lapsed, or switched off for
    ``mn`` (the person the glob tests ask as)."""
    if state == "revoked":
        share = make_share(world)
        end_share(world, share)
        return share
    if state == "expired":
        return make_share(world, expires_at=past(0.01))
    return make_share(world, blocked=[world.users["mn"]])


@pytest.mark.parametrize("state", ["revoked", "expired", "blocked"])
@pytest.mark.parametrize("own", GLOBS, ids=lambda p: ",".join(p))
def test_no_repository_list_reaches_a_shared_repository_whose_share_does_not_hold(
        world, own, state):
    _dead_share(world, state)
    bearer = world.issue("mn", own, kind="pat", profile="dev")[0]
    reached = _readable(world, bearer)
    assert SHARED not in reached and FOREIGN not in reached


@pytest.mark.parametrize("own", GLOBS, ids=lambda p: ",".join(p))
def test_a_repository_list_reaches_a_shared_repository_only_as_the_share_gives_it(world, own):
    """With a live share a member reads ``SHARED``, but what reads it is the share (the
    owner's code, by explicit rule), whatever the list matches or names; and B's
    other repository, which nobody shared, is out of every list's reach."""
    s1 = make_share(world)
    bearer = world.issue("mn", own, kind="pat", profile="dev")[0]
    _caller, access = _decisions(world, bearer)
    assert FOREIGN not in {s for s, d in access.items() if d.researchable}
    dec = access[SHARED]
    assert dec.researchable and dec.via_share == s1 and dec.data_workspace == WS_B
    assert dec.open_default is False and dec.rules, "never the 'no rule, so everything' reading"


def test_a_star_token_reads_all_of_its_own_workspace_and_of_the_owners_only_what_is_shared(world):
    bearer = world.issue("mn", ["*"], kind="pat", profile="dev")[0]
    assert _readable(world, bearer) == ALL_A, "nothing is shared yet"
    s1 = make_share(world)
    assert _readable(world, bearer) == ALL_A | {SHARED}, "a share applies on the next call"
    end_share(world, s1)
    assert _readable(world, bearer) == ALL_A


def test_a_share_named_on_another_persons_token_does_not_help_a_person_it_is_switched_off_for(
        world):
    s1 = make_share(world, blocked=[world.users["mn"]])
    _holder(world, s1, who="mg")
    assert SHARED not in _readable(world, world.issue("mn", ["*"], kind="pat", profile="dev")[0])
    assert SHARED in _readable(world, world.issue("mg", ["*"], kind="pat", profile="dev")[0])


def test_a_share_named_on_nobodys_token_is_read_by_a_member_all_the_same(world):
    make_share(world)
    assert SHARED in _readable(world, world.issue("mn", ["*"], kind="pat", profile="dev")[0])


# ─── T4: a token may list nothing of its own ─────────────────────────


def test_a_token_that_lists_only_a_share_reads_that_and_nothing_of_its_own(world):
    s1 = make_share(world)
    bearer, view = holder_token(world, [s1])
    assert view.patterns == () and view.shares == (s1,)
    assert _readable(world, bearer) == {SHARED}


# ─── T5: it ends ─────────────────────────────────────────────────────


def test_an_expired_share_reads_like_no_share_and_the_tokens_own_list_still_works(world):
    s1 = make_share(world, expires_at=past(0.01))
    assert _readable(world, _holder(world, s1, own=[WILD])) == {WILD}


def test_the_share_ends_when_the_clock_passes_it_not_a_cache_interval_later(world, monkeypatch):
    from src.access import shares

    s1 = make_share(world, days=1)
    bearer = _holder(world, s1, own=[WILD])
    assert _readable(world, bearer) == {WILD, SHARED}
    monkeypatch.setattr(shares, "_now", lambda: datetime.now(UTC) + timedelta(days=2))
    assert _readable(world, bearer) == {WILD}


def test_a_share_is_over_at_the_very_moment_it_ends(world, monkeypatch):
    from src.access import shares

    end = datetime.now(UTC) + timedelta(hours=1)
    s1 = make_share(world, expires_at=end)
    bearer = _holder(world, s1)
    monkeypatch.setattr(shares, "_now", lambda: end - timedelta(seconds=1))
    assert _readable(world, bearer) == {SHARED}
    monkeypatch.setattr(shares, "_now", lambda: end)
    assert _readable(world, bearer) == set()


# ─── T6: revoking applies on the next call ───────────────────────────


def test_a_revoked_share_is_refused_on_the_next_call_though_the_token_is_cached(world):
    s1 = make_share(world)
    bearer = _holder(world, s1, own=[WILD])
    assert _readable(world, bearer) == {WILD, SHARED}      # the token is cached now
    end_share(world, s1)                                    # ...and nothing clears it
    assert _readable(world, bearer) == {WILD}


def test_revoking_through_the_service_applies_on_the_next_call(world):
    from src.access import shares

    s1 = make_share(world)
    bearer = _holder(world, s1)
    assert _readable(world, bearer) == {SHARED}
    with world.session() as s:
        assert shares.revoke_share(s, s1, by=world.users["su"], reason="superadmin") is True
        s.commit()
    assert _readable(world, bearer) == set()


# ─── T7, T8: a share is for one workspace and not for everybody ──────


def test_a_share_for_another_workspace_is_refused(world):
    s1 = make_share(world, grantee="wsid-c")
    assert _readable(world, _holder(world, s1, own=[WILD])) == {WILD}


def test_a_share_pointed_at_another_workspace_after_the_token_was_made_is_refused_next_call(
        world):
    """The token carries ids; the row decides. Re-pointing the share to another
    workspace takes it away from a token in this one on the next call."""
    s1 = make_share(world)
    bearer = _holder(world, s1)
    assert _readable(world, bearer) == {SHARED}
    change_share(world, s1, grantee_workspace_id="wsid-c")
    assert _readable(world, bearer) == set()


def test_a_person_the_owner_switched_off_is_refused_and_the_others_are_not(world):
    s1 = make_share(world, blocked=[world.users["mn"]])
    assert _readable(world, _holder(world, s1, who="mn", own=[WILD])) == {WILD}
    assert _readable(world, _holder(world, s1, who="mg")) == {SHARED}


def test_switching_a_person_off_applies_on_their_next_call(world):
    s1 = make_share(world)
    bearer = _holder(world, s1, who="mn")
    assert _readable(world, bearer) == {SHARED}
    change_share(world, s1, blocked_user_ids=[world.users["mn"]])
    assert _readable(world, bearer) == set()


# ─── T9: it is the repository that was shared ────────────────────────


def test_a_repository_the_owner_removed_is_gone_for_the_holder(world):
    s1 = make_share(world)
    bearer = _holder(world, s1)
    assert _readable(world, bearer) == {SHARED}
    unregister(WS_B, SHARED)
    assert _readable(world, bearer) == set()


def test_a_slug_registered_again_for_another_repository_is_not_the_one_that_was_shared(world):
    s1 = make_share(world)
    bearer = _holder(world, s1)
    unregister(WS_B, SHARED)
    register_in(world, WS_B, SHARED, full_name="bco/something-else")
    assert _readable(world, bearer) == set()


def test_the_same_name_on_another_provider_is_another_repository(world):
    s1 = make_share(world)
    bearer = _holder(world, s1)
    unregister(WS_B, SHARED)
    register_in(world, WS_B, SHARED, provider="gitlab")
    assert _readable(world, bearer) == set()


def test_a_provider_that_spells_the_name_in_another_case_is_still_the_same_repository(world):
    s1 = make_share(world)
    bearer = _holder(world, s1)
    unregister(WS_B, SHARED)
    register_in(world, WS_B, SHARED, full_name="BCO/Shared")
    assert _readable(world, bearer) == {SHARED}


def test_removing_the_repository_revokes_its_shares_and_registering_it_again_starts_from_nothing(
        world):
    from src.access import shares

    s1 = make_share(world)
    bearer = _holder(world, s1)
    with world.session() as s:
        assert shares.revoke_for_repo(s, WS_B, SHARED, by=world.users["owner"]) == [s1]
        s.commit()
    unregister(WS_B, SHARED)
    register_in(world, WS_B, SHARED)                        # the very same repository
    assert _readable(world, bearer) == set()
    assert shares.status_of(_row(world, s1)) == "revoked"


def _row(world, share_id):
    from tests.security.share_world import share_row

    return share_row(world, share_id)


# ─── T10: a slug two workspaces registered is nobody's ───────────────


def test_a_repository_the_receiver_registered_under_the_same_slug_is_not_read_through_the_share(
        world):
    s1 = make_share(world)
    register_in(world, WS_A, SHARED)
    bearer = _holder(world, s1, own=[WILD])
    _caller, access = _decisions(world, bearer)
    assert access[SHARED].via_share is None, "the share is not what grants it, in any mode"
    assert {s for s, d in access.items() if d.researchable} == {WILD}


def test_a_pattern_over_such_a_slug_reads_it_as_the_receivers_own_only_where_that_was_always_so(
        world):
    s1 = make_share(world)
    register_in(world, WS_A, SHARED)
    _caller, access = _decisions(world, _holder(world, s1, own=["github_bco-*"]))
    if world.mode == "multi_tenant":
        assert not access[SHARED].researchable, "bound to two workspaces: nobody's"
    else:
        assert access[SHARED].via_share is None, "the pre-existing reading of the receiver's own repo"


# ─── T11: which tokens a share works on ──────────────────────────────


@pytest.mark.parametrize(("kind", "profile"), [
    ("cli", "full"), ("cli", "dev"), ("internal", "full"), ("internal", "dev"),
])
def test_a_share_written_into_a_token_a_share_does_not_work_on_is_ignored(world, kind, profile):
    s1 = make_share(world)
    bearer, view = world.issue("mn", [WILD], kind=kind, profile=profile)
    baseline = _readable(world, bearer)
    tamper_token(world, view.id, shared_repos=[s1])
    assert _readable(world, bearer) == baseline
    assert SHARED not in baseline, "membership opens it for a person's own tokens only"


def test_a_self_service_token_reads_the_share_by_membership_whatever_its_column_holds(world):
    s1 = make_share(world)
    bearer, view = world.self_token("mn")
    assert _readable(world, bearer) == {SHARED}
    tamper_token(world, view.id, shared_repos=[s1])
    assert _readable(world, bearer) == {SHARED}
    tamper_token(world, view.id, shared_repos=["not a list"])
    assert _readable(world, bearer) == {SHARED}


def test_a_read_only_oauth_grant_of_the_dev_profile_reads_a_share_in_its_column(world, monkeypatch):
    """The column of a grant used to be stored and never applied: the person signed in
    through the browser with the permission the superadmin gave and read nothing of
    what was named for them. Membership is switched off here to show the column alone."""
    from src.access import shares

    s1 = make_share(world)
    bearer, view = world.issue("mn", [WILD], kind="oauth_grant", profile="dev")
    tamper_token(world, view.id, shared_repos=[s1])
    monkeypatch.setattr(shares, "opened_to", lambda *a, **k: [])
    caller, access = _decisions(world, bearer)
    assert caller.share_ids == (s1,)
    assert {s for s, d in access.items() if d.researchable} == {WILD, SHARED}
    assert access[SHARED].via_share == s1


def test_an_oauth_grant_column_counts_where_a_pat_column_counts_in_any_profile(world, monkeypatch):
    from src.access import shares

    monkeypatch.setattr(shares, "opened_to", lambda *a, **k: [])
    s1 = make_share(world)
    for profile, write in (("dev", False), ("full", False), ("full", True)):
        bearer, view = world.issue("mn", [WILD], kind="oauth_grant", profile=profile, write=write)
        assert _readable(world, bearer) == {WILD}, "nothing named yet"
        tamper_token(world, view.id, shared_repos=[s1])
        assert _readable(world, bearer) == {WILD, SHARED}, (profile, write)
        pat, pat_view = world.issue("mn", [WILD], kind="pat", profile=profile, write=write)
        tamper_token(world, pat_view.id, shared_repos=[s1])
        assert _readable(world, pat) == _readable(world, bearer), (profile, write)


def test_a_share_on_a_token_with_no_row_behind_it_cannot_exist(world):
    make_share(world)
    assert SHARED not in _readable(world, world.legacy_token("owner"))


@pytest.mark.parametrize("kind", ["cli", "oauth_grant", "self", "internal"])
def test_a_token_of_another_kind_cannot_be_issued_with_a_share(world, kind):
    from src.mcp_server import token_store

    s1 = make_share(world)
    with pytest.raises(token_store.TokenError):
        holder_token(world, [s1], own=[WILD], kind=kind)


# ─── T12: the profile and the right to write do not change what is read ──


@pytest.mark.parametrize("kind", ["pat", "oauth_grant"])
def test_a_token_of_the_full_profile_reads_a_share_in_its_column_and_by_membership(world, kind):
    s1 = make_share(world)
    bearer, view = world.issue("mn", [WILD], kind=kind, profile="full")
    assert _readable(world, bearer) == {WILD, SHARED}, "by membership"
    tamper_token(world, view.id, shared_repos=[s1])
    assert _readable(world, bearer) == {WILD, SHARED}


@pytest.mark.parametrize("kind", ["self", "pat", "oauth_grant"])
def test_a_token_that_can_write_reads_a_share_in_its_column_and_by_membership(world, kind):
    """A share is readable by every token; what a write token adds does not reach it
    (the writing paths refuse it on their own: see test_a_write_never_reaches_...)."""
    s1 = make_share(world)
    bearer, view = world.issue("mn", ["*"] if kind == "self" else [WILD], kind=kind,
                               profile="full", write=True)
    baseline = _readable(world, bearer)
    assert SHARED in baseline
    tamper_token(world, view.id, shared_repos=[s1])
    assert _readable(world, bearer) == baseline


def test_a_share_on_a_token_keeps_working_once_the_token_can_write(world):
    s1 = make_share(world)
    bearer, view = holder_token(world, [s1], own=[WILD])
    assert _readable(world, bearer) == {WILD, SHARED}
    tamper_token(world, view.id, allow_write=True)
    assert _readable(world, bearer) == {WILD, SHARED}
    decisions = _decisions(world, bearer)[1]
    assert decisions[SHARED].via_share == s1, "and it says it is a share, which a write refuses"
    assert decisions[WILD].via_share is None


@pytest.mark.parametrize(("profile", "write"), [("dev", False), ("full", False), ("full", True)])
def test_a_token_of_any_profile_can_be_issued_with_a_share(world, profile, write):
    s1 = make_share(world)
    bearer, view = holder_token(world, [s1], own=[WILD], profile=profile, write=write)
    assert view.shares == (s1,) and view.shares_apply
    assert _readable(world, bearer) == {WILD, SHARED}


# ─── T13: the full server does not honour a developer token ──────────


def test_a_developer_token_with_a_share_is_refused_by_the_full_servers_tools(world):
    from src.mcp_server.scopes import ScopeError

    s1 = make_share(world)
    world.as_(_holder(world, s1, own=[WILD]))
    tools = world.tools()
    for call in (lambda: tools["find_symbol"](name="handler", repo_slug=SHARED),
                 lambda: tools["list_repos"](),
                 lambda: tools["query_graph"](cypher="MATCH (s:Symbol) RETURN s.name",
                                              repo_slug=SHARED)):
        with pytest.raises(ScopeError):
            call()


# ─── T14: membership opens it, role and rank do not ──────────────────


@pytest.mark.parametrize(("kind", "profile"), READ_ONLY, ids=READ_ONLY_IDS)
@pytest.mark.parametrize("who", ["owner", "admin", "mg", "mr", "mn"])
@pytest.mark.parametrize("max_people", [1, 5])
def test_every_member_of_the_receiver_reads_it_by_role_with_each_read_only_token(
        world, who, kind, profile, max_people):
    """Nothing is named on any token, and the share has ONE place for five members:
    membership alone opens it, owner and plain member alike."""
    make_share(world, max_people=max_people)
    assert SHARED in _readable(world, _bearer(world, who, kind, profile=profile))


@pytest.mark.parametrize(("kind", "profile"), READ_ONLY, ids=READ_ONLY_IDS)
def test_a_global_administrator_who_is_not_a_member_of_the_receiver_does_not_read_it(
        world, kind, profile):
    make_share(world, max_people=25)
    reached = _readable(world, _bearer(world, "su", kind, profile=profile))
    assert SHARED not in reached and FOREIGN not in reached


@pytest.mark.parametrize(("kind", "profile"), READ_ONLY, ids=READ_ONLY_IDS)
def test_a_person_of_the_owner_who_is_not_a_member_of_the_receiver_reads_nothing_through_it(
        world, kind, profile):
    make_share(world)
    caller, access = _decisions(world, _bearer(world, "outsider", kind, profile=profile))
    assert caller.refused
    assert not any(d.researchable for d in access.values())


@pytest.mark.parametrize(("kind", "profile"), READ_ONLY, ids=READ_ONLY_IDS)
def test_a_member_the_owner_switched_off_reads_nothing_of_it_and_the_others_still_do(
        world, kind, profile):
    make_share(world, blocked=[world.users["mr"]])
    assert SHARED not in _readable(world, _bearer(world, "mr", kind, profile=profile))
    assert SHARED in _readable(world, _bearer(world, "mn", kind, profile=profile))


@pytest.mark.parametrize("kind", ["pat", "oauth_grant"])
def test_a_member_the_owner_switched_off_reads_nothing_though_the_share_is_named_on_their_token(
        world, kind, monkeypatch):
    from src.access import shares

    s1 = make_share(world, blocked=[world.users["mn"]])
    bearer, view = world.issue("mn", [WILD], kind=kind, profile="dev")
    tamper_token(world, view.id, shared_repos=[s1])
    assert _readable(world, bearer) == {WILD}
    monkeypatch.setattr(shares, "opened_to", lambda *a, **k: [])
    assert _readable(world, bearer) == {WILD}


@pytest.mark.parametrize("kind", ["self", "pat", "oauth_grant"])
def test_a_token_that_can_write_or_of_another_profile_gets_the_share_by_membership_too(
        world, kind):
    make_share(world)
    for who in ("owner", "mn"):
        assert SHARED in _readable(world, _bearer(world, who, kind, profile="full",
                                                  write=True)), who
        assert SHARED in _readable(world, _bearer(world, who, kind, profile="full")), who


@pytest.mark.parametrize(("kind", "profile"), READ_ONLY, ids=READ_ONLY_IDS)
def test_the_owners_repository_nobody_shared_is_out_of_reach_of_every_member_token(
        world, kind, profile):
    make_share(world)
    for who in ("owner", "admin", "mn"):
        assert FOREIGN not in _readable(world, _bearer(world, who, kind, profile=profile)), who


@pytest.mark.parametrize(("kind", "profile"), READ_ONLY, ids=READ_ONLY_IDS)
def test_a_share_that_ended_is_read_by_no_member_with_any_token(world, kind, profile):
    s1 = make_share(world)
    expired = make_share(world, slug=FOREIGN, expires_at=past(0.01))
    bearers = {who: _bearer(world, who, kind, profile=profile) for who in ("owner", "mn")}
    assert all(SHARED in _readable(world, b) for b in bearers.values())
    end_share(world, s1)
    for who, bearer in bearers.items():
        assert not ({SHARED, FOREIGN} & _readable(world, bearer)), (who, expired)


def test_membership_opens_it_on_the_next_call_for_a_token_made_before_the_share_existed(world):
    bearers = {who: _bearer(world, who, "pat") for who in ("owner", "mn")}
    assert all(SHARED not in _readable(world, b) for b in bearers.values())
    make_share(world, max_people=1)
    assert all(SHARED in _readable(world, b) for b in bearers.values())


@pytest.mark.parametrize("who", ["su", "owner", "admin", "mg", "mn"])
def test_a_session_principal_has_no_decision_for_it_by_role(world, who):
    from src.access.effective import Principal, effective_access

    make_share(world)
    dec = effective_access(
        Principal(world.users[who], who == "su", None), WS_A, [SHARED])[SHARED]
    assert not dec.researchable and dec.via_share is None


# ─── T15: leaving the workspace ends it, and coming back does not revive it ──


def _leave(world, who: str = "mn") -> None:
    from src.db.models import WorkspaceMember

    with world.session() as s:
        s.delete(s.get(WorkspaceMember, (WS_A, world.users[who])))
        s.commit()


def test_a_person_who_left_the_receiving_workspace_reads_nothing_through_it(world):
    s1 = make_share(world)
    bearer = _holder(world, s1, own=[WILD])
    assert _readable(world, bearer) == {WILD, SHARED}
    _leave(world)
    caller, access = _decisions(world, bearer)
    assert caller.refused
    assert not any(d.researchable for d in access.values())


@pytest.mark.parametrize(("kind", "profile"), READ_ONLY, ids=READ_ONLY_IDS)
def test_a_person_who_left_the_receiving_workspace_is_not_let_in_by_the_share_with_any_token(
        world, kind, profile):
    make_share(world)
    bearer = _bearer(world, "mn", kind, profile=profile, own=[WILD])
    assert SHARED in _readable(world, bearer)
    _leave(world)
    caller, access = _decisions(world, bearer)
    assert caller.refused
    assert not any(d.researchable for d in access.values())


def test_a_person_who_left_and_came_back_has_the_old_token_dead_and_the_share_with_it(world):
    from src.db.models import WorkspaceMember
    from src.mcp_server import token_store

    s1 = make_share(world)
    bearer, view = holder_token(world, [s1], own=[WILD])
    with world.session() as s:
        token_store.revoke_held(s, by="membership_removed:test", user_id=world.users["mn"],
                                workspace_ids=[WS_A])
        s.delete(s.get(WorkspaceMember, (WS_A, world.users["mn"])))
        s.commit()
    token_store.invalidate(view.id)
    with world.session() as s:
        s.add(WorkspaceMember(workspace_id=WS_A, user_id=world.users["mn"], role="member"))
        s.commit()
    assert _readable(world, bearer) == set()
    # membership is what opens it: a token made after the return reads it again
    assert SHARED in _readable(world, _bearer(world, "mn", "pat"))


# ─── T16: places ─────────────────────────────────────────────────────


def test_a_share_has_places_for_the_people_it_allows_and_no_more(world):
    from src.access import shares

    s1 = make_share(world, max_people=2)
    _holder(world, s1, who="mn")
    _holder(world, s1, who="mg")
    with world.session() as s:
        assert shares.has_room(s, s1, world.users["mn"]), "somebody who holds it already"
        assert not shares.has_room(s, s1, world.users["mr"]), "a third person"
        assert set(shares.holders(s, s1)) == {world.users["mn"], world.users["mg"]}


def test_one_person_with_two_tokens_takes_one_place(world):
    from src.access import shares

    s1 = make_share(world, max_people=1)
    _holder(world, s1, who="mn")
    _holder(world, s1, who="mn")
    with world.session() as s:
        assert len(shares.holders(s, s1)) == 1
        assert shares.has_room(s, s1, world.users["mn"])
        assert not shares.has_room(s, s1, world.users["mg"])


def test_only_a_token_the_share_can_work_on_takes_a_place(world):
    from src.access import shares

    s1 = make_share(world, max_people=2)
    from src.mcp_server import token_store

    _a, revoked = holder_token(world, [s1], who="mn")
    _b, other_kind = holder_token(world, [s1], who="mg")
    _c, writing = holder_token(world, [s1], who="mr")
    with world.session() as s:
        assert len(shares.holders(s, s1)) == 3, "the limit is checked when a token is added"
    with world.session() as s:
        token_store.revoke(s, revoked.id, world.users["su"])
    tamper_token(world, writing.id, allow_write=True)
    tamper_token(world, other_kind.id, kind="cli")
    with world.session() as s:
        assert set(shares.holders(s, s1)) == {world.users["mr"]}, (
            "a token that can write reads the share too, so it holds a place")
        assert shares.has_room(s, s1, world.users["mn"])


def test_an_oauth_grant_of_the_dev_profile_that_names_the_share_takes_a_place_like_a_pat(world):
    from src.access import shares

    s1 = make_share(world, max_people=2)
    holder_token(world, [s1], who="mn")
    _b, grant = world.issue("mg", [WILD], kind="oauth_grant", profile="dev")
    tamper_token(world, grant.id, shared_repos=[s1])
    with world.session() as s:
        assert set(shares.holders(s, s1)) == {world.users["mn"], world.users["mg"]}
        assert not shares.has_room(s, s1, world.users["mr"])
    tamper_token(world, grant.id, profile="full")           # the profile does not matter
    with world.session() as s:
        assert set(shares.holders(s, s1)) == {world.users["mn"], world.users["mg"]}
    tamper_token(world, grant.id, kind="cli")               # a kind the share cannot work on
    with world.session() as s:
        assert set(shares.holders(s, s1)) == {world.users["mn"]}


def test_the_ceiling_on_people_limits_how_many_are_named_and_not_how_many_read(world):
    from src.access import shares

    s1 = make_share(world, max_people=1)
    _holder(world, s1, who="mn")
    with world.session() as s:
        assert shares.has_room(s, s1, world.users["mn"])
        assert not shares.has_room(s, s1, world.users["mg"]), "no second person can be named"
    for who in ("owner", "admin", "mg", "mr", "mn"):
        assert SHARED in _readable(world, _bearer(world, who, "pat")), who


def test_reading_by_membership_takes_no_place(world):
    from src.access import shares

    s1 = make_share(world, max_people=1)
    for who in ("owner", "admin", "mg", "mr", "mn"):
        assert SHARED in _readable(world, _bearer(world, who, "self", profile="dev")), who
    with world.session() as s:
        assert shares.holders(s, s1) == {}
        assert shares.has_room(s, s1, world.users["mn"])


def test_a_share_cannot_be_narrowed_below_the_people_who_hold_it(world):
    from src.access import shares

    s1 = make_share(world, max_people=3)
    _holder(world, s1, who="mn")
    _holder(world, s1, who="mg")
    with world.session() as s, pytest.raises(shares.ShareError):
        shares.narrow(s, s1, max_people=1)
    with world.session() as s:
        assert shares.narrow(s, s1, max_people=2)["max_people"] == {"before": 3, "after": 2}


# ─── T17: what a token may be given ──────────────────────────────────


def test_a_share_of_another_workspace_a_revoked_one_and_a_made_up_one_all_read_no_such_share(
        world):
    from src.access import shares

    mine = make_share(world)
    theirs = make_share(world, grantee="wsid-c")
    revoked = make_share(world, slug=FOREIGN)
    end_share(world, revoked)
    given_by_us = make_share(world, slug=GRANTED, owner=WS_A, grantee=WS_B)
    expired = make_share(world, slug=RULED, owner=WS_A, grantee=WS_B, expires_at=past(1))
    messages = set()
    for bad in (theirs, revoked, given_by_us, expired, "00000000-0000-4000-8000-000000000000"):
        with world.session() as s, pytest.raises(shares.ShareError) as err:
            shares.check_attachable(s, [mine, bad], workspace_id=WS_A, user_id=world.users["mn"])
        messages.add(str(err.value))
    with world.session() as s, pytest.raises(shares.ShareError) as err:
        shares.check_attachable(s, ["not-an-id"], workspace_id=WS_A, user_id=world.users["mn"])
    messages.add(str(err.value))
    assert messages == {shares.NO_SUCH_SHARE}


def test_a_share_is_not_attachable_for_a_person_the_owner_switched_off(world):
    from src.access import shares

    s1 = make_share(world, blocked=[world.users["mn"]])
    with world.session() as s:
        with pytest.raises(shares.ShareError):
            shares.check_attachable(s, [s1], workspace_id=WS_A, user_id=world.users["mn"])
        assert shares.check_attachable(
            s, [s1, s1], workspace_id=WS_A, user_id=world.users["mg"]) == [s1]


def test_a_repository_the_receiver_has_too_is_not_attachable(world):
    from src.access import shares

    s1 = make_share(world)
    register_in(world, WS_A, SHARED)
    with world.session() as s, pytest.raises(shares.ShareError):
        shares.check_attachable(s, [s1], workspace_id=WS_A, user_id=world.users["mn"])


def test_no_share_is_attachable_and_nothing_is_the_empty_list(world):
    from src.access import shares

    with world.session() as s:
        assert shares.check_attachable(
            s, [], workspace_id=WS_A, user_id=world.users["mn"]) == []


def test_changing_the_shares_of_a_token_replaces_the_list_and_the_places_follow_at_once(world):
    from src.access import shares
    from src.mcp_server import token_store

    s1 = make_share(world)
    s2 = make_share(world, slug=FOREIGN)
    _bearer, view = holder_token(world, [s1], own=[WILD])

    def named() -> dict[str, set[str]]:
        with world.session() as s:
            return {sid: set(shares.holders(s, sid)) for sid in (s1, s2)}

    mn = world.users["mn"]
    assert named() == {s1: {mn}, s2: set()}
    with world.session() as s:
        token_store.update_row(s, view.id, shares=[s2])
    assert named() == {s1: set(), s2: {mn}}                # the list is replaced, not added to
    with world.session() as s:
        token_store.update_row(s, view.id, shares=[s1])
    assert named() == {s1: {mn}, s2: set()}
    with world.session() as s:
        token_store.update_row(s, view.id, shares=[])
    assert named() == {s1: set(), s2: set()}


def test_what_a_token_names_changes_its_places_and_not_what_its_holder_reads(world):
    """Membership opens every live share to the workspace, so naming one on a token (or
    taking it off) is only the superadmin's bookkeeping of who holds a place."""
    from src.mcp_server import token_store

    s1 = make_share(world)
    s2 = make_share(world, slug=FOREIGN)
    bearer, view = holder_token(world, [s1], own=[WILD])
    both = {WILD, SHARED, FOREIGN}
    assert _readable(world, bearer) == both
    for names in ([s2], [], [s1]):
        with world.session() as s:
            token_store.update_row(s, view.id, shares=names, patterns=[WILD])
        assert _readable(world, bearer) == both, names
    end_share(world, s2)                                    # ...and an ended share is over for all
    assert _readable(world, bearer) == {WILD, SHARED}


def test_a_token_cannot_be_left_with_nothing_to_read(world):
    from src.mcp_server import token_store

    s1 = make_share(world)
    _bearer, only_a_share = holder_token(world, [s1])
    with world.session() as s, pytest.raises(token_store.TokenError):
        token_store.update_row(s, only_a_share.id, shares=[])
    _bearer, only_a_repo = world.issue("mn", [WILD], kind="pat", profile="dev")
    with world.session() as s, pytest.raises(token_store.TokenError):
        token_store.update_row(s, only_a_repo.id, patterns=[])
    _bearer, both = holder_token(world, [s1], own=[WILD])
    with world.session() as s:                              # either may go while the other stays
        token_store.update_row(s, both.id, patterns=[])
    with world.session() as s:
        token_store.update_row(s, both.id, patterns=[WILD], shares=[])


# ─── T18: an empty list is "nothing of my own" ───────────────────────


def test_a_token_without_a_repository_or_a_share_cannot_be_issued(world):
    from src.mcp_server import token_store

    with pytest.raises(token_store.TokenError):
        world.issue("mn", [], kind="pat", profile="dev")


def test_a_token_whose_list_is_empty_in_the_database_reads_nothing_at_all(world):
    bearer, view = world.issue("mn", [WILD], kind="pat", profile="dev")
    tamper_token(world, view.id, repo_patterns=[])
    assert _readable(world, bearer) == set()


def test_a_token_whose_list_is_empty_in_the_database_has_nothing_of_its_own_beside_a_share(world):
    """Only what the share gives is read (and that is the member's own right): the empty
    list does not turn into "everything" when a share is live."""
    make_share(world)
    bearer, view = world.issue("mn", [WILD], kind="pat", profile="dev")
    tamper_token(world, view.id, repo_patterns=[])
    assert _readable(world, bearer) <= {SHARED}


def test_a_holder_whose_share_ended_is_left_with_nothing_rather_than_with_everything(world):
    s1 = make_share(world)
    bearer = _holder(world, s1)
    end_share(world, s1)
    assert _readable(world, bearer) == set()


def test_a_corrupt_column_names_no_share_and_takes_nothing_away_from_a_member(world):
    s1 = make_share(world)
    bearer, view = holder_token(world, [s1], own=[WILD])
    for junk in ("not a list", [42, None, "x"], {"id": s1}, [[s1]]):
        tamper_token(world, view.id, shared_repos=junk)
        assert _readable(world, bearer) == {WILD, SHARED}, junk


def test_a_corrupt_column_opens_nothing_for_a_person_the_owner_switched_off(world):
    s1 = make_share(world, blocked=[world.users["mn"]])
    bearer, view = holder_token(world, [s1], own=[WILD], who="mn")
    for junk in ([s1], "not a list", [42, None, "x"], {"id": s1}, [[s1]]):
        tamper_token(world, view.id, shared_repos=junk)
        assert _readable(world, bearer) == {WILD}, junk


# ─── the dev tools: only a member with a read-only token gets an answer ───


def _answers(slug: str) -> dict[str, str]:
    from src.mcp_server.dev_profile import tools_find, tools_grep, tools_read, tools_refs
    from src.mcp_server.howto import run_howto

    return {
        "find": tools_find.run("handler", repo=slug),
        "outline": tools_read.outline(slug, "src/app.py"),
        "read": tools_read.read_symbol(slug, "handler"),
        "refs": tools_refs.run(slug, "helper"),
        "grep": tools_grep.run(SHARED_MARKER, repo=slug),
        "map": tools_read.repo_map(slug),
        "howto": run_howto("config", slug),
    }


def _blank(text: str, slug: str) -> str:
    """The answer with the asked slug blanked, and the suggestions in one order:
    `similar:` ranks the caller's OWN repositories by likeness to the typed name,
    so two different names rank the same set differently."""
    def ordered(m: re.Match) -> str:
        return "similar: " + ", ".join(sorted(m.group(1).split(", ")))

    return re.sub(r"similar: (.*)", ordered, text.replace(slug, "<slug>"))


def test_the_holder_gets_an_answer_from_every_dev_tool(world):
    from src.mcp_server.dev_profile.access import NOT_ACCESSIBLE

    s1 = make_share(world)
    world.as_(_holder(world, s1, own=[WILD]))
    for tool, text in _answers(SHARED).items():
        assert NOT_ACCESSIBLE not in text, tool
        assert SHARED in text, tool
    assert SHARED_MARKER in _answers(SHARED)["read"]


@pytest.mark.parametrize(("kind", "profile"), DEV_TOOLS, ids=DEV_TOOLS_IDS)
def test_a_member_with_nothing_named_on_the_token_gets_an_answer_from_every_dev_tool(
        world, kind, profile):
    from src.mcp_server.dev_profile.access import NOT_ACCESSIBLE

    make_share(world, max_people=1)
    world.as_(_bearer(world, "mn", kind, profile=profile, own=[WILD]))
    for tool, text in _answers(SHARED).items():
        assert NOT_ACCESSIBLE not in text, tool
        assert SHARED in text, tool
    assert SHARED_MARKER in _answers(SHARED)["read"]


def test_the_holders_repository_list_names_it_beside_their_own(world):
    from src.mcp_server.dev_profile import tools_repos

    s1 = make_share(world)
    world.as_(_holder(world, s1, own=[WILD]))
    listed = tools_repos.run()
    assert WILD in listed and SHARED in listed
    assert GRANTED not in listed and FOREIGN not in listed


@pytest.mark.parametrize(("kind", "profile"), DEV_TOOLS, ids=DEV_TOOLS_IDS)
def test_a_members_repository_list_names_the_share_and_not_the_owners_other_repository(
        world, kind, profile):
    from src.mcp_server.dev_profile import tools_repos

    make_share(world)
    world.as_(_bearer(world, "mn", kind, profile=profile, own=[WILD]))
    listed = tools_repos.run()
    assert SHARED in listed and FOREIGN not in listed


def _non_readers(world) -> dict[str, str]:
    """Developer credentials that must not read SHARED even though a live share to their
    workspace exists: somebody who is not a member of the receiver, and people the owner
    switched it off for. (A token that can write or has another profile has no developer
    tools at all; the readable-set tests above cover those.)"""
    live = make_share(world, blocked=[world.users["mr"]])
    out = {
        "pat-star-of-a-global-administrator": world.issue("su", ["*"], kind="pat",
                                                          profile="dev")[0],
        "self-of-a-global-administrator": world.self_token("su", profile="dev")[0],
        "oauth-grant-of-a-global-administrator": world.issue("su", ["*"], kind="oauth_grant",
                                                             profile="dev")[0],
        "pat-names-the-slug": world.issue("su", [SHARED], kind="pat", profile="dev")[0],
        "pat-switched-off": world.issue("mr", ["*"], kind="pat", profile="dev")[0],
        "self-switched-off": world.self_token("mr", profile="dev")[0],
        "oauth-grant-switched-off": world.issue("mr", ["*"], kind="oauth_grant",
                                                profile="dev")[0],
        "holder-switched-off": holder_token(world, [live], who="mr")[0],
    }
    elsewhere = make_share(world, slug=SHARED, grantee="wsid-c")
    out["holder-of-a-share-for-another-workspace"] = holder_token(
        world, [elsewhere], own=[WILD], who="mr")[0]
    return out


def test_whoever_does_not_read_it_gets_the_answer_for_a_repository_that_does_not_exist(world):
    for label, bearer in _non_readers(world).items():
        world.as_(bearer)
        ghost = {k: _blank(v, GHOST) for k, v in _answers(GHOST).items()}
        shared = {k: _blank(v, SHARED) for k, v in _answers(SHARED).items()}
        assert shared == ghost, label


def test_no_listing_of_whoever_does_not_read_it_names_the_shared_repository(world):
    from src.mcp_server.dev_profile import tools_find, tools_repos

    for label, bearer in _non_readers(world).items():
        world.as_(bearer)
        assert SHARED not in tools_repos.run(), label
        # `similar:` suggests only what the caller can read.
        assert SHARED not in tools_find.run("x", repo="github_bco-shard"), label


def test_the_owners_other_repository_gets_the_answer_for_a_repository_that_does_not_exist(world):
    """Only SHARED is shared: B's other repository stays a ghost for every member."""
    make_share(world)
    for kind, profile in DEV_TOOLS:
        world.as_(_bearer(world, "mn", kind, profile=profile, own=[WILD]))
        ghost = {k: _blank(v, GHOST) for k, v in _answers(GHOST).items()}
        foreign = {k: _blank(v, FOREIGN) for k, v in _answers(FOREIGN).items()}
        assert foreign == ghost, (kind, profile)


def test_an_ended_share_leaves_the_holder_with_the_ghost_answer(world):
    s1 = make_share(world)
    bearer = _holder(world, s1, own=[WILD])
    world.as_(bearer)
    assert SHARED_MARKER in _answers(SHARED)["read"]
    end_share(world, s1)
    ghost = {k: _blank(v, GHOST) for k, v in _answers(GHOST).items()}
    assert {k: _blank(v, SHARED) for k, v in _answers(SHARED).items()} == ghost
