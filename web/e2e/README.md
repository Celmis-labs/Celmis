# Browser screenshot tests

A safety net for interface work: one full-page screenshot of every page, in
both themes, compared with a baseline taken earlier. On the same visit each
page is also checked for console errors and failed requests, and scanned for
accessibility violations.

The tests run against a **running Celmis instance** with data in it. They do
not start one.

## Run against a local instance

```sh
cd web
pnpm install
pnpm exec playwright install chromium

export CELMIS_E2E_BASE_URL=http://localhost:8081
export CELMIS_E2E_EMAIL=...        # an account on that instance
export CELMIS_E2E_PASSWORD=...
export CELMIS_E2E_BASELINE_DIR=~/celmis-baselines/3.2.9

pnpm run e2e:capture    # take the baseline
pnpm run e2e:compare    # check the instance against it
```

Use the superadmin account if you want every page: a page the account cannot
open is photographed as whatever it shows instead (a gate, an empty state).

`capture` rewrites every picture in the baseline folder. `compare` never
writes there: a page with no baseline fails. A compare that fails leaves, per
page, the expected picture, the actual one and a diff under
`CELMIS_E2E_OUTPUT_DIR` (`web/test-results/` by default).

To compare a few pages only, filter by name:
`pnpm run e2e:compare -g "sign in|reviews\.dark"` (the sign-in step has to
match too). Always capture the whole set: a capture restarts the frozen clock
(see "Time" below), and pictures taken at two different moments do not belong
to one baseline.

### Bring up a stand and capture the baseline

The baseline is a set of pictures of one running instance, so the first step
is an instance with data in it. The release's own compose file is enough: its
`caddy` service puts the web app and the API (`/backend/*`) on one origin, and
the harness addresses that origin.

1. **Start the stack** from the repository root, with Caddy on a free port
   (the pictures were first taken on 8081):

   ```sh
   CELMIS_HTTP_PORT=8081 docker compose up -d      # postgres, qdrant, api, web, caddy, ...
   docker compose ps                                # wait until api and web are healthy
   ```

   Index at least one repository and open a few reviews, a project and a
   chat, or the list pages are empty states and the detail pages are skipped.
   Use an instance nobody else is using, or one where a few extra requests
   are harmless: a run only reads, but it does sign in.
2. **Make an account** that can open every page: the superadmin (the master
   account of the instance, see the main README). A page the account may not
   open is photographed as its gate, which is a valid baseline but a poor one.
3. **Set the environment.** Copy `web/e2e/env.example.sh` to a file outside
   the repository, fill in the placeholders, and `source` it. No credential
   ever has a default in the code or a place in the repository.
4. **Install the browser once**: `cd web && pnpm install --frozen-lockfile &&
   pnpm exec playwright install chromium`.
5. **Capture the whole set in one run** (about 118 pictures; about ten minutes
   at the default pace, so keep the machine awake):

   ```sh
   cd web
   caffeinate -i pnpm run e2e:capture
   ```

   The pictures, `baseline.json` (the frozen clock, the workspace and the
   detail objects) and `reports/` (summary, console and network, axe) are
   written into `CELMIS_E2E_BASELINE_DIR`. Check `reports/summary.json`:
   `screenshots` should be 118 and `rateLimited.excluded` empty.
6. **Prove it is stable.** Compare twice in a row against the unchanged
   instance, with a different report folder each time so neither run rewrites
   the baseline's own reports; both must report zero failed pages:

   ```sh
   for n in 1 2; do
     CELMIS_E2E_OUTPUT_DIR="$HOME/celmis-baselines/out-$n" \
     CELMIS_E2E_REPORT_DIR="$CELMIS_E2E_BASELINE_DIR/compare-$n-reports" \
     caffeinate -i pnpm run e2e:compare
   done
   ```

   A page that differs from itself needs a mask with a reason (below), then a
   retake of that page and two clean compares again.
7. **Do this before the first page of the redesign merges**, on the commit
   the redesign starts from: the baseline is the picture of "before".

### Environment variables

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `CELMIS_E2E_BASE_URL` | yes | none | Address of the instance, as a browser opens it. |
| `CELMIS_E2E_EMAIL` | yes | none | Account to sign in with (password sign-in). |
| `CELMIS_E2E_PASSWORD` | yes | none | Its password. Read from the environment only. |
| `CELMIS_E2E_WORKSPACE` | no | the account's default | Slug of the workspace to look at, for an account with several. Read when capturing; a compare uses the one recorded in the baseline. |
| `CELMIS_E2E_RETAKE` | no | unset | `1` makes a capture keep the existing baseline's clock, workspace and objects: for retaking a few pictures (see "Updating a baseline"). |
| `CELMIS_E2E_BASELINE_DIR` | no | `~/.celmis-e2e/baseline` | Where baseline pictures live. Keep it outside the repository. |
| `CELMIS_E2E_OUTPUT_DIR` | no | `web/test-results` | Diff images and actual screenshots of a failed compare. |
| `CELMIS_E2E_REPORT_DIR` | no | `<baseline>/reports` when capturing, `<output>/reports` when comparing | Console, network and accessibility reports. |
| `CELMIS_E2E_MAX_DIFF_RATIO` | no | `0.0001` | Share of pixels that may differ before a page fails. |
| `CELMIS_E2E_API_RPM` | no | `120` | API requests per minute the run allows itself (see "Pacing"). |
| `CELMIS_E2E_AUTH_DIR` | no | `web/e2e/.auth` | Where the saved session and the run's resolved routes live. Two runs at the same time (two checkouts of one worktree, or a capture and a compare) need one each, or they overwrite each other's session. |
| `CELMIS_E2E_WORKERS` | no | `1` | Parallel browsers. They share the request budget, so more is not faster. |

