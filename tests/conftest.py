"""Suite-wide fixtures.

Seat limits (src/users/seats.py) are process state: the licence code registers
what the licence in force allows, and the registration outlives the app that
made it. A test that applied a licence granting two seats would otherwise hand
two seats to every test that runs after it. So each test starts and ends on the
community limits (five seats, and the single-sign-on allowance of five people,
src/ee/sso/allowance.py) — a test that wants a licensed installation applies
one itself, inside the test.

Where the suite keeps its data. The settings default to folders under the
developer's home (``~/ObsidianVaults/code-analysis`` for the vault,
``~/code-analysis`` for the workspace, ``~/code-analysis/review-cache``), so a
test that set only ``WORKSPACE_DIR`` still wrote its notes into the developer's
own vault. For the whole run those three settings point at a scratch folder
(:func:`_scratch_data_dirs`), and every ``Settings`` a test builds is checked
(:func:`real_home_guard`): one that resolves the vault or the workspace under
the real home stops the test. A test that sets its own folders (``tmp_path``)
overrides the scratch ones as it always did.
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# src/agent/cli_env.py asks the REAL SDK which CLI it would start, through
# `claude_agent_sdk._internal.transport.subprocess_cli`. Many engine tests put a
# fake `claude_agent_sdk` module in sys.modules; that dotted import then only
# worked when an earlier test had already loaded the real submodule, so the
# same file passed in the full suite and failed on its own. Loading it here,
# before any test can swap the package, makes the order irrelevant: a dotted
# import is answered from sys.modules by its full name.
import claude_agent_sdk._internal.transport.subprocess_cli  # noqa: E402,F401
import pytest
from sqlalchemy import types as sa_types
from sqlalchemy.ext.compiler import compiles


def _real_homes() -> tuple[Path, ...]:
    """The homes of the person running the tests, read before any test can change ``HOME``."""
    homes = {Path(os.path.expanduser("~"))}
    try:
        import pwd

        homes.add(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except (ImportError, KeyError):  # pragma: no cover - no passwd database (Windows)
        pass
    return tuple(sorted({h.resolve() for h in homes}))


REAL_HOMES = _real_homes()

#: The settings whose default is a folder under the home, and the folder of the scratch root they get.
_HOME_DEFAULTS = {
    "VAULT_DIR": "vault",
    "WORKSPACE_DIR": "workspace",
    "REVIEW_LOCAL_CACHE_DIR": "review-cache",
}


def _point_home_defaults_at_scratch() -> Path:
    """Set the folders before collection imports anything: some modules build a
    store at import time (the metrics collector opens the review-run store, the
    credential store is a singleton), and those read the settings long before a
    session fixture runs, so they would open the real home."""
    root = Path(tempfile.mkdtemp(prefix="celmis-test-data-"))
    # Nothing else owns this folder, so without this every run left one behind in the
    # system temp dir. Removed when the interpreter exits; atexit runs the handlers
    # last-in first-out, so whatever was imported later has had its say by then.
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    for var, sub in _HOME_DEFAULTS.items():
        os.environ[var] = str(root / sub)
    return root


IMPORT_TIME_DATA_ROOT = _point_home_defaults_at_scratch()
# Pack semantic indexing would call a real embedder after every pack upload; the tests of
# that feature switch it on for themselves.
os.environ.setdefault("CELMIS_PACK_SEMANTIC", "0")


# The models and migrations are written for Postgres, and the suite runs them on SQLite.
# There a UUID column was created as `UUID`, a type name SQLite reads as NUMERIC. The driver
# writes a UUID as 32 hex characters, and SQLite turns that text into a number when it looks
# like one: only digits, or digits with one `e` ("5487062e3669...", 1.4 in a million uuid4s).
# The row came back holding a float or an int, and SQLAlchemy failed with "'float' object
# has no attribute 'replace'". A suite makes tens of thousands of ids, so now and then a
# test failed at random. CHAR(32) has TEXT affinity, so the id comes back as it was written.
# Postgres, the database the product runs on, keeps its native uuid type.
@compiles(sa_types.UUID, "sqlite")
def _uuid_is_text_on_sqlite(_type, _compiler, **_kw) -> str:
    return "CHAR(32)"


def _within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _clear_settings() -> None:
    from src.config import get_settings

    get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def _web_session_table(tmp_path_factory):
    """Every sign-in now stores a refresh credential in `oauth_refresh_tokens`,
    and linking an existing account to Google or single sign-on revokes the
    account's earlier credentials there and in `mcp_tokens`, and consumes its
    waiting codes in `oauth_auth_codes`.

    A throwaway SQLite file stands in for Postgres so the many tests that
    sign somebody up through a bare router need no database. A test that
    installs its own engine still wins (it replaces `_ENGINE`).
    """
    from sqlalchemy import create_engine, event

    import src.llm.budget as budget
    from src.db.models import McpToken, OAuthAuthCode, OAuthRefreshToken

    engine = create_engine(f"sqlite:///{tmp_path_factory.mktemp('web-session-db') / 'c.db'}")
    from tests.api.rbac_world import _sqlite_booleans

    event.listen(engine, "connect", _sqlite_booleans)
    OAuthRefreshToken.__table__.create(engine)
    McpToken.__table__.create(engine)
    OAuthAuthCode.__table__.create(engine)
    previous = budget._ENGINE
    if previous is None:
        budget._ENGINE = engine
    yield
    budget._ENGINE = previous


@pytest.fixture(scope="session", autouse=True)
def _scratch_data_dirs(tmp_path_factory):
    """The vault, the workspace and the review cache are scratch folders for the whole run."""
    root = tmp_path_factory.mktemp("celmis-data")
    with pytest.MonkeyPatch.context() as patch:
        for var, sub in _HOME_DEFAULTS.items():
            patch.setenv(var, str(root / sub))
        _clear_settings()  # whatever was read before this point read the home
        yield root
    _clear_settings()


@dataclass
class RealHomeGuard:
    """What :func:`real_home_guard` knows: where the real homes are and what it has stopped."""

    safe: tuple[Path, ...]
    violations: list[str] = field(default_factory=list)

    def under_real_home(self, path: Path | str) -> bool:
        """True for a path inside the developer's home that is not scratch space (a pytest tmp dir)."""
        p = Path(path).expanduser().resolve()
        if any(_within(p, s) for s in self.safe):
            return False
        return any(_within(p, home) for home in REAL_HOMES)

    def check(self, what: str, path: Path | str) -> None:
        if self.under_real_home(path):
            message = (f"{what} resolves to {path}, under the real home: a test must point it at a "
                       "scratch folder (tmp_path, or the VAULT_DIR / WORKSPACE_DIR the suite sets)")
            self.violations.append(message)
            raise AssertionError(message)  # the code under test may swallow it: it is also reported at teardown


