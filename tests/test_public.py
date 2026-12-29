"""Public site and its read-only inference service."""

import json
import os
import re

import httpx
import pytest

from backend.public import create_public_app
from build import build


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_public_build(tmp_path):
    dist = tmp_path / "site"
    build(dist)
    page = (dist / "index.html").read_text()
    assert 'data-runtime="public"' in page
    assert "https://github.com/timur142536-prog/logist" in page
    assert "<script>" not in page and "<style>" not in page
    assert "https://logist.petunin.pro/" in page
    assert {path.name for path in dist.iterdir()} == {
        "assets",
        "preview.jpg",
        "index.html",
        "robots.txt",
    }
    assets = list((dist / "assets").iterdir())
    assert len(assets) == 4
    css = next(path.read_text() for path in assets if path.suffix == ".css")
    js = next(path.read_text() for path in assets if path.suffix == ".js")
    # The hosted demo uses style-src 'self', including for dynamic panels.
    assert not re.search(r"\sstyle\s*=", page + js, re.IGNORECASE)
    for path in assets:
        assert re.fullmatch(r"[a-f0-9]{16}\.(?:js|css|woff2)", path.name)
        assert path.name in (css if path.suffix == ".woff2" else page)
    seed = json.loads(
        re.search(
            r'<script id="data" type="application/json">(.*?)</script>', page
        ).group(1)
    )
    assert [r["id"] for r in seed] == [104, 103, 102, 101]
    with pytest.raises(ValueError):
        build(dist)


@pytest.mark.anyio
async def test_public_routes_are_isolated():
    app = create_public_app("")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        for path in (
            "/docs",
            "/openapi.json",
            "/api/requests",
            "/api/intake",
            "/api/demo/reset",
            "/api/requests/104/dispatch",
        ):
            assert (await c.get(path)).status_code == 404
            assert (await c.post(path, json={})).status_code == 404
        assert (await c.post("/api/help", content="not JSON")).status_code == 415
        assert (
            await c.post(
                "/api/help",
                json={"question": "Дата"},
                headers={"Origin": "https://example.org"},
            )
        ).status_code == 403
        assert (
            await c.post("/api/help", json={"question": "a" * 2049})
        ).status_code == 413
        r = await c.post("/api/help", json={"question": "x" * 241})
        assert r.status_code == 422 and "xxxx" not in r.text
        assert (
            await c.post("/api/help", json={"question": "Вес", "order": 104})
        ).status_code == 422
        assert (await c.get("/api/help")).status_code == 405
    with pytest.raises(RuntimeError, match="LOGIST_E5"):
        async with app.router.lifespan_context(app):
            pass


@pytest.mark.anyio
@pytest.mark.skipif(not os.getenv("LOGIST_E5"), reason="requires model weights")
async def test_hosted_semantics():
    app = create_public_app(os.environ["LOGIST_E5"])
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            headers={"Origin": "https://logist.petunin.pro"},
            base_url="https://logist.petunin.pro",
        ) as c,
    ):
        for q, code in [
            ("CRM ничего не вернула", "2.1"),
            ("Не сходится масса отправления", "1.1"),
            ("Сколько стоит доставка?", None),
        ]:
            r = await c.post("/api/help", json={"question": q})
            assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
            obj = r.json()
            assert obj["mode"] == "e5"
            assert (obj["source"] or {}).get("section") == code
