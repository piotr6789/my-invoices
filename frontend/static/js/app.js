/* Minimal progressive enhancement. The app works without JS; this adds the theme toggle, toasts,
   segmented-control state, copy-to-clipboard and the headline count-up. */
(function () {
  "use strict";

  function setTheme(theme) {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("theme", theme); } catch (e) { /* storage may be unavailable */ }
  }

  function showToast(message) {
    var region = document.querySelector(".toast-region");
    if (!region || !message) return;
    var toast = document.createElement("div");
    toast.className = "toast";
    toast.textContent = message;
    region.appendChild(toast);
    setTimeout(function () { toast.remove(); }, 3200);
  }

  /* Segmented controls: mark the clicked option as pressed (htmx, if present, loads the data). */
  document.addEventListener("click", function (event) {
    var option = event.target.closest(".segmented button");
    if (!option) return;
    option.parentElement.querySelectorAll("button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b === option));
    });
  });

  /* Toast: any element with data-toast="message" shows it for ~3 seconds. */
  document.addEventListener("click", function (event) {
    var trigger = event.target.closest("[data-toast]");
    if (trigger) showToast(trigger.getAttribute("data-toast"));
  });

  /* Server-driven toast: a response header  HX-Trigger: {"toast": "message"}  shows it. */
  document.body.addEventListener("toast", function (event) {
    showToast(event.detail && (event.detail.value || event.detail));
  });

  /* Copy a value (bank account) to the clipboard. */
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy]");
    if (!button) return;
    var value = button.getAttribute("data-copy");
    var done = function () { showToast("Skopiowano numer konta"); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(value).then(done, function () {});
    }
  });

  /* A server-side flash message (after a redirect) is shown as a toast once. */
  document.addEventListener("DOMContentLoaded", function () {
    var flash = document.body.getAttribute("data-flash");
    if (flash) showToast(flash);
  });
  document.addEventListener("page:ready", function (event) {
    if (event.detail.flash) showToast(event.detail.flash);
  });

  /* Count-up for headline values on first load. The server-rendered text is restored at the end,
     so the final figure is always exactly what the server computed. */
  function countUp() {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (document.documentElement.dataset.motion === "off") return;
    var format = new Intl.NumberFormat("pl-PL", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    document.querySelectorAll("[data-countup]").forEach(function (el) {
      var to = parseFloat(el.dataset.countup);
      var from = to * 0.92;
      var final = el.textContent;
      var suffix = " " + (el.dataset.suffix || "");
      var started = performance.now();
      (function tick(now) {
        var t = Math.min((now - started) / 800, 1);
        var eased = 1 - Math.pow(1 - t, 3);
        el.textContent = t < 1 ? format.format(from + (to - from) * eased) + suffix : final;
        if (t < 1) requestAnimationFrame(tick);
      })(started);
    });
  }
  document.addEventListener("DOMContentLoaded", countUp);
  document.addEventListener("page:ready", countUp);

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-theme-toggle]");
    if (!button) return;
    setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  });
})();
