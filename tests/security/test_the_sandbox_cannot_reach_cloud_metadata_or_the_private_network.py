"""The sandbox runs a repository's own code, with the internet open on purpose.

The deploy blocked two things for the sandbox subnet: the host's own sockets
(INPUT) and container ports published on it (DNAT'd, forwarded). Forwarded,
masqueraded traffic to anything else was routed: 169.254.169.254, which hands a
cloud VM's credentials or cloud-init user-data to whoever asks, and the private
ranges, which are the operator's LAN or VPC.

These tests run the deploy script's own firewall functions against a stand-in
`iptables` that keeps its chains in a file, then walk the chains the way the
kernel does for a packet from the sandbox. Nothing here touches a real
firewall: the stand-in is first on PATH and `nft` is a stand-in that refuses.
"""

from __future__ import annotations

import ipaddress
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy-on-server.sh"
SUBNET = "172.28.90.0/24"
SANDBOX = "172.28.90.7"

_FAKE_IPTABLES = r'''
import json, os, sys
state = os.environ["FAKE_FW_STATE"]
try:
    chains = json.load(open(state))
except FileNotFoundError:
    chains = {"INPUT": [], "FORWARD": []}
args = sys.argv[1:]
op, chain, rest = args[0], args[1], args[2:]
code = 0
if op == "-N":
    code = 1 if chain in chains else 0
    chains.setdefault(chain, [])
elif op == "-F":
    if chain in chains:
        chains[chain] = []
    else:
        code = 1
elif op == "-A":
    chains.setdefault(chain, []).append(rest)
elif op == "-I":
    chains.setdefault(chain, []).insert(int(rest[0]) - 1, rest[1:])
elif op == "-C":
    code = 0 if rest in chains.get(chain, []) else 1
json.dump(chains, open(state, "w"))
sys.exit(code)
'''


def _definitions() -> str:
    """The script's own firewall functions and range settings, nothing else."""
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("SANDBOX_LINK_LOCAL=")
    settings = text[start:text.index("\n", text.index(': "${SANDBOX_PRIVATE_OK:=', start))]
    bodies = []
    for name in ("_nft_celmis_table", "_block_host_sockets", "_block_published_ports",
                 "_inward_ranges", "_block_inward_destinations", "block_sandbox_to_host"):
        found = re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.S | re.M)
        assert found, f"{name} is gone from the deploy script"
        bodies.append(found.group(0))
    return settings + "\n" + "\n".join(bodies)


def _install(tmp_path: Path, env_lines: str = "") -> dict:
    """Run block_sandbox_to_host with the stand-ins; return the chains it left."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "iptables"
    fake.write_text(f"#!{sys.executable}\n{_FAKE_IPTABLES}")
    fake.chmod(0o755)
    nft = bin_dir / "nft"
    nft.write_text("#!/bin/sh\nexit 1\n")
    nft.chmod(0o755)
    (tmp_path / ".env").write_text(env_lines)
    state = tmp_path / "fw.json"
    program = ("log() { :; }\n" + _definitions()
               + f'\nblock_sandbox_to_host "{SUBNET}"\n')
    done = subprocess.run(
        ["bash", "-c", program], cwd=tmp_path, capture_output=True, text=True,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_FW_STATE": str(state)},
        check=False, timeout=30,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(state.read_text())


def _flag(rule: list[str], name: str) -> str | None:
    return rule[rule.index(name) + 1] if name in rule else None


def _verdict(chains: dict, chain: str, dst: str, proto: str = "tcp", dport: int = 443) -> str:
    """What the forwarding path does with a new packet from the sandbox."""
    for rule in chains.get(chain, []):
        src = _flag(rule, "-s")
        if src and ipaddress.ip_address(SANDBOX) not in ipaddress.ip_network(src):
            continue
        want = _flag(rule, "-d")
        if want and ipaddress.ip_address(dst) not in ipaddress.ip_network(want):
            continue
        if _flag(rule, "-p") and _flag(rule, "-p") != proto:
            continue
        if _flag(rule, "--dport") and int(_flag(rule, "--dport")) != dport:
            continue
        if "--ctstate" in rule:
            continue    # a new outbound connection is not destination-NAT'd
        target = _flag(rule, "-j")
        if target == "DROP":
            return "DROP"
        if target == "RETURN":
            return "RETURN"
        if target in chains and _verdict(chains, target, dst, proto, dport) == "DROP":
            return "DROP"
    return "RETURN"


@pytest.fixture
def chains(tmp_path) -> dict:
    return _install(tmp_path)


@pytest.mark.parametrize("dst", ["169.254.169.254", "169.254.170.2"])
def test_the_cloud_metadata_address_is_dropped(chains, dst) -> None:
    assert _verdict(chains, "DOCKER-USER", dst) == "DROP"
    assert _verdict(chains, "DOCKER-USER", dst, "tcp", 80) == "DROP"


@pytest.mark.parametrize("dst", ["10.0.0.5", "192.168.1.10", "172.16.4.4", "100.64.0.9"])
def test_the_private_network_is_dropped(chains, dst) -> None:
    assert _verdict(chains, "DOCKER-USER", dst) == "DROP"


@pytest.mark.parametrize("dst", ["1.1.1.1", "140.82.112.3", "151.101.1.63"])
def test_the_internet_stays_open(chains, dst) -> None:
    assert _verdict(chains, "DOCKER-USER", dst) == "RETURN"


def test_the_api_on_the_same_bridge_stays_reachable(chains) -> None:
    assert _verdict(chains, "DOCKER-USER", "172.28.90.2", "tcp", 8000) == "RETURN"


def test_a_vpc_resolver_still_answers_dns(chains) -> None:
    assert _verdict(chains, "DOCKER-USER", "10.0.0.2", "udp", 53) == "RETURN"
    assert _verdict(chains, "DOCKER-USER", "169.254.169.253", "udp", 53) == "RETURN"


def test_a_second_deploy_leaves_one_chain_not_two(tmp_path) -> None:
    first = _install(tmp_path)
    again = _install(tmp_path)
    assert again["CELMIS-SANDBOX-OUT"] == first["CELMIS-SANDBOX-OUT"]
    jumps = [r for r in again["DOCKER-USER"] if "CELMIS-SANDBOX-OUT" in r]
    assert len(jumps) == 1


def test_an_operator_can_open_the_private_network_but_never_metadata(tmp_path) -> None:
    chains = _install(tmp_path, "CELMIS_SANDBOX_REACHES_PRIVATE_NETWORK=1\n")
    assert _verdict(chains, "DOCKER-USER", "10.0.0.5") == "RETURN"
    assert _verdict(chains, "DOCKER-USER", "169.254.169.254") == "DROP"


def test_the_boot_unit_reinstates_the_same_chain() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    unit = text[text.index("INWARD_UNIT="):text.index("\nUNIT\n")]
    assert "CELMIS-SANDBOX-OUT" in unit and "_inward_ranges" in unit
    assert "${INWARD_UNIT}" in unit, "the unit is built and never written"
