# Archives, project file scope and project MCP tokens

Three features that work together: code that has no git remote can be added
from an archive, a project can narrow which files of a repository it uses, and
an outside AI client can search one project through a scoped token.

## Add code from an archive

Only the superadmin can do this: Repositories, tab **Archive**.

**Chunked, resumable upload.** A proxy or CDN in front of the API commonly caps
the size of one request body (for example around 100 MB), so a large archive
cannot travel in a single request. The page therefore always sends the archive
in parts, with a progress bar, up to 3 attempts per part and a cancel button:

1. `POST /api/repos/upload/sessions` with `{slug, name, filename, size, sha256?}`
   returns `{session_id, chunk_size, parts}`. The extension, the total size
   (`CELMIS_MAX_UPLOAD_BYTES`), the slug and the free disk space (at least twice
   the archive size) are checked here, before any byte is sent.
2. `PUT /api/repos/upload/sessions/{id}/parts/{n}` with the raw part as the body
   (`n` from 0; every part is exactly `chunk_size` bytes except the last). Parts
   may arrive in any order and may be re-sent. `GET .../sessions/{id}` lists the
   parts already received, so an interrupted upload can resume.
3. `POST .../sessions/{id}/complete` joins the parts, verifies the total size
   (and the sha-256 when given) and then runs the same safe extraction and
   indexing as below. `DELETE .../sessions/{id}` aborts and deletes the parts.

Parts are kept under the data directory (`uploads/`), not a temporary
filesystem. A session expires after 24 hours (`CELMIS_UPLOAD_SESSION_TTL`);
expired sessions are removed when a new one opens and at startup. The part size
is `CELMIS_UPLOAD_CHUNK_BYTES` (default 32 MiB, never above 90 MiB); the request
body cap for a part is that size plus 1 MB.

The single-request `POST /api/repos/upload` (multipart) remains for small
archives and scripts.

- Formats: `.zip`, `.tar.gz`, `.tgz`. Default size limit 250 MB
  (`CELMIS_MAX_UPLOAD_BYTES`); upload rate limit `CELMIS_RL_UPLOAD`
  (default 10 per window).
- Unpacked limits: 2 GiB in total, 150 000 files, 128 MiB per file. Absolute
  paths, `..`, links and device files are rejected; a single wrapping top
  folder is removed.
- Non-ASCII names are supported: names are normalised to NFC, the zip UTF-8
  flag is honoured and legacy cp437 names are re-read as UTF-8 when valid.
- The repository is stored as `upload/<slug>`. Its "commit" is the SHA-256 of
  the archive. There is no git history, no webhooks and no freshness check
  (state `not_applicable`). Uploading again with the same slug replaces the
  files and re-indexes.
- The developer MCP tools (`repos`, `find`, `grep`, `refs`, `read_symbol`,
  `outline`, `map`) read an uploaded repository like a clone, and so does a
  share of it. The idx line names it `upload@<first 8 of the SHA-256>`: `fresh`
  while the archive on disk is the one indexed, `STALE` between a re-upload and
  its index, when nothing of the indexed revision is left to read. `grep`
  searches the unpacked files and leaves out what the archive's own
  `.gitignore` names. Before 3.1.8 an uploaded repository was missing from
  every MCP token, its owner's included.
- With the chunked upload a proxy only needs to allow a body of one part (about
  33 MB by default).

### New versions from a Git repository

When a team keeps the same code in a repository on the workspace's GitLab,
GitHub or Bitbucket (it commits each new export there), the uploaded
repository can follow that repository instead of waiting for a person to
upload. In the new-version dialog, under **Follow a Git repository**, choose
where the repository is: each provider shows whether the workspace is
connected to it (and to which host), and one that is not connected links to
**Connections**. Then give the repository (`group/name` on GitLab,
`owner/name` on GitHub, `workspace/name` on Bitbucket, or its address), the
branch (empty: the default branch) and, optionally, a path. Celmis checks the
repository and the branch at once.

