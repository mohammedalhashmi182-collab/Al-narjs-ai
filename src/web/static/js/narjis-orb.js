/* Al Narjis voice-agent orb.
   A soft burst of thin iridescent filaments with drifting sparks, drawn on a transparent
   Canvas2D so the page's own pale background shows through. No libraries, no network.
   Colours come only from the site palette: lavender, periwinkle, aqua, soft pink, pearl
   white and deep indigo (#1E2347 family). No black fills and no warm accents.

   Page contract (all calls optional and safe if this file is missing):
     NarjisOrb.setMode("idle"|"connecting"|"listening"|"thinking"|"speaking")
     NarjisOrb.setSignal(analyserNodeOrNull)   // Web Audio AnalyserNode driving the level
     NarjisOrb.setLevel(0..1)                  // manual level, used when no analyser is set
   With prefers-reduced-motion the orb is drawn once as a still frame. */
(function () {
  "use strict";

  var canvas = document.getElementById("voiceOrb");
  if (!canvas || !canvas.getContext) return;
  var ctx = canvas.getContext("2d");
  if (!ctx) return;

  var TAU = Math.PI * 2;
  var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

  /* ---------- palette (light site) ---------- */
  var PAL = [[142, 124, 243], [104, 138, 255], [48, 188, 214], [236, 128, 190], [142, 124, 243]];
  function pal(u) {
    u = ((u % 1) + 1) % 1 * 4;
    var i = Math.floor(u), f = u - i, a = PAL[i], b = PAL[i + 1], e = f * f * (3 - 2 * f);
    return [a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e, a[2] + (b[2] - a[2]) * e];
  }
  function sm(a, b, x) { x = Math.min(1, Math.max(0, (x - a) / (b - a))); return x * x * (3 - 2 * x); }

  function mulberry(a) {
    return function () {
      a |= 0; a = a + 0x6D2B79F5 | 0;
      var t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  var rnd = mulberry(20261204);

  /* ---------- fixed-seed filaments and sparks ---------- */
  var NF = 760, NS = 190, NSEG = 22;
  var F = [], S = [], i;
  for (i = 0; i < NF; i++) {
    F.push({
      th: rnd() * TAU, L: 0.16 + 0.84 * Math.pow(rnd(), 2.1), r0: 0.02 + rnd() * 0.07, curl: (rnd() - 0.5) * 1.1,
      a1: 0.05 + rnd() * 0.15, f1: 0.7 + rnd() * 1.5, w1: 0.25 + rnd() * 0.55, p1: rnd() * TAU,
      a2: 0.015 + rnd() * 0.05, f2: 2 + rnd() * 2.2, w2: -(0.3 + rnd() * 0.8), p2: rnd() * TAU,
      hue: rnd(), wd: 0.45 + rnd() * 0.85, al: 0.35 + rnd() * 0.65, deep: rnd() < 0.14
    });
  }
  for (i = 0; i < NS; i++) {
    S.push({
      th: rnd() * TAU, per: 5 + rnd() * 9, ph: rnd(), R: 0.35 + rnd() * 0.8, sz: 0.5 + Math.pow(rnd(), 3) * 2.4,
      big: rnd() < 0.08, hue: rnd(), curl: (rnd() - 0.5) * 1.4, tw: rnd() * TAU, tws: 1.5 + rnd() * 3
    });
  }

  var sprites = {};
  function sprite(rgb) {
    var k = rgb.map(Math.round).join(",");
    if (sprites[k]) return sprites[k];
    var c = document.createElement("canvas"); c.width = c.height = 64;
    var g = c.getContext("2d"), gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    var r = rgb[0], gg = rgb[1], b = rgb[2];
    gr.addColorStop(0, "rgba(255,255,255,1)");
    gr.addColorStop(0.18, "rgba(" + ((255 * 0.7 + r * 0.3) | 0) + "," + ((255 * 0.7 + gg * 0.3) | 0) + "," + ((255 * 0.7 + b * 0.3) | 0) + ",.85)");
    gr.addColorStop(0.5, "rgba(" + (r | 0) + "," + (gg | 0) + "," + (b | 0) + ",.22)");
    gr.addColorStop(1, "rgba(" + (r | 0) + "," + (gg | 0) + "," + (b | 0) + ",0)");
    g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
    sprites[k] = c; return c;
  }

  /* ---------- sizing ---------- */
  var fil = document.createElement("canvas"), fctx = fil.getContext("2d");
  var W = 0, H = 0, DPR = 1, R = 100, cx = 0, cy = 0, quality = 1;
  function resize() {
    var box = canvas.getBoundingClientRect();
    W = Math.max(40, Math.round(box.width)); H = Math.max(40, Math.round(box.height));
    DPR = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = fil.width = Math.round(W * DPR);
    canvas.height = fil.height = Math.round(H * DPR);
    R = Math.min(W, H) * 0.45; cx = W / 2; cy = H / 2;
    if (!running) drawFrame(clock);
  }

  /* ---------- state ---------- */
  var mode = "idle", signal = null, sigBuf = null, manual = 0;
  var level = 0, clock = 1.7, running = false, raf = 0, lastNow = 0, slow = 8, visible = true;
  var hist = new Float32Array(120), histI = 0, fps = 60;

  function rawLevel(t) {
    var lv = 0;
    if (mode === "speaking" || mode === "listening") {
      if (signal) {
        if (!sigBuf || sigBuf.length !== signal.fftSize) sigBuf = new Uint8Array(signal.fftSize);
        signal.getByteTimeDomainData(sigBuf);
        var s = 0, v;
        for (var k = 0; k < sigBuf.length; k++) { v = (sigBuf[k] - 128) / 128; s += v * v; }
        lv = Math.sqrt(s / sigBuf.length) * (mode === "speaking" ? 4.2 : 3.2);
        if (mode === "listening") lv = Math.min(0.55, lv);
      } else if (mode === "speaking") {
        // No analyser (browser speech voice): a soft speech-like envelope instead.
        var syl = 0.5 + 0.5 * Math.sin(t * TAU * 3.1 + Math.sin(t * 1.7) * 2);
        var syl2 = 0.5 + 0.5 * Math.sin(t * TAU * 5.3 + 1.3);
        var word = sm(0.12, 0.38, 0.5 + 0.5 * Math.sin(t * TAU * 0.52 + Math.sin(t * 0.9)));
        lv = (0.18 + 0.62 * Math.pow(syl, 1.4) * (0.65 + 0.35 * syl2)) * (0.25 + 0.75 * word);
      } else {
        lv = 0.06;
      }
      if (manual > 0 && !signal) lv = Math.max(lv, manual);
    } else if (mode === "thinking") {
      lv = 0.10 + 0.06 * Math.sin(t * 3.2);
    } else if (mode === "connecting") {
      lv = 0.07 + 0.04 * Math.sin(t * 2.4);
    }
    return Math.max(0, Math.min(1, lv));
  }
  function histAt(tau) { return hist[(histI - Math.min(hist.length - 1, Math.round(tau * fps)) + hist.length * 2) % hist.length]; }

  /* ---------- drawing ---------- */
  function drawFrame(t) {
    var ls = level;
    var breath = 0.5 + 0.5 * Math.sin(t * TAU / 5.2), breath2 = 0.5 + 0.5 * Math.sin(t * TAU / 3.1 + 1);
    var idleScale = 1 + 0.045 * breath + 0.015 * breath2;
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1; ctx.filter = "none";
    ctx.clearRect(0, 0, W, H);

    // soft lavender halo under the burst
    var g = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * (0.95 + 0.2 * ls) * idleScale);
    g.addColorStop(0, "rgba(120,104,236,.30)"); g.addColorStop(0.35, "rgba(130,150,250,.13)"); g.addColorStop(1, "rgba(150,170,250,0)");
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);

    fctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    fctx.globalCompositeOperation = "source-over";
    fctx.clearRect(0, 0, W, H);
    fctx.lineCap = "round"; fctx.lineJoin = "round";
    var rip = new Float32Array(NSEG + 1), k;
    for (k = 0; k <= NSEG; k++) rip[k] = histAt((k / NSEG) * 0.55);
    var nDraw = Math.max(200, Math.floor(NF * quality));
    var spd = 1 + 1.6 * ls, amp = 1 + 1.1 * ls;
    var baseA = 0.62 * Math.sqrt(NF / nDraw);
    var f, px, py, len, hb, s, ss, w, ang, rr, x, y, fade, c, a, col;
    for (i = 0; i < nDraw; i++) {
      f = F[i]; px = 0; py = 0;
      len = f.L * R * idleScale * (1 + 0.2 * ls);
      hb = f.hue * 0.55 + f.th / TAU * 0.5 + t * 0.015;
      for (k = 0; k <= NSEG; k++) {
        s = k / NSEG; ss = Math.pow(s, 0.85);
        w = f.a1 * amp * Math.sin(f.f1 * s * 4 + t * f.w1 * spd + f.p1) * ss +
            f.a2 * amp * Math.sin(f.f2 * s * 4 + t * f.w2 * spd + f.p2) * s * s;
        ang = f.th + f.curl * Math.pow(s, 1.4) + w;
        rr = R * f.r0 + s * len * (1 + 0.5 * rip[k] * (0.4 + 0.6 * s));
        x = cx + Math.cos(ang) * rr; y = cy + Math.sin(ang) * rr * 0.97;
        if (k > 0) {
          fade = Math.pow(1 - s, 1.5);
          c = pal(hb + s * 0.28);
          a = baseA * f.al * (0.10 + fade * 1.1) * (1 + 0.5 * ls * (1 - s));
          a *= 0.5 + 0.5 * sm(0, 0.15, s);
          col = c;
          if (f.deep) { col = [40, 46, 110]; a *= 0.8; }
          fctx.strokeStyle = "rgba(" + (col[0] | 0) + "," + (col[1] | 0) + "," + (col[2] | 0) + "," + Math.min(1, a).toFixed(3) + ")";
          fctx.lineWidth = (0.5 + 0.9 * fade) * f.wd * 0.95;
          fctx.beginPath(); fctx.moveTo(px, py); fctx.lineTo(x, y); fctx.stroke();
        }
        px = x; py = y;
      }
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.filter = "blur(" + Math.round(9 * DPR) + "px)"; ctx.globalAlpha = 0.55 + 0.15 * ls; ctx.drawImage(fil, 0, 0);
    ctx.filter = "blur(" + Math.round(2.2 * DPR) + "px)"; ctx.globalAlpha = 0.35; ctx.drawImage(fil, 0, 0);
    ctx.filter = "none"; ctx.globalAlpha = 1; ctx.drawImage(fil, 0, 0);
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);

    // sparks
    var p, u, e, r, life, tw, spr, sz;
    for (i = 0; i < NS; i++) {
      p = S[i];
      u = ((t / p.per + p.ph) % 1 + 1) % 1;
      e = 1 - Math.pow(1 - u, 1.8);
      r = R * (0.08 + p.R * e) * (1 + 0.1 * ls) * idleScale;
      ang = p.th + p.curl * e + Math.sin(t * 0.3 + p.tw) * 0.04;
      x = cx + Math.cos(ang) * r; y = cy + Math.sin(ang) * r * 0.97;
      life = Math.pow(Math.sin(Math.PI * u), 0.8);
      tw = 0.65 + 0.35 * Math.sin(t * p.tws + p.tw);
      col = p.big ? [238, 120, 186] : (p.hue > 0.7 ? [255, 255, 255] : pal(p.hue * 0.6 + 0.1));
      sz = (p.sz * (p.big ? 3.4 : 1.9)) * (0.85 + 0.5 * ls) * (R / 300) + 0.6;
      spr = sprite(col);
      ctx.globalAlpha = Math.min(1, life * tw * (p.big ? 0.55 : 0.85));
      ctx.drawImage(spr, x - sz * 2, y - sz * 2, sz * 4, sz * 4);
    }

    // pearl core with a faint iridescent rim
    ctx.globalAlpha = 1;
    var cr = R * (0.085 + 0.02 * ls) * idleScale * (1 + 0.06 * Math.sin(t * 1.9));
    g = ctx.createRadialGradient(cx, cy, 0, cx, cy, cr * 2.4);
    g.addColorStop(0, "rgba(255,255,255,1)"); g.addColorStop(0.2, "rgba(255,255,255,.9)");
    g.addColorStop(0.45, "rgba(240,236,255,.55)"); g.addColorStop(0.75, "rgba(190,176,255,.16)"); g.addColorStop(1, "rgba(180,170,255,0)");
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, cr * 2.4, 0, TAU); ctx.fill();
    if (ctx.createConicGradient) {
      var rim = ctx.createConicGradient(t * 0.25, cx, cy), q = 0.12 + 0.10 * ls;
      for (k = 0; k < PAL.length; k++) rim.addColorStop(k / 4, "rgba(" + PAL[k].join(",") + "," + q + ")");
      ctx.strokeStyle = rim; ctx.lineWidth = Math.max(1, cr * 0.10); ctx.filter = "blur(1.5px)";
      ctx.beginPath(); ctx.arc(cx, cy, cr * 1.15, 0, TAU); ctx.stroke(); ctx.filter = "none";
    }
  }

  /* ---------- loop ---------- */
  function frame(now) {
    raf = 0;
    if (!running) return;
    var dt = Math.min(0.1, (now - lastNow) / 1000 || 0.016); lastNow = now;
    clock += dt; fps = fps * 0.95 + (1 / Math.max(dt, 0.004)) * 0.05;
    var raw = rawLevel(clock);
    level += (raw - level) * (raw > level ? Math.min(1, dt * 18) : Math.min(1, dt * 5));
    histI = (histI + 1) % hist.length; hist[histI] = level;
    var t0 = performance.now();
    drawFrame(clock);
    var ms = performance.now() - t0; slow = slow * 0.9 + ms * 0.1;
    if (slow > 14 && quality > 0.3) quality -= 0.02; else if (slow < 7 && quality < 1) quality += 0.01;
    raf = requestAnimationFrame(frame);
  }
  function shouldRun() { return !motionQuery.matches && visible && !document.hidden; }
  function sync() {
    if (shouldRun()) {
      if (!running) { running = true; lastNow = performance.now(); raf = requestAnimationFrame(frame); }
    } else {
      running = false; if (raf) { cancelAnimationFrame(raf); raf = 0; }
      level = 0; drawFrame(1.7);       // calm still frame
    }
  }

  window.NarjisOrb = {
    setMode: function (m) { mode = m || "idle"; },
    setSignal: function (node) { if (node === signal) return; signal = node && node.getByteTimeDomainData ? node : null; sigBuf = null; },
    setLevel: function (v) { manual = Math.max(0, Math.min(1, +v || 0)); }
  };

  if (window.ResizeObserver) new ResizeObserver(resize).observe(canvas); else window.addEventListener("resize", resize);
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(function (en) { visible = en[0].isIntersecting; sync(); }).observe(canvas);
  }
  document.addEventListener("visibilitychange", sync);
  if (motionQuery.addEventListener) motionQuery.addEventListener("change", sync);
  resize();
  canvas.classList.add("is-ready");
  sync();
})();
