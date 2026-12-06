/* Shared helpers for the Al Narjis AI demo prototypes. No network calls, no keys. */
(function(){
  const ND = window.ND = {};
  ND.$ = (s, r) => (r || document).querySelector(s);
  ND.$$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  ND.h = function(tag, attrs, ...kids){
    const e = document.createElement(tag);
    for (const k in (attrs || {})) {
      const v = attrs[k];
      if (k === 'class') e.className = v;
      else if (k === 'html') e.innerHTML = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v);
    }
    kids.flat().forEach(c => { if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(c)); });
    return e;
  };
  ND.sleep = ms => new Promise(r => setTimeout(r, ND.reduced ? Math.min(ms, 40) : ms));
  ND.reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  ND.esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  ND.pad = (n, l = 2) => String(n).padStart(l, '0');
  ND.clock = (d = new Date(), sec = true) => ND.pad(d.getHours()) + ':' + ND.pad(d.getMinutes()) + (sec ? ':' + ND.pad(d.getSeconds()) : '');
  ND.rand = (a, b) => Math.floor(Math.random() * (b - a + 1)) + a;
  ND.pick = a => a[Math.floor(Math.random() * a.length)];
  ND.toast = function(msg){
    let t = ND.$('.nd-toast'); if (t) t.remove();
    t = ND.h('div', {class: 'nd-toast', role: 'status'}, ND.h('div', {}, msg));
    document.body.append(t); setTimeout(() => t.remove(), 2800);
  };
  // Arabic-Indic digits and diacritics to plain, lowercase, strip punctuation.
  ND.norm = function(s){
    return String(s || '').toLowerCase()
      .replace(/[\u064B-\u0652\u0640]/g, '')
      .replace(/[\u0660-\u0669]/g, d => d.charCodeAt(0) - 0x660)
      .replace(/[أإآ]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه')
      .replace(/[^\p{L}\p{N}\s#:.\/-]/gu, ' ').replace(/\s+/g, ' ').trim();
  };
  ND.words = s => ND.norm(s).replace(/[#:.\/-]/g, ' ').split(' ').filter(Boolean);
  ND.tabs = function(root, onChange){
    const tabs = ND.$$('[role=tab]', root), panels = ND.$$('.nd-panel', root.parentElement);
    function show(id){
      tabs.forEach(t => t.setAttribute('aria-selected', t.dataset.tab === id));
      panels.forEach(p => { p.hidden = p.id !== 'p-' + id; });
      if (onChange) onChange(id);
    }
    tabs.forEach(t => t.addEventListener('click', () => { show(t.dataset.tab); history.replaceState(null, '', '#' + t.dataset.tab); }));
    const first = (location.hash || '').slice(1);
    show(tabs.some(t => t.dataset.tab === first) ? first : tabs[0].dataset.tab);
    return show;
  };
  // Chat helper
  ND.Chat = function(log, opts){
    opts = opts || {};
    const api = {
      log,
      add(who, content, o){
        o = o || {};
        const m = ND.h('div', {class: 'nd-msg ' + who});
        if (o.html) m.innerHTML = content; else m.textContent = content;
        if (o.time !== false && who !== 'sys') m.append(ND.h('span', {class: 'meta'}, ND.clock(new Date(), false)));
        log.append(m); log.scrollTop = log.scrollHeight; return m;
      },
      async bot(content, o){
        o = o || {};
        const t = ND.h('div', {class: 'nd-msg in'}, ND.h('span', {class: 'nd-typing', 'aria-label': 'typing'}, ND.h('i'), ND.h('i'), ND.h('i')));
        log.append(t); log.scrollTop = log.scrollHeight;
        const words = String(content).replace(/<[^>]+>/g, '').length;
        await ND.sleep(o.delay != null ? o.delay : Math.min(450 + words * 9, 1700));
        t.remove();
        const m = api.add('in', content, o);
        return m;
      },
      sys(text){ return api.add('sys', text, {time: false}); },
      clear(){ log.innerHTML = ''; }
    };
    return api;
  };
  ND.bindForm = function(form, input, handler){
    form.addEventListener('submit', e => {
      e.preventDefault();
      const v = input.value.trim(); if (!v) return;
      input.value = ''; handler(v);
    });
  };
  ND.chips = function(box, items, handler){
    box.innerHTML = '';
    items.forEach(t => box.append(ND.h('button', {type: 'button', class: 'nd-chip', onclick: () => handler(t)}, t)));
  };
  ND.download = function(name, text, type){
    const a = ND.h('a', {href: URL.createObjectURL(new Blob([text], {type: type || 'text/plain'})), download: name});
    document.body.append(a); a.click(); a.remove();
  };
  // Levenshtein for gentle typo tolerance
  ND.lev = function(a, b){
    if (a === b) return 0; if (!a.length) return b.length; if (!b.length) return a.length;
    let p = Array.from({length: b.length + 1}, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      const c = [i];
      for (let j = 1; j <= b.length; j++) c[j] = Math.min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      p = c;
    }
    return p[b.length];
  };
})();