A missing required variable fails the sign-in step with the variable's name.

## What is covered

The list is `visual/routes.ts`: every authenticated page of the route map and
the two public pages (`/login`, `/forgot-password`), each in dark and light at
1440x900, and ten pages also at 390x844 (the sidebar's first-level pages and
the main review lists). Files are named
`<route-slug>.<theme>.<viewport>.png`.

A detail page (`/projects/[id]`, a chat, an agent session, a knowledge pack)
shows the first object its list page links to. Which object that was is
written to `baseline.json` next to the pictures, and a compare opens the same
one. With no object to open, the page is skipped and the reason is logged and
recorded in `reports/summary.json`.

Routes that are never opened, and why, are in `NOT_COVERED` in the same file:
pages that need a token, and redirect stubs whose target is covered.

## What keeps a page still

- **Loading.** A page is photographed after the network has been idle for
  half a second, no skeleton (`.animate-shimmer`, `aria-busy`) or spinner
  (`.animate-spin`) is left and the fonts are in. Playwright then takes
  pictures until two in a row are identical. A page that never goes idle (a
  live stream, a poll) is still photographed, and named under `unsettled` in
  the summary.
- **Motion.** CSS animations and transitions are off, the caret is hidden,
  `prefers-reduced-motion` is set, toasts are hidden (`visual/screenshot.css`).
- **Time.** The browser's clock stands still at the moment the baseline was
  captured (`frozenTime` in `baseline.json`), so "3 days ago" reads the same a
  week later. Timers keep running. This covers every relative timestamp the
  pages compute themselves.
- **Locale and theme.** `locale=en` cookie, `en-US` browser, UTC time zone;
  the theme is set through `localStorage.theme`, the way the toggle does it.
- **First-visit extras.** The product tour is marked as seen, and the service
  worker is blocked.

### Masks

A mask paints a region over before the picture is taken, so its content is
not compared. Its position and size still are. Every mask is declared in
`visual/routes.ts` next to the route it belongs to, with its reason, and the
list in force is copied into `reports/summary.json`.

| Page | Region | Why |
|---|---|---|
| `/admin/audit` | the four totals above it (`main div.grid.grid-cols-2`) | They count the same records. |
| `/admin/audit` | the record count above the table (`main p.leading-relaxed`) | It counts the same records. |
| `/settings` | the "Token expires" row | It shows when the session's API token ends, and the web server renews that token about every hour, so the date moves on its own. |
| `/admin/health` | the resource history charts (`main div.grid.gap-x-6.gap-y-2`) | The sampler adds a point every 30 seconds, so the charts and their averages change between any two visits. |

One region is **hidden** (`display: none`) and not masked, because a mask
cannot cover a list whose length changes: everything below it would move.

| Page | Region | Why |
|---|---|---|
| `/settings/mcp` | the list of connected apps (`[data-testid="connected-apps"]`) | It gets one more row with every sign-in on the instance, this harness's own included. |
| `/admin/audit` | the rows of the log (`main table tbody`) | A live log, newest first: every sign-in and every model call on the instance adds a row, and the page grows with the rows, so a mask over them moved everything below it. |
| `/admin/logs` | the count of buffered log lines (`main div.flex.flex-wrap.items-center.justify-between > div > p`) and the job counts by status (`main div.space-y-2 > div.flex.flex-wrap`) | The count grows with the log and its text changes width, which a mask would follow; the job counts follow the jobs the instance runs. |
| `/admin/logs` | the log tail (`main div.font-mono.overflow-auto`) and the state snapshot (`main pre`) | A live tail refreshed every 5 seconds, and a snapshot with free disk space and job counts: scroll boxes whose content changes cannot be masked. |

