# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Enterprise features, mounted under a valid licence (single sign-on also
within its free allowance, below).

The AGPL application knows exactly one thing about this package: the guarded
call in ``src/api/main.py``::

    try:
        from src.ee import mount_enterprise
    except ImportError:
        ...  # a build without src/ee is the community edition
    else:
        mount_enterprise(app)

Everything else follows from the route table. ``/api/capabilities`` derives
"available" from what is mounted, so a feature this function does not mount
is reported off and the frontend hides it — no second list to keep in step.

What it leaves on the app for others to read is ``app.state.celmis_license``:
the licence SUMMARY (customer, expiry, features) or None. Never the token.
With several keys (src/ee/license.py, "A SET OF KEYS") it is the summary of
the aggregate: the union of the features of the valid keys, and the seats of
the paid ones.

APPLIED AT START-UP, AND AGAIN AT RUNTIME
-----------------------------------------
``mount_enterprise`` is the first call of :func:`apply_license`, which is
idempotent and may be called again while the process runs — that is what
``PUT /api/license`` and ``DELETE /api/license`` (``src/ee/license_router.py``)
do. Each call makes the route table match the licence in force:

* a feature the licence grants and that is not mounted is mounted, once;
* a feature that is mounted and no longer granted (the licence was removed,
  or replaced by one that drops it) is UNMOUNTED — its routes are taken out of
  the table, so ``/api/capabilities`` reports it off on the next request
  (except an allowance feature, below);
* ``app.state.celmis_license`` is replaced, so the edition follows at once.

And behind the route table, every enterprise route still asks the licence in
force on each request (:func:`_still_licensed`): a request that was routed a
moment before a removal, or a licence that lapses while the process runs, is
answered 403 rather than served.

The licence router itself is mounted always, licensed or not — it is how a
community installation becomes an enterprise one.

THE SSO ALLOWANCE
-----------------
Single sign-on is the one feature mounted WITHOUT a licence that grants it
(:data:`ALLOWANCE_FEATURES`): LICENSE_EE lets an installation use it in
production or for internal use while no more than five people sign in through
it. So ``sso`` is mounted whatever the licence says, and what the licence
changes is the limit — not whether the route exists. The limit is checked by
``src/ee/sso/allowance.py`` (the sign-in route calls it, and it hooks into
``src/users/seats.py`` so that reactivating a single-sign-on account asks it
too), and :func:`apply_license` is what tells it, and the seat count, what the
licence in force allows: ``seats`` and ``sso_seats``, or the community limits
when there is no licence. Existing SSO people always sign in; only a sixth NEW
one is refused. For this feature :func:`_still_licensed` therefore refuses
nothing — a licence that lapses returns the installation to the allowance, it
does not unmount SSO and it does not switch anybody off.

OUTSIDE THE API PROCESS
-----------------------
A seat limit is also enforced by the command line (``analyzer auth google``
adds a person), which has no app to mount a licence on. :func:`publish_seat_limits`
reads the configured licence and tells the seat code what it allows, nothing
more; the CLI calls it through the same guarded import the API uses.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from src.ee import installation, license_store
from src.ee.license import KeyState, License, Loaded, load
from src.ee.sso import allowance
from src.users import seats

logger = logging.getLogger(__name__)

#: Where the licence summary is left on `app.state`. Read by
#: src/api/routers/capabilities.py by name, so that file imports nothing here.
STATE_ATTR = "celmis_license"
#: Where the runtime licensing state lives on `app.state`. Private to src/ee.
RUNTIME_ATTR = "celmis_ee"
#: Features that are mounted without a licence that grants them, because
#: LICENSE_EE gives them an allowance (see the module docstring). Their limit
#: is enforced per person (src/ee/sso/allowance.py), not by the route table.
ALLOWANCE_FEATURES: tuple[str, ...] = ("sso",)


