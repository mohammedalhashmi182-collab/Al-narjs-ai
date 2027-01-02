/* Al-Narjis owner studio: overview, team of seven, client prep and messaging.
   Every value from the API is written with textContent. This script
   never sends by itself: channels in automatic mode reply on the server, and the
   messages shown here are the ones that were held or added by hand. */
(function () {
  'use strict';
  var DATA = {};
  try { DATA = JSON.parse(document.getElementById('studioData').textContent); } catch (e) {}
  var AR = (document.documentElement.lang || 'ar') !== 'en';
  var T = function (ar, en) { return AR ? ar : en; };
  var STATUS = DATA.statuses || {};
  var ROLES = DATA.roles || {};

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function api(url, body) {
    var opts = { credentials: 'same-origin', headers: { 'Accept': 'application/json' } };
    if (body !== undefined) { opts.method = 'POST'; opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch(url, opts).then(function (r) {
      if (r.status === 401) { location.href = '/login'; throw new Error('auth'); }
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { var e = new Error('http ' + r.status); e.detail = (j && typeof j.detail === 'string') ? j.detail : ''; throw e; });
      return r.json();
    });
  }
  function say(text) { var m = $('actionMsg'); if (m) m.textContent = text; }
  function fmt(n) { return Number(n || 0).toLocaleString('en'); }

  // ---------------------------------------------------------------- overview
  function loadStats() {
    var set = function (k, v) { var n = document.querySelector('[data-stat="' + k + '"]'); if (n) n.textContent = v; };
    api('/api/acquisition/overview').then(function (o) {
      var by = (o.totals && o.totals.by_status) || {};
      set('total', fmt(o.totals && o.totals.total_leads));
      set('due', fmt(o.today && o.today.followups_due));
      set('warm', fmt((by.REPLIED || 0) + (by.INTERESTED || 0)));
    }).catch(function () {});
    api('/api/owner/overview').then(function (o) {
      set('revenue', fmt(o.payments && o.payments.revenue_sar));
    }).catch(function () {});
  }

  // ---------------------------------------------------------------- team
  document.querySelectorAll('[data-copy-prompt]').forEach(function (b) {
    b.addEventListener('click', function () {
      var src = $('prompt-' + b.getAttribute('data-copy-prompt'));
      if (!src) return;
      var done = function () { var t = b.textContent; b.textContent = T('تم النسخ', 'Copied'); setTimeout(function () { b.textContent = t; }, 1500); };
      if (navigator.clipboard) navigator.clipboard.writeText(src.value).then(done, function () {}); else { src.hidden = false; src.select(); document.execCommand('copy'); src.hidden = true; done(); }
    });
  });

  // ---------------------------------------------------------------- clients
  var state = { filter: 'all', segment: '', q: '', leads: [], current: null, detail: null, channel: null, lang: AR ? 'ar' : 'en', variant: null };
  var list = $('clientList');

  function pill(text, strong) {
    return el('span', 'inline-flex items-center px-3 py-1 rounded-full text-[10px] tracking-widest ' + (strong ? 'bg-[#111] text-white' : 'text-black/45 bg-black/[0.04]'), text);
  }

  function loadLeads() {
    var qs = ['limit=200'];
    if (state.filter === 'due') qs.push('due=true');
    else if (state.filter !== 'all') qs.push('status=' + encodeURIComponent(state.filter));
    if (state.segment) qs.push('segment=' + encodeURIComponent(state.segment));
    if (state.q) qs.push('q=' + encodeURIComponent(state.q));
    api('/api/acquisition/leads?' + qs.join('&')).then(function (r) {
      state.leads = r.leads || [];
      renderList();
    }).catch(function () { list.textContent = ''; list.appendChild(el('p', 'text-xs text-black/40 p-3', T('تعذّر تحميل العملاء.', 'Could not load clients.'))); });
  }

  function renderList() {
    list.textContent = '';
    $('clientEmpty').hidden = state.leads.length > 0;
    state.leads.forEach(function (l) {
      var b = el('button', 'w-full text-start rounded-xl border px-4 py-3 transition-all duration-200 ' + (state.current === l.id ? 'border-black/25 bg-black/[0.04]' : 'border-black/[0.06] hover:border-black/15 hover:bg-[#fafaf8]'));
      b.type = 'button';
      b.setAttribute('aria-current', state.current === l.id ? 'true' : 'false');
      var top = el('div', 'flex items-center justify-between gap-2');
      top.appendChild(el('span', 'text-sm font-light truncate', l.company_name || l.contact_name || '—'));
      top.appendChild(el('span', 'text-[10px] text-black/35 shrink-0', STATUS[l.lead_status] || l.lead_status || ''));
      b.appendChild(top);
      var sub = el('div', 'mt-1 flex items-center gap-2 text-[11px] text-black/35');
      sub.appendChild(el('span', null, l.segment_label || ''));
      if (l.system && DATA.systems && DATA.systems[l.system]) sub.appendChild(el('span', null, '· ' + DATA.systems[l.system][AR ? 'ar' : 'en']));
      if (l.next_action_due) sub.appendChild(el('span', 'ms-auto w-1.5 h-1.5 rounded-full bg-black/40'));
      b.appendChild(sub);
      b.addEventListener('click', function () { openLead(l.id); });
      list.appendChild(b);
    });
  }

  function openLead(id) {
    state.current = id; state.variant = null; state.channel = null;
    state.detail = null;
    $('clientPanel').hidden = true;
    renderList();
    say('');
    api('/api/acquisition/leads/' + encodeURIComponent(id)).then(function (d) {
      if (state.current !== id) return;
      state.detail = d;
      $('clientPlaceholder').hidden = true;
      $('clientPanel').hidden = false;
      renderProfile(d.lead);
      renderEvents(d.events || []);
      var v = d.suggested_variant;
      setVariant(v, d.draft && d.draft.lang === state.lang ? d.draft : null);
      loadPrep();
      loadBrand(id);
      if (window.matchMedia('(max-width: 1023px)').matches) $('clientPanel').scrollIntoView({ block: 'start' });
    }).catch(function () { say(T('تعذّر فتح العميل.', 'Could not open this client.')); });
  }

  function renderProfile(l) {
    $('cName').textContent = l.company_name || l.contact_name || '—';
    var parts = [];
    if (l.contact_name && l.contact_name !== l.company_name) parts.push(l.contact_name);
    if (l.phone) parts.push(l.phone);
    if (l.email) parts.push(l.email);
    $('cContact').textContent = parts.join(' · ');
    var pills = $('cPills'); pills.textContent = '';
    pills.appendChild(pill(STATUS[l.lead_status] || l.lead_status, true));
    if (l.priority) pills.appendChild(pill(T('أولوية ', 'Priority ') + l.priority));
    if (l.historical_customer) pills.appendChild(pill(T('عميل سابق', 'Past client')));
    if (l.quotation_without_purchase) pills.appendChild(pill(T('عرض سعر بلا شراء', 'Quote, no purchase')));
    $('cSegment').value = l.segment || 'unknown';
    $('cSystem').value = l.system || 'none';
    $('cSaved').hidden = true;
    updateLinks();
  }

  function renderEvents(events) {
    var box = $('cEvents'); box.textContent = '';
    if (!events.length) { box.appendChild(el('p', 'text-xs text-black/35', T('لا يوجد سجل بعد.', 'No history yet.'))); return; }
    events.slice(0, 20).forEach(function (e) {
      var row = el('div', 'flex items-start gap-3 px-3 py-2.5 rounded-lg bg-black/[0.02] border border-black/[0.04]');
      var when = e.created_at ? new Date(e.created_at) : null;
      row.appendChild(el('span', 'text-[10px] text-black/25 font-mono min-w-[84px]', when ? when.toLocaleDateString('en-GB') + ' ' + when.toTimeString().slice(0, 5) : ''));
      var t = el('span', 'text-[11px] text-black/55 flex-1');
      t.textContent = (DATA.events && DATA.events[e.event_type]) || e.event_type || '';
      if (e.note) t.textContent += ' — ' + e.note;
      row.appendChild(t);
      if (e.channel) row.appendChild(el('span', 'text-[10px] text-black/30', e.channel));
      box.appendChild(row);
    });
  }

  // ---------------------------------------------------------------- prep kit
  function loadPrep() {
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/prep').then(function (r) { renderPrep(r.kit); }).catch(function () {});
  }
  function doneKey() { return 'narjis-prep:' + state.current; }
  function getDone() { try { return JSON.parse(localStorage.getItem(doneKey()) || '[]'); } catch (e) { return []; } }
  function setDone(arr) { try { localStorage.setItem(doneKey(), JSON.stringify(arr)); } catch (e) {} }

  function renderPrep(k) {
    $('prepValue').textContent = T('ما يتولاه الفريق لهذا النوع: ', 'What the team covers for this type: ') + (AR ? k.value_ar : k.value_en) + '.';
    $('prepPlan').textContent = AR ? k.plan.name_ar : k.plan.name_en;
    $('prepPrice').textContent = T(fmt(k.plan.price) + ' ر.س شهريًا · ' + k.plan.agents + ' وكلاء', 'SAR ' + fmt(k.plan.price) + '/mo · ' + k.plan.agents + ' agents');
    var ask = $('prepAsk'); ask.textContent = '';
    k.ask.forEach(function (a) {
      var li = el('li', 'flex items-start gap-3 text-sm text-black/55');
      li.appendChild(el('span', 'mt-2 w-1 h-1 rounded-full bg-black/25 shrink-0'));
      li.appendChild(el('span', null, AR ? a.ar : a.en));
      ask.appendChild(li);
    });
    var done = getDone();
    var ol = $('prepSteps'); ol.textContent = '';
    k.steps.forEach(function (s, i) {
      var id = 'step-' + i;
      var li = el('li', 'flex items-start gap-3 px-3 py-2.5 rounded-lg bg-black/[0.02] border border-black/[0.04]');
      var cb = document.createElement('input'); cb.type = 'checkbox'; cb.id = id; cb.className = 'mt-1 accent-[#111]';
      cb.checked = done.indexOf(i) !== -1;
      cb.addEventListener('change', function () {
        var d = getDone().filter(function (x) { return x !== i; });
        if (cb.checked) d.push(i);
        setDone(d); progress(k.steps.length);
      });
      var lab = el('label', 'flex-1 min-w-0'); lab.htmlFor = id;
      var role = ROLES[s.role] || {};
      lab.appendChild(el('span', 'block text-[10px] text-black/35 tracking-widest', (role.code ? role.code + ' · ' : '') + (AR ? role.ar : role.en || '')));
      lab.appendChild(el('span', 'block text-[13px] text-black/65 leading-relaxed', AR ? s.ar : s.en));
      li.appendChild(cb); li.appendChild(lab);
      ol.appendChild(li);
    });
    progress(k.steps.length);
  }
  function progress(total) {
    $('prepProgress').textContent = T(getDone().length + ' من ' + total + ' جاهز', getDone().length + ' of ' + total + ' ready');
  }

  function saveProfile() {
    var body = { system: $('cSystem').value, segment: $('cSegment').value };
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/profile', body).then(function (r) {
      $('cSaved').hidden = false;
      var i = state.leads.findIndex(function (l) { return l.id === r.lead.id; });
      if (i !== -1) state.leads[i] = r.lead;
      renderList();
      loadPrep();
      if (state.variant) setVariant(state.variant);
    }).catch(function () { say(T('تعذّر الحفظ.', 'Could not save.')); });
  }
  $('cSystem').addEventListener('change', saveProfile);
  $('cSegment').addEventListener('change', saveProfile);

  // ---------------------------------------------------------------- compose & send
  var body = $('msgBody');
  var gmail = el('a', $('sendMail').className, T('تجهيز في Gmail', 'Compose in Gmail'));
  gmail.id = 'sendGmail'; gmail.target = '_blank'; gmail.rel = 'noopener noreferrer';
  var inbox = el('a', $('sendMail').className, T('البحث عن الردود', 'Find replies in Gmail'));
  inbox.id = 'findGmail'; inbox.target = '_blank'; inbox.rel = 'noopener noreferrer';
  $('sendMail').after(inbox, gmail);
  function updateLinks() {
    var d = state.detail; if (!d) return;
    var text = body.value || '';
    var stopped = d.stopping || d.lead.opt_out || d.lead.lead_status === 'DO_NOT_CONTACT';
    var ready = !body.readOnly && !stopped;
    var mobile = ready && d.lead.whatsapp_allowed === true && d.draft && d.draft.lead_mobile;
    var wa = $('sendWa');
    if (mobile && /^\+?[1-9]\d{7,14}$/.test(mobile)) { wa.href = 'https://api.whatsapp.com/send?phone=' + String(mobile).replace(/^\+/, '') + '&text=' + encodeURIComponent(text); wa.setAttribute('aria-disabled', 'false'); }
    else { wa.href = '#send'; wa.setAttribute('aria-disabled', 'true'); }
    var mail = $('sendMail');
    var address = String(d.lead.email || '').trim();
    if (!/^[^\s<>,;@"()]+@[^\s<>,;@"()]+\.[^\s<>,;@"()]+$/.test(address)) address = '';
    // Open only the owner's inbox. A search is never evidence that a contact has replied.
    inbox.hidden = !address;
    if (address) inbox.href = 'https://mail.google.com/mail/u/?authuser=alnarjisai%40gmail.com#search/'
      + encodeURIComponent('from:"' + address + '"');
    else inbox.removeAttribute('href');
    var recipient = ready && d.lead.email_allowed === true && address;
    if (recipient) {
      var subject = encodeURIComponent(T('فريق النرجس للذكاء الاصطناعي', 'Al-Narjis AI team'));
      var content = '&body=' + encodeURIComponent(text);
      mail.href = 'mailto:' + encodeURIComponent(recipient) + '?subject=' + subject + content;
      gmail.href = 'https://mail.google.com/mail/?authuser=AlNarjisai%40gmail.com&view=cm&fs=1&to='
        + encodeURIComponent(recipient) + '&su=' + subject + content;
    } else { mail.href = gmail.href = '#send'; }
    [mail, gmail].forEach(function (a) { a.setAttribute('aria-disabled', recipient ? 'false' : 'true'); });
    $('queueWa').disabled = wa.getAttribute('aria-disabled') === 'true';
    $('queueMail').disabled = !recipient;
    var selected = state.channel === 'whatsapp' ? !$('queueWa').disabled :
      state.channel === 'email' && !!recipient;
    if (!selected) state.channel = null;
    $('markSent').disabled = !selected || !!d.logging;
    $('markDnc').disabled = !!stopped;
    document.querySelectorAll('[data-followup]').forEach(function (b) { b.disabled = !!stopped; });
  }
  body.addEventListener('input', updateLinks);

  var draftVersion = 0;
  function setVariant(v, draft) {
    var version = ++draftVersion, lead = state.current;
    state.variant = v;
    document.querySelectorAll('#msgVariants [data-variant]').forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-variant') === v ? 'true' : 'false'); });
    body.readOnly = false;
    if (draft || !v || !lead) { body.value = (draft && draft.message) || ''; updateLinks(); return; }
    body.value = T('جاري التجهيز…', 'Drafting…');
    body.readOnly = true;
    updateLinks();
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/message', { variant: v, lang: state.lang }).then(function (r) {
      if (version !== draftVersion || lead !== state.current) return;
      body.readOnly = false;
      body.value = (r.draft && r.draft.message) || '';
      if (state.detail && r.draft) state.detail.draft = Object.assign({}, state.detail.draft || {}, r.draft);
      updateLinks();
    }).catch(function () {
      if (version !== draftVersion || lead !== state.current) return;
      body.readOnly = false; body.value = ''; updateLinks();
      say(T('تعذّر تجهيز المسودة.', 'Could not draft the message.'));
    });
  }
  document.querySelectorAll('#msgVariants [data-variant]').forEach(function (b) { b.addEventListener('click', function () { setVariant(b.getAttribute('data-variant')); }); });
  document.querySelectorAll('#msgLang [data-lang]').forEach(function (b) {
    b.addEventListener('click', function () {
      state.lang = b.getAttribute('data-lang');
      document.querySelectorAll('#msgLang [data-lang]').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
      if (state.variant) setVariant(state.variant);
    });
  });
  $('sendWa').addEventListener('click', function (e) {
    if (this.getAttribute('aria-disabled') === 'true') { e.preventDefault(); return; }
    state.channel = 'whatsapp';
    updateLinks();
    say(T('بعد الإرسال من واتساب، اضغط «سجّل: تم الإرسال».', 'After sending in WhatsApp, press "Log: sent".'));
  });
  [$('sendMail'), gmail].forEach(function (a) {
    a.addEventListener('click', function (e) {
      if (a.getAttribute('aria-disabled') === 'true') { e.preventDefault(); return; }
      state.channel = 'email';
      updateLinks();
      say(T('بعد الإرسال من بريدك، اضغط «سجّل: تم الإرسال».', 'After sending the email, press "Log: sent".'));
    });
  });
  $('sendCopy').addEventListener('click', function () {
    var ok = function () { say(T('تم نسخ الرسالة.', 'Message copied.')); };
    if (navigator.clipboard) navigator.clipboard.writeText(body.value).then(ok, function () {}); else { body.select(); document.execCommand('copy'); ok(); }
  });

  function refreshCurrent(msg) {
    say(msg);
    var id = state.current, detail = state.detail;
    if (!detail) return;
    var version = detail.refresh = (detail.refresh || 0) + 1;
    api('/api/acquisition/leads/' + encodeURIComponent(id)).then(function (d) {
      if (state.detail !== detail || detail.refresh !== version) return;
      if (detail.lead.email !== d.lead.email || (detail.draft || {}).lead_mobile !== (d.draft || {}).lead_mobile) state.channel = null;
      detail.draft = d.draft;
      state.detail.lead = d.lead; state.detail.events = d.events;
      renderProfile(d.lead); renderEvents(d.events || []);
      var i = state.leads.findIndex(function (l) { return l.id === id; });
      if (i !== -1) state.leads[i] = d.lead;
      renderList(); loadStats();
    }).catch(function () {});
  }
  $('markSent').addEventListener('click', function () {
    var detail = state.detail;
    if (!detail || !state.channel || this.disabled || detail.logging) return;
    detail.logging = true;
    updateLinks();
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/status', { status: 'CONTACTED', channel: state.channel, note: state.variant ? (DATA.variants || {})[state.variant] : null })
      .then(function () {
        if (state.detail !== detail) return;
        state.channel = null;
        refreshCurrent(T('سُجّل الإرسال.', 'Logged as sent.'));
      })
      .catch(function () {
        if (state.detail !== detail) return;
        state.channel = null;
        refreshCurrent(T('تعذّر تأكيد التسجيل. راجع السجل قبل إعادة المحاولة.', 'Log unconfirmed. Check the history before retrying.'));
      })
      .finally(function () {
        detail.logging = false;
        if (state.detail === detail) updateLinks();
      });
  });
  document.querySelectorAll('[data-followup]').forEach(function (b) {
    b.addEventListener('click', function () {
      if (!state.current) return;
      var days = +b.getAttribute('data-followup');
      api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/followup', { days: days })
        .then(function () { refreshCurrent(T('جُدولت المتابعة.', 'Follow-up scheduled.')); })
        .catch(function () { say(T('تعذّرت الجدولة.', 'Could not schedule.')); });
    });
  });
  $('markDnc').addEventListener('click', function () {
    var detail = state.detail;
    if (!detail || this.disabled) return;
    if (!window.confirm(T('إيقاف التواصل مع هذا العميل نهائيًا؟', 'Stop contacting this client?'))) return;
    // Keep actions disabled even when the confirmation or the refresh is lost.
    detail.stopping = true;
    updateLinks();
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/do-not-contact', {})
      .then(function () {
        if (state.detail !== detail) return;
        detail.lead.lead_status = 'DO_NOT_CONTACT';
        renderProfile(detail.lead);
        refreshCurrent(T('لن يظهر للتواصل بعد الآن.', 'Marked do-not-contact.'));
      })
      .catch(function () {
        if (state.detail === detail) say(T('تعذّر تأكيد الحفظ. أعد فتح العميل للتحقق.', 'Save unconfirmed. Reopen this client to check.'));
      });
  });
  $('noteForm').addEventListener('submit', function (e) {
    e.preventDefault();
    var t = $('noteText').value.trim(); if (!t || !state.current) return;
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/note', { note: t })
      .then(function () { $('noteText').value = ''; refreshCurrent(T('حُفظت الملاحظة.', 'Note saved.')); })
      .catch(function () { say(T('تعذّر الحفظ.', 'Could not save.')); });
  });

  // ---------------------------------------------------------------- filters
  document.querySelectorAll('#clientFilters [data-filter]').forEach(function (b) {
    b.addEventListener('click', function () {
      state.filter = b.getAttribute('data-filter');
      document.querySelectorAll('#clientFilters [data-filter]').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
      loadLeads();
    });
  });
  $('clientSegment').addEventListener('change', function () { state.segment = this.value; loadLeads(); });
  var qTimer;
  $('clientSearch').addEventListener('input', function () { var v = this.value.trim(); clearTimeout(qTimer); qTimer = setTimeout(function () { state.q = v; loadLeads(); }, 250); });

  // Glow follows the cursor on cards, as on the homepage.
  document.addEventListener('pointermove', function (e) {
    var card = e.target.closest && e.target.closest('.group'); if (!card) return;
    var r = card.getBoundingClientRect();
    card.style.setProperty('--mouse-x', (e.clientX - r.left) + 'px');
    card.style.setProperty('--mouse-y', (e.clientY - r.top) + 'px');
  }, { passive: true });

  // ---------------------------------------------------------------- command center
  var cmdForm = $('cmdForm');
  if (cmdForm) {
    var stepsBox = $('cmdSteps');
    var nodes = {};
    var runLead = null;
    var STEP_STATE = { wait: T('بالانتظار', 'Waiting'), work: T('يشتغل…', 'Working…'), done: T('سلّم', 'Handed off'), fail: T('تعذّر', 'Failed'), review: T('راجع', 'Reviewed') };

    function qualityLabel(verdict) {
      if (verdict === 'approved') return T('الجودة: معتمد', 'Quality: approved');
      if (verdict === 'needs_changes') return T('الجودة: يحتاج تعديل', 'Quality: needs changes');
      return T('لم يثبت اعتماد الجودة', 'Quality approval unconfirmed');
    }

    function stepNode(role, code, name) {
      if (nodes[role]) return nodes[role];
      var li = el('li', 'rounded-xl border border-black/[0.06] bg-[#faf9f7] px-4 py-3');
      var head = el('div', 'flex items-center gap-3');
      var dot = el('span', 'w-2 h-2 rounded-full bg-black/15 shrink-0');
      head.appendChild(dot);
      var who = el('span', 'text-sm font-light flex-1 min-w-0');
      var codeEl = el('span', 'font-pixel text-[10px] text-black/35 me-2', code || ''); codeEl.dir = 'ltr';
      who.appendChild(codeEl); who.appendChild(document.createTextNode(name || role));
      head.appendChild(who);
      var st = el('span', 'text-[10px] text-black/40', STEP_STATE.wait);
      head.appendChild(st);
      li.appendChild(head);
      var task = el('p', 'mt-2 text-[12px] text-black/45 leading-relaxed'); task.hidden = true; li.appendChild(task);
      var from = el('p', 'mt-1 text-[11px] text-black/35'); from.hidden = true; li.appendChild(from);
      var det = document.createElement('details'); det.className = 'mt-2'; det.hidden = true;
      var sum = el('summary', 'text-[11px] text-black/50 cursor-pointer', T('عرض العمل', 'Show work'));
      var out = el('div', 'mt-2 text-[13px] text-black/70 leading-relaxed whitespace-pre-line');
      det.appendChild(sum); det.appendChild(out); li.appendChild(det);
      stepsBox.appendChild(li);
      nodes[role] = { li: li, dot: dot, st: st, task: task, from: from, det: det, out: out };
      return nodes[role];
    }
    function setState(n, state) {
      n.st.textContent = STEP_STATE[state];
      n.dot.className = 'w-2 h-2 rounded-full shrink-0 ' + (state === 'work' ? 'bg-emerald-500 animate-pulse' : state === 'done' || state === 'review' ? 'bg-black/60' : state === 'fail' ? 'bg-red-500' : 'bg-black/15');
    }
    function handle(ev) {
      var n;
      if (ev.type === 'clarify') { showClarify($('cmdText').value.trim(), ev.questions || []); return; }
      if (ev.type === 'run' && $('cmdStatus').textContent) $('cmdStatus').textContent = T('المدير يوزّع المهام…', 'The director is assigning tasks…');
      if (ev.type === 'plan') {
        (ev.tasks || []).forEach(function (t) { var x = stepNode(t.role, t.code, t.name); x.task.hidden = false; x.task.textContent = T('المهمة: ', 'Task: ') + t.task; });
        return;
      }
      if (ev.type === 'member_start') {
        n = stepNode(ev.role, ev.code, ev.name); setState(n, 'work');
        if (ev.task) { n.task.hidden = false; n.task.textContent = T('المهمة: ', 'Task: ') + ev.task; }
        if (ev.from && ev.from.length) { n.from.hidden = false; n.from.textContent = T('استلم من: ', 'Received from: ') + ev.from.join(T('، ', ', ')); }
        $('cmdStatus').textContent = (ev.name || '') + ' ' + T('يشتغل الآن…', 'is working…');
        return;
      }
      if (ev.type === 'member_done' || ev.type === 'review') {
        n = stepNode(ev.role, ev.code, ev.name);
        setState(n, ev.failed || !ev.text ? 'fail' : (ev.type === 'review' ? 'review' : 'done'));
        if (ev.text) { n.det.hidden = false; n.out.textContent = ev.text; if (ev.type === 'review') n.det.open = true; }
        if (ev.text && ev.type === 'member_done' && runLead && !n.queued) {
          n.queued = true;
          var qb = el('button', 'mt-2 text-[11px] px-3 py-2 rounded-xl border border-black/10 text-black/60 hover:text-black hover:border-black/25', T('أضفها للرسائل', 'Add to messages'));
          qb.type = 'button';
          var leadFor = runLead, textFor = ev.text;
          qb.addEventListener('click', function () {
            qb.disabled = true;
            api('/api/acquisition/leads/' + encodeURIComponent(leadFor) + '/queue', { text: textFor.slice(0, 4000), channel: 'whatsapp' }).then(function () {
              qb.textContent = T('أُضيفت للرسائل.', 'Added to messages.');
              if (window.narjisLoadQueue) window.narjisLoadQueue();
            }).catch(function (e) { qb.disabled = false; qb.textContent = /409/.test(e.message) ? T('العميل طلب عدم التواصل.', 'This client opted out.') : T('تعذّرت الإضافة.', 'Could not add.'); });
          });
          n.li.appendChild(qb);
        }
        if (ev.type === 'review') $('cmdVerdict').textContent = qualityLabel(ev.verdict);
        return;
      }
      if (ev.type === 'final') {
        $('cmdFinal').hidden = !ev.text; $('cmdFinalText').textContent = ev.text || '';
        $('cmdStatus').textContent = ev.text ? T('اكتمل. راجع الملخص قبل أي خطوة.', 'Done. Review the brief before acting.') : T('تعذّر الملخص النهائي.', 'The final brief failed.');
        return;
      }
      if (ev.type === 'unavailable') { $('cmdStatus').textContent = T('نموذج الذكاء غير متاح الآن، فلم يشتغل أحد. جرّب لاحقًا.', 'The AI model is unavailable, so no one ran. Try later.'); return; }
      if (ev.type === 'error') { $('cmdStatus').textContent = T('الأمر قصير جدًا.', 'The command is too short.'); }
    }

    function selectedMembers() {
      return Array.prototype.map.call(document.querySelectorAll('#cmdMembers input:checked'), function (i) { return i.value; });
    }
    function syncLead() {
      var name = state.detail && state.detail.lead ? (state.detail.lead.company_name || state.detail.lead.contact_name || '') : '';
      $('cmdLeadName').textContent = name ? '— ' + name : T('— لا يوجد عميل مفتوح', '— no client open');
      $('cmdUseLead').disabled = !name;
      if (!name) $('cmdUseLead').checked = false;
    }
    setInterval(syncLead, 1500); syncLead();

    // The request converter may ask a few questions first; the owner answers
    // them together (or skips) and the same command runs with the answers.
    function showClarify(text, questions) {
      stepsBox.textContent = '';
      var li = el('li', 'rounded-xl border border-black/[0.08] bg-[#F0EEE8] px-5 py-4');
      li.appendChild(el('p', 'text-sm text-black/80', T('قبل ما يبدأ الفريق، عندي أسئلة سريعة عشان يطلع الشغل مضبوط:', 'Before the team starts, a few quick questions so the work lands right:')));
      var ol = el('ol', 'mt-3 space-y-1.5 list-decimal ps-5 text-sm text-black/70');
      questions.forEach(function (q) { ol.appendChild(el('li', '', q)); });
      li.appendChild(ol);
      var lab = el('label', 'block mt-4 text-[11px] text-black/45', T('إجاباتك (كلها مع بعض، بأسلوبك)', 'Your answers (all together, in your own words)'));
      var ta = el('textarea', 'mt-1.5 w-full bg-white border border-black/[0.08] rounded-xl px-4 py-3 text-sm leading-relaxed focus:outline-none focus:border-black/25');
      ta.rows = 3; ta.maxLength = 2000; ta.id = 'cmdAnswers'; lab.htmlFor = ta.id;
      li.appendChild(lab); li.appendChild(ta);
      var row = el('div', 'mt-3 flex flex-wrap gap-2');
      var go = el('button', 'px-5 py-2.5 bg-[#111] text-white text-sm rounded-xl hover:bg-[#333] transition-colors', T('أرسل الإجابات وشغّل', 'Answer and run'));
      var skip = el('button', 'px-4 py-2.5 border border-black/10 text-black/60 text-sm rounded-xl hover:text-black', T('شغّل بدون إجابات', 'Run without answers'));
      go.type = 'button'; skip.type = 'button';
      go.addEventListener('click', function () { runCommand(text, ta.value.trim() || '—'); });
      skip.addEventListener('click', function () { runCommand(text, '—'); });
      row.appendChild(go); row.appendChild(skip); li.appendChild(row);
      stepsBox.appendChild(li);
      $('cmdStatus').textContent = '';
      ta.focus();
    }

    cmdForm.addEventListener('submit', function (e) {
      e.preventDefault();
      var text = $('cmdText').value.trim();
      if (text.length < 8) { $('cmdStatus').textContent = T('اكتب أمرًا أوضح.', 'Write a clearer command.'); return; }
      runCommand(text, null);
    });

    function runCommand(text, answers) {
      stepsBox.textContent = ''; nodes = {}; $('cmdFinal').hidden = true; $('cmdVerdict').textContent = '';
      var btn = $('cmdRun'); btn.disabled = true;
      $('cmdStatus').textContent = answers ? T('المدير يوزّع المهام…', 'The director is assigning tasks…') : T('أفهم الأمر وأرتّبه…', 'Understanding the command…');
      var body = { command: text, members: selectedMembers(), lang: AR ? 'ar' : 'en' };
      if (answers) body.answers = answers;
      if ($('cmdUseLead').checked && state.current) body.lead_id = state.current;
      runLead = body.lead_id || null;
      fetch('/api/owner/team/command', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
        .then(function (r) {
          if (r.status === 401) { location.href = '/login'; return; }
          if (!r.ok || !r.body) throw new Error('http ' + r.status);
          var reader = r.body.getReader(), dec = new TextDecoder(), buf = '';
          function pump() {
            return reader.read().then(function (res) {
              if (res.done) return;
              buf += dec.decode(res.value, { stream: true });
              var parts = buf.split('\n\n'); buf = parts.pop();
              parts.forEach(function (chunk) {
                var line = chunk.replace(/^data: /, '');
                try { handle(JSON.parse(line)); } catch (err) {}
              });
              return pump();
            });
          }
          return pump();
        })
        .catch(function () { $('cmdStatus').textContent = T('تعذّر تشغيل الفريق.', 'Could not run the team.'); })
        .then(function () { btn.disabled = false; loadRuns(); });
    }
    $('cmdCopy').addEventListener('click', function () {
      var t = $('cmdFinalText').textContent; if (navigator.clipboard) navigator.clipboard.writeText(t);
      this.textContent = T('تم النسخ', 'Copied');
    });

    function loadRuns() {
      api('/api/owner/team/runs?limit=15').then(function (r) {
        var box = $('cmdLog'); box.textContent = '';
        if (!(r.runs || []).length) { box.appendChild(el('p', 'text-xs text-black/35', T('لا توجد أوامر سابقة.', 'No past commands.'))); return; }
        r.runs.forEach(function (run) {
          var b = el('button', 'w-full text-start flex items-center gap-3 px-3 py-2.5 rounded-lg bg-black/[0.02] border border-black/[0.04] hover:bg-black/[0.04]');
          b.type = 'button';
          var when = run.created_at ? new Date(run.created_at) : null;
          b.appendChild(el('span', 'text-[10px] text-black/25 font-mono min-w-[84px]', when ? when.toLocaleDateString('en-GB') + ' ' + when.toTimeString().slice(0, 5) : ''));
          b.appendChild(el('span', 'text-[12px] text-black/60 flex-1 truncate', run.command));
          b.appendChild(el('span', 'text-[10px] text-black/35', run.status === 'completed' ? qualityLabel(run.verdict) : run.status === 'running' ? T('يعمل', 'running') : T('تعذّر', 'failed')));
          b.addEventListener('click', function () { openRun(run.id); });
          box.appendChild(b);
        });
      }).catch(function () {});
    }
    function openRun(id) {
      api('/api/owner/team/runs/' + encodeURIComponent(id)).then(function (d) {
        stepsBox.textContent = ''; nodes = {};
        $('cmdText').value = d.command || '';
        (d.plan || []).forEach(function (t) { var x = stepNode(t.role, t.code, t.name); x.task.hidden = false; x.task.textContent = T('المهمة: ', 'Task: ') + t.task; });
        (d.steps || []).forEach(function (s) {
          var parts = (s.step || '').split(':'); var kind = parts[0], role = parts[1];
          if (kind === 'final') return;
          var n = stepNode(role, s.code, s.name);
          setState(n, s.status === 'failed' || !s.text ? 'fail' : (kind === 'review' ? 'review' : 'done'));
          if (s.text) { n.det.hidden = false; n.out.textContent = s.text; }
        });
        $('cmdVerdict').textContent = qualityLabel(d.verdict);
        $('cmdFinal').hidden = !d.final; $('cmdFinalText').textContent = d.final || '';
        $('cmdStatus').textContent = T('أمر سابق من السجل.', 'A past command from the log.');
        $('command').scrollIntoView({ block: 'start' });
      }).catch(function () {});
    }
    $('cmdRefresh').addEventListener('click', loadRuns);
    loadRuns();
  }

  // ---------------------------------------------------------------- client brand
  var brandColorTouched = false;
  function showBrand(view, brand) {
    var box = $('bPreview'); if (!box) return;
    box.textContent = '';
    box.style.background = view && view.has ? view.color : '';
    if (view && view.logo_url) {
      var img = document.createElement('img');
      img.src = view.logo_url; img.alt = ''; img.referrerPolicy = 'no-referrer';
      img.className = 'w-full h-full object-contain bg-white';
      img.addEventListener('error', function () { img.remove(); box.textContent = (view.name || '?').charAt(0); });
      box.appendChild(img);
    } else {
      box.textContent = view && view.name ? view.name.charAt(0) : '؟';
    }
    $('bName').textContent = view && view.has ? view.name : T('هوية العميل', 'Client brand');
    $('bMeta').textContent = view && view.has
      ? [view.color, brand && brand.site_url ? brand.site_url.replace(/^https?:\/\//, '').replace(/\/$/, '') : ''].filter(Boolean).join(' · ')
      : T('أضف رابط متجره، فيظهر شعاره ولونه في الديمو وعرض السعر.', 'Add their store link; the logo and colour appear on the demo and proposal.');
    if (brand && brand.site_url) $('bUrl').value = brand.site_url;
    if (view && view.has) $('bColor').value = view.color;
    brandColorTouched = false;
  }
  function loadBrand(id) {
    if (!$('bForm')) return;
    $('cDemo').href = '/acquisition/leads/' + encodeURIComponent(id) + '/demo';
    $('cProposal').href = '/acquisition/leads/' + encodeURIComponent(id) + '/proposal';
    $('bUrl').value = ''; $('bStatus').textContent = '';
    showBrand(null, null);
    api('/api/acquisition/leads/' + encodeURIComponent(id) + '/brand').then(function (r) { if (state.current === id) showBrand(r.view, r.brand); }).catch(function () {});
  }
  if ($('bForm')) {
    $('bColor').addEventListener('input', function () { brandColorTouched = true; });
    $('bForm').addEventListener('submit', function (e) {
      e.preventDefault();
      if (!state.current) return;
      var url = $('bUrl').value.trim();
      var body = {};
      if (url) body.url = url;
      if (brandColorTouched) body.color = $('bColor').value;
      if (!body.url && !body.color) { $('bStatus').textContent = T('اكتب رابط المتجر أو اختر لونًا.', 'Enter the store link or pick a colour.'); return; }
      var b = $('bFetch'); b.disabled = true;
      $('bStatus').textContent = url ? T('أقرأ متجر العميل…', 'Reading the client store…') : T('أحفظ…', 'Saving…');
      var id = state.current;
      api('/api/acquisition/leads/' + encodeURIComponent(id) + '/brand', body).then(function (r) {
        b.disabled = false;
        if (state.current !== id) return;
        showBrand(r.view, r.brand);
        $('bStatus').textContent = r.warning
          ? T('ما قدرت أقرأ المتجر، حفظت اللون فقط.', 'Could not read the store; saved the colour only.')
          : T('تم. الديمو وعرض السعر صاروا بهوية العميل.', 'Done. The demo and proposal now use the client brand.');
      }).catch(function (err) {
        b.disabled = false;
        $('bStatus').textContent = /422/.test(err.message || '')
          ? T('ما قدرت أقرأ هذا الرابط. تأكد منه، أو اختر لون العميل يدويًا.', 'Could not read this link. Check it, or pick the colour manually.')
          : T('تعذّر الحفظ.', 'Could not save.');
      });
    });
  }

  // ---------------------------------------------------------------- approval queue
  // The team drafts (inbound replies + outreach); the owner approves, edits or rejects.
  if ($('queue')) {
    var Q = { filter: 'all', drafts: [], approving: new Set() };
    var KIND = { outreach: T('تواصل جديد', 'Outreach'), followup: T('متابعة', 'Follow-up'), payment_link: T('رابط دفع', 'Payment link'), greeting: T('ترحيب', 'Greeting'), billing: T('تذكير فاتورة', 'Billing reminder'), agent: T('من الفريق', 'From the team'), human: T('يدوي', 'Manual') };
    var CH = { whatsapp: T('واتساب', 'WhatsApp'), email: T('بريد', 'Email'), telegram: T('تيليجرام', 'Telegram'), messenger: T('ماسنجر', 'Messenger'), instagram: T('إنستقرام', 'Instagram') };
    var qStatus = function (t) { $('qStatus').textContent = t; };
    var put = function (url, body) {
      return fetch(url, { method: 'PUT', credentials: 'same-origin', headers: { 'Accept': 'application/json', 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
        .then(function (r) { if (r.status === 401) { location.href = '/login'; throw new Error('auth'); } if (!r.ok) throw new Error('http ' + r.status); return r.json(); });
    };
    var isReply = function (d) { return !!d.inbound_text && d.kind !== 'outreach'; };
    var waLink = function (phone, text) {
      var digits = String(phone || '').replace(/^\+/, '');
      return /^[1-9]\d{7,14}$/.test(digits) ? 'https://api.whatsapp.com/send?phone=' + digits + '&text=' + encodeURIComponent(text || '') : null;
    };

    function counts() {
      var inN = Q.drafts.filter(isReply).length, outN = Q.drafts.length - inN;
      $('qCountIn').textContent = fmt(inN); $('qCountOut').textContent = fmt(outN);
      var nav = $('qCountNav'); if (nav) nav.textContent = Q.drafts.length ? '· ' + fmt(Q.drafts.length) : '';
    }

    function visible() {
      return Q.drafts.filter(function (d) {
        if (Q.filter === 'reply') return isReply(d);
        if (Q.filter === 'outreach') return d.kind === 'outreach';
        if (Q.filter === 'email') return d.channel === 'email';
        return true;
      });
    }

    function card(d) {
      var c = el('article', 'rounded-2xl border border-black/[0.07] bg-white p-6');
      var head = el('div', 'flex flex-wrap items-center gap-1.5 mb-4');
      head.appendChild(pill(CH[d.channel] || d.channel, true));
      head.appendChild(pill(isReply(d) ? T('رد على عميل', 'Reply') : (KIND[d.kind] || d.kind || T('رسالة', 'Message'))));
      if (d.qa_score != null) head.appendChild(pill(T('الجودة ', 'QA ') + d.qa_score + '/100', false));
      if (d.qa_flagged) head.appendChild(pill(T('راجعها بعناية', 'Check carefully'), false));
      var who = el('bdi', 'ms-auto text-[11px] text-black/40', d.recipient || ''); who.dir = 'ltr'; head.appendChild(who);
      c.appendChild(head);
      if (d.inbound_text) {
        var inb = el('div', 'mb-3 rounded-xl bg-[#F0EEE8] border border-black/[0.06] px-4 py-3');
        inb.appendChild(el('div', 'text-[10px] text-black/35 tracking-widest mb-1', T('رسالة العميل', 'CLIENT WROTE')));
        inb.appendChild(el('p', 'text-sm text-black/70 leading-relaxed whitespace-pre-line', d.inbound_text));
        c.appendChild(inb);
      }
      var lab = el('label', 'block text-[10px] text-black/35 tracking-widest mb-1', T('مسودة الفريق — عدّلها كما تريد', 'TEAM DRAFT — EDIT FREELY'));
      var ta = el('textarea', 'w-full bg-[#F5F4F0] border border-black/[0.06] rounded-xl px-4 py-3 text-sm leading-relaxed focus:outline-none focus:border-black/25');
      ta.rows = 6; ta.maxLength = 4000; ta.value = d.final_text || d.draft_text || '';
      ta.id = 'qText-' + d.id; lab.htmlFor = ta.id;
      c.appendChild(lab); c.appendChild(ta);
      var row = el('div', 'mt-4 flex flex-wrap items-center gap-2');
      var ok = el('button', 'px-5 py-3 bg-[#111] text-white text-sm rounded-xl hover:bg-[#333] transition-colors tracking-widest disabled:opacity-40', T('أرسل الآن', 'SEND NOW'));
      var save = el('button', 'px-4 py-3 border border-black/10 text-black/60 text-sm rounded-xl hover:text-black hover:border-black/25 transition-colors', T('حفظ التعديل', 'Save edit'));
      var no = el('button', 'ms-auto px-4 py-3 text-black/40 text-sm rounded-xl hover:text-black/75 transition-colors', T('رفض', 'Reject'));
      [ok, save, no].forEach(function (b) { b.type = 'button'; row.appendChild(b); });
      var msg = el('p', 'mt-3 text-[11px] text-black/45'); msg.setAttribute('role', 'status');
      c.appendChild(row); c.appendChild(msg);
      var busy = function (on) { [ok, save, no].forEach(function (b) { b.disabled = on; }); };
      var base = '/api/owner/automation/drafts/' + encodeURIComponent(d.id);

      if (Q.approving.has(d.id)) busy(true);
      ok.addEventListener('click', async function () {
        if (Q.approving.has(d.id)) return;
        var text = ta.value.trim();
        if (text.length < 2) { msg.textContent = T('النص فاضي.', 'The text is empty.'); return; }
        Q.approving.add(d.id);
        busy(true);
        function release() { Q.approving.delete(d.id); busy(false); }
        if (d.channel === 'whatsapp' || d.channel === 'email') {
          // An unconfigured WhatsApp approval can queue a retry for later.
          // Check first so a manual send never races that retry.
          msg.textContent = T('جارٍ التحقق من القناة…', 'Checking the channel…');
          try {
            var channels = await api('/api/owner/outbox/channels');
            var channel = channels.channels.find(function (item) { return item.channel === d.channel; });
            if (!channel) throw new Error('unknown channel');
            if (!channel.connected) {
              msg.textContent = T('الإرسال غير مفعّل. المسودة ما زالت معلّقة. ارفضها قبل الإرسال اليدوي لتجنّب التكرار. ',
                'Sending is not configured. This draft is still pending. Reject it before sending manually to avoid duplicates. ');
              var desk = el('a', 'underline', T('العملاء والتحضير', 'Clients & prep'));
              desk.href = '#clients'; msg.appendChild(desk);
              release(); return;
            }
          } catch (e) {
            msg.textContent = T('تعذّر التحقق من القناة. لم نرسل شيئاً.', 'Could not check the channel. Nothing was sent.');
            release(); return;
          }
        }
        msg.textContent = T('جاري الإرسال…', 'Sending…');
        api(base + '/approve', { text: text }).then(function (r) {
          if (r.status === 'sent') { msg.textContent = T('تم الإرسال.', 'Sent.'); setTimeout(loadQueue, 900); return; }
          var res = r.send_result || {};
          if (res.status === 'awaiting_credential' || res.status === 'queued' || res.status === 'held') {
            msg.textContent = T('الرسالة معلّقة وقد تُرسل لاحقاً. لا ترسل نسخة أخرى.', 'Delivery is pending and may retry later. Do not send another copy.');
            return;
          }
          if (res.path === 'fallback' && d.channel === 'whatsapp') {
            var link = waLink(res.wa_me_link || d.recipient, r.final_text || text);
            msg.textContent = T('لم تُرسل الرسالة. راجعها في واتساب وأرسلها بنفسك.', 'Message not sent. Review it in WhatsApp and send it yourself.');
            if (link) {
              var a = el('a', 'ms-2 inline-block px-4 py-2 rounded-xl bg-[#111] text-white', T('افتح واتساب', 'Open WhatsApp'));
              a.href = link; a.target = '_blank'; a.rel = 'noopener noreferrer'; msg.appendChild(a);
            }
            return;
          }
          if (res.error_code === 'email_unconfigured') { msg.textContent = T('البريد غير مفعّل على الخادم. لم تُرسل الرسالة.', 'Email is not configured. Message not sent.'); return; }
          msg.textContent = T('تعذّر الإرسال: ', 'Could not send: ') + (res.error || res.reason || res.error_code || '');
        }).catch(function (e) {
          var det = e.detail || '';
          if (/409/.test(e.message) && det && !/already/.test(det)) { msg.textContent = det; release(); return; }
          msg.textContent = /409/.test(e.message) ? T('هذه المسودة اتخذ فيها قرار من قبل.', 'Already decided.')
            : T('لم نتمكن من تأكيد الإرسال. تحقّق من القناة قبل المحاولة مجدداً.', 'Delivery is unconfirmed. Check the channel before retrying.');
        });
      });
      save.addEventListener('click', function () {
        busy(true);
        api(base + '/edit', { text: ta.value.trim() }).then(function () { msg.textContent = T('تم حفظ التعديل.', 'Saved.'); busy(false); })
          .catch(function () { msg.textContent = T('تعذّر الحفظ.', 'Could not save.'); busy(false); });
      });
      no.addEventListener('click', function () {
        busy(true);
        api(base + '/reject', {}).then(function () { c.remove(); Q.drafts = Q.drafts.filter(function (x) { return x.id !== d.id; }); counts(); if (!visible().length) render(); })
          .catch(function () { msg.textContent = T('تعذّر الرفض.', 'Could not reject.'); busy(false); });
      });
      return c;
    }

    function render() {
      var box = $('qList'); box.textContent = '';
      var rows = visible();
      rows.forEach(function (d) { box.appendChild(card(d)); });
      $('qEmpty').hidden = rows.length > 0;
      counts();
    }

    function loadQueue() {
      return api('/api/owner/automation/drafts?status=pending&limit=200').then(function (r) {
        Q.drafts = (r.drafts || []).sort(function (a, b) { return (isReply(b) ? 1 : 0) - (isReply(a) ? 1 : 0); });
        render();
      }).catch(function () { qStatus(T('تعذّر تحميل القائمة.', 'Could not load the queue.')); });
    }
    window.narjisLoadQueue = loadQueue;

    document.querySelectorAll('#qFilters [data-qfilter]').forEach(function (b) {
      b.addEventListener('click', function () {
        Q.filter = b.getAttribute('data-qfilter');
        document.querySelectorAll('#qFilters [data-qfilter]').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
        render();
      });
    });
    $('qRefresh').addEventListener('click', function () { qStatus(''); loadQueue(); });
    $('qPrepare').addEventListener('click', function () {
      var b = this; b.disabled = true; qStatus(T('الفريق يكتب الرسائل…', 'The team is drafting…'));
      api('/api/owner/outreach/prepare', { limit: Number($('qLimit').value) || 20, lang: AR ? 'ar' : 'en' }).then(function (r) {
        var sk = r.skipped || {};
        var detail = [
          ['pending', T('مسودة موجودة', 'already pending')],
          ['no_mobile', T('بلا جوال', 'no mobile')],
          ['no_free_channel', T('بلا قناة مجانية', 'no free channel')],
          ['quality', T('جودة', 'quality')]
        ].filter(function (pair) { return sk[pair[0]]; })
         .map(function (pair) { return pair[1] + ' ' + fmt(sk[pair[0]]); }).join(T('، ', ', '));
        qStatus(T('تم تجهيز ', 'Prepared ') + fmt(r.prepared) + T(' رسالة للمراجعة', ' messages for review') +
          (r.examined != null ? T(' · فُحص ', ' · examined ') + fmt(r.examined) : '') +
          (detail ? T(' · تخطّى: ', ' · skipped: ') + detail : '') + '.');
        b.disabled = false; return loadQueue();
      }).catch(function () { qStatus(T('تعذّر التجهيز.', 'Could not prepare.')); b.disabled = false; });
    });

    api('/api/owner/automation/channels').then(function (r) {
      var modes = r.modes || {};
      document.querySelectorAll('[data-mode-channel]').forEach(function (sel) {
        var ch = sel.getAttribute('data-mode-channel');
        var label = { auto: T('تلقائي بعد الفحص', 'Automatic after checks'), review: T('يدوي', 'Manual'), off: T('موقوف', 'Off') };
        sel.textContent = label[modes[ch]] || '—';
      });
    }).catch(function () {});

    // Sending channels: connected or not, and exactly what is missing (never secret values).
    var chBox = $('qChannels');
    if (chBox) api('/api/owner/outbox/channels').then(function (r) {
      chBox.textContent = '';
      (r.channels || []).forEach(function (c) {
        var li = el('li', 'rounded-xl border border-black/[0.06] bg-[#faf9f7] px-3 py-2.5');
        li.setAttribute('data-channel', c.channel);
        var top = el('div', 'flex items-center gap-2');
        top.appendChild(el('span', 'w-1.5 h-1.5 rounded-full shrink-0 ' + (c.connected ? 'bg-emerald-500' : 'bg-black/20')));
        top.appendChild(el('span', 'text-[12px] text-black/75', AR ? c.label : (CH[c.channel] || c.channel.toUpperCase())));
        top.appendChild(el('span', 'ms-auto text-[10px] ' + (c.connected ? 'text-black/60' : 'text-black/40'), c.connected ? T('مُعدّ للإرسال', 'Configured') : T('غير مربوط', 'Not configured')));
        li.appendChild(top);
        var why = c.connected ? c.note : (c.needs || c.note);
        if (!AR) {
          var notes = {
            whatsapp: 'Outside the 24-hour reply window, an approved template or manual handoff is required.',
            email: 'Sends from the business mailbox.',
            telegram: 'Recipients must start a conversation with the bot first.',
            messenger: 'Replies to Facebook messages received in the past 24 hours.',
            instagram: 'Replies to Instagram messages received in the past 24 hours.'
          };
          why = c.connected ? notes[c.channel] : (c.missing || []).join(', ').replace(' أو ', ' or ');
          if (c.posts_only) why = 'Public posts only. Direct messages are unavailable.';
        }
        if (why) li.appendChild(el('p', 'mt-1 text-[10px] text-black/40 leading-relaxed', (c.connected ? '' : T('المطلوب: ', 'Needs: ')) + why));
        chBox.appendChild(li);
      });
    }).catch(function () { chBox.textContent = T('تعذّر تحميل حالة القنوات.', 'Could not load channel status.'); });

    // The seven members: all on, approval mode.
    var teamBox = $('qTeam');
    if (teamBox) api('/api/owner/outbox/team').then(function (r) {
      teamBox.textContent = '';
      (r.team || []).forEach(function (m) {
        var li = el('li', 'flex items-center gap-2 text-[11px] text-black/60');
        li.setAttribute('data-member', m.key);
        li.appendChild(el('span', 'w-1.5 h-1.5 rounded-full shrink-0 ' + (m.ready ? 'bg-emerald-500' : 'bg-black/20')));
        li.appendChild(el('span', null, AR ? m.name : m.name_en));
        li.appendChild(el('span', 'ms-auto text-[10px] text-black/40', m.ready ? T('شغّال · تنفيذ تلقائي', 'On · automatic') : T('متوقف', 'Stopped')));
        teamBox.appendChild(li);
      });
    }).catch(function () {});

    loadQueue();
  }

  // Client desk → approval queue
  function queueFromDesk(channel) {
    if (!state.current) { say(T('افتح عميلًا أولًا.', 'Open a client first.')); return; }
    if (body.readOnly || !state.detail) return;
    var text = ($('msgBody').value || '').trim();
    if (text.length < 10) { say(T('اكتب الرسالة أو اختر نوعها أولًا.', 'Write or draft the message first.')); return; }
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/queue', { text: text, channel: channel, variant: state.variant }).then(function () {
      say(T('أُضيفت للرسائل. اضغط «أرسل الآن» إذا تبيها تطلع.', 'Added to messages. Press "Send now" to send it.'));
      if (window.narjisLoadQueue) window.narjisLoadQueue();
    }).catch(function (e) {
      var m = e.message || '';
      say(/409/.test(m) ? T('العميل طلب عدم التواصل.', 'This client opted out.') : /422/.test(m) ? (channel === 'email' ? T('لا يوجد بريد لهذا العميل.', 'No email for this client.') : T('لا يوجد رقم جوال صالح لواتساب.', 'No valid WhatsApp mobile.')) : T('تعذّرت الإضافة.', 'Could not add.'));
    });
  }
  if ($('queueWa')) $('queueWa').addEventListener('click', function () { queueFromDesk('whatsapp'); });
  if ($('queueMail')) $('queueMail').addEventListener('click', function () { queueFromDesk('email'); });

  loadStats();
  loadLeads();
  var deep = new URLSearchParams(location.search).get('lead');
  if (deep) openLead(deep);
})();
