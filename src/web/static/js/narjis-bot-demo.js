/* Bot Factory demo chat: posts to /api/demo-bot/<slug>/chat and renders replies as text only. */
(function () {
  "use strict";
  var root = document.getElementById("nbd");
  if (!root) return;
  var slug = root.getAttribute("data-slug");
  var log = document.getElementById("nbdLog");
  var form = document.getElementById("nbdForm");
  var input = document.getElementById("nbdText");
  var busy = false;
  var en = document.documentElement.lang === "en";

  function bubble(text, who) {
    var el = document.createElement("div");
    el.className = "nbd-msg " + (who === "me" ? "nbd-me" : "nbd-bot");
    el.textContent = text;
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
    return el;
  }

  function ask(text) {
    if (busy || !text) return;
    busy = true;
    bubble(text, "me");
    var wait = bubble("…", "bot");
    fetch("/api/demo-bot/" + encodeURIComponent(slug) + "/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: text })
    }).then(function (r) {
      if (r.status === 429) throw new Error("rate");
      if (!r.ok) throw new Error("http");
      return r.json();
    }).then(function (d) {
      wait.textContent = d.reply || (en ? "No answer was returned. Please try another question." : "ما وصلني رد، جرّب سؤالاً آخر.");
    }).catch(function (e) {
      wait.textContent = e.message === "rate" ? (en ? "Too many messages. Try again in a minute." : "رسائل كثيرة خلال وقت قصير، جرّب بعد دقيقة.") : (en ? "Could not connect. Please try again." : "تعذّر الاتصال الآن، حاول مرة أخرى.");
    }).then(function () { busy = false; });
  }

  bubble((en ? "Hi! Ask me a question about the information on this site." : "أهلاً! هذه نسخة تجريبية تجاوب من صفحات الموقع العامة فقط. اسألني."), "bot");
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var t = (input.value || "").trim();
    input.value = "";
    ask(t);
  });
  Array.prototype.forEach.call(document.querySelectorAll(".nbd-ex"), function (b) {
    b.addEventListener("click", function () { ask(b.getAttribute("data-q")); });
  });
})();
