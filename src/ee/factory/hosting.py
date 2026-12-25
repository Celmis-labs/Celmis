# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""Where the pipeline's code lives and how it reaches it: the remote and its
credential, the pull request, and the review of it.

:class:`Hosting` is what the pipeline (src/ee/factory/pipeline.py) asks; the
product's :class:`ProductHosting` answers from what the rest of Celmis already
holds:

* the repository's registration (``get_auto_review_store``: URL, provider,
  full name, configured branch) and the workspace's git credential
  (``resolve_git_credential``, its ``ws:<id>`` slot, the same account the
  review posts with). The credential reaches git only through
  ``src.factory.gitops.credential_env`` and the credential helper, with the
  username the existing ``ls-remote`` check works out for that token;
* the pull request, opened as a draft (design §9.4) and read through each
  provider's REST API, the way the existing agent opens one
  (``src/agent/runner.py`` ``_open_pr``), with the egress-checked client; an
  open one for the same branch is found first, so opening it twice opens one;
* the secrets check of §17.9 item 2, asked when a policy would lift the diff
  gate: GitHub, no repository secret and no organisation secret the
  repository can read; GitLab, no unprotected CI variable on the project or
  on any group above it (instance variables need an administrator's token
  and are not read). Anything the provider does not answer fails the check;
* the review: the existing Celmis review of that PR, queued as any other
  (``enqueue_review_run``), its source ``factory``.

GitHub and GitLab. Bitbucket, and a self-hosted GitLab that needs a pinned
address or its own CA bundle for git, are refused with the reason rather than
half-supported: the factory's git takes no configuration but its own.

Tests install a fake with :func:`set_hosting`.
"""

from __future__ import annotations

import logging
import re
import threading
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

logger = logging.getLogger(__name__)

PROVIDERS = frozenset({"github", "gitlab"})
#: Seconds for one REST call to the provider.
HTTP_TIMEOUT = 20.0


class HostingError(RuntimeError):
    """The repository cannot be reached, or the provider refused. Never
    carries a credential or a response body."""


class ChecksUnreadable(HostingError):
    """The git connection may not read a commit's CI checks (HTTP 401, 403 or
    404): a person gives the token the permission, waiting does not help."""


#: The HTTP answers that say the token lacks a permission, not that the host is down.
_NO_PERMISSION = frozenset({401, 403, 404})


@dataclass(frozen=True)
class RemoteRepo:
    workspace_id: str
    slug: str
    provider: str
    #: owner/name (GitHub), the project's full path (GitLab).
    full_name: str
    #: Fetch and push URL. Never with a credential in it.
    url: str
    #: The branch the registration names, or None for the remote's default.
    branch: str | None = None
    #: What git presents with the token (the credential helper's username).
    username: str = "x-access-token"
    token: str | None = field(default=None, repr=False)
    #: REST: the API base and the token it takes.
    api_base: str = ""
    api_token: str | None = field(default=None, repr=False)
    #: Transports git may use to reach ``url``. Tests add ``file``.
    schemes: frozenset[str] = frozenset({"https", "ssh"})
    #: What a developer's own git clones and pushes to, for a local run's
    #: claim (``RepoCheckout.remote_url``): ``url`` unless set. Never with a
    #: credential in it; the protocol refuses one that has.
    public_url: str = ""

    @property
    def companion_url(self) -> str:
        return self.public_url or self.url


@dataclass(frozen=True)
class PullRef:
    number: int
    url: str


@dataclass(frozen=True)
class PullState:
    state: Literal["open", "merged", "closed"]
    head_sha: str = ""
    #: The commit the merge made on the base branch (a merged PR only).
    merge_sha: str = ""
    #: An open PR that no longer merges into its base without a conflict.
    conflicts: bool = False


#: What a commit's CI says, all of it together (:meth:`Hosting.checks_state`).
ChecksState = Literal["success", "pending", "failure", "none"]


@dataclass(frozen=True)
class Deploy:
    """One deployment of a commit, as the repository's own CD reports it."""

    environment: str
    #: success, failure, error, pending, in_progress, queued, inactive …
    state: str
    url: str = ""


@dataclass(frozen=True)
class FailedCheck:
    """One CI job that failed on a commit: its name (a matrix job's says its
    platform, ``test (windows-latest)``), where to see it, and the lines of
    its log that say why (:func:`log_excerpt`), or what the host says."""

    name: str
    url: str = ""
    excerpt: str = ""
    #: False when the job never ran (no step of it did: the account's CI
    #: minutes or payments, no runner): the CI's failure, not the change's.
    started: bool = True


@dataclass(frozen=True)
class SecretsCheck:
    passed: bool
    #: What was found, or why it could not be read. No secret's name or value.
    detail: str


