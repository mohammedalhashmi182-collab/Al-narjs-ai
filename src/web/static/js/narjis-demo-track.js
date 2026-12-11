/* Al Narjis demo pages: report what was clicked to alnarjisai.com, which forwards it to PostHog.
   Sends the demo slug (in the URL) and one fixed target name; never text, names or contact details. */
(function () {
  "use strict";
  var me = document.currentScript;
  var slug = me && me.getAttribute("data-slug");
  if (!slug || !/^[a-z0-9][a-z0-9-]{1,80}$/.test(slug)) return;
  var url = "/api/demo-bot/" + slug + "/event";

  function send(target) {
    var body = JSON.stringify({ target: target });
    try {
      if (navigator.sendBeacon && navigator.sendBeacon(url, new Blob([body], { type: "application/json" }))) return;
    } catch (e) { /* fall through to fetch */ }
    try {
      fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body,
                   keepalive: true, credentials: "same-origin" });
    } catch (e) { /* analytics never breaks the page */ }
  }

  function targetOf(el) {
    var tab = el.closest("[data-tab]");
    if (tab) return "tab:" + tab.getAttribute("data-tab");
    if (el.closest(".nd-chip, .nbd-chip, [data-chip]")) return "chip";
    var link = el.closest("a[href]");
    if (link) {
      var href = link.getAttribute("href") || "";
      if (/^mailto:/i.test(href)) return "cta:email";
      if (/\/voice$/.test(href)) return "cta:voice";
      if (/\/pricing$/.test(href)) return "cta:pricing";
      if (/\/home$/.test(href)) return "home";
      return null;
    }
    if (el.closest("#plans")) return "plans";
    if (el.closest("#calc")) return "calc";
    return null;
  }

  document.addEventListener("click", function (event) {
    var target = event.target instanceof Element ? targetOf(event.target) : null;
    if (target) send(target);
  }, true);
  document.addEventListener("submit", function () { send("ask"); }, true);
})();
