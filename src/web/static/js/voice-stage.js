/* Voice page extras: mobile menu and live captions that fade in under the orb.
   The call itself lives in voice-live-app.js; this file only reads what it writes to #log. */
(function () {
  "use strict";
  var burger = document.getElementById("vBurger"), links = document.getElementById("vLinks");
  if (burger && links) {
    burger.addEventListener("click", function () {
      var open = !links.classList.contains("open");
      links.classList.toggle("open", open);
      burger.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", function (e) {
      if (!links.contains(e.target) && !burger.contains(e.target)) { links.classList.remove("open"); burger.setAttribute("aria-expanded", "false"); }
    });
  }

  var log = document.getElementById("log"), cap = document.getElementById("caption");
  var panel = document.getElementById("chatPanel");
  if (!log || !cap || !window.MutationObserver) return;
  var hideTimer = 0, last = "";
  function show(text, user) {
    text = (text || "").replace(/\s+/g, " ").trim();
    if (!text) return;
    if (text.length > 160) text = "…" + text.slice(-160);
    if (text !== last) { cap.textContent = text; last = text; }
    cap.classList.toggle("u", !!user);
    cap.classList.add("on");
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () { cap.classList.remove("on"); }, 7000);
  }
  function refresh() {
    // Text chat already shows the log itself; mirroring the reply into the
    // caption (hidden while chat is open) only duplicates its text.
    if (panel && !panel.hidden) { cap.classList.remove("on"); cap.textContent = ""; last = ""; return; }
    var rows = log.querySelectorAll(".row");
    if (!rows.length) { cap.classList.remove("on"); cap.textContent = ""; last = ""; return; }
    var row = rows[rows.length - 1], m = row.querySelector(".m");
    show(m ? m.textContent : "", row.classList.contains("u"));
  }
  new MutationObserver(refresh).observe(log, { childList: true, subtree: true, characterData: true });
  if (panel) new MutationObserver(refresh).observe(panel, { attributes: true, attributeFilter: ["hidden"] });

  /* 3D Holographic Glassy Avatar (WebGL Fresnel glass sphere + orbiting 3D rings + Canvas-2D fallback).
     Zero external CDN dependencies (strict CSP compliant). */
  (function mountHoloAvatar() {
    var wave = document.getElementById("wave");
    if (!wave || wave.querySelector(".holo-canvas")) return;
    var canvas = document.createElement("canvas");
    canvas.className = "holo-canvas";
    canvas.width = 520;
    canvas.height = 520;
    canvas.setAttribute("aria-hidden", "true");
    wave.classList.add("holo-stage");
    wave.appendChild(canvas);

    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var gl = null;
    try {
      gl = canvas.getContext("webgl", { alpha: true, antialias: true, premultipliedAlpha: true });
    } catch (_) { gl = null; }

    function stateBoost() {
      var st = (document.body.getAttribute("data-state") || wave.getAttribute("data-state") || "").toLowerCase();
      if (st.indexOf("speak") >= 0) return 1.85;
      if (st.indexOf("listen") >= 0) return 1.4;
      if (st.indexOf("think") >= 0) return 1.55;
      return 1.0;
    }

    if (gl) {
      var vsSrc = "attribute vec2 p; varying vec2 v; void main(){ v=p; gl_Position=vec4(p,0.0,1.0); }";
      var fsSrc = [
        "precision mediump float;",
        "varying vec2 v; uniform float u_t; uniform float u_b;",
        "float ring(vec2 p, float r, float w, float tilt, float ang){",
        "  float c=cos(ang), s=sin(ang); vec2 q=vec2(p.x*c-p.y*s, p.x*s+p.y*c);",
        "  q.y /= max(0.22, tilt); return exp(-pow((length(q)-r)/w, 2.0));",
        "}",
        "void main(){",
        "  vec2 p = v * 1.28;",
        "  float d = length(p);",
        "  vec3 col = vec3(0.0); float a = 0.0;",
        "  // Outer holographic aura",
        "  float aura = exp(-d*d*2.4) * 0.42;",
        "  col += vec3(0.22, 0.56, 0.98) * aura; a += aura;",
        "  // 3D Glassy Fresnel Sphere",
        "  float R = 0.56 + 0.024 * sin(u_t * 2.4 * u_b);",
        "  if (d < R) {",
        "    float z = sqrt(max(0.0, R*R - d*d)) / R;",
        "    vec3 n = normalize(vec3(p / R, z));",
        "    float fres = pow(1.0 - max(0.0, n.z), 2.3);",
        "    float wave1 = sin(n.x * 7.0 + u_t * 2.1 * u_b) * cos(n.y * 6.0 - u_t * 1.7);",
        "    float wave2 = sin((n.x + n.y) * 10.0 - u_t * 3.0 * u_b);",
        "    vec3 navy = vec3(0.06, 0.18, 0.46);",
        "    vec3 sapph = vec3(0.10, 0.38, 0.98);",
        "    vec3 cyan = vec3(0.28, 0.82, 0.98);",
        "    vec3 violet = vec3(0.56, 0.48, 0.98);",
        "    vec3 base = mix(navy, sapph, 0.45 + 0.35 * n.y + 0.2 * wave1);",
        "    vec3 holo = mix(cyan, violet, 0.5 + 0.5 * sin(u_t + n.x * 3.5 + wave2 * 0.4));",
        "    float spec = pow(max(0.0, dot(n, normalize(vec3(-0.45, 0.62, 0.72)))), 22.0);",
        "    float core = exp(-d*d*7.5) * (0.45 + 0.2 * sin(u_t * 3.2 * u_b));",
        "    vec3 sph = base * 0.82 + holo * (fres * 0.95 + 0.22) + vec3(0.92, 0.97, 1.0) * (spec * 0.95 + core * 0.55);",
        "    float scan = 0.94 + 0.06 * sin(p.y * 90.0 - u_t * 4.0);",
        "    col = mix(col, sph * scan, 0.94); a = max(a, 0.96);",
        "  }",
        "  // 3 tilted 3D holographic glass rings",
        "  float r1 = ring(p, 0.76, 0.022, 0.34, u_t * 0.55);",
        "  float r2 = ring(p, 0.84, 0.018, 0.28, -u_t * 0.42 + 1.1);",
        "  float r3 = ring(p, 0.68, 0.016, 0.42, u_t * 0.31 + 2.2);",
        "  col += vec3(0.32, 0.84, 1.0) * r1 * 0.85;",
        "  col += vec3(0.62, 0.54, 1.0) * r2 * 0.75;",
        "  col += vec3(0.86, 0.95, 1.0) * r3 * 0.65;",
        "  a = clamp(a + (r1 + r2 + r3) * 0.7, 0.0, 1.0);",
        "  gl_FragColor = vec4(col * a, a);",
        "}"
      ].join("\n");
      function compile(type, src) {
        var sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh);
        return gl.getShaderParameter(sh, gl.COMPILE_STATUS) ? sh : null;
      }
      var vs = compile(gl.VERTEX_SHADER, vsSrc), fs = compile(gl.FRAGMENT_SHADER, fsSrc);
      if (vs && fs) {
        var prog = gl.createProgram();
        gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
        if (gl.getProgramParameter(prog, gl.LINK_STATUS)) {
          gl.useProgram(prog);
          var buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
          gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 1,-1, -1,1, -1,1, 1,-1, 1,1]), gl.STATIC_DRAW);
          var loc = gl.getAttribLocation(prog, "p");
          gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
          var uT = gl.getUniformLocation(prog, "u_t"), uB = gl.getUniformLocation(prog, "u_b");
          var t0 = performance.now();
          function drawGl(now) {
            var t = (now - t0) * 0.001;
            gl.viewport(0, 0, canvas.width, canvas.height);
            gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
            gl.uniform1f(uT, t); gl.uniform1f(uB, stateBoost());
            gl.drawArrays(gl.TRIANGLES, 0, 6);
            if (!reduce) requestAnimationFrame(drawGl);
          }
          requestAnimationFrame(drawGl);
          return;
        }
      }
    }

    // Crisp 3D Holographic Canvas-2D fallback (works even in software/no-WebGL browsers)
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    var start = performance.now();
    function draw2d(now) {
      var t = (now - start) * 0.001, b = stateBoost();
      var w = canvas.width, h = canvas.height, cx = w / 2, cy = h / 2;
      ctx.clearRect(0, 0, w, h);
      var aura = ctx.createRadialGradient(cx, cy, 40, cx, cy, 240);
      aura.addColorStop(0, "rgba(56,189,248,0.42)");
      aura.addColorStop(0.55, "rgba(21,93,252,0.22)");
      aura.addColorStop(1, "rgba(15,45,107,0)");
      ctx.fillStyle = aura; ctx.beginPath(); ctx.arc(cx, cy, 240, 0, Math.PI * 2); ctx.fill();

      var rings = [
        { rx: 195, ry: 66, rot: t * 0.55, color: "rgba(56,189,248,0.78)" },
        { rx: 215, ry: 58, rot: -t * 0.42 + 1.1, color: "rgba(129,140,248,0.72)" },
        { rx: 175, ry: 74, rot: t * 0.31 + 2.2, color: "rgba(224,242,254,0.65)" }
      ];
      rings.forEach(function (rg) {
        ctx.save(); ctx.translate(cx, cy); ctx.rotate(rg.rot);
        ctx.strokeStyle = rg.color; ctx.lineWidth = 3.2;
        ctx.beginPath(); ctx.ellipse(0, 0, rg.rx, rg.ry, 0, 0, Math.PI * 2); ctx.stroke();
        ctx.restore();
      });

      var r = 132 + Math.sin(t * 2.4 * b) * 6;
      var sph = ctx.createRadialGradient(cx - 42, cy - 48, 16, cx, cy, r);
      sph.addColorStop(0, "rgba(224,242,254,0.96)");
      sph.addColorStop(0.28, "rgba(56,189,248,0.88)");
      sph.addColorStop(0.65, "rgba(21,93,252,0.92)");
      sph.addColorStop(1, "rgba(15,45,107,0.96)");
      ctx.fillStyle = sph; ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();

      ctx.strokeStyle = "rgba(224,242,254,0.72)"; ctx.lineWidth = 2.5;
      ctx.beginPath(); ctx.arc(cx, cy, r - 2, 0, Math.PI * 2); ctx.stroke();

      // Inner luminous holographic wave ring
      ctx.strokeStyle = "rgba(255,255,255,0.65)"; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(cx, cy, r * 0.56 + Math.sin(t * 3.1 * b) * 5, 0, Math.PI * 2); ctx.stroke();
      if (!reduce) requestAnimationFrame(draw2d);
    }
    requestAnimationFrame(draw2d);
  })();

})();