@dataclass
class Runtime:
    """What this process knows about its licence. Never the token."""

    #: The environment the licence is read from; None means `os.environ`
    #: (always, in a real process — an explicit mapping is for tests). Kept
    #: out of the repr: the mapping may hold the token itself.
    env: dict[str, str] | None = field(default=None, repr=False)
    license: License | None = None
    #: "env_key" | "env_file" | "ui" | None — see src/ee/license.py.
    source: str | None = None
    #: Why a licence that was given is not in force, e.g. "expired".
    problem: str | None = None
    #: Every key of the set, valid or not (src/ee/license.py KeyState).
    keys: tuple[KeyState, ...] = ()
    #: feature → the route objects its mount added to `app.router.routes`.
    mounted: dict[str, list[Any]] = field(default_factory=dict)
    license_router_mounted: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def runtime(app: Any) -> Runtime:
    state = getattr(app.state, RUNTIME_ATTR, None)
    if not isinstance(state, Runtime):
        state = Runtime()
        setattr(app.state, RUNTIME_ATTR, state)
    return state


def _router_for(feature: str) -> APIRouter:
    """Imported per feature, so a licence for one feature never imports the
    other's dependencies."""
    if feature == "sso":
        from src.ee.sso.router import router
        return router
    if feature == "analytics":
        # Review analytics and productivity metrics are one licence line, so
        # one mount, one licence check and one unmount for both.
        from src.ee.analytics.productivity_router import router as productivity
        from src.ee.analytics.router import router as review

        both = APIRouter()
        both.include_router(review)
        both.include_router(productivity)
        return both
    if feature == "sharing":
        # Only the two acts that give another workspace more of a repository.
        # Enforcing, narrowing and ending a share are AGPL and always mounted
        # (src/api/routers/sharing.py), so a lapsed licence leaves every share that
        # exists running to its own end and takes only the making of new ones away.
        from src.ee.sharing.router import router
        return router
    if feature == "factory":
        # The licensed acts of the Software Factory: a task typed in by hand, who
        # may use it, and the runner protocol, combined in src/ee/factory/routes.py.
        # The reads (src/api/routers/factory.py) are AGPL and mounted whenever the
        # factory is on, so a lapsed licence leaves everything that exists readable.
        from src.ee.factory.routes import licensed_router
        return licensed_router
    raise KeyError(feature)


def _still_licensed(feature: str) -> Callable[..., None]:
    """Per-request check against the licence IN FORCE NOW.

    The licence is verified when it is applied, and a process can easily
    outlive it — or have it removed or replaced from the UI. Without this a
    router mounted on day 364 would keep serving on day 400, and a request
    routed just before a removal would still be served.

    It asks the set of keys applied last (at start-up, or by a change in the
    UI) and each key's expiry; it does not read the environment again. A key
    taken out of CELMIS_LICENSE_KEY / CELMIS_LICENSE_FILE therefore stays in
    force until the process restarts.
    """

    def dependency(request: Request) -> None:
        lic = runtime(request.app).license
        if feature in ALLOWANCE_FEATURES:
            # Allowance mode: no licence, an expired one, or one for other
            # features still leaves the feature running for the free allowance
            # of people. How many is the check in src/ee/sso/allowance.py.
            return
        if lic is None or not lic.grants(feature):
            logger.warning("license_feature_not_in_force feature=%s", feature)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This feature needs a Celmis Enterprise licence that grants it",
            )
        now = datetime.now(UTC)
        # The aggregate's own expiry is the last key's; the feature lapses
        # with the last key that grants it.
        if lic.expired(now) or now >= lic.expires_for(feature):
            logger.warning("license_expired_at_runtime feature=%s", feature)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="The Celmis Enterprise licence for this feature has expired",
            )
        if feature == "factory":
            # A trial is paused while the clock is set back (design §17.6
            # item 8): the same check on every request, not only at a change.
            from src.ee.factory import entitlement

            problem = entitlement.trial_problem(lic, now)
            if problem is not None:
                logger.warning("license_trial_paused feature=%s reason=%s", feature, problem)
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"The Software Factory trial is paused: {problem}",
                )

    return dependency


