/* Al Narjis voice-agent orb: a liquid-glass sphere.
   A glossy, fluid blob whose surface softly morphs, with colour clouds (lavender,
   periwinkle, aqua, soft pink, deep indigo shadow, pearl highlights) flowing inside.
   It breathes slowly at rest and deforms and ripples with the voice level.
   WebGL fragment shader on a transparent canvas, so the page's own pale background shows
   through. If WebGL is missing it draws a still gradient circle with Canvas2D.
   No libraries, no network, no particles. Palette only from the site.

   API (all calls are optional and safe if this file is missing):
     NarjisOrb.mount(canvas?)                  // auto-mounts #voiceOrb on load
     NarjisOrb.setMode("idle"|"connecting"|"listening"|"thinking"|"speaking")
     NarjisOrb.setSignal(analyserNodeOrNull)   // Web Audio AnalyserNode drives the level
     NarjisOrb.setLevel(0..1)                  // manual level when there is no analyser
     NarjisOrb.renderAt(seconds, levelFn?, cool?) // deterministic frame (with NarjisOrb.freeze(true)), previews/tests
   prefers-reduced-motion: one calm still frame, no animation loop. */
(function () {
  "use strict";

  var TAU = Math.PI * 2;
  var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

  var VERT = "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
  var FRAG = [
    "#ifdef GL_FRAGMENT_PRECISION_HIGH",
    "precision highp float;",
    "#else",
    "precision mediump float;",
    "#endif",
    "uniform vec2 u_res;uniform float u_ts,u_tf,u_level,u_cool;uniform float u_hist[6];",
    "float hash13(vec3 p){p=fract(p*.1031);p+=dot(p,p.zyx+31.32);return fract((p.x+p.y)*p.z);}",
    "float vn(vec3 p){vec3 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);",
    " return mix(mix(mix(hash13(i),hash13(i+vec3(1,0,0)),f.x),mix(hash13(i+vec3(0,1,0)),hash13(i+vec3(1,1,0)),f.x),f.y),",
    "            mix(mix(hash13(i+vec3(0,0,1)),hash13(i+vec3(1,0,1)),f.x),mix(hash13(i+vec3(0,1,1)),hash13(i+vec3(1,1,1)),f.x),f.y),f.z);}",
    "float fbm(vec3 p){float a=.5,s=0.;for(int i=0;i<OCT;i++){s+=a*vn(p);p=p*2.03+vec3(1.7,9.2,3.1);a*=.5;}return s;}",
    "void main(){",
    " float mn=min(u_res.x,u_res.y);",
    " vec2 p=(gl_FragCoord.xy-.5*u_res)/(.5*mn);",
    " float d=length(p),a=atan(p.y,p.x),L=u_level;",
    " vec2 cs=vec2(cos(a),sin(a));",
    " float breath=.5+.5*sin(u_ts*6.2832/5.2);",
    // morphing outline: slow organic noise on the circle, stronger with voice
    " float n1=vn(vec3(cs*1.15+3.,u_ts*.30))-.5,n2=vn(vec3(cs*2.4+9.,u_ts*.75))-.5;",
    " float disp=(.034+.10*L)*n1*2.+.05*L*n2*2.;",
    " float rp=(u_hist[0]*sin(a*3.+u_ts*2.3)+u_hist[2]*sin(a*5.-u_ts*3.1+1.)+u_hist[4]*sin(a*2.+u_ts*1.7+2.))*.042;",
    " float rb=.66*(1.+.022*breath+.07*L)+disp+rp;",
    " float rho=d/rb;",
    " float aa=1.6*(2./mn)/rb;",
    " float alpha=1.-smoothstep(1.-aa,1.+aa,rho);",
    // soft lavender halo just outside the body
    " float halo=exp(-max(rho-1.,0.)*4.2)*(.13+.16*L)*(1.-alpha)*step(rho,2.2)*(1.-smoothstep(.72,1.,d));",
    " vec3 haloCol=vec3(.62,.58,1.);",
    " if(rho>1.06){gl_FragColor=vec4(haloCol*halo,halo);return;}",
    " float rr=min(rho,1.);float z=sqrt(max(1.-rr*rr,0.));",
    " vec3 n=vec3(p/rb/max(rho,1.)*min(rho,1.),z);",
    // internal swirl bumps + voice ripples on the surface
    " vec3 q=vec3(n.xy*1.25,u_tf*.17);",
    " float f1=fbm(q),f2=fbm(q+vec3(4.1,1.3,0.)+f1*1.3);",
    " n.xy+=(vec2(f1,f2)-.47)*.20;",
    " n.xy+=(p/(d+1e-4))*(u_hist[1]*.10+L*.06)*sin(rho*10.5-u_tf*5.)*(1.-rho*rho);",
    " n=normalize(n);",
    // liquid-glass refraction: colour clouds are sampled through the bent normal
    " vec3 s=vec3(n.xy*.80+p*.30,u_tf*.14)*.95;",
    " float w1=fbm(s);",
    " float w2=fbm(s*1.3+vec3(w1*2.2,-w1*1.5,3.)+vec3(0.,0.,u_tf*.09));",
    " float w3=fbm(s*.9+vec3(w2*2.,8.,1.)+vec3(u_tf*.05,0.,0.));",
    " vec3 lav=vec3(.64,.54,.98),peri=vec3(.42,.58,1.),aqua=vec3(.34,.82,.92),pink=vec3(.98,.58,.84),ind=vec3(.20,.23,.58),pearl=vec3(.99,.98,1.);",
    " vec3 col=lav;",
    " col=mix(col,peri,smoothstep(.30,.60,w1));",
    " col=mix(col,aqua,smoothstep(.36,.62,w2)*(.8+.5*u_cool));",
    " col=mix(col,pink,smoothstep(.48,.72,w3)*(.85-.45*u_cool));",
    " float shade=clamp(.5-n.y*.55+(1.-z)*.35,0.,1.);",
    " col=mix(col,ind,.60*shade*smoothstep(.34,.66,.5*w1+.5*w2+.08));",
    " float diff=dot(n,normalize(vec3(-.35,.55,.75)));",
    " col*=mix(.80,1.10,clamp(diff*.5+.5,0.,1.));",
    // soft inner glow
    " col=mix(col,pearl,.30*exp(-dot(p-vec2(-.05,.10),p-vec2(-.05,.10))*5.5)*(.7+.5*L));",
    // fresnel rim + glossy environment reflection
    " float fr=pow(1.-z,2.4);",
    " vec3 R=reflect(vec3(0.,0.,-1.),n);",
    " float top=smoothstep(-.3,.9,R.y);",
    " vec3 env=mix(vec3(.66,.64,.96),pearl,top);",
    " env+=pearl*1.1*smoothstep(.42,.05,length((R.xy-vec2(-.34,.52))*vec2(1.,1.5)));",
    " env+=pearl*.5*smoothstep(.16,.0,length((R.xy-vec2(.26,.74))*vec2(1.,2.)));",
    " env+=aqua*.35*smoothstep(.30,.0,length((R.xy-vec2(.40,-.46))*vec2(1.2,1.)));",
    " col=mix(col,env,.16+.55*fr);",
    " col=mix(col,mix(aqua,pearl,.55),.26*fr);",
    " col+=pearl*.35*smoothstep(.93,1.,rho)*(1.-smoothstep(1.,1.05,rho))*.7;",
    " vec3 hv=normalize(normalize(vec3(-.45,.62,.65))+vec3(0.,0.,1.));",
    " col+=pearl*pow(max(dot(n,hv),0.),70.)*.95;",
    " col=clamp(col,0.,1.);",
    " vec3 outc=col*alpha+haloCol*halo;",
    " gl_FragColor=vec4(outc,alpha+halo);",
    "}"
  ].join("\n");

  function sm(a, b, x) { x = Math.min(1, Math.max(0, (x - a) / (b - a))); return x * x * (3 - 2 * x); }

  /* ---------- state shared across mounts ---------- */
  var mode = "idle", signal = null, sigBuf = null, manual = 0;
  var canvas = null, gl = null, ctx2 = null, prog = null, U = {}, lowPower = false;
  var W = 0, H = 0, DPR = 1, scale = 1;
  var frozen = false, level = 0, tShape = 1.7, tFlow = 3.1, cool = 0, running = false, raf = 0, lastNow = 0, visible = true;
  var hist = new Float32Array(150), histI = 0, fps = 60, slowFor = 0;
  var histOut = new Float32Array(6);

  function rawLevel(t) {
    var lv = 0;
    if (mode === "speaking" || mode === "listening") {
      if (signal) {
        if (!sigBuf || sigBuf.length !== signal.fftSize) sigBuf = new Uint8Array(signal.fftSize);
        signal.getByteTimeDomainData(sigBuf);
        var s = 0, v;
        for (var k = 0; k < sigBuf.length; k++) { v = (sigBuf[k] - 128) / 128; s += v * v; }
        lv = Math.sqrt(s / sigBuf.length) * (mode === "speaking" ? 4.2 : 3.4);
        if (mode === "listening") lv = Math.min(0.6, lv);
      } else if (mode === "speaking") {
        // No analyser (browser speech voice): a soft speech-like envelope instead.
        var syl = 0.5 + 0.5 * Math.sin(t * TAU * 3.1 + Math.sin(t * 1.7) * 2);
        var syl2 = 0.5 + 0.5 * Math.sin(t * TAU * 5.3 + 1.3);
        var word = sm(0.12, 0.38, 0.5 + 0.5 * Math.sin(t * TAU * 0.52 + Math.sin(t * 0.9)));
        lv = (0.18 + 0.62 * Math.pow(syl, 1.4) * (0.65 + 0.35 * syl2)) * (0.25 + 0.75 * word);
      } else {
        lv = 0.05;
      }
      if (manual > 0 && !signal) lv = Math.max(lv, manual);
    } else if (mode === "thinking") {
      lv = 0.12 + 0.07 * Math.sin(t * 3.2);
    } else if (mode === "connecting") {
      lv = 0.08 + 0.05 * Math.sin(t * 2.4);
    }
    return Math.max(0, Math.min(1, lv));
  }

  /* ---------- WebGL ---------- */
  function compile(type, src) {
    var sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) { var e = gl.getShaderInfoLog(sh); gl.deleteShader(sh); throw new Error(e); }
    return sh;
  }
  function initGL() {
    var opts = { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false, preserveDrawingBuffer: true };
    gl = canvas.getContext("webgl", opts) || canvas.getContext("experimental-webgl", opts);
    if (!gl) return false;
    try {
      var oct = lowPower ? 3 : 4;
      var vs = compile(gl.VERTEX_SHADER, VERT);
      var fs = compile(gl.FRAGMENT_SHADER, "#define OCT " + oct + "\n" + FRAG);
      prog = gl.createProgram(); gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
      if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
      gl.useProgram(prog);
      var buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      var loc = gl.getAttribLocation(prog, "a"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
      ["u_res", "u_ts", "u_tf", "u_level", "u_cool", "u_hist"].forEach(function (n) { U[n] = gl.getUniformLocation(prog, n); });
      gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND);
      return true;
    } catch (err) {
      gl = null; return false;       // compile problem: caller falls back to Canvas2D
    }
  }
  function drawGL() {
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(U.u_res, canvas.width, canvas.height);
    gl.uniform1f(U.u_ts, tShape); gl.uniform1f(U.u_tf, tFlow);
    gl.uniform1f(U.u_level, level); gl.uniform1f(U.u_cool, cool);
    gl.uniform1fv(U.u_hist, histOut);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /* ---------- Canvas2D fallback: still gradient circle ---------- */
  function drawStill() {
    var c = ctx2, w = canvas.width, h = canvas.height, r = Math.min(w, h) * 0.30, x = w / 2, y = h / 2, g;
    c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, w, h);
    g = c.createRadialGradient(x, y, r * 0.8, x, y, r * 1.9);
    g.addColorStop(0, "rgba(150,130,250,.28)"); g.addColorStop(1, "rgba(150,170,250,0)");
    c.fillStyle = g; c.fillRect(0, 0, w, h);
    g = c.createRadialGradient(x - r * 0.35, y - r * 0.4, r * 0.05, x, y, r);
    g.addColorStop(0, "#fdfcff"); g.addColorStop(0.22, "#cdbfff"); g.addColorStop(0.55, "#8fa8ff");
    g.addColorStop(0.82, "#7a74e6"); g.addColorStop(1, "#4b4fa8");
    c.fillStyle = g; c.beginPath(); c.arc(x, y, r, 0, TAU); c.fill();
    g = c.createLinearGradient(x - r, y + r, x + r, y - r);
    g.addColorStop(0, "rgba(255,182,225,.50)"); g.addColorStop(0.5, "rgba(143,227,240,0)"); g.addColorStop(1, "rgba(143,227,240,.40)");
    c.fillStyle = g; c.beginPath(); c.arc(x, y, r, 0, TAU); c.fill();
    c.strokeStyle = "rgba(255,255,255,.7)"; c.lineWidth = Math.max(1.5, r * 0.025);
    c.beginPath(); c.arc(x, y, r - c.lineWidth / 2, 0, TAU); c.stroke();
  }

  /* ---------- sizing ---------- */
  function resize() {
    if (!canvas) return;
    var box = canvas.getBoundingClientRect();
    W = Math.max(40, Math.round(box.width)); H = Math.max(40, Math.round(box.height));
    DPR = Math.min(lowPower ? 1.25 : 2, window.devicePixelRatio || 1) * scale;
    canvas.width = Math.round(W * DPR); canvas.height = Math.round(H * DPR);
    if (!running) paintStill();
  }
  function paintStill() {
    if (gl) { level = 0; fillHist(null, 1.7); tShape = 1.7; tFlow = 3.1; drawGL(); }
    else if (ctx2) drawStill();
  }
  function fillHist(fn, t) {
    var taus = [0, 0.08, 0.16, 0.26, 0.38, 0.52];
    for (var i = 0; i < 6; i++) histOut[i] = fn ? fn(t - taus[i]) : (hist[(histI - Math.min(hist.length - 1, Math.round(taus[i] * fps)) + hist.length * 2) % hist.length] || 0);
  }

  /* ---------- loop ---------- */
  function frame(now) {
    raf = 0;
    if (!running) return;
    var dt = Math.min(0.1, (now - lastNow) / 1000 || 0.016); lastNow = now;
    var clock = tShape;
    var raw = rawLevel(clock);
    level += (raw - level) * (raw > level ? Math.min(1, dt * 14) : Math.min(1, dt * 4));
    tShape += dt * (1 + 0.8 * level);
    tFlow += dt * (1 + 1.6 * level + (mode === "thinking" ? 0.9 : 0));
    var target = mode === "listening" ? 1 : 0;
    cool += (target - cool) * Math.min(1, dt * 3);
    histI = (histI + 1) % hist.length; hist[histI] = level;
    fps = fps * 0.95 + (1 / Math.max(dt, 0.004)) * 0.05;
    fillHist(null);
    drawGL();
    // lower detail on slow devices: shrink the render resolution when frames are late
    if (dt > 0.034) slowFor += dt; else slowFor = Math.max(0, slowFor - dt * 0.5);
    if (slowFor > 1.2 && scale > 0.55) { scale = Math.max(0.55, scale * 0.82); slowFor = 0; resize(); }
    raf = requestAnimationFrame(frame);
  }
  function shouldRun() { return !!gl && !frozen && !motionQuery.matches && visible && !document.hidden; }
  function sync() {
    if (shouldRun()) {
      if (!running) { running = true; lastNow = performance.now(); raf = requestAnimationFrame(frame); }
    } else {
      running = false; if (raf) { cancelAnimationFrame(raf); raf = 0; }
      paintStill();
    }
  }

  /* ---------- mount ---------- */
  var observers = false;
  function mount(el) {
    canvas = el || document.getElementById("voiceOrb");
    if (!canvas || !canvas.getContext) return null;
    var cores = navigator.hardwareConcurrency || 8, mem = navigator.deviceMemory || 8;
    var narrow = window.matchMedia && window.matchMedia("(max-width: 720px)").matches;
    lowPower = mem <= 3 || cores <= 4 || (narrow && cores <= 6);
    if (!initGL()) {
      ctx2 = canvas.getContext("2d");
      if (!ctx2) return null;
    }
    canvas.addEventListener("webglcontextlost", function (e) { e.preventDefault(); running = false; if (raf) { cancelAnimationFrame(raf); raf = 0; } gl = null; }, false);
    canvas.addEventListener("webglcontextrestored", function () { if (initGL()) { resize(); sync(); } }, false);
    if (!observers) {
      observers = true;
      if (window.ResizeObserver) new ResizeObserver(resize).observe(canvas); else window.addEventListener("resize", resize);
      if ("IntersectionObserver" in window) new IntersectionObserver(function (en) { visible = en[0].isIntersecting; sync(); }).observe(canvas);
      document.addEventListener("visibilitychange", sync);
      if (motionQuery.addEventListener) motionQuery.addEventListener("change", sync);
    }
    resize();
    canvas.classList.add("is-ready");
    sync();
    return window.NarjisOrb;
  }

  window.NarjisOrb = {
    mount: mount,
    setMode: function (m) { mode = m || "idle"; },
    setSignal: function (node) { if (node === signal) return; signal = node && node.getByteTimeDomainData ? node : null; sigBuf = null; },
    setLevel: function (v) { manual = Math.max(0, Math.min(1, +v || 0)); },
    // deterministic frame for previews and tests: NarjisOrb.renderAt(seconds, function(t){return 0..1})
    // preview/test helper: stop the live loop so renderAt frames are deterministic
    freeze: function (on) { frozen = !!on; sync(); },
    renderAt: function (t, fn, coolValue) {
      if (!gl) { if (ctx2) drawStill(); return; }
      var f = fn || function () { return 0; };
      var ts = 1.7, tf = 3.1, tau, lv;
      for (tau = 0; tau < t; tau += 0.02) { lv = f(tau); ts += 0.02 * (1 + 0.8 * lv); tf += 0.02 * (1 + 1.6 * lv); }
      level = f(t); tShape = ts; tFlow = tf; cool = coolValue || 0;
      fillHist(f, t); drawGL();
    }
  };

  if (document.getElementById("voiceOrb")) mount();
})();
