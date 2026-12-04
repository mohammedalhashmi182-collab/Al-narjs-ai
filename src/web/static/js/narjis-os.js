/* Al-Narjis OS owner page. Everything is rendered with textContent (no HTML from data). */
(function () {
  "use strict";
  if (!document.getElementById("nos")) return;
  var $ = function (id) { return document.getElementById(id); };
  var polling = null;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function link(href, text) {
    var a = el("a", "", text);
    a.href = href; a.target = "_blank"; a.rel = "noopener";
    return a;
  }
  function when(iso) {
    if (!iso) return "";
    try { return new Date(iso).toLocaleString("ar-SA", { timeZone: "Asia/Riyadh", dateStyle: "medium", timeStyle: "short" }); }
    catch (e) { return iso; }
  }
  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    opts.credentials = "same-origin";
    return fetch(path, opts).then(function (r) {
      if (r.status === 401) { location.href = "/login"; throw new Error("auth"); }
      return r.json().then(function (d) { if (!r.ok) throw new Error((d && d.detail) || "خطأ"); return d; });
    });
  }
  var TAG = { ready: "ok", awaiting_owner: "warn", needs_review: "warn", running: "mut", failed: "bad", rejected: "bad" };

  function renderRuns(runs) {
    var body = $("nosRuns");
    body.textContent = "";
    if (!runs.length) {
      var tr = el("tr"); var td = el("td", "nos-empty", "ما فيه مهام بعد. أعطِ الفريق رابط عميل.");
      td.colSpan = 6; tr.appendChild(td); body.appendChild(tr); return;
    }
    runs.forEach(function (r) {
      var tr = el("tr");
      var c = el("td"); c.appendChild(el("div", "", r.client || r.url || "—"));
      if (r.error) c.appendChild(el("small", "nos-mut", r.error));
      tr.appendChild(c);
      var s = el("td"); s.appendChild(el("span", "nos-tag " + (TAG[r.status] || "mut"), r.status_ar)); tr.appendChild(s);
      tr.appendChild(el("td", "", r.step || "—"));
      tr.appendChild(el("td", "", r.quality == null ? "—" : r.quality + "/100"));
      tr.appendChild(el("td", "", r.plan || "—"));
      var l = el("td");
      if (r.proposal_path) {
        var tok = r.proposal_path.split("/").pop();
        l.appendChild(link("/api/owner/os/proposal/" + encodeURIComponent(tok), "معاينة العرض"));
        if (r.shareable) { l.appendChild(document.createTextNode(" · ")); l.appendChild(link(r.proposal_path, "رابط العميل")); }
      }
      if (r.demo_path) { l.appendChild(document.createTextNode(" · ")); l.appendChild(link(r.demo_path, "البوت")); }
      var more = el("button", "nos-mini", "التفاصيل"); more.type = "button";
      more.addEventListener("click", function () { showRun(r.id); });
      l.appendChild(document.createTextNode(" ")); l.appendChild(more);
      tr.appendChild(l);
      body.appendChild(tr);
    });
    var running = runs.some(function (r) { return r.status === "running"; });
    if (running && !polling) polling = setInterval(load, 5000);
    if (!running && polling) { clearInterval(polling); polling = null; }
  }

  function showRun(id) {
    api("/api/owner/os/runs/" + encodeURIComponent(id)).then(function (d) {
      var box = $("nosRunDetail"); box.hidden = false; box.textContent = "";
      box.appendChild(el("h3", "nos-h2", "تفاصيل المهمة: " + (d.client || "")));
      (d.steps || []).forEach(function (s) {
        box.appendChild(el("div", "nos-ev", s.step + " — " + s.status + " · " + s.latency_ms + "ms" +
          (s.model ? " · " + s.model : "") + (s.retries ? " · إعادة " + s.retries : "") + (s.error ? " · " + s.error : "")));
      });
      (d.quality_rounds || []).forEach(function (q) {
        box.appendChild(el("div", "nos-ev", "جولة نقد " + q.round + ": " + q.score + "/100 " + (q.passed ? "✓" : "↺") +
          (q.issues && q.issues.length ? " — " + q.issues.join("، ") : "")));
      });
      var p = d.profile || {};
      (p.observations || []).forEach(function (o) { box.appendChild(el("div", "nos-ev", "ملاحظة: " + o.title + " (" + o.evidence + ")")); });
    }).catch(function () {});
  }

  function renderApprovals(list) {
    var box = $("nosApprovals"); box.textContent = "";
    $("nosApprCount").textContent = list.length ? "(" + list.length + ")" : "";
    if (!list.length) { box.appendChild(el("p", "nos-mut", "ما فيه شي ينتظرك. 👌")); return; }
    list.forEach(function (a) {
      var it = el("div", "nos-item");
      it.appendChild(el("b", "", a.kind_ar || a.kind));
      it.appendChild(el("div", "", a.title));
      if (a.amount_halalas) it.appendChild(el("small", "nos-mut", "الاشتراك الشهري: " + (a.amount_halalas / 100).toLocaleString("ar-SA") + " ر.س"));
      var row = el("div", "nos-row");
      var ok = el("button", "nos-mini ok", "اعتماد"); ok.type = "button";
      var no = el("button", "nos-mini bad", "رفض"); no.type = "button";
      ok.addEventListener("click", function () { decide(a.id, true, ok, no); });
      no.addEventListener("click", function () { decide(a.id, false, ok, no); });
      row.appendChild(ok); row.appendChild(no); it.appendChild(row);
      box.appendChild(it);
    });
  }
  function decide(id, approve, b1, b2) {
    b1.disabled = b2.disabled = true;
    api("/api/owner/os/approvals/" + encodeURIComponent(id), { method: "POST", body: JSON.stringify({ approve: approve }) })
      .then(load).catch(function () { b1.disabled = b2.disabled = false; });
  }

  function renderLeads(leads) {
    var body = $("nosLeads"); body.textContent = "";
    if (!leads.length) {
      var tr = el("tr"); var td = el("td", "nos-empty", "ما فيه فرص بعد. اضغط «اصطد الآن».");
      td.colSpan = 5; tr.appendChild(td); body.appendChild(tr); return;
    }
    leads.forEach(function (l) {
      var tr = el("tr");
      var t = el("td"); t.appendChild(link(l.url || "#", l.title)); t.appendChild(el("small", "nos-mut", " " + (l.snippet || "").slice(0, 140)));
      tr.appendChild(t);
      tr.appendChild(el("td", "", l.source));
      tr.appendChild(el("td", "", l.score == null ? "—" : l.score + "/100"));
      var st = el("td"); st.appendChild(el("span", "nos-tag " + (l.state === "qualified" ? "ok" : "mut"), l.state === "qualified" ? "مؤهلة" : "جديدة"));
      tr.appendChild(st);
      tr.appendChild(el("td", "nos-mut", when(l.created_at)));
      body.appendChild(tr);
    });
  }

  function renderDemos(demos) {
    var box = $("nosDemos"); box.textContent = "";
    if (!demos.length) { box.appendChild(el("p", "nos-mut", "يُبنى بوت تلقائياً مع كل مهمة عميل.")); return; }
    demos.forEach(function (d) {
      var it = el("div", "nos-item");
      it.appendChild(link("/demo/bot/" + encodeURIComponent(d.slug), d.company));
      it.appendChild(el("small", "nos-mut", " · " + d.pages + " صفحة · " + when(d.created_at)));
      box.appendChild(it);
    });
  }

  var ROLE_AR = { ceo: "المدير", hunter: "الصيّاد", analyst: "المحلل", bot_engineer: "مهندس البوتات", designer: "مصمم العروض", critic: "الناقد", owner: "أنت" };
  function renderAudit(rows) {
    var box = $("nosAudit"); box.textContent = "";
    if (!rows.length) { box.appendChild(el("p", "nos-mut", "السجل فاضي للحين.")); return; }
    rows.forEach(function (r) {
      var e = el("div", "nos-ev");
      e.appendChild(el("b", "", (ROLE_AR[r.role] || r.role) + ": "));
      e.appendChild(document.createTextNode(r.decision));
      e.appendChild(el("small", "", (r.reason ? r.reason + " · " : "") + when(r.created_at)));
      box.appendChild(e);
    });
  }

  function load() {
    return api("/api/owner/os/overview").then(function (d) {
      renderRuns(d.runs || []); renderApprovals(d.approvals || []); renderLeads(d.leads || []);
      renderDemos(d.demos || []); renderAudit(d.audit || []);
      var c = d.config || {};
      $("nosModel").textContent = c.model_ready ? "النماذج متصلة: الفريق يستخدم النماذج بالترتيب مع بديل تلقائي وإعادة محاولة." :
        "لا يوجد نموذج متصل: الفريق يشتغل بالقواعد الثابتة (بدون صياغة بالنموذج).";
      $("nosHuntSources").textContent = "المصادر المفعّلة (مجانية وعامة): " + ((c.hunter_sources || []).join("، ") || "لا شيء");
      var running = (d.runs || []).filter(function (r) { return r.status === "running"; })[0];
      Array.prototype.forEach.call(document.querySelectorAll(".nos-role"), function (li) {
        li.classList.toggle("is-active", !!running && li.getAttribute("data-role") === "ceo");
      });
    }).catch(function () {});
  }

  $("nosRefresh").addEventListener("click", load);
  $("nosRun").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var f = ev.target, msg = $("nosRunMsg"), btn = $("nosRunBtn");
    var num = function (n) { var v = f.elements[n].value; return v === "" ? null : Number(v); };
    var roi = { monthly_inquiries: num("monthly_inquiries"), minutes_per_inquiry: num("minutes_per_inquiry"),
      automatable_percent: num("automatable_percent"), hourly_cost: num("hourly_cost"), currency: f.elements.currency.value || null };
    var body = { url: f.elements.url.value.trim(), company_name: f.elements.company_name.value.trim(),
      need: f.elements.need.value.trim(), discount_percent: num("discount_percent") || 0, roi: roi };
    btn.disabled = true; msg.textContent = "الفريق بدأ… التحليل والبوت والعرض ياخذون دقيقة تقريباً.";
    api("/api/owner/os/run", { method: "POST", body: JSON.stringify(body) }).then(function () {
      f.reset(); load();
    }).catch(function (e) { msg.textContent = "ما قدرنا نبدأ: " + e.message; }).then(function () { btn.disabled = false; });
  });
  $("nosHunt").addEventListener("click", function () {
    var b = $("nosHunt"), msg = $("nosHuntMsg");
    b.disabled = true; msg.textContent = "الصيّاد يبحث في المصادر العامة…";
    api("/api/owner/os/hunt", { method: "POST" }).then(function (r) {
      msg.textContent = "خلص: " + r.new + " فرصة جديدة، منها " + (r.qualified || []).length + " مؤهلة. (مكرر: " + r.skipped_duplicates + ")";
      load();
    }).catch(function (e) { msg.textContent = "تعذّر الصيد الآن: " + e.message; }).then(function () { b.disabled = false; });
  });
  load();
})();
