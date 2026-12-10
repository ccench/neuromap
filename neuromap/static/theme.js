// Тема: тёмная чёрно-белая по умолчанию; светлая — по переключателю (запоминается).
(function () {
  var key = "neuromap-theme";
  var saved = null;
  try { saved = localStorage.getItem(key); } catch (e) {}
  document.documentElement.setAttribute("data-theme", saved === "light" ? "light" : "dark");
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
