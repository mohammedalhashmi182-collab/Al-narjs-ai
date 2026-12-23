/* Tabs of the single «عبد الكريم» panel. Any #anchor opens the tab that contains it. */
(function () {
  "use strict";
  var panel = document.getElementById("akPanel");
  if (!panel) return;
  var links = Array.prototype.slice.call(panel.querySelectorAll("[data-ak-tab]"));
  var names = links.map(function (a) { return a.getAttribute("data-ak-tab"); });

  function open(name) {
    panel.setAttribute("data-open", name);
    links.forEach(function (a) {
      if (a.getAttribute("data-ak-tab") === name) {
        a.setAttribute("aria-current", "page");
        var bar = a.parentNode;
        if (bar.scrollWidth > bar.clientWidth) a.scrollIntoView({ block: "nearest", inline: "center" });
      } else a.removeAttribute("aria-current");
    });
  }

  function route(first) {
    var id = "";
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) { id = ""; }
    if (!id) { if (!first) { open("home"); } return; }
    // "clients" is both a tab and a section id; the tab wins.
    if (names.indexOf(id) >= 0) { open(id); window.scrollTo(0, 0); return; }
    var target = document.getElementById(id);
    if (!target) return;
    var box = target.closest("[data-tab]");
    if (box) open(box.getAttribute("data-tab"));
    for (var d = target.closest("details"); d; d = d.parentElement && d.parentElement.closest("details")) d.open = true;
    target.scrollIntoView({ block: "start" });
  }

  window.addEventListener("hashchange", function () { route(false); });
  route(true);
})();
