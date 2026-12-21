"""The CI shards together run every test exactly once.

CI splits the suite into parallel jobs (tests/_shard.py, the
pytest_collection_modifyitems hook in tests/conftest.py). A packing that
dropped a file, or put one file in two shards, would either hide a failing
test or double the work, and nobody reads which file ran where.
"""

import pytest

from tests._shard import assign, parse


def test_every_file_lands_in_exactly_one_shard():
    files = [f"tests/t{i % 37}.py" for i in range(1000)]
    plan = assign(files, 4)
    assert set(plan) == set(files)
    assert set(plan.values()) <= {1, 2, 3, 4}


def test_the_shards_carry_similar_loads():
    files = [f"tests/t{i}.py" for i in range(200) for _ in range(1 + i % 9)]
    plan = assign(files, 4)
    load = [sum(1 for f in files if plan[f] == s) for s in (1, 2, 3, 4)]
    assert max(load) - min(load) <= 9


def test_the_packing_does_not_depend_on_collection_order():
    files = [f"tests/t{i % 11}.py" for i in range(300)]
    assert assign(files, 3) == assign(list(reversed(files)), 3)


def test_no_variable_means_no_sharding():
    assert parse(None) is None
    assert parse("") is None
    assert parse("2/4") == (2, 4)
    with pytest.raises(ValueError):
        parse("5/4")
