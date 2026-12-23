"""`POST /api/docs/{slug}/regenerate` rewrites notes of ONE repository's vault.

THE DEFECT. The route checked only that the repository was the caller's
workspace's; it passed `note_paths` to the worker as given, and let a viewer ask.
The worker opened `vault_root / note_path` (so `../../<other>/...` read another
tenant's note), took a process note's `kb.id` from its front matter as the file
name of the new note (so a repository's author could name
`../../<victim>/modules/billing`), and `VaultWriter.write` wrote wherever
`vault_root / relative_path` pointed. Together: any signed-in account could
write `.md` files into other tenants' vaults and clones.

THE CONTRACT, held at each layer on its own:

  * the route answers 400 for a path that leaves the vault, 403 for a viewer,
    and queues nothing either way;
  * the worker opens only notes of the repository's own vault and never takes a
    process id that is not a usable id;
  * the vault writer refuses a note path that resolves outside the vault.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.api.rbac_world import A_REPO, world

VAULT_IN_TMP = "vault_of_this_test"
VICTIM = "github_victim-repo"
TRAVERSING_ID = f"../../{VICTIM}/modules/billing"


@pytest.fixture(autouse=True)
def _vault_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_DIR", str(tmp_path / VAULT_IN_TMP))
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "data"))
    from src.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _queued(monkeypatch) -> list[dict]:
    import src.sync.queue as queue

    jobs: list[dict] = []

    def enqueue(**kw):
        jobs.append(kw)
        return "job-1"

    monkeypatch.setattr(queue, "enqueue", enqueue)
    return jobs


def _own_note():
    from src.config import get_settings

    own = get_settings().repo_vault_path(A_REPO)
    (own / "modules").mkdir(parents=True, exist_ok=True)
    (own / "modules" / "api.md").write_text("---\ntype: module\nmodule: api\n---\n# API\n")


# ─── the route ──────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    f"../{VICTIM}/processes/billing.md",
    "../../../data/repos/github_aco-app/evil.md",
    "modules/../../escape.md",
    "/etc/passwd.md",
])
async def test_a_path_out_of_the_vault_is_refused_and_nothing_is_queued(
        tmp_path, monkeypatch, path):
    from src.api.routers import docs

    async with world(tmp_path, monkeypatch, extra_routers=(docs.router,)) as w:
        _own_note()
        jobs = _queued(monkeypatch)
        r = await w.client.post(f"/api/docs/{A_REPO}/regenerate",
                                json={"note_paths": ["modules/api.md", path]},
                                headers=w.h("su", "ws-a"))
        assert r.status_code == 400, r.text
        assert jobs == []

        ok = await w.client.post(f"/api/docs/{A_REPO}/regenerate",
                                 json={"note_paths": ["modules/api.md"]},
                                 headers=w.h("su", "ws-a"))
        assert ok.status_code == 202, ok.text
        assert [j["payload"]["note_paths"] for j in jobs] == [["modules/api.md"]]


@pytest.mark.asyncio
async def test_a_viewer_cannot_have_notes_rewritten(tmp_path, monkeypatch):
    from src.api.routers import docs
    from src.db.models import TeamMember

    async with world(tmp_path, monkeypatch, extra_routers=(docs.router,)) as w:
        async with w.factory() as s:
            # The viewer holds the repository grant, so the refusal is the role's.
            s.add(TeamMember(team_id=w.ids["team_a"], user_id=w.uid("viewer_a"),
                             role="member"))
            await s.commit()
        _own_note()
        # The access rules let the viewer read these docs (as the team grant
        # does), so the refusal under test is the role's alone.
        monkeypatch.setattr(docs, "_decisions", lambda user, ws, slugs: {
            s: SimpleNamespace(researchable=True) for s in slugs})
        jobs = _queued(monkeypatch)
        r = await w.client.post(f"/api/docs/{A_REPO}/regenerate",
                                json={"note_paths": ["modules/api.md"]},
                                headers=w.h("viewer_a", "ws-a"))
        assert r.status_code == 403, r.text
        assert jobs == []


# ─── the worker ─────────────────────────────────────────────────────


def _process_note(folder, pid: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "evil.md").write_text(
        "---\ntype: process\nkb:\n  origin: generate\n"
        f"  id: \"{pid}\"\n  process:\n    name: Billing\n    description: x\n---\nbody\n")


def _worker_generates(monkeypatch) -> list[list[str]]:
    import src.generation.process_doc as process_doc

    calls: list[list[str]] = []

    def generate_processes(repo_slug, **kw):
        calls.append(list(kw.get("ids") or []))
        raise RuntimeError("stop here")

    monkeypatch.setattr(process_doc, "generate_processes", generate_processes)
    return calls


def _clone_exists():
    from src.config import get_settings

    get_settings().repo_path(A_REPO).mkdir(parents=True, exist_ok=True)


def test_the_worker_opens_no_note_outside_the_repositorys_vault(monkeypatch):
    from src.config import get_settings
    from src.sync.handlers import _regenerate_notes_sync

    _clone_exists()
    settings = get_settings()
    settings.repo_vault_path(A_REPO).mkdir(parents=True, exist_ok=True)
    _process_note(settings.repo_vault_path(VICTIM) / "processes", "billing")
    calls = _worker_generates(monkeypatch)
    _regenerate_notes_sync(A_REPO, [f"../{VICTIM}/processes/evil.md"], engine="api")
    assert calls == []


def test_the_worker_takes_no_process_id_that_climbs_out(monkeypatch):
    from src.config import get_settings
    from src.sync.handlers import _regenerate_notes_sync

    _clone_exists()
    own = get_settings().repo_vault_path(A_REPO) / "processes"
    _process_note(own, TRAVERSING_ID)
    calls = _worker_generates(monkeypatch)
    _regenerate_notes_sync(A_REPO, ["processes/evil.md"], engine="api")
    assert calls == []

    _process_note(own, "billing")
    _regenerate_notes_sync(A_REPO, ["processes/evil.md"], engine="api")
    assert calls == [["billing"]]


# ─── the writer ─────────────────────────────────────────────────────


@pytest.mark.parametrize("rel", [
    f"processes/{TRAVERSING_ID}.md",
    "../escape.md",
    "modules/../../escape.md",
])
def test_the_vault_writer_writes_nothing_outside_the_vault(rel):
    from src.config import get_settings
    from src.vault.writer import NoteMetadata, NoteOutsideVault, VaultWriter

    settings = get_settings()
    victim = settings.repo_vault_path(VICTIM)
    writer = VaultWriter(settings, workspace_id=None)
    with pytest.raises(NoteOutsideVault):
        writer.write(repo=A_REPO, relative_path=rel, content="# planted",
                     metadata=NoteMetadata(type="process", repo=A_REPO, path="x"),
                     index_in_qdrant=False)
    assert not (victim / "modules" / "billing.md").exists()
    assert not (settings.vault_dir / "escape.md").exists()