def _mount_feature(app: Any, feature: str) -> list[Any]:
    before = {id(r) for r in app.router.routes}
    app.include_router(_router_for(feature),
                       dependencies=[Depends(_still_licensed(feature))])
    return [r for r in app.router.routes if id(r) not in before]


def _unmount(app: Any, routes: list[Any]) -> None:
    gone = {id(r) for r in routes}
    # A new list, assigned in one step, rather than removing in place: the
    # router iterates `routes` while matching a request.
    app.router.routes = [r for r in app.router.routes if id(r) not in gone]


def _mount_license_router(app: Any, rt: Runtime) -> None:
    if rt.license_router_mounted:
        return
    from src.ee.license_router import router

    app.include_router(router)
    rt.license_router_mounted = True


def _publish_seat_limits(lic: License | None) -> None:
    """Tell the seat code and the single sign-on check what the licence in
    force allows. None, or no paid key (a trial never grants seats): back to
    the community limits. Each paid key is registered with its own expiry,
    so a key that lapses while the process runs takes only its own seats
    away — and, as always, nobody who already has an account is switched off
    by it."""
    sources = lic.seat_sources() if lic is not None else ()
    if not sources:
        seats.clear_licence_limits()
        allowance.clear()
        return
    seats.set_licence_grants([(k.seats, k.expires_at) for k in sources])
    allowance.publish_grants([
        (k.sso_allowance(allowance.FREE_SSO_SEATS), k.grants("sso"), k.expires_at)
        for k in sources
    ])


def apply_license(app: Any, loaded: Loaded) -> Runtime:
    """Make the app match `loaded`: mount what it grants, unmount what it no
    longer grants, publish the summary. Idempotent — applying the same
    licence twice changes nothing and mounts nothing twice."""
    rt = runtime(app)
    with rt.lock:
        _mount_license_router(app, rt)
        lic = loaded.license
        rt.license, rt.source, rt.problem = lic, loaded.source, loaded.problem
        rt.keys = loaded.keys
        wanted = (set(lic.features) if lic is not None else set()) | set(ALLOWANCE_FEATURES)
        if not _factory_enabled():
            # The operator's switch (CELMIS_FACTORY_ENABLED) is off: a licence
            # that grants the factory mounts nothing of it, the runner API and
            # its data plane included.
            wanted.discard("factory")
        _publish_seat_limits(lic)
        changed = False
        for feature in sorted(set(rt.mounted) - wanted):
            _unmount(app, rt.mounted.pop(feature))
            logger.info("enterprise_feature_unmounted feature=%s", feature)
            changed = True
        for feature in sorted(wanted - set(rt.mounted)):
            try:
                rt.mounted[feature] = _mount_feature(app, feature)
            except KeyError:
                # A feature granted with nothing to mount yet (`factory_outcomes`).
                continue
            logger.info("enterprise_feature_mounted feature=%s", feature)
            changed = True
        if changed:
            # FastAPI memoises the schema; capabilities reads it.
            app.openapi_schema = None
        setattr(app.state, STATE_ATTR, lic.summary() if lic else None)
        # What the AGPL factory status says about the licence; computed per call.
        from src.ee.factory import entitlement

        entitlement.publish(app, rt)
    return rt


def load_configured(env: dict[str, str] | None = None) -> Loaded:
    """Read the keys from their sources (the environment, else the UI store)
    and verify them, with this installation's id and trial ledger
    (src/ee/installation.py) — which are only touched when a trial key is
    among them. May block on the database: call it off the event loop."""
    return load(env, stored=license_store.read_token,
                installation_id=installation.installation_id,
                trial_gate=installation.admit_trial)


