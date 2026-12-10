// Тема: как в системе, с ручным переключателем (запоминается в браузере).
(function () {
  var key = "neuromap-theme";
  var saved = null;
  try { saved = localStorage.getItem(key); } catch (e) {}
  var dark = saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  document.addEventListener("DOMContentLoaded", function () {
    var btn = document.getElementById("theme-toggle");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      try { localStorage.setItem(key, next); } catch (e) {}
      document.dispatchEvent(new CustomEvent("themechange"));
    });
  });
})();