- Every `CELMIS_UPLOAD_FOLLOW_MINUTES` (60; `0` turns it off) Celmis looks at
  the head of the branch. When it moved, a job downloads the code at the new
  commit and applies it as the next version, exactly like an upload: unpacked
  and indexed aside, swapped in last, the knowledge base checked after. The
  version's history names it `<provider>:<repository>@<commit>`.
- What is downloaded: the archive file the path names (`.zip`, `.tar.gz`,
  `.tgz`); else the one archive of the folder when the folder has exactly one
  and no sub-folders; else the folder itself. Two archives side by side are
  refused: name the one to follow in the path.
- Git LFS: an archive stored in LFS is read through it on GitLab and GitHub.
  Bitbucket's API gives only the LFS pointer, so such a commit is refused with
  the reason: commit the archive there without LFS.
- A folder: GitLab archives the folder alone. GitHub and Bitbucket archive the
  whole repository at the commit; Celmis keeps the folder and drops the rest
  before it unpacks, so the version holds the folder only.
- A commit is tried once. An archive that is refused, over the upload limit or
  no different from the current version is recorded against its commit; the
  next commit is tried. A provider that cannot be reached, a manual upload in
  progress and a job lost to a restart are tried again at the next check.
  **Check now** looks without waiting.
- To take a commit at once instead of at the next check, add a webhook to the
  repository with the workspace's webhook address and secret for that provider
  (Settings, Webhooks): **Push events** on GitLab, the `push` event on GitHub,
  **Repository push** on Bitbucket. A push to the followed branch then checks
  the uploads of that workspace that follow the repository. The check still
  reads the head from the provider; the push only says when to look. The
  periodic check stays as the fallback for a push the hook missed.
- The workspace's connection to the provider supplies the token (and, for
  GitLab, the address), under the same address rules as every other call. The
  token needs read access to the repository: on GitLab `read_api` and
  `read_repository` (or `api`); on GitHub repository contents and metadata,
  read; on Bitbucket repository read (an API token with its Atlassian e-mail,
  or an access token).
- Superadmin only, like uploading. `GET`/`PUT`/`DELETE /api/repos/{slug}/follow`,
  `POST /api/repos/{slug}/follow/check`; `PUT` takes `provider` (`gitlab`,
  the default, `github` or `bitbucket`), and `GET` lists the workspace's
  `connections`. A repository that followed GitLab before the choice keeps
  following it. Stopping keeps the versions already applied.

Languages without a symbol extractor (for example `.bsl`, `.xml`, `.txt`) are
still searchable: Q&A and project MCP fall back to plain, Unicode-aware text
search over the allowed files (binaries and very large files are skipped).

## File scope of a project repository

Each repository in a project can have include and exclude glob patterns
(`PATCH /api/projects/{id}/repos/{slug}` with `include_globs` and
`exclude_globs`, or the **File scope** control on the project page). An empty
include list means every file; exclude always wins. The scope narrows Q&A,
text search and the project MCP tools.

## Project MCP tokens

Superadmin only: `GET/POST /api/projects/{id}/mcp-tokens`,
`DELETE /api/projects/{id}/mcp-tokens/{token_id}`, or the **MCP access** card
on the project page.

- Opaque `cmcp_...` token, only its hash is stored, shown once.
- Lifetime from 1 hour to 90 days (default 30 days). Expired or revoked
  tokens are refused on the next call; `last_used_at` is recorded.
- Scope `read:project_search`; tools `search_project` and `ask_project`. Other
  tools are hidden and refused. The token never reaches another project.

To connect Claude Code, run this command. Keep the trailing slash.

```bash
claude mcp add --transport http project-search <API base>/mcp/ \
  --header "Authorization: Bearer <token>"
```

`<API base>` is the address where the API is served. Behind a path-prefix reverse proxy,
the prefix is part of the address (for example `https://<your-host>/backend/mcp/`). The
MCP access card shows the exact address for your deployment.
