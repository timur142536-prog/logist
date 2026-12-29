"""One suite for a disposable SQLite database or a dedicated empty PostgreSQL database."""

import asyncio
import json
import os

import httpx
import pytest
from sqlalchemy import func, select

from backend.app import create_app
from backend.store import ROOT, Storage, orders, outbox, remote

sample = json.loads((ROOT / "examples/new.json").read_text())
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def web(tmp_path):
    url = os.getenv("LOGIST_TEST_PG") or "sqlite+aiosqlite:///" + str(
        tmp_path / "local.sqlite"
    )
    app = create_app(url)
    async with app.router.lifespan_context(app):
        store = app.state.storage
        await store.reset()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield client, store


async def num(store, table):
    async with store.engine.connect() as conn:
        return await conn.scalar(select(func.count()).select_from(table))


async def test_four_paths(web):
    c, _ = web
    rows = (await c.get("/api/requests")).json()
    assert [r["state"] for r in rows] == ["review", "ready", "error", "sent"]
    assert rows[0]["conflicts"] == ["weight_kg"]
    assert rows[1]["email_fields"]["weight_kg"] == 850
    assert rows[0]["crm"] is None
    assert rows[2]["attempts"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"email": "Заберите груз как раньше"},
        {"email": "Перевезите 8 палет из Москвы в Казань 31 февраля 2027, вес 230 кг."},
        {
            "email": "8 палет из Москвы в Казань 10 января 2027. Вес 2100 кг или 2200 кг."
        },
        {"email": "8 палет из Москвы в Казань 10 января 2027. Вес 1 800–2 200 кг."},
        {"email": "8 палет из Москвы в Казань 10 января 2027. Вес -50 кг."},
        {"email": "8 палет из Москвы в Казань 10 января 2027. Вес 1,3 кг."},
        {"email": "8 палет из Москвы в Казань 10 января 2027. Вес 0 кг."},
        {"email": "8 палет из неизвестного в Казань 10 января 2027, вес 15 кг."},
        {"email": "Перевезите 4 палеты из Москвы в Казань 11 января. Вес 100 кг."},
        {"id": True},
        {"id": 0},
        {"event_id": "=INJECT()"},
        {"invoice": {**sample["invoice"], "pallets": "12"}},
        {"invoice": {**sample["invoice"], "loading": "2027-02-29"}},
        {"invoice": {**sample["invoice"], "weight_kg": 0}},
        {"invoice": {**sample["invoice"], "destination": "Москва"}},
        {"approval": True},
    ],
)
async def test_reject_unsafe_or_unknown_input(web, changes):
    c, db = web
    r = await c.post("/api/intake", json={**sample, **changes})
    assert r.status_code == 422
    assert await num(db, orders) == 4


async def test_mismatch_needs_one_choice_per_conflict(web):
    c, db = web
    path = "/api/requests/104/dispatch"
    for body in (
        {},
        {"choices": {"origin": "email"}},
        {"choices": {"weight_kg": "bot"}},
        {"choices": {"weight_kg": "invoice", "pallets": "email"}},
    ):
        assert (await c.post(path, json=body)).status_code == 422
    assert await num(db, outbox) == 2
    assert await num(db, remote) == 2
    sent = await c.post(path, json={"choices": {"weight_kg": "invoice"}})
    assert sent.json()["crm"]["weight_kg"] == 1500
    assert (
        await c.post(path, json={"choices": {"weight_kg": "email"}})
    ).status_code == 409
    assert await num(db, remote) == 3


async def test_mail_precedence(web):
    c, _ = web
    sent = await c.post(
        "/api/requests/104/dispatch", json={"choices": {"weight_kg": "email"}}
    )
    assert sent.json()["crm"]["weight_kg"] == 1200


async def test_replay_and_event_collision(web):
    c, db = web
    r = await c.post("/api/intake", json=sample)
    assert r.status_code == 201
    assert r.json()["order"]["conflicts"] == ["loading", "pallets"]
    again = await c.post("/api/intake", json=sample)
    assert again.status_code == 200 and not again.json()["created"]
    assert again.json()["order"]["events"][-1]["kind"] == "duplicate"
    for changed in (
        {"email": "письмо изменено"},
        {"id": 106},
        {"event_id": "other-105"},
    ):
        assert (
            await c.post("/api/intake", json={**sample, **changed})
        ).status_code == 409
    assert await num(db, orders) == 5
    sent = (
        await c.post(
            "/api/requests/105/dispatch",
            json={"choices": {"pallets": "email", "loading": "invoice"}},
        )
    ).json()
    assert sent["crm"]["pallets"] == 12 and sent["crm"]["loading"] == "2027-01-18"


async def test_route_is_one_unit(web):
    c, _ = web
    r = await c.post(
        "/api/intake",
        json={
            **sample,
            "invoice": {**sample["invoice"], "origin": "Омск", "destination": "Тула"},
        },
    )
    assert "route" in r.json()["order"]["conflicts"]
    chosen = await c.post(
        "/api/requests/105/dispatch",
        json={"choices": {"route": "invoice", "loading": "email", "pallets": "email"}},
    )
    assert (
        chosen.json()["crm"]["origin"] == "Омск"
        and chosen.json()["crm"]["destination"] == "Тула"
    )


