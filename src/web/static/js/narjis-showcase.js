/* Client demo (bot_showcase.html): Al-Qareen's approved engine. The page's data block only feeds it
   text, never code, and everything is written with textContent. Suggested questions use the checked
   replies; any other question is answered by this demo's bot from the client's public pages. */
(() => {
  "use strict";
  const source = document.getElementById("nd-data");
  if (!source) return;
  const data = JSON.parse(source.textContent);
  const t = data.t;
  const $ = (id) => document.getElementById(id);
  document.body.classList.add("js");

  // The client's logo shows only once it really loaded; until then (or if it fails) their initial stays.
  const reveal = (selector, mark) => document.querySelectorAll(selector).forEach((img) => {
    const ready = () => { if (img.naturalWidth > 0) { img.hidden = false; mark(img); } };
    if (img.complete) ready(); else img.addEventListener("load", ready, { once: true });
  });
  reveal("img.dm-logo", (img) => img.parentElement.classList.add("has-logo"));
  reveal("img.dm-photo", () => { const hero = $("hero"); if (hero) hero.classList.add("has-photo"); });

  const tabs = Array.from(document.querySelectorAll(".nd-tab"));
  const panels = Array.from(document.querySelectorAll(".nd-panel"));
  function show(key) {
    tabs.forEach((tab) => tab.setAttribute("aria-selected", String(tab.dataset.tab === key)));
    panels.forEach((panel) => { panel.hidden = panel.id !== "p-" + key; });
  }
  tabs.forEach((tab) => tab.addEventListener("click", () => show(tab.dataset.tab)));
  const tablist = document.querySelector(".nd-tabs");
  if (tablist) tablist.hidden = false;
  show("live");

  const log = $("logC");
  const inbox = $("inbox");
  const table = $("lg");
  const open = $("un");
  const stats = { asked: 0, answered: 0, team: 0, seconds: 0 };
  const stop = new Set(t.stop);
  const fold = (text) => text.normalize("NFKD").replace(/\p{M}/gu, "").replace(/ـ/g, "")
    .replace(/[أإآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي").toLowerCase();
  const words = (text) => fold(text).split(/[^\p{L}\p{N}]+/u).filter((word) => word.length > 2 && !stop.has(word));
  const clock = () => new Date().toLocaleTimeString(t.locale, { hour: "2-digit", minute: "2-digit" });

  function node(tag, cls, text) {
    const element = document.createElement(tag);
    if (cls) element.className = cls;
    if (text !== undefined) element.textContent = text;
    return element;
  }
  function bubble(side, text) {
    const message = node("div", "nd-msg " + side, text);
    message.append(node("span", "meta", clock()));
    log.append(message);
    log.scrollTop = log.scrollHeight;
  }
  function match(question) {
    const asked = new Set(words(question));
    let best = null;
    let top = 0;
    for (const item of data.faq) {
      let score = words(item.q + " " + item.topic).filter((word) => asked.has(word)).length;
      if (fold(item.q).trim() === fold(question).trim()) score += 10;
      if (score > top) { top = score; best = item; }
    }
    return top > 0 ? best : null;
  }
  function count(id, value) { const element = $(id); if (element) element.textContent = value; }
  function empty(list, text) {
    if (list && !list.querySelector("li:not(.dm-empty)")) {
      list.textContent = "";
      list.append(node("li", "nd-sub dm-empty", text));
    }
  }
  function record(question, item, seconds) {
    const team = !item || item.handoff;
    stats.asked += 1;
    if (team) stats.team += 1; else stats.answered += 1;
    stats.seconds += seconds;
    const average = (stats.seconds / stats.asked).toFixed(1);
    count("kQ", stats.asked); count("kA", stats.answered); count("kU", stats.team); count("kT", average);
    count("mQ", stats.asked); count("mA", stats.answered); count("mU", stats.team);

    const row = node("tr");
    row.append(node("td", "", clock()), node("td", "", question), node("td", "", item ? item.topic : t.unknown));
    const result = node("td");
    result.append(node("span", "nd-pill " + (team ? "warn" : "ok"), team ? t.resTeam : t.resOk));
    row.append(result);
    const placeholder = table.querySelector(".dm-empty-row");
    if (placeholder) placeholder.remove();
    table.prepend(row);

    if (!team) return;
    const quiet = inbox.querySelector(".dm-empty");
    if (quiet) quiet.remove();
    const card = node("li", "nd-ev");
    const top = node("div", "dm-ev-top");
    top.append(node("span", "dm-mark"), node("b", "", t.newRequest + " · " + (item ? item.topic : t.unknown)));
    const foot = node("div", "dm-ev-foot");
    foot.append(node("span", "nd-pill warn", t.waiting), node("span", "", t.fromWa), node("time", "", clock()));
    card.append(top, node("p", "dm-ev-q", question), foot);
    inbox.prepend(card);
    if (!item && open) {
      const quietOpen = open.querySelector(".dm-empty");
      if (quietOpen) quietOpen.remove();
      open.prepend(node("li", "nd-ev", question));
    }
  }

  let busy = false;
  function ask(text) {
    const question = String(text || "").trim().slice(0, 200);
    if (!question || busy) return;
    busy = true;
    bubble("out", question);
    const typing = node("div", "nd-msg in");
    const dots = node("span", "nd-typing");
    dots.setAttribute("aria-label", t.typing);
    dots.append(node("i"), node("i"), node("i"));
    typing.append(dots);
    log.append(typing);
    log.scrollTop = log.scrollHeight;
    const started = performance.now();
    const finish = (reply, item) => {
      typing.remove();
      bubble("in", reply);
      record(question, item, (performance.now() - started) / 1000);
      busy = false;
    };
    const item = match(question);
    if (item || !data.live) {
      setTimeout(() => finish(item ? item.a : t.fallback, item), 700 + Math.random() * 500);
      return;
    }
    // Not one of the checked questions: ask the demo bot, which answers only from the client's pages.
    fetch(data.live, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: question }),
    }).then((response) => (response.ok ? response.json() : null))
      .then((answer) => {
        const found = answer && typeof answer.reply === "string" && answer.reply.trim()
          && (answer.kind === "llm" || answer.kind === "extractive");
        if (found) finish(answer.reply.trim(), { topic: t.fromSite, handoff: false });
        else finish(t.fallback, null);
      })
      .catch(() => finish(t.fallback, null));
  }

  document.querySelectorAll("[data-static]").forEach((element) => element.remove());
  empty(inbox, t.inboxEmpty);
  empty(open, t.none);
  document.querySelectorAll("#chipsC .nd-chip").forEach((chip) => chip.addEventListener("click", () => ask(chip.textContent)));
  $("formC").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("inC");
    ask(input.value);
    input.value = "";
  });
  // "Your numbers": plain arithmetic on the visitor's own inputs.
  const calc = $("calc");
  const daily = $("cDaily");
  const late = $("cLate");
  if (calc && daily && late) {
    const format = (value) => Math.round(value).toLocaleString(t.locale);
    const update = () => {
      const perDay = Number(daily.value);
      const share = Number(late.value);
      const month = perDay * 30;
      count("cDailyV", format(perDay));
      count("cLateV", format(share) + "%");
      count("cMonth", format(month));
      count("cWait", format(month * share / 100));
    };
    daily.addEventListener("input", update);
    late.addEventListener("input", update);
    update();
    calc.hidden = false;
  }

  const first = document.querySelector("#chipsC .nd-chip");
  if (first) setTimeout(() => { if (!stats.asked && !busy) ask(first.textContent); }, 1100);
})();
