### Tests

- **The Software Factory end to end, against a fake engine and a fake git host.** A harness
  (`tests/ee/factory_e2e_support.py`) drives the real runner API over ASGI: the real ACP engine
  runs a stdlib fake agent (`tests/fixtures/acp/fake_e2e_agent.py`), bare repositories play the
  git host, and a fake runner claims, streams events, heartbeats and reports. The scenarios are
  section 4 of the release test plan: licence and trial, access, server mode (plan, implement,
  bot commits on `refs/celmis`, protected paths held until approved), local runners and the
  engine matrix. The same harness runs on the factory's integration branch, detecting what it
  has: there the pipeline moves the tasks, the runner fetches its bundle and uploads its series
  through the runner API, engines are set up from the run's own model key, and stopped work is
  pushed. Items one branch lacks are strict xfails there that name what is missing; items
  neither has stay strict xfails on both. The harness runs with `CELMIS_FACTORY_ENABLED=1`;
  the off case holds on the integration branch and is a strict xfail on `main`.
