/* Al-Narjis OS owner page. Everything is rendered with textContent (no HTML from data). */
(function () {
  "use strict";
  if (!document.getElementById("nos")) return;
  var $ = function (id) { return document.getElementById(id); };
  var polling = null;
  var english = /^en(?:-|$)/i.test(document.documentElement.lang);
  function tx(ar, en) { return english ? en : ar; }
  var locale = tx("ar-SA", "en-GB");
  var numberLocale = tx("ar-SA-u-nu-latn", "en-GB");

  // Translate stable API codes only. Keep client content, drafts and the audit log intact.
  var STATUS = { running: "Running", ready: "Ready to share", awaiting_owner: "Awaiting financial approval",
    needs_review: "Needs quality review", failed: "Failed", rejected: "Financial approval declined" };
  var VARIANTS = { formal: "Formal (companies)", dialect: "Saudi dialect (shop owners)", value: "Results and value" };
  var SERVICES = { store: "Online store build", content: "Arabic content and translation",
    ads: "AI ads and videos with a Saudi voice" };
  var GROUPS = { ai_models: "AI models", email: "Email", telegram: "Telegram (alerts and daily report)",
    whatsapp: "WhatsApp", meta: "Messenger and Instagram", x: "X publishing", facebook: "Facebook page publishing",
    instagram: "Instagram publishing", tiktok: "TikTok publishing", youtube: "YouTube publishing",
    social_media: "Default video and image links", lead_sources: "Lead sources (Freelancer bidding)",
    linkedin: "LinkedIn publishing", payments: "Payments", platform: "Platform" };
  var INTENTS = { money: "Financial decision", target: "Sales target", bids: "Freelancer bids", proposal: "Client proposal",
    reply: "Client reply", marketing: "Marketing content", hunt: "Lead search", platform: "Integration platform",
    report: "Team report", advice: "Management advice" };
  var ERRORS = { "رابط غير صالح": "Invalid URL", "اكتب طلبك": "Enter a request", "لم يُدخل رابط": "Missing URL",
    "الرابط غير صالح": "Invalid URL", "منفذ غير مسموح": "Port not allowed", "اسم الموقع لا يعمل": "Site name could not be resolved",
    "الرابط يشير لعنوان داخلي غير مسموح": "Private addresses are not allowed", "تحويلات كثيرة": "Too many redirects",
    "لم نجد نصاً مقروءاً في الموقع": "No readable text found on this site", "تعذّر فتح موقع العميل": "Could not open the client website" };
  function readable(code) {
    return String(code || "").replace(/_/g, " ").replace(/^./, function (c) { return c.toUpperCase(); });
  }
  function errorText(detail) {
    if (Array.isArray(detail)) return detail.map(function (item) { return item.msg || ""; }).join(tx("، ", ", "));
    return english && Object.prototype.hasOwnProperty.call(ERRORS, detail) ? ERRORS[detail] : detail;
  }
  function planName(name) {
    return ({ "البداية": "Starter", "النمو": "Growth", "الشركات": "Enterprise" })[name] || name;
  }
  function runStatus(r) { return tx(r.status_ar, r.status_en || STATUS[r.status] || readable(r.status) || r.status_ar); }
  function intentLabel(r) { return tx(r.intent_ar, r.intent_en || INTENTS[r.intent] || readable(r.intent)) || ""; }
  var COMMAND_TITLES = {
    "هذا قرار مالي، والقرار لك": "Financial approval required", "خطة الفريق للوصول للهدف": "Plan to reach the target",
    "عروض Freelancer": "Freelancer bids", "الفريق بدأ العرض": "Preparing the proposal",
    "عرض من صفحة واحدة": "One-page proposal", "رد جاهز": "Reply ready",
    "الفريق بدأ دورة صيد الحين": "Lead search started", "منصة الربط": "Integration platform",
    "تقرير الفريق الحين": "Current team report", "رأي الفريق": "Team recommendation"
  };
  function commandTitle(r) {
    if (!english || !r.title) return r.title;
    return r.title_en || COMMAND_TITLES[r.title] || r.title.replace(/^(\d+) منشورات جاهزة$/, "$1 posts ready");
  }
  function scheduleLabel(schedule) {
    var every = (schedule || {}).every || "كل ساعة";
    if (!english) return every;
    if (schedule && schedule.every_en) return schedule.every_en;
    return every === "كل ساعة" ? "Every hour" : every.replace(/^كل (\d+) دقيقة$/, "Every $1 minutes");
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (cls === "nos-msg" || cls === "nos-ans" || tag === "li") e.dir = "auto";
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
    try { return new Date(iso).toLocaleString(locale, { timeZone: "Asia/Riyadh", dateStyle: "medium", timeStyle: "short" }); }
    catch (e) { return iso; }
  }
  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    opts.credentials = "same-origin";
    return fetch(path, opts).then(function (r) {
      if (r.status === 401) { location.href = "/login"; throw new Error("auth"); }
      return r.json().then(function (d) { if (!r.ok) throw new Error(errorText(d && d.detail) || tx("خطأ", "Error")); return d; });
    });
  }
  var TAG = { ready: "ok", awaiting_owner: "warn", needs_review: "warn", running: "mut", failed: "bad", rejected: "bad" };

  function renderRuns(runs) {
    var body = $("nosRuns");
    body.textContent = "";
    if (!runs.length) {
      var tr = el("tr"); var td = el("td", "nos-empty", tx("ما فيه مهام بعد. أعطِ الفريق رابط عميل.", "No tasks yet. Give the team a client website to get started."));
      td.colSpan = 6; tr.appendChild(td); body.appendChild(tr); return;
    }
    runs.forEach(function (r) {
      var tr = el("tr");
      var c = el("td"); c.appendChild(el("div", "", r.client || r.url || "—"));
      if (r.error) c.appendChild(el("small", "nos-mut", errorText(r.error)));
      tr.appendChild(c);
      var s = el("td"); s.appendChild(el("span", "nos-tag " + (TAG[r.status] || "mut"), runStatus(r))); tr.appendChild(s);
      tr.appendChild(el("td", "", tx(r.step, readable(r.step)) || "—"));
      tr.appendChild(el("td", "", r.quality == null ? "—" : r.quality + "/100"));
      tr.appendChild(el("td", "", tx(r.plan, r.plan_en || planName(r.plan)) || "—"));
      var l = el("td");
      if (r.proposal_path) {
        var tok = r.proposal_path.split("/").pop();
        l.appendChild(link("/api/owner/os/proposal/" + encodeURIComponent(tok), tx("معاينة العرض", "Preview proposal")));
        if (r.shareable) { l.appendChild(document.createTextNode(" · ")); l.appendChild(link(r.proposal_path, tx("رابط العميل", "Client link"))); }
      }
      if (r.demo_path) { l.appendChild(document.createTextNode(" · ")); l.appendChild(link(r.demo_path, tx("البوت", "Bot"))); }
      var more = el("button", "nos-mini", tx("التفاصيل", "Details")); more.type = "button";
      more.addEventListener("click", function () { showRun(r.id); });
      l.appendChild(document.createTextNode(" ")); l.appendChild(more);
      tr.appendChild(l);
      body.appendChild(tr);
    });
    var running = runs.some(function (r) { return r.status === "running"; });
    if (running && !polling) polling = setInterval(load, 30000);
    if (!running && polling) { clearInterval(polling); polling = null; }
  }

  // Review the artifacts of this exact lead/run, never the external opportunity URL.
  function appendLeadReview(parent, lead) {
    var wrap = el("div", "nos-item");
    var btn = el("button", "nos-mini", tx("معاينة الديمو ومراجعة العرض", "Review demo and proposal"));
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
        detail.appendChild(el("div", "", p === lead.demo_path ? tx("الديمو المرتبط ببطاقة العميل:", "Demo linked to this lead") : tx("ديمو تنفيذ الفريق:", "Demo from this task")));
        detail.appendChild(link(p, tx("فتح الديمو الفعلي", "Open demo")));
      });
      if (!paths.length) detail.appendChild(el("div", "nos-mut", tx("لا يوجد ديمو خاص مرتبط بهذه البطاقة أو المهمة.", "No demo is linked to this lead or task.")));
      var token = typeof d.proposal_path === "string" && /^\/proposal\/[A-Za-z0-9_-]{1,40}$/.test(d.proposal_path)
        ? d.proposal_path.split("/").pop() : null;
      if (token) {
        detail.appendChild(el("div", "", tx("العرض المرتبط بالمهمة:", "Proposal for this task")));
        detail.appendChild(link("/api/owner/os/proposal/" + encodeURIComponent(token), tx("معاينة العرض للمالك", "Owner preview")));
        detail.appendChild(el("div", "nos-mut", d.shareable ? tx("العرض قابل للمشاركة", "Approved for sharing") : tx("العرض غير معتمد للمشاركة", "Sharing has not been approved")));
      } else {
        detail.appendChild(el("div", "nos-mut", tx("لا يوجد عرض مرتبط متاح للمعاينة.", "No linked proposal is available to preview.")));
      }
      if (runStatus(d)) detail.appendChild(el("div", "", tx("حالة التنفيذ: ", "Task status · ") + runStatus(d)));
      if (d.quality != null) detail.appendChild(el("div", "", tx("درجة مراجعة العرض: ", "Proposal score · ") + d.quality + "/100"));
      (d.quality_rounds || []).forEach(function (q) {
        detail.appendChild(el("div", "nos-ev", tx("جولة التدقيق ", "Review round ") + q.round + ": " + q.score + "/100 — " +
          (q.passed ? tx("اجتاز", "Passed") : tx("يحتاج إصلاحاً", "Needs fixes")) + ((q.issues || []).length ? " · " + q.issues.join(tx("، ", ", ")) : "")));
      });
      detail.appendChild(el("div", "nos-mut", tx("وجود الرابط أو درجة المراجعة لا يثبت أن الديمو يعمل؛ افتحه واختبر الردود.", "Open the demo and test its replies. A link or a score alone cannot confirm that it works.")));
    }
    btn.addEventListener("click", function () {
      detail.hidden = false;
      btn.disabled = true;
      if (!lead.run_id) { render({}); btn.disabled = false; return; }
      detail.textContent = tx("جاري قراءة مخرجات المهمة المرتبطة...", "Loading linked task results…");
      api("/api/owner/os/runs/" + encodeURIComponent(lead.run_id)).then(function (d) {
        if (String(d.id) !== String(lead.run_id)) throw new Error(tx("عدم تطابق المهمة", "Task ID mismatch"));
        render(d);
      }).catch(function () {
        render({});
        detail.appendChild(el("div", "nos-mut", tx("تعذّر قراءة سجل المهمة؛ أعد المحاولة.", "Could not load the task. Try again.")));
      }).then(function () { btn.disabled = false; });
    });
    wrap.appendChild(btn); wrap.appendChild(detail); parent.appendChild(wrap);
  }

  function showRun(id) {
    api("/api/owner/os/runs/" + encodeURIComponent(id)).then(function (d) {
      var box = $("nosRunDetail"); box.hidden = false; box.textContent = "";
      box.appendChild(el("h3", "nos-h2", tx("تفاصيل المهمة: ", "Task details · ") + (d.client || "")));
      (d.steps || []).forEach(function (s) {
        box.appendChild(el("div", "nos-ev", tx(s.step, readable(s.step)) + " — " + tx(s.status, readable(s.status)) + " · " + s.latency_ms + "ms" +
          (s.model ? " · " + s.model : "") + (s.retries ? tx(" · إعادة ", " · Retries ") + s.retries : "") + (s.error ? " · " + errorText(s.error) : "")));
      });
      (d.quality_rounds || []).forEach(function (q) {
        box.appendChild(el("div", "nos-ev", tx("جولة نقد ", "Critique round ") + q.round + ": " + q.score + "/100 " + (q.passed ? "✓" : "↺") +
          (q.issues && q.issues.length ? " — " + q.issues.join(tx("، ", ", ")) : "")));
      });
      var p = d.profile || {};
      (p.observations || []).forEach(function (o) { box.appendChild(el("div", "nos-ev", tx("ملاحظة: ", "Observation · ") + o.title + " (" + o.evidence + ")")); });
    }).catch(function (e) { var box = $("nosRunDetail"); box.hidden = false; box.textContent = tx("تعذّر فتح التفاصيل: ", "Could not open details. ") + e.message; });
  }

  function renderApprovals(list) {
    var box = $("nosApprovals"); box.textContent = "";
    $("nosApprCount").textContent = list.length ? "(" + list.length + ")" : "";
    if (!list.length) { box.appendChild(el("p", "nos-mut", tx("ما فيه شي ينتظرك. 👌", "No decisions are waiting for you."))); return; }
    list.forEach(function (a) {
      var it = el("div", "nos-item");
      it.appendChild(el("b", "", tx(a.kind_ar, a.kind_en || readable(a.kind)) || a.kind));
      it.appendChild(el("div", "", a.title));
      if (a.run_id) appendLeadReview(it, a);
      if (a.amount_halalas) it.appendChild(el("small", "nos-mut", tx("الاشتراك الشهري: ", "Monthly subscription · ") + (a.amount_halalas / 100).toLocaleString(locale) + tx(" ر.س", " SAR")));
      var row = el("div", "nos-row");
      var ok = el("button", "nos-mini ok", tx("اعتماد", "Approve")); ok.type = "button";
      var no = el("button", "nos-mini bad", tx("رفض", "Reject")); no.type = "button";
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
        $("nosApprMsg").textContent = approve ? tx("تم الاعتماد ✓ والفريق يكمل.", "Approved. The team will continue.") : tx("تم الرفض، والفريق ما راح يكمل هذا البند.", "Rejected. The team will stop work on this item.");
        load();
      }).catch(function (e) { b1.disabled = b2.disabled = false; $("nosApprMsg").textContent = tx("ما قدرنا نسجل قرارك: ", "Could not save your decision. ") + e.message; });
  }

  function money(b) {
    if (!b || !b.currency) return "—";
    var lo = b.minimum, hi = b.maximum;
    var sar = new Intl.NumberFormat(numberLocale, { maximumFractionDigits: 2 });
    var range = lo != null && hi != null && lo !== hi ? sar.format(lo) + " – " + sar.format(hi) : sar.format(hi != null ? hi : lo);
    return range + " " + b.currency + (b.type === "hourly" ? tx(" بالساعة", " per hour") : "");
  }

  function renderOppCounts(c) {
    if (!c) return;
    var whole = new Intl.NumberFormat(numberLocale);
    $("nosOppCounts").textContent = tx("الصالح الآن: ", "Valid now · ") + whole.format(c.valid) + tx(" طلب خلال آخر ", " requests from the last ") + c.window_days
      + tx(" يوم، والمعروض أحدث ", " days, showing the latest ") + whole.format(c.shown) + tx(". رصدنا من البداية ", ". Scanned in total · ") + whole.format(c.scanned)
      + tx(" سجل واستبعدنا ", ", filtered out · ") + whole.format(c.excluded_total) + ".";
    var ul = $("nosOppExcluded"); ul.textContent = "";
    var EN = { job: "Job ads", news: "News and discussions", inr: "Priced in Indian rupees", currency_unknown: "Currency not stated", duplicate: "Duplicates",
      own_site: "Internal records", unfit: "Outside our services or weak fit", old: "Older than " + c.window_days + " days" };
    (c.excluded || []).forEach(function (x) { ul.appendChild(el("li", "", tx(x.label_ar, EN[x.key] || x.key) + ": " + whole.format(x.count))); });
    if ($("akOpps")) $("akOpps").textContent = whole.format(c.valid);
  }

  function renderLeads(leads) {
    var body = $("nosLeads"); body.textContent = "";
    if (!leads.length) {
      var tr = el("tr"); var td = el("td", "nos-empty", tx("ما فيه فرص بعد. اضغط «اصطد الآن».", "No opportunities yet. Start a search to find leads."));
      td.colSpan = 6; tr.appendChild(td); body.appendChild(tr); return;
    }
    leads.forEach(function (l) {
      var tr = el("tr");
      var t = el("td"); t.appendChild(link(l.url || "#", l.title)); t.appendChild(el("small", "nos-mut", " " + (l.snippet || "").slice(0, 140)));
      tr.appendChild(t);
      tr.appendChild(el("td", "", srcName(l.source)));
      var pay = el("td", "", money(l.budget)); pay.dir = "auto"; tr.appendChild(pay);
      tr.appendChild(el("td", "", l.score == null ? "—" : l.score + "/100"));
      var st = el("td"); st.appendChild(el("span", "nos-tag " + (l.state === "qualified" ? "ok" : "mut"), l.state === "qualified" ? tx("مؤهلة", "Qualified") : tx("تم التقديم", "Contacted")));
      tr.appendChild(st);
      tr.appendChild(el("td", "nos-mut", when(l.created_at)));
      body.appendChild(tr);
    });
  }

  function renderDemos(demos) {
    var box = $("nosDemos"); box.textContent = "";
    if (!demos.length) { box.appendChild(el("p", "nos-mut", tx("يُبنى بوت تلقائياً مع كل مهمة عميل.", "The team builds a bot automatically for each client task."))); return; }
    demos.forEach(function (d) {
      var it = el("div", "nos-item");
      it.appendChild(link("/demo/bot/" + encodeURIComponent(d.slug), d.company));
      it.appendChild(el("small", "nos-mut", " · " + d.pages + tx(" صفحة · ", " pages · ") + when(d.created_at)));
      box.appendChild(it);
    });
  }

  var ROLE = { ceo: tx("المدير", "CEO"), hunter: tx("الصيّاد", "Lead scout"), analyst: tx("المحلل", "Analyst"), bot_engineer: tx("مهندس البوتات", "Bot engineer"), designer: tx("مصمم العروض", "Proposal designer"), critic: tx("الناقد", "Reviewer"), owner: tx("أنت", "You") };
  function renderAudit(rows) {
    var box = $("nosAudit"); box.textContent = "";
    if (!rows.length) { box.appendChild(el("p", "nos-mut", tx("السجل فاضي للحين.", "No activity recorded yet."))); return; }
    rows.forEach(function (r) {
      var e = el("div", "nos-ev");
      e.appendChild(el("b", "", (ROLE[r.role] || tx(r.role, readable(r.role))) + ": "));
      e.appendChild(document.createTextNode(r.decision));
      e.appendChild(el("small", "", (r.reason ? r.reason + " · " : "") + when(r.created_at)));
      box.appendChild(e);
    });
  }

  var HOLD = { "needs_price:store": tx("بانتظار سعرك لخدمة بناء المتاجر", "Waiting for your store build price"), "needs_price:content": tx("بانتظار سعرك لخدمة المحتوى والترجمة", "Waiting for your content and translation price"),
    "needs_price:ads": tx("بانتظار سعرك لخدمة الإعلانات والفيديو", "Waiting for your advertising and video price"), needs_token: tx("بانتظار توكن Freelancer", "Waiting for a Freelancer token"), bid_limit: tx("رصيد عروض Freelancer خلص", "No Freelancer bids left"), token_invalid: tx("توكن Freelancer غير صالح", "Invalid Freelancer token"),
    no_contact_found: tx("ما لقينا قناة تواصل عامة", "No public contact method found"), bid_rejected: tx("رفضت Freelancer العرض", "Freelancer declined this bid"), project_check_failed: tx("تعذّر فحص المشروع", "Could not check the project"),
    no_channel: tx("ما فيه قناة بريد مفعّلة", "No email channel is enabled"), cap: tx("وصلنا الحد اليومي", "Daily limit reached"), disabled: tx("الإرسال التلقائي موقوف", "Automatic sending is off"),
    send_failed: tx("فشل الإرسال، نعيد المحاولة", "Sending failed. We will retry.") };
  var RESULT = { ready: tx("عرض + بوت جاهزين", "Proposal and bot ready"), no_site: tx("بدون موقع (رد عام)", "No website (general reply)"), failed: tx("تعذّر تحليل الموقع", "Could not analyse the site"),
    awaiting_owner: tx("بانتظار اعتمادك المالي", "Waiting for your financial approval"), needs_review: tx("يحتاج مراجعة جودة", "Needs quality review") };
  function fmtTime(iso) {
    if (!iso) return "—";
    try { return new Date(iso).toLocaleString(locale, { timeZone: "Asia/Riyadh", hour: "2-digit", minute: "2-digit", day: "numeric", month: "short" }); }
    catch (e) { return iso; }
  }
  function copyText(text, btn) {
    var done = function () { var o = btn.textContent; btn.textContent = tx("تم النسخ ✓", "Copied ✓"); setTimeout(function () { btn.textContent = o; }, 1500); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, function () {});
  }
  function renderSales(sl) {
    if (!sl || !$("nosSalesCounts")) return;
    var f = new Intl.NumberFormat(numberLocale, {maximumFractionDigits: 1});
    var ot = sl.offer_table || {};
    $("nosSalesOffer").textContent = (tx(ot.name_ar, ot.name_en || (ot.offer === "blackfriday-extended-2026" ? "Extended Black Friday offer" : "Offer")) || "") + tx(": السعر الظاهر «قبل» ضعف سعرنا الحقيقي، والخصم ", " · The displayed original price is twice the actual price. The ") + (ot.off_percent || 50) + tx("%، وبعد الخصم يطلع سعرنا الحقيقي. وتجربة مجانية ", "% discount brings it back to the actual price. Free trial of ") + (ot.trial_hours || 24) + tx(" ساعة.", " hours.");
    var box = $("nosSalesCounts"); box.textContent = "";
    [["sent_today", tx("أُرسل اليوم", "Sent today")], ["sent_total", tx("أُرسل بالمجموع", "Total sent")], ["replies", tx("ردود", "Replies")], ["meetings", tx("مواعيد", "Meetings")], ["signed_deals", tx("عقود موقعة", "Signed contracts")]].forEach(function (k) {
      var d = el("div", "nos-count"); d.appendChild(el("b", "", String(sl[k[0]] || 0))); d.appendChild(el("span", "", k[1])); box.appendChild(d);
    });
    var sd = el("div", "nos-count"); sd.appendChild(el("b", "", f.format(sl.signed_sar || 0) + " / " + f.format(sl.target_sar || 0))); sd.appendChild(el("span", "", tx("ر.س موقعة نحو الهدف", "Signed value towards target (SAR)"))); box.appendChild(sd);
    var b2 = sl.b2b || {};
    $("nosSalesNote").textContent = tx("أرقام حقيقية من السجل فقط (صفر إذا ما فيه). شركات في المتابعة: ", "Recorded activity only. Companies in follow-up · ") + (b2.companies || 0) + tx(" · نشطة: ", " · Active ") + (b2.active || 0)
      + tx(" · أوقفت الرسائل: ", " · Unsubscribed ") + (b2.unsubscribed || 0) + "."
      + (b2.followups_waiting_reply_check ? tx(" تعذّر فحص الردود في Gmail. عدد المتابعات المعلّقة ", " Gmail reply check unavailable. Paused follow-ups · ")
        + b2.followups_waiting_reply_check + tx(". راجع صلاحية قراءة البريد قبل استئناف المتابعة.", ". Check inbox read access before resuming.") : "");
    var vb = $("nosSalesVariants"); vb.textContent = "";
    (sl.by_variant || []).forEach(function (v) {
      var tr = el("tr"); [tx(v.label_ar, v.label_en || VARIANTS[v.variant] || readable(v.variant)), String(v.companies), String(v.replies), v.reply_rate_pct === null ? "—" : f.format(v.reply_rate_pct) + "%"].forEach(function (t) { tr.appendChild(el("td", "", t)); }); vb.appendChild(tr);
    });
    var pb = $("nosSalesPlans"); pb.textContent = "";
    (ot.plans || []).forEach(function (p) {
      var tr = el("tr");
      [tx(p.name_ar + " (" + p.name_en + ")", p.name_en || planName(p.name_ar)), f.format(p.before_monthly_sar) + tx(" ر.س", " SAR"), f.format(p.sale_monthly_sar) + tx(" ر.س", " SAR"),
       p.setup_fee_sar ? f.format(p.setup_fee_sar) + tx(" ر.س", " SAR") : tx("بدون", "None"), f.format(p.annual_total_sar) + tx(" ر.س", " SAR")].forEach(function (t) { tr.appendChild(el("td", "", t)); }); pb.appendChild(tr);
    });
  }
  function renderToday(t) {
    t = t || {};
    var c = t.counts || {}, o = t.outreach || {};
    if (t.revenue) {
      var sar = new Intl.NumberFormat(numberLocale, {maximumFractionDigits: 2});
      var r = t.revenue;
      $("nosRevenue").textContent = tx("الهدف ", "Target ") + sar.format(r.target_halalas / 100) + tx(" ر.س · صافي المبيعات الموثقة ", " SAR · Verified net sales ")
        + sar.format(r.net_halalas / 100) + tx(" ر.س · المتبقي ", " SAR · Remaining ") + sar.format(r.remaining_halalas / 100) + tx(" ر.س", " SAR");
      var meter = $("nosMeter"), bar = $("nosMeterBar");
      if (meter && bar && r.target_halalas > 0) {
        meter.hidden = false;
        var pct = Math.max(0, Math.min(100, (r.net_halalas / r.target_halalas) * 100));
        bar.style.width = pct.toFixed(1) + "%";
      }
    }
    renderTarget(t.target_plan);
    var last = t.last_cycle;
    $("nosCycle").textContent = tx("الجدولة: ", "Schedule · ") + scheduleLabel(t.schedule) + tx(" (بتوقيت الرياض). آخر دورة: ", " (Riyadh time). Last run · ") +
      (last ? fmtTime(last.at) + tx(" — فرص جديدة ", " — new opportunities ") + (last.new || 0) + tx("، مهام ", ", tasks ") + (last.runs || 0) + tx("، أُرسل ", ", sent ") + (last.sent || 0) : tx("ما اشتغلت للحين", "No runs yet")) +
      tx(". الدورة الجاية: ", ". Next run · ") + fmtTime(t.next_run) + tx(". دورات اليوم: ", ". Runs today · ") + (t.cycles_today || 0) + ".";
    $("nosSendStatus").textContent = o.will_send
      ? tx("البريد جاهز للتواصل الأول مع الجهات المؤهلة. واتساب لمن يطلبه فقط.", "Email is configured for eligible first contacts. WhatsApp is used only on request.")
      : (o.enabled === false ? tx("الإرسال التلقائي للبريد موقوف.", "Automatic email is off.") : tx("قناة البريد غير مهيأة.", "Email is not configured."));
    if (last && last.crm) {
      var crm = last.crm;
      var holds = {
        autosend_off: tx("الإرسال التلقائي موقوف", "Automatic sending is off"),
        email_unconfigured: tx("قناة البريد غير مهيأة", "Email is not configured"),
        email_not_auto: tx("قناة البريد تتطلب المراجعة", "Email requires review"),
        provider_rate_limited: tx("بلغ البريد حدّ المزوّد", "Provider rate limit reached"),
        cap: tx("اكتمل حدّ الإرسال", "Send limit reached"),
        unavailable: tx("نتيجة الإرسال غير متاحة", "Sending status unavailable")
      };
      $("nosSendStatus").textContent += tx(" في آخر دورة، عدد السجلات المفحوصة ", " Last run · Records checked ") + crm.checked
        + tx("، وعناوين البريد المكتشفة ", " · Addresses found ") + crm.found + tx("، والرسائل التي قبلها المزوّد ", " · Emails accepted by provider ")
        + crm.sent + "."
        + (crm.failed ? tx(" محاولات الإرسال الفاشلة · ", " Failed attempts · ") + crm.failed + "." : "")
        + (holds[crm.hold] ? " " + holds[crm.hold] + "." : "");
    }
    var snd = o.sending || {};
    var tog = $("nosAutoToggle");
    if (tog) {
      tog.hidden = false;
      tog.dataset.paused = snd.panel_paused ? "1" : "0";
      tog.textContent = snd.panel_paused ? tx("شغّل الإرسال التلقائي", "Resume automatic sending") : tx("أوقف الإرسال التلقائي", "Pause automatic sending");
      if (snd.panel_paused) $("nosSendStatus").textContent = tx("الإرسال التلقائي موقوف من لوحة المالك. الرسائل الجاهزة تنتظر وما ينحذف شي.", "Automatic sending is paused from the Owner Panel. Ready messages wait; nothing is deleted.");
    }
    var box = $("nosCounts"); box.textContent = "";
    var tl = o.tools || {};
    $("nosSendStatus").textContent += tx(" الأدوات: البريد ", " Tools · Email ") + (tl.email ? tx("متصل", "connected") : tx("غير متصل (ينقصه SMTP على Render)", "disconnected (SMTP missing on Render)")) + tx(" · تنبيهات قوقل ", " · Google Alerts ") + (tl.rss_feeds || 0)
      + tx(" · نشر عضوي: ", " · Organic posts · ") + ((tl.social_channels || []).join(tx("، ", ", ")) || tx("لا قناة متصلة", "No channel connected")) + ".";
    [["leads", tx("طلبات جديدة", "New requests")], ["demos", tx("بوتات", "Bots")], ["proposals", tx("عروض", "Proposals")], ["sent", tx("تواصل مباشر مع الفرص", "Opportunity messages")], ["crm_sent", tx("بريد العملاء الجدد", "First-contact emails")], ["bids_placed", tx("عروض Freelancer", "Freelancer bids")], ["bids_waiting", tx("بالطابور", "Queued")], ["ready_to_send", tx("جاهز للإرسال", "Ready to send")]].forEach(function (k) {
      var d = el("div", "nos-count"); d.appendChild(el("b", "", String(c[k[0]] || 0))); d.appendChild(el("span", "", k[1])); box.appendChild(d);
    });
    var ready = t.ready_to_send || [];
    $("nosReadyCount").textContent = ready.length ? "(" + ready.length + ")" : "";
    var rb = $("nosReady"); rb.textContent = "";
    if (!ready.length) rb.appendChild(el("p", "nos-mut", tx("ما فيه رسائل معلّقة.", "No messages pending.")));
    ready.forEach(function (r) {
      var it = el("div", "nos-item");
      it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + (HOLD[r.hold] || tx("جاهزة", "Ready")) + tx(" · جودة ", " · Quality ") + (r.quality || "—") + "/100"));
      it.appendChild(el("div", "nos-mut", r.channel === "form"
        ? tx("عبر نموذج التواصل العام في موقعه", "Via the public contact form on their site") + (r.contact_url ? " (" + r.contact_url + ")" : "")
        : tx("إلى: ", "To ") + (r.email || "") + (r.contact_source === "site" ? tx(" (بريد منشور في موقعه)", " (email published on their site)") : "")));
      it.appendChild(el("div", "", tx("العنوان: ", "Subject · ") + (r.subject || "")));
      if (r.budget) {
        var bounds = [r.budget.minimum, r.budget.maximum].map(function (n) { return n == null ? "…" : String(n); });
        it.appendChild(el("p", "nos-mut", tx("ميزانية العميل المنشورة · ", "Published client budget · ") + bounds.join(" – ") + " " + r.budget.currency
          + (r.budget.type === "hourly" ? tx(" / ساعة", " / hour") : tx(" للمشروع", " per project"))));
      }
      it.appendChild(el("div", "nos-msg", r.body || ""));
      appendLeadReview(it, r);
      var row = el("div", "nos-row");
      var cp = el("button", "nos-mini", tx("نسخ الرسالة", "Copy message")); cp.type = "button";
      cp.addEventListener("click", function () { copyText((r.subject || "") + "\n\n" + (r.body || ""), cp); });
      var ok = el("button", "nos-mini ok", r.channel === "freelancer" ? tx("قدّمت العرض", "I submitted the bid") : tx("أرسلتها", "I sent it")); ok.type = "button";
      var no = el("button", "nos-mini bad", tx("أسقطها", "Skip")); no.type = "button";
      ok.addEventListener("click", function () { mark(r.opp, "sent", ok, no); });
      no.addEventListener("click", function () { mark(r.opp, "skip", ok, no); });
      row.appendChild(cp); row.appendChild(ok); row.appendChild(no); it.appendChild(row); rb.appendChild(it);
    });
    renderHuntToday(t.hunt_today);
    renderFreelancer(t.freelancer || {});
    var sb = $("nosSent"); sb.textContent = "";
    if (c.crm_sent) sb.appendChild(el("p", "nos-mut", tx("رسائل العملاء الجدد التي قبلها مزوّد البريد · ", "First-contact emails accepted by the provider · ") + c.crm_sent));
    if (c.bids_placed) sb.appendChild(el("p", "nos-mut", tx("عروض Freelancer المقدّمة اليوم · ", "Freelancer bids submitted today · ") + c.bids_placed));
    if (!(t.sent || []).length && !c.crm_sent && !c.bids_placed) sb.appendChild(el("p", "nos-mut", tx("ما أُرسل شي اليوم.", "Nothing sent today.")));
    (t.sent || []).forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", tx(" · إلى ", " · To ") + r.to + " · " + fmtTime(r.sent_at))); sb.appendChild(it);
    });
    var lb = $("nosTodayLeads"); lb.textContent = "";
    if (!(t.leads || []).length) lb.appendChild(el("p", "nos-mut", tx("ما فيه طلبات مؤهلة جديدة اليوم للحين.", "No new qualified leads today.")));
    (t.leads || []).forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + (r.score == null ? "" : r.score + "/100 · ") + (r.has_site ? tx("له موقع", "Has website") : tx("بدون موقع", "No website")) +
        (r.has_email ? tx(" · بريد منشور", " · Public email") : tx(" · بدون بريد", " · No email")) + " · " + (RESULT[r.result] || (r.state === "new" ? tx("بانتظار الدورة", "Waiting for next run") : r.state || ""))));
      appendLeadReview(it, r); lb.appendChild(it);
    });
    var wb = $("nosTodayWork"); wb.textContent = "";
    var work = (t.proposals || []).length + (t.demos || []).length;
    if (!work) wb.appendChild(el("p", "nos-mut", tx("ما انبنى شي اليوم للحين.", "No work completed today.")));
    (t.proposals || []).forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link("/api/owner/os/proposal/" + encodeURIComponent(r.proposal_path.split("/").pop()), tx("عرض: ", "Proposal · ") + (r.client || r.url || "")));
      it.appendChild(el("small", "nos-mut", " · " + runStatus(r) + tx(" · جودة ", " · Quality ") + (r.quality == null ? "—" : r.quality))); wb.appendChild(it);
    });
    (t.demos || []).forEach(function (d) {
      var it = el("div", "nos-item"); it.appendChild(link("/demo/bot/" + encodeURIComponent(d.slug), tx("بوت: ", "Bot · ") + d.company));
      it.appendChild(el("small", "nos-mut", " · " + d.pages + tx(" صفحة", " pages"))); wb.appendChild(it);
    });
  }
  function bidLine(r) {
    var b = r.bid || {};
    return (b.amount != null ? b.amount.toLocaleString(tx("en-US", locale)) + " " + (b.currency || "") + " · " : "") + (b.period ? b.period + tx(" يوماً · ", " days · ") : "")
      + (b.fit != null ? tx("ملاءمة ", "Fit ") + b.fit + "/100" : "");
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
      var cell = el("td", "nos-empty", tx("لا دورات اليوم.", "No runs today."));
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
    if (line) line.textContent = tx("عروض Freelancer من ملخص الدورات: قُدّم ", "Freelancer bids across runs · Submitted ") + (bids.placed || 0)
      + tx(" · في الطابور ", " · Queued ") + (bids.queued || 0) + tx(" · تُخطّي ", " · Skipped ") + (bids.skipped || 0) + ".";
  }
  function renderFreelancer(f) {
    var lines = (f.lines || []).map(function (l) { return tx(l.name_ar, l.name_en || SERVICES[l.key] || readable(l.key)) + (l.price_set ? tx(" (سعر محدد ✓)", " (price set ✓)") : tx(" (بانتظار سعرك: ", " (waiting for your price in ") + l.env + ")"); });
    if ($("nosBidStatus") && lines.length) $("nosBidStatus").setAttribute("data-lines", "1");
    if (lines.length) { var ln = $("nosLines") || (function () { var p = el("p", "nos-mut"); p.id = "nosLines"; var anchor = $("nosBidStatus"); if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(p, anchor.nextSibling); return p; })(); ln.textContent = tx("خدمات المنصات فقط: ", "Marketplace services only · ") + lines.join(tx("، ", ", ")); }
    var placed = f.placed || [], queue = f.queue || [], skipped = f.skipped || [];
    var bidCount = $("nosBidCount"), queueCount = $("nosQueueCount"), bidStatus = $("nosBidStatus");
    if (bidCount) bidCount.textContent = placed.length ? "(" + placed.length + ")" : "";
    if (queueCount) queueCount.textContent = queue.length ? "(" + queue.length + ")" : "";
    if (bidStatus) bidStatus.textContent = f.token
      ? tx("التقديم التلقائي شغّال عبر الواجهة الرسمية لأفضل المشاريع ملاءمة، حتى ", "Automatic bidding uses the official API for the best matches, up to ") + (f.max_per_day || 3) + tx(" عروض باليوم حسب إعداد NARJIS_MAX_BIDS_PER_DAY. قُدّم اليوم: ", " bids per day under NARJIS_MAX_BIDS_PER_DAY. Submitted today · ") + (f.placed_today || 0) + "."
      : tx("التقديم التلقائي جاهز لكنه ينتظر مفتاح FREELANCER_API_TOKEN في إعدادات Render. المشاريع المناسبة تنتظر في الطابور.", "Add FREELANCER_API_TOKEN in Render to enable automatic bidding. Matching projects are queued.");
    var pb = $("nosBids");
    if (!pb) return;
    pb.textContent = "";
    if (!placed.length) pb.appendChild(el("p", "nos-mut", tx("ما قدّم الفريق عروض للحين.", "The team has not bid yet.")));
    placed.forEach(function (r) {
      var it = el("div", "nos-item"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + bidLine(r) + " · " + fmtTime(r.sent_at) + ((r.bid || {}).id ? tx(" · رقم العرض ", " · Bid ID ") + r.bid.id : "")));
      pb.appendChild(it);
    });
    var qb = $("nosQueue"); qb.textContent = "";
    if (!queue.length) qb.appendChild(el("p", "nos-mut", tx("ما فيه مشاريع بالطابور.", "No projects in the queue.")));
    queue.forEach(function (r) {
      var it = el("div", "nos-item is-flagged"); it.appendChild(link(r.url || "#", r.title));
      it.appendChild(el("small", "nos-mut", " · " + bidLine(r) + " · " + (HOLD[r.hold] || tx("يتقدّم بالدورة الجاية", "Will bid on the next run"))));
      it.appendChild(el("div", "nos-msg", r.body || "")); appendLeadReview(it, r); qb.appendChild(it);
    });
    var sk = $("nosBidSkipped"); sk.textContent = "";
    if (!skipped.length) sk.appendChild(el("p", "nos-mut", tx("لا شيء.", "None.")));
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
        var p = b1.parentNode; if (p) p.appendChild(el("small", "nos-mut", tx(" ما قدرنا نسجلها: ", " Could not save. ") + e.message));
      });
  }

  var SRC = { freelancer: "Freelancer", hn_freelance: tx("هاكر نيوز (طلبات المستقلين)", "Hacker News (freelance requests)"), hn: tx("هاكر نيوز", "Hacker News"), remoteok: "RemoteOK",
    remotive: "Remotive", jobicy: "Jobicy", wwr: "We Work Remotely", himalayas: "Himalayas", workingnomads: "Working Nomads",
    mastodon: tx("ماستودون", "Mastodon"), rss: tx("أخبار قوقل", "Google News"), reddit: tx("ريديت", "Reddit"), x: tx("إكس", "X"), linkedin: tx("لينكدإن", "LinkedIn") };
  function srcName(k) { return SRC[k] || k; }

  function loadKeys() {
    api("/api/owner/os/keys").then(function (d) {
      var body = $("nosKeys"); body.textContent = "";
      var groups = d.groups || {};
      Object.keys(groups).forEach(function (gid) {
        var g = groups[gid], tr = el("tr");
        var missing = Object.keys(g.keys || {}).filter(function (k) { return !g.keys[k]; });
        tr.appendChild(el("td", "", tx(g.label, g.label_en || GROUPS[gid] || readable(gid))));
        var st = el("td"); st.appendChild(el("span", "nos-tag " + (g.ready ? "ok" : "warn"), g.ready ? tx("مربوط", "Connected") : tx("ناقص", "Missing"))); tr.appendChild(st);
        tr.appendChild(el("td", "nos-mut", g.ready ? "—" : missing.join(tx("، ", ", "))));
        body.appendChild(tr);
      });
      $("nosKeysSum").textContent = tx("المربوط: ", "Connected · ") + (d.ready_count || 0) + tx(" من ", " of ") + (d.group_count || 0) + ".";
    }).catch(function (e) { $("nosKeysSum").textContent = tx("تعذّرت قراءة حالة المفاتيح: ", "Could not load connection status. ") + e.message; });
  }

  function load() {
    return api("/api/owner/os/overview").then(function (d) {
      renderToday(d.today); renderSales(d.sales);
      renderRuns(d.runs || []); renderApprovals(d.approvals || []); renderLeads(d.leads || []); renderOppCounts(d.opportunity_counts);
      if ($("akDecisions")) $("akDecisions").textContent = String((d.approvals || []).length);
      var auto = (((d.today || {}).outreach || {}).sending || {}).auto_send;
      if ($("akAuto")) $("akAuto").textContent = auto ? tx("شغّال", "On") : tx("موقوف", "Off");
      renderDemos(d.demos || []); renderAudit(d.audit || []);
      var c = d.config || {};
      $("nosModel").textContent = c.model_ready ? tx("النماذج متصلة: الفريق يستخدم النماذج بالترتيب مع بديل تلقائي وإعادة محاولة.", "Models are connected. The team retries requests and switches to backup models automatically.") :
        tx("لا يوجد نموذج متصل: الفريق يشتغل بالقواعد الثابتة (بدون صياغة بالنموذج).", "No model is connected. The team follows its rules without generating text with a model.");
      $("nosHuntSources").textContent = tx("المصادر المفعّلة (مجانية وعامة): ", "Active public sources (free) · ") + ((c.hunter_sources || []).map(srcName).join(tx("، ", ", ")) || tx("لا شيء", "None"))
        + tx(". وتوصلنا كمان فرص من لينكدإن وإكس عن طريق البحث العام.", ". Public search can also surface leads from LinkedIn and X.");
      var running = (d.runs || []).filter(function (r) { return r.status === "running"; })[0];
      Array.prototype.forEach.call(document.querySelectorAll(".nos-role"), function (li) {
        li.classList.toggle("is-active", !!running && li.getAttribute("data-role") === "ceo");
      });
    }).catch(function () { $("nosRevenue").textContent = tx("تعذرت قراءة البيانات. اضغط تحديث للمحاولة مجدداً.", "Could not load data. Select Refresh to try again."); });
  }

  function startCycle(force, btn) {
    var msg = $("nosCycleMsg");
    btn.disabled = true;
    msg.textContent = force ? tx("بدأت دورة مع صيد الآن.", "Starting a run with a new lead search.") : tx("بدأت دورة بلا صيد إجباري.", "Starting a run without forcing a new lead search.");
    api("/api/owner/os/cycle", { method: "POST", body: JSON.stringify({ force_hunt: !!force }) }).then(function () {
      msg.textContent = tx("الدورة شغالة الحين. النتائج تطلع في «اللي سوّاه الفريق اليوم» خلال دقائق.", "The team is working. Check today’s activity in a few minutes.");
      setTimeout(load, 60000);
    }).catch(function (e) { msg.textContent = tx("ما قدرنا نشغّل الدورة: ", "Could not start the run. ") + e.message; }).then(function () { btn.disabled = false; });
  }
  $("nosRefresh").addEventListener("click", function () { load(); loadKeys(); });
  $("nosCycleNow").addEventListener("click", function () { startCycle(true, $("nosCycleNow")); });
  $("nosCycleQuiet").addEventListener("click", function () { startCycle(false, $("nosCycleQuiet")); });
  $("nosFollowups").addEventListener("click", function () {
    var b = $("nosFollowups"), msg = $("nosFollowMsg");
    b.disabled = true; msg.textContent = tx("جاري تشغيل متابعات الاستحقاق على المسار الحالي…", "Processing due follow-ups through the current channel…");
    api("/api/owner/os/sales/followups", { method: "POST", body: "{}" }).then(function (d) {
      if (d.disabled) msg.textContent = tx("الإرسال موقوف من الإعداد. ما أُرسل شيء.", "Sending is disabled. Nothing was sent.");
      else if (d.no_channel) msg.textContent = tx("ما فيه قناة بريد مفعّلة. ما أُرسل شيء.", "No email channel is enabled. Nothing was sent.");
      else msg.textContent = tx("المتابعات المستحقة: أُرسل ", "Follow-ups · Sent ") + (d.sent || 0) + tx(" · مستحق ", " · Due ") + (d.due || 0) + tx(" · موقوف ", " · Held ") + (d.held || 0) + ".";
    }).catch(function (e) { msg.textContent = tx("تعذّرت المتابعات: ", "Could not process follow-ups. ") + e.message; }).then(function () { b.disabled = false; });
  });
  // Quick actions route by their original command. Editing the field always sends the owner's own text.
  var quickCommand = null;
  $("nosCmdText").addEventListener("input", function () { quickCommand = null; });
  Array.prototype.forEach.call(document.querySelectorAll("#nos [data-cmd]"), function (btn) {
    btn.addEventListener("click", function () {
      quickCommand = btn;
      $("nosCmdText").value = tx(btn.getAttribute("data-cmd"), btn.textContent.trim());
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
    btn.disabled = true; msg.textContent = tx("الفريق بدأ… التحليل والبوت والعرض ياخذون دقيقة تقريباً.", "The team is analysing the site and preparing a bot and proposal. This usually takes about a minute.");
    api("/api/owner/os/run", { method: "POST", body: JSON.stringify(body) }).then(function () {
      f.reset(); load();
    }).catch(function (e) { msg.textContent = tx("ما قدرنا نبدأ: ", "Could not start. ") + e.message; }).then(function () { btn.disabled = false; });
  });
  $("nosHunt").addEventListener("click", function () {
    var b = $("nosHunt"), msg = $("nosHuntMsg");
    b.disabled = true; msg.textContent = tx("الصيّاد يبحث في المصادر العامة…", "Searching public sources for leads…");
    api("/api/owner/os/hunt", { method: "POST" }).then(function (r) {
      msg.textContent = tx("خلص: ", "Found ") + r.new + tx(" فرصة جديدة، منها ", " new opportunities, including ") + (r.qualified || []).length + tx(" مؤهلة. (مكرر: ", " qualified (duplicates ") + r.skipped_duplicates + ")";
      load();
    }).catch(function (e) { msg.textContent = tx("تعذّر الصيد الآن: ", "Could not search now. ") + e.message; }).then(function () { b.disabled = false; });
  });
  // ---- owner command box: one request in, one complete answer out
  var NUM = new Intl.NumberFormat(numberLocale, {maximumFractionDigits: 0});
  function renderTarget(tp) {
    var box = $("nosTarget"); if (!box || !tp) return;
    box.textContent = "";
    box.appendChild(el("div", "nos-item", tx("الهدف ", "Target ") + NUM.format((tp.target_halalas || 0) / 100) + tx(" ر.س · المحقق آخر 24 ساعة ", " SAR · Last 24 hours ")
      + NUM.format((tp.net_halalas || 0) / 100) + tx(" ر.س · المتبقي ", " SAR · Remaining ") + NUM.format((tp.remaining_halalas || 0) / 100) + tx(" ر.س", " SAR")));
    if (tp.remaining_halalas > 0) (tp.per_plan || []).forEach(function (r) {
      box.appendChild(el("div", "nos-item", tx("باقة ", "Plan · ") + tx(r.name, r.name_en || planName(r.name)) + tx(": ", " · ") + r.deals_needed + tx(" صفقة تقفل الفجوة (أول فاتورة ", " deals needed to reach the target (first invoice ")
        + NUM.format(r.first_invoice_halalas / 100) + tx(" ر.س)", " SAR)")));
    });
  }
  function renderAnswer(d) {
    var out = $("nosCmdOut"); out.textContent = "";
    out.appendChild(el("h3", "nos-h3", (commandTitle(d) || tx("جواب الفريق", "Team response")) + " · " + intentLabel(d)));
    var ag = el("div", "nos-agents");
    (d.agents || []).forEach(function (a) { ag.appendChild(el("span", "", tx(a.name_ar, a.name_en || ROLE[a.key] || readable(a.key)))); });
    out.appendChild(ag);
    if (d.answer) out.appendChild(el("div", "nos-ans", tx(d.answer, d.answer_en || d.answer)));
    if ((d.items || []).length) {
      var ul = el("ul"); d.items.forEach(function (i) { ul.appendChild(el("li", "", i)); }); out.appendChild(ul);
    }
    (d.links || []).forEach(function (l) { var p = el("p"); p.appendChild(link(l.url, tx(l.label, l.label_en || l.label))); out.appendChild(p); });
    var q = d.quality || {};
    out.appendChild(el("p", "nos-mut", q.passed === false ? tx("الناقد عنده ملاحظات: ", "Review issues · ") + (q.issues || []).join(tx("، ", ", ")) : tx("مرّ على الناقد ✓", "Passed review ✓")));
    if (d.run_id) pollRun(d.run_id, out);
  }
  function pollRun(id, out) {
    var line = el("p", "nos-mut", tx("جارٍ تجهيز العرض…", "Preparing proposal…")); out.appendChild(line);
    var tries = 0;
    var tick = function () {
      api("/api/owner/os/runs/" + encodeURIComponent(id)).then(function (r) {
        var s = r.summary || r;
        if (s.proposal_path) { line.textContent = ""; line.appendChild(link(s.proposal_path, tx("افتح العرض (", "Open proposal (") + (runStatus(s) || "") + ")")); return; }
        if (s.status === "failed") { line.textContent = tx("تعذّر العرض: ", "Proposal unavailable. ") + errorText(s.error || ""); return; }
        if (++tries < 60) setTimeout(tick, 5000);
      }).catch(function () { if (++tries < 60) setTimeout(tick, 8000); });
    };
    setTimeout(tick, 4000);
  }
  function loadHistory() {
    api("/api/owner/os/commands").then(function (d) {
      var h = $("nosCmdHist"); h.textContent = "";
      (d.history || []).forEach(function (r) { h.appendChild(el("div", "nos-item", intentLabel(r) + " — " + (r.text || "") + " → " + (commandTitle(r) || ""))); });
      $("nosPlatform").textContent = (d.platform || {}).configured ? tx("منصة الربط الخارجية موصولة وتشتغل من هنا.", "The external platform is connected.") :
        tx("منصة الربط الخارجية (اختيارية) غير موصولة؛ الفريق كله يشتغل من هنا بدونها.", "The optional external platform is disconnected. The team can still work here.");
    }).catch(function () {});
  }
  $("nosMemoryForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var text = $("nosMemoryText").value.trim(), msg = $("nosMemoryMsg");
    if (text.length < 3) return;
    api("/api/owner/os/memory", { method: "POST", body: JSON.stringify({ lesson: text, role: "owner" }) }).then(function () {
      msg.textContent = tx("انحفظ الدرس.", "Lesson saved.");
      $("nosMemoryText").value = "";
    }).catch(function (e) { msg.textContent = tx("ما انحفظ: ", "Could not save. ") + e.message; });
  });
  $("nosEventForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var amount = $("nosEventAmount").value, msg = $("nosEventMsg");
    var body = { email: $("nosEventEmail").value.trim(), kind: $("nosEventKind").value, note: $("nosEventNote").value.trim() };
    if (amount !== "") body.amount_sar = Number(amount);
    api("/api/owner/os/sales/event", { method: "POST", body: JSON.stringify(body) }).then(function () {
      msg.textContent = tx("انسجل الحدث.", "Event recorded.");
      load();
    }).catch(function (e) { msg.textContent = tx("ما انسجل: ", "Could not record. ") + e.message; });
  });
  $("nosLeadForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var msg = $("nosLeadMsg");
    var lead = { email: $("nosLeadEmail").value.trim(), company: $("nosLeadCompany").value.trim(),
      sector: $("nosLeadSector").value, variant: $("nosLeadVariant").value, step: 1, via: "gmail" };
    api("/api/owner/os/sales/leads", { method: "POST", body: JSON.stringify({ leads: [lead] }) }).then(function (d) {
      msg.textContent = tx("انسجل ", "Recorded ") + (d.recorded || 0) + ".";
      load();
    }).catch(function (e) { msg.textContent = tx("ما انسجل: ", "Could not record. ") + e.message; });
  });
  $("nosIngestForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var msg = $("nosIngestMsg"), btn = $("nosIngestBtn");
    btn.disabled = true;
    var item = { id: $("nosIngestId").value.trim(), url: $("nosIngestUrl").value.trim(),
      title: $("nosIngestTitle").value.trim(), text: $("nosIngestText").value.trim() };
    api("/api/owner/os/ingest", { method: "POST", body: JSON.stringify({ source: $("nosIngestSource").value, items: [item] }) })
      .then(function (d) {
        msg.textContent = tx("جديد ", "New ") + (d.new || 0) + tx(" · مؤهّل ", " · Qualified ") + (d.qualified || 0) + tx(" · مكرر ", " · Duplicates ") + (d.duplicates || 0) + ".";
        load();
      }).catch(function (e) { msg.textContent = tx("ما انسجل: ", "Could not record. ") + e.message; }).then(function () { btn.disabled = false; });
  });
  $("nosCmdForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var t = $("nosCmdText").value.trim(), b = $("nosCmdGo"); if (!t) return;
    if (english && quickCommand && t === quickCommand.textContent.trim()) t = quickCommand.getAttribute("data-cmd");
    b.disabled = true; $("nosCmdOut").textContent = tx("المدير التنفيذي يوزّع الطلب على الفريق…", "The CEO is assigning your request to the team…");
    api("/api/owner/os/command", { method: "POST", body: JSON.stringify({ text: t }) }).then(function (d) {
      renderAnswer(d); loadHistory();
    }).catch(function (e) { $("nosCmdOut").textContent = tx("ما قدرنا ننفذ الطلب: ", "Could not process your request. ") + e.message; }).then(function () { b.disabled = false; });
  });
  loadHistory();
  loadKeys();
  load();
  var autoBtn = $("nosAutoToggle");
  if (autoBtn) autoBtn.addEventListener("click", function () {
    var pause = autoBtn.dataset.paused !== "1";
    autoBtn.disabled = true;
    api("/api/owner/os/outreach-auto", { method: "POST", body: JSON.stringify({ paused: pause }) }).then(function () {
      $("nosAutoMsg").textContent = pause ? tx("تم إيقاف الإرسال التلقائي.", "Automatic sending paused.") : tx("تم تشغيل الإرسال التلقائي.", "Automatic sending resumed.");
      load();
    }).catch(function (e) { $("nosAutoMsg").textContent = e.message; }).then(function () { autoBtn.disabled = false; });
  });
})();
