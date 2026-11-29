/* Al-Narjis owner studio: overview, team of seven, client prep and messaging.
   Every value from the API is written with textContent. Nothing is sent
   automatically: WhatsApp and email open on the owner's own device. */
(function () {
  'use strict';
  var DATA = {};
  try { DATA = JSON.parse(document.getElementById('studioData').textContent); } catch (e) {}
  var AR = document.body.dataset.lang !== 'en';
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
      if (!r.ok) throw new Error('http ' + r.status);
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
    renderList();
    say('');
    api('/api/acquisition/leads/' + encodeURIComponent(id)).then(function (d) {
      state.detail = d;
      $('clientPlaceholder').hidden = true;
      $('clientPanel').hidden = false;
      renderProfile(d.lead);
      renderEvents(d.events || []);
      var v = d.suggested_variant;
      setVariant(v, d.draft && d.draft.lang === state.lang ? d.draft : null);
      loadPrep();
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
    var noPhone = !(state.detail && state.detail.draft && state.detail.draft.lead_mobile);
    $('sendWa').setAttribute('aria-disabled', noPhone ? 'true' : 'false');
    $('sendMail').setAttribute('aria-disabled', l.email ? 'false' : 'true');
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
  function updateLinks() {
    var d = state.detail; if (!d) return;
    var text = body.value || '';
    var mobile = d.draft && d.draft.lead_mobile;
    var wa = $('sendWa');
    if (mobile) { wa.href = 'https://api.whatsapp.com/send?phone=' + String(mobile).replace(/[^0-9]/g, '') + '&text=' + encodeURIComponent(text); wa.setAttribute('aria-disabled', 'false'); }
    else { wa.href = '#send'; wa.setAttribute('aria-disabled', 'true'); }
    var mail = $('sendMail');
    if (d.lead.email) {
      mail.href = 'mailto:' + encodeURIComponent(d.lead.email) + '?subject=' + encodeURIComponent(T('فريق النرجس للذكاء الاصطناعي', 'Al-Narjis AI team')) + '&body=' + encodeURIComponent(text);
      mail.setAttribute('aria-disabled', 'false');
    } else { mail.href = '#send'; mail.setAttribute('aria-disabled', 'true'); }
  }
  body.addEventListener('input', updateLinks);

  function setVariant(v, draft) {
    state.variant = v;
    document.querySelectorAll('#msgVariants [data-variant]').forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-variant') === v ? 'true' : 'false'); });
    if (draft) { body.value = draft.message || ''; updateLinks(); return; }
    if (!v || !state.current) return;
    body.value = T('جاري التجهيز…', 'Drafting…');
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/message', { variant: v, lang: state.lang }).then(function (r) {
      body.value = (r.draft && r.draft.message) || '';
      if (state.detail && r.draft) state.detail.draft = Object.assign({}, state.detail.draft || {}, r.draft);
      updateLinks();
    }).catch(function () { body.value = ''; say(T('تعذّر تجهيز المسودة.', 'Could not draft the message.')); });
  }
  document.querySelectorAll('#msgVariants [data-variant]').forEach(function (b) { b.addEventListener('click', function () { setVariant(b.getAttribute('data-variant')); }); });
  document.querySelectorAll('#msgLang [data-lang]').forEach(function (b) {
    b.addEventListener('click', function () {
      state.lang = b.getAttribute('data-lang');
      document.querySelectorAll('#msgLang [data-lang]').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
      if (state.variant) setVariant(state.variant);
    });
  });
  $('sendWa').addEventListener('click', function (e) { if (this.getAttribute('aria-disabled') === 'true') { e.preventDefault(); return; } state.channel = 'whatsapp'; say(T('بعد الإرسال من واتساب، اضغط «سجّل: تم الإرسال».', 'After sending in WhatsApp, press "Log: sent".')); });
  $('sendMail').addEventListener('click', function (e) { if (this.getAttribute('aria-disabled') === 'true') { e.preventDefault(); return; } state.channel = 'email'; say(T('بعد الإرسال من بريدك، اضغط «سجّل: تم الإرسال».', 'After sending the email, press "Log: sent".')); });
  $('sendCopy').addEventListener('click', function () {
    state.channel = state.channel || 'manual';
    var ok = function () { say(T('تم نسخ الرسالة.', 'Message copied.')); };
    if (navigator.clipboard) navigator.clipboard.writeText(body.value).then(ok, function () {}); else { body.select(); document.execCommand('copy'); ok(); }
  });

  function refreshCurrent(msg) {
    say(msg);
    var id = state.current;
    api('/api/acquisition/leads/' + encodeURIComponent(id)).then(function (d) {
      state.detail.lead = d.lead; state.detail.events = d.events;
      renderProfile(d.lead); renderEvents(d.events || []);
      var i = state.leads.findIndex(function (l) { return l.id === id; });
      if (i !== -1) state.leads[i] = d.lead;
      renderList(); loadStats();
    }).catch(function () {});
  }
  $('markSent').addEventListener('click', function () {
    if (!state.current) return;
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/status', { status: 'CONTACTED', channel: state.channel || 'whatsapp', note: state.variant ? (DATA.variants || {})[state.variant] : null })
      .then(function () { refreshCurrent(T('سُجّل الإرسال.', 'Logged as sent.')); })
      .catch(function () { say(T('تعذّر التسجيل.', 'Could not log it.')); });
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
    if (!state.current) return;
    if (!window.confirm(T('إيقاف التواصل مع هذا العميل نهائيًا؟', 'Stop contacting this client?'))) return;
    api('/api/acquisition/leads/' + encodeURIComponent(state.current) + '/do-not-contact', {})
      .then(function () { refreshCurrent(T('لن يظهر للتواصل بعد الآن.', 'Marked do-not-contact.')); })
      .catch(function () { say(T('تعذّر الحفظ.', 'Could not save.')); });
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

  loadStats();
  loadLeads();
  var deep = new URLSearchParams(location.search).get('lead');
  if (deep) openLead(deep);
})();
