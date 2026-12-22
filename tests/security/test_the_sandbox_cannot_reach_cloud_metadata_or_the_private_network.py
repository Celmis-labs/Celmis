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

DNS was let through to ANY address on port 53, ahead of the drops, so the
sandbox could talk to every internal resolver and every tcp/53 service in the
VPC. It is now let through to the resolvers dockerd forwards to and nothing
else. The host's resolver configuration is a stand-in file too: what this
machine's resolv.conf says has no bearing on these tests.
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
    settings = text[start:text.index("\n", text.index(': "${SANDBOX_RESOLV_FILES:=', start))]
    bodies = []
    for name in ("_nft_celmis_table", "_block_host_sockets", "_block_published_ports",
                 "_inward_ranges", "_sandbox_resolvers", "_block_inward_destinations",
                 "block_sandbox_to_host"):
        found = re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.S | re.M)
        assert found, f"{name} is gone from the deploy script"
        bodies.append(found.group(0))
    return settings + "\n" + "\n".join(bodies)


#: A VPC's own resolver at its base+2 address and AWS's link-local one, as a
#: cloud host's resolv.conf names them; plus the loopback stub and an IPv6
#: entry that must not turn into rules.
_RESOLV_CONF = (
    "# generated\nsearch ec2.internal\nnameserver 10.0.0.2\n"
    "nameserver 169.254.169.253\nnameserver 127.0.0.53\nnameserver fd00:ec2::253\n"
)


def _host_dns(tmp_path: Path, resolv: str, daemon_json: str | None) -> dict[str, str]:
    """Stand-in resolver files for the script, in place of this machine's."""
    conf = tmp_path / "resolv.conf"
    conf.write_text(resolv)
    daemon = tmp_path / "daemon.json"
    if daemon_json is None:
        daemon.unlink(missing_ok=True)
    else:
        daemon.write_text(daemon_json)
    return {"SANDBOX_RESOLV_FILES": str(conf), "SANDBOX_DOCKER_DAEMON_JSON": str(daemon)}


def _run(tmp_path: Path, tail: str, env_lines: str, resolv: str,
         daemon_json: str | None, nft_body: str = "exit 1\n",
         iptables: bool = True) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "iptables"
    if iptables:
        fake.write_text(f"#!{sys.executable}\n{_FAKE_IPTABLES}")
    else:
        fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    nft = bin_dir / "nft"
    nft.write_text("#!/bin/sh\n" + nft_body)
    nft.chmod(0o755)
    (tmp_path / ".env").write_text(env_lines)
    state = tmp_path / "fw.json"
    program = "set -euo pipefail\nlog() { :; }\n" + _definitions() + "\n" + tail
    return subprocess.run(
        ["bash", "-c", program], cwd=tmp_path, capture_output=True, text=True,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_FW_STATE": str(state),
             "NFT_LOG": str(tmp_path / "nft.log"),
             **_host_dns(tmp_path, resolv, daemon_json)},
        check=False, timeout=30,
    )


def _install(tmp_path: Path, env_lines: str = "", resolv: str = _RESOLV_CONF,
             daemon_json: str | None = None) -> dict:
    """Run block_sandbox_to_host with the stand-ins; return the chains it left."""
    done = _run(tmp_path, f'block_sandbox_to_host "{SUBNET}"\n', env_lines, resolv,
                daemon_json)
    assert done.returncode == 0, done.stderr
    return json.loads((tmp_path / "fw.json").read_text())


def _resolvers(tmp_path: Path, env_lines: str = "", resolv: str = _RESOLV_CONF,
               daemon_json: str | None = None) -> list[str]:
    done = _run(tmp_path, "_sandbox_resolvers\n", env_lines, resolv, daemon_json)
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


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
    for proto in ("udp", "tcp"):
        assert _verdict(chains, "DOCKER-USER", "10.0.0.2", proto, 53) == "RETURN"
        assert _verdict(chains, "DOCKER-USER", "169.254.169.253", proto, 53) == "RETURN"


@pytest.mark.parametrize("dst", ["10.0.0.5", "192.168.1.1", "172.16.0.53", "100.64.0.1",
                                 "169.254.169.254"])
