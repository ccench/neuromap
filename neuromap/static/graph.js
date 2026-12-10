// Экран графа «Нейрокарта».
// Режимы: «Дерево» (радиальное, как филогенетическое: темы — веера-клады, чаты — листья)
// и «Хронология» (месяцы колонками). Клик по чату разворачивает его в ветки по промптам,
// у промптов — файлы (ваши и созданные нейросетью). Подписи рисуются на своём canvas:
// каждому листу выделен свой угловой сектор (или строка), поэтому подписи не пересекаются.
// Пользовательский текст выводится только через textContent / fillText.
(function () {
  "use strict";
  var page = document.querySelector(".graph-page");
  var provider = page.dataset.provider;
  var panel = document.getElementById("panel");
  var wrap = document.querySelector(".graph-wrap");
  var fansCanvas = document.getElementById("fans");
  var labelsCanvas = document.getElementById("labels");
  var reader = document.getElementById("reader");
  var state = { layout: "scheme", group: "topic" };
  // «Схема» и «Хронология» — карточки с рассчитанной раскладкой (общий движок)
  function cardMode() { return state.layout === "scheme" || state.layout === "time"; }
  var cy = null;
  var expanded = {};      // id чата → данные чата (развёрнут в ветки)
  var chatCache = {};     // id чата → данные /api/chat
  var chatFiles = {};     // id узла чата → имена файлов (для поиска)
  var geometry = { center: { x: 0, y: 0 }, topics: [], subfans: [] };
  var labelBoxes = [];    // нарисованные подписи (для кликов и проверки наложений)
  window.__neuromapLabels = labelBoxes;

  // ---------- утилиты ----------
  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function short(s, n) { s = (s || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; }
  function fmtDate(iso) {
    if (!iso) return "—";
    return new Date(iso).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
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
  function hash(str) {
    var h = 2166136261;
    for (var i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    return ((h >>> 0) % 1000) / 1000;
  }
  function showFiles() { var f = document.getElementById("files"); return !f || f.checked; }

  // ---------- стили Cytoscape: точки и тонкие ветви, подписи рисуем сами ----------
  function styles() {
    var ink = css("--ink"), muted = css("--muted"), bg = css("--bg");
    var branch = css("--branch");
    return [
      { selector: "node", style: { "label": "", "width": 6, "height": 6, "background-color": ink, "border-width": 0,
          "overlay-padding": 6, "overlay-opacity": 0 } },
      { selector: "node[kind='provider']", style: { "width": 18, "height": 18, "background-color": bg,
          "border-width": 3, "border-color": ink } },
      { selector: "node[kind='topic'], node[kind='month']", style: { "width": 10, "height": 10 } },
      { selector: "node[kind='chat'].open", style: { "background-color": bg, "border-width": 2, "border-color": ink, "width": 11, "height": 11 } },
      { selector: "node[kind='prompt']", style: { "width": 6, "height": 6, "background-color": muted } },
      { selector: "node[kind='file']", style: { "shape": "rectangle", "width": 7, "height": 7, "background-color": bg,
          "border-width": 1.5, "border-color": muted } },
      { selector: "node[kind='file'][origin='assistant']", style: { "shape": "diamond", "width": 9, "height": 9,
          "background-color": ink, "border-width": 0 } },
      { selector: "edge", style: { "width": 0.8, "line-color": branch, "curve-style": "straight", "target-arrow-shape": "none" } },
      { selector: "edge.trunk", style: { "width": 1.6 } },
      { selector: "edge.ghost", style: { "opacity": 0 } },
      { selector: "edge.twig", style: { "line-style": "dotted" } },
      // ---- доска: карточки-стикеры ----
      { selector: "node.card", style: { "shape": "rectangle", "label": "data(card)", "text-wrap": "wrap",
          "text-valign": "center", "text-halign": "center", "font-family": css("--sans-font"), "font-size": 12.5,
          "line-height": 1.3, "padding": 11, "height": "label", "border-width": 1, "border-color": "rgba(0,0,0,.35)",
          "color": "#0a0a0a", "text-max-width": 166, "width": 186, "overlay-padding": 0 } },
      { selector: "node.card[kind='provider']", style: { "background-color": "#ffffff", "font-size": 20, "font-weight": 700,
          "width": 220, "text-max-width": 200, "border-width": 2, "border-color": "#ffffff", "padding": 18 } },
      { selector: "node.card[kind='topic']", style: { "background-color": "#cfcfcf", "font-size": 15, "font-weight": 700,
          "width": 200, "text-max-width": 180, "padding": 14 } },
      { selector: "node.card[kind='chat']", style: { "background-color": "#2a2a2a", "color": "#f2f2f2",
          "border-color": "#5a5a5a" } },
      { selector: "node.card[kind='chat'].open", style: { "background-color": "#3a3a3a", "border-width": 2, "border-color": "#e6e6e6" } },
      { selector: "node.card[kind='prompt']", style: { "background-color": "#161616", "color": "#bdbdbd", "border-color": "#4a4a4a",
          "border-style": "dashed", "width": 210, "text-max-width": 190, "font-size": 11.5 } },
      { selector: "node.card[kind='file']", style: { "background-color": "#0a0a0a", "color": "#a3a3a3", "border-color": "#8c8c8c",
          "font-family": css("--mono-font"), "font-size": 11, "width": 170, "text-max-width": 150 } },
      { selector: "node.card[kind='file'][origin='assistant']", style: { "background-color": "#8f8f8f", "color": "#0a0a0a",
          "border-color": "#bdbdbd" } },
      { selector: "edge.boardedge", style: { "curve-style": "unbundled-bezier", "control-point-distances": "data(bend)",
          "control-point-weights": 0.5, "width": 1, "line-color": "rgba(237,237,237,.45)", "target-arrow-shape": "triangle",
          "target-arrow-color": "rgba(237,237,237,.6)", "arrow-scale": 0.8 } },
      { selector: "edge.boardedge.sharedlink", style: { "line-style": "dashed", "line-color": "rgba(237,237,237,.6)" } },
      { selector: ".dim", style: { "opacity": 0.12 } },
      { selector: "node.hit", style: { "border-width": 3, "border-color": css("--accent") } },
      { selector: "node:selected", style: { "border-width": 3, "border-color": css("--accent") } },
      { selector: "node.card.hit, node.card:selected", style: { "border-width": 3, "border-color": "#ffffff", "border-style": "solid" } },
      { selector: ".hidden", style: { "display": "none" } },
      { selector: "core", style: { "active-bg-opacity": 0, "selection-box-opacity": 0 } }
    ];
  }

  // ---------- построение графа ----------
  var loadSeq = 0;  // номер загрузки: ответ для режима, который уже сменили, отбрасывается
  function load() {
    var seq = ++loadSeq;
    if (cardMode()) return loadScheme(seq);
    var crumbs = document.getElementById("crumbs");
    if (crumbs) crumbs.hidden = true;
    setBand();
    var params = new URLSearchParams({ group: state.group });
    var f = document.getElementById("from").value, t = document.getElementById("to").value;
    if (f) params.set("from", f);
    if (t) params.set("to", t);
    return fetch("/api/graph/" + encodeURIComponent(provider) + "?" + params.toString(), { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        if (seq !== loadSeq) return;
        // файлы из общего графа в узлы не превращаем: они появляются в ветках развёрнутых чатов
        chatFiles = {};
        var fileName = {};
        data.nodes.forEach(function (n) { if (n.data.kind === "file") fileName[n.data.id] = n.data.label; });
        // файл, встречающийся в нескольких чатах, — общая карточка на доске (связывает чаты, как улика)
        var shared = {};
        data.nodes.forEach(function (n) { if (n.data.kind === "file" && n.data.count >= 2) shared[n.data.id] = true; });
        var nodes = data.nodes.filter(function (n) {
          if (n.data.kind !== "file") return true;
          if (!shared[n.data.id]) return false;
          n.data.shared = true;
          n.data.has_content = (n.data.content_ids || []).length > 0;
          n.data.file_id = (n.data.content_ids || [])[0];
          return true;
        });
        var edges = data.edges.filter(function (e) {
          if (e.data.target.indexOf("f:") === 0) {
            (chatFiles[e.data.source] = chatFiles[e.data.source] || []).push(fileName[e.data.target] || "");
            if (shared[e.data.target]) { e.classes = "sharedlink"; return true; }
            return false;
          }
          return true;
        });
        edges.forEach(function (e) { if (e.data.source.indexOf("p:") === 0) e.classes = "trunk"; });
        if (cy) cy.destroy();
        cy = cytoscape({ container: document.getElementById("cy"), elements: { nodes: nodes, edges: edges },
          style: styles(), wheelSensitivity: 0.25, minZoom: 0.05, maxZoom: 4, boxSelectionEnabled: false });
        cy.on("tap", "node", function (e) { onTap(e.target); });
        cy.on("tap", function (e) { if (e.target === cy) onBackgroundTap(e.renderedPosition); });
        cy.on("render viewport", redraw);
        var visible = {};
        cy.nodes("[kind='chat']").forEach(function (n) { visible[n.data("db_id")] = true; });
        Object.keys(expanded).forEach(function (id) { if (visible[id]) addBranches(id, expanded[id]); else delete expanded[id]; });
        runLayout(true);
        search();
      })
      .catch(function () { showMessage("Не удалось загрузить граф", "Обновите страницу или войдите снова."); });
  }

  // промпт = сообщение пользователя + ответы до следующего сообщения пользователя
  function exchanges(chat) {
    var list = [];
    chat.messages.forEach(function (m) {
      if (m.role === "user" || !list.length) list.push({ prompt: m.role === "user" ? m : null, answers: [] });
      if (m.role !== "user") list[list.length - 1].answers.push(m);
    });
    return list;
  }

  function exchangeFiles(ex) {
    var files = [];
    if (ex.prompt) files = files.concat(ex.prompt.files);
    ex.answers.forEach(function (a) { files = files.concat(a.files); });
    return files;
  }

  function addBranches(chatId, chat) {
    chatId = Number(chatId);
    var chatNode = cy.$id("c:" + chatId);
    if (!chatNode.length) return;
    var add = [];
    exchanges(chat).forEach(function (ex, i) {
      var pid = "x:" + chatId + ":" + i;
      var text = ex.prompt ? ex.prompt.text : (ex.answers[0] ? ex.answers[0].text : "");
      add.push({ group: "nodes", data: { id: pid, kind: "prompt", chat: chatId, index: i,
        label: (i + 1) + ". " + (text || (ex.prompt ? "(только файлы)" : "(ответ без запроса)")) } });
      add.push({ group: "edges", data: { id: "e:" + pid, source: "c:" + chatId, target: pid } });
      exchangeFiles(ex).forEach(function (f) {
        var fid = "xf:" + f.id;
        add.push({ group: "nodes", data: { id: fid, kind: "file", chat: chatId, index: i, file_id: f.id,
          label: f.name, origin: f.origin, has_content: f.has_content }, classes: showFiles() ? "" : "hidden" });
        add.push({ group: "edges", data: { id: "e:" + fid, source: pid, target: fid }, classes: "twig" + (showFiles() ? "" : " hidden") });
      });
    });
    cy.add(add);
    chatNode.addClass("open");
  }

  function removeBranches(chatId) {
    cy.nodes("[chat = " + Number(chatId) + "]").remove();
    cy.$id("c:" + chatId).removeClass("open");
  }

  function fetchChat(id) {
    if (chatCache[id]) return Promise.resolve(chatCache[id]);
    return fetch("/api/chat/" + id, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (c) { chatCache[id] = c; return c; });
  }

  function toggleChat(id, open) {
    if (open === undefined) open = !expanded[id];
    if (!open) {
      delete expanded[id];
      removeBranches(id);
      runLayout(false);
      return Promise.resolve();
    }
    return fetchChat(id).then(function (c) {
      if (expanded[id]) return;
      expanded[id] = c;
      addBranches(id, c);
      runLayout(false);
      focusView(cy.$id("c:" + id).union(cy.nodes("[chat = " + Number(id) + "]")));
    });
  }

  // ---------- раскладки ----------
  // Листья дерева: свёрнутый чат — 1 сектор; развёрнутый — по сектору на промпт и на каждый файл.
  function leavesOf(chatNode) {
    var id = chatNode.data("db_id");
    if (!expanded[id]) return [{ node: chatNode, depth: 0 }];
    var out = [];
    cy.nodes("[kind='prompt'][chat = " + id + "]").sort(function (a, b) { return a.data("index") - b.data("index"); })
      .forEach(function (p) {
        out.push({ node: p, depth: 1 });
        if (showFiles()) {
          cy.nodes("[kind='file'][chat = " + id + "][index = " + p.data("index") + "]").forEach(function (f) {
            out.push({ node: f, depth: 2 });
          });
        }
      });
    return out.length ? out : [{ node: chatNode, depth: 0 }];
  }

  // Филогенетическое дерево. Каждый лист (чат / промпт / файл) получает свой угловой сектор,
  // поэтому подписи вдоль радиуса не пересекаются. Внутренние развилки строятся бинарным делением
  // соседних листьев (по дате), длина концевой ветви чата растёт с числом сообщений.
  var STEP_PER_MSG = 5, MAX_MSG = 30;   // шкала: 10 сообщений = 50 единиц длины ветви
  function avgAngle(list) {
    var sx = 0, sy = 0;
    list.forEach(function (a) { sx += Math.cos(a); sy += Math.sin(a); });
    return Math.atan2(sy, sx);
  }
  function polar(a, r) { return { x: Math.cos(a) * r, y: Math.sin(a) * r }; }

  function treePositions() {
    var pos = {};
    var root = cy.nodes("[kind='provider']");
    var groups = cy.nodes("[kind='topic'],[kind='month']").sort(function (a, b) { return b.data("count") - a.data("count"); });
    var plan = [], total = 0;
    groups.forEach(function (g) {
      var chats = g.outgoers("node[kind='chat']").sort(function (a, b) { return (a.data("created") || "") < (b.data("created") || "") ? -1 : 1; });
      var leaves = [];
      chats.forEach(function (c) { leaves = leaves.concat(leavesOf(c).map(function (l) { l.chat = c; return l; })); });
      plan.push({ group: g, chats: chats, leaves: leaves });
      total += leaves.length;
    });
    var gap = 2.2;
    var slot = 2 * Math.PI / Math.max(total + gap * plan.length, 3);
    var R = Math.max(340, MIN_ARC / slot);
    var DP = 120, DF = 80;
    pos[root.id()] = { x: 0, y: 0 };
    geometry = { center: { x: 0, y: 0 }, topics: [], branches: [], strands: [], fans: [], markers: [], R: R, outer: R, slot: slot };
    function seg(a, b, w, key, alpha) { geometry.branches.push({ a: a, b: b, w: w, key: key, alpha: alpha || 1 }); }

    // 1) углы листьев и концы ветвей
    var a = -Math.PI / 2 + slot * gap / 2;
    plan.forEach(function (p, gi) {
      p.a0 = a;
      p.chats.forEach(function (c) {
        var own = p.leaves.filter(function (l) { return l.chat === c; });
        var extra = Math.min(c.data("count") || 1, MAX_MSG) * STEP_PER_MSG;
        c.tipR = R + extra;
        own.forEach(function (l) { l.angle = a + slot / 2; a += slot; });
        c.angles = own.map(function (l) { return l.angle; });
        c.mid = (own[0].angle + own[own.length - 1].angle) / 2;
        if (!expanded[c.data("db_id")]) {
          pos[c.id()] = polar(own[0].angle, c.tipR);
        } else {
          pos[c.id()] = polar(c.mid, c.tipR);
          own.forEach(function (l) {
            var r = c.tipR + (l.depth === 1 ? DP : DP + DF);
            pos[l.node.id()] = polar(l.angle, r);
            geometry.outer = Math.max(geometry.outer, r);
          });
        }
        geometry.outer = Math.max(geometry.outer, c.tipR);
      });
      p.a1 = a;
      p.mid = (p.a0 + p.a1) / 2;
      p.shade = [1, 0.72, 0.86, 0.6, 0.94, 0.68, 0.8, 0.55][gi % 8];
      a += slot * gap;
    });

    // 2) ствол: нейросеть → развилки → темы
    var stepTop = R * 0.09;
    function splitTopics(list, from, r, depth) {
      if (list.length === 1) {
        var p = list[0];
        var rt = Math.max(r + stepTop, R * (0.40 + 0.16 * hash(p.group.id())));
        pos[p.group.id()] = polar(p.mid, rt);
        p.rt = rt;
        seg(from, pos[p.group.id()], 1.8, p.group);
        return;
      }
      var mid = Math.ceil(list.length / 2);
      var pt = polar(avgAngle(list.map(function (p) { return p.mid; })), r + stepTop * (depth === 0 ? 0.7 : 1));
      seg(from, pt, 2.2, null);
      geometry.markers.push({ pt: pt, r: 2.5, key: null });
      [list.slice(0, mid), list.slice(mid)].forEach(function (half) { splitTopics(half, pt, r + stepTop, depth + 1); });
    }
    if (plan.length) splitTopics(plan, { x: 0, y: 0 }, 0, 0);

    // 3) внутри клады: тема → развилки (соседние по дате чаты) → чаты; пряди сообщений
    plan.forEach(function (p) {
      var depth = Math.ceil(Math.log2(Math.max(p.chats.length, 1))) + 1;
      var step = (R - p.rt) * 0.72 / depth;
      function splitChats(list, from, r, key) {
        if (list.length === 1) {
          var c = list[0];
          var tip = pos[c.id()];
          seg(from, tip, 1, c);
          var n = Math.min((c.data("count") || 1) * 2, 24);
          if (n > 1 && !expanded[c.data("db_id")]) {
            var ends = [];
            for (var j = 0; j < n; j++) {
              var off = (j / (n - 1) - 0.5) * slot * 0.75;
              ends.push(polar(c.angles[0] + off, c.tipR - 8 - (j % 3) * 5));
            }
            geometry.strands.push({ from: from, ends: ends, key: c });
          }
          if (expanded[c.data("db_id")]) {
            cy.nodes("[kind='prompt'][chat = " + c.data("db_id") + "]").forEach(function (pn) {
              seg(tip, pos[pn.id()], 0.9, c);
              cy.nodes("[kind='file'][chat = " + c.data("db_id") + "][index = " + pn.data("index") + "]").forEach(function (fn) {
                if (!fn.hasClass("hidden")) seg(pos[pn.id()], pos[fn.id()], 0.7, c, 0.7);
              });
            });
          }
          return;
        }
        var mid = Math.ceil(list.length / 2);
        var ang = avgAngle(list.map(function (c) { return c.mid; }));
        var pt = polar(ang, r + step);
        seg(from, pt, 1.2, key);
        if (list.length >= 4) geometry.markers.push({ pt: pt, r: 2, key: key });
        [list.slice(0, mid), list.slice(mid)].forEach(function (half) { splitChats(half, pt, r + step, key); });
      }
      splitChats(p.chats, pos[p.group.id()], p.rt, p.group);
      // веер клады: от основания по концам всех листьев
      var tips = p.chats.map(function (c) { return pos[c.id()]; });
      geometry.fans.push({ key: p.group, base: pos[p.group.id()], tips: tips, shade: p.shade });
      geometry.topics.push({ node: p.group, a0: p.a0, a1: p.a1, rt: p.rt, mid: p.mid,
        outer: Math.max.apply(null, tips.map(function (t) { return Math.hypot(t.x, t.y); })),
        far: Math.max.apply(null, p.leaves.map(function (l) { var q = pos[l.node.id()] || pos[l.chat.id()]; return Math.hypot(q.x, q.y); })) });
    });
    cy.nodes().forEach(function (n) { if (!pos[n.id()]) pos[n.id()] = { x: 0, y: 0 }; });
    return pos;
  }

  // ---------- доска ----------
  function cardText(n) {
    var k = n.data("kind");
    if (k === "provider") return n.data("label").toUpperCase() + "\n" + n.data("count") + " чат.";
    if (k === "topic" || k === "month") return "ТЕМА\n" + n.data("label") + "\n" + n.data("count") + " чат.";
    if (k === "chat") {
      var d = n.data("created") ? new Date(n.data("created")).toLocaleDateString("ru-RU") : "без даты";
      return short(n.data("label"), 70) + "\n" + d + " · " + (n.data("count") || 0) + " сообщ.";
    }
    if (k === "prompt") return short(n.data("label"), 95);
    if (k === "file") return (n.data("origin") === "assistant" ? "◆ " : "□ ") + short(n.data("label"), 40) +
      (n.data("shared") ? "\nв " + n.data("count") + " чатах" : "");
    return n.data("label");
  }

  // блок темы: карточка темы сверху, под ней чаты; у развёрнутого чата справа промпты, у промптов — файлы
  function topicBlock(g) {
    var GAP = 12, HG = 44;
    var items = [];
    var size = function (n) { return { w: n.outerWidth(), h: n.outerHeight() }; };
    var ts = size(g);
    items.push({ node: g, x: 0, y: 0, w: ts.w, h: ts.h });
    var y = ts.h + 30, x0 = 0, wMax = ts.w;
    var chats = g.outgoers("node[kind='chat']").sort(function (a, b) { return (a.data("created") || "") < (b.data("created") || "") ? -1 : 1; });
    var anyOpen = chats.some(function (c) { return !!expanded[c.data("db_id")]; });
    var cols = !anyOpen && chats.length > 4 ? 2 : 1;
    if (cols === 2) {
      var colW = 0;
      chats.forEach(function (c) { colW = Math.max(colW, c.outerWidth()); });
      var colY = [y, y + 24];  // второй столбец чуть ниже — живее, как стикеры на доске
      chats.forEach(function (c, i) {
        var col = i % 2, cs = size(c);
        items.push({ node: c, x: col * (colW + 18), y: colY[col], w: cs.w, h: cs.h });
        colY[col] += cs.h + GAP;
      });
      wMax = Math.max(wMax, 2 * colW + 18);
      return { items: items, w: wMax, h: Math.max(colY[0], colY[1]) };
    }
    chats.forEach(function (c) {
        var cs = size(c), rowTop = y;
        items.push({ node: c, x: x0, y: y, w: cs.w, h: cs.h });
        var py = y, right = x0 + cs.w;
        if (expanded[c.data("db_id")]) {
          cy.nodes("[kind='prompt'][chat = " + c.data("db_id") + "]").sort(function (a, b) { return a.data("index") - b.data("index"); })
            .forEach(function (p) {
              var ps = size(p), px = x0 + cs.w + HG;
              items.push({ node: p, x: px, y: py, w: ps.w, h: ps.h });
              var fy = py, rowH = ps.h;
              right = Math.max(right, px + ps.w);
              cy.nodes("[kind='file'][chat = " + c.data("db_id") + "][index = " + p.data("index") + "]").forEach(function (f) {
                if (f.hasClass("hidden")) return;
                var fs = size(f), fx = px + ps.w + HG;
                items.push({ node: f, x: fx, y: fy, w: fs.w, h: fs.h });
                right = Math.max(right, fx + fs.w);
                fy += fs.h + 8;
                rowH = Math.max(rowH, fy - 8 - py);
              });
              py += rowH + GAP;
            });
        }
        y = Math.max(rowTop + cs.h, py - GAP) + GAP;
        wMax = Math.max(wMax, right);
      });
    return { items: items, w: wMax, h: y };
  }

  function boardPositions() {
    var pos = {};
    var root = cy.nodes("[kind='provider']");
    var blocks = [];
    var rs = { w: root.outerWidth(), h: root.outerHeight() };
    blocks.push({ fixed: true, x: 0, y: 0, w: rs.w + 60, h: rs.h + 60, items: [{ node: root, x: 0, y: 0, w: rs.w, h: rs.h }], ox: rs.w / 2, oy: rs.h / 2 });
    var groups = cy.nodes("[kind='topic'],[kind='month']").sort(function (a, b) { return b.data("count") - a.data("count"); });
    var area = 0;
    groups.forEach(function (g) { var b = topicBlock(g); area += b.w * b.h; blocks.push(b); });
    // начальная раскладка блоков по эллипсу вокруг нейросети (доска шире, чем выше)
    var R = Math.max(260, Math.sqrt(area) * 0.55);
    blocks.slice(1).forEach(function (b, i) {
      var a = -Math.PI / 2 + (2 * Math.PI * i) / Math.max(blocks.length - 1, 1) + hash(String(i)) * 0.3;
      b.x = Math.cos(a) * R * 1.35; b.y = Math.sin(a) * R;
      b.ox = b.w / 2; b.oy = b.h / 2;
    });
    // общие файлы — маленькие блоки между своими чатами (позиция уточнится после раздвигания)
    var sharedBlocks = [];
    cy.nodes("[kind='file'][?shared]").forEach(function (f) {
      if (f.hasClass("hidden")) return;
      var w = f.outerWidth(), h = f.outerHeight();
      var b = { x: 0, y: 0, w: w + 30, h: h + 30, ox: w / 2, oy: h / 2, items: [{ node: f, x: 0, y: 0, w: w, h: h }], file: f };
      sharedBlocks.push(b); blocks.push(b);
    });
    function centerOf(node) {
      for (var i = 0; i < blocks.length; i++) {
        var it = blocks[i].items.filter(function (x) { return x.node === node; })[0];
        if (it) return { x: blocks[i].x - blocks[i].w / 2 + it.x + it.w / 2, y: blocks[i].y - blocks[i].h / 2 + it.y + it.h / 2 };
      }
      return { x: 0, y: 0 };
    }
    function place() {
      sharedBlocks.forEach(function (b) {
        var cs = b.file.incomers("node[kind='chat']"), x = 0, y = 0;
        cs.forEach(function (c) { var p = centerOf(c); x += p.x; y += p.y; });
        b.x = x / Math.max(cs.length, 1); b.y = y / Math.max(cs.length, 1) + 40;
      });
    }
    place();
    // раздвигание прямоугольников, пока ни одна пара не пересекается
    var PAD = 46;
    for (var iter = 0; iter < 600; iter++) {
      var moved = false;
      for (var i = 0; i < blocks.length; i++) {
        for (var j = i + 1; j < blocks.length; j++) {
          var A = blocks[i], B = blocks[j];
          var dx = B.x - A.x, dy = B.y - A.y;
          var ox = (A.w + B.w) / 2 + PAD - Math.abs(dx), oy = (A.h + B.h) / 2 + PAD - Math.abs(dy);
          if (ox > 0 && oy > 0) {
            moved = true;
            var sx = dx === 0 ? (i % 2 ? 1 : -1) : Math.sign(dx), sy = dy === 0 ? (j % 2 ? 1 : -1) : Math.sign(dy);
            var wa = A.fixed ? 0 : (B.fixed ? 1 : 0.5), wb = B.fixed ? 0 : (A.fixed ? 1 : 0.5);
            if (ox < oy) { A.x -= sx * ox * wa; B.x += sx * ox * wb; }
            else { A.y -= sy * oy * wa; B.y += sy * oy * wb; }
          }
        }
      }
      if (!moved) break;
      if (iter === 200) place();  // общие файлы — снова к своим чатам, затем ещё раздвигание
    }
    blocks.forEach(function (b) {
      b.items.forEach(function (it) {
        pos[it.node.id()] = { x: b.x - b.w / 2 + it.x + it.w / 2, y: b.y - b.h / 2 + it.y + it.h / 2 };
      });
    });
    // изгиб стрелок — немного разный, чтобы связи не сливались
    cy.edges().forEach(function (e) {
      var k = e.source().data("kind") === "provider" ? 160 : e.hasClass("sharedlink") ? 90 : 50;
      e.data("bend", Math.round((hash(e.id()) - 0.5) * k));
    });
    geometry = { center: { x: 0, y: 0 }, topics: [], branches: [], strands: [], fans: [], markers: [], R: 0, outer: 0 };
    cy.nodes().forEach(function (n) { if (!pos[n.id()]) pos[n.id()] = { x: 0, y: 0 }; });
    return pos;
  }

  var ROW = 26, COL = 300, INDENT = 18;
  var MIN_ARC = 22;  // расстояние между соседними листьями дерева (в координатах графа)
  function timelinePositions() {
    var pos = {};
    var months = cy.nodes("[kind='month']").sort(function (a, b) { return a.data("key") < b.data("key") ? -1 : 1; });
    var x0 = -((months.length - 1) * COL) / 2;
    pos[cy.nodes("[kind='provider']").id()] = { x: 0, y: -150 };
    months.forEach(function (m, i) {
      var x = x0 + i * COL, y = -60;
      pos[m.id()] = { x: x, y: y };
      y += ROW * 1.6;
      m.outgoers("node[kind='chat']").sort(function (a, b) { return (a.data("created") || "") < (b.data("created") || "") ? -1 : 1; })
        .forEach(function (c) {
          pos[c.id()] = { x: x, y: y };
          y += ROW;
          leavesOf(c).forEach(function (l) {
            if (l.depth === 0) return;
            pos[l.node.id()] = { x: x + INDENT * l.depth, y: y };
            y += ROW;
          });
        });
    });
    cy.nodes().forEach(function (n) { if (!pos[n.id()]) pos[n.id()] = { x: 0, y: 0 }; });
    geometry = { center: pos[cy.nodes("[kind='provider']").id()], topics: [], subfans: [] };
    return pos;
  }

  function runLayout(fit) {
    if (!cy) return;
    var board = state.layout === "board";
    cy.nodes("[kind='file']").forEach(function (n) {
      n.toggleClass("hidden", !showFiles() || (!!n.data("shared") && !board));  // общие файлы — только на доске
    });
    cy.edges().forEach(function (e) { e.toggleClass("hidden", e.target().hasClass("hidden")); });
    cy.nodes().toggleClass("card", board);
    cy.edges().toggleClass("boardedge", board);
    if (board) cy.nodes().forEach(function (n) { n.data("card", cardText(n)); });
    var pos = board ? boardPositions() : state.layout === "time" ? timelinePositions() : treePositions();
    cy.edges().toggleClass("ghost", state.layout === "tree");  // в дереве ветви рисуются на canvas
    renderLegend();
    cy.layout({ name: "preset", positions: function (n) { return pos[n.id()]; }, fit: false, animate: false }).run();
    if (fit) fitAll(false);
    redraw();
  }

  // вписать с учётом длины подписей (Cytoscape о них не знает: они на отдельном canvas)
  function viewFor(bb, labelPx, maxZoom, left) {
    left = left || 0;  // слева занято (легенда)
    var tb = document.querySelector(".toolbar"), cr = document.getElementById("crumbs");
    var top = (tb ? tb.offsetHeight : 40) + 20 + (cr && !cr.hidden ? cr.offsetHeight + 10 : 0);
    var w = cy.width() - left, h = cy.height() - top;  // сверху панель инструментов и «крошки»
    var z = 1;
    for (var i = 0; i < 6; i++) {
      var l = labelPx(z);
      var zw = (w - 2 * l - 40) / Math.max(bb.w, 1), zh = (h - 2 * l - 40) / Math.max(bb.h, 1);
      z = (z + Math.max(0.05, Math.min(zw, zh, maxZoom))) / 2;
    }
    var cx = (bb.x1 + bb.x2) / 2, cyy = (bb.y1 + bb.y2) / 2;
    return { zoom: z, pan: { x: left + w / 2 - cx * z, y: top + h / 2 - cyy * z } };
  }

  function fitAll(animate) {
    var view;
    if (state.layout === "board") {
      var b0 = cy.nodes(":visible").boundingBox();
      var lg = document.querySelector(".legend");
      view = viewFor(b0, function () { return 10; }, 1.2, lg && lg.offsetParent ? lg.offsetWidth + 16 : 0);
    } else if (state.layout === "tree") {
      var r = geometry.outer;
      view = viewFor({ x1: -r, x2: r, y1: -r, y2: r, w: 2 * r, h: 2 * r }, function (z) {
        return (MIN_ARC * z) / 1.3 < 7 ? 170 : scaled(200, z) + 50;  // поле под подписи листьев и клад
      }, 1.3);
    } else {
      var bb = cy.nodes().boundingBox();
      bb = { x1: bb.x1, x2: bb.x2 + COL - 20, y1: bb.y1, y2: bb.y2, w: bb.w + COL - 20, h: bb.h };
      view = viewFor(bb, function () { return 10; }, 1.3);
    }
    if (animate) cy.animate(view, { duration: 300 }); else cy.viewport(view);
  }

  function focusView(eles) {
    var bb = eles.boundingBox();
    var view = viewFor(bb, function (z) { return state.layout === "board" ? 20 : scaled(260, z); }, 1.3);
    cy.animate(view, { duration: 350 });
  }

  // ---------- рисование: веера-клады (под графом) и подписи (над графом) ----------
  function sizeCanvas(c) {
    var dpr = window.devicePixelRatio || 1;
    var w = wrap.clientWidth, h = wrap.clientHeight;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
      c.style.width = w + "px"; c.style.height = h + "px";
    }
    var ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    return ctx;
  }

  function toScreen(p) {
    var z = cy.zoom(), pan = cy.pan();
    var box = cy.container().getBoundingClientRect(), outer = wrap.getBoundingClientRect();
    return { x: p.x * z + pan.x + (box.left - outer.left), y: p.y * z + pan.y + (box.top - outer.top) };
  }

  var frame = null;
  function redraw() {
    if (frame) return;
    frame = requestAnimationFrame(function () { frame = null; drawFans(); drawLabels(); });
  }

  function rgba(shade, alpha) {
    var base = css("--fan").split(",").map(Number);           // 237,237,237 (тёмная) или 17,17,17
    var dark = base[0] > 128;
    var v = dark ? Math.round(base[0] * shade) : Math.round(255 - (255 - base[0]) * shade);
    return "rgba(" + v + "," + v + "," + v + "," + alpha + ")";
  }
  function isDim(key) { return key && key.hasClass && key.hasClass("dim"); }

  function drawFans() {
    var ctx = sizeCanvas(fansCanvas);
    if (!cy || state.layout !== "tree") return;
    var z = cy.zoom();
    var c0 = toScreen(geometry.center);
    // клады
    geometry.fans.forEach(function (f) {
      if (!f.tips.length) return;
      var k = isDim(f.key) ? 0.25 : 1;
      var b = toScreen(f.base);
      var pts = f.tips.map(toScreen);
      var mx = 0, my = 0;
      pts.forEach(function (p) { mx += p.x; my += p.y; });
      mx /= pts.length; my /= pts.length;
      var g = ctx.createLinearGradient(b.x, b.y, mx, my);
      g.addColorStop(0, rgba(f.shade, 0.03 * k));
      g.addColorStop(0.55, rgba(f.shade, 0.14 * k));
      g.addColorStop(1, rgba(f.shade, 0.32 * k));
      ctx.beginPath();
      ctx.moveTo(b.x, b.y);
      pts.forEach(function (p) { ctx.lineTo(p.x, p.y); });
      ctx.closePath();
      ctx.fillStyle = g;
      ctx.fill();
      ctx.lineWidth = 0.8;
      ctx.strokeStyle = rgba(f.shade, 0.45 * k);
      ctx.stroke();
    });
    // пряди сообщений
    ctx.lineCap = "round";
    geometry.strands.forEach(function (s) {
      var k = isDim(s.key) ? 0.15 : 1;
      var from = toScreen(s.from);
      ctx.lineWidth = Math.max(0.35, 0.5 * Math.min(z, 1.5));
      ctx.strokeStyle = rgba(1, 0.2 * k);
      ctx.beginPath();
      s.ends.forEach(function (e) { var p = toScreen(e); ctx.moveTo(from.x, from.y); ctx.lineTo(p.x, p.y); });
      ctx.stroke();
    });
    // ветви
    geometry.branches.forEach(function (br) {
      var k = isDim(br.key) ? 0.15 : 1;
      var a = toScreen(br.a), b = toScreen(br.b);
      ctx.lineWidth = Math.max(0.6, br.w * Math.min(Math.max(z, 0.5), 1.6));
      ctx.strokeStyle = rgba(1, 0.75 * k * br.alpha);
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    });
    // маркеры развилок
    geometry.markers.forEach(function (m) {
      var p = toScreen(m.pt);
      ctx.beginPath();
      ctx.arc(p.x, p.y, Math.max(1.5, m.r * Math.min(Math.max(z, 0.6), 1.5)), 0, 2 * Math.PI);
      ctx.fillStyle = rgba(1, isDim(m.key) ? 0.2 : 0.9);
      ctx.fill();
    });
    // шкала: 10 сообщений
    var len = 10 * STEP_PER_MSG * z;
    var x = wrap.clientWidth - 30 - len, y = wrap.clientHeight - 28;
    ctx.strokeStyle = rgba(1, 0.9); ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + len, y);
    ctx.moveTo(x, y - 4); ctx.lineTo(x, y + 4); ctx.moveTo(x + len, y - 4); ctx.lineTo(x + len, y + 4); ctx.stroke();
    ctx.fillStyle = css("--muted"); ctx.font = "11px " + css("--mono-font"); ctx.textAlign = "right"; ctx.textBaseline = "bottom";
    ctx.fillText("10 сообщений", x + len, y - 6);
    void c0;
  }

  function fitText(ctx, text, maxW) {
    if (ctx.measureText(text).width <= maxW) return text;
    var lo = 0, hi = text.length;
    while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (ctx.measureText(text.slice(0, mid) + "…").width <= maxW) lo = mid; else hi = mid - 1; }
    return text.slice(0, lo) + "…";
  }

  // одна подпись: текст вдоль угла angle, начиная от точки p (с отступом); слева от центра — переворачиваем
  function label(ctx, node, text, opt) {
    var z = cy.zoom();
    var size = opt.font;                 // px на экране (уже с учётом масштаба и запаса до соседей)
    if (size < 4.5) return;              // слишком мелко — не рисуем, чтобы не было «каши»
    var p = toScreen(node.position());
    var dim = node.hasClass("dim"), hit = node.hasClass("hit") || node.selected();
    ctx.font = (opt.italic ? "italic " : "") + (hit || opt.bold ? "600 " : "400 ") + size + "px " + (opt.mono ? css("--mono-font") : css("--sans-font"));
    var t = fitText(ctx, text, opt.maxPx);
    var w = ctx.measureText(t).width, h = size * 1.15;
    var ang = opt.angle || 0, flip = Math.cos(ang) < 0;
    var off = (opt.offset || 8) + (node.width() * z) / 2;
    ctx.save();
    ctx.translate(p.x, p.y);
    ctx.rotate(flip ? ang + Math.PI : ang);
    ctx.textBaseline = "middle";
    ctx.textAlign = flip ? "right" : "left";
    var x = flip ? -off : off;
    ctx.globalAlpha = dim ? 0.15 : 1;
    ctx.lineWidth = 4; ctx.strokeStyle = css("--bg"); ctx.lineJoin = "round";
    ctx.strokeText(t, x, 0);
    ctx.fillStyle = hit ? css("--accent") : opt.color;
    ctx.fillText(t, x, 0);
    ctx.restore();
    // прямоугольник подписи в экранных координатах (для кликов и тестов наложений)
    var x0 = flip ? -off - w : off;
    var rot = flip ? ang + Math.PI : ang, cs = Math.cos(rot), sn = Math.sin(rot);
    var corners = [[x0, -h / 2], [x0 + w, -h / 2], [x0 + w, h / 2], [x0, h / 2]].map(function (c) {
      return [p.x + c[0] * cs - c[1] * sn, p.y + c[0] * sn + c[1] * cs];
    });
    labelBoxes.push({ id: node.id(), kind: node.data("kind"), text: t, corners: corners });
  }

  function scaled(base, z) { return base * Math.min(Math.max(z, 0.55), 1.5); }

  function drawLabels() {
    var ctx = sizeCanvas(labelsCanvas);
    labelBoxes.length = 0;
    if (!cy || state.layout === "board" || cardMode()) return;  // текст внутри карточек
    var ink = css("--ink"), muted = css("--muted");
    var tree = state.layout === "tree";
    var z = cy.zoom();
    var c = geometry.center;
    // предел шрифта: высота строки не больше расстояния между соседними листьями на экране
    var cap = tree ? (MIN_ARC * z) / 1.3 : (ROW * z) / 1.3;
    function angleOf(n) { var p = n.position(); return Math.atan2(p.y - c.y, p.x - c.x); }
    function leafFont(base) { return Math.min(scaled(base, z), cap); }
    // издалека (подписи листьев мельче 7 px) — только крупные подписи клад снаружи вееров
    var overview = tree && cap < 7;
    var topicsOut = [];
    cy.nodes().forEach(function (n) {
      if (n.hasClass("hidden")) return;
      var k = n.data("kind");
      if (k === "provider") {
        var p = toScreen(n.position());
        ctx.font = "600 " + Math.max(12, 16 * Math.min(z, 1.4)) + "px " + css("--sans-font");
        ctx.textAlign = "center"; ctx.textBaseline = "top";
        ctx.lineWidth = 5; ctx.strokeStyle = css("--bg"); ctx.lineJoin = "round";
        var txt = n.data("label").toUpperCase();
        ctx.strokeText(txt, p.x, p.y + 16); ctx.fillStyle = ink; ctx.fillText(txt, p.x, p.y + 16);
        return;
      }
      if (k === "topic" || k === "month") {
        var text = n.data("label") + " · " + n.data("count");
        if (tree) {
          topicsOut.push(n);  // подписи клад — снаружи вееров, после подписей листьев
          return;
        } else {
          label(ctx, n, text, { font: Math.min(scaled(13, z), cap * 1.2), angle: 0, color: ink, bold: true, maxPx: (COL - 40) * z });
        }
        return;
      }
      if (overview && (k === "chat" || k === "prompt" || k === "file")) return;
      if (k === "chat") {
        if (n.hasClass("open") && tree) return;  // заголовок развёрнутого чата — в панели, место заняли ветки
        label(ctx, n, n.data("label"), { font: leafFont(12), angle: tree ? angleOf(n) : 0, color: ink,
          maxPx: tree ? scaled(300, z) : (COL - 40) * z, bold: n.hasClass("open") });
        return;
      }
      if (k === "prompt") {
        label(ctx, n, n.data("label"), { font: leafFont(11), angle: tree ? angleOf(n) : 0, color: muted,
          maxPx: tree ? scaled(280, z) : (COL - 40 - INDENT) * z });
        return;
      }
      if (k === "file") {
        var gen = n.data("origin") === "assistant";
        label(ctx, n, (gen ? "◆ " : "□ ") + n.data("label"), { font: leafFont(10.5), angle: tree ? angleOf(n) : 0,
          color: gen ? ink : muted, mono: true, maxPx: tree ? scaled(240, z) : (COL - 40 - 2 * INDENT) * z });
      }
    });
    if (topicsOut.length) drawCladeLabels(ctx, topicsOut);
  }

  function overlaps(a, b) {
    return a.x1 < b.x2 && b.x1 < a.x2 && a.y1 < b.y2 && b.y1 < a.y2;
  }

  // подписи клад снаружи вееров: горизонтально, со сдвигом наружу, пока не перестанут пересекаться
  function drawCladeLabels(ctx, nodes) {
    var z = cy.zoom();
    var c = toScreen(geometry.center);
    // занятые места: уже нарисованные подписи листьев (их описывающие прямоугольники)
    var placed = labelBoxes.map(function (b) {
      var xs = b.corners.map(function (q) { return q[0]; }), ys = b.corners.map(function (q) { return q[1]; });
      return { x1: Math.min.apply(null, xs), x2: Math.max.apply(null, xs), y1: Math.min.apply(null, ys), y2: Math.max.apply(null, ys) };
    });
    // легенда и панель инструментов — тоже препятствия
    var outer = wrap.getBoundingClientRect();
    [".legend", ".toolbar"].forEach(function (sel) {
      var e = wrap.querySelector(sel);
      if (!e || !e.offsetParent) return;
      var r = e.getBoundingClientRect();
      placed.push({ x1: r.left - outer.left - 6, x2: r.right - outer.left + 6, y1: r.top - outer.top - 6, y2: r.bottom - outer.top + 6 });
    });
    var W = wrap.clientWidth, H = wrap.clientHeight;
    function inside(b) { return b.x1 >= 4 && b.x2 <= W - 4 && b.y1 >= 4 && b.y2 <= H - 4; }
    nodes.sort(function (a, b) { return b.data("count") - a.data("count"); }).forEach(function (n) {
      var t = geometry.topics.filter(function (x) { return x.node === n; })[0];
      if (!t) return;
      var big = Math.max(11, Math.min(17, 9 + Math.sqrt(n.data("count")) * 2));
      var title = n.data("label"), sub = n.data("count") + " чат.";
      ctx.font = "italic 600 " + big + "px " + css("--sans-font");
      var w = Math.max(ctx.measureText(title).width, 60), h = big * 2.3;
      var left = Math.cos(t.mid) < 0;
      var r0 = t.outer * z + 16, r = r0, box = null, found = false;
      // перебор: дальше по радиусу, с небольшим поворотом вдоль веера; берём первое свободное место на экране
      var tries = [0, 0.5, -0.5, 1, -1, 1.6, -1.6, 2.4, -2.4];
      for (var i = 0; i < 60 && !found; i++) {
        for (var j = 0; j < tries.length && !found; j++) {
          var ang = t.mid + tries[j] * (t.a1 - t.a0) / 2;
          var x = c.x + Math.cos(ang) * r, y = c.y + Math.sin(ang) * r;
          var lft = Math.cos(ang) < 0;
          var x1 = lft ? x - w : x, y1 = y - h / 2;
          var cand = { x1: x1 - 4, y1: y1 - 2, x2: x1 + w + 4, y2: y1 + h + 2, x: x, y: y, left: lft };
          if (inside(cand) && !placed.some(function (p) { return overlaps(p, cand); })) { box = cand; found = true; }
        }
        r += 10;
      }
      if (!found) return;  // места на экране нет (сильно приближено) — подпись появится при отдалении
      left = box.left;
      placed.push(box);
      var dim = n.hasClass("dim");
      ctx.globalAlpha = dim ? 0.2 : 1;
      if (Math.hypot(box.x - (c.x + Math.cos(t.mid) * r0), box.y - (c.y + Math.sin(t.mid) * r0)) > 14) {  // отодвинута — выноска
        ctx.strokeStyle = css("--muted"); ctx.lineWidth = 0.7; ctx.setLineDash([2, 3]);
        ctx.beginPath();
        ctx.moveTo(c.x + Math.cos(t.mid) * (t.outer * z + 4), c.y + Math.sin(t.mid) * (t.outer * z + 4));
        ctx.lineTo(box.x, box.y); ctx.stroke(); ctx.setLineDash([]);
      }
      ctx.textAlign = left ? "right" : "left"; ctx.textBaseline = "top";
      ctx.lineWidth = 4; ctx.strokeStyle = css("--bg"); ctx.lineJoin = "round";
      ctx.strokeText(title, box.x, box.y1 + 2);
      ctx.fillStyle = n.hasClass("hit") || n.selected() ? css("--accent") : css("--ink");
      ctx.fillText(title, box.x, box.y1 + 2);
      ctx.font = "400 " + Math.round(big * 0.7) + "px " + css("--mono-font");
      ctx.fillStyle = css("--muted");
      ctx.fillText(sub, box.x, box.y1 + 4 + big * 1.15);
      ctx.globalAlpha = 1;
      labelBoxes.push({ id: n.id(), kind: "topic", text: title,
        corners: [[box.x1, box.y1], [box.x2, box.y1], [box.x2, box.y2], [box.x1, box.y2]] });
    });
  }

  function pointInBox(pt, b) {
    var inside = false, cs = b.corners;
    for (var i = 0, j = cs.length - 1; i < cs.length; j = i++) {
      if (((cs[i][1] > pt.y) !== (cs[j][1] > pt.y)) &&
          (pt.x < (cs[j][0] - cs[i][0]) * (pt.y - cs[i][1]) / (cs[j][1] - cs[i][1]) + cs[i][0])) inside = !inside;
    }
    return inside;
  }

  function onBackgroundTap(rendered) {
    // клик по подписи = клик по узлу
    var box = cy.container().getBoundingClientRect(), outer = wrap.getBoundingClientRect();
    var pt = { x: rendered.x + (box.left - outer.left), y: rendered.y + (box.top - outer.top) };
    for (var i = labelBoxes.length - 1; i >= 0; i--) {
      if (pointInBox(pt, labelBoxes[i])) { onTap(cy.$id(labelBoxes[i].id)); return; }
    }
    clearFocus();
  }

  // ---------- выделение и панель ----------
  function clearFocus() { cy.elements().removeClass("dim"); redraw(); }

  function focus(eles) {
    cy.elements().addClass("dim");
    eles.removeClass("dim");
    eles.connectedEdges().filter(function (e) { return eles.contains(e.source()) && eles.contains(e.target()); }).removeClass("dim");
    redraw();
  }

  function pathToRoot(node) {
    var path = node;
    var cur = node;
    for (var i = 0; i < 5; i++) {
      var up = cur.incomers("node");
      if (!up.length) break;
      path = path.union(up); cur = up;
    }
    return path;
  }

  function onTap(node) {
    if (!node || !node.length) return;
    cy.nodes().unselect();
    node.select();
    var kind = node.data("kind");
    if (kind === "chat") {
      var id = node.data("db_id");
      var opened = !!expanded[id];
      (opened ? Promise.resolve() : toggleChat(id, true)).then(function () {
        focus(pathToRoot(node).union(cy.nodes("[chat = " + Number(id) + "]")));
        showChat(id);
      });
      return;
    }
    if (kind === "prompt") {
      focus(pathToRoot(node).union(node.outgoers("node")));
      showExchange(node.data("chat"), node.data("index"));
      return;
    }
    if (kind === "file" && node.data("shared")) {
      var linked = node.incomers("node[kind='chat']");
      focus(node.union(linked).union(linked.incomers("node")));
      focusView(node.union(linked));
      var head = [el("div", "kind", node.data("origin") === "assistant" ? "общий файл нейросети" : "общий файл"),
        el("h2", null, node.data("label")), el("p", "meta", "Встречается в чатах: " + linked.length), chatList(linked)];
      if (node.data("has_content")) {
        var act = el("div", "panel-actions");
        act.appendChild(button("Открыть содержимое", "", function () { showFile(node.data("file_id")); }));
        head.push(act);
      }
      panel.replaceChildren.apply(panel, head);
      return;
    }
    if (kind === "file") {
      focus(pathToRoot(node));
      if (node.data("has_content")) showFile(node.data("file_id"));
      else showFileInfo(node);
      return;
    }
    if (kind === "provider") { clearFocus(); return showOverview(node); }
    var chats = node.outgoers("node[kind='chat']");
    focus(node.union(chats).union(node.incomers("node")));
    var parts = [el("div", "kind", kind === "topic" ? "тема" : "месяц"), el("h2", null, node.data("label")),
      el("p", "meta", "Чатов: " + chats.length), chatList(chats)];
    panel.replaceChildren.apply(panel, parts);
  }

  function showMessage(title, text) {
    panel.replaceChildren(el("div", "kind", "сообщение"), el("h2", null, title), el("p", "empty", text));
  }

  function chatList(nodes) {
    var ul = el("ul", "chatlist");
    nodes.forEach(function (n) {
      var li = el("li"), a = el("a", null, n.data("label"));
      a.href = "#";
      a.addEventListener("click", function (ev) { ev.preventDefault(); onTap(n); });
      li.appendChild(a);
      ul.appendChild(li);
    });
    return ul;
  }

  function showOverview(node) {
    var chats = cy.nodes("[kind='chat']");
    panel.replaceChildren(el("div", "kind", "нейросеть"), el("h2", null, node.data("label")),
      el("p", "meta", "Чатов: " + chats.length + " · групп: " + node.outgoers("node").length),
      el("p", "empty", "Нажмите на чат — он разветвится по промптам. Нажмите на промпт или файл, чтобы прочитать его."));
  }

  function button(text, cls, onClick) {
    var b = el("button", "btn " + (cls || ""), text);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }

  function fileList(files) {
    var ul = el("ul", "files");
    files.forEach(function (f) {
      var li = el("li");
      li.appendChild(el("span", "mark", f.origin === "assistant" ? "◆" : "□"));
      var label = f.name + (f.size ? " · " + fmtSize(f.size) : "");
      if (f.has_content || f.has_blob) {
        var a = el("a", null, label); a.href = "#";
        a.addEventListener("click", function (ev) { ev.preventDefault(); if (f.has_content) showFile(f.id); else showBlob(f); });
        li.appendChild(a);
      } else li.appendChild(el("span", null, label));
      li.appendChild(el("span", "badge", f.origin === "assistant" ? "нейросеть" : "вы"));
      ul.appendChild(li);
    });
    return ul;
  }

  function showChat(id) {
    panel.replaceChildren(el("div", "kind", "чат"), el("p", "empty", "Загрузка…"));
    fetchChat(id).then(function (c) {
      var dl = el("dl");
      [["Нейросеть", c.provider], ["Создан", fmtDate(c.created_at)], ["Обновлён", fmtDate(c.updated_at)],
       ["Сообщений", String(c.message_count)], ["Промптов", String(exchanges(c).length)], ["Тема", c.topic || "—"]
      ].forEach(function (p) { dl.appendChild(el("dt", null, p[0])); dl.appendChild(el("dd", null, p[1])); });
      var actions = el("div", "panel-actions");
      actions.appendChild(button("Читать чат", "", function () { openReader(id); }));
      if (!cardMode()) {
        actions.appendChild(button(expanded[id] ? "Свернуть ветки" : "Развернуть ветки", "ghost", function () {
          toggleChat(id).then(function () { showChat(id); });
        }));
      }
      var parts = [el("div", "kind", "чат"), el("h2", null, c.title), dl, actions];
      var user = c.files.filter(function (f) { return f.origin !== "assistant"; });
      var gen = c.files.filter(function (f) { return f.origin === "assistant"; });
      parts.push(el("h3", null, "Ваши файлы · " + user.length));
      parts.push(user.length ? fileList(user) : el("p", "empty", "Нет"));
      parts.push(el("h3", null, "Файлы нейросети · " + gen.length));
      parts.push(gen.length ? fileList(gen) : el("p", "empty", "Нет"));
      parts.push(el("h3", null, "Промпты"));
      var ol = el("ol", "prompts");
      exchanges(c).forEach(function (ex, i) {
        var li = el("li"), a = el("a", null, short(ex.prompt ? ex.prompt.text : "(ответ без запроса)", 90) || "(только файлы)");
        a.href = "#";
        a.addEventListener("click", function (ev) { ev.preventDefault(); var n = cy.$id("x:" + id + ":" + i); if (n.length) onTap(n); else showExchange(id, i); });
        li.appendChild(a); ol.appendChild(li);
      });
      parts.push(ol);
      panel.replaceChildren.apply(panel, parts);
    }).catch(function () { showMessage("Чат не найден", "Возможно, данные были удалены."); });
  }

  function messageBlock(m, who) {
    var d = el("div", "msg" + (m.role === "user" ? " user" : ""));
    d.appendChild(el("span", "who", who + (m.created_at ? " · " + fmtDate(m.created_at) : "")));
    d.appendChild(el("div", "text", m.text + (m.truncated ? "\n…(сообщение обрезано)" : "")));
    if (m.files && m.files.length) d.appendChild(fileList(m.files));
    return d;
  }

  function showExchange(chatId, i) {
    fetchChat(chatId).then(function (c) {
      var ex = exchanges(c)[i];
      if (!ex) return;
      var parts = [el("div", "kind", "промпт " + (i + 1) + " из " + exchanges(c).length), el("h2", null, short(c.title, 80))];
      var actions = el("div", "panel-actions");
      actions.appendChild(button("Читать чат", "", function () { openReader(chatId, i); }));
      actions.appendChild(button("К чату", "ghost", function () { if (cardMode()) showChat(chatId); else onTap(cy.$id("c:" + chatId)); }));
      parts.push(actions);
      if (ex.prompt) parts.push(messageBlock(ex.prompt, "вы"));
      ex.answers.forEach(function (a) { parts.push(messageBlock(a, c.provider)); });
      panel.replaceChildren.apply(panel, parts);
    });
  }

  function showFileInfo(node) {
    var gen = node.data("origin") === "assistant";
    panel.replaceChildren(el("div", "kind", gen ? "файл нейросети" : "ваш файл"), el("h2", null, node.data("label")),
      el("p", "empty", gen ? "Содержимого нет в выгрузке — известно только имя файла." : "Выгрузка хранит только имя прикреплённого файла."),
      (function () { var a = el("div", "panel-actions"); a.appendChild(button("К промпту", "ghost", function () { onTap(cy.$id("x:" + node.data("chat") + ":" + node.data("index"))); })); return a; })());
  }


  // ссылка на скачивание с сервера: файл отдаётся «вложением», в браузере не выполняется
  function downloadLink(id) {
    var a = el("a", "btn", "Скачать");
    a.href = "/files/" + id + "/download";
    a.setAttribute("download", "");
    return a;
  }

  function toChat(chatId) {
    if (cardMode()) { navigateToChat(chatId); return; }
    var n = cy.$id("c:" + chatId);
    if (n.length) onTap(n);
  }

  // двоичный файл (xlsx, pdf, картинка) из Claude: сведения, превью картинки и скачивание
  function showBlob(f) {
    var dl = el("dl");
    [["Тип", f.mime || "—"], ["Размер", fmtSize(f.size)]].forEach(function (p) {
      dl.appendChild(el("dt", null, p[0])); dl.appendChild(el("dd", null, p[1]));
    });
    var actions = el("div", "panel-actions");
    actions.appendChild(downloadLink(f.id));
    var parts = [el("div", "kind", f.origin === "assistant" ? "файл нейросети" : "файл"), el("h2", null, f.name), dl, actions];
    if (f.preview) { var img = el("img", "preview"); img.alt = f.name; img.src = "/files/" + f.id + "/preview"; parts.push(img); }
    else parts.push(el("p", "meta", "Просмотр в браузере для этого типа недоступен — скачайте файл."));
    panel.replaceChildren.apply(panel, parts);
  }

  function showFile(id) {
    panel.replaceChildren(el("div", "kind", "файл нейросети"), el("p", "empty", "Загрузка…"));
    fetch("/api/file/" + id, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (f) {
        var dl = el("dl");
        [["Чат", f.chat_title], ["Тип", f.mime || "—"], ["Размер", fmtSize(new Blob([f.content]).size)]].forEach(function (p) {
          dl.appendChild(el("dt", null, p[0])); dl.appendChild(el("dd", null, p[1]));
        });
        var actions = el("div", "panel-actions");
        actions.appendChild(downloadLink(f.id));
        actions.appendChild(button("К чату", "ghost", function () { toChat(f.chat_id); }));
        var limit = 30000;
        var pre = el("pre", "content", f.content.length > limit ? f.content.slice(0, limit) + "\n…" : f.content);
        panel.replaceChildren(el("div", "kind", f.origin === "assistant" ? "файл нейросети" : "файл"), el("h2", null, f.name), dl, actions, pre);
      })
      .catch(function () { showMessage("Файл недоступен", "Содержимого нет или данные удалены."); });
  }

  // ---------- легенда ----------
  var LEGEND = {
    time: [["sw provider", "Нейросеть"], ["sw topic", "Месяц"], ["sw chat", "Чат"], ["sw prompt", "Промпт"]],
    scheme: [["sw provider", "Нейросеть"], ["sw topic", "Тема"], ["sw chat", "Подтема / чат"], ["sw prompt", "Промпты и файлы чата"],
             ["sw badge", "Число чатов / файлов"]],
    board: [["sw provider", "Нейросеть"], ["sw topic", "Тема"], ["sw chat", "Чат"], ["sw prompt", "Промпт"],
            ["sw file", "Ваш файл"], ["sw genfile", "Файл нейросети"], ["sw link", "Общий файл — связь"]],
    tree: [["provider", "нейросеть"], ["topic", "тема / месяц"], ["chat", "чат"], ["prompt", "промпт"],
           ["file", "ваш файл"], ["genfile", "файл нейросети"]]
  };
  function renderLegend() {
    var box = document.querySelector(".legend");
    var rows = LEGEND[LEGEND[state.layout] ? state.layout : "tree"];
    box.classList.toggle("swatches", state.layout === "board" || cardMode());
    box.replaceChildren.apply(box, rows.map(function (r) { return el("span", r[0], r[1]); }));
  }

  // ---------- окно чтения чата ----------
  function openReader(chatId, scrollTo) {
    fetchChat(chatId).then(function (c) {
      var body = reader.querySelector(".reader-body");
      reader.querySelector(".reader-title").textContent = c.title;
      reader.querySelector(".reader-meta").textContent = c.provider + " · " + fmtDate(c.created_at) + " · сообщений: " + c.message_count;
      var parts = [];
      exchanges(c).forEach(function (ex, i) {
        var sec = el("section", "exchange");
        sec.id = "ex-" + i;
        sec.appendChild(el("div", "kind", "промпт " + (i + 1)));
        if (ex.prompt) sec.appendChild(messageBlock(ex.prompt, "вы"));
        ex.answers.forEach(function (a) { sec.appendChild(messageBlock(a, c.provider)); });
        parts.push(sec);
      });
      body.replaceChildren.apply(body, parts);
      if (!reader.open) reader.showModal();
      var target = scrollTo !== undefined ? document.getElementById("ex-" + scrollTo) : null;
      body.scrollTop = target ? target.offsetTop - 10 : 0;
    });
  }
  reader.querySelector(".reader-close").addEventListener("click", function () { reader.close(); });
  reader.addEventListener("click", function (e) {
    var a = e.target.closest("a");
    if (a && a.getAttribute("href") === "#") reader.close();  // открыть файл — в панели
  });

  // ---------- «Схема»: пошаговое раскрытие (нейросеть → тема → подтема → чат → промпт) ----------
  // На экране только раскрытая ветка; остальное свёрнуто. Каждый уровень — отдельный столбец
  // или ряд с рассчитанными размерами карточек, поэтому карточки не пересекаются.
  var tree = null;                                   // ответ /api/tree
  var path = { topic: null, sub: null, chat: null };  // что раскрыто

  function schemeStyles() {
    var ink = css("--ink"), bg = css("--bg"), muted = css("--muted");
    var line = "rgba(237,237,237,.55)";
    return [
      { selector: "node", style: { "shape": "round-rectangle", "label": "data(text)", "text-wrap": "wrap",
          "text-valign": "center", "text-halign": "center", "font-family": css("--sans-font"), "font-size": 13,
          "line-height": 1.3, "padding": 12, "width": 200, "text-max-width": 180, "height": "label",
          "background-color": "#232323", "color": "#efefef", "border-width": 1.5, "border-color": "#6a6a6a",
          "overlay-opacity": 0, "transition-property": "opacity", "transition-duration": "250ms" } },
      { selector: "node[sk='prov']", style: { "background-color": "#ffffff", "color": "#0a0a0a", "font-size": 20,
          "font-weight": 700, "width": 210, "text-max-width": 190, "padding": 18, "border-color": "#ffffff" } },
      { selector: "node[sk='topic']", style: { "background-color": "#d6d6d6", "color": "#0a0a0a", "font-weight": 600,
          "font-size": 14, "width": 210, "text-max-width": 190, "border-color": "#d6d6d6" } },
      { selector: "node[sk='topic'].faded", style: { "background-color": bg, "color": muted, "border-style": "dashed",
          "border-color": "#555", "font-size": 11.5, "font-weight": 400, "width": 170, "text-max-width": 150, "padding": 8 } },
      { selector: "node[sk='sub']", style: { "width": 220, "text-max-width": 200 } },
      { selector: "node[sk='chat']", style: { "background-color": "#2e2e2e", "width": 230, "text-max-width": 210,
          "font-weight": 600, "border-color": "#8a8a8a" } },
      { selector: "node[sk='meta']", style: { "background-color": "#141414", "color": "#bdbdbd", "font-size": 11.5,
          "width": 230, "text-max-width": 210, "padding": 8, "border-style": "dashed", "border-color": "#8a8a8a" } },
      { selector: "node[sk='prompt']", style: { "background-color": "#181818", "color": "#d6d6d6", "font-size": 12,
          "width": 210, "text-max-width": 190, "border-color": "#6a6a6a" } },
      { selector: "node[sk='badge']", style: { "shape": "ellipse", "width": "label", "height": "label", "padding": 7,
          "background-color": bg, "color": ink, "border-color": ink, "font-size": 12, "font-weight": 700,
          "font-family": css("--mono-font") } },
      { selector: "node[sk='badge'][zero]", style: { "color": muted, "border-color": "#555" } },
      { selector: "node.on", style: { "border-width": 3, "border-color": "#ffffff" } },
      { selector: "node[sk='topic'].on", style: { "border-color": "#ffffff", "background-color": "#ffffff" } },
      { selector: "node.hit", style: { "border-width": 3, "border-color": "#ffffff", "border-style": "solid" } },
      { selector: "edge", style: { "curve-style": "taxi", "taxi-direction": "data(dir)", "taxi-turn": "50%",
          "taxi-turn-min-distance": 14, "width": 1.4, "line-color": line, "target-arrow-shape": "none",
          "source-endpoint": "outside-to-node", "target-endpoint": "outside-to-node" } },
      { selector: "edge[dir='auto']", style: { "taxi-turn": "45%" } },
      { selector: "edge.near", style: { "taxi-turn": -46 } },
      { selector: "edge.straight", style: { "curve-style": "straight" } },
      { selector: "edge.bracket", style: { "taxi-turn": 0, "taxi-turn-min-distance": 0, "source-endpoint": "0 0" } },
      { selector: "node[sk='junction']", style: { "width": 1, "height": 1, "padding": 0, "opacity": 0, "events": "no", "label": "" } },  // излом у самых карточек, ниже всего, что над ними
      { selector: "edge.faded", style: { "line-style": "dashed", "line-color": "rgba(237,237,237,.25)", "width": 1 } },
      { selector: "edge.dot", style: { "source-arrow-shape": "circle", "target-arrow-shape": "circle",
          "source-arrow-color": ink, "target-arrow-color": ink, "arrow-scale": 0.45 } }
    ];
  }

  function plural(n, one, few, many) {
    var m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return n + " " + one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return n + " " + few;
    return n + " " + many;
  }

  function topicById(id) { return tree.topics.filter(function (t) { return t.id === id; })[0]; }
  function subsOf(t) {  // тема без подтем — одна «неявная» подтема со всеми чатами
    return t.subtopics.length ? t.subtopics : [{ id: "all-" + t.id, label: t.label, count: t.chats.length, chats: t.chats, implicit: true }];
  }
  function subById(t, id) { return subsOf(t).filter(function (s) { return String(s.id) === String(id); })[0]; }

  function loadScheme(seq) {
    var params = new URLSearchParams();
    var f = document.getElementById("from").value, t = document.getElementById("to").value;
    if (f) params.set("from", f);
    if (t) params.set("to", t);
    return fetch("/api/tree/" + encodeURIComponent(provider) + "?" + params.toString(), { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        if (seq !== undefined && seq !== loadSeq) return;
        tree = data;
        if (path.topic && !topicById(path.topic)) path = { topic: null, sub: null, chat: null };
        if (cy) cy.destroy();
        cy = cytoscape({ container: document.getElementById("cy"), style: schemeStyles(), wheelSensitivity: 0.25,
          minZoom: 0.1, maxZoom: 2.5, boxSelectionEnabled: false, autoungrabify: true });
        cy.on("tap", "node", function (e) { schemeTap(e.target); });
        cy.on("mouseover", "node", function () { cy.container().style.cursor = "pointer"; });
        cy.on("mouseout", "node", function () { cy.container().style.cursor = ""; });
        redraw();
        renderLegend();
        return renderScheme(true);
      })
      .catch(function () { showMessage("Не удалось загрузить схему", "Обновите страницу или войдите снова."); });
  }

  // желаемый набор карточек и связей для текущего пути
  // хронология: месяцы по дате создания чатов
  var MONTHS_RU = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];
  function allChats() {
    var out = [];
    tree.topics.forEach(function (t) { subsOf(t).forEach(function (s) { out = out.concat(s.chats); }); });
    return out;
  }
  function monthsOf() {
    var map = {};
    allChats().forEach(function (c) {
      var k = c.created_at ? c.created_at.slice(0, 7) : "~";
      (map[k] = map[k] || []).push(c);
    });
    return Object.keys(map).sort().map(function (k) {
      var chats = map[k].sort(function (a, b) { return (a.created_at || "") < (b.created_at || "") ? -1 : 1; });
      var label = k === "~" ? "без даты" : MONTHS_RU[Number(k.slice(5, 7)) - 1] + " " + k.slice(0, 4);
      return { key: k, label: label, chats: chats };
    });
  }

  function wantedTime(chatData) {
    var nodes = [], edges = [];
    function N(id, sk, text, extra) { var d = { id: id, sk: sk, text: text }; for (var k in extra || {}) d[k] = extra[k]; nodes.push(d); }
    function E(a, b, dir, cls) { edges.push({ id: "e:" + a + ">" + b, source: a, target: b, dir: dir || "auto", cls: cls || "" }); }
    var p = tree.provider;
    N("prov", "prov", p.label.toUpperCase() + "\n" + plural(p.count, "чат", "чата", "чатов"));
    monthsOf().forEach(function (m) {
      N("mo:" + m.key, "topic", m.label + "\n" + plural(m.chats.length, "чат", "чата", "чатов"), { mkey: m.key });
      E("prov", "mo:" + m.key, "downward", "near");
      N("a:" + m.key, "junction", "", {});  // точка под месяцем: отсюда вертикальная «скобка» к чатам
      E("mo:" + m.key, "a:" + m.key, "downward", "straight");
      var prev = "a:" + m.key;
      m.chats.forEach(function (c) {
        var on = path.chat === c.id;
        var d = c.created_at ? new Date(c.created_at).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }) : "—";
        N("c:" + c.id, "chat", short(c.title, 60) + "\n" + d + " · " + plural(c.prompts, "промпт", "промпта", "промптов") +
          " · " + plural(c.files, "файл", "файла", "файлов"), { cid: c.id, on: on });
        // «скобка» из прямых отрезков: точка на вертикали слева → короткий отвод вправо к карточке
        N("j:" + c.id, "junction", "", {});
        E(prev, "j:" + c.id, "downward", "straight");
        E("j:" + c.id, "c:" + c.id, "rightward", "straight");
        prev = "j:" + c.id;
        if (on && chatData) {
          N("ac:" + c.id, "junction", "", {});
          E("c:" + c.id, "ac:" + c.id, "downward", "straight");
          var pprev = "ac:" + c.id;
          exchanges(chatData).forEach(function (ex, i) {
            var files = exchangeFiles(ex), txt = ex.prompt ? ex.prompt.text : (ex.answers[0] ? ex.answers[0].text : "");
            N("p:" + i, "prompt", "Промпт " + (i + 1) + " · " + plural(files.length, "файл", "файла", "файлов") + "\n" +
              (short(txt, 60) || "(только файлы)"), { idx: i });
            N("jp:" + i, "junction", "", {});
            E(pprev, "jp:" + i, "downward", "straight");
            E("jp:" + i, "p:" + i, "rightward", "straight");
            pprev = "jp:" + i;
          });
        }
      });
    });
    return { nodes: nodes, edges: edges };
  }

  // столбец на месяц; в столбце — карточки чатов друг под другом, у развёрнутого — промпты с отступом.
  // Линии: от месяца вниз по «скобке» (слева от карточек) и короткий отвод вправо к каждой карточке.
  function timePositions(chatData) {
    var pos = {}, size = function (id) { var n = cy.$id(id); return { w: n.outerWidth(), h: n.outerHeight() }; };
    var months = monthsOf(), COLW = 450, IND = 26, GAP = 12;
    var x0 = -((months.length - 1) * COLW) / 2, monthTop = 0, maxH = 0;
    months.forEach(function (m) { maxH = Math.max(maxH, size("mo:" + m.key).h); });
    pos["prov"] = { x: 0, y: monthTop - 150 };
    months.forEach(function (m, i) {
      var mx = x0 + i * COLW, ms = size("mo:" + m.key);
      pos["mo:" + m.key] = { x: mx, y: monthTop + maxH / 2 };
      var spine = mx, y = monthTop + maxH / 2 + ms.h / 2 + 18;
      pos["a:" + m.key] = { x: spine, y: monthTop + maxH / 2 + ms.h / 2 + 2 };
      m.chats.forEach(function (c) {
        var cs = size("c:" + c.id), cx = spine + IND + cs.w / 2;
        pos["c:" + c.id] = { x: cx, y: y + cs.h / 2 };
        pos["j:" + c.id] = { x: spine, y: y + cs.h / 2 };
        y += cs.h + GAP;
        if (path.chat === c.id && chatData) {
          var sub = cx - cs.w / 2 + IND;  // своя «скобка» промптов — внутри левого края карточки чата
          pos["ac:" + c.id] = { x: sub, y: y - GAP - 1 };  // у нижнего края карточки чата
          exchanges(chatData).forEach(function (_, k) {
            var ps = size("p:" + k);
            pos["p:" + k] = { x: sub + IND + ps.w / 2, y: y + ps.h / 2 };
            pos["jp:" + k] = { x: sub, y: y + ps.h / 2 };
            y += ps.h + 8;
          });
          y += 10;
        }
      });
    });
    return pos;
  }

  function wanted(chatData) {
    if (state.layout === "time") return wantedTime(chatData);
    var nodes = [], edges = [];
    function N(id, sk, text, extra) { var d = { id: id, sk: sk, text: text }; for (var k in extra || {}) d[k] = extra[k]; nodes.push(d); }
    function E(a, b, dir, cls) { edges.push({ id: "e:" + a + ">" + b, source: a, target: b, dir: dir || "auto", cls: cls || "" }); }
    var p = tree.provider;
    N("prov", "prov", p.label.toUpperCase() + "\n" + plural(p.count, "чат", "чата", "чатов"));
    tree.topics.forEach(function (t) {
      var on = path.topic === t.id;
      N("t:" + t.id, "topic", t.label + "\n" + plural(t.count, "чат", "чата", "чатов"), { tid: t.id, faded: !!path.topic && !on, on: on });
      E("prov", "t:" + t.id, path.topic ? (on ? "rightward" : "leftward") : "auto", path.topic && !on ? "faded" : "");
    });
    if (!path.topic) return { nodes: nodes, edges: edges };
    var t = topicById(path.topic);
    subsOf(t).forEach(function (s) {
      if (s.implicit) return;
      var on = String(path.sub) === String(s.id);
      N("s:" + s.id, "sub", s.label, { sid: s.id, on: on });
      N("b:" + s.id, "badge", "+" + s.count, { sid: s.id });
      E("t:" + t.id, "s:" + s.id, "rightward");
      E("s:" + s.id, "b:" + s.id, "rightward", "dot");
    });
    var sub = path.sub !== null ? subById(t, path.sub) : (t.subtopics.length ? null : subsOf(t)[0]);
    if (!sub) return { nodes: nodes, edges: edges };
    var parentId = "t:" + t.id;
    if (!sub.implicit) {  // от кружка «+N» вправо в свободное место, оттуда вниз к чатам
      parentId = "j";
      N("j", "junction", "", {});
      E("b:" + sub.id, "j", "rightward", "straight");
    }
    sub.chats.forEach(function (c) {
      var on = path.chat === c.id;
      N("c:" + c.id, "chat", short(c.title, 60), { cid: c.id, on: on });
      N("m:" + c.id, "meta", plural(c.prompts, "промпт", "промпта", "промптов") + " · " + plural(c.files, "файл", "файла", "файлов"), { cid: c.id });
      E(parentId, "c:" + c.id, "downward", "near");
    });
    if (path.chat && chatData) {
      exchanges(chatData).forEach(function (ex, i) {
        var files = exchangeFiles(ex);
        var txt = ex.prompt ? ex.prompt.text : (ex.answers[0] ? ex.answers[0].text : "");
        N("p:" + i, "prompt", "Промпт " + (i + 1) + "\n" + (short(txt, 70) || "(только файлы)"), { idx: i });
        N("pf:" + i, "badge", plural(files.length, "файл", "файла", "файлов"), { idx: i, zero: files.length ? undefined : true });
        E("m:" + path.chat, "p:" + i, "downward", "near");
        E("p:" + i, "pf:" + i, "downward", "dot");
      });
    }
    return { nodes: nodes, edges: edges };
  }

  // размеры карточек → координаты; уровни — столбцы и ряды с зазорами, без пересечений
  function schemePositions(chatData) {
    if (state.layout === "time") return timePositions(chatData);
    var pos = {}, GAP = 22, size = function (id) { var n = cy.$id(id); return { w: n.outerWidth(), h: n.outerHeight() }; };
    var tops = tree.topics;
    if (!path.topic) {  // шаги 1–2: темы по кругу на равных расстояниях
      pos["prov"] = { x: 0, y: 0 };
      var maxW = 0, maxH = 0;
      tops.forEach(function (t) { var s = size("t:" + t.id); maxW = Math.max(maxW, s.w); maxH = Math.max(maxH, s.h); });
      var n = Math.max(tops.length, 1);
      var R = Math.max(280, (n * (Math.max(maxW, maxH * 2) + 40)) / (2 * Math.PI));
      tops.forEach(function (t, i) {
        var a = -Math.PI / 2 + (2 * Math.PI * i) / n;
        pos["t:" + t.id] = { x: Math.cos(a) * R * 1.25, y: Math.sin(a) * R };
      });
      return pos;
    }
    // шаги 3–5: слева свёрнутые темы, затем нейросеть → тема → подтемы
    pos["prov"] = { x: 0, y: 0 };
    var t = topicById(path.topic);
    var others = tops.filter(function (x) { return x.id !== t.id; });
    var colH = others.reduce(function (h, x) { return h + size("t:" + x.id).h + 12; }, -12);
    var y = -colH / 2;
    others.forEach(function (x) { var s = size("t:" + x.id); pos["t:" + x.id] = { x: -330, y: y + s.h / 2 }; y += s.h + 12; });
    var pw = size("prov").w, tw = size("t:" + t.id).w;
    var tx = pw / 2 + 110 + tw / 2;
    pos["t:" + t.id] = { x: tx, y: 0 };
    var subs = subsOf(t).filter(function (s) { return !s.implicit; });
    var subX = tx + tw / 2 + 120 + 110;
    var sh = subs.reduce(function (h, s) { return h + size("s:" + s.id).h + GAP; }, -GAP);
    y = -sh / 2;
    subs.forEach(function (s) {
      var z = size("s:" + s.id), b = size("b:" + s.id);
      pos["s:" + s.id] = { x: subX, y: y + z.h / 2 };
      pos["b:" + s.id] = { x: subX + z.w / 2 + 34 + b.w / 2, y: y + z.h / 2 };
      y += z.h + GAP;
    });
    var bottom = Math.max(colH / 2, sh / 2, size("prov").h / 2);
    var sub = path.sub !== null ? subById(t, path.sub) : (t.subtopics.length ? null : subsOf(t)[0]);
    if (!sub) return pos;
    // шаг 4: чаты — одна строка под выбранной подтемой. Ствол линии идёт от кружка «+N» вправо
    // (точка-развилка правее всех кружков), затем вниз; горизонтальный излом — у самой строки.
    var anchorX = tx;
    if (!sub.implicit) {
      var bp = pos["b:" + sub.id], bw = size("b:" + sub.id).w;
      var badgeRight = 0;
      subs.forEach(function (x) { badgeRight = Math.max(badgeRight, pos["b:" + x.id].x + size("b:" + x.id).w / 2); });
      pos["j"] = { x: Math.max(bp.x + bw / 2, badgeRight) + 40, y: bp.y };
      anchorX = pos["j"].x;
    }
    var rowTop = bottom + 110, cw = 0, chH = 0;
    sub.chats.forEach(function (c) { cw = Math.max(cw, size("c:" + c.id).w); });
    var GX = 40, total = sub.chats.length * cw + (sub.chats.length - 1) * GX;
    var x = anchorX - total / 2 + cw / 2;
    if (sub.chats.length % 2 === 1 && sub.chats.length > 1) x += (cw + GX) / 2;  // ствол — в просвете, не сквозь карточку
    sub.chats.forEach(function (c) {
      var a = size("c:" + c.id), m = size("m:" + c.id);
      pos["c:" + c.id] = { x: x, y: rowTop + a.h / 2 };
      pos["m:" + c.id] = { x: x, y: rowTop + a.h + 4 + m.h / 2 };  // две части одной карточки рядом
      chH = Math.max(chH, a.h + 4 + m.h);
      x += cw + GX;
    });
    // шаг 5: промпты — ряды по 5 под выбранным чатом; под каждым кружок с числом файлов
    if (path.chat && chatData && pos["c:" + path.chat]) {
      var exs = exchanges(chatData), PP = 5, pwid = 0, GP = 30;
      exs.forEach(function (_, i) { pwid = Math.max(pwid, size("p:" + i).w); });
      var top = rowTop + chH + 90, cx = pos["c:" + path.chat].x;
      var multi = exs.length > PP;
      for (var r = 0; r * PP < exs.length; r++) {
        var cnt = Math.min(PP, exs.length - r * PP), w2 = cnt * pwid + (cnt - 1) * GP, x2 = cx - w2 / 2 + pwid / 2, rh = 0;
        if (multi && cnt % 2 === 1) x2 += (pwid + GP) / 2;  // ствол к следующим рядам — в просвете
        for (var k = 0; k < cnt; k++) {
          var i2 = r * PP + k, ps = size("p:" + i2), bs = size("pf:" + i2);
          pos["p:" + i2] = { x: x2, y: top + ps.h / 2 };
          pos["pf:" + i2] = { x: x2, y: top + ps.h + 26 + bs.h / 2 };
          rh = Math.max(rh, ps.h + 26 + bs.h);
          x2 += pwid + GP;
        }
        top += rh + 80;
      }
    }
    return pos;
  }

  var renderToken = 0;
  function renderScheme(first) {
    var token = ++renderToken;
    var chatP = path.chat ? fetchChat(path.chat) : Promise.resolve(null);
    return chatP.then(function (chatData) {
      if (token !== renderToken || !cy) return;
      var want = wanted(chatData);
      var keep = {};
      want.nodes.concat(want.edges).forEach(function (d) { keep[d.id] = true; });
      cy.elements().filter(function (e) { return !keep[e.id()]; }).remove();
      want.nodes.forEach(function (d) {
        var n = cy.$id(d.id);
        if (!n.length) {
          var parentEdge = want.edges.filter(function (e) { return e.target === d.id; })[0];
          var from = parentEdge && cy.$id(parentEdge.source).length ? cy.$id(parentEdge.source).position() : { x: 0, y: 0 };
          n = cy.add({ group: "nodes", data: d, position: { x: from.x, y: from.y } });
          n.style("opacity", 0);
        } else {
          n.data(d);
        }
        n.toggleClass("faded", !!d.faded).toggleClass("on", !!d.on);
      });
      want.edges.forEach(function (d) {
        var e = cy.$id(d.id);
        if (!e.length) e = cy.add({ group: "edges", data: d });
        e.removeClass("faded dot near straight").addClass(d.cls);
      });
      var pos = schemePositions(chatData);
      var ani = cy.collection();
      cy.nodes().forEach(function (n) {
        var p = pos[n.id()] || { x: 0, y: 0 };
        if (first) { n.position(p); n.style("opacity", 1); }
        else { ani = ani.union(n); n.animate({ position: p, style: { opacity: 1 } }, { duration: 380, easing: "ease-in-out-cubic" }); }
      });
      setTimeout(function () { cy.nodes().forEach(function (n) { n.position(pos[n.id()] || n.position()); }); schemeCamera(first); }, first ? 0 : 400);
      updateCrumbs(chatData);
      void ani;
    });
  }

  // камера: показать текущий уровень целиком (то, что только что раскрылось, и путь к нему)
  function schemeCamera(instant) {
    var focusSet = cy.nodes();
    if (state.layout === "time") {
      if (path.chat) focusSet = cy.$id("c:" + path.chat).union(cy.nodes("[sk='prompt']"));
      var lg0 = document.querySelector(".legend");
      var v0 = viewFor(focusSet.boundingBox(), function () { return 20; }, 1.0, lg0 && lg0.offsetParent ? lg0.offsetWidth + 16 : 0);
      if (instant) cy.viewport(v0); else cy.animate(v0, { duration: 350 });
      return;
    }
    if (path.chat) focusSet = cy.nodes("[sk='prompt'],[sk='badge'][idx >= 0]").union(cy.$id("c:" + path.chat)).union(cy.$id("m:" + path.chat));
    else if (path.sub !== null || (path.topic && !topicById(path.topic).subtopics.length)) focusSet = cy.nodes("[sk='chat'],[sk='meta'],[sk='sub'],[sk='topic'].on");
    else if (path.topic) focusSet = cy.nodes("[sk='prov'],[sk='topic'].on,[sk='sub'],[sk='badge']");
    var bb = focusSet.boundingBox();
    var lg = document.querySelector(".legend");
    var view = viewFor(bb, function () { return 20; }, 1.0, lg && lg.offsetParent ? lg.offsetWidth + 16 : 0);
    if (instant) cy.viewport(view); else cy.animate(view, { duration: 350 });
  }

  function go(next) {
    path = { topic: next.topic === undefined ? path.topic : next.topic, sub: next.sub === undefined ? path.sub : next.sub,
             chat: next.chat === undefined ? path.chat : next.chat };
    return renderScheme(false);
  }

  function schemeTap(node) {
    var sk = node.data("sk");
    if (state.layout === "time") {
      if (sk === "prov") { go({ chat: null }); showOverviewScheme(); return; }
      if (sk === "topic") {
        var m = monthsOf().filter(function (x) { return x.key === node.data("mkey"); })[0];
        panel.replaceChildren(el("div", "kind", "месяц"), el("h2", null, m.label),
          el("p", "meta", plural(m.chats.length, "чат", "чата", "чатов")), el("h3", null, "Чаты"), chatLinks(m.chats));
        return;
      }
      if (sk === "chat") {
        var id = node.data("cid");
        if (path.chat === id) { go({ chat: null }); return; }
        go({ chat: id }); showChat(id); return;
      }
      if (sk === "prompt") showExchange(path.chat, node.data("idx"));
      return;
    }
    if (sk === "prov") { go({ topic: null, sub: null, chat: null }); showOverviewScheme(); return; }
    if (sk === "topic") {
      var tid = node.data("tid");
      if (path.topic === tid && path.sub === null) { go({ topic: null, sub: null, chat: null }); showOverviewScheme(); return; }
      go({ topic: tid, sub: null, chat: null }); showTopicPanel(topicById(tid)); return;
    }
    if (sk === "sub" || (sk === "badge" && node.data("sid") !== undefined)) {
      var sid = node.data("sid"), t = topicById(path.topic);
      if (String(path.sub) === String(sid) && !path.chat) { go({ sub: null, chat: null }); showTopicPanel(t); return; }
      go({ sub: sid, chat: null }); showSubPanel(subById(t, sid)); return;
    }
    if (sk === "chat") {
      var cid = node.data("cid");
      if (path.chat === cid) { go({ chat: null }); return; }
      go({ chat: cid }); showChat(cid); return;
    }
    if (sk === "meta") { showChat(node.data("cid")); return; }
    if (sk === "prompt") { showExchange(path.chat, node.data("idx")); return; }
    if (sk === "badge") { showExchangeFiles(path.chat, node.data("idx")); }
  }

  function showOverviewScheme() {
    var p = tree.provider;
    panel.replaceChildren(el("div", "kind", "нейросеть"), el("h2", null, p.label),
      el("p", "meta", plural(p.count, "чат", "чата", "чатов") + " · " + plural(tree.topics.length, "тема", "темы", "тем")),
      el("p", "empty", state.layout === "time"
        ? "Месяцы идут слева направо, чаты месяца — сверху вниз по датам. Нажмите на чат — под ним появятся его промпты."
        : "Нажмите на тему — она раскроется на подтемы. Число в кружке — сколько в подтеме чатов."));
  }

  function chatLinks(chats) {
    var ul = el("ul", "chatlist");
    chats.forEach(function (c) {
      var li = el("li"), a = el("a", null, c.title);
      a.href = "#";
      a.addEventListener("click", function (ev) { ev.preventDefault(); navigateToChat(c.id); });
      li.appendChild(a);
      li.appendChild(el("span", "meta", " · " + plural(c.prompts, "промпт", "промпта", "промптов") + " · " + plural(c.files, "файл", "файла", "файлов")));
      ul.appendChild(li);
    });
    return ul;
  }

  function showTopicPanel(t) {
    var parts = [el("div", "kind", "тема"), el("h2", null, t.label), el("p", "meta", plural(t.count, "чат", "чата", "чатов"))];
    if (t.subtopics.length) {
      parts.push(el("h3", null, "Подтемы"));
      var ul = el("ul", "chatlist");
      t.subtopics.forEach(function (s) {
        var li = el("li"), a = el("a", null, s.label + " (+" + s.count + ")");
        a.href = "#";
        a.addEventListener("click", function (ev) { ev.preventDefault(); go({ sub: s.id, chat: null }); showSubPanel(s); });
        li.appendChild(a); ul.appendChild(li);
      });
      parts.push(ul);
    } else {
      parts.push(el("h3", null, "Чаты"), chatLinks(t.chats));
    }
    panel.replaceChildren.apply(panel, parts);
  }

  function showSubPanel(s) {
    panel.replaceChildren(el("div", "kind", "подтема"), el("h2", null, s.label),
      el("p", "meta", plural(s.count, "чат", "чата", "чатов")), el("h3", null, "Чаты"), chatLinks(s.chats));
  }

  function showExchangeFiles(chatId, i) {
    fetchChat(chatId).then(function (c) {
      var ex = exchanges(c)[i], files = exchangeFiles(ex);
      var parts = [el("div", "kind", "файлы промпта " + (i + 1)), el("h2", null, short(ex.prompt ? ex.prompt.text : c.title, 90))];
      var user = files.filter(function (f) { return f.origin !== "assistant"; });
      var gen = files.filter(function (f) { return f.origin === "assistant"; });
      parts.push(el("h3", null, "Ваши файлы · " + user.length), user.length ? fileList(user) : el("p", "empty", "Нет"));
      parts.push(el("h3", null, "Файлы нейросети · " + gen.length), gen.length ? fileList(gen) : el("p", "empty", "Нет"));
      var act = el("div", "panel-actions");
      act.appendChild(button("Читать промпт и ответ", "", function () { showExchange(chatId, i); }));
      parts.push(act);
      panel.replaceChildren.apply(panel, parts);
    });
  }

  function navigateToChat(chatId) {
    if (state.layout === "time") { go({ chat: chatId }); showChat(chatId); return; }
    for (var i = 0; i < tree.topics.length; i++) {
      var t = tree.topics[i], subs = subsOf(t);
      for (var j = 0; j < subs.length; j++) {
        if (subs[j].chats.some(function (c) { return c.id === chatId; })) {
          go({ topic: t.id, sub: subs[j].implicit ? null : subs[j].id, chat: chatId });
          showChat(chatId);
          return;
        }
      }
    }
  }

  // «хлебные крошки»: где я сейчас; любой уровень кликабелен
  function setBand() {
    var tb = document.querySelector(".toolbar"), cr = document.getElementById("crumbs");
    var bottom = tb.offsetTop + tb.offsetHeight;
    if (cr && !cr.hidden) bottom = cr.offsetTop + cr.offsetHeight;
    wrap.style.setProperty("--band", (bottom + 14) + "px");
  }

  function updateCrumbs(chatData) {
    var box = document.getElementById("crumbs");
    if (!box) return;
    box.hidden = state.layout !== "scheme";
    if (box.hidden) { setBand(); return; }
    var tb = document.querySelector(".toolbar");
    box.style.top = (tb.offsetTop + tb.offsetHeight + 8) + "px";
    var items = [[tree.provider.label, function () { go({ topic: null, sub: null, chat: null }); showOverviewScheme(); }]];
    if (path.topic) {
      var t = topicById(path.topic);
      items.push([t.label, function () { go({ sub: null, chat: null }); showTopicPanel(t); }]);
      var s = path.sub !== null ? subById(t, path.sub) : null;
      if (s && !s.implicit) items.push([s.label, function () { go({ chat: null }); showSubPanel(s); }]);
      if (path.chat && chatData) items.push([short(chatData.title, 40), function () { showChat(path.chat); }]);
    }
    box.replaceChildren.apply(box, items.map(function (it, i) {
      var a = el("button", "crumb" + (i === items.length - 1 ? " last" : ""), it[0]);
      a.type = "button";
      a.addEventListener("click", it[1]);
      return a;
    }));
    setBand();
  }

  function schemeSearch() {
    var q = document.getElementById("q").value.trim().toLowerCase();
    cy.nodes().removeClass("hit");
    if (!q) return;
    var found = [];
    tree.topics.forEach(function (t) {
      subsOf(t).forEach(function (s) {
        s.chats.forEach(function (c) {
          if (c.title.toLowerCase().indexOf(q) >= 0 || c.file_names.some(function (f) { return f.toLowerCase().indexOf(q) >= 0; })) found.push(c);
        });
      });
    });
    cy.nodes("[sk='chat']").filter(function (n) { return found.some(function (c) { return c.id === n.data("cid"); }); }).addClass("hit");
    panel.replaceChildren(el("div", "kind", "поиск"), el("h2", null, "«" + q + "»"),
      el("p", "meta", "Найдено чатов: " + found.length), chatLinks(found));
  }

  // ---------- поиск, фильтры, режимы ----------
  function search() {
    if (!cy) return null;
    if (cardMode()) return schemeSearch();
    var q = document.getElementById("q").value.trim().toLowerCase();
    cy.nodes().removeClass("hit");
    if (!q) { clearFocus(); return null; }
    var hits = cy.nodes().filter(function (n) {
      var k = n.data("kind");
      if (k !== "chat" && k !== "prompt" && k !== "file") return false;
      if ((n.data("label") || "").toLowerCase().indexOf(q) >= 0) return true;
      return k === "chat" && (chatFiles[n.id()] || []).some(function (f) { return f.toLowerCase().indexOf(q) >= 0; });
    });
    hits.addClass("hit");
    var keep = hits;
    hits.forEach(function (h) { keep = keep.union(pathToRoot(h)); });
    focus(keep);
    return hits;
  }

  document.querySelectorAll(".seg button").forEach(function (b) {
    b.addEventListener("click", function () {
      document.querySelectorAll(".seg button").forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); });
      var was = state.layout;
      state.layout = b.dataset.layout;
      var group = state.layout === "time" ? "month" : "topic";
      if (cardMode() || was === "scheme" || was === "time" || group !== state.group) {
        path = { topic: null, sub: null, chat: null };
        state.group = group; load(); if (tree) showOverviewScheme();
      }
      else runLayout(true);
    });
  });
  document.getElementById("q").addEventListener("input", search);
  document.getElementById("q").addEventListener("keydown", function (e) {
    if (e.key === "Enter") { var h = search(); if (h && h.length && !cardMode()) focusView(h); }
  });
  
  document.getElementById("from").addEventListener("change", load);
  document.getElementById("to").addEventListener("change", load);
  document.getElementById("fit").addEventListener("click", function () {
    if (cardMode()) { var lg = document.querySelector(".legend"); cy.animate(viewFor(cy.nodes().boundingBox(), function () { return 20; }, 1.15, lg && lg.offsetParent ? lg.offsetWidth + 16 : 0), { duration: 300 }); }
    else fitAll(true);
  });
  document.getElementById("collapse").addEventListener("click", function () {
    if (cardMode()) { go({ topic: null, sub: null, chat: null }); showOverviewScheme(); return; }
    Object.keys(expanded).forEach(function (id) { delete expanded[id]; removeBranches(id); });
    runLayout(true);
  });
  document.addEventListener("themechange", function () { if (cy) { cy.style(cardMode() ? schemeStyles() : styles()); redraw(); } });
  window.addEventListener("resize", function () { if (cy) { cy.resize(); redraw(); } setBand(); });
  window.__neuromapView = function () { return { zoom: cy.zoom(), layout: state.layout }; };
  load();
})();