@pytest.fixture
def _forget_settings_after_a_real_workspace(request):
    """Asked for BEFORE ``monkeypatch``, so it ends after it: the settings read while a test
    had the real workspace are not handed to the next test."""
    yield
    if request.node.get_closest_marker("real_workspace") is not None:
        _clear_settings()


@pytest.fixture(autouse=True)
def real_home_guard(request, _forget_settings_after_a_real_workspace, monkeypatch, tmp_path_factory,
                    _scratch_data_dirs):
    """Stops a test that resolves the vault or the workspace to a folder under the real home.

    A test marked ``real_workspace`` reads the developer's own clones and graphs (the opt-in
    smoke tests of ``CELMIS_REAL_REPO``): its workspace is the real one, its vault still scratch.
    """
    from src import config

    real_workspace = request.node.get_closest_marker("real_workspace") is not None
    if real_workspace:
        monkeypatch.delenv("WORKSPACE_DIR", raising=False)
        _clear_settings()
    guard = RealHomeGuard(safe=(Path(tempfile.gettempdir()).resolve(), _scratch_data_dirs.resolve(),
                                tmp_path_factory.getbasetemp().resolve()))
    settings_init, repo_vault_path = config.Settings.__init__, config.Settings.repo_vault_path

    def init(self, *args, **kwargs):
        settings_init(self, *args, **kwargs)
        guard.check("vault_dir", self.vault_dir)
        if not real_workspace:
            guard.check("workspace_dir", self.workspace_dir)

    def vault_path(self, repo_slug):
        path = repo_vault_path(self, repo_slug)
        guard.check("the vault of a repository", path)
        return path

    monkeypatch.setattr(config.Settings, "__init__", init)
    monkeypatch.setattr(config.Settings, "repo_vault_path", vault_path)
    yield guard
    assert not guard.violations, "\n".join(guard.violations)


def _community_limits() -> None:
    from src.users import seats

    seats.clear_licence_limits()
    try:
        from src.ee.sso import allowance
    except ImportError:  # a build without the enterprise package
        return
    allowance.clear()


