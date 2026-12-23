"""A published version, and `latest`, could be rebuilt from any branch.

release.yml ran on a workflow_dispatch from any ref, with that ref's copy of
the workflow, and checked out `ref: <tag name>`, which resolves to a BRANCH of
that name first. Whoever could create a branch could republish a version from
their own tree and move `latest`; every server following `latest` from cron
deployed it within ten minutes and checked nothing.

Now every job runs only on a v* tag ref, checks out `refs/tags/…`, and waits on
the `release` environment; a server with CELMIS_VERIFY_IMAGES=1 starts nothing
whose digest lacks the attestation of a release.yml run on a v* tag.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
SCRIPT = ROOT / "scripts" / "deploy-on-server.sh"


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def test_every_release_job_runs_only_on_a_tag_and_behind_the_environment() -> None:
    for name, job in _jobs().items():
        cond = job.get("if", "")
        assert "startsWith(github.ref, 'refs/tags/v')" in cond, name
        assert "inputs.tag == github.ref_name" in cond, name
        assert job.get("environment") == "release", name


def test_the_checkout_cannot_be_a_branch_of_the_same_name() -> None:
    for name, job in _jobs().items():
        for step in job.get("steps", []):
            if str(step.get("uses", "")).startswith("actions/checkout"):
                ref = (step.get("with") or {}).get("ref", "")
                assert ref.startswith("refs/tags/"), (name, ref)


FAKE_DOCKER = r"""#!/bin/sh
case "$*" in
  *"config --images"*) printf 'postgres:17-alpine\nreg.example/o/celmis-api:latest\nreg.example/o/celmis-web:latest\nreg.example/o/celmis-sandbox:latest\n' ;;
  *"image inspect"*) img=$(echo "$*" | awk '{print $NF}'); echo "${img%:*}@sha256:abc123" ;;
esac
"""

FAKE_GH = r"""#!/bin/sh
echo "$*" >> "$FAKE_LOG"
exit "$FAKE_GH_STATUS"
"""


def _verify(tmp_path: Path, gh_status: int) -> tuple[subprocess.CompletedProcess, str]:
    text = SCRIPT.read_text()
    body = re.search(r"^verify_pulled_images\(\) \{.*?^\}", text, re.S | re.M)
    assert body, "verify_pulled_images is gone from the deploy script"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, src in (("docker", FAKE_DOCKER), ("gh", FAKE_GH)):
        (bin_dir / name).write_text(src)
        (bin_dir / name).chmod(0o755)
    log = tmp_path / "gh.log"
    program = ('set -euo pipefail\nlog() { echo "$*"; }\nfail() { echo "ERROR: $*"; exit 1; }\n'
               'COMPOSE="docker compose"\nSOURCE_REPO=celmis-labs/celmis\n'
               + body.group(0) + "\nverify_pulled_images\n")
    done = subprocess.run(["bash", "-c", program], capture_output=True, text=True,
                          env={"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_LOG": str(log),
                               "FAKE_GH_STATUS": str(gh_status)}, timeout=30)
    return done, log.read_text() if log.exists() else ""


def test_an_image_without_the_tag_attestation_is_not_started(tmp_path) -> None:
    done, _ = _verify(tmp_path, gh_status=1)
    assert done.returncode != 0
    assert "nothing was started" in done.stdout


def test_the_digest_is_verified_against_a_tag_run_of_the_release_workflow(tmp_path) -> None:
    done, log = _verify(tmp_path, gh_status=0)
    assert done.returncode == 0, done.stdout + done.stderr
    calls = log.splitlines()
    assert len(calls) == 3
    for call, svc in zip(calls, ("api", "web", "sandbox"), strict=True):
        assert f"oci://reg.example/o/celmis-{svc}@sha256:abc123" in call, call
        assert "release\\.yml@refs/tags/v" in call, call


def test_verification_comes_before_anything_is_started() -> None:
    text = SCRIPT.read_text()
    assert text.index("\n  verify_pulled_images\n") < text.index("$COMPOSE up -d")
