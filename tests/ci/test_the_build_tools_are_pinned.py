"""The tools that build the images are fixed by files in the repository.

pip-audit rode into the API image as `uv pip install pip-audit` and pnpm into
the web image as `corepack prepare pnpm@latest`: each took whatever was newest
on the day the layer was built, outside every lock file. A malicious or broken
release of either would have reached the next published image without a single
change here. These are structural checks on files, so each asserts a line.
"""

from __future__ import annotations

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text()
WEB_DOCKERFILE = (ROOT / "web/Dockerfile").read_text()
WEB_PACKAGE = json.loads((ROOT / "web/package.json").read_text())
CI = (ROOT / ".github/workflows/ci.yml").read_text()
PIP_AUDIT_IN = (ROOT / "deploy/pip-audit/requirements.in").read_text()
PIP_AUDIT_TXT = (ROOT / "deploy/pip-audit/requirements.txt").read_text()


def _version(text: str, name: str) -> tuple[int, ...]:
    m = re.search(rf"^{re.escape(name)}==([\d.]+) \\$", text, re.M)
    assert m, f"{name} is not pinned in the compiled requirements"
    return tuple(int(x) for x in m.group(1).split("."))


def test_pip_audit_is_installed_from_a_pinned_file_that_checks_hashes():
    install = re.search(r"uv pip install[^\n]*\\\n[^\n]*requirements[^\n]*", DOCKERFILE)
    assert install, "the pip-audit install line is gone"
    assert "--require-hashes" in install.group(0)
    assert "-r /tmp/pip-audit-requirements.txt" in install.group(0)
    assert "COPY deploy/pip-audit/requirements.txt /tmp/pip-audit-requirements.txt" in DOCKERFILE
    # A bare `uv pip install ... pip-audit` is the unpinned install it replaced.
    assert not re.search(r"uv pip install[^\n]*\bpip-audit\b(?!-requirements)", DOCKERFILE)


def test_every_pip_audit_requirement_is_an_exact_version_with_hashes():
    blocks = re.split(r"\n(?=[A-Za-z0-9][A-Za-z0-9._-]*==)", PIP_AUDIT_TXT)
    pinned = [b for b in blocks if re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*==", b)]
    assert len(pinned) >= 20
    for block in pinned:
        assert re.search(r"--hash=sha256:[0-9a-f]{64}", block), block.splitlines()[0]
    # No requirement line that is not a pin (a range cannot be hash-checked).
    for line in PIP_AUDIT_TXT.splitlines():
        if line and not line.startswith((" ", "#")):
            assert "==" in line, line


def test_pip_audit_is_one_exact_release_and_its_floors_hold():
    assert re.search(r"^pip-audit==\d+\.\d+\.\d+$", PIP_AUDIT_IN, re.M)
    pinned = re.search(r"^pip-audit==([\d.]+)$", PIP_AUDIT_IN, re.M).group(1)
    assert f"\npip-audit=={pinned} \\\n" in PIP_AUDIT_TXT   # the compiled file is the input's
    assert _version(PIP_AUDIT_TXT, "msgpack") >= (1, 2, 4)
    assert _version(PIP_AUDIT_TXT, "urllib3") >= (2, 8, 0)
    assert _version(PIP_AUDIT_TXT, "filelock") >= (4, 2, 1)


def test_pnpm_is_one_exact_release_in_package_json_and_the_web_image():
    spec = WEB_PACKAGE["packageManager"]
    m = re.fullmatch(r"pnpm@(\d+\.\d+\.\d+)", spec)
    assert m, f"packageManager must be an exact pnpm release, got {spec!r}"
    version = m.group(1)
    arg = re.search(r"^ARG PNPM_VERSION=(\S+)$", WEB_DOCKERFILE, re.M)
    assert arg and arg.group(1) == version, "web/Dockerfile and package.json disagree on pnpm"
    assert re.search(r"^ARG PNPM_SHA512=[0-9a-f]{128}$", WEB_DOCKERFILE, re.M)
    assert "pnpm@latest" not in re.sub(r"(?m)^#.*$", "", WEB_DOCKERFILE)


def test_both_web_stages_install_the_pinned_pnpm_and_check_its_hash():
    prepares = re.findall(r"^RUN corepack enable && corepack prepare ([^\n]+)$", WEB_DOCKERFILE, re.M)
    assert len(prepares) == 2   # deps and builder
    for line in prepares:
        assert line == '"pnpm@${PNPM_VERSION}+sha512.${PNPM_SHA512}" --activate'


def test_ci_takes_pnpm_from_package_json_and_not_from_a_second_number():
    action = CI.split("pnpm/action-setup@v4", 1)[1].split("- uses:", 1)[0]
    assert "package_json_file: web/package.json" in action
    assert not re.search(r"^\s*version:", action, re.M)
