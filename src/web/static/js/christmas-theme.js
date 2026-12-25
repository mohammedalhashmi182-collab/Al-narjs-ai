/* Al-Narjis Christmas overlay. Activates only for data-season="christmas"
   or the preview query ?season=christmas. Safe to remove after the holidays. */
(function () {
  var root = document.documentElement;
  var params = new URLSearchParams(location.search);
  if (params.get("season") === "christmas") root.dataset.season = "christmas";
  if (root.dataset.season !== "christmas") return;

  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var layer = null;

  function dressLogo() {
    var brand = document.querySelector('nav[aria-label] a[dir="ltr"]');
    if (!brand || brand.querySelector("img.narjis-xmas-mark")) return;
    brand.classList.add("narjis-logo-christmas");
    var img = document.createElement("img");
    img.className = "narjis-xmas-mark";
    img.alt = "";
    img.setAttribute("aria-hidden", "true");
    img.src = window.NARJIS_XMAS_LOGO || "/static/season/alnarjis-avatar-christmas.png";
    brand.appendChild(img);
  }

  function snow() {
    if (reduce || layer) return;
    layer = document.createElement("div");
    layer.className = "narjis-snow";
    layer.setAttribute("aria-hidden", "true");
    var n = Math.min(28, window.innerWidth < 640 ? 16 : 26);
    for (var i = 0; i < n; i++) {
      var f = document.createElement("i");
      var size = 5 + Math.round(Math.random() * 5);
      f.style.left = Math.round(Math.random() * 100) + "%";
      f.style.width = size + "px";
      f.style.height = size + "px";
      f.style.animationDuration = (8 + Math.random() * 10).toFixed(2) + "s";
      f.style.animationDelay = (-Math.random() * 12).toFixed(2) + "s";
      f.style.opacity = (0.62 + Math.random() * 0.32).toFixed(2);
      layer.appendChild(f);
    }
    document.body.appendChild(layer);
  }

  function dressEmblem() {
    var video = document.querySelector(".narjis-xmas-emblem video");
    if (!video) return;
    if (reduce) {
      video.pause();
      video.removeAttribute("autoplay");
    }
  }

  function disable() {
    delete root.dataset.season;
    if (layer && layer.parentNode) layer.parentNode.removeChild(layer);
    layer = null;
    document.querySelectorAll("img.narjis-xmas-mark").forEach(function (img) {
      var host = img.parentNode;
      img.remove();
      if (host && host.classList) host.classList.remove("narjis-logo-christmas");
    });
    var video = document.querySelector(".narjis-xmas-emblem video");
    if (video) video.pause();
  }

  function start() { dressLogo(); dressEmblem(); snow(); }
  if (document.body) start();
  else document.addEventListener("DOMContentLoaded", start);
  window.NarjisSeason = { disable: disable };
})();
