from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import sqlalchemy as sa

from onboarding.agents.database import open_database


def test_many_workers_can_open_a_new_database_at_once(tmp_path: Path):
    def open_one(path: Path, together: threading.Barrier) -> str:
        together.wait()
        with open_database(path).connect() as c:
            return c.execute(sa.text("PRAGMA journal_mode")).scalar_one()

    with ThreadPoolExecutor(8) as pool:
        for n in range(15):
            together = threading.Barrier(8)
            modes = [pool.submit(open_one, tmp_path / f"{n}.sqlite", together) for _ in range(8)]
            assert {m.result() for m in modes} == {"wal"}


def test_a_waiting_writer_gets_its_turn_while_others_keep_writing(tmp_path: Path):
    """Without the lock file the longest wait here is several seconds."""
    path = tmp_path / "busy.sqlite"
    engine = open_database(path, "normal")
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE t (a INTEGER)"))
    end = time.monotonic() + 2.5
    waits: list[float] = []

    def write() -> None:
        while time.monotonic() < end:
            asked = time.monotonic()
            with engine.begin() as c:
                c.execute(sa.text("INSERT INTO t VALUES (1)"))
                waits.append(time.monotonic() - asked)
                time.sleep(0.002)

    threads = [threading.Thread(target=write) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT count(*) FROM t")).scalar_one() == len(waits)
    assert max(waits) < 2


def test_a_rolled_back_write_frees_the_lock(tmp_path: Path):
    engine = open_database(tmp_path / "x.sqlite")
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE t (a INTEGER)"))
    with engine.connect() as c:
        c.execute(sa.text("INSERT INTO t VALUES (1)"))
        c.rollback()
        with engine.begin() as other:
            other.execute(sa.text("INSERT INTO t VALUES (2)"))
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT a FROM t")).scalars().all() == [2]