@pytest.fixture(autouse=True)
def _community_seat_limits():
    _community_limits()
    yield
    _community_limits()


@pytest.fixture(autouse=True)
def _review_model_preflight_off(monkeypatch):
    """Reviews in tests run without a model behind them. The preflight (a real
    request through the review's LLM client) is off unless a test turns it on
    with ``monkeypatch.setenv("CELMIS_REVIEW_MODEL_PREFLIGHT", "on")``."""
    monkeypatch.setenv("CELMIS_REVIEW_MODEL_PREFLIGHT", "off")
    from src.review import model_preflight

    model_preflight.reset_cache()
    yield
    model_preflight.reset_cache()


# ── internet names that resolve to the internet ──────────────────────────────
# `is_private_destination` (src/security/egress.py) decides by RESOLVED address,
# on purpose: a compose service called `ollama` must pass the private-network
# switch. So a test asserting "the switch opens the LAN, not the internet" with
# a real name depends on the resolver of the machine it runs on. Some GitHub
# Actions runners resolve api.github.com, GitHub's own API, to a private
# address that also answers; the guard then lets it through, as it should,
# and the test fails with "DID NOT RAISE EgressBlockedError" on whichever
# shard landed on that runner, whatever files ran before it.
#
# Tests that need such a name to be public ask for this fixture. It answers the
# lookup for these names with a fixed public address, given as a literal IP so
# no query leaves the machine; every other name (127.0.0.1, the local test
# servers) goes to the real resolver. The rule under test runs unchanged.

#: Public addresses of these services, so a request that slipped past the guard
#: would go where it would go in production.
PUBLIC_ADDRESSES = {
    "api.github.com": "140.82.112.6",
    "api.openai.com": "162.159.140.245",
    "generativelanguage.googleapis.com": "142.250.74.10",
}


@pytest.fixture
def internet_names_resolve_publicly(monkeypatch):
    """Resolve the names in :data:`PUBLIC_ADDRESSES` to their public address.

    Patched on the `socket` module, where `is_private_destination` and the
    httpx connectors look names up, so the sync and async clients see the same
    answer. `monkeypatch` puts the real resolver back after the test.
    """
    import ipaddress
    import socket

    # Worthless if one of these is not public: the tests would pass because the
    # guard refused a private address, not because it refused the internet.
    for name, ip in PUBLIC_ADDRESSES.items():
        assert ipaddress.ip_address(ip).is_global, (name, ip)

    real = socket.getaddrinfo

    def resolve(host, port, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        return real(PUBLIC_ADDRESSES.get((name or "").lower(), host), port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    return PUBLIC_ADDRESSES


# ── CI shards ────────────────────────────────────────────────────────────────
# CELMIS_TEST_SHARD="i/n" (1-based) keeps only shard i of n and deselects the
# rest, so CI runs the suite as n parallel jobs instead of one 40-minute job.
# The unit is a test FILE, never a single test: a module's fixtures, its
# setup order and anything it shares between its tests stay in one process.
# Files go to shards by test count, largest first, each to the lightest shard
# so far (ties by name), so every job sees the same split from the same
# collection and the shards come out about even. Unset, nothing changes.
# The variable is taken out of the environment as this file loads, so a test
# that starts pytest in a subprocess (several do, to watch a guard fire) runs
# its child suite whole instead of deselecting it down to nothing.
_SHARD_SPEC = os.environ.pop("CELMIS_TEST_SHARD", "").strip()


def pytest_collection_modifyitems(config, items):
    spec = _SHARD_SPEC
    if not spec:
        return
    index, total = (int(part) for part in spec.split("/", 1))
    if not 1 <= index <= total:
        raise pytest.UsageError(f"CELMIS_TEST_SHARD={spec!r}: want i/n with 1 <= i <= n")
    per_file: dict[str, int] = {}
    for item in items:
        per_file[item.nodeid.split("::", 1)[0]] = per_file.get(item.nodeid.split("::", 1)[0], 0) + 1
    load = [0] * total
    shard_of: dict[str, int] = {}
    for path, count in sorted(per_file.items(), key=lambda kv: (-kv[1], kv[0])):
        lightest = min(range(total), key=lambda s: (load[s], s))
        shard_of[path] = lightest
        load[lightest] += count
    keep, drop = [], []
    for item in items:
        (keep if shard_of[item.nodeid.split("::", 1)[0]] == index - 1 else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
    items[:] = keep
