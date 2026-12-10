// Экран графа: загрузка элементов, три раскладки, поиск, фильтры, карточка узла.
// Пользовательский текст выводится только через textContent.
(function () {
  "use strict";
  var page = document.querySelector(".graph-page");
  var provider = page.dataset.provider;
  var panel = document.getElementById("panel");
  var state = { layout: "net", group: "topic" };
  var cy = null;

  function css(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function short(s, n) {
    s = s || "";
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  }

  function fmtDate(iso) {
    if (!iso) return "—";
    var d = new Date(iso);
    return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function fmtSize(b) {
    if (!b) return "";
    if (b < 1024) return b + " Б";
    if (b < 1048576) return Math.round(b / 1024) + " КБ";
    return (b / 1048576).toFixed(1) + " МБ";
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function styles() {
    var line = css("--line"), accent = css("--accent"), bg = css("--panel");
    var edge = document.documentElement.dataset.theme === "dark" ? "#6b6a60" : "#8c8679";
    return [
      { selector: "node", style: {
          "label": "data(short)", "font-size": 13, "color": "#1d1b17", "text-wrap": "wrap",
          "text-max-width": 140, "text-valign": "center", "text-halign": "center",
          "shape": "round-rectangle", "width": "label", "height": "label", "padding": 8,
          "border-width": 1, "border-color": "rgba(0,0,0,.25)", "font-family": "Inter, system-ui, sans-serif" } },
      { selector: "node[kind='provider']", style: {
          "background-color": css("--n-provider"), "font-size": 22, "font-weight": 700, "padding": 18,
          "border-width": 2, "border-color": "#1d1b17", "shape": "rectangle" } },
      { selector: "node[kind='topic']", style: {
          "background-color": css("--n-topic"), "font-size": 15, "font-weight": 600, "padding": 12 } },
      { selector: "node[kind='month']", style: {
          "background-color": css("--n-month"), "font-size": 15, "font-weight": 600, "padding": 12 } },
      { selector: "node[kind='chat']", style: { "background-color": css("--n-chat"), "shape": "rectangle" } },
      { selector: "node[kind='file']", style: {
          "background-color": css("--n-file"), "font-family": "ui-monospace, Menlo, monospace",
          "font-size": 11, "shape": "rectangle", "padding": 5 } },
      { selector: "edge", style: {
          "width": 1.2, "line-color": edge,
          "curve-style": "unbundled-bezier", "control-point-distances": 18, "control-point-weights": 0.5,
          "target-arrow-shape": "triangle", "target-arrow-color": edge,
          "arrow-scale": 0.7, "opacity": 0.85 } },
      { selector: "edge[target ^= 'f:']", style: { "line-style": "dashed" } },
      { selector: ".dim", style: { "opacity": 0.12 } },
      { selector: ".hit", style: { "border-width": 3, "border-color": accent } },
      { selector: "node:selected", style: { "border-width": 3, "border-color": accent, "overlay-opacity": 0 } },
      { selector: ".hidden", style: { "display": "none" } },
      { selector: "core", style: { "active-bg-color": accent, "selection-box-color": bg, "selection-box-border-color": line } }
    ];
  }

  function timelinePositions(c) {
    var pos = {};
    var months = c.nodes("[kind='month']").sort(function (a, b) { return a.data("key") < b.data("key") ? -1 : 1; });
    var colW = 200;
    var x0 = -((months.length - 1) * colW) / 2;
    pos["p:" + provider] = { x: 0, y: -170 };
    months.forEach(function (m, i) {
      var x = x0 + i * colW;
      pos[m.id()] = { x: x, y: -40 };
      var chats = m.outgoers("node[kind='chat']").sort(function (a, b) {
        return (a.data("created") || "") < (b.data("created") || "") ? -1 : 1;
      });
      chats.forEach(function (ch, j) {
        pos[ch.id()] = { x: x, y: 50 + j * 64 };
        ch.outgoers("node[kind='file']").forEach(function (f, k) {
          if (!pos[f.id()]) pos[f.id()] = { x: x + 88, y: 50 + j * 64 + 26 + k * 18 };
        });
      });
    });
    c.nodes().forEach(function (n) { if (!pos[n.id()]) pos[n.id()] = { x: 0, y: 0 }; });
    return pos;
  }

  function radialPositions(c) {
    var pos = {};
    var root = c.nodes("[kind='provider']");
    pos[root.id()] = { x: 0, y: 0 };
    var groups = c.nodes("[kind='topic'],[kind='month']");
    var T = Math.max(groups.length, 1);
    var total = c.nodes("[kind='chat']").length || 1;
    var R1 = 260 + total * 4;
    var acc = 0;
    groups.forEach(function (g) {
      var chats = g.outgoers("node[kind='chat']");
      var share = Math.max(chats.length, 1) / total;
      var a = (acc + share / 2) * 2 * Math.PI;
      acc += share;
      var gx = Math.cos(a) * R1, gy = Math.sin(a) * R1;
      pos[g.id()] = { x: gx, y: gy };
      var spread = Math.min(Math.PI * 0.9, share * 2 * Math.PI * 1.6 + 0.3);
      chats.forEach(function (ch, j) {
        var t = chats.length === 1 ? 0 : (j / (chats.length - 1) - 0.5) * spread;
        var r = 200 + (j % 3) * 60;
        pos[ch.id()] = { x: gx + Math.cos(a + t) * r, y: gy + Math.sin(a + t) * r };
      });
    });
    c.nodes("[kind='file']").forEach(function (f) {
      var owners = f.incomers("node[kind='chat']");
      var x = 0, y = 0;
      owners.forEach(function (o) { x += pos[o.id()].x; y += pos[o.id()].y; });
      x /= owners.length || 1; y /= owners.length || 1;
      var len = Math.sqrt(x * x + y * y) || 1;
      pos[f.id()] = { x: x + (x / len) * 90, y: y + (y / len) * 90 };
    });
    c.nodes().forEach(function (n) { if (!pos[n.id()]) pos[n.id()] = { x: 0, y: 0 }; });
    return pos;
  }

  function runLayout() {
    if (!cy) return;
    var opts;
    if (state.layout === "tree") {
      opts = { name: "breadthfirst", circle: true, roots: "#p\\:" + provider, spacingFactor: 1.05, animate: false, padding: 40 };
    } else if (state.layout === "time") {
      var pos = timelinePositions(cy);
      opts = { name: "preset", positions: function (n) { return pos[n.id()]; }, padding: 40, animate: false };
    } else {
      var rp = radialPositions(cy);
      opts = { name: "preset", positions: function (n) { return rp[n.id()]; }, padding: 30, animate: false };
    }
    clearFocus();
    cy.layout(opts).run();
    applyFileToggle();
  }

  function applyFileToggle() {
    var show = document.getElementById("files").checked;
    cy.nodes("[kind='file']").toggleClass("hidden", !show);
  }

  function load() {
    var params = new URLSearchParams({ group: state.group });
    var f = document.getElementById("from").value, t = document.getElementById("to").value;
    if (f) params.set("from", f);
    if (t) params.set("to", t);
    return fetch("/api/graph/" + encodeURIComponent(provider) + "?" + params.toString(), { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        data.nodes.forEach(function (n) {
          var d = n.data;
          var max = d.kind === "chat" ? 34 : d.kind === "file" ? 24 : 40;
          d.short = short(d.label, max) + (d.kind === "topic" || d.kind === "month" ? "\n" + d.count + " чат." : "");
        });
        if (cy) cy.destroy();
        cy = cytoscape({ container: document.getElementById("cy"), elements: data, style: styles(),
          wheelSensitivity: 0.25, minZoom: 0.15, maxZoom: 3 });
        cy.on("tap", "node", function (e) { select(e.target); });
        cy.on("tap", function (e) { if (e.target === cy) clearFocus(); });
        runLayout();
        search();
      })
      .catch(function () { showMessage("Не удалось загрузить граф", "Обновите страницу или войдите снова."); });
  }

  function clearFocus() {
    cy.elements().removeClass("dim");
  }

  function focus(node) {
    var hood = node.closedNeighborhood();
    if (node.data("kind") === "topic" || node.data("kind") === "month") {
      hood = hood.union(node.outgoers("node").outgoers());
    }
    cy.elements().addClass("dim");
    hood.removeClass("dim");
  }

  function showMessage(title, text) {
    panel.replaceChildren(el("div", "kind", "сообщение"), el("h2", null, title), el("p", "empty", text));
  }

  function chatList(nodes) {
    var ul = el("ul", "chatlist");
    nodes.forEach(function (n) {
      var li = el("li");
      var a = el("a", null, n.data("label"));
      a.href = "#";
      a.addEventListener("click", function (ev) { ev.preventDefault(); cy.$id(n.id()).select(); select(n); cy.animate({ center: { eles: n }, duration: 250 }); });
      li.appendChild(a);
      ul.appendChild(li);
    });
    return ul;
  }

  function select(node) {
    focus(node);
    var kind = node.data("kind");
    if (kind === "chat") return showChat(node.data("db_id"));
    var kinds = { provider: "нейросеть", topic: "тема", month: "месяц", file: "файл" };
    var parts = [el("div", "kind", kinds[kind]), el("h2", null, node.data("label"))];
    var chats;
    if (kind === "file") {
      chats = node.incomers("node[kind='chat']");
      parts.push(el("p", "meta", "Встречается в чатах: " + chats.length));
    } else if (kind === "provider") {
      chats = cy.nodes("[kind='chat']");
      parts.push(el("p", "meta", "Чатов: " + chats.length + " · тем/месяцев: " + node.outgoers("node").length +
        " · файлов: " + cy.nodes("[kind='file']").length));
      chats = chats.slice(0, 0);
    } else {
      chats = node.outgoers("node[kind='chat']");
      parts.push(el("p", "meta", "Чатов: " + chats.length));
    }
    if (chats.length) parts.push(chatList(chats));
    panel.replaceChildren.apply(panel, parts);
  }

  function showChat(id) {
    panel.replaceChildren(el("div", "kind", "чат"), el("p", "empty", "Загрузка…"));
    fetch("/api/chat/" + id, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (c) {
        var dl = el("dl");
        [["Нейросеть", c.provider], ["Создан", fmtDate(c.created_at)], ["Обновлён", fmtDate(c.updated_at)],
         ["Сообщений", String(c.message_count)], ["Тема", c.topic || "—"]].forEach(function (p) {
          dl.appendChild(el("dt", null, p[0])); dl.appendChild(el("dd", null, p[1]));
        });
        var parts = [el("div", "kind", "чат"), el("h2", null, c.title), dl];
        parts.push(el("h3", null, "Файлы"));
        if (c.files.length) {
          var ul = el("ul", "files");
          c.files.forEach(function (f) { ul.appendChild(el("li", null, f.name + (f.size ? " · " + fmtSize(f.size) : ""))); });
          parts.push(ul);
        } else parts.push(el("p", "empty", "Нет прикреплённых файлов"));
        parts.push(el("h3", null, "Начало чата"));
        c.messages.forEach(function (m) {
          var d = el("div", "msg" + (m.role === "user" ? " user" : ""));
          d.appendChild(el("span", "who", (m.role === "user" ? "вы" : c.provider) + (m.created_at ? " · " + fmtDate(m.created_at) : "")));
          d.appendChild(document.createTextNode(short(m.text, 600)));
          parts.push(d);
        });
        if (c.message_count > c.messages.length) parts.push(el("p", "empty", "…и ещё " + (c.message_count - c.messages.length) + " сообщ."));
        panel.replaceChildren.apply(panel, parts);
      })
      .catch(function () { showMessage("Чат не найден", "Возможно, данные были удалены."); });
  }

  function search() {
    var q = document.getElementById("q").value.trim().toLowerCase();
    cy.nodes().removeClass("hit");
    if (!q) { clearFocus(); return null; }
    var hits = cy.nodes().filter(function (n) {
      return (n.data("kind") === "chat" || n.data("kind") === "file") && (n.data("label") || "").toLowerCase().indexOf(q) >= 0;
    });
    hits.addClass("hit");
    cy.elements().addClass("dim");
    hits.closedNeighborhood().removeClass("dim");
    return hits;
  }

  document.querySelectorAll(".seg button").forEach(function (b) {
    b.addEventListener("click", function () {
      document.querySelectorAll(".seg button").forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); });
      var layout = b.dataset.layout;
      var group = layout === "time" ? "month" : "topic";
      state.layout = layout;
      if (group !== state.group) { state.group = group; load(); } else runLayout();
    });
  });
  document.getElementById("q").addEventListener("input", search);
  document.getElementById("q").addEventListener("keydown", function (e) {
    if (e.key === "Enter") { var h = search(); if (h && h.length) cy.animate({ fit: { eles: h.closedNeighborhood(), padding: 80 }, duration: 300 }); }
  });
  document.getElementById("files").addEventListener("change", applyFileToggle);
  document.getElementById("from").addEventListener("change", load);
  document.getElementById("to").addEventListener("change", load);
  document.getElementById("fit").addEventListener("click", function () { cy.animate({ fit: { padding: 40 }, duration: 250 }); });
  document.addEventListener("themechange", function () { if (cy) cy.style(styles()); });
  load();
})();
