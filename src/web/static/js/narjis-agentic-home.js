/* Al-Narjis homepage — AGENTIC template motion, in plain JS.
   Reveal on scroll, card glow, stacked agent cards, owner steps, live demo table.
   Honors prefers-reduced-motion: everything is shown at once and nothing loops. */
(function () {
  'use strict';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var root = document.documentElement;

  // Hero fades in on load.
  function loaded() { document.body.classList.add('is-loaded'); }
  if (document.readyState === 'complete') loaded(); else window.addEventListener('load', loaded);
  setTimeout(loaded, 1200);

  // Mobile menu.
  var btn = document.getElementById('agMenuBtn');
  var menu = document.getElementById('agMenu');
  if (btn && menu) {
    var bars = btn.querySelectorAll('span');
    function setMenu(open) {
      menu.classList.toggle('is-open', open);
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (bars.length === 3) {
        bars[0].style.transform = open ? 'translateY(6px) rotate(45deg)' : 'none';
        bars[1].style.opacity = open ? '0' : '1';
        bars[2].style.transform = open ? 'translateY(-6px) rotate(-45deg)' : 'none';
      }
    }
    btn.addEventListener('click', function () { setMenu(!menu.classList.contains('is-open')); });
    menu.addEventListener('click', function (e) { if (e.target.closest('a')) setMenu(false); });
  }

  // Reveal headings and cards when they enter the viewport.
  var targets = document.querySelectorAll('[data-ag-words], [data-ag-card]');
  if (reduce || !('IntersectionObserver' in window)) {
    targets.forEach(function (el) { el.classList.add('is-in'); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target); }
      });
    }, { rootMargin: '0px 0px -10% 0px', threshold: 0.1 });
    targets.forEach(function (el) { io.observe(el); });
    // Safety net: never leave content hidden.
    setTimeout(function () { targets.forEach(function (el) { el.classList.add('is-in'); }); }, 6000);
  }

  // Cursor glow inside cards.
  document.addEventListener('pointermove', function (e) {
    var card = e.target.closest && e.target.closest('.group');
    if (!card) return;
    var r = card.getBoundingClientRect();
    card.style.setProperty('--mouse-x', (e.clientX - r.left) + 'px');
    card.style.setProperty('--mouse-y', (e.clientY - r.top) + 'px');
  }, { passive: true });

  // Stacked agent cards shrink a little as the next one lands on them.
  var stack = Array.prototype.slice.call(document.querySelectorAll('[data-ag-stack]'));
  if (stack.length && !reduce) {
    var ticking = false;
    function updateStack() {
      ticking = false;
      stack.forEach(function (el, i) {
        var covered = 0;
        for (var j = i + 1; j < stack.length; j++) {
          var top = parseFloat(stack[j].style.top) || 0;
          if (stack[j].getBoundingClientRect().top <= top + 1) covered++;
        }
        var inner = el.querySelector('[data-ag-stack-inner]');
        if (inner) inner.style.transform = 'scale(' + (1 - covered * 0.03) + ') translateY(' + (-covered * 4) + 'px)';
      });
    }
    window.addEventListener('scroll', function () { if (!ticking) { ticking = true; requestAnimationFrame(updateStack); } }, { passive: true });
    updateStack();
  }

  // Owner steps: one step is active, the panel shows its file.
  var steps = Array.prototype.slice.call(document.querySelectorAll('[data-dx]'));
  var panes = Array.prototype.slice.call(document.querySelectorAll('[data-dx-pane]'));
  var dots = document.querySelectorAll('#agDxDots > div');
  var fileEl = document.getElementById('agDxFile');
  var dxIndex = 0, dxTimer = null;
  function setDx(n) {
    dxIndex = n;
    steps.forEach(function (b, i) {
      var on = i === n;
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.style.background = on ? 'rgba(45,73,104,0.04)' : 'rgba(255,255,255,0.7)';
      b.style.borderColor = on ? 'rgba(45,73,104,0.12)' : 'rgba(45,73,104,0.06)';
      b.style.boxShadow = on ? 'rgba(45,73,104,0.06) 0px 1px 3px' : 'rgba(45,73,104,0.03) 0px 1px 2px';
      var no = b.querySelector('[data-dx-no]'); var t = b.querySelector('[data-dx-t]');
      if (no) { no.style.background = on ? 'rgba(45,73,104,0.08)' : 'rgba(45,73,104,0.04)'; no.style.color = on ? 'rgba(45,73,104,0.7)' : 'rgba(45,73,104,0.35)'; }
      if (t) t.style.color = on ? 'rgba(45,73,104,0.8)' : 'rgba(45,73,104,0.5)';
    });
    panes.forEach(function (p, i) { p.hidden = i !== n; });
    Array.prototype.forEach.call(dots, function (d, i) { d.style.background = i === n ? 'rgba(45,73,104,0.25)' : 'rgba(45,73,104,0.08)'; });
    if (fileEl && panes[n]) fileEl.textContent = panes[n].getAttribute('data-file');
  }
  function startDx() { if (reduce || !steps.length) return; clearInterval(dxTimer); dxTimer = setInterval(function () { setDx((dxIndex + 1) % steps.length); }, 3200); }
  steps.forEach(function (b, i) { b.addEventListener('click', function () { setDx(i); startDx(); }); });
  if (steps.length) { setDx(0); startDx(); }

  // Live demo table: rows from the real roster, rotating. Labelled as a demo.
  var live = document.getElementById('agLive');
  if (live) {
    var tpls = Array.prototype.slice.call(live.querySelectorAll('template[data-live-row]'));
    var label = { run: live.getAttribute('data-running'), done: live.getAttribute('data-done'), queue: live.getAttribute('data-queued') };
    var VISIBLE = 6, next = 0;
    function setState(row, state, pct) {
      var dot = row.querySelector('[data-dot]'), st = row.querySelector('[data-status]'), bar = row.querySelector('[data-bar]');
      row.setAttribute('data-state', state);
      dot.className = state === 'run' ? 'ag-dot-run' : state === 'done' ? 'ag-dot-done' : 'ag-dot-queue';
      st.textContent = label[state];
      if (pct != null) { bar.style.width = pct + '%'; row.setAttribute('data-pct', pct); }
    }
    function makeRow(animate) {
      var t = tpls[next % tpls.length]; next++;
      var row = t.content.firstElementChild.cloneNode(true);
      if (animate) row.classList.add('ag-row-new');
      return row;
    }
    var seed = [[42, 'run'], [100, 'done'], [100, 'done'], [64, 'run'], [86, 'run'], [0, 'queue']];
    for (var k = 0; k < VISIBLE; k++) { var r = makeRow(false); live.appendChild(r); setState(r, seed[k][1], seed[k][0]); }
    if (!reduce) {
      setInterval(function () {
        Array.prototype.forEach.call(live.children, function (row) {
          var s = row.getAttribute('data-state'), p = +row.getAttribute('data-pct') || 0;
          if (s === 'run') { p = Math.min(100, p + 6 + Math.round(Math.random() * 10)); setState(row, p >= 100 ? 'done' : 'run', p); }
          else if (s === 'queue' && Math.random() < 0.35) setState(row, 'run', 8);
        });
      }, 900);
      setInterval(function () {
        var row = makeRow(true); setState(row, 'queue', 0);
        live.insertBefore(row, live.firstChild);
        while (live.children.length > VISIBLE) live.removeChild(live.lastChild);
      }, 4200);
    }
  }

  // Pricing: monthly / annual. Amounts and links are rendered server-side from the catalog.
  var billing = document.querySelectorAll('#billingToggle [data-billing]');
  function setBilling(period) {
    Array.prototype.forEach.call(billing, function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-billing') === period ? 'true' : 'false'); });
    document.querySelectorAll('#pricing [data-plan]').forEach(function (card) {
      var price = card.querySelector('[data-price]');
      if (price) { price.querySelector('[data-amt]').textContent = price.getAttribute('data-' + period); var u = price.querySelector('[data-unit]'); u.textContent = u.getAttribute('data-' + period); }
      var vat = card.querySelector('[data-vat]'); if (vat) vat.textContent = vat.getAttribute('data-' + period);
      var cta = card.querySelector('a[data-href-monthly]');
      if (cta) cta.setAttribute('href', cta.getAttribute(period === 'annual' ? 'data-href-annual' : 'data-href-monthly'));
    });
  }
  Array.prototype.forEach.call(billing, function (b) { b.addEventListener('click', function () { setBilling(b.getAttribute('data-billing')); }); });

  // Pause the hero video for reduced motion.
  if (reduce) { var v = document.querySelector('section video'); if (v) { v.removeAttribute('autoplay'); try { v.pause(); } catch (e) {} } }
  root.classList.add('ag-js');
})();
