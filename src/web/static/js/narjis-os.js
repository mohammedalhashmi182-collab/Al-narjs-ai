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

  // Review the artifacts of this exact lead/run, never the external opportunity URL.
  function appendLeadReview(parent, lead) {
    var wrap = el("div", "nos-item");
    var btn = el("button", "nos-mini", "معاينة الديمو ومراجعة العرض");
    btn.type = "button";
    var detail = el("div", "nos-mut");
    detail.hidden = true;
    function demoLink(path) {
      return typeof path === "string" && /^\/demo\/bot\/[a-z0-9-]{3,48}$/.test(path);
    }
    function render(d) {
      detail.textContent = "";
      var paths = [];
      if (demoLink(lead.demo_path)) paths.push(lead.demo_path);
      if (demoLink(d.demo_path) && paths.indexOf(d.demo_path) === -1) paths.push(d.demo_path);
      paths.forEach(function (p) {
        detail.appendChild(el("div", "", p === lead.demo_path ? "الديمو المرتبط ببطاقة العميل:" : "ديمو تنفيذ الفريق:"));
        detail.appendChild(link(p, "فتح الديمو الفعلي"));
      });
      if (!paths.length) detail.appendChild(el("div", "nos-mut", "لا يوجد ديمو خاص مرتبط بهذه البطاقة أو المهمة."));
      var token = typeof d.proposal_path === "string" && /^\/proposal\/[A-Za-z0-9_-]{1,40}$/.test(d.proposal_path)
        ? d.proposal_path.split("/").pop() : null;
      if (token) {
        detail.appendChild(el("div", "", "العرض المرتبط بالمهمة:"));
        detail.appendChild(link("/api/owner/os/proposal/" + encodeURIComponent(token), "معاينة العرض للمالك"));
        detail.appendChild(el("div", "nos-mut", d.shareable ? "العرض قابل للمشاركة" : "العرض غير معتمد للمشاركة"));
      } else {
        detail.appendChild(el("div", "nos-mut", "لا يوجد عرض مرتبط متاح للمعاينة."));
      }
      if (d.status_ar) detail.appendChild(el("div", "", "حالة التنفيذ: " + d.status_ar));
      if (d.quality != null) detail.appendChild(el("div", "", "درجة مراجعة العرض: " + d.quality + "/100"));
      (d.quality_rounds || []).forEach(function (q) {
        detail.appendChild(el("div", "nos-ev", "جولة التدقيق " + q.round + ": " + q.score + "/100 — " +
          (q.passed ? "اجتاز" : "يحتاج إصلاحاً") + ((q.issues || []).length ? " · " + q.issues.join("، ") : "")));
      });
      detail.appendChild(el("div", "nos-mut", "وجود الرابط أو درجة المراجعة لا يثبت أن الديمو يعمل؛ افتحه واختبر الردود."));
    }
    btn.addEventListener("click", function () {
      detail.hidden = false;
      btn.disabled = true;
      if (!lead.run_id) { render({}); btn.disabled = false; return; }
      detail.textContent = "جاري قراءة مخرجات المهمة المرتبطة...";
      api("/api/owner/os/runs/" + encodeURIComponent(lead.run_id)).then(function (d) {
        if (String(d.id) !== String(lead.run_id)) throw new Error("عدم تطابق المهمة");
        render(d);
      }).catch(function () {
        render({});
        detail.appendChild(el("div", "nos-mut", "تعذّر قراءة سجل المهمة؛ أعد المحاولة."));
      }).then(function () { btn.disabled = false; });
    });
    wrap.appendChild(btn); wrap.appendChild(detail); parent.appendChild(wrap);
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
    }).catch(function (e) { var box = $("nosRunDetail"); box.hidden = false; box.textContent = "تعذّر فتح التفاصيل: " + e.message; });
  }

  function renderApprovals(list) {
    var box = $("nosApprovals"); box.textContent = "";
    $("nosApprCount").textContent = list.length ? "(" + list.length + ")" : "";
    if (!list.length) { box.appendChild(el("p", "nos-mut", "ما فيه شي ينتظرك. 👌")); return; }
    list.forEach(function (a) {
      var it = el("div", "nos-item");
      it.appendChild(el("b", "", a.kind_ar || a.kind));
      it.appendChild(el("div", "", a.title));
      if (a.run_id) appendLeadReview(it, a);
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
      .then(function () {
        $("nosApprMsg").textContent = approve ? "تم الاعتماد ✓ والفريق يكمل." : "تم الرفض، والفريق ما راح يكمل هذا البند.";
        load();
      }).catch(function (e) { b1.disabled = b2.disabled = false; $("nosApprMsg").textContent = "ما قدرنا نسجل قرارك: " + e.message; });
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

  var HOLD_AR = { "needs_price:store": "بانتظار سعرك لخدمة بناء المتاجر", "needs_price:content": "بانتظار سعرك لخدمة المحتوى والترجمة",
    "needs_price:ads": "بانتظار سعرك لخدمة الإعلانات والفيديو", needs_token: "بانتظار توكن Freelancer", bid_limit: "رصيد عروض Freelancer خلص", token_invalid: "توكن Freelancer غير صالح",
    no_contact_found: "ما لقينا قناة تواصل عامة", bid_rejected: "رفضت Freelancer العرض", project_check_failed: "تعذّر فحص المشروع",
    no_channel: "ما فيه قناة بريد مفعّلة", cap: "وصلنا الحد اليومي", disabled: "الإرسال التلقائي موقوف",
    send_failed: "فشل الإرسال، نعيد المحاولة" };
  var RESULT_AR = { ready: "عرض + بوت جاهزين", no_site: "بدون موقع (رد عام)", failed: "تعذّر تحليل الموقع",
    awaiting_owner: "بانتظار اعتمادك المالي", needs_review: "يحتاج مراجعة جودة" };
  function fmtTime(iso) {
    if (!iso) return "—";
    try { return new Date(iso).toLocaleString("ar-SA", { timeZone: "Asia/Riyadh", hour: "2-digit", minute: "2-digit", day: "numeric", month: "short" }); }
    catch (e) { return iso; }
  }
  function copyText(text, btn) {
    var done = function () { var o = btn.textContent; btn.textContent = "تم النسخ ✓"; setTimeout(function () { btn.textContent = o; }, 1500); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, function () {});
  }
  function renderSales(sl) {
    if (!sl || !$("nosSalesCounts")) return;
    var f = new Intl.NumberFormat("ar-SA-u-nu-latn", {maximumFractionDigits: 1});
    var ot = sl.offer_table || {};
    $("nosSalesOffer").textContent = (ot.name_ar || "") + ": السعر الظاهر «قبل» ضعف سعرنا الحقيقي، والخصم " + (ot.off_percent || 50) + "%، وبعد الخصم يطلع سعرنا الحقيقي. وتجربة مجانية " + (ot.trial_hours || 24) + " ساعة.";
    var box = $("nosSalesCounts"); box.textContent = "";
    [["sent_today", "أُرسل اليوم"], ["sent_total", "أُرسل بالمجموع"], ["replies", "ردود"], ["meetings", "مواعيد"], ["signed_deals", "عقود موقعة"]].forEach(function (k) {
      var d = el("div", "nos-count"); d.appendChild(el("b", "", String(sl[k[0]] || 0))); d.appendChild(el("span", "", k[1])); box.appendChild(d);
    });
    var sd = el("div", "nos-count"); sd.appendChild(el("b", "", f.format(sl.signed_sar || 0) + " / " + f.format(sl.target_sar || 0))); sd.appendChild(el("span", "", "ر.س موقعة نحو الهدف")); box.appendChild(sd);
    var b2 = sl.b2b || {};
    $("nosSalesNote").textContent = "أرقام حقيقية من السجل فقط (صفر إذا ما فيه). شركات في المتابعة: " + (b2.companies || 0) + " · نشطة: " + (b2.active || 0)
      + " · أوقفت الرسائل: " + (b2.unsubscribed || 0) + "."
      + (b2.followups_waiting_reply_check ? " تعذّر فحص الردود في Gmail. عدد المتابعات المعلّقة "
        + b2.followups_waiting_reply_check + ". راجع صلاحية قراءة البريد قبل استئناف المتابعة." : "");
    var vb = $("nosSalesVariants"); vb.textContent = "";
    (sl.by_variant || []).forEach(function (v) {
      var tr = el("tr"); [v.label_ar, String(v.companies), String(v.replies), v.reply_rate_pct === null ? "—" : f.format(v.reply_rate_pct) + "%"].forEach(function (t) { tr.appendChild(el("td", "", t)); }); vb.appendChild(tr);
    });
    var pb = $("nosSalesPlans"); pb.textContent = "";
    (ot.plans || []).forEach(function (p) {
      var tr = el("tr");
      [p.name_ar + " (" + p.name_en + ")", f.format(p.before_monthly_sar) + " ر.س", f.format(p.sale_monthly_sar) + " ر.س",
       p.setup_fee_sar ? f.format(p.setup_fee_sar) + " ر.س" : "بدون", f.format(p.annual_total_sar) + " ر.س"].forEach(function (t) { tr.appendChild(el("td", "", t)); }); pb.appendChild(tr);
    });
  }
  function renderToday(t) {
    t = t || {};
    var c = t.counts || {}, o = t.outreach || {};
    if (t.revenue) {
      var sar = new Intl.NumberFormat("ar-SA-u-nu-latn", {maximumFractionDigits: 2});
      var r = t.revenue;
      $("nosRevenue").textContent = "الهدف " + sar.format(r.target_halalas / 100) + " ر.س · صافي المبيعات الموثقة "
        + sar.format(r.net_halalas / 100) + " ر.س · المتبقي " + sar.format(r.remaining_halalas / 100) + " ر.س";
      var meter = $("nosMeter"), bar = $("nosMeterBar");
      if (meter && bar && r.target_halalas > 0) {
        meter.hidden = false;
        var pct = Math.max(0, Math.min(100, (r.net_halalas / r.target_halalas) * 100));
        bar.style.width = pct.toFixed(1) + "%";
      }
    }
    renderTarget(t.target_plan);
    var last = t.last_cycle;
    $("nosCycle").textContent = "الجدولة: " + ((t.schedule || {}).every || "كل ساعة") + " (بتوقيت الرياض). آخر دورة: " +
      (last ? fmtTime(last.at) + " — فرص جديدة " + (last.new || 0) + "، مهام " + (last.runs || 0) + "، أُرسل " + (last.sent || 0) : "ما اشتغلت للحين") +
      ". الدورة الجاية: " + fmtTime(t.next_run) + ". دورات اليوم: " + (t.cycles_today || 0) + ".";
    $("nosSendStatus").textContent = o.will_send
      ? "الإرسال: شغّال بالبريد ونماذج التواصل العامة وعروض Freelancer، رسالة واحدة لكل جهة ومعها بوت تجريبي خاص فيها، وبدون حد يومي. واتساب لمن لم يطلبه ما يُستخدم أبداً."
      : "الإرسال: " + (o.enabled === false ? "موقوف بإعداد NARJIS_AUTOSEND" : "ما فيه قناة بريد مفعّلة") +
        " — الرسائل تنتظر في «جاهز للإرسال».";
    var box = $("nosCounts"); box.textContent = "";
    var tl = o.tools || {};
    $("nosSendStatus").textContent += " الأدوات: البريد " + (tl.email ? "متصل" : "غير متصل (ينقصه SMTP على Render)") + " · تنبيهات قوقل " + (tl.rss_feeds || 0)
      + " · نشر عضوي: " + ((tl.social_channels || []).join("، ") || "لا قناة متصلة") + ".";
    [["leads", "طلبات جديدة"], ["demos", "بوتات"], ["proposals", "عروض"], ["sent", "أُرسل"], ["bids_placed", "عروض Freelancer"], ["bids_waiting", "بالطابور"], ["ready_to_send", "جاهز للإرسال"]].forEach(function (k) {
      var d = el("div", "nos-count"); d.appendChild(el("b", "", String(c[k[0]] || 0))); d.appendChild(el("span", "", k[1])); box.appendChild(d);
    });
    var ready = t.ready_to_send || [];
    $("nosReadyCount").textContent = ready.length ? "(" + ready.length + ")" : "";
    var rb = $("nosReady"); rb.textContent = "";
    if (!ready.length) rb.appendChild(el("p", "nos-mut", "ما فيه رسائل معلّقة."));
    ready.forEach(function (r) {
      var it = el("div", "nos-item");
      it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + (HOLD_AR[r.hold] || "جاهزة") + " · جودة " + (r.quality || "—") + "/100"));
      it.appendChild(el("div", "nos-mut", r.channel === "form"
        ? "عبر نموذج التواصل العام في موقعه" + (r.contact_url ? " (" + r.contact_url + ")" : "")
        : "إلى: " + (r.email || "") + (r.contact_source === "site" ? " (بريد منشور في موقعه)" : "")));
      it.appendChild(el("div", "", "العنوان: " + (r.subject || "")));
      if (r.budget) {
        var bounds = [r.budget.minimum, r.budget.maximum].map(function (n) { return n == null ? "…" : String(n); });
        it.appendChild(el("p", "nos-mut", "ميزانية العميل المنشورة · " + bounds.join(" – ") + " " + r.budget.currency
          + (r.budget.type === "hourly" ? " / ساعة" : " للمشروع")));
      }
      it.appendChild(el("div", "nos-msg", r.body || ""));
      appendLeadReview(it, r);
      var row = el("div", "nos-row");
      var cp = el("button", "nos-mini", "نسخ الرسالة"); cp.type = "button";
      cp.addEventListener("click", function () { copyText((r.subject || "") + "\n\n" + (r.body || ""), cp); });
      var ok = el("button", "nos-mini ok", r.channel === "freelancer" ? "قدّمت العرض" : "أرسلتها"); ok.type = "button";
      var no = el("button", "nos-mini bad", "أسقطها"); no.type = "button";
      ok.addEventListener("click", function () { mark(r.opp, "sent", ok, no); });
      no.addEventListener("click", function () { mark(r.opp, "skip", ok, no); });
      row.appendChild(cp); row.appendChild(ok); row.appendChild(no); it.appendChild(row); rb.appendChild(it);
    });
    renderHuntToday(t.hunt_today);
    renderFreelancer(t.freelancer || {});
    var sb = $("nosSent"); sb.textContent = "";
    if (!(t.sent || []).length) sb.appendChild(el("p", "nos-mut", "ما أُرسل شي اليوم."));
    (t.sent || []).forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · إلى " + r.to + " · " + fmtTime(r.sent_at))); sb.appendChild(it);
    });
    var lb = $("nosTodayLeads"); lb.textContent = "";
    if (!(t.leads || []).length) lb.appendChild(el("p", "nos-mut", "ما فيه طلبات مؤهلة جديدة اليوم للحين."));
    (t.leads || []).forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + (r.score == null ? "" : r.score + "/100 · ") + (r.has_site ? "له موقع" : "بدون موقع") +
        (r.has_email ? " · بريد منشور" : " · بدون بريد") + " · " + (RESULT_AR[r.result] || (r.state === "new" ? "بانتظار الدورة" : r.state || ""))));
      appendLeadReview(it, r); lb.appendChild(it);
    });
    var wb = $("nosTodayWork"); wb.textContent = "";
    var work = (t.proposals || []).length + (t.demos || []).length;
    if (!work) wb.appendChild(el("p", "nos-mut", "ما انبنى شي اليوم للحين."));
    (t.proposals || []).forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link("/api/owner/os/proposal/" + encodeURIComponent(r.proposal_path.split("/").pop()), "عرض: " + (r.client || r.url || "")));
      it.appendChild(el("small", "nos-mut", " · " + r.status_ar + " · جودة " + (r.quality == null ? "—" : r.quality))); wb.appendChild(it);
    });
    (t.demos || []).forEach(function (d) {
      var it = el("div", "nos-item"); it.appendChild(link("/demo/bot/" + encodeURIComponent(d.slug), "بوت: " + d.company));
      it.appendChild(el("small", "nos-mut", " · " + d.pages + " صفحة")); wb.appendChild(it);
    });
  }
  function bidLine(r) {
    var b = r.bid || {};
    return (b.amount != null ? b.amount.toLocaleString("en-US") + " " + (b.currency || "") + " · " : "") + (b.period ? b.period + " يوماً · " : "")
      + (b.fit != null ? "ملاءمة " + b.fit + "/100" : "");
  }
  function renderHuntToday(h) {
    h = h || {};
    var body = $("nosSourceCounts");
    if (!body) return;
    body.textContent = "";
    var names = Object.keys(h.sources || {}).sort();
    var bids = h.bids || {};
    if (!names.length) {
      var empty = document.createElement("tr");
      var cell = el("td", "nos-empty", "لا دورات اليوم.");
      cell.colSpan = 7;
      empty.appendChild(cell);
      body.appendChild(empty);
    } else {
      names.forEach(function (name) {
        var s = h.sources[name] || {};
        var bidRow = name === "freelancer";
        var tr = document.createElement("tr");
        [name, s.found || 0, s.qualified || 0,
          bidRow ? (bids.placed || 0) : "—",
          bidRow ? (bids.queued || 0) : "—",
          bidRow ? (bids.skipped || 0) : "—",
          s.reason || "—"].forEach(function (value) {
          tr.appendChild(el("td", "", String(value)));
        });
        body.appendChild(tr);
      });
    }
    var line = $("nosBidSummary");
    if (line) line.textContent = "عروض Freelancer من ملخص الدورات: قُدّم " + (bids.placed || 0)
      + " · في الطابور " + (bids.queued || 0) + " · تُخطّي " + (bids.skipped || 0) + ".";
  }
  function renderFreelancer(f) {
    var lines = (f.lines || []).map(function (l) { return l.name_ar + (l.price_set ? " (سعر محدد ✓)" : " (بانتظار سعرك: " + l.env + ")"); });
    if ($("nosBidStatus") && lines.length) $("nosBidStatus").setAttribute("data-lines", "1");
    if (lines.length) { var ln = $("nosLines") || (function () { var p = el("p", "nos-mut"); p.id = "nosLines"; var anchor = $("nosBidStatus"); if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(p, anchor.nextSibling); return p; })(); ln.textContent = "خدمات المنصات فقط: " + lines.join("، "); }
    var placed = f.placed || [], queue = f.queue || [], skipped = f.skipped || [];
    var bidCount = $("nosBidCount"), queueCount = $("nosQueueCount"), bidStatus = $("nosBidStatus");
    if (bidCount) bidCount.textContent = placed.length ? "(" + placed.length + ")" : "";
    if (queueCount) queueCount.textContent = queue.length ? "(" + queue.length + ")" : "";
    if (bidStatus) bidStatus.textContent = f.token
      ? "التقديم التلقائي شغّال عبر الواجهة الرسمية لأفضل المشاريع ملاءمة، حتى " + (f.max_per_day || 3) + " عروض باليوم حسب إعداد NARJIS_MAX_BIDS_PER_DAY. قُدّم اليوم: " + (f.placed_today || 0) + "."
      : "التقديم التلقائي جاهز لكنه ينتظر مفتاح FREELANCER_API_TOKEN في إعدادات Render. المشاريع المناسبة تنتظر في الطابور.";
    var pb = $("nosBids");
    if (!pb) return;
    pb.textContent = "";
    if (!placed.length) pb.appendChild(el("p", "nos-mut", "ما قدّم الفريق عروض للحين."));
    placed.forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + bidLine(r) + " · " + fmtTime(r.sent_at) + ((r.bid || {}).id ? " · رقم العرض " + r.bid.id : "")));
      pb.appendChild(it);
    });
    var qb = $("nosQueue"); qb.textContent = "";
    if (!queue.length) qb.appendChild(el("p", "nos-mut", "ما فيه مشاريع بالطابور."));
    queue.forEach(function (r) {
      var it = el("div", "nos-item is-flagged"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + bidLine(r) + " · " + (HOLD_AR[r.hold] || "يتقدّم بالدورة الجاية")));
      it.appendChild(el("div", "nos-msg", r.body || "")); appendLeadReview(it, r); qb.appendChild(it);
    });
    var sk = $("nosBidSkipped"); sk.textContent = "";
    if (!skipped.length) sk.appendChild(el("p", "nos-mut", "لا شيء."));
    skipped.forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + String(r.reason || "").replace("bid_fit:", ""))); sk.appendChild(it);
    });
  }
  function mark(opp, action, b1, b2) {
    b1.disabled = b2.disabled = true;
    api("/api/owner/os/outreach/" + encodeURIComponent(opp), { method: "POST", body: JSON.stringify({ action: action }) })
      .then(load).catch(function (e) {
        b1.disabled = b2.disabled = false;
        var p = b1.parentNode; if (p) p.appendChild(el("small", "nos-mut", " ما قدرنا نسجلها: " + e.message));
      });
  }

  var SRC_AR = { freelancer: "Freelancer", hn_freelance: "هاكر نيوز (طلبات المستقلين)", hn: "هاكر نيوز", remoteok: "RemoteOK",
    remotive: "Remotive", jobicy: "Jobicy", wwr: "We Work Remotely", himalayas: "Himalayas", workingnomads: "Working Nomads",
    mastodon: "ماستودون", rss: "أخبار قوقل", reddit: "ريديت", x: "إكس", linkedin: "لينكدإن" };
  function srcName(k) { return SRC_AR[k] || k; }

  function loadKeys() {
    api("/api/owner/os/keys").then(function (d) {
      var body = $("nosKeys"); body.textContent = "";
      var groups = d.groups || {};
      Object.keys(groups).forEach(function (gid) {
        var g = groups[gid], tr = el("tr");
        var missing = Object.keys(g.keys || {}).filter(function (k) { return !g.keys[k]; });
        tr.appendChild(el("td", "", g.label));
        var st = el("td"); st.appendChild(el("span", "nos-tag " + (g.ready ? "ok" : "warn"), g.ready ? "مربوط" : "ناقص")); tr.appendChild(st);
        tr.appendChild(el("td", "nos-mut", g.ready ? "—" : missing.join("، ")));
        body.appendChild(tr);
      });
      $("nosKeysSum").textContent = "المربوط: " + (d.ready_count || 0) + " من " + (d.group_count || 0) + ".";
    }).catch(function (e) { $("nosKeysSum").textContent = "تعذّرت قراءة حالة المفاتيح: " + e.message; });
  }

  function load() {
    return api("/api/owner/os/overview").then(function (d) {
      renderToday(d.today); renderSales(d.sales);
      renderRuns(d.runs || []); renderApprovals(d.approvals || []); renderLeads(d.leads || []);
      renderDemos(d.demos || []); renderAudit(d.audit || []);
      var c = d.config || {};
      $("nosModel").textContent = c.model_ready ? "النماذج متصلة: الفريق يستخدم النماذج بالترتيب مع بديل تلقائي وإعادة محاولة." :
        "لا يوجد نموذج متصل: الفريق يشتغل بالقواعد الثابتة (بدون صياغة بالنموذج).";
      $("nosHuntSources").textContent = "المصادر المفعّلة (مجانية وعامة): " + ((c.hunter_sources || []).map(srcName).join("، ") || "لا شيء")
        + ". وتوصلنا كمان فرص من لينكدإن وإكس عن طريق البحث العام.";
      var running = (d.runs || []).filter(function (r) { return r.status === "running"; })[0];
      Array.prototype.forEach.call(document.querySelectorAll(".nos-role"), function (li) {
        li.classList.toggle("is-active", !!running && li.getAttribute("data-role") === "ceo");
      });
    }).catch(function () { $("nosRevenue").textContent = "تعذرت قراءة البيانات. اضغط تحديث للمحاولة مجدداً."; });
  }

  function startCycle(force, btn) {
    var msg = $("nosCycleMsg");
    btn.disabled = true;
    msg.textContent = force ? "بدأت دورة مع صيد الآن." : "بدأت دورة بلا صيد إجباري.";
    api("/api/owner/os/cycle", { method: "POST", body: JSON.stringify({ force_hunt: !!force }) }).then(function () {
      msg.textContent = "الدورة شغالة الحين. النتائج تطلع في «اللي سوّاه الفريق اليوم» خلال دقائق.";
      setTimeout(load, 60000);
    }).catch(function (e) { msg.textContent = "ما قدرنا نشغّل الدورة: " + e.message; }).then(function () { btn.disabled = false; });
  }
  $("nosRefresh").addEventListener("click", function () { load(); loadKeys(); });
  $("nosCycleNow").addEventListener("click", function () { startCycle(true, $("nosCycleNow")); });
  $("nosCycleQuiet").addEventListener("click", function () { startCycle(false, $("nosCycleQuiet")); });
  $("nosFollowups").addEventListener("click", function () {
    var b = $("nosFollowups"), msg = $("nosFollowMsg");
    b.disabled = true; msg.textContent = "جاري تشغيل متابعات الاستحقاق على المسار الحالي…";
    api("/api/owner/os/sales/followups", { method: "POST", body: "{}" }).then(function (d) {
      if (d.disabled) msg.textContent = "الإرسال موقوف من الإعداد. ما أُرسل شيء.";
      else if (d.no_channel) msg.textContent = "ما فيه قناة بريد مفعّلة. ما أُرسل شيء.";
      else msg.textContent = "المتابعات المستحقة: أُرسل " + (d.sent || 0) + " · مستحق " + (d.due || 0) + " · موقوف " + (d.held || 0) + ".";
    }).catch(function (e) { msg.textContent = "تعذّرت المتابعات: " + e.message; }).then(function () { b.disabled = false; });
  });
  Array.prototype.forEach.call(document.querySelectorAll("#nos [data-cmd]"), function (btn) {
    btn.addEventListener("click", function () {
      $("nosCmdText").value = btn.getAttribute("data-cmd");
      $("nosCmdForm").requestSubmit ? $("nosCmdForm").requestSubmit() : $("nosCmdGo").click();
    });
  });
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
  // ---- owner command box: one request in, one complete answer out
  var NUM = new Intl.NumberFormat("ar-SA-u-nu-latn", {maximumFractionDigits: 0});
  function renderTarget(tp) {
    var box = $("nosTarget"); if (!box || !tp) return;
    box.textContent = "";
    box.appendChild(el("div", "nos-item", "الهدف " + NUM.format((tp.target_halalas || 0) / 100) + " ر.س · المحقق آخر 24 ساعة "
      + NUM.format((tp.net_halalas || 0) / 100) + " ر.س · المتبقي " + NUM.format((tp.remaining_halalas || 0) / 100) + " ر.س"));
    if (tp.remaining_halalas > 0) (tp.per_plan || []).forEach(function (r) {
      box.appendChild(el("div", "nos-item", "باقة " + r.name + ": " + r.deals_needed + " صفقة تقفل الفجوة (أول فاتورة "
        + NUM.format(r.first_invoice_halalas / 100) + " ر.س)"));
    });
  }
  function renderAnswer(d) {
    var out = $("nosCmdOut"); out.textContent = "";
    out.appendChild(el("h3", "nos-h3", (d.title || "جواب الفريق") + " · " + (d.intent_ar || "")));
    var ag = el("div", "nos-agents");
    (d.agents || []).forEach(function (a) { ag.appendChild(el("span", "", a.name_ar)); });
    out.appendChild(ag);
    if (d.answer) out.appendChild(el("div", "nos-ans", d.answer));
    if ((d.items || []).length) {
      var ul = el("ul"); d.items.forEach(function (i) { ul.appendChild(el("li", "", i)); }); out.appendChild(ul);
    }
    (d.links || []).forEach(function (l) { var p = el("p"); p.appendChild(link(l.url, l.label)); out.appendChild(p); });
    var q = d.quality || {};
    out.appendChild(el("p", "nos-mut", q.passed === false ? "الناقد عنده ملاحظات: " + (q.issues || []).join("، ") : "مرّ على الناقد ✓"));
    if (d.run_id) pollRun(d.run_id, out);
  }
  function pollRun(id, out) {
    var line = el("p", "nos-mut", "جارٍ تجهيز العرض…"); out.appendChild(line);
    var tries = 0;
    var tick = function () {
      api("/api/owner/os/runs/" + encodeURIComponent(id)).then(function (r) {
        var s = r.summary || r;
        if (s.proposal_path) { line.textContent = ""; line.appendChild(link(s.proposal_path, "افتح العرض (" + (s.status_ar || "") + ")")); return; }
        if (s.status === "failed") { line.textContent = "تعذّر العرض: " + (s.error || ""); return; }
        if (++tries < 60) setTimeout(tick, 5000);
      }).catch(function () { if (++tries < 60) setTimeout(tick, 8000); });
    };
    setTimeout(tick, 4000);
  }
  function loadHistory() {
    api("/api/owner/os/commands").then(function (d) {
      var h = $("nosCmdHist"); h.textContent = "";
      (d.history || []).forEach(function (r) { h.appendChild(el("div", "nos-item", (r.intent_ar || "") + " — " + (r.text || "") + " → " + (r.title || ""))); });
      $("nosPlatform").textContent = (d.platform || {}).configured ? "منصة الربط الخارجية موصولة وتشتغل من هنا." :
        "منصة الربط الخارجية (اختيارية) غير موصولة؛ الفريق كله يشتغل من هنا بدونها.";
    }).catch(function () {});
  }
  $("nosMemoryForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var text = $("nosMemoryText").value.trim(), msg = $("nosMemoryMsg");
    if (text.length < 3) return;
    api("/api/owner/os/memory", { method: "POST", body: JSON.stringify({ lesson: text, role: "owner" }) }).then(function () {
      msg.textContent = "انحفظ الدرس.";
      $("nosMemoryText").value = "";
    }).catch(function (e) { msg.textContent = "ما انحفظ: " + e.message; });
  });
  $("nosEventForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var amount = $("nosEventAmount").value, msg = $("nosEventMsg");
    var body = { email: $("nosEventEmail").value.trim(), kind: $("nosEventKind").value, note: $("nosEventNote").value.trim() };
    if (amount !== "") body.amount_sar = Number(amount);
    api("/api/owner/os/sales/event", { method: "POST", body: JSON.stringify(body) }).then(function () {
      msg.textContent = "انسجل الحدث.";
      load();
    }).catch(function (e) { msg.textContent = "ما انسجل: " + e.message; });
  });
  $("nosLeadForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var msg = $("nosLeadMsg");
    var lead = { email: $("nosLeadEmail").value.trim(), company: $("nosLeadCompany").value.trim(),
      sector: $("nosLeadSector").value, variant: $("nosLeadVariant").value, step: 1, via: "gmail" };
    api("/api/owner/os/sales/leads", { method: "POST", body: JSON.stringify({ leads: [lead] }) }).then(function (d) {
      msg.textContent = "انسجل " + (d.recorded || 0) + ".";
      load();
    }).catch(function (e) { msg.textContent = "ما انسجل: " + e.message; });
  });
  $("nosIngestForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var msg = $("nosIngestMsg"), btn = $("nosIngestBtn");
    btn.disabled = true;
    var item = { id: $("nosIngestId").value.trim(), url: $("nosIngestUrl").value.trim(),
      title: $("nosIngestTitle").value.trim(), text: $("nosIngestText").value.trim() };
    api("/api/owner/os/ingest", { method: "POST", body: JSON.stringify({ source: $("nosIngestSource").value, items: [item] }) })
      .then(function (d) {
        msg.textContent = "جديد " + (d.new || 0) + " · مؤهّل " + (d.qualified || 0) + " · مكرر " + (d.duplicates || 0) + ".";
        load();
      }).catch(function (e) { msg.textContent = "ما انسجل: " + e.message; }).then(function () { btn.disabled = false; });
  });
  $("nosCmdForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var t = $("nosCmdText").value.trim(), b = $("nosCmdGo"); if (!t) return;
    b.disabled = true; $("nosCmdOut").textContent = "المدير التنفيذي يوزّع الطلب على الفريق…";
    api("/api/owner/os/command", { method: "POST", body: JSON.stringify({ text: t }) }).then(function (d) {
      renderAnswer(d); loadHistory();
    }).catch(function (e) { $("nosCmdOut").textContent = "ما قدرنا ننفذ الطلب: " + e.message; }).then(function () { b.disabled = false; });
  });
  loadHistory();
  loadKeys();
  load();
})();
