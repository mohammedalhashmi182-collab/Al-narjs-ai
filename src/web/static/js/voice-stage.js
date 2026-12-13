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
})();
