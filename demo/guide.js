// The handbook works offline. A local FastAPI instance can instead run E5 for free-form queries.
const handbook = source("rules");
function searchRules(question) {
  const tokens = [
    ...new Set(
      question
        .toLowerCase()
        .replaceAll("ё", "е")
        .match(/[a-zа-я0-9-]+/g) || [],
    ),
  ].filter((x) => x !== "местами");
  const out = { mode: "keywords", answer: handbook.empty, source: null };
  if (
    handbook.unrelated.some((t) => tokens.some((word) => word.startsWith(t))) ||
    handbook.phrases.some((p) => tokens.join(" ").includes(p))
  )
    return out;
  const scores = handbook.docs.map(
    (row) =>
      tokens.filter((word) =>
        row.keywords.some((prefix) => word.startsWith(prefix)),
      ).length,
  );
  const max = Math.max(...scores);
  if (!max || scores.filter((s) => s === max).length !== 1) return out;
  const { section, title, text, detail } = handbook.docs[scores.indexOf(max)];
  return { mode: "keywords", answer: text, source: { section, title, detail } };
}

function openGuide() {
  const r = get();
  const focusIdx =
    r.state === "error"
      ? 3
      : r.conflicts.includes("weight_kg")
        ? 0
        : r.conflicts.includes("route")
          ? 2
          : r.conflicts.length
            ? 1
            : 5;
  const list = [...new Set([focusIdx, 3, 4, 6, 0])].slice(0, 4);
  const answers = list
    .map(
      (i) =>
        '<button type="button" class="topic" data-topic="' +
        i +
        '">' +
        esc(handbook.docs[i].title) +
        "</button>",
    )
    .join("");
  sheet(
    "Регламент сверки",
    '<p class="note">Задайте вопрос или выберите раздел.</p><form id="lookup"><input id="query" type="search" aria-label="Вопрос по регламенту" placeholder="Например, разный вес" maxlength="240" minlength="2" required autocomplete="off"><button type="submit" class="primary" aria-label="Найти ответ">' +
      ico("search") +
      '</button></form><div id="topics">' +
      answers +
      '</div><div id="answer" aria-live="polite"></div>',
  );
  const input = $("query"),
    target = $("answer");
  let last = 0;
  async function ask(question) {
    const number = ++last;
    target.setAttribute("aria-busy", "true");
    target.innerHTML = '<p class="note">Ищем в регламенте…</p>';
    try {
      let data;
      if (published) {
        try {
          data = await request("help", { question });
        } catch {
          data = searchRules(question);
        }
      } else {
        data = api ? await request("help", { question }) : searchRules(question);
      }
      if (number !== last || !target.isConnected) return;
      const mode = {
        pgvector: "Поиск по смыслу · E5 и pgvector",
        e5: "Поиск по смыслу · E5",
        keywords: "Поиск по ключевым словам",
      }[data.mode];
      const ref = data.source;
      const citation = ref
        ? "<details><summary>§ " +
          esc(ref.section) +
          " · " +
          esc(ref.title) +
          "</summary><p>" +
          esc(ref.detail) +
          "</p></details>"
        : "";
      target.innerHTML =
        '<div class="excerpt"><p>' +
        esc(data.answer) +
        "</p>" +
        citation +
        "</div><small>" +
        esc(mode) +
        " · 7 разделов</small>";
    } catch (error) {
      if (number === last)
        target.innerHTML =
          '<p class="note">Регламент недоступен. Проверьте подключение к локальному серверу и повторите.</p>';
    } finally {
      if (number === last) target.removeAttribute("aria-busy");
    }
  }
  $("lookup").onsubmit = (e) => {
    e.preventDefault();
    const q = input.value.trim();
    if (q.length >= 2) {
      input.blur();
      ask(q);
    } else input.focus();
  };
  input.oninput = () => {
    last++;
    target.removeAttribute("aria-busy");
    target.replaceChildren();
    for (const b of $("topics").children) b.removeAttribute("aria-pressed");
  };
  $("topics").onclick = (e) => {
    const b = e.target.closest("[data-topic]");
    if (!b) return;
    for (const t of $("topics").children)
      t.setAttribute("aria-pressed", String(t === b));
    input.value = handbook.docs[Number(b.dataset.topic)].question;
    input.scrollLeft = 0;
    ask(input.value);
  };
}
