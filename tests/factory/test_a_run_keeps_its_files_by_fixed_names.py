"""src/factory/run_files.py: a run's bundle and transcript, by fixed names only."""

from __future__ import annotations

import uuid

import pytest

from src.factory import run_files


@pytest.fixture(autouse=True)
def _store(tmp_path):
    run_files.set_root(tmp_path / "runs")
    yield
    run_files.set_root(None)


def test_a_file_is_stored_whole_and_read_back_with_its_hash():
    run = str(uuid.uuid4())
    digest = run_files.put(run, "bundle/svc-a", b"PACK")
    assert run_files.read(run, "bundle/svc-a") == b"PACK"
    assert run_files.sha256(run, "bundle/svc-a") == digest
    run_files.put(run, "transcript", b"{}")
    run_files.remove(run)
    assert run_files.read(run, "transcript") is None


@pytest.mark.parametrize("name", ["../x", "bundle/../../etc", "bundle/", "other", "bundle/a/b",
                                  "/abs", "transcript/x", "bundle/.hidden"])
def test_a_name_that_is_not_a_fixed_shape_is_refused(name):
    with pytest.raises(run_files.RunFileError):
        run_files.put(str(uuid.uuid4()), name, b"x")


@pytest.mark.parametrize("run", ["", "..", "x", "../" + str(uuid.uuid4())])
def test_a_run_id_that_is_not_a_uuid_is_refused(run):
    with pytest.raises(run_files.RunFileError):
        run_files.read(run, "transcript")
