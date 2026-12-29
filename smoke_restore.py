"""Rehearse a backup and disaster recovery using disposable demonstration data only."""

import asyncio
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from backend.store import Storage


def connection(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def snapshot(source, target):
    if target.exists():
        raise FileExistsError(target)
    with (
        closing(connection(source)) as live,
        closing(sqlite3.connect(target)) as backup,
    ):
        live.backup(backup)


def inspect(path):
    tables = ["logist_orders", "logist_audit", "logist_outbox", "logist_demo_crm"]
    with closing(connection(path)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        return {
            name: conn.execute(f"SELECT * FROM {name} ORDER BY 1").fetchall()
            for name in tables
        }


async def rehearse():
    with tempfile.TemporaryDirectory() as work:
        source, backup, restore = (
            Path(work) / name
            for name in ("live.sqlite", "snapshot.sqlite", "restored.sqlite")
        )
        db = Storage("sqlite+aiosqlite:///" + str(source))
        try:
            await db.init()
            await db.dispatch(104, {"weight_kg": "invoice"})
            before = inspect(source)
            snapshot(source, backup)
            await db.dispatch(103, {})
            assert before != inspect(source)
        finally:
            await db.engine.dispose()
        snapshot(backup, restore)
        assert inspect(restore) == before
        print(
            "Integrity OK, foreign keys OK, all rows identical:",
            {table: len(rows) for table, rows in before.items()},
        )
        recovered = Storage("sqlite+aiosqlite:///" + str(restore))
        try:
            rows = await recovered.all()
            assert rows[0]["crm"]["weight_kg"] == 1500 and rows[1]["state"] == "ready"
            assert (await recovered.dispatch(102, {}))["state"] == "sent"
            assert len(inspect(restore)["logist_demo_crm"]) == len(
                before["logist_demo_crm"]
            )
            print(
                "Readback OK. Order 104 = 1500 kg. Order 102 recovered. CRM duplicates: 0."
            )
        finally:
            await recovered.engine.dispose()


if __name__ == "__main__":
    asyncio.run(rehearse())
