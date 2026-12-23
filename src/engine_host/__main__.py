"""``python -m src.engine_host``: serve engine-host (compose profile ``factory``)."""

from __future__ import annotations

import logging
import os
import sys

import uvicorn

from src.engine_host.app import create_app
from src.engine_host.config import ConfigError, EngineHostConfig, load_or_create_secret
from src.engine_host.docker import DockerApi


def socket_problem(cfg: EngineHostConfig) -> str | None:
    """Why the Docker socket cannot be used, in words an operator acts on."""
    try:
        st = os.stat(cfg.docker_socket)
    except FileNotFoundError:
        return f"no Docker socket at {cfg.docker_socket} (mount it into this container)"
    except OSError as exc:
        return f"cannot see the Docker socket at {cfg.docker_socket}: {exc.strerror}"
    if not os.access(cfg.docker_socket, os.R_OK | os.W_OK):
        return (f"no permission on {cfg.docker_socket} (its group is {st.st_gid}; set "
                f"CELMIS_DOCKER_GID={st.st_gid} so compose adds this container to it)")
    return None


def main() -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        cfg = EngineHostConfig.from_env()
        secret = load_or_create_secret(cfg.secret_file, cfg.secret_gid)
    except (ConfigError, OSError) as exc:
        print(f"engine-host: {exc}", file=sys.stderr)
        return 2
    problem = socket_problem(cfg)
    if problem:
        print(f"engine-host: {problem}", file=sys.stderr)
        return 2
    app = create_app(cfg, DockerApi(cfg), secret)
    uvicorn.run(app, host=cfg.bind, port=cfg.port, log_level="info", access_log=False,
                proxy_headers=False, server_header=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