def reload_license(app: Any) -> Runtime:
    """Read the licence again from its sources and apply it."""
    rt = runtime(app)
    return apply_license(app, load_configured(rt.env))


def publish_seat_limits(env: dict[str, str] | None = None) -> License | None:
    """Read the configured licence (the environment, then the one saved from
    the UI) and publish the limits it allows — for a process that adds people
    but has no app to mount a licence on, such as the command line. Mounts
    nothing. Never raises for a licence problem: no valid licence is the
    community limits. Returns the licence, or None."""
    lic = load_configured(env).license
    _publish_seat_limits(lic)
    return lic


def mount_enterprise(app: Any, *, env: dict[str, str] | None = None) -> License | None:
    """Mount every enterprise feature the configured licence grants, and the
    licence router (always).

    Returns the licence (or None) for the caller's log line. Never raises for
    a licence problem: an installation without a valid licence is the
    community edition, not a broken process.
    """
    runtime(app).env = env
    if _factory_enabled():
        _start_factory_pipeline_with(app)
    return reload_license(app).license


def _factory_enabled() -> bool:
    """Whether the operator turned the Software Factory on
    (CELMIS_FACTORY_ENABLED, src/config.py). Off: no factory route, no
    pipeline worker, no result hook, whatever the licence grants."""
    from src.config import get_settings

    return bool(get_settings().factory_enabled)


def _start_factory_pipeline_with(app: Any) -> None:
    """Start the factory pipeline's worker with the app, stop it with the app
    (src/ee/factory/pipeline.py). Registered once per app; the worker acts
    only while the licence in force grants ``factory``, so a licence added
    later in the UI needs no restart."""
    if getattr(app.state, "celmis_factory_pipeline_hooked", False):
        return
    app.state.celmis_factory_pipeline_hooked = True

    async def start() -> None:
        try:
            # First: its result hook runs before the pipeline's (winddown.py).
            from src.ee.factory import winddown

            winddown.start_worker(app)
        except Exception as exc:  # noqa: BLE001 — the API runs without it
            logger.warning("factory_wind_down_start_failed err=%s", type(exc).__name__)
        try:
            # GitHub and GitLab issue events from the review receiver.
            from src.ee.factory import tracker_webhooks

            tracker_webhooks.install(app)
        except Exception as exc:  # noqa: BLE001 — the API runs without it
            logger.warning("factory_issue_events_not_taken err=%s", type(exc).__name__)
        try:
            # Trackers with a polling interval, read that often.
            from src.ee.factory import tracker_poll

            tracker_poll.start_worker(app)
        except Exception as exc:  # noqa: BLE001 — the API runs without it
            logger.warning("factory_tracker_poll_start_failed err=%s", type(exc).__name__)
        try:
            # Progress written back to the issues, with the connection's token.
            from src.ee.factory import tracker_writeback

            tracker_writeback.start_worker(app)
        except Exception as exc:  # noqa: BLE001 — the API runs without it
            logger.warning("factory_writeback_start_failed err=%s", type(exc).__name__)
        try:
            from src.ee.factory import pipeline

            pipeline.start_worker(app)
        except Exception as exc:  # noqa: BLE001 — the API runs without the factory's worker
            logger.warning("factory_pipeline_start_failed err=%s", type(exc).__name__)

    async def stop() -> None:
        from src.ee.factory import pipeline, winddown

        pipeline.stop_worker()
        winddown.stop_worker()
        from src.ee.factory import tracker_poll, tracker_webhooks, tracker_writeback

        tracker_webhooks.uninstall()
        tracker_poll.stop_worker()
        tracker_writeback.stop_worker()

    app.router.add_event_handler("startup", start)
    app.router.add_event_handler("shutdown", stop)


__all__ = ["ALLOWANCE_FEATURES", "RUNTIME_ATTR", "STATE_ATTR", "Runtime", "apply_license",
           "load_configured", "mount_enterprise", "publish_seat_limits", "reload_license",
           "runtime"]
