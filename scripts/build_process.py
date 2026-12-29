"""Generate BPMN with DI and a standalone SVG from one process model."""

import xml.etree.ElementTree as ET
from html import escape
from pathlib import Path

NS = {
    "bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL",
    "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI",
    "di": "http://www.omg.org/spec/DD/20100524/DI",
    "dc": "http://www.omg.org/spec/DD/20100524/DC",
}
for p, n in NS.items():
    ET.register_namespace(p, n)


def q(p, t):
    return ET.QName(NS[p], t).text


def put(parent, p, t, **attrs):
    return ET.SubElement(parent, q(p, t), {k: str(v) for k, v in attrs.items()})


root = ET.Element(
    q("bpmn", "definitions"),
    {"id": "Freight_Check", "targetNamespace": "https://example.org/freight/demo"},
)
proc = put(
    root,
    "bpmn",
    "process",
    id="ReceiveOrder",
    name="Сверка заявки на перевозку",
    isExecutable="false",
)
put(
    proc, "bpmn", "documentation"
).text = "Обработка валидных входящих данных. Некорректные запросы и повторное использование идентификатора с другим содержимым отклоняются до начала процесса. Ветка повтора показана для учебного таймаута после записи в CRM."
di = put(root, "bpmndi", "BPMNDiagram", id="Diagram")
plane = put(di, "bpmndi", "BPMNPlane", id="Plane", bpmnElement="ReceiveOrder")
N = [
    ("Start", "startEvent", "Заявка", 50, 207, 36, 36),
    ("Intake", "serviceTask", "Проверить|ID события", 130, 184, 147, 82),
    ("Repeat", "exclusiveGateway", "Уже получали?", 324, 200, 50, 50),
    ("Known", "endEvent", "Вернуть прежнюю запись", 331, 47, 36, 36),
    ("Compare", "serviceTask", "Сверить письмо|с накладной", 438, 184, 158, 82),
    ("Issue", "exclusiveGateway", "Есть расхождения?", 668, 200, 50, 50),
    ("Decide", "userTask", "Диспетчер уточняет|данные у клиента", 724, 333, 184, 88),
    ("Merge", "exclusiveGateway", "", 924, 200, 50, 50),
    ("Deliver", "serviceTask", "Сохранить выбор|и передать в CRM", 1026, 184, 179, 82),
    ("Receipt", "exclusiveGateway", "Ответ получен?", 1272, 200, 50, 50),
    ("Retry", "userTask", "Повторить отправку|с тем же ID", 1202, 333, 190, 88),
    ("Finish", "endEvent", "Запись подтверждена", 1443, 207, 36, 36),
]
E = [
    ("Start", "Intake", "", [(86, 225), (130, 225)]),
    ("Intake", "Repeat", "", [(277, 225), (324, 225)]),
    ("Repeat", "Known", "Да", [(349, 200), (349, 83)]),
    ("Repeat", "Compare", "Нет", [(374, 225), (438, 225)]),
    ("Compare", "Issue", "", [(596, 225), (668, 225)]),
    ("Issue", "Decide", "Да", [(693, 250), (693, 377), (724, 377)]),
    ("Issue", "Merge", "Нет", [(718, 225), (924, 225)]),
    ("Decide", "Merge", "", [(908, 377), (949, 377), (949, 250)]),
    ("Merge", "Deliver", "", [(974, 225), (1026, 225)]),
    ("Deliver", "Receipt", "", [(1205, 225), (1272, 225)]),
    ("Receipt", "Finish", "Да", [(1322, 225), (1443, 225)]),
    ("Receipt", "Retry", "Нет", [(1297, 250), (1297, 333)]),
    ("Retry", "Deliver", "", [(1202, 377), (1115, 377), (1115, 266)]),
]


def box(n, x, y, w, h):
    put(n, "dc", "Bounds", x=int(x), y=int(y), width=w, height=h)


def label(n, cx, cy, w=202):
    box(put(n, "bpmndi", "BPMNLabel"), cx - w / 2, cy - 11, w, 22)


