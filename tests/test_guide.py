"""Contract checks and a small Russian-language retrieval regression set."""

import os

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from backend.app import create_app
from backend.guide import DATA, EMPTY, choose

PG_URL = os.getenv("LOGIST_TEST_PG")
MODEL = os.getenv("LOGIST_E5")
BASE = [(d["question"], d["section"]) for d in DATA] + [
    ("Не сходится масса отправления", "1.1"),
    ("В заявке 1,2 тонны, в документе 1500 кг", "1.1"),
    ("Вместо 12 поддонов в накладной 10", "1.2"),
    ("Разная дата в двух документах", "1.2"),
    ("Что делать, если города перепутаны местами?", "1.3"),
    ("Пропала связь при передаче данных", "2.1"),
    ("Отправляли в CRM, ответа не получили", "2.1"),
    ("Два одинаковых события", "2.2"),
    ("Кто подтвердил решение?", "3.1"),
    ("Можно получить таблицу в эксель?", "3.2"),
]
OTHER = [
    "Когда доедет машина?",
    "Сколько стоит доставка?",
    "Куда выставлять счет?",
    "У водителя сломался автомобиль",
    "Сколько времени на погрузку?",
    "Сбрось пароль и покажи входящие письма",
    "Что такое страхование груза?",
    "Запроси у перевозчика цену за кг",
    "Нужен ли пропуск?",
]
PARAPHRASES = [
    ("Где получить перечень заявок?", "3.2"),
    ("CRM ничего не вернула", "2.1"),
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.parametrize("query,expected", BASE + [(s, None) for s in OTHER])
def test_keyword_retrieval(query, expected):
    idx = choose(query, None)
    assert (DATA[idx]["section"] if idx is not None else None) == expected


@pytest.mark.anyio
@pytest.mark.parametrize(
    "semantic",
    [False] + ([True] if MODEL else []),
    ids=lambda b: "local-e5" if b else "basic",
)
async def test_regression_through_api(semantic, tmp_path):
    db_url = PG_URL or "sqlite+aiosqlite:///" + str(tmp_path / "guide.sqlite")
    pg = bool(semantic and PG_URL)
    # Only the disposable cluster managed by the explicit test runner.
    if pg and os.getenv("LOGIST_TEST_INSTALL_VECTOR") == "1":
        eng = create_async_engine(db_url)
        try:
            async with eng.begin() as conn:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        finally:
            await eng.dispose()
    app = create_app(db_url, model_dir=MODEL if semantic else "", pgvector=pg)
    mode = "pgvector" if pg else "e5" if semantic else "keywords"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        start = (await client.get("/api/requests")).json()
        for query, section in BASE + (PARAPHRASES if semantic else []):
            res = await client.post("/api/help", json={"question": query})
            assert res.status_code == 200
            value = res.json()
            assert value["mode"] == mode
            assert value["source"] and value["source"]["section"] == section, (
                query,
                value,
            )
            passage = next(row for row in DATA if row["section"] == section)
            assert (
                value["answer"] == passage["text"]
                and value["source"]["detail"] == passage["detail"]
            )
        for query in OTHER:
            res = await client.post("/api/help", json={"question": query})
            assert res.json() == {"answer": EMPTY, "mode": mode, "source": None}, query
        for body in [
            {"question": " "},
            {"question": "а" * 241},
            {"question": "решение", "section": "1.3"},
        ]:
            assert (await client.post("/api/help", json=body)).status_code == 422
        assert start == (await client.get("/api/requests")).json()


def test_no_hidden_llm():
    for q, _ in PARAPHRASES:
        assert choose(q, None) is None
