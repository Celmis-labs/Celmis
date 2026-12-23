"""The LiteLLM gateway connected to Postgres as the cluster superuser.

Its DATABASE_URL used POSTGRES_USER, the role the postgres image makes a
superuser and that owns the Celmis database, so SQL that a bug in the
third-party proxy let through ran with every tenant's data in reach (and
`COPY … TO PROGRAM` on the database host). litellm-init now gives the proxy a
role of its own, LOGIN and nothing more, that owns its database and everything
in it, on an existing install too.
"""

from __future__ import annotations

import os
import pathlib
import re
import subprocess

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _services() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]


def _interpolate(text: str, env: dict[str, str]) -> str:
    """Compose's `${A}`, `${A:-default}` (nested defaults included)."""
    def one(s: str, i: int) -> tuple[str, int]:
        # s[i:] starts just after "${"
        name = re.match(r"[A-Z0-9_]+", s[i:]).group(0)
        i += len(name)
        if s[i] == "}":
            return env.get(name, ""), i + 1
        assert s[i:i + 2] == ":-", s[i:]
        i += 2
        default, i = walk(s, i, stop="}")
        return (env.get(name) or default), i + 1

    def walk(s: str, i: int, stop: str | None = None) -> tuple[str, int]:
        out = []
        while i < len(s) and (stop is None or s[i] != stop):
            if s.startswith("${", i):
                val, i = one(s, i + 2)
                out.append(val)
            else:
                out.append(s[i])
                i += 1
        return "".join(out), i

    return walk(text, 0)[0]


ENV = {"POSTGRES_USER": "analyzer", "POSTGRES_PASSWORD": "superuser-pw",
       "LITELLM_DB_PASSWORD": "gateway-pw"}


def test_the_proxy_connects_as_its_own_role_with_its_own_password() -> None:
    url = _interpolate(_services()["litellm"]["environment"]["DATABASE_URL"], ENV)
    assert url.startswith("postgresql://litellm:gateway-pw@postgres:5432/"), url
    assert "analyzer" not in url and "superuser-pw" not in url


def test_an_env_from_before_still_connects_as_the_unprivileged_role() -> None:
    old_env = {k: v for k, v in ENV.items() if k != "LITELLM_DB_PASSWORD"}
    url = _interpolate(_services()["litellm"]["environment"]["DATABASE_URL"], old_env)
    assert url.startswith("postgresql://litellm:superuser-pw@"), url
    init_env = _services()["litellm-init"]["environment"]
    assert _interpolate(init_env["LITELLM_DB_PASSWORD"], old_env) == "superuser-pw"


def test_the_setup_script_fills_the_gateway_password() -> None:
    assert '"LITELLM_DB_PASSWORD"' in (ROOT / "scripts" / "init-env.sh").read_text()


FAKE_PSQL = r"""#!/bin/sh
{ echo "ARGS $*"; [ -t 0 ] || cat; echo "--"; } >> "$FAKE_LOG"
case "$*" in
  *"pg_database WHERE datname"*) [ -n "$FAKE_DB_EXISTS" ] && echo 1 ;;
  *"SELECT 1"*) echo 1 ;;
esac
exit 0
"""


def _run_init(tmp_path: pathlib.Path, db_exists: bool) -> tuple[subprocess.CompletedProcess, str]:
    script = _services()["litellm-init"]["entrypoint"][2].replace("$$", "$")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("psql", "createdb"):
        (bin_dir / tool).write_text(FAKE_PSQL)
        (bin_dir / tool).chmod(0o755)
    log = tmp_path / "sql.log"
    done = subprocess.run(
        ["sh", "-c", script], capture_output=True, text=True, stdin=subprocess.DEVNULL,
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_LOG": str(log),
             "FAKE_DB_EXISTS": "1" if db_exists else "",
             "PGUSER": "analyzer", "LITELLM_DB": "litellm",
             "LITELLM_DB_PASSWORD": "gateway-pw",
             "LITELLM_MASTER_KEY": "sk-" + "a" * 20, "LITELLM_SALT_KEY": "b" * 20})
    return done, log.read_text() if log.exists() else ""


def test_init_makes_a_role_without_privileges(tmp_path) -> None:
    done, log = _run_init(tmp_path, db_exists=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "CREATE ROLE %I LOGIN" in log
    for word in ("NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOREPLICATION", "NOBYPASSRLS"):
        assert word in log, word
    assert "ARGS -O litellm litellm" in log, "a new database is created owned by the role"


def test_an_existing_database_is_handed_to_the_role(tmp_path) -> None:
    done, log = _run_init(tmp_path, db_exists=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert 'ALTER DATABASE :"db" OWNER TO :"role"' in log
    assert "ALTER SCHEMA public OWNER" in log
    assert "--single-transaction" in log
