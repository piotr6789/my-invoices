/* Web Vitals beacon: measures LCP, FCP, CLS, INP and TTFB with the browser's own observers and
   sends one tiny sample per metric to this app's /vitals when the page is hidden. No third party,
   no identifiers: only the metric name, its value and the page path. Values are in seconds
   (CLS is unitless). */
(function () {
  "use strict";
  if (!("PerformanceObserver" in window) || !navigator.sendBeacon) return;

  var values = {};
  var sent = false;
  var landed = location.pathname; // the measurements belong to the page that was loaded

  function observe(type, handler, options) {
    try {
      var observer = new PerformanceObserver(function (list) { handler(list.getEntries()); });
      observer.observe(Object.assign({ type: type, buffered: true }, options || {}));
    } catch (e) { /* the entry type is not supported by this browser */ }
  }

  observe("largest-contentful-paint", function (entries) {
    var last = entries[entries.length - 1];
    values.lcp = last.startTime / 1000;
  });
  observe("paint", function (entries) {
    entries.forEach(function (entry) {
      if (entry.name === "first-contentful-paint") values.fcp = entry.startTime / 1000;
    });
  });
  observe("layout-shift", function (entries) {
    entries.forEach(function (entry) {
      if (!entry.hadRecentInput) values.cls = (values.cls || 0) + entry.value;
    });
  });
  observe("event", function (entries) {
    entries.forEach(function (entry) {
      if (entry.interactionId) values.inp = Math.max(values.inp || 0, entry.duration / 1000);
    });
  }, { durationThreshold: 40 });

  var navigation = performance.getEntriesByType("navigation")[0];
  if (navigation) values.ttfb = navigation.responseStart / 1000;

  function flush() {
    if (sent) return;
    sent = true;
    Object.keys(values).forEach(function (name) {
      var body = JSON.stringify({ name: name, value: values[name], path: landed });
      navigator.sendBeacon("/vitals", new Blob([body], { type: "application/json" }));
    });
  }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") flush();
  });
  window.addEventListener("pagehide", flush);
})();
