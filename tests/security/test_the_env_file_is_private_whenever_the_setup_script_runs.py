"""scripts/init-env.sh made .env private only when it had something to fill.

`cp .env.example .env` created the file with the default umask (0644), the
secrets were written into it, and `chmod 600` ran inside the "something was
filled" branch. A .env written by hand or by an older version, run through the
script again, stayed readable by every local user, and the script still closed
with ".env is chmod 600".
"""

from __future__ import annotations

import os
import pathlib
import stat
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "init-env.sh"


def _run(env_path: pathlib.Path) -> subprocess.CompletedProcess:
    old = os.umask(0o022)            # an ordinary shell's umask
    try:
        return subprocess.run([str(SCRIPT)], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, "CELMIS_ENV_FILE": str(env_path)})
    finally:
        os.umask(old)


def _mode(path: pathlib.Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_a_new_env_is_private(tmp_path) -> None:
    env_path = tmp_path / ".env"
    done = _run(env_path)
    assert done.returncode in (0, 3), done.stdout + done.stderr
    assert _mode(env_path) == 0o600


def test_an_env_with_nothing_to_fill_is_made_private_too(tmp_path) -> None:
    env_path = tmp_path / ".env"
    _run(env_path)
    env_path.chmod(0o644)            # loosened by hand, or made before the script
    again = _run(env_path)
    assert "nothing to fill" in again.stdout, again.stdout + again.stderr
    assert _mode(env_path) == 0o600, "the script said chmod 600 and left it readable"


def test_check_only_changes_nothing(tmp_path) -> None:
    env_path = tmp_path / ".env"
    _run(env_path)
    env_path.chmod(0o640)
    subprocess.run([str(SCRIPT), "--check"], cwd=ROOT, capture_output=True, text=True,
                   env={**os.environ, "CELMIS_ENV_FILE": str(env_path)})
    assert _mode(env_path) == 0o640
