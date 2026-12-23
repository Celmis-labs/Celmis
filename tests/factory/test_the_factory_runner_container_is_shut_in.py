"""The factory-runner's compose services (design §17.4): what they hold and
what they reach.

The runner's network has no gateway, so neither the runner nor an agent it
starts reaches the internet or the host; it carries no secret and no volume
of the api's; and its one-shot init succeeds on every ``docker compose up``,
not only the first (root needs FOWNER to chmod a directory it no longer
owns, or the runner never starts again).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from src.factory.runner import refuse_secrets

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]


def test_the_runner_s_network_reaches_nothing_outside():
    # factory_net to the api, factory_engine_host_net to engine-host: both
    # internal, so neither is a way out.
    assert SERVICES["factory-runner"]["networks"] == ["factory_net", "factory_engine_host_net"]
    for net in ("factory_net", "factory_engine_host_net"):
        assert COMPOSE["networks"][net].get("internal") is True, net
    others = [name for name, svc in SERVICES.items() if name not in ("api", "factory-runner")
              and "factory_net" in (svc.get("networks") or [])]
    assert others == []


def test_the_runner_holds_no_secret_and_nothing_of_the_api_s():
    runner = SERVICES["factory-runner"]
    env = {k: str(v) for k, v in runner["environment"].items()}
    refuse_secrets(env)
    assert "env_file" not in runner
    api_volumes = {str(v).split(":", 1)[0] for v in SERVICES["api"].get("volumes", [])
                   if isinstance(v, str)}
    runner_sources = {str(v).split(":", 1)[0] if isinstance(v, str) else v["source"]
                      for v in runner["volumes"]}
    assert not runner_sources & api_volumes
    assert runner["user"] != SERVICES["api"].get("user") and runner["user"].startswith("10010")
    assert runner["read_only"] is True and runner["cap_drop"] == ["ALL"]


def test_the_init_step_succeeds_again_on_a_directory_it_already_gave_away():
    init = SERVICES["factory-runner-init"]
    script = init["entrypoint"][-1]
    assert "chmod" in script and "chown" in script
    # chmod by root of a directory owned by 10010 needs CAP_FOWNER once ALL is dropped.
    assert init["cap_drop"] == ["ALL"]
    assert {"CHOWN", "FOWNER"} <= set(init["cap_add"])
    depends = SERVICES["factory-runner"]["depends_on"]
    assert depends["factory-runner-init"]["condition"] == "service_completed_successfully"


def _mebibytes(size: str) -> int:
    units = {"k": 1 / 1024, "m": 1, "g": 1024}
    size = size.strip().lower()
    return int(float(size[:-1]) * units[size[-1]]) if size[-1] in units else int(size) // 2**20


def test_the_runner_s_memory_holds_its_work_tmpfs_and_itself():
    # A tmpfs's pages count against the container's memory limit: a /work as
    # large as the limit gets the runner OOM-killed with a large tree in it.
    runner = SERVICES["factory-runner"]
    work = next(t for t in runner["tmpfs"] if t.startswith("/work:"))
    work_size = next(o.split("=", 1)[1] for o in work.split(":", 1)[1].split(",")
                     if o.startswith("size="))
    assert _mebibytes(str(runner["mem_limit"])) >= _mebibytes(work_size) + 512
