"""Stateless API for the hosted demo. No order, reset, file or storage endpoints."""

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .guide import Guide, Question


def create_public_app(model_dir: str):
    guide = Guide(None, model_dir)
    slots = asyncio.Semaphore(2)

    @asynccontextmanager
    async def lifespan(app):
        if not model_dir:
            raise RuntimeError("Set LOGIST_E5 to the verified local model directory")
        await guide.init()
        yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def filter_request(request: Request, call_next):
        if request.method == "POST":
            origin = request.headers.get("origin")
            if origin and origin != "https://logist.petunin.pro":
                return JSONResponse({"detail": "Недопустимый источник."}, 403)
            if (
                request.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                return JSONResponse({"detail": "Ожидается JSON."}, 415)
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or len(size) > 4 or int(size) > 2048:
                return JSONResponse({"detail": "Проверьте размер запроса."}, 413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Введите вопрос от 2 до 240 символов."}, 422)

    @app.post("/api/help")
    async def lookup(body: Question):
        if slots.locked():
            return JSONResponse({"detail": "Попробуйте ещё раз."}, 503)
        async with slots:
            return await guide.answer(body.question)

    return app


app = create_public_app(os.getenv("LOGIST_E5", ""))
