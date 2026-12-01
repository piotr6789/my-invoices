/* Set the theme before first paint to avoid a flash: saved choice, otherwise dark (the default). */
(function () {
  var theme = "dark";
  try { theme = localStorage.getItem("theme") || theme; } catch (e) {}
  if (theme !== "light" && theme !== "dark") theme = "dark";
  try {
    var forced = new URLSearchParams(location.search).get("theme"); /* ?theme=light|dark: preview only */
    if (forced === "light" || forced === "dark") theme = forced;
  } catch (e) {}
  try {
    if (new URLSearchParams(location.search).get("motion") === "off") document.documentElement.dataset.motion = "off";
  } catch (e) {}
  document.documentElement.dataset.theme = theme;
})();