Nothing else is masked. In particular the relative timestamps ("checked 36
min ago") are not: the frozen clock keeps them still. If a compare against an
unchanged instance shows a difference, the page has a region that changes on
its own; give it a mask with a reason here and in `routes.ts`.

## What a run never does

The instance may be in use by somebody else, so:

- **No writes.** Every same-origin request that is not a `GET`, `HEAD` or
  `OPTIONS` is refused in the browser before it is sent, and listed under
  `blockedWrites` in the report. The one exception is the sign-in itself.
  The harness never clicks anything after signing in.
- **Pacing.** The API allows one address 240 requests per clock minute by
  default, and behind a reverse proxy every browser on the machine is the same
  address. A run that spends it all gets 429s on its own pages and gives them
  to everybody else, and a refused page asks again in a loop, which makes it
  worse. So pages are opened one at a time, the harness counts its API
  requests and keeps to `CELMIS_E2E_API_RPM` in any sixty seconds (120 by
  default), and waits when the budget is nearly spent. A full run of 118
  pictures makes about 900 API requests and takes about ten minutes; raise
  the budget on an instance nobody else is using.
- **Rate-limited pages are never photographed.** Other traffic can still
  spend the limit. When a page gets a 429, or shows the API's "rate limit
  exceeded", the harness leaves it, waits for the `Retry-After` the server
  sent, and opens it again, three times at most. A page that is still limited
  fails, no picture of it is kept (a capture deletes the one it may have
  written), and `summary.json` lists it under `rateLimited.excluded`; pages
  that needed a retry are under `rateLimited.retried`.
- **One sign-in.** A sign-in leaves a session record on the instance, so the
  saved session in `web/e2e/.auth/` is used again while it works. It is
  reused for 20 minutes at most after the sign-in: the token behind it lasts
  about an hour and a saved copy cannot renew it, so an older session used to
  end half-way through a run.

## Console, network, accessibility

Each page fails on a console error or a failed same-origin request (a status
of 400 or above, or a network error) that is not on an allow-list. The lists,
with a reason per entry, are at the top of `visual/page-checks.ts`:

| List | Entry | Why |
|---|---|---|
| request failures | `net::ERR_ABORTED` | A request the page cancelled itself: a superseded query, a prefetch dropped on navigation, a stream closed when the page is left. |
| console and request failures | anything caused by a write the harness refused | The harness's doing, listed under `blockedWrites`. |
| console | none | |
| writes | none in page tests; `POST /api/auth/callback/credentials` in the sign-in step | The sign-in itself. |

Separately, `KNOWN_FINDINGS` in the same file names real defects the baseline
was captured with. They are counted in the reports as findings (`known`), but
do not fail their page, so that a compare is red only for what changed:

| Page | Finding | Since |
|---|---|---|
| `/review-settings` | React error #418: hydration fails, server and client markup differ. Also in a plain browser, without the frozen clock. | 3.2.9 |
| `/admin/logs` | For an account that is not a global administrator the page shows its gate and still requests `/api/ops/logs` and `/api/ops/diag`, which answer 403. | 3.2.9 |

Fix the defect, then delete its entry.

Requests to other origins are not judged; their origins are listed per page
under `thirdPartyRequests`.

The accessibility scan (axe-core, pinned in `package.json`) **never fails a
page**. It records the violations per page so that later work has a number to
compare with.

Reports, in `CELMIS_E2E_REPORT_DIR`:

| File | Content |
|---|---|
| `summary.json` | pages visited, skipped (with reasons), redirected, never idle; the masks in force |
| `console-network.json` | console errors, failed requests, refused writes and third-party origins, per page and in total |
| `axe.json` | violations per rule and per page |
| `pages/<name>.json` | everything recorded for one screenshot |

## Updating a baseline

A baseline is only as good as the instance it was taken from: same version,
same data, same account. After a deliberate change to the interface:

1. run `compare` and look at the diffs, so that every difference is one you
   meant;
2. run `capture` into a new folder (`CELMIS_E2E_BASELINE_DIR=.../3.3.0`) and
   keep the old one until the new one has passed a `compare`;
3. run `compare` twice against the new baseline. A page that differs from
   itself needs a mask (with a reason) and not a higher threshold.

To retake a few pictures inside an existing baseline (a page that got a mask),
keep its clock: `CELMIS_E2E_RETAKE=1 pnpm run e2e:capture -g "sign in| settings\."`.
Only the pages that ran are rewritten, in the pictures and in the reports.

Baselines are **not committed**. They are pictures of a real instance, with
its repository names and accounts. `web/e2e/.auth/` (the signed-in browser
state), `web/test-results/` and `web/playwright-report/` are ignored by git
for the same reason.

## Not in CI yet

CI builds the web app and never starts it: there is no API, no database and
no data for a page to show. Wiring this in needs, in one job:

- the stack up (`docker compose` with Postgres, the API and the web image
  built from the commit under test) and migrated;
- a seed that creates the same workspace, repositories, reviews and findings
  every time, so the pictures have content and it does not drift;
- a test account, with its password as a CI secret;
- baselines stored outside the repository (an artifact or a bucket keyed by
  the base commit), captured on `main` and compared on the pull request;
- the rate limit raised for the job (`CELMIS_RL_DEFAULT`), so the run does
  not have to pace itself.

Until then this is a local tool: capture before a change, compare after it.

