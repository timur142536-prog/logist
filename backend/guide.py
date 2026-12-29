"""Private handbook retrieval. Only verified paragraphs are returned to the operator."""

import asyncio
import json
import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from threading import Lock

from pydantic import Field
from sqlalchemy import text

from .domain import Contract
from .store import ROOT

DATA = json.loads((ROOT / "examples/rules.json").read_text(encoding="utf-8"))
UNRELATED = (
    "тариф",
    "стоимост",
    "цен",
    "оплат",
    "скидк",
    "платеж",
    "зарплат",
    "телефон",
    "парол",
    "реквиз",
    "погод",
    "счет",
    "заказат",
    "доставят",
    "страхов",
    "прибуд",
    "пропуск",
    "комисс",
    "склад",
    "фрахт",
    "расцен",
    "предоплат",
)
PHRASES = (
    "стоит достав",
    "сколько стоит",
    "стоить",
    "сколько будет стоить",
    "сколько весит",
    "сколько времени",
    "время прибытия",
    "сколько осталось",
    "когда приедет",
)
EMPTY = "Такого ответа в регламенте нет. Уточните вопрос у диспетчера."


class Question(Contract):
    question: str = Field(min_length=2, max_length=240)


def words(phrase):
    return re.findall(r"[а-яa-z0-9-]+", phrase.lower().replace("ё", "е"))


def lexical_scores(query: str) -> list[int]:
    tokens = set(words(query)) - {"местами"}
    return [
        sum(
            any(word.startswith(prefix) for prefix in doc["keywords"])
            for word in tokens
        )
        for doc in DATA
    ]


def in_scope(query):
    lowered = " ".join(words(query))
    if any(x in lowered for x in PHRASES):
        return False
    return not any(w.startswith(x) for w in words(query) for x in UNRELATED)


class Encoder:
    """One local CPU session. No downloads or external messages while serving."""

    def __init__(self, path: str):
        import numpy as np
        import onnxruntime as rt
        from tokenizers import Tokenizer

        self.np = np
        self.lock = Lock()
        opts = rt.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        self.tokenizer = Tokenizer.from_file(
            str(Path(path) / "tokenizer.json")
        ).compile()
        self.session = rt.InferenceSession(
            str(Path(path) / "model_quantized.onnx"),
            opts,
            providers=["CPUExecutionProvider"],
        )
        self.index = np.stack(
            [
                self.vector(
                    "passage: "
                    + doc["title"]
                    + ". "
                    + doc["question"]
                    + " "
                    + doc["text"]
                )
                for doc in DATA
            ]
        )

    def vector(self, phrase):
        np = self.np
        with self.lock:
            enc = self.tokenizer.encode(phrase)
            # Each sequence is run separately, without padding.
            inputs = {
                name: np.asarray([values], dtype=np.int64)
                for name, values in [
                    ("input_ids", enc.ids),
                    ("attention_mask", enc.attention_mask),
                    ("token_type_ids", enc.type_ids),
                ]
            }
            hidden = self.session.run(None, inputs)[0][0]
        vector = hidden.mean(axis=0)
        return vector / max(np.linalg.norm(vector), 1e-12)


@lru_cache(maxsize=1)
def load_encoder(folder: str):
    return Encoder(folder)


def choose(query: str, scores: Sequence[float] | None) -> int | None:
    if not in_scope(query):
        return None
    votes = lexical_scores(query)
    if scores is None:
        top = max(votes)
        return votes.index(top) if top and votes.count(top) == 1 else None
    # Prefer the same operator vocabulary when cosine similarities are close.
    ranked = sorted(
        ((s + min(votes[i], 2) * 0.048, i) for i, s in enumerate(scores)), reverse=True
    )
    (best, i), (second, _) = ranked[:2]
    if not votes[i] and (scores[i] < 0.852 or best - second < 0.029):
        return None
    if best - second < 0.008:
        return None
    return i


class Guide:
    def __init__(self, store, folder="", pgvector=False):
        self.engine = store.engine if store is not None else None
        self.folder = folder
        self.encoder = None
        self.pgvector = pgvector
        if pgvector and (store is None or store.is_sqlite or not folder):
            raise ValueError("Для pgvector нужны PostgreSQL и LOGIST_E5.")

    async def init(self):
        if self.folder:
            self.encoder = await asyncio.to_thread(load_encoder, self.folder)
        if self.pgvector:
            # Provision the extension separately on an isolated demo database.
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT '[1,0]'::vector <=> '[0,1]'::vector"))

    async def rank(self, query):
        if self.encoder is None:
            return None
        vector = await asyncio.to_thread(self.encoder.vector, "query: " + query)
        if not self.pgvector:
            return (self.encoder.index @ vector).tolist()
        # The handbook has seven sections. Exact KNN over bound input vectors avoids
        # shared table writes, migrations or privilege changes on startup.
        data = self.encoder.index.tolist()
        async with self.engine.connect() as conn:
            result = await conn.execute(
                text("""
                SELECT n, 1 - (CAST(d AS vector) <=> CAST(:q AS vector)) AS similarity
                FROM jsonb_array_elements_text(CAST(:docs AS jsonb)) WITH ORDINALITY AS t(d,n)
                ORDER BY similarity DESC
            """),
                {"docs": json.dumps(data), "q": json.dumps(vector.tolist())},
            )
            scores = {n: s for n, s in result}
            return [scores[n + 1] for n in range(len(data))]

    async def answer(self, query):
        mode = "pgvector" if self.pgvector else "e5" if self.encoder else "keywords"
        scores = await self.rank(query) if in_scope(query) else None
        idx = choose(query, scores)
        if idx is None:
            return {"mode": mode, "answer": EMPTY, "source": None}
        doc = DATA[idx]
        return {
            "mode": mode,
            "answer": doc["text"],
            "source": {k: doc[k] for k in ("section", "title", "detail")},
        }