def test_port_53_on_a_private_address_that_is_not_the_resolver_is_dropped(chains, dst) -> None:
    assert _verdict(chains, "DOCKER-USER", dst, "udp", 53) == "DROP"
    assert _verdict(chains, "DOCKER-USER", dst, "tcp", 53) == "DROP"


def test_the_resolver_answers_dns_and_nothing_else(chains) -> None:
    assert _verdict(chains, "DOCKER-USER", "10.0.0.2", "tcp", 22) == "DROP"
    assert _verdict(chains, "DOCKER-USER", "169.254.169.253", "tcp", 80) == "DROP"


def test_no_port_53_rule_goes_without_a_destination(chains) -> None:
    for rule in chains["CELMIS-SANDBOX-OUT"]:
        if _flag(rule, "--dport") == "53":
            assert _flag(rule, "-d"), f"DNS to anywhere: {rule}"


def test_a_public_resolver_stays_reachable_without_an_exemption(tmp_path) -> None:
    chains = _install(tmp_path, resolv="")
    assert _verdict(chains, "DOCKER-USER", "1.1.1.1", "udp", 53) == "RETURN"
    assert _verdict(chains, "DOCKER-USER", "10.0.0.2", "udp", 53) == "DROP"


def test_the_resolvers_are_the_hosts_and_not_loopback_or_ipv6(tmp_path) -> None:
    assert _resolvers(tmp_path) == ["10.0.0.2", "169.254.169.253"]


def test_a_dns_list_in_daemon_json_is_what_dockerd_forwards_to(tmp_path) -> None:
    daemon = '{\n  "log-driver": "json-file",\n  "dns": ["10.8.0.2",\n "8.8.8.8"],\n' \
             '  "dns-search": ["corp"]\n}'
    assert _resolvers(tmp_path, daemon_json=daemon) == ["10.8.0.2", "8.8.8.8"]
    assert _resolvers(tmp_path, daemon_json='{"log-driver": "local"}') == [
        "10.0.0.2", "169.254.169.253"]


def test_an_operator_can_name_the_resolvers(tmp_path) -> None:
    chains = _install(tmp_path, "CELMIS_SANDBOX_DNS_RESOLVERS=10.9.0.53, 10.9.1.53\n")
    assert _verdict(chains, "DOCKER-USER", "10.9.0.53", "udp", 53) == "RETURN"
    assert _verdict(chains, "DOCKER-USER", "10.9.1.53", "tcp", 53) == "RETURN"
    assert _verdict(chains, "DOCKER-USER", "10.0.0.2", "udp", 53) == "DROP"


def test_a_resolver_setting_that_is_not_an_address_becomes_no_rule(tmp_path) -> None:
    named = _resolvers(tmp_path, "CELMIS_SANDBOX_DNS_RESOLVERS=10.0.0.0/8,$(reboot),10.1.0.2\n")
    assert named == ["10.1.0.2"]


def test_the_nft_fallback_limits_dns_to_the_resolver_too(tmp_path) -> None:
    """No iptables: the same chain in nft, with every port-53 rule aimed."""
    record = 'printf \'%s\\n\' "$*" >> "$NFT_LOG"\nexit 0\n'
    done = _run(tmp_path, f'_block_inward_destinations "{SUBNET}"\n', "", _RESOLV_CONF,
                None, nft_body=record, iptables=False)
    assert done.returncode == 0, done.stderr
    rules = (tmp_path / "nft.log").read_text().splitlines()
    dns = [r for r in rules if "dport 53" in r]
    assert dns, rules
    assert all("ip daddr 10.0.0.2 " in r or "ip daddr 169.254.169.253 " in r for r in dns), dns
    assert {r.split()[-4] for r in dns} == {"udp", "tcp"}
    drops = [r for r in rules if r.endswith(" drop")]
    assert drops and rules.index(drops[0]) > max(rules.index(r) for r in dns)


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
    assert "_sandbox_resolvers" in unit, "a reboot would bring back DNS to anywhere"
    assert not re.search(r"-A CELMIS-SANDBOX-OUT -p \w+ --dport 53", unit), (
        "the boot unit lets port 53 out to any address"
    )
    assert "${INWARD_UNIT}" in unit, "the unit is built and never written"
