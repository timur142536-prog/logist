"""One strict intake contract. Uncertain values cannot reach the CRM."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

City = Annotated[
    str, Field(min_length=2, max_length=70, pattern=r"^[А-ЯЁA-Z][а-яёА-ЯЁa-zA-Z .-]+$")
]
FieldKey = Literal["route", "loading", "pallets", "weight_kg"]
Choice = Literal["email", "invoice"]
FIELDS = ("route", "loading", "pallets", "weight_kg")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Shipment(Contract):
    origin: City
    destination: City
    loading: date
    pallets: Annotated[StrictInt, Field(ge=1, le=500)]
    weight_kg: Annotated[StrictInt, Field(ge=1, le=100000)]

    @model_validator(mode="after")
    def check_consistency(self):
        if self.origin.casefold() == self.destination.casefold():
            raise ValueError("Для демо укажите два разных города.")
        if not (2000 <= self.loading.year <= 2100):
            raise ValueError("Проверьте год погрузки.")
        return self


class Envelope(Contract):
    id: Annotated[StrictInt, Field(ge=1, le=999999)]
    event_id: Annotated[
        str,
        Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]+$"),
    ]
    email: Annotated[str, Field(min_length=8, max_length=2500)]
    invoice: Shipment


class Decision(Contract):
    choices: dict[FieldKey, Choice] = Field(default_factory=dict)


class ReviewNeeded(ValueError):
    """The source cannot be read safely using the supported template."""


MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
CITIES = {
    "москвы": "Москва",
    "москву": "Москва",
    "казани": "Казань",
    "казань": "Казань",
    "тулы": "Тула",
    "тулу": "Тула",
    "омска": "Омск",
    "омск": "Омск",
    "томска": "Томск",
    "томск": "Томск",
    "перми": "Пермь",
    "пермь": "Пермь",
    "уфы": "Уфа",
    "уфу": "Уфа",
    "самары": "Самара",
    "самару": "Самара",
    "санкт-петербурга": "Санкт-Петербург",
    "санкт-петербург": "Санкт-Петербург",
    "новосибирска": "Новосибирск",
    "новосибирск": "Новосибирск",
    "екатеринбурга": "Екатеринбург",
    "екатеринбург": "Екатеринбург",
}
WEIGHT = r"(?<![\w.,+/−-])(\d{1,3}(?: \d{3})+|\d{1,6}(?:[.,]\d{1,3})?)\s*(кг|т)\b"


def one(pattern: str, text: str, label: str):
    matches = list(re.finditer(pattern, text, re.IGNORECASE))
    if len(matches) != 1:
        raise ReviewNeeded(f"Уточните поле «{label}» в письме.")
    return matches[0].groups()


def extract(text: str) -> Shipment:
    """Parse only the sample Russian letter format. Never copy a missing field from the invoice."""
    normalized = " ".join(text.lower().split())
    if re.search(
        r"\b(?:не|вместо|около|примерно|или|кроме|до|отмена|отменить)\b|\d\s*[-–—/]\s*\d|[~≈±<>]",
        normalized,
    ):
        raise ReviewNeeded(
            "В письме есть уточнение или диапазон. Нужна ручная проверка."
        )
    a, b = one(r"\bиз ([а-яё-]+) в ([а-яё-]+)\b", normalized, "Маршрут")
    day, month, year = one(
        r"(?<![\w.-])(\d{1,2}) (" + "|".join(MONTHS) + r") (\d{4})\b",
        normalized,
        "Загрузка",
    )
    (n,) = one(r"(?<![\w.,/−+-])(\d{1,3}) пал(?:л)?ет(?:а|ы|у)?\b", normalized, "Мест")
    value, unit = one(WEIGHT, normalized, "Вес")
    kg = Decimal(value.replace(" ", "").replace(",", ".")) * (
        1000 if unit == "т" else 1
    )
    if kg != int(kg):
        raise ReviewNeeded("Вес должен быть указан с точностью до килограмма.")
    # Any unparsed number could be a revised value or an unsupported date.
    if len(re.findall(r"\d+", normalized)) != 3 + len(re.findall(r"\d+", value)):
        raise ReviewNeeded("В письме есть дополнительные числа. Нужна ручная проверка.")
    try:
        return Shipment(
            origin=CITIES[a],
            destination=CITIES[b],
            loading=date(int(year), MONTHS.index(month) + 1, int(day)),
            pallets=int(n),
            weight_kg=int(kg),
        )
    except (ValueError, KeyError) as err:
        raise ReviewNeeded(
            "Проверьте города, дату погрузки, количество палет и вес."
        ) from err


def diff(email: dict, invoice: dict) -> list[str]:
    return [
        key
        for key in FIELDS
        if any(
            email[k] != invoice[k]
            for k in (("origin", "destination") if key == "route" else (key,))
        )
    ]


def payload(row: dict, choices: dict) -> dict:
    if set(choices) != set(row["conflicts"]):
        raise ReviewNeeded(
            "Выберите источник для каждого расхождения и только для него."
        )
    data = dict(row["email_fields"])
    for key, source in choices.items():
        if source == "invoice":
            for k in ("origin", "destination") if key == "route" else (key,):
                data[k] = row["invoice"][k]
    return {
        "external_id": f"logist-{row['id']}",
        **Shipment.model_validate(data).model_dump(mode="json"),
    }
