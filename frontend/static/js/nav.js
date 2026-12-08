/* Instant navigation: a click on an internal link switches the page at once and shows a skeleton
   until the server answers; only the page area is replaced, so the shell never blinks. Without
   JS (or if anything fails) links behave as ordinary links. */
(function () {
  "use strict";
  if (!window.fetch || !window.history.pushState) return;

  var FILES = /\.(csv|pdf|xml|png|svg|zip)$|\/pdf$/;
  var pending = null;
  var shown = location.pathname + location.search;

  /* Which placeholder resembles the destination. */
  function kind(path) {
    if (path === "/" || path === "/reports") return "dashboard";
    if (path === "/settings/guide") return "cards";
    if (path === "/invoices" || path === "/contractors" || path === "/costs") return "table";
    if (/\/(new|edit)$|^\/settings|^\/contractors\//.test(path)) return "form";
    return "cards";
  }

  function markActive(path) {
    var section = "/" + (path.split("/")[1] || "");
    if (section === "/jpk" || section === "/archive") section = "/month";
    document.querySelectorAll(".nav-link").forEach(function (link) {
      if (link.getAttribute("href") === section) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
  }

  function showSkeleton(path) {
    var template = document.getElementById("skeleton-" + kind(path));
    var page = document.getElementById("page");
    page.replaceChildren(template.content.cloneNode(true));
    page.setAttribute("aria-busy", "true");
  }

  function render(doc) {
    var page = document.getElementById("page");
    var next = doc.getElementById("page");
    document.title = doc.title;
    document.querySelector(".env-banner").textContent = doc.querySelector(".env-banner").textContent;
    var current = doc.querySelector(".sidebar .nav-link[aria-current]");
    markActive(current ? current.getAttribute("href") : "/-");
    page.replaceChildren.apply(page, Array.prototype.slice.call(next.childNodes));
    page.removeAttribute("aria-busy");
    if (window.htmx) window.htmx.process(page);
    document.dispatchEvent(new CustomEvent("page:ready", { detail: { flash: doc.body.dataset.flash, level: doc.body.dataset.flashLevel } }));
  }

  function visit(url, push) {
    if (pending) pending.abort();
    var request = (pending = new AbortController());
    if (push) history.pushState({}, "", url.href);
    shown = url.pathname + url.search;
    markActive(url.pathname);
    showSkeleton(url.pathname);
    window.scrollTo(0, 0);
    document.getElementById("main").focus({ preventScroll: true });
    fetch(url.href, { signal: request.signal, headers: { Accept: "text/html" } })
      .then(function (response) {
        return response.text().then(function (body) {
          var doc = new DOMParser().parseFromString(body, "text/html");
          if (!doc.getElementById("page")) throw new Error("not an app page");
          if (response.redirected) {
            history.replaceState({}, "", response.url);
            shown = new URL(response.url).pathname + new URL(response.url).search;
          }
          render(doc);
        });
      })
      .catch(function (error) {
        if (error.name !== "AbortError") location.replace(url.href);
      });
  }

  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var link = event.target.closest("a[href]");
    if (!link || link.target || link.hasAttribute("download")) return;
    var url = new URL(link.href, location.href);
    if (url.origin !== location.origin || FILES.test(url.pathname)) return;
    if (url.hash && url.pathname + url.search === shown) return; // a jump within the page
    event.preventDefault();
    visit(url, true);
  });

  window.addEventListener("popstate", function () {
    if (location.pathname + location.search !== shown) visit(new URL(location.href), false);
  });
})();
