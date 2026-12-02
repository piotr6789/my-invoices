/* Form widgets: a styled drop-down for every <select class="input"> and a calendar for every
   <input data-picker="date|month">. Progressive enhancement: without JS the native controls work.
   The native element stays in the DOM (visually hidden, still submitted and validated), so forms,
   htmx and tests keep talking to it; the widget only reads and writes its value. */
(function () {
  "use strict";

  var MONTHS = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień",
    "wrzesień", "październik", "listopad", "grudzień"];
  var MONTHS_SHORT = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];
  var WEEKDAYS = ["Pn", "Wt", "Śr", "Cz", "Pt", "So", "Nd"];
  var openWidget = null; // only one popup is open at a time

  function el(tag, className, attrs) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    return node;
  }

  function closeOpen() {
    if (openWidget) openWidget.close();
  }

  document.addEventListener("click", function (event) {
    if (openWidget && !openWidget.root.contains(event.target)) closeOpen();
  });
  document.addEventListener("focusin", function (event) {
    if (openWidget && !openWidget.root.contains(event.target)) closeOpen();
  });

  var counter = 0;
  function uid() { counter += 1; return "w" + counter; }

  /* The button's accessible name is the field label followed by the visible value, so the
     visible text is always part of the name (WCAG 2.5.3) and screen readers announce both. */
  function nameButton(button, input, text) {
    var ids = [];
    var explicit = input.getAttribute("aria-label");
    var label = input.id && document.querySelector('label[for="' + input.id + '"]');
    if (label) {
      if (!label.id) label.id = uid();
      ids.push(label.id);
    } else if (explicit) {
      var hidden = el("span", "visually-hidden", { id: uid() });
      hidden.textContent = explicit;
      button.parentNode.insertBefore(hidden, button);
      ids.push(hidden.id);
    }
    if (!text.id) text.id = uid();
    ids.push(text.id);
    button.setAttribute("aria-labelledby", ids.join(" "));
  }

  /* Hide the native control but keep it focusable by form validation and visible to tests. */
  function hideNative(node) {
    node.classList.add("widget__native");
    node.tabIndex = -1;
    node.setAttribute("aria-hidden", "true");
  }

  function positionPopup(root, popup) {
    popup.classList.remove("is-up");
    var rect = popup.getBoundingClientRect();
    var below = window.innerHeight - root.getBoundingClientRect().bottom;
    if (rect.height > below - 12 && root.getBoundingClientRect().top > below) popup.classList.add("is-up");
  }

  /* ---- Select ------------------------------------------------------------------------------ */
  function enhanceSelect(select) {
    if (select.dataset.widget || select.multiple) return;
    select.dataset.widget = "select";
    var root = el("div", "widget select");
    select.parentNode.insertBefore(root, select);
    root.appendChild(select);
    hideNative(select);

    var button = el("button", "input select__button", {
      type: "button", "aria-haspopup": "listbox", "aria-expanded": "false"
    });
    var text = el("span", "select__text");
    button.appendChild(text);
    button.appendChild(el("span", "select__chevron", { "aria-hidden": "true" }));
    var list = el("ul", "popup select__list", { role: "listbox", tabindex: "-1" });
    list.hidden = true;
    root.appendChild(button);
    root.appendChild(list);
    nameButton(button, select, text);

    var active = -1;
    var typed = "";
    var typedTimer = null;

    function options() { return Array.prototype.slice.call(select.options); }
    function sync() {
      var chosen = select.options[select.selectedIndex];
      text.textContent = chosen ? chosen.textContent : "";
      button.classList.toggle("is-placeholder", !!chosen && chosen.value === "");
    }
    function build() {
      list.textContent = "";
      options().forEach(function (option, index) {
        var item = el("li", "select__option", { role: "option", "data-index": String(index) });
        item.textContent = option.textContent;
        item.setAttribute("aria-selected", String(option.selected));
        if (option.disabled) item.setAttribute("aria-disabled", "true");
        list.appendChild(item);
      });
    }
    function highlight(index, scroll) {
      var items = list.children;
      if (!items.length) return;
      active = Math.max(0, Math.min(items.length - 1, index));
      Array.prototype.forEach.call(items, function (item, i) { item.classList.toggle("is-active", i === active); });
      if (scroll !== false) items[active].scrollIntoView({ block: "nearest" });
    }
    function choose(index) {
      var option = select.options[index];
      if (!option || option.disabled) return;
      var changed = select.selectedIndex !== index;
      select.selectedIndex = index;
      sync();
      close();
      button.focus();
      if (changed) select.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function open() {
      if (select.disabled) return;
      closeOpen();
      build();
      list.hidden = false;
      button.setAttribute("aria-expanded", "true");
      root.classList.add("is-open");
      positionPopup(root, list);
      highlight(select.selectedIndex);
      openWidget = api;
    }
    function close() {
      list.hidden = true;
      button.setAttribute("aria-expanded", "false");
      root.classList.remove("is-open");
      if (openWidget === api) openWidget = null;
    }
    var api = { root: root, close: close };

    button.addEventListener("click", function () { if (list.hidden) open(); else close(); });
    list.addEventListener("mousedown", function (event) { event.preventDefault(); });
    list.addEventListener("click", function (event) {
      var item = event.target.closest(".select__option");
      if (item) choose(Number(item.dataset.index));
    });
    list.addEventListener("mousemove", function (event) {
      var item = event.target.closest(".select__option");
      if (item) highlight(Number(item.dataset.index), false);
    });
    button.addEventListener("keydown", function (event) {
      var key = event.key;
      if (list.hidden) {
        if (key === "ArrowDown" || key === "ArrowUp" || key === "Enter" || key === " ") {
          event.preventDefault();
          open();
        }
        return;
      }
      if (key === "ArrowDown") { event.preventDefault(); highlight(active + 1); }
      else if (key === "ArrowUp") { event.preventDefault(); highlight(active - 1); }
      else if (key === "Home") { event.preventDefault(); highlight(0); }
      else if (key === "End") { event.preventDefault(); highlight(list.children.length - 1); }
      else if (key === "Enter" || key === " ") { event.preventDefault(); choose(active); }
      else if (key === "Escape") { event.preventDefault(); close(); }
      else if (key === "Tab") { close(); }
      else if (key.length === 1) {
        typed += key.toLowerCase();
        clearTimeout(typedTimer);
        typedTimer = setTimeout(function () { typed = ""; }, 600);
        var found = options().findIndex(function (o) { return o.textContent.toLowerCase().indexOf(typed) === 0; });
        if (found >= 0) highlight(found);
      }
    });
    select.addEventListener("change", sync);
    sync();
  }

  /* ---- Calendar ---------------------------------------------------------------------------- */
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function iso(y, m, d) { return y + "-" + pad(m + 1) + "-" + pad(d); }

  function parseValue(value, kind) {
    var match = kind === "month" ? /^(\d{4})-(\d{2})$/.exec(value || "") : /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || "");
    if (!match) return null;
    return { y: Number(match[1]), m: Number(match[2]) - 1, d: kind === "month" ? 1 : Number(match[3]) };
  }

  function display(value, kind) {
    var parsed = parseValue(value, kind);
    if (!parsed) return "";
    if (kind === "month") return MONTHS[parsed.m] + " " + parsed.y;
    return pad(parsed.d) + "." + pad(parsed.m + 1) + "." + parsed.y;
  }

  function enhancePicker(input) {
    if (input.dataset.widget) return;
    input.dataset.widget = "picker";
    var kind = input.dataset.picker === "month" ? "month" : "date";
    var root = el("div", "widget picker");
    input.parentNode.insertBefore(root, input);
    root.appendChild(input);
    hideNative(input);
    input.removeAttribute("placeholder");

    var button = el("button", "input picker__button", {
      type: "button", "aria-haspopup": "dialog", "aria-expanded": "false"
    });
    var text = el("span", "picker__text");
    button.appendChild(text);
    button.appendChild(el("span", "picker__icon", { "aria-hidden": "true" }));
    var popup = el("div", "popup picker__popup", { role: "dialog", "aria-label": kind === "month" ? "Wybór miesiąca" : "Wybór daty" });
    popup.hidden = true;
    root.appendChild(button);
    root.appendChild(popup);
    nameButton(button, input, text);

    var view = { y: 0, m: 0, mode: kind === "month" ? "months" : "days" };
    var focused = null; // date focused with the keyboard (days mode)

    function sync() {
      var shown = display(input.value, kind);
      text.textContent = shown || (kind === "month" ? "Wybierz miesiąc" : "Wybierz datę");
      button.classList.toggle("is-placeholder", !shown);
    }
    function commit(value) {
      var changed = input.value !== value;
      input.value = value;
      sync();
      close();
      button.focus();
      if (changed) {
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }
    function nav(label, onClick, glyph) {
      var b = el("button", "picker__nav", { type: "button", "aria-label": label });
      b.textContent = glyph;
      b.addEventListener("click", onClick);
      return b;
    }
    function render() {
      popup.textContent = "";
      var head = el("div", "picker__head");
      var title = el("button", "picker__title", { type: "button", "aria-live": "polite" });
      if (view.mode === "days") {
        title.textContent = MONTHS[view.m] + " " + view.y;
        title.title = "Wybierz miesiąc i rok";
        title.addEventListener("click", function () { view.mode = "months"; render(); });
        head.appendChild(nav("Poprzedni miesiąc", function () { shift(-1); }, "‹"));
        head.appendChild(title);
        head.appendChild(nav("Następny miesiąc", function () { shift(1); }, "›"));
      } else {
        title.textContent = String(view.y);
        title.disabled = true;
        head.appendChild(nav("Poprzedni rok", function () { view.y -= 1; render(); }, "‹"));
        head.appendChild(title);
        head.appendChild(nav("Następny rok", function () { view.y += 1; render(); }, "›"));
      }
      popup.appendChild(head);
      popup.appendChild(view.mode === "days" ? renderDays() : renderMonths());
      if (kind === "date") {
        var foot = el("div", "picker__foot");
        var today = el("button", "picker__link", { type: "button" });
        today.textContent = "Dziś";
        today.addEventListener("click", function () {
          var t = new Date();
          commit(iso(t.getFullYear(), t.getMonth(), t.getDate()));
        });
        foot.appendChild(today);
        if (!input.required) {
          var clear = el("button", "picker__link", { type: "button" });
          clear.textContent = "Wyczyść";
          clear.addEventListener("click", function () { commit(""); });
          foot.appendChild(clear);
        }
        popup.appendChild(foot);
      }
    }
    function shift(delta) {
      var d = new Date(view.y, view.m + delta, 1);
      view.y = d.getFullYear();
      view.m = d.getMonth();
      render();
    }
    function renderMonths() {
      var grid = el("div", "picker__months", { role: "grid" });
      var current = parseValue(input.value, kind);
      var now = new Date();
      MONTHS_SHORT.forEach(function (name, m) {
        var b = el("button", "picker__cell picker__cell--month", { type: "button", "data-m": String(m) });
        b.textContent = name;
        if (current && current.y === view.y && current.m === m) b.setAttribute("aria-pressed", "true");
        if (now.getFullYear() === view.y && now.getMonth() === m) b.classList.add("is-today");
        b.addEventListener("click", function () {
          if (kind === "month") commit(view.y + "-" + pad(m + 1));
          else { view.m = m; view.mode = "days"; render(); focusDay(); }
        });
        grid.appendChild(b);
      });
      return grid;
    }
    function renderDays() {
      var wrap = el("div", "picker__days");
      var week = el("div", "picker__week");
      WEEKDAYS.forEach(function (w) { var s = el("span"); s.textContent = w; week.appendChild(s); });
      wrap.appendChild(week);
      var grid = el("div", "picker__grid", { role: "grid" });
      var first = new Date(view.y, view.m, 1);
      var offset = (first.getDay() + 6) % 7; // Monday first
      var current = parseValue(input.value, kind);
      var now = new Date();
      for (var i = 0; i < 42; i++) {
        var date = new Date(view.y, view.m, 1 - offset + i);
        var b = el("button", "picker__cell", { type: "button", tabindex: "-1" });
        b.textContent = String(date.getDate());
        var value = iso(date.getFullYear(), date.getMonth(), date.getDate());
        b.dataset.value = value;
        if (date.getMonth() !== view.m) b.classList.add("is-outside");
        if (date.getDay() === 0 || date.getDay() === 6) b.classList.add("is-weekend");
        if (date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth() && date.getDate() === now.getDate()) b.classList.add("is-today");
        if (current && value === iso(current.y, current.m, current.d)) b.setAttribute("aria-pressed", "true");
        b.addEventListener("click", function (event) { commit(event.currentTarget.dataset.value); });
        grid.appendChild(b);
      }
      wrap.appendChild(grid);
      return wrap;
    }
    function focusDay(value) {
      var target = value || focused || input.value || iso(view.y, view.m, 1);
      var node = popup.querySelector('.picker__cell[data-value="' + target + '"]') ||
        popup.querySelector(".picker__cell:not(.is-outside)");
      if (node) {
        popup.querySelectorAll(".picker__cell[tabindex='0']").forEach(function (n) { n.tabIndex = -1; });
        node.tabIndex = 0;
        node.focus();
        focused = node.dataset.value;
      }
    }
    function open() {
      closeOpen();
      var current = parseValue(input.value, kind) || (function () { var t = new Date(); return { y: t.getFullYear(), m: t.getMonth(), d: t.getDate() }; })();
      view.y = current.y;
      view.m = current.m;
      view.mode = kind === "month" ? "months" : "days";
      focused = kind === "date" ? iso(current.y, current.m, current.d) : null;
      render();
      popup.hidden = false;
      button.setAttribute("aria-expanded", "true");
      root.classList.add("is-open");
      positionPopup(root, popup);
      openWidget = api;
      if (view.mode === "days") focusDay();
    }
    function close() {
      popup.hidden = true;
      button.setAttribute("aria-expanded", "false");
      root.classList.remove("is-open");
      if (openWidget === api) openWidget = null;
    }
    var api = { root: root, close: close };

    button.addEventListener("click", function () { if (popup.hidden) open(); else close(); });
    button.addEventListener("keydown", function (event) {
      if (popup.hidden && (event.key === "ArrowDown" || event.key === "ArrowUp")) { event.preventDefault(); open(); }
    });
    popup.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { event.preventDefault(); close(); button.focus(); return; }
      var cell = event.target.closest(".picker__cell");
      if (!cell || view.mode !== "days" || !cell.dataset.value) return;
      var delta = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
      var current = parseValue(cell.dataset.value, "date");
      var next = null;
      if (delta) next = new Date(current.y, current.m, current.d + delta);
      else if (event.key === "PageUp") next = new Date(current.y, current.m - 1, current.d);
      else if (event.key === "PageDown") next = new Date(current.y, current.m + 1, current.d);
      else if (event.key === "Home") next = new Date(current.y, current.m, current.d - ((new Date(current.y, current.m, current.d).getDay() + 6) % 7));
      else if (event.key === "End") next = new Date(current.y, current.m, current.d + (6 - ((new Date(current.y, current.m, current.d).getDay() + 6) % 7)));
      if (!next) return;
      event.preventDefault();
      view.y = next.getFullYear();
      view.m = next.getMonth();
      var value = iso(next.getFullYear(), next.getMonth(), next.getDate());
      render();
      focusDay(value);
    });
    input.addEventListener("change", sync);
    sync();
  }

  function enhance(scope) {
    scope.querySelectorAll("select.input").forEach(enhanceSelect);
    scope.querySelectorAll("input[data-picker]").forEach(enhancePicker);
  }

  document.addEventListener("DOMContentLoaded", function () {
    enhance(document);
    /* htmx swaps and added invoice lines bring new controls. */
    new MutationObserver(function (mutations) {
      mutations.forEach(function (mutation) {
        mutation.addedNodes.forEach(function (node) {
          if (node.nodeType !== 1) return;
          if (node.matches && node.matches("select.input")) enhanceSelect(node);
          else if (node.matches && node.matches("input[data-picker]")) enhancePicker(node);
          if (node.querySelectorAll) enhance(node);
        });
      });
    }).observe(document.body, { childList: true, subtree: true });
  });
})();
