"""Transactional outbox and a separate, idempotent demo CRM built with SQLAlchemy Core."""

import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    event,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import create_async_engine

from .domain import Envelope, diff, extract, payload

ROOT = Path(__file__).resolve().parents[1]
meta = MetaData()
orders = Table(
    "logist_orders",
    meta,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("event_id", String(80), unique=True, nullable=False),
    Column("source", JSON, nullable=False),
    Column("email_fields", JSON, nullable=False),
)
outbox = Table(
    "logist_outbox",
    meta,
    Column("order_id", ForeignKey("logist_orders.id"), primary_key=True),
    Column("choices", JSON, nullable=False),
    Column("body", JSON, nullable=False),
    Column("state", String(15), nullable=False),
    Column("attempts", Integer, nullable=False),
)
remote = Table(
    "logist_demo_crm",
    meta,
    Column("external_id", String(40), primary_key=True),
    Column("body", JSON, nullable=False),
)
log = Table(
    "logist_audit",
    meta,
    Column("id", Integer, primary_key=True),
    Column("order_id", ForeignKey("logist_orders.id"), nullable=False, index=True),
    Column("at", String(40), nullable=False),
    Column("kind", String(30), nullable=False),
)


class Conflict(Exception):
    pass


class Unknown(Exception):
    pass


def pragma(con, _):
    cursor = con.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=10000")
    cursor.close()


class Storage:
    def __init__(self, url):
        self.engine = create_async_engine(url)
        self.is_sqlite = self.engine.dialect.name == "sqlite"
        if self.is_sqlite:
            event.listen(self.engine.sync_engine, "connect", pragma)
        self.insert = sqlite_insert if self.is_sqlite else pg_insert

    @asynccontextmanager
    async def write(self):
        async with self.engine.begin() as conn:
            if self.is_sqlite:
                await conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                # Coordination with reset is local to this exercise, not a server-wide lock.
                await conn.exec_driver_sql(
                    "SELECT pg_advisory_xact_lock_shared(399215911)"
                )
            yield conn

    async def init(self):
        async with self.engine.begin() as conn:
            await conn.run_sync(meta.create_all)
            if (await conn.execute(select(orders.c.id).limit(1))).first() is None:
                await self.seed(conn)

    async def audit(self, conn, num, kind):
        await conn.execute(
            log.insert().values(
                order_id=num,
                kind=kind,
                at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
        )

    async def receive(self, conn, source: Envelope):
        raw = source.model_dump(mode="json")
        num = source.id
        # A retry must be identical, including the attachment. An ID is never recycled.
        lookup = select(orders).where(
            or_(orders.c.event_id == source.event_id, orders.c.id == num)
        )

        async def repeated():
            existing = (await conn.execute(lookup)).mappings().all()
            if not existing:
                return False
            if len(existing) != 1 or existing[0]["source"] != raw:
                raise Conflict(
                    "Уже есть событие или заявка с таким номером и другими данными."
                )
            await self.audit(conn, num, "duplicate")
            return True

        if await repeated():
            return False
        fields = extract(source.email).model_dump(mode="json")
        stmt = (
            self.insert(orders)
            .values(id=num, event_id=source.event_id, source=raw, email_fields=fields)
            .on_conflict_do_nothing()
            .returning(orders.c.id)
        )
        if (await conn.execute(stmt)).scalar_one_or_none() is None:
            await repeated()
            return False
        await self.audit(conn, num, "received")
        await self.audit(conn, num, "parsed")
        await self.audit(
            conn, num, "review" if diff(fields, raw["invoice"]) else "matched"
        )
        return True

    async def get(self, conn, num, *, lock=False):
        stmt = select(orders).where(orders.c.id == num)
        if lock:
            stmt = stmt.with_for_update()
        row = (await conn.execute(stmt)).mappings().one_or_none()
        if row is None:
            raise Unknown
        source = row["source"]
        fields = row["email_fields"]
        conflicts = diff(fields, source["invoice"])
        job = (
            (await conn.execute(select(outbox).where(outbox.c.order_id == num)))
            .mappings()
            .one_or_none()
        )
        events = (
            (
                await conn.execute(
                    select(log.c.at, log.c.kind)
                    .where(log.c.order_id == num)
                    .order_by(log.c.id)
                )
            )
            .mappings()
            .all()
        )
        return {
            **source,
            "email_fields": fields,
            "conflicts": conflicts,
            "choices": job["choices"] if job else {},
            "crm": job["body"] if job else None,
            "state": job["state"] if job else ("review" if conflicts else "ready"),
            "attempts": job["attempts"] if job else 0,
            "events": [dict(item) for item in events],
        }

    async def all(self):
        async with self.engine.begin() as conn:
            if self.is_sqlite:
                await conn.exec_driver_sql("BEGIN")
            else:
                await conn.exec_driver_sql(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
                )
            ids = (
                await conn.execute(select(orders.c.id).order_by(orders.c.id.desc()))
            ).scalars()
            return [await self.get(conn, n) for n in ids]

    async def enqueue(self, conn, num, choices):
        row = await self.get(conn, num, lock=True)
        if row["crm"]:
            if choices and choices != row["choices"]:
                raise Conflict("В очередь уже записано другое решение.")
            return
        body = payload(row, choices)
        await conn.execute(
            outbox.insert().values(
                order_id=num, body=body, choices=choices, state="queued", attempts=0
            )
        )
        await self.audit(conn, num, "approved" if choices else "queued")

    async def deliver(self, conn, num, *, lose_receipt=False):
        row = await self.get(conn, num, lock=True)
        if row["state"] == "sent":
            return
        body = row["crm"]
        if not body:
            raise Conflict("Отправка ещё не подтверждена.")
        # Simulate the receiver. Its unique key survives a lost acknowledgement.
        stmt = (
            self.insert(remote)
            .values(external_id=body["external_id"], body=body)
            .on_conflict_do_nothing()
            .returning(remote.c.external_id)
        )
        inserted = (await conn.execute(stmt)).scalar_one_or_none()
        if not inserted:
            saved = await conn.scalar(
                select(remote.c.body).where(remote.c.external_id == body["external_id"])
            )
            if body != saved:
                raise Conflict("В CRM уже сохранены другие данные.")
        state = "error" if lose_receipt else "sent"
        await conn.execute(
            update(outbox)
            .where(outbox.c.order_id == num)
            .values(state=state, attempts=row["attempts"] + 1)
        )
        if row["attempts"]:
            await self.audit(conn, num, "retry")
        await self.audit(
            conn,
            num,
            "timeout" if lose_receipt else ("sent" if inserted else "reconciled"),
        )

    async def dispatch(self, num, choices):
        # Commit before delivery so a crashed worker can resume from queued.
        async with self.write() as conn:
            await self.enqueue(conn, num, choices)
        async with self.write() as conn:
            await self.deliver(conn, num)
            return await self.get(conn, num)

    async def seed(self, conn):
        for item in json.loads(
            (ROOT / "examples" / "inbox.json").read_text(encoding="utf-8")
        ):
            await self.receive(conn, Envelope.model_validate(item))
        for num in (101, 102):
            await self.enqueue(conn, num, {})
            await self.deliver(conn, num, lose_receipt=num == 102)

    async def reset(self):
        async with self.engine.begin() as conn:
            if self.is_sqlite:
                await conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                await conn.exec_driver_sql("SELECT pg_advisory_xact_lock(399215911)")
            for table in (log, outbox, remote, orders):
                await conn.execute(delete(table))
            await self.seed(conn)
