/* Hover/touch readout for area charts. Everything is pre-rendered by the server; this only
   shows a marker and a tooltip for the nearest point (data-series holds label/value per point). */
(function () {
  "use strict";

  function nearest(xs, target) {
    var best = 0;
    for (var i = 1; i < xs.length; i++) {
      if (Math.abs(xs[i] - target) < Math.abs(xs[best] - target)) best = i;
    }
    return best;
  }

  function show(chart, event) {
    var series = chart._series || (chart._series = JSON.parse(chart.dataset.series));
    var width = parseFloat(chart.dataset.width);
    var height = parseFloat(chart.dataset.height);
    var rect = chart.getBoundingClientRect();
    var ratio = Math.min(Math.max((event.clientX - rect.left) / rect.width, 0), 1);
    var point = series[nearest(series.map(function (p) { return p.x; }), ratio * width)];
    var marker = chart.querySelector(".area-marker");
    var tip = chart.querySelector(".chart-tooltip");
    var left = (point.x / width) * 100 + "%";
    marker.style.left = left;
    marker.firstElementChild.style.top = (point.y / height) * 100 + "%";
    tip.style.left = left;
    tip.textContent = point.label + " · " + point.value;
    chart.classList.add("is-active");
  }

  document.addEventListener("pointermove", function (event) {
    var chart = event.target.closest && event.target.closest(".area[data-series]");
    if (chart) show(chart, event);
  });
  document.addEventListener("pointerout", function (event) {
    var chart = event.target.closest && event.target.closest(".area[data-series]");
    if (chart && !chart.contains(event.relatedTarget)) chart.classList.remove("is-active");
  });
})();
