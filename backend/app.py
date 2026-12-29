"""Loopback-only API for a local portfolio demonstration."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .domain import Decision, Envelope, ReviewNeeded
from .guide import Guide, Question
from .store import ROOT, Conflict, Storage, Unknown


def create_app(url=None, *, model_dir="", pgvector=False):
    default = "sqlite+aiosqlite:///" + str(ROOT / "logist-demo.sqlite")
    store = Storage(url or os.environ.get("LOGIST_DEMO_URL", default))

    guide = Guide(store, model_dir, pgvector)

    @asynccontextmanager
    async def lifespan(app):
        try:
            await guide.init()
            await store.init()
            yield
        finally:
            await store.engine.dispose()

    app = FastAPI(title="Логист · учебный стенд", version="1.0", lifespan=lifespan)
    app.state.storage = store
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"],
    )

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if origin and origin != str(request.base_url).rstrip("/"):
                return JSONResponse({"detail": "Запрос с другого сайта отклонён."}, 403)
            if (
                request.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                return JSONResponse({"detail": "Ожидается JSON."}, 415)
            if int(request.headers.get("content-length", 0)) > 24000:
                return JSONResponse({"detail": "Слишком большое письмо."}, 413)
        result = await call_next(request)
        result.headers["Cache-Control"] = "no-store"
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["X-Frame-Options"] = "DENY"
        return result

    @app.exception_handler(ReviewNeeded)
    async def review_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    @app.exception_handler(Conflict)
    async def conflict_handler(request, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.exception_handler(Unknown)
    async def unknown_handler(request, exc):
        return JSONResponse({"detail": "Заявка не найдена."}, 404)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def index():
        text = (ROOT / "logist.html").read_text(encoding="utf-8")
        return text.replace('data-runtime="offline"', 'data-runtime="api"', 1)

    @app.post("/api/help")
    async def lookup(body: Question):
        """Найти раздел учебного регламента. Вопросы не записываются в журнал."""
        return await guide.answer(body.question)

    @app.get("/api/requests")
    async def listing():
        """Входящие заявки с решениями, статусами и журналом."""
        return await store.all()

    @app.post("/api/intake")
    async def receive(source: Envelope, response: Response):
        """Принять письмо и уже структурированную накладную. Повтор возвращает прежнюю заявку."""
        async with store.write() as conn:
            created = await store.receive(conn, source)
            response.status_code = 201 if created else 200
            return {"created": created, "order": await store.get(conn, source.id)}

    @app.post("/api/requests/{number}/dispatch")
    async def dispatch(number: int, body: Decision):
        """Подтвердить разночтения, передать запись в учебную CRM или повторить отправку."""
        return await store.dispatch(number, body.choices)

    @app.post("/api/demo/reset")
    async def reset():
        """Заменить только четыре учебные таблицы исходными примерами."""
        await store.reset()
        return await store.all()

    return app


app = create_app(
    model_dir=os.getenv("LOGIST_E5", ""), pgvector=os.getenv("LOGIST_VECTOR") == "1"
)
