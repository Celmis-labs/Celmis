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
import threading
import urllib.parse
from dataclasses import dataclass, field
from typing import Literal, Protocol

logger = logging.getLogger(__name__)

PROVIDERS = frozenset({"github", "gitlab"})
#: Seconds for one REST call to the provider.
HTTP_TIMEOUT = 20.0


class HostingError(RuntimeError):
    """The repository cannot be reached, or the provider refused. Never
    carries a credential or a response body."""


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
                    return PullState(state, str((data.get("head") or {}).get("sha") or ""))
            else:
                r = client.get(f"{repo.api_base}/projects/{self._project(repo)}"
                               f"/merge_requests/{int(number)}", headers=self._headers(repo))
                if r.status_code == 200:
                    data = r.json()
                    raw = data.get("state")
                    state = ("merged" if raw == "merged" else
                             "open" if raw in ("opened", "locked") else "closed")
                    return PullState(state, str(data.get("sha") or ""))
        raise HostingError(f"{repo.provider} did not answer about the pull request "
                           f"(HTTP {r.status_code})")

    def request_review(self, repo: RemoteRepo, number: int, *, workspace_id: str,
                       user_id: str) -> str | None:
        from src.automation.actions_reviews import run_review_inline
        from src.review.dispatch import enqueue_review_run

        queued = enqueue_review_run(repo.provider, repo.full_name, int(number), user_id=user_id,
                                    workspace_id=workspace_id, source="factory")
        if queued.status == "inline":
            threading.Thread(target=run_review_inline, args=(queued.payload,),
                             name="factory-review", daemon=True).start()
        return queued.run_id


_current: Hosting | None = None


def get_hosting() -> Hosting:
    return _current if _current is not None else ProductHosting()


def set_hosting(hosting: Hosting | None) -> Hosting | None:
    """Install ``hosting`` (None restores the product's); returns the previous one."""
    global _current
    previous, _current = _current, hosting
    return previous


__all__ = ["HostingError", "Hosting", "ProductHosting", "PullRef", "PullState", "RemoteRepo",
           "SecretsCheck", "get_hosting", "set_hosting"]
