"""Backups were world-readable and carried the credential key; restore unpacked anything.

backup.sh wrote with the default umask (a 0755 directory of 0644 files, on the
NAS share the docs suggest), and the data archive included
`secrets/.master.key`, the key to every stored token, even on installs that take
the key from the environment. restore.sh ran `cd / && tar xzf -` in the API
container on whatever archive it was handed, as the user that owns /app.
"""

from __future__ import annotations

import io
import os
import pathlib
import stat
import subprocess
import tarfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]

FAKE_DOCKER = r"""#!/bin/sh
echo "$*" >> "$FAKE_LOG"
case "$*" in
  *"test -n"*) exit "$FAKE_KEY_IN_ENV_STATUS" ;;
  *pg_dump*) printf 'PGDMP' ;;
  *"tar czf"*) printf 'archive' ;;
esac
exit 0
"""


def _backup(tmp_path: pathlib.Path, key_in_env: bool) -> tuple[subprocess.CompletedProcess, pathlib.Path, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    log = tmp_path / "docker.log"
    dest = tmp_path / "backups"
    old = os.umask(0o022)
    try:
        done = subprocess.run(
            ["bash", str(ROOT / "scripts" / "backup.sh")], cwd=tmp_path,
            capture_output=True, text=True,
            env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
                 "BACKUP_DIR": str(dest), "FAKE_LOG": str(log),
                 "FAKE_KEY_IN_ENV_STATUS": "0" if key_in_env else "1"})
    finally:
        os.umask(old)
    return done, dest, log.read_text()


def _mode(p: pathlib.Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_a_backup_set_is_readable_by_its_owner_only(tmp_path) -> None:
    done, dest, _ = _backup(tmp_path, key_in_env=True)
    assert done.returncode == 0, done.stdout + done.stderr
    files = sorted(dest.iterdir())
    assert files, "no backup was written"
    assert _mode(dest) == 0o700
    for f in files:
        assert _mode(f) == 0o600, f.name


def test_the_archive_leaves_the_keys_out_when_the_env_holds_the_key(tmp_path) -> None:
    _, _, log = _backup(tmp_path, key_in_env=True)
    tar_calls = [ln for ln in log.splitlines() if "tar czf" in ln]
    assert tar_calls
    for call in tar_calls:
        assert ".master.key" in call and "jwt.key" in call, call


def test_where_the_file_is_the_only_key_it_is_kept_and_the_operator_is_told(tmp_path) -> None:
    done, _, log = _backup(tmp_path, key_in_env=False)
    tar_calls = [ln for ln in log.splitlines() if "tar czf" in ln]
    assert all(".master.key" not in c and "jwt.key" in c for c in tar_calls)
    assert "CREDENTIAL_MASTER_KEY" in done.stderr


def _archive(path: pathlib.Path, members: list[tarfile.TarInfo]) -> str:
    with tarfile.open(path, "w:gz") as tar:
        for m in members:
            data = b"x" if m.isfile() else None
            if data is not None:
                m.size = len(data)
            tar.addfile(m, io.BytesIO(data) if data is not None else None)
    return str(path)


def _file(name: str) -> tarfile.TarInfo:
    return tarfile.TarInfo(name)


def _link(name: str, target: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = tarfile.SYMTYPE
    info.linkname = target
    return info


@pytest.fixture
def archive_root():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "backup_archive_root", ROOT / "scripts" / "backup_archive_root.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.archive_root


def test_a_backup_of_the_data_directory_goes_back_to_the_workspace(tmp_path, archive_root) -> None:
    assert archive_root(_archive(tmp_path / "a.tgz", [_file("data/secrets/users.db")])) == "/workspace"
    assert archive_root(_archive(tmp_path / "b.tgz", [_file("workspace/data/vault/x.md")])) == "/"


@pytest.mark.parametrize("members", [
    [_file("data/ok.db"), _file("app/src/api/main.py")],
    [_file("data/../app/src/api/main.py")],
    [_file("/app/src/api/main.py")],
    [_link("data/secrets", "/app/src")],
    [_file("data/a"), _file("workspace/data/b")],
])
def test_anything_but_data_is_refused(tmp_path, archive_root, members) -> None:
    with pytest.raises(ValueError):
        archive_root(_archive(tmp_path / "bad.tgz", members))


def test_restore_checks_the_archive_first_and_extracts_only_where_it_belongs() -> None:
    text = (ROOT / "scripts" / "restore.sh").read_text()
    assert "cd / && tar xzf" not in text
    assert "backup_archive_root.py" in text
    assert text.index("backup_archive_root.py") < text.index("DROP DATABASE")
    assert '--no-same-owner' in text and '-C "$DATA_ROOT"' in text