class Hosting(Protocol):
    def remote(self, workspace_id: str, slug: str) -> RemoteRepo: ...

    def find_pull(self, repo: RemoteRepo, *, head: str) -> PullRef | None: ...

    def open_pull(self, repo: RemoteRepo, *, head: str, base: str, title: str,
                  body: str) -> PullRef: ...

    def secrets_check(self, repo: RemoteRepo) -> SecretsCheck: ...

    def pull_state(self, repo: RemoteRepo, number: int) -> PullState: ...

    def request_review(self, repo: RemoteRepo, number: int, *, workspace_id: str,
                       user_id: str) -> str | None: ...

    def checks_state(self, repo: RemoteRepo, sha: str) -> ChecksState: ...

    def checks_readable(self, repo: RemoteRepo) -> str: ...

    def failed_checks(self, repo: RemoteRepo, sha: str, *,
                      logs: bool = True) -> list[FailedCheck] | None: ...

    def pull_files(self, repo: RemoteRepo, number: int) -> list[str]: ...

    def close_pull(self, repo: RemoteRepo, number: int) -> None: ...

    def merge_pull(self, repo: RemoteRepo, number: int, *, sha: str) -> str: ...

    def deployments(self, repo: RemoteRepo, sha: str) -> list[Deploy]: ...

    def revert_pull(self, repo: RemoteRepo, number: int, *, merge_sha: str, base: str,
                    title: str, body: str) -> PullRef: ...


#: GitHub check-run conclusions that are not a failure.
_CHECK_OK = frozenset({"success", "neutral", "skipped"})
#: GitLab failure reasons of a job that never ran.
_GITLAB_NOT_STARTED = frozenset({"ci_quota_exceeded", "no_matching_runner",
                                 "runner_system_failure", "scheduler_failure"})
#: How much of a job's annotations (what GitHub says of it) is read.
MAX_ANNOTATION_CHARS = 1500


#: How many failed jobs a commit's failure names, and how much of each log.
MAX_FAILED_CHECKS = 6
EXCERPT_CHARS = 2500
#: How much of a job's log is read (its end, where a failure is said).
MAX_LOG_BYTES = 4 * 1024 * 1024
#: Where GitHub sends a job's log (a signed URL its API redirects to).
_GITHUB_LOG_HOSTS = (".blob.core.windows.net", ".actions.githubusercontent.com")
_STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SAYS_WHY = re.compile(r"(?i)(\bnot ok\b|\berror\b|\bfail(ed|ure|s)?\b|exception|traceback|"
                       r"assert|\bE[A-Z]{3,}\b:|panic|##\[error\])")