S = [
    """<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="624" viewBox="0 0 1600 624" role="img" aria-labelledby="title description"><title id="title">Сверка заявки на перевозку</title><desc id="description">Если документы не совпадают, диспетчер подтверждает данные. При потере ответа CRM запись проверяется по прежнему ID.</desc><defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0,0 L6,3 L0,6 Z" fill="#627085"/></marker></defs><rect width="100%" height="100%" fill="white"/><g font-family="Inter,Arial,sans-serif" fill="#101d32"><text x="54" y="52" font-weight="700" font-size="29">Сверка заявки на перевозку</text><text x="1546" y="49" font-size="16" text-anchor="end" fill="#1544cc">Логист  /  BPMN 2.0</text><path d="M54 77H1546" stroke="#d4ddeb"/><g transform="translate(0 90)" text-anchor="middle" font-size="16">"""
]
for ident, typ, title, x, y, w, h in N:
    obj = put(
        proc,
        "bpmn",
        typ,
        id=ident,
        **({"name": title.replace("|", " ")} if title else {}),
    )
    for j, (a, b, _, _) in enumerate(E):
        if b == ident:
            put(obj, "bpmn", "incoming").text = f"F{j}"
    for j, (a, b, _, _) in enumerate(E):
        if a == ident:
            put(obj, "bpmn", "outgoing").text = f"F{j}"
    shape = put(
        plane,
        "bpmndi",
        "BPMNShape",
        id="V" + ident,
        bpmnElement=ident,
        **({"isMarkerVisible": "true"} if typ == "exclusiveGateway" else {}),
    )
    box(shape, x, y, w, h)
    cx = x + w // 2
    cy = y + h // 2
    if typ.endswith("Event"):
        S.append(
            f'<circle cx="{cx}" cy="{cy}" r="17" stroke="#173ac1" stroke-width="{2 if typ == "startEvent" else 4}" fill="white"/>'
        )
        ty = cy - 34 if ident == "Known" else cy + 44
    elif typ == "exclusiveGateway":
        S.append(
            f'<path d="M{cx} {y}l25 25 -25 25 -25 -25Z" fill="#f3f6fe" stroke="#1544cc" stroke-width="2"/><path d="M{cx - 8} {cy - 8}l16 16 M{cx - 8} {cy + 8}l16 -16" stroke="#1544cc" stroke-width="3"/>'
        )
        ty = cy + 50 if ident == "Repeat" else cy - 43
    else:
        task = typ == "userTask"
        S.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" stroke="{"#cb8e30" if task else "#6c88ca"}" stroke-width="1.7" fill="{"#fff8e6" if task else "#f5f8ff"}"/>'
        )
        S.append(
            f'<text x="{cx}" y="{y + 19}" font-size="12" font-weight="bold" fill="{"#895615" if task else "#1747c7"}">{"ДИСПЕТЧЕР" if task else "СЕРВИС"}</text>'
        )
        title = title.replace(
            "Диспетчер уточняет|данные у клиента", "Уточнить данные|у клиента"
        )
        ty = cy + 4
    if title and not typ.endswith("Task"):
        label(shape, cx, ty - 5, 240 if ident != "Start" else 90)
    for k, s in enumerate(title.split("|")):
        S.append(f'<text x="{cx}" y="{ty + 19 * k}">{escape(s)}</text>')
for j, (a, b, s, pts) in enumerate(E):
    put(
        proc,
        "bpmn",
        "sequenceFlow",
        id=f"F{j}",
        sourceRef=a,
        targetRef=b,
        **({"name": s} if s else {}),
    )
    edge = put(plane, "bpmndi", "BPMNEdge", id="E" + str(j), bpmnElement=f"F{j}")
    for x, y in pts:
        put(edge, "di", "waypoint", x=x, y=y)
    S.append(
        '<polyline marker-end="url(#arrow)" points="'
        + " ".join(f"{x},{y}" for x, y in pts)
        + '" stroke="#627085" stroke-width="2" fill="none"/>'
    )
    if s:
        x, y = {
            2: (371, 164),
            3: (403, 214),
            5: (671, 306),
            6: (811, 213),
            10: (1380, 214),
            11: (1321, 298),
        }[j]
        label(edge, x, y - 5, 36)
        S.append(f'<text x="{x}" y="{y}" fill="#536782">{s}</text>')
S.append(
    """</g><path d="M54 544H1546" stroke="#d4ddeb"/><text x="54" y="583" fill="#52647E" font-size="17">Входные данные прошли проверку формата. При потере ответа CRM сервис проверяет запись по исходному идентификатору.</text></g></svg>"""
)
ET.indent(root, space="  ")
ET.ElementTree(root).write(
    "workflow/logist.bpmn", encoding="utf-8", xml_declaration=True
)
Path("workflow/process.svg").write_text("\n".join(S))
