import json
from pathlib import Path
from uuid import NAMESPACE_DNS, uuid5


def uid(s):
    return str(uuid5(NAMESPACE_DNS, "logist.example." + s))


nodes = []
links = {}


def node(label, kind, x, y, args):
    v = {"manualTrigger": 1, "httpRequest": 4.3, "if": 2.2}
    nodes.append(
        {
            "name": label,
            "parameters": args,
            "type": "n8n-nodes-base." + kind,
            "typeVersion": v[kind],
            "position": [x, y],
            "id": uid(label),
        }
    )
    return label


def connect(a, *links_to):
    links[a] = {
        "main": [
            [{"node": dest, "type": "main", "index": 0} for dest in dests]
            for dests in links_to
        ]
    }


def http(label, path, x, y, payload=None):
    url = "http://127.0.0.1:59174/api/" + path
    if "{{" in url:
        url = "=" + url
    args = {
        "url": url,
        "authentication": "none",
        "method": "GET" if payload is None else "POST",
        "options": {"timeout": 8000},
    }
    if payload is not None:
        args.update(
            sendBody=True,
            contentType="json",
            specifyBody="json",
            jsonBody=json.dumps(payload, ensure_ascii=False, indent=2),
        )
    return node(label, "httpRequest", x, y, args)


def cond(label, value, x, y):
    return node(
        label,
        "if",
        x,
        y,
        {
            "conditions": {
                "options": {
                    "caseSensitive": True,
                    "leftValue": "",
                    "typeValidation": "strict",
                    "version": 2,
                },
                "conditions": [
                    {
                        "id": uid(label + "test"),
                        "leftValue": "={{ $json.order.state }}",
                        "rightValue": value,
                        "operator": {"type": "string", "operation": "equals"},
                    }
                ],
                "combinator": "and",
            },
            "options": {},
        },
    )


start = node("Ручная проверка", "manualTrigger", 0, 200, {})
check = http(
    "Заявка 105 с расхождениями",
    "intake",
    270,
    100,
    json.loads(Path("examples/new.json").read_text()),
)
exact = http(
    "Заявка 106 без расхождений",
    "intake",
    270,
    360,
    {
        "id": 106,
        "event_id": "inbox-2027-106",
        "email": "Загрузите 7 палет из Перми в Москву 21 января 2027. Вес 1,3 т.",
        "invoice": {
            "origin": "Пермь",
            "destination": "Москва",
            "loading": "2027-01-21",
            "pallets": 7,
            "weight_kg": 1300,
        },
    },
)
ok = cond("Можно передать в CRM?", "ready", 565, 200)
send = http(
    "Передать в учебную CRM",
    "requests/{{ $json.order.id }}/dispatch",
    866,
    10,
    {"choices": {}},
)
manual = cond("Нужно решение диспетчера?", "review", 866, 315)
help = http(
    "Подсказка по дате и палетам",
    "help",
    1160,
    210,
    {"question": "Как проверить дату и количество палет?"},
)
state = http("Проверить очередь без отправки", "requests", 1160, 480)
connect(start, [check, exact])
connect(check, [ok])
connect(exact, [ok])
connect(ok, [send], [manual])
connect(manual, [help], [state])
a = {
    "name": "Логист · Проверка входящих заявок",
    "active": False,
    "nodes": nodes,
    "connections": links,
    "settings": {"executionOrder": "v1"},
    "pinData": {},
}
Path("workflow/logist.n8n.json").write_text(
    json.dumps(a, ensure_ascii=False, indent=2) + "\n"
)