#: Control characters Postgres text and jsonb refuse (NUL) or no page shows:
#: every C0 one but tab, newline and carriage return.
_UNPRINTABLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def printable(value: Any) -> Any:
    """``value`` (a string, or a list or dict of them) with every control
    character but tab and newlines as U+FFFD: a CI log or a tool's output
    that holds a NUL would otherwise make the write that keeps it fail."""
    if isinstance(value, str):
        return _UNPRINTABLE.sub("\ufffd", value)
    if isinstance(value, dict):
        return {printable(k): printable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(printable(v) for v in value)
    return value


def log_excerpt(text: str, limit: int = EXCERPT_CHARS) -> str:
    """The lines of a CI log that say why it failed (``not ok``, errors,
    failures, tracebacks, each with the two lines after it), of its end:
    at most ``limit`` characters; the log's last lines when none say."""
    lines = [_ANSI.sub("", _STAMP.sub("", raw)).rstrip() for raw in text.splitlines()]
    lines = [line for line in lines if line.strip()]
    keep: list[int] = []
    for i, line in enumerate(lines):
        if _SAYS_WHY.search(line):
            keep += [j for j in range(i, min(i + 3, len(lines))) if j not in keep[-3:]]
    picked = [lines[i] for i in dict.fromkeys(keep)] if keep else lines[-30:]
    out = "\n".join(picked[-40:])
    return printable(out[-limit:])


def _latest_per_workflow(runs: list[dict]) -> list[dict]:
    """Of a commit's Actions runs, the latest of each workflow (a re-run
    replaces the run it repeats)."""
    latest: dict[object, dict] = {}
    for run in runs:
        key = run.get("workflow_id") or run.get("name") or run.get("id")
        seen = latest.get(key)
        if seen is None or (int(run.get("run_attempt") or 1), int(run.get("id") or 0)) > (
                int(seen.get("run_attempt") or 1), int(seen.get("id") or 0)):
            latest[key] = run
    return list(latest.values())


class ProductHosting:
    """The registry, the workspace's credential and the provider's REST API."""

    def remote(self, workspace_id: str, slug: str) -> RemoteRepo:
        from src.api.auto_review import get_auto_review_store
        from src.credentials import resolve_git_credential
        from src.repos.freshness import _basic_auth
        from src.sync.git_providers import build_clone_url, parse_repo_url

        cfg = get_auto_review_store().get_in_workspace(workspace_id, slug)
        if cfg is None:
            raise HostingError(f"{slug} is not a repository of this workspace")
        provider = str(cfg.provider or "").lower()
        if provider not in PROVIDERS:
            raise HostingError(f"the factory opens pull requests on GitHub and GitLab; "
                               f"{slug} is on {provider or 'an unknown provider'}")
        parsed = parse_repo_url(cfg.url or slug)
        creds = resolve_git_credential(provider, workspace_id=workspace_id)
        if creds is None or not getattr(creds, "secret", None):
            raise HostingError(f"the workspace has no {provider} credential to push with")
        auth = _basic_auth(provider, creds) or {}
        full_name = cfg.full_name or f"{parsed.owner}/{parsed.name}"
        if provider == "gitlab":
            from src.http import allowed_hosts
            from src.security.egress import assert_url_allowed
            from src.sync.gitlab_instance import instance_for_credential

            instance = instance_for_credential(creds)
            if instance.git_config():
                raise HostingError("a self-hosted GitLab that needs a pinned address or a CA "
                                   "bundle for git is not reached by the factory yet")
            url = build_clone_url(parsed, gitlab_base_url=instance.base_url)
            assert_url_allowed(url, allowed_hosts(() if instance.is_default else (instance.host,)))
            api_base = instance.api_base
        else:
            from src.review.providers.github import GITHUB_API_BASE

            url = build_clone_url(parsed)
            api_base = GITHUB_API_BASE
        return RemoteRepo(workspace_id=workspace_id, slug=slug, provider=provider, full_name=full_name, url=url,
                          branch=(getattr(cfg, "branch", None) or "").strip() or None,
                          username=auth.get("CELMIS_GIT_USER", "x-access-token"),
                          token=auth.get("CELMIS_GIT_PW") or creds.secret,
                          api_base=api_base, api_token=creds.secret)

    def _client(self, repo: RemoteRepo):  # noqa: ANN202
        from src.http import build_client

        kwargs: dict = {}
        if repo.provider == "gitlab" and repo.api_base and "gitlab.com" not in repo.api_base:
            from src.credentials import resolve_git_credential
            from src.sync.gitlab_instance import instance_for_credential

            # The instance's own client rules (its host allowed, its address pinned).
            kwargs = instance_for_credential(
                resolve_git_credential("gitlab", workspace_id=repo.workspace_id)).http_kwargs()
        return build_client(timeout=HTTP_TIMEOUT, **kwargs)

    def _headers(self, repo: RemoteRepo) -> dict[str, str]:
        if repo.provider == "github":
            return {"Authorization": f"Bearer {repo.api_token}",
                    "Accept": "application/vnd.github+json"}
        return {"PRIVATE-TOKEN": repo.api_token or ""}

    def _project(self, repo: RemoteRepo) -> str:
        return urllib.parse.quote(repo.full_name, safe="")

    def find_pull(self, repo: RemoteRepo, *, head: str) -> PullRef | None:
        """The open pull request from branch ``head``, if there is one."""
        with self._client(repo) as client:
            if repo.provider == "github":
                owner = repo.full_name.split("/", 1)[0]
                r = client.get(f"{repo.api_base}/repos/{repo.full_name}/pulls",
                               headers=self._headers(repo),
                               params={"head": f"{owner}:{head}", "state": "open"})
                if r.status_code == 200:
                    for data in r.json() or []:
                        if (data.get("head") or {}).get("ref") == head:
                            return PullRef(number=int(data["number"]),
                                           url=str(data.get("html_url", "")))
                    return None
            else:
                r = client.get(f"{repo.api_base}/projects/{self._project(repo)}/merge_requests",
                               headers=self._headers(repo),
                               params={"source_branch": head, "state": "opened"})
                if r.status_code == 200:
                    for data in r.json() or []:
                        if data.get("source_branch") == head:
                            return PullRef(number=int(data["iid"]),
                                           url=str(data.get("web_url", "")))
                    return None
        raise HostingError(f"{repo.provider} did not answer about the branch's pull request "
                           f"(HTTP {r.status_code})")

    def secrets_check(self, repo: RemoteRepo) -> SecretsCheck:
        with self._client(repo) as client:
            if repo.provider == "github":
                for where, what in (("actions/secrets", "repository secrets"),
                                    ("actions/organization-secrets",
                                     "organisation secrets it can read")):
                    r = client.get(f"{repo.api_base}/repos/{repo.full_name}/{where}",
                                   headers=self._headers(repo), params={"per_page": 1})
                    if r.status_code != 200:
                        return SecretsCheck(False, f"its {what} could not be read "
                                                   f"(HTTP {r.status_code})")
                    count = int((r.json() or {}).get("total_count") or 0)
                    if count:
                        return SecretsCheck(False, f"it has {count} {what}")
                return SecretsCheck(True, "no repository or organisation secret")
            parts = repo.full_name.split("/")
            places = [("projects", self._project(repo))] + [
                ("groups", urllib.parse.quote("/".join(parts[:n]), safe=""))
                for n in range(len(parts) - 1, 0, -1)]
            for kind, ident in places:
                r = client.get(f"{repo.api_base}/{kind}/{ident}/variables",
                               headers=self._headers(repo), params={"per_page": 100})
                if r.status_code != 200:
                    return SecretsCheck(False, f"the CI variables of a {kind[:-1]} could not "
                                               f"be read (HTTP {r.status_code})")
                if (r.headers.get("x-next-page") or "").strip():
                    return SecretsCheck(False, f"a {kind[:-1]} has more CI variables than "
                                               "one page; not checked")
                loose = [v for v in r.json() or [] if not v.get("protected")]
                if loose:
                    return SecretsCheck(False, f"a {kind[:-1]} has {len(loose)} unprotected "
                                               "CI variables")
            return SecretsCheck(True, "no unprotected CI variable on the project or its groups")

    def open_pull(self, repo: RemoteRepo, *, head: str, base: str, title: str,
                  body: str) -> PullRef:
        """A draft pull request (design §9.4): no reviewer is asked and no
        check that waits for a ready PR runs until a person marks it ready."""
        with self._client(repo) as client:
            if repo.provider == "github":
                r = client.post(f"{repo.api_base}/repos/{repo.full_name}/pulls",
                                headers=self._headers(repo),
                                json={"title": title, "head": head, "base": base, "body": body,
                                      "draft": True})
                if r.status_code in (200, 201):
                    data = r.json()
                    return PullRef(number=int(data["number"]), url=str(data.get("html_url", "")))
            else:
                r = client.post(f"{repo.api_base}/projects/{self._project(repo)}/merge_requests",
                                headers=self._headers(repo),
                                json={"source_branch": head, "target_branch": base,
                                      "title": f"Draft: {title}", "description": body})
                if r.status_code in (200, 201):
                    data = r.json()
                    return PullRef(number=int(data["iid"]), url=str(data.get("web_url", "")))
        raise HostingError(f"{repo.provider} refused to open the pull request "
                           f"(HTTP {r.status_code})")

    def pull_state(self, repo: RemoteRepo, number: int) -> PullState:
        with self._client(repo) as client:
            if repo.provider == "github":
                r = client.get(f"{repo.api_base}/repos/{repo.full_name}/pulls/{int(number)}",
                               headers=self._headers(repo))
                if r.status_code == 200:
                    data = r.json()
                    state = ("merged" if data.get("merged") else
                             "open" if data.get("state") == "open" else "closed")
                    return PullState(state, str((data.get("head") or {}).get("sha") or ""),
                                     str(data.get("merge_commit_sha") or "")
                                     if state == "merged" else "",
                                     conflicts=state == "open" and data.get("mergeable") is False
                                     and data.get("mergeable_state") == "dirty")
            else:
                r = client.get(f"{repo.api_base}/projects/{self._project(repo)}"
                               f"/merge_requests/{int(number)}", headers=self._headers(repo))
                if r.status_code == 200:
                    data = r.json()
                    raw = data.get("state")
                    state = ("merged" if raw == "merged" else
                             "open" if raw in ("opened", "locked") else "closed")
                    return PullState(state, str(data.get("sha") or ""),
                                     str(data.get("merge_commit_sha")
                                         or data.get("squash_commit_sha") or "")
                                     if state == "merged" else "",
                                     conflicts=state == "open" and bool(
                                         data.get("has_conflicts")
                                         or data.get("detailed_merge_status") == "conflict"))
        raise HostingError(f"{repo.provider} did not answer about the pull request "
                           f"(HTTP {r.status_code})")

    def request_review(self, repo: RemoteRepo, number: int, *, workspace_id: str,
                       user_id: str) -> str | None:
        from src.automation.actions_reviews import run_review_inline
        from src.review.dispatch import enqueue_review_run
        from src.review.scope import ReviewRequest

        # Always the whole PR: an incremental review skips a push of merge
        # commits only, and a merge that resolved a conflict changes code.
        queued = enqueue_review_run(repo.provider, repo.full_name, int(number), user_id=user_id,
                                    workspace_id=workspace_id, source="factory",
                                    request=ReviewRequest(trigger="manual", scope="full"))
        if queued.status == "inline":
            threading.Thread(target=run_review_inline, args=(queued.payload,),
                             name="factory-review", daemon=True).start()
        return queued.run_id


    def checks_state(self, repo: RemoteRepo, sha: str) -> ChecksState:
        """Every check run and commit status of ``sha`` together: failure when
        one failed, pending while one runs, none when there are none. On
        GitHub a token that may not read check runs (a fine-grained token has
        no such permission; only a GitHub App does) is read through the
        Actions runs of the commit instead, the latest run of each workflow."""
        with self._client(repo) as client:
            if repo.provider == "github":
                base = f"{repo.api_base}/repos/{repo.full_name}/commits/{sha}"
                runs = client.get(f"{base}/check-runs", headers=self._headers(repo),
                                  params={"per_page": 100})
                status = client.get(f"{base}/status", headers=self._headers(repo))
                checks = (runs.json() or {}).get("check_runs") if runs.status_code == 200 else None
                code = str(runs.status_code)
                if runs.status_code in _NO_PERMISSION:
                    actions = client.get(f"{repo.api_base}/repos/{repo.full_name}/actions/runs",
                                         headers=self._headers(repo),
                                         params={"head_sha": sha, "per_page": 100})
                    code = f"{runs.status_code}, Actions {actions.status_code}"
                    if actions.status_code == 200:
                        checks = _latest_per_workflow(
                            (actions.json() or {}).get("workflow_runs") or [])
                    elif actions.status_code not in _NO_PERMISSION:
                        checks = None
                        code = ""
                    else:
                        raise ChecksUnreadable(f"HTTP {code}/{status.status_code}")
                if status.status_code in _NO_PERMISSION:
                    raise ChecksUnreadable(f"HTTP {code}/{status.status_code}")
                if checks is None or status.status_code != 200:
                    raise HostingError(f"github did not answer about the commit's checks "
                                       f"(HTTP {runs.status_code}/{status.status_code})")
                states = []
                for run in checks or []:
                    if run.get("status") != "completed":
                        states.append("pending")
                    else:
                        states.append("success" if run.get("conclusion") in _CHECK_OK
                                      else "failure")
                # Only the statuses themselves: a combined "pending" with none is none.
                for st in (status.json() or {}).get("statuses") or []:
                    raw = st.get("state")
                    states.append("success" if raw == "success" else
                                  "pending" if raw == "pending" else "failure")
            else:
                r = client.get(f"{repo.api_base}/projects/{self._project(repo)}/pipelines",
                               headers=self._headers(repo), params={"sha": sha, "per_page": 1})
                if r.status_code in _NO_PERMISSION:
                    raise ChecksUnreadable(f"HTTP {r.status_code}")
                if r.status_code != 200:
                    raise HostingError(f"gitlab did not answer about the commit's pipelines "
                                       f"(HTTP {r.status_code})")
                raw = [str(p.get("status") or "") for p in (r.json() or [])[:1]]
                states = ["success" if x == "success" else
                          "failure" if x in ("failed", "canceled") else
                          "success" if x == "skipped" else "pending" for x in raw]
        if not states:
            return "none"
        if "failure" in states:
            return "failure"
        return "pending" if "pending" in states else "success"

    def failed_checks(self, repo: RemoteRepo, sha: str, *,
                      logs: bool = True) -> list[FailedCheck] | None:
        """The CI jobs that failed on ``sha``, with what their logs say
        (``logs``), at most :data:`MAX_FAILED_CHECKS`; None while a job still
        runs. On GitHub the commit's Actions runs (the latest of each
        workflow) and its commit statuses; on GitLab its latest pipeline."""
        failed: list[FailedCheck] = []
        with self._client(repo) as client:
            if repo.provider == "github":
                api = f"{repo.api_base}/repos/{repo.full_name}"
                r = client.get(f"{api}/actions/runs", headers=self._headers(repo),
                               params={"head_sha": sha, "per_page": 100})
                runs = (_latest_per_workflow((r.json() or {}).get("workflow_runs") or [])
                        if r.status_code == 200 else [])
                if any(run.get("status") != "completed" for run in runs):
                    return None
                for run in runs:
                    if run.get("conclusion") in _CHECK_OK:
                        continue
                    jobs = client.get(f"{api}/actions/runs/{run['id']}/jobs",
                                      headers=self._headers(repo),
                                      params={"per_page": 100, "filter": "latest"})
                    for job in (jobs.json() or {}).get("jobs") or [] if (
                            jobs.status_code == 200) else []:
                        if job.get("conclusion") in _CHECK_OK or len(failed) >= MAX_FAILED_CHECKS:
                            continue
                        steps = [str(st.get("name")) for st in job.get("steps") or []
                                 if st.get("conclusion") == "failure"]
                        started = bool(job.get("steps"))
                        text = (self._github_job_log(client, repo, int(job["id"]))
                                if logs and started else "")
                        said = (self._github_annotations(client, repo, int(job["id"]))
                                if not text and (logs or not started) else "")
                        failed.append(FailedCheck(
                            f"{run.get('name') or 'CI'} / {job.get('name') or job['id']}",
                            str(job.get("html_url") or ""),
                            log_excerpt(text) if text else said or (
                                "failed at: " + ", ".join(steps) if steps else
                                "" if started else "the job was not started: no step of it ran"),
                            started=started))
                status = client.get(f"{api}/commits/{sha}/status", headers=self._headers(repo))
                for st in (status.json() or {}).get("statuses") or [] if (
                        status.status_code == 200) else []:
                    if st.get("state") == "pending":
                        return None
                    if st.get("state") != "success" and len(failed) < MAX_FAILED_CHECKS:
                        failed.append(FailedCheck(str(st.get("context") or "status"),
                                                  str(st.get("target_url") or ""),
                                                  str(st.get("description") or "")))
                return failed
            project = f"{repo.api_base}/projects/{self._project(repo)}"
            r = client.get(f"{project}/pipelines", headers=self._headers(repo),
                           params={"sha": sha, "per_page": 1})
            pipes = (r.json() or [])[:1] if r.status_code == 200 else []
            if not pipes:
                return failed
            if pipes[0].get("status") in ("created", "pending", "running", "preparing",
                                          "waiting_for_resource", "scheduled"):
                return None
            jobs = client.get(f"{project}/pipelines/{pipes[0]['id']}/jobs",
                              headers=self._headers(repo),
                              params={"scope[]": "failed", "per_page": 100})
            for job in (jobs.json() or []) if jobs.status_code == 200 else []:
                if len(failed) >= MAX_FAILED_CHECKS or job.get("allow_failure"):
                    continue
                text = ""
                if logs:
                    trace = client.get(f"{project}/jobs/{job['id']}/trace",
                                       headers=self._headers(repo))
                    text = trace.text[-MAX_LOG_BYTES:] if trace.status_code == 200 else ""
                reason = str(job.get("failure_reason") or "")
                failed.append(FailedCheck(str(job.get("name") or job["id"]),
                                          str(job.get("web_url") or ""),
                                          log_excerpt(text) if text else reason,
                                          started=reason not in _GITLAB_NOT_STARTED))
        return failed

    def _github_annotations(self, client, repo: RemoteRepo, job_id: int) -> str:  # noqa: ANN001
        """What GitHub says of a job (its check run's annotations: "The job
        was not started because …"), or "" when it cannot be read (a token
        without the Checks permission)."""
        try:
            r = client.get(f"{repo.api_base}/repos/{repo.full_name}/check-runs/{job_id}"
                           "/annotations", headers=self._headers(repo), params={"per_page": 20})
            if r.status_code != 200:
                return ""
            said = [str(a.get("message") or "").strip() for a in r.json() or []
                    if isinstance(a, dict)]
        except Exception as exc:  # noqa: BLE001 — without them the job says its steps
            logger.info("factory_ci_annotations_unread job=%s err=%s", job_id,
                        type(exc).__name__)
            return ""
        return "\n".join(dict.fromkeys(m for m in said if m))[:MAX_ANNOTATION_CHARS]

    def _github_job_log(self, client, repo: RemoteRepo, job_id: int) -> str:  # noqa: ANN001
        """A job's log, its last :data:`MAX_LOG_BYTES`, or "" when it cannot be
        read. GitHub answers with a redirect to a signed URL on its own
        storage, followed only to there, with no credential."""
        from src.http import build_client

        try:
            r = client.get(f"{repo.api_base}/repos/{repo.full_name}/actions/jobs/{job_id}/logs",
                           headers=self._headers(repo))
            if r.status_code == 200:
                return r.text[-MAX_LOG_BYTES:]
            where = urllib.parse.urlsplit(str(r.headers.get("location") or ""))
            host = where.hostname or ""
            if r.status_code not in (301, 302, 307) or where.scheme != "https" or not any(
                    host.endswith(suffix) for suffix in _GITHUB_LOG_HOSTS):
                return ""
            with build_client(timeout=HTTP_TIMEOUT, extra_allowed_hosts=[host]) as storage, \
                    storage.stream("GET", where.geturl()) as body:
                if body.status_code != 200:
                    return ""
                tail = b""
                for chunk in body.iter_bytes():
                    tail = (tail + chunk)[-MAX_LOG_BYTES:]
                return tail.decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 — without its log a failure says its steps
            logger.info("factory_ci_log_unread job=%s err=%s", job_id, type(exc).__name__)
            return ""

    def checks_readable(self, repo: RemoteRepo) -> str:
        """"" when the git connection may read the CI checks of the default
        branch's head, else what it lacks (HTTP …): what a merge at L2 reads."""
        with self._client(repo) as client:
            if repo.provider == "github":
                info = client.get(f"{repo.api_base}/repos/{repo.full_name}",
                                  headers=self._headers(repo))
                branch = repo.branch or str((info.json() or {}).get("default_branch") or "")
                if info.status_code != 200 or not branch:
                    return f"the repository could not be read (HTTP {info.status_code})"
                head = urllib.parse.quote(branch, safe="")
            else:
                head = repo.branch or "HEAD"
        try:
            self.checks_state(repo, head)
        except ChecksUnreadable as exc:
            return str(exc)
        except HostingError as exc:
            return str(exc)
        return ""

    def pull_files(self, repo: RemoteRepo, number: int) -> list[str]:
        """Every path the PR changes, against its base (a renamed file both
        ways), as the host reports it now."""
        out: list[str] = []
        with self._client(repo) as client:
            for page in range(1, 31):
                if repo.provider == "github":
                    r = client.get(f"{repo.api_base}/repos/{repo.full_name}/pulls/{int(number)}"
                                   "/files", headers=self._headers(repo),
                                   params={"per_page": 100, "page": page})
                    old, new = "previous_filename", "filename"
                else:
                    r = client.get(f"{repo.api_base}/projects/{self._project(repo)}"
                                   f"/merge_requests/{int(number)}/diffs",
                                   headers=self._headers(repo),
                                   params={"per_page": 100, "page": page})
                    old, new = "old_path", "new_path"
                if r.status_code != 200:
                    raise HostingError(f"{repo.provider} did not answer about the pull "
                                       f"request's files (HTTP {r.status_code})")
                items = r.json() or []
                for f in items:
                    for path in (f.get(old), f.get(new)):
                        if path and str(path) not in out:
                            out.append(str(path))
                if len(items) < 100:
                    return out
        raise HostingError("the pull request changes more files than Celmis reads")

    def close_pull(self, repo: RemoteRepo, number: int) -> None:
        """Close the PR without merging it."""
        with self._client(repo) as client:
            if repo.provider == "github":
                r = client.patch(f"{repo.api_base}/repos/{repo.full_name}/pulls/{int(number)}",
                                 headers=self._headers(repo), json={"state": "closed"})
            else:
                r = client.put(f"{repo.api_base}/projects/{self._project(repo)}"
                               f"/merge_requests/{int(number)}", headers=self._headers(repo),
                               json={"state_event": "close"})
            if r.status_code != 200:
                raise HostingError(f"{repo.provider} did not close the pull request "
                                   f"(HTTP {r.status_code})")

    def merge_pull(self, repo: RemoteRepo, number: int, *, sha: str) -> str:
        """Mark the draft ready and merge it while its head is still ``sha``;
        the merge commit's sha. Refused (HostingError) when the head moved."""
        with self._client(repo) as client:
            if repo.provider == "github":
                pr = client.get(f"{repo.api_base}/repos/{repo.full_name}/pulls/{int(number)}",
                                headers=self._headers(repo))
                if pr.status_code != 200:
                    raise HostingError(f"github did not answer about the pull request "
                                       f"(HTTP {pr.status_code})")
                if (pr.json() or {}).get("draft"):
                    ready = client.post(
                        f"{repo.api_base}/graphql", headers=self._headers(repo),
                        json={"query": "mutation($id: ID!) { markPullRequestReadyForReview("
                                       "input: {pullRequestId: $id}) { clientMutationId } }",
                              "variables": {"id": pr.json().get("node_id")}})
                    if ready.status_code != 200 or (ready.json() or {}).get("errors"):
                        raise HostingError("github did not mark the pull request ready "
                                           f"(HTTP {ready.status_code})")
                r = client.put(f"{repo.api_base}/repos/{repo.full_name}/pulls/{int(number)}/merge",
                               headers=self._headers(repo),
                               json={"sha": sha, "merge_method": "squash"})
                if r.status_code == 200:
                    return str((r.json() or {}).get("sha") or "")
            else:
                mr = f"{repo.api_base}/projects/{self._project(repo)}/merge_requests/{int(number)}"
                current = client.get(mr, headers=self._headers(repo))
                if current.status_code != 200:
                    raise HostingError(f"gitlab did not answer about the merge request "
                                       f"(HTTP {current.status_code})")
                title = str((current.json() or {}).get("title") or "")
                if title.startswith("Draft: "):
                    client.put(mr, headers=self._headers(repo),
                               json={"title": title[len("Draft: "):]})
                r = client.put(f"{mr}/merge", headers=self._headers(repo), json={"sha": sha})
                if r.status_code == 200:
                    data = r.json() or {}
                    return str(data.get("merge_commit_sha") or data.get("squash_commit_sha")
                               or "")
        raise HostingError(f"{repo.provider} refused to merge the pull request "
                           f"(HTTP {r.status_code})")

    def deployments(self, repo: RemoteRepo, sha: str) -> list[Deploy]:
        """The deployments of ``sha`` the repository's CD reported, each with
        its latest state."""
        out: list[Deploy] = []
        with self._client(repo) as client:
            if repo.provider == "github":
                base = f"{repo.api_base}/repos/{repo.full_name}/deployments"
                r = client.get(base, headers=self._headers(repo),
                               params={"sha": sha, "per_page": 20})
                if r.status_code != 200:
                    raise HostingError(f"github did not answer about deployments "
                                       f"(HTTP {r.status_code})")
                for d in r.json() or []:
                    st = client.get(f"{base}/{int(d['id'])}/statuses",
                                    headers=self._headers(repo), params={"per_page": 1})
                    if st.status_code != 200:
                        raise HostingError(f"github did not answer about a deployment "
                                           f"(HTTP {st.status_code})")
                    latest = (st.json() or [{}])[:1] or [{}]
                    out.append(Deploy(str(d.get("environment") or "production"),
                                      str(latest[0].get("state") or "pending"),
                                      str(latest[0].get("environment_url")
                                          or latest[0].get("log_url") or "")))
                return out
            r = client.get(f"{repo.api_base}/projects/{self._project(repo)}/deployments",
                           headers=self._headers(repo),
                           params={"order_by": "updated_at", "sort": "desc", "per_page": 50})
            if r.status_code != 200:
                raise HostingError(f"gitlab did not answer about deployments "
                                   f"(HTTP {r.status_code})")
            for d in r.json() or []:
                if str(d.get("sha") or "") != sha:
                    continue
                raw = str(d.get("status") or "")
                out.append(Deploy(str((d.get("environment") or {}).get("name") or "production"),
                                  {"failed": "failure", "canceled": "error"}.get(raw, raw),
                                  str((d.get("deployable") or {}).get("web_url") or "")))
        return out

    def revert_pull(self, repo: RemoteRepo, number: int, *, merge_sha: str, base: str,
                    title: str, body: str) -> PullRef:
        """A pull request that reverts merged PR ``number`` (its merge commit
        ``merge_sha`` on ``base``), opened as a draft for a person to merge."""
        with self._client(repo) as client:
            if repo.provider == "github":
                pr = client.get(f"{repo.api_base}/repos/{repo.full_name}/pulls/{int(number)}",
                                headers=self._headers(repo))
                if pr.status_code != 200:
                    raise HostingError(f"github did not answer about the pull request "
                                       f"(HTTP {pr.status_code})")
                r = client.post(
                    f"{repo.api_base}/graphql", headers=self._headers(repo),
                    json={"query": "mutation($id: ID!, $title: String, $body: String) { "
                                   "revertPullRequest(input: {pullRequestId: $id, draft: true, "
                                   "title: $title, body: $body}) { revertPullRequest "
                                   "{ number url } } }",
                          "variables": {"id": pr.json().get("node_id"), "title": title,
                                        "body": body}})
                data = (r.json() or {}) if r.status_code == 200 else {}
                made = ((data.get("data") or {}).get("revertPullRequest") or {}).get(
                    "revertPullRequest")
                if made and not data.get("errors"):
                    return PullRef(int(made["number"]), str(made.get("url") or ""))
                raise HostingError(f"github did not open the revert (HTTP {r.status_code})")
            project = f"{repo.api_base}/projects/{self._project(repo)}"
            branch = f"celmis/revert-{int(number)}"
            r = client.post(f"{project}/repository/branches", headers=self._headers(repo),
                            params={"branch": branch, "ref": base})
            if r.status_code not in (200, 201):
                raise HostingError(f"gitlab did not make the revert branch (HTTP {r.status_code})")
            r = client.post(f"{project}/repository/commits/{merge_sha}/revert",
                            headers=self._headers(repo), json={"branch": branch})
            if r.status_code not in (200, 201):
                raise HostingError(f"gitlab did not revert the merge (HTTP {r.status_code})")
        return self.open_pull(repo, head=branch, base=base, title=title, body=body)


_current: Hosting | None = None


def get_hosting() -> Hosting:
    return _current if _current is not None else ProductHosting()


def set_hosting(hosting: Hosting | None) -> Hosting | None:
    """Install ``hosting`` (None restores the product's); returns the previous one."""
    global _current
    previous, _current = _current, hosting
    return previous


__all__ = ["ChecksState", "ChecksUnreadable", "Deploy", "HostingError", "Hosting", "ProductHosting", "PullRef",
           "PullState", "RemoteRepo", "SecretsCheck", "get_hosting", "set_hosting"]