async def test_lost_receipt_is_not_a_second_order(web):
    c, db = web
    r = (await c.post("/api/requests/102/dispatch", json={})).json()
    assert r["attempts"] == 2
    assert r["state"] == "sent" and r["events"][-1]["kind"] == "reconciled"
    assert await num(db, remote) == 2


async def test_concurrent_intake(web):
    c, db = web
    responses = await asyncio.gather(
        *(c.post("/api/intake", json=sample) for _ in range(10))
    )
    assert sorted(r.status_code for r in responses) == [200] * 9 + [201]
    assert await num(db, orders) == 5


async def test_concurrent_dispatch(web):
    c, db = web
    responses = await asyncio.gather(
        *(c.post("/api/requests/103/dispatch", json={}) for _ in range(12))
    )
    assert all(r.status_code == 200 and r.json()["attempts"] == 1 for r in responses)
    assert await num(db, remote) == 3
    assert await num(db, outbox) == 3


async def test_competing_decisions(web):
    c, db = web
    results = await asyncio.gather(
        *(
            c.post("/api/requests/104/dispatch", json={"choices": {"weight_kg": s}})
            for s in ["email", "invoice"]
        )
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert await num(db, remote) == 3


async def test_recover_after_stopped_worker(tmp_path):
    url = os.getenv("LOGIST_TEST_PG") or "sqlite+aiosqlite:///" + str(
        tmp_path / "retry.sqlite"
    )
    db = Storage(url)
    await db.init()
    await db.reset()
    async with db.write() as conn:
        await db.enqueue(conn, 104, {"weight_kg": "invoice"})
    await db.engine.dispose()
    db = Storage(url)
    await db.init()
    try:
        assert (await db.all())[0]["state"] == "queued"
        assert (await db.dispatch(104, {}))["crm"]["weight_kg"] == 1500
        assert await num(db, remote) == 3
    finally:
        await db.engine.dispose()


async def test_reset_and_guards(web):
    c, db = web
    assert (await c.post("/api/requests/745/dispatch", json={})).status_code == 404
    assert (
        await c.post(
            "/api/demo/reset", json={}, headers={"Origin": "http://elsewhere.test"}
        )
    ).status_code == 403
    assert (await c.post("/api/demo/reset", content="")).status_code == 415
    assert (await c.post("/api/intake", json={"email": "a" * 28000})).status_code == 413
    assert (
        await c.get("/api/requests", headers={"Host": "elsewhere.test"})
    ).status_code == 400
    await c.post("/api/intake", json=sample)
    rows = await c.post("/api/demo/reset", json={})
    assert len(rows.json()) == 4 and await num(db, remote) == 2


async def test_n8n_export_matches_api_on_first_and_repeated_delivery(web):
    """Check the export's request bodies and both IF branches against the real ASGI API.

    This checks the contract for this exact fixture, not the n8n engine.
    """
    client, db = web
    workflow = json.loads((ROOT / "workflow/logist.n8n.json").read_text())
    assert workflow["active"] is False
    nodes = {n["name"]: n for n in workflow["nodes"]}
    assert len(nodes) == len(workflow["nodes"]) == 8
    root = [n for n in nodes.values() if n["type"] == "n8n-nodes-base.manualTrigger"]
    assert len(root) == 1

    def links(name, slot):
        return [r["node"] for r in workflow["connections"][name]["main"][slot]]

    async def visit(name, item, trace):
        node = nodes[name]
        assert len(trace) < len(nodes)
        settings = node["parameters"]
        slot = 0
        if node["type"] == "n8n-nodes-base.if":
            (test,) = settings["conditions"]["conditions"]
            assert test["leftValue"] == "={{ $json.order.state }}"
            assert test["operator"]["operation"] == "equals"
            slot = int(item["order"]["state"] != test["rightValue"])
        else:
            assert node["type"] == "n8n-nodes-base.httpRequest"
            assert settings["authentication"] == "none"
            url = settings["url"].removeprefix("=")
            assert url.startswith("http://127.0.0.1:59174/api/")
            path = url.removeprefix("http://127.0.0.1:59174")
            if "{{" in path:
                assert item["order"]["state"] == "ready"
                path = path.replace("{{ $json.order.id }}", str(item["order"]["id"]))
            trace.append(path)
            if settings["method"] == "GET":
                response = await client.get(path)
            else:
                assert settings["method"] == "POST"
                response = await client.post(
                    path, json=json.loads(settings["jsonBody"])
                )
            response.raise_for_status()
            item = response.json()
        if name not in workflow["connections"]:
            return item
        (target,) = links(name, slot)
        return await visit(target, item, trace)

    conflict, match = links(root[0]["name"], 0)
    for count in range(2):
        history = []
        hint = await visit(conflict, {}, history)
        assert history == ["/api/intake", "/api/help"]
        assert hint["source"]["section"] == "1.2"
        history = []
        result = await visit(match, {}, history)
        if count == 0:
            assert history == ["/api/intake", "/api/requests/106/dispatch"]
            assert result["state"] == "sent"
        else:
            assert history == ["/api/intake", "/api/requests"]
            assert len(result) == 6
        states = {row["id"]: row for row in (await client.get("/api/requests")).json()}
        assert states[105]["state"] == "review" and states[105]["crm"] is None
        assert states[106]["attempts"] == 1
        assert await num(db, remote) == 3
