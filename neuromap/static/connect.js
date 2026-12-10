// Кнопки «Копировать» на странице «Подключить Claude»
document.querySelectorAll("[data-copy]").forEach(function (b) {
  b.addEventListener("click", function () {
    var f = document.getElementById(b.dataset.copy);
    f.select();
    var done = function () { b.textContent = "Скопировано"; setTimeout(function () { b.textContent = "Копировать"; }, 1500); };
    if (navigator.clipboard) navigator.clipboard.writeText(f.value).then(done, function () { document.execCommand("copy"); done(); });
    else { document.execCommand("copy"); done(); }
  });
});
