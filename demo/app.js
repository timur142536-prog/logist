"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) =>
    String(s).replace(
      /[&<>"']/g,
      (x) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[x],
    );
  const source = (id) => JSON.parse($(id).textContent);
  const api = document.documentElement.dataset.runtime === "api";
  const published = document.documentElement.dataset.runtime === "public";
  const narrow = matchMedia("(max-width:884px)");
  let rows = source("data"),
    current = 104,
    tab = "check",
    busy = false,
    timer;
  let drafts = new Map();
  const labels = {
    review: "Нужна сверка",
    ready: "Готово к отправке",
    sent: "В CRM",
    error: "Ошибка CRM",
    queued: "В очереди",
  };
  const tabs = { check: "Сверка", log: "Журнал", json: "Данные CRM" };
  const fields = {
    route: "Маршрут",
    loading: "Загрузка",
    pallets: "Мест",
    weight_kg: "Вес",
  };
  const questions = {
    route: "Какой маршрут передать в CRM?",
    loading: "На какую дату назначить загрузку?",
    pallets: "Сколько палет передать в CRM?",
    weight_kg: "Какой вес передать в CRM?",
  };
  const icons = {
    book: '<path d="M12 5Q8 2 2 4v15q5-2 10 1 5-3 10-1V4q-6-2-10 1v15"/>',
    search: '<circle cx="10.5" cy="10.5" r="7.5"/><path d="M16 16l5 5"/>',
    reset: '<path d="M3 11a9 9 0 1 1 2.5 7.3M3 5v6h6"/>',
    mail: '<rect x="2.1" y="4.25" width="19.8" height="15.5" rx="2.1"/><path d="m3 6 8.1 6a1.6 1.6 0 0 0 1.8 0L21 6"/>',
    file: '<path d="M5 3.5A1.5 1.5 0 0 1 6.5 2H14l5 5v13.5A1.5 1.5 0 0 1 17.5 22h-11A1.5 1.5 0 0 1 5 20.5ZM14 2v5h5M8.5 11h7M8.5 14h7M8.5 17h3.5"/>',
    clip: '<path d="M20.5 11.6l-8.8 8.8a6 6 0 0 1-8.5-8.5l8.4-8.4a4.25 4.25 0 0 1 6 6l-8.5 8.4a2.1 2.1 0 1 1-3-3l7.9-7.8"/>',
    ok: '<circle cx="12" cy="12" r="9.5"/><path d="m7.8 12.2 2.9 2.9 5.8-6.1"/>',
    warn: '<path d="M10.4 4.3a1.87 1.87 0 0 1 3.2 0L22 19a1.55 1.55 0 0 1-1.4 2.3H3.4A1.55 1.55 0 0 1 2 19zM12 9v5m0 3v.15"/>',
    down: '<path d="M12 2.3v13m-4.9-5 4.9 5 4.9-5M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4"/>',
    back: '<path d="m14.5 5-7 7 7 7"/>',
    close: '<path d="M5 5l14 14M5 19 19 5"/>',
    plus: '<path d="M12 4v16M4 12h16"/>',
  };
  const ico = (name, cls = "") =>
    '<svg class="' +
    cls +
    '" viewBox="0 0 24 24" aria-hidden="true">' +
    icons[name] +
    "</svg>";
  const replaySource = (r) => ({
    id: r.id,
    event_id: r.event_id,
    email: r.email,
    invoice: r.invoice,
  });
  const get = () => rows.find((r) => r.id === current);
  const displayState = (r) =>
    r.state === "review" && r.conflicts.join() === "weight_kg"
      ? "Проверить вес"
      : labels[r.state];
  const route = (v, arrow = "→") =>
    v.origin + " " + arrow + " " + v.destination;
  const dateOpt = new Intl.DateTimeFormat("ru-RU", {
    day: "numeric",
    month: "long",
    timeZone: "UTC",
  });
  const asKg = (n) =>
    new Intl.NumberFormat("ru-RU", { useGrouping: "always" }).format(n) + " кг";
  const count = (n) =>
    n +
    " " +
    (n % 100 >= 11 && n % 100 <= 14
      ? "палет"
      : n % 10 === 1
        ? "палета"
        : [2, 3, 4].includes(n % 10)
          ? "палеты"
          : "палет");
  const fmt = (v, k, full = false) =>
    ({
      route: route(v, "—"),
      loading:
        dateOpt.format(new Date(v.loading)) +
        (full ? " " + v.loading.slice(0, 4) : ""),
      pallets: count(v.pallets),
      weight_kg: asKg(v.weight_kg),
    })[k];
  const getDraft = (r) => drafts.get(r.id) || {};
  const isResolved = (r) => r.conflicts.every((k) => getDraft(r)[k]);
  function prepare(r, choices) {
    const value = { external_id: "logist-" + r.id, ...r.email_fields };
    for (const [k, v] of Object.entries(choices))
      if (v === "invoice") {
        for (const f of k === "route" ? ["origin", "destination"] : [k])
          value[f] = r.invoice[f];
      }
    return value;
  }
  function toast(text) {
    clearTimeout(timer);
    $("toast").textContent = text;
    $("toast").classList.add("show");
    timer = setTimeout(() => {
      $("toast").classList.remove("show");
      $("toast").textContent = "";
    }, 2800);
  }
  function download(name, text, mime) {
    const url = URL.createObjectURL(new Blob([text], { type: mime })),
      a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  function csv() {
    const data = [
      [
        "Заявка",
        "Откуда",
        "Куда",
        "Загрузка",
        "Палет",
        "Письмо, кг",
        "Накладная, кг",
        "В CRM, кг",
        "Статус",
        "ID в CRM",
      ],
    ];
    for (const r of rows) {
      const val = r.crm || r.email_fields,
        getVal = (f, k) => (!r.crm && r.conflicts.includes(k) ? "" : val[f]);
      data.push([
        r.id,
        getVal("origin", "route"),
        getVal("destination", "route"),
        getVal("loading", "loading"),
        getVal("pallets", "pallets"),
        r.email_fields.weight_kg,
        r.invoice.weight_kg,
        r.state === "sent" ? r.crm.weight_kg : "",
        displayState(r),
        r.state === "sent" ? r.crm.external_id : "",
      ]);
    }
    const cell = (v) =>
      '"' +
      String(v)
        .replace(/^[\t\r\n =+@-]/, (s) => "'" + s)
        .replaceAll('"', '""') +
      '"';
    download(
      "logist-orders.csv",
      "\uFEFF" + data.map((a) => a.map(cell).join(";")).join("\r\n"),
      "text/csv;charset=utf-8",
    );
  }
  async function request(path, data) {
    const opts = data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        }
      : {};
    const res = await fetch("/api/" + path, {
      ...opts,
      signal: AbortSignal.timeout(published ? 3500 : 11000),
    });
    const body = await res.json();
    if (!res.ok)
      throw new Error(
        typeof body.detail === "string"
          ? body.detail
          : "Проверьте параметры заявки.",
      );
    return body;
  }
  async function run(fn) {
    if (busy) return;
    busy = true;
    const btn = $("send");
    if (btn) btn.disabled = true;
    $("workspace").setAttribute("aria-busy", "true");
    try {
      await fn();
    } catch (err) {
      if (api) {
        try {
          rows = await request("requests");
          if (!get()) current = rows[0].id;
          render();
        } catch (_) {}
      }
      toast(
        err instanceof TypeError || err.name === "TimeoutError"
          ? "Не удалось связаться с сервером. Проверьте подключение и повторите."
          : err.message,
      );
    } finally {
      busy = false;
      if (btn) btn.disabled = false;
      $("workspace").removeAttribute("aria-busy");
    }
  }
  const stamp = (r, kind) =>
    r.events.push({ kind, at: new Date().toISOString() });
  async function send() {
    const r = get(),
      choices = getDraft(r);
    if (r.state === "review" && !isResolved(r)) {
      const missing = r.conflicts.find((k) => !choices[k]);
      $("problem").textContent =
        "Выберите значение в поле «" + fields[missing] + "».";
      document.querySelector('input[name="' + missing + '"]').focus();
      return;
    }
    if (r.state === "sent") return;
    await run(async () => {
      const retry = r.state === "error";
      if (api)
        rows[rows.indexOf(r)] = await request(
          "requests/" + r.id + "/dispatch",
          { choices },
        );
      else {
        if (!r.crm) {
          r.choices = { ...choices };
          r.crm = prepare(r, choices);
          stamp(r, r.conflicts.length ? "approved" : "queued");
        }
        if (retry) stamp(r, "retry");
        r.attempts += 1;
        r.state = "sent";
        stamp(r, retry ? "reconciled" : "sent");
      }
      drafts.delete(current);
      render();
      toast(
        retry
          ? "Заявка уже была в CRM. Дубля нет."
          : "Готово. Заявка № " + current + " в учебной CRM.",
      );
      $("details")?.focus({ preventScroll: true });
    });
  }
  async function replay() {
    await run(async () => {
      const r = get();
      if (api) {
        const res = await request("intake", replaySource(r));
        rows[rows.indexOf(r)] = res.order;
        if (res.created) {
          render();
          toast("Сервер восстановил заявку.");
          return;
        }
      } else stamp(r, "duplicate");
      render();
      toast("Повтор распознан. Заявок по-прежнему " + rows.length + ".");
      $("repeat")?.focus({ preventScroll: true });
    });
  }
  async function add() {
    await run(async () => {
      const r = source("extra");
      if (api) {
        await request("intake", replaySource(r));
        rows = await request("requests");
      } else if (!rows.some((t) => t.id === r.id)) rows.unshift(r);
      select(r.id);
      toast("Проверьте дату загрузки и число палет.");
    });
  }
  function rail() {
    $("qty").textContent = rows.length;
    $("rows").innerHTML = rows
      .map(
        (r) =>
          '<button class="order" data-order="' +
          r.id +
          '" aria-current="' +
          (r.id === current) +
          '"><span class="symbol">' +
          ico(r.state === "review" || r.state === "error" ? "mail" : "file") +
          '</span><span><span class="route"><strong>' +
          esc(route(r.crm || r.email_fields)) +
          "</strong><small>№ " +
          r.id +
          '</small></span><span class="state"><span class="dot ' +
          r.state +
          '"></span>' +
          displayState(r) +
          "</span></span></button>",
      )
      .join("");
    $("more").innerHTML = rows.some((r) => r.id === 105)
      ? ""
      : '<button id="add">' + ico("plus") + "Ещё пример</button>";
    if ($("add")) $("add").onclick = add;
  }
  function select(id) {
    $("toast").classList.remove("show");
    current = id;
    tab = "check";
    render();
    $("workspace").classList.remove("showRail");
    $("detail").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  function sheet(h, content, action) {
    $("modalInner").innerHTML =
      '<button autofocus class="close" id="close" aria-label="Закрыть">' +
      ico("close") +
      '</button><h2 id="modalHeading">' +
      esc(h) +
      "</h2>" +
      content;
    $("close").onclick = () => $("modal").close();
    if (action)
      $("confirm").onclick = () => {
        $("modal").close();
        action();
      };
    if ($("cancel")) $("cancel").onclick = () => $("modal").close();
    $("modal").showModal();
  }
  /* guide */
  function attachment() {
    const r = get();
    sheet(
      "Накладная № " + r.id,
      "<dl>" +
        Object.entries(fields)
          .map(
            ([k, v]) =>
              "<div><dt>" +
              v +
              "</dt><dd>" +
              esc(fmt(r.invoice, k, true)) +
              "</dd></div>",
          )
          .join("") +
        '</dl><p class="note">Учебные данные из вложения к письму.</p><div class="buttonrow"><button id="file" class="outline">' +
        ico("down") +
        "Скачать JSON</button></div>",
    );
    $("file").onclick = () =>
      download(
        "invoice-" + r.id + ".json",
        JSON.stringify(r.invoice, null, 2),
        "application/json",
      );
  }
  function mail(r) {
    let flagged = esc(r.email);
    const mark = (m) => "<mark>" + m + "</mark>";
    if (r.conflicts.includes("weight_kg"))
      flagged = flagged.replace(/\d[\d ,.\u00a0]*(?:кг|т)(?=\.|\s|$)/u, mark);
    if (r.conflicts.includes("pallets"))
      flagged = flagged.replace(/\d+\s+пал(?:л)?ет[ыуaа]?/iu, mark);
    if (r.conflicts.includes("loading"))
      flagged = flagged.replace(/\d{1,2}\s+[а-яё]+\s+\d{4}/iu, mark);
    if (r.conflicts.includes("route"))
      flagged = flagged.replace(/из [а-яё-]+ в [а-яё-]+/iu, mark);
    return (
      '<section class="letter">' +
      ico("mail") +
      '<div class="paperhead"><h3 class="dochead">Письмо клиента</h3><button type="button" class="guide" id="guide">' +
      ico("book") +
      "<span>Регламент</span></button></div><p>" +
      flagged +
      '</p><button id="invoice" class="link">' +
      ico("clip") +
      "Накладная № " +
      r.id +
      "</button></section>"
    );
  }
  function comparison(r) {
    const head =
      '<table aria-label="Сверка данных письма и накладной"><thead><tr><th scope="col">Параметр</th><th scope="col">Письмо</th><th scope="col">Накладная</th><th scope="col">Решение</th></tr></thead><tbody>';
    return (
      head +
      Object.entries(fields)
        .map(([k, label]) => {
          const mismatch = r.conflicts.includes(k),
            confirmed = r.choices[k],
            includeYear =
              r.email_fields.loading.slice(0, 4) !==
              r.invoice.loading.slice(0, 4);
          const status = confirmed
            ? confirmed === "email"
              ? "Из письма"
              : "Из накладной"
            : mismatch
              ? "Расхождение"
              : "Совпадает";
          return (
            '<tr class="' +
            (mismatch && !confirmed ? "mismatch" : "") +
            '"><th scope="row">' +
            label +
            "</th><td>" +
            esc(fmt(r.email_fields, k, includeYear)) +
            "</td><td>" +
            esc(fmt(r.invoice, k, includeYear)) +
            '</td><td title="' +
            status +
            '">' +
            (mismatch && !confirmed
              ? ico("warn", "warn")
              : ico("ok", "match")) +
            "<span>" +
            status +
            "</span></td></tr>"
          );
        })
        .join("") +
      "</tbody></table>"
    );
  }
  function bottom(r) {
    if (r.state === "review") {
      let out = '<form class="decide" id="decision">';
      for (const k of r.conflicts) {
        const choice = (v, from) =>
          '<label><input type="radio" name="' +
          k +
          '" value="' +
          v +
          '" ' +
          (getDraft(r)[k] === v ? "checked" : "") +
          "><span>" +
          esc(
            fmt(
              from,
              k,
              k === "loading" &&
                r.invoice.loading.slice(0, 4) !==
                  r.email_fields.loading.slice(0, 4),
            ),
          ) +
          "</span></label>";
        out +=
          '<div class="choice"><h3 id="q-' +
          k +
          '">' +
          questions[k] +
          '</h3><div class="controls"><div role="radiogroup" aria-labelledby="q-' +
          k +
          '" class="decision">' +
          choice("email", r.email_fields) +
          choice("invoice", r.invoice) +
          "</div>";
        if (k === r.conflicts.at(-1))
          out +=
            '<button type="submit" class="primary" id="send">Подтвердить и отправить</button>';
        out += "</div></div>";
      }
      return out + '<p id="problem" role="alert"></p></form>';
    }
    const action = {
      ready: [
        "Данные совпадают",
        "В учебную CRM уйдёт одна заявка.",
        "Отправить в CRM",
      ],
      sent: [
        "Заявка в CRM",
        r.crm
          ? route(r.crm) +
            " · " +
            fmt(r.crm, "pallets") +
            " · " +
            fmt(r.crm, "weight_kg")
          : "",
        "Посмотреть запись",
      ],
      error: [
        "CRM не ответила вовремя",
        "Проверим, успела ли CRM сохранить заявку. Повтор не создаст дубль.",
        "Повторить отправку",
      ],
      queued: [
        "Отправка прервана",
        "Выбор сохранён. Продолжите с того же места.",
        "Продолжить отправку",
      ],
    }[r.state];
    const done = r.state === "sent";
    return (
      '<div class="notice ' +
      r.state +
      '"><div><h3 class="noteTitle">' +
      (done || r.state === "ready" ? ico("ok") : ico("warn")) +
      esc(action[0]) +
      '</h3><p class="note">' +
      esc(action[1]) +
      '</p></div><button id="' +
      (done ? "details" : "send") +
      '" class="' +
      (done ? "outline" : "primary") +
      '">' +
      action[2] +
      "</button></div>"
    );
  }
  const timeline = {
    received: ["Письмо принято", "Сохранён идентификатор входящего события."],
    parsed: ["Поля извлечены", "Дата и вес приведены к одному формату."],
    matched: ["Сверка пройдена", "Четыре поля совпали с накладной."],
    review: ["Нужна проверка", ""],
    approved: ["Менеджер подтвердил выбор", ""],
    queued: ["Заявка в очереди", "Данные сохранены до отправки."],
    sent: ["CRM приняла заявку", ""],
    timeout: [
      "Подтверждение потеряно",
      "Время ожидания истекло. Статус записи пока неизвестен.",
    ],
    retry: ["Повторная отправка", "Использован прежний идентификатор заявки."],
    reconciled: [
      "Запись в CRM найдена",
      "Подтвердили приём, вторую запись не создавали.",
    ],
    duplicate: [
      "Повторное письмо пропущено",
      "Идентификатор и содержимое совпали. Новая заявка не нужна.",
    ],
  };
  function historyPane(r) {
    const desc = {
      review:
        "Не совпали поля «" +
        r.conflicts.map((k) => fields[k]).join("», «") +
        "».",
      approved: Object.entries(r.choices)
        .map(
          ([k, v]) =>
            fields[k] +
            " — " +
            fmt(r.crm, k, true) +
            (v === "email" ? " из письма" : " из накладной"),
        )
        .join(". "),
      sent: r.crm ? "Номер записи " + r.crm.external_id + "." : "",
    };
    return (
      '<ol class="loglist">' +
      r.events
        .map((ev, i) => {
          const [label, body] = timeline[ev.kind];
          return (
            '<li><b aria-hidden="true">' +
            (i + 1) +
            "</b><div><strong>" +
            esc(label) +
            '</strong><p class="note">' +
            esc(desc[ev.kind] || body) +
            "</p></div>" +
            (ev.at
              ? "<time>" +
                esc(new Date(ev.at).toLocaleTimeString("ru-RU")) +
                "</time>"
              : "") +
            "</li>"
          );
        })
        .join("") +
      '</ol><div class="buttonrow"><button id="repeat" class="outline">' +
      ico("reset") +
      'Получить письмо повторно</button></div><p class="note" style="margin-top:.7rem">Проверка защиты от дублей · ' +
      esc(r.event_id) +
      "</p>"
    );
  }
  function crmPane(r) {
    const confirmed = r.state === "sent";
    const loaded = !!r.crm || isResolved(r);
    const title = confirmed
      ? "Запись в CRM"
      : r.state === "error"
        ? "Ожидаем подтверждения"
        : r.state === "queued"
          ? "Запись в очереди"
          : "Черновик";
    const body = r.crm || prepare(r, getDraft(r));
    if (!loaded)
      for (const k of r.conflicts.filter((k) => !getDraft(r)[k]))
        for (const f of k === "route" ? ["origin", "destination"] : [k])
          body[f] = null;
    const lines = JSON.stringify(body, null, 2)
      .split("\n")
      .map((line) =>
        line.replace(
          /^(\s*)("[a-z_]+")(: )(.+?)(,?)$/,
          (all, p, k, c, v, z) =>
            p +
            '<span class="jsonKey">' +
            esc(k) +
            "</span>" +
            c +
            '<span class="jsonVal">' +
            esc(v) +
            "</span>" +
            z,
        ),
      );
    const help = !loaded
      ? "Пустые поля ждут вашего выбора на вкладке «Сверка»."
      : confirmed
        ? "Сохранено в учебной CRM. Попыток отправки — " + r.attempts + "."
        : r.state === "error"
          ? "Отправлено. Время ожидания ответа истекло."
          : "Данные пока не переданы в CRM.";
    return (
      '<div class="jsonHead"><h3>' +
      title +
      '</h3><button class="outline" id="jsonExport">' +
      ico("down") +
      'Скачать JSON</button></div><p class="note">' +
      help +
      "</p><pre><code>" +
      lines.join("\n") +
      '</code></pre><button id="reviewBack" class="link">К сверке</button>'
    );
  }
  function switchTab(name, focus = true) {
    clearTimeout(timer);
    $("toast").classList.remove("show");
    $("toast").textContent = "";
    tab = name;
    render();
    if (focus) $("tab-" + tab).focus({ preventScroll: true });
  }
  function render() {
    const r = get();
    rail();
    $("sheetTitle").innerHTML =
      '<div class="titleline"><h1>' +
      esc(route(r.crm || r.email_fields)) +
      "</h1><span>№ " +
      r.id +
      "</span></div>";
    $("tabs").innerHTML = Object.entries(tabs)
      .map(
        ([k, v]) =>
          '<button role="tab" id="tab-' +
          k +
          '" aria-controls="panel" aria-selected="' +
          (tab === k) +
          '" tabindex="' +
          (tab === k ? 0 : -1) +
          '" data-key="' +
          k +
          '">' +
          v +
          "</button>",
      )
      .join("");
    const p = $("panel");
    p.setAttribute("aria-labelledby", "tab-" + tab);
    p.innerHTML =
      tab === "check"
        ? mail(r) + comparison(r) + bottom(r)
        : tab === "log"
          ? historyPane(r)
          : crmPane(r);
    if ($("invoice")) $("invoice").onclick = attachment;
    if ($("guide")) $("guide").onclick = openGuide;
    if ($("decision")) {
      $("decision").onsubmit = (e) => {
        e.preventDefault();
        send();
      };
      $("decision").onchange = (e) => {
        if (!busy) {
          drafts.set(current, {
            ...getDraft(r),
            [e.target.name]: e.target.value,
          });
          $("problem").textContent = "";
        }
      };
    } else if ($("send")) $("send").onclick = send;
    if ($("details")) $("details").onclick = () => switchTab("json");
    if ($("repeat")) $("repeat").onclick = replay;
    if ($("reviewBack")) $("reviewBack").onclick = () => switchTab("check");
    if ($("jsonExport"))
      $("jsonExport").onclick = () =>
        download(
          (r.state === "sent" ? "crm-" : "draft-") + r.id + ".json",
          $("panel").querySelector("code").textContent,
          "application/json",
        );
  }
  $("rows").onclick = (e) => {
    const el = e.target.closest("[data-order]");
    if (el && !busy) select(Number(el.dataset.order));
  };
  $("back").innerHTML = ico("back") + "Заявки";
  $("back").onclick = () => {
    $("workspace").classList.add("showRail");
    document
      .querySelector("[aria-current=true]")
      .focus({ preventScroll: true });
    window.scrollTo(0, 0);
    $("toast").classList.remove("show");
  };
  narrow.addEventListener("change", () => {
    $("workspace").classList.remove("showRail");
  });
  $("tabs").onclick = (e) => {
    if (!busy && e.target.dataset.key) switchTab(e.target.dataset.key);
  };
  $("tabs").onkeydown = (e) => {
    const keys = Object.keys(tabs),
      idx = keys.indexOf(tab),
      m = {
        ArrowLeft: (idx + 2) % 3,
        ArrowRight: (idx + 1) % 3,
        Home: 0,
        End: 2,
      };
    if (Object.hasOwn(m, e.key) && !busy) {
      e.preventDefault();
      switchTab(keys[m[e.key]]);
    }
  };
  $("csv").innerHTML = ico("down") + "Выгрузить CSV";
  $("csv").onclick = csv;
  $("about").onclick = () =>
    sheet(
      "Как работает «Логист»",
      '<p>Сверьте вес в заявке № 104, выберите источник и отправьте данные в учебную CRM. В журнале можно повторить входящее письмо.</p><p>В заявке № 102 потерялось подтверждение. Попробуйте отправить её ещё раз.</p><p class="note">' +
        (api
          ? "Локальный сервер FastAPI хранит тестовые записи и журнал в базе. Письма разобраны по шаблону. Вложения — готовые данные JSON."
          : published
            ? "Заявки и учебная CRM работают в этой вкладке. После обновления страницы примеры вернутся к исходному состоянию. Регламент ищет ответы на сервере с помощью E5."
            : "Автономное демо. Письма уже разобраны, отправка в CRM моделируется в браузере. При перезагрузке всё вернётся в исходное состояние.") +
        '</p><p class="note">Данные вымышлены. Связи с клиентами и внешней CRM нет.</p><a class="aboutSource" href="' +
        document.querySelector(".source").href +
        '" target="_blank" rel="noopener noreferrer">Код, схема и тесты на GitHub ↗</a>',
    );
  $("reset").innerHTML = ico("reset") + "<span>Сбросить</span>";
  $("reset").onclick = () =>
    sheet(
      "Начать заново?",
      '<p>Вернутся четыре исходные заявки. Изменения в учебной CRM и журнале сбросятся.</p><div class="buttonrow"><button class="outline" id="cancel">Отмена</button><button class="primary" id="confirm">Начать заново</button></div>',
      () =>
        run(async () => {
          rows = api ? await request("demo/reset", {}) : source("data");
          drafts.clear();
          current = 104;
          tab = "check";
          $("workspace").classList.remove("showRail");
          render();
          window.scrollTo(0, 0);
          toast("Вернули исходные заявки.");
        }),
    );
  $("modal").onclick = (e) => {
    if (e.target === $("modal")) $("modal").close();
  };
  if (api)
    run(async () => {
      $("sheetTitle").innerHTML = '<p class="note">Загружаем заявки…</p>';
      try {
        rows = await request("requests");
        if (!get()) current = rows[0].id;
        render();
      } catch (e) {
        $("sheetTitle").innerHTML =
          '<h2>Сервер не ответил</h2><p class="note">Проверьте подключение и повторите загрузку.</p><button id="refresh" class="outline">Загрузить ещё раз</button>';
        $("refresh").onclick = () => location.reload();
        throw e;
      }
    });
  else render();
})();
