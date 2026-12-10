"""Системные тесты в браузере (Playwright). Запуск: uv run pytest -m system.

Приложение поднимается в потоке на SQLite: Docker и PostgreSQL не нужны.
"""

import base64
import threading
from pathlib import Path

import pytest
from werkzeug.serving import make_server

pytestmark = pytest.mark.system
SAMPLES = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    from neuromap import create_app
    from neuromap.extensions import db

    dbfile = tmp_path_factory.mktemp("db") / "sys.db"
    app = create_app(
        {"SECRET_KEY": "system-test", "SQLALCHEMY_DATABASE_URI": f"sqlite:///{dbfile}"}
    )
    with app.app_context():
        db.create_all()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture()
def page(browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    yield pg
    ctx.close()


def _wait(page, js, timeout=5.0):
    """Ждёт истинности выражения через evaluate (CSP приложения запрещает eval)."""
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if page.evaluate(js):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"не дождались: {js}")


def _register(page, base_url, name):
    page.goto(base_url + "/register")
    page.fill("#username", name)
    page.fill("#password", "password123")
    page.fill("#password2", "password123")
    page.click("form.auth button")


def test_register_and_wrong_login(page, base_url):
    _register(page, base_url, "sys1")
    assert page.url.endswith("/sources")
    page.click("text=Выйти")
    page.fill("#username", "sys1")
    page.fill("#password", "wrong-password")
    page.click("form.auth button")
    assert page.locator(".flash.error").inner_text() == "Неверный логин или пароль."


def test_upload_and_graph_main_scenario(page, base_url):
    _register(page, base_url, "sys2")
    row = page.locator(".source[data-provider=claude]")
    row.locator("input[type=file]").set_input_files(str(SAMPLES / "claude_export.zip"))
    row.locator("form.upload button").click()
    assert "добавлено 30" in page.locator(".flash.success").inner_text()
    row.locator("text=Открыть граф").click()
    page.wait_for_selector("#cy canvas", state="attached")
    assert page.locator(".seg button").count() == 2  # только «Схема» и «Хронология»
    page.click("button[data-layout=time]")
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[sk='chat']\").length > 0")
    count = page.evaluate("document.getElementById('cy')._cyreg.cy.nodes(\"[sk='chat']\").length")
    assert count == 30
    # клик по чату: карточка и ветки по промптам
    _cy(page, "cy.nodes(\"[sk='chat']\")[0].emit('tap')")
    page.wait_for_selector("#panel dl")
    assert page.locator("#panel .kind").inner_text().lower() == "чат"
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[sk='prompt']\").length > 0")
    # клик по промпту: текст промпта и ответа
    _cy(page, "cy.nodes(\"[sk='prompt']\")[0].emit('tap')")
    page.wait_for_selector("#panel .msg.user")
    assert page.locator("#panel .kind").inner_text().lower().startswith("промпт")
    # окно чтения всего чата
    page.click("#panel button:has-text('Читать чат')")
    page.wait_for_selector("dialog#reader[open] .exchange")
    assert page.locator("#reader .msg").count() >= 2
    page.click("#reader .reader-close")
    assert page.errors == []


def test_layouts_search_and_filters(page, base_url):
    _register(page, base_url, "sys3")
    row = page.locator(".source[data-provider=deepseek]")
    row.locator("input[type=file]").set_input_files(str(SAMPLES / "deepseek_export.json"))
    row.locator("form.upload button").click()
    page.goto(base_url + "/graph/deepseek")
    page.wait_for_selector("#cy canvas", state="attached")
    page.click("button[data-layout=time]")
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[mkey]\").length > 0")
    page.fill("#q", "docker")
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes('.hit').length >= 1")
    assert "Найдено чатов" in page.locator("#panel").inner_text()
    assert page.errors == []


def test_wrong_provider_message(page, base_url):
    _register(page, base_url, "sys4")
    row = page.locator(".source[data-provider=claude]")
    row.locator("input[type=file]").set_input_files(str(SAMPLES / "chatgpt_export.zip"))
    row.locator("form.upload button").click()
    assert "Похоже, это выгрузка ChatGPT" in page.locator(".flash.error").inner_text()


def test_mobile_width_has_no_horizontal_scroll(browser, base_url):
    ctx = browser.new_context(viewport={"width": 360, "height": 740})
    pg = ctx.new_page()
    _register(pg, base_url, "sys5")
    assert pg.evaluate("document.documentElement.scrollWidth") <= 360
    ctx.close()


CARD_OVERLAPS = """() => {
  const cy = document.getElementById('cy')._cyreg.cy, bad = [];
  const ns = cy.nodes(':visible').filter(n => n.data('sk') !== 'junction');
  for (let i = 0; i < ns.length; i++) for (let j = i + 1; j < ns.length; j++) {
    const a = ns[i].boundingBox(), b = ns[j].boundingBox();
    const hit = a.x1 < b.x2 && b.x1 < a.x2 && a.y1 < b.y2 && b.y1 < a.y2;
    if (hit) bad.push([ns[i].id(), ns[j].id()]);
  }
  return bad;
}"""


# отрезок линии не должен проходить сквозь чужую карточку (концы — свои карточки или точки-развилки)
EDGES_THROUGH_CARDS = """() => {
  const cy = document.getElementById('cy')._cyreg.cy, bad = [];
  const cards = cy.nodes(':visible').filter(n => n.data('sk') !== 'junction');
  cy.edges(':visible').forEach(e => {
    const pts = [e.sourceEndpoint(), ...(e.segmentPoints() || []), e.targetEndpoint()];
    for (let k = 0; k + 1 < pts.length; k++) {
      const p = pts[k], q = pts[k + 1];
      cards.forEach(n => {
        if (n.same(e.source()) || n.same(e.target())) return;
        const b = n.boundingBox();
        for (let t = 0.05; t < 1; t += 0.05) {
          const x = p.x + (q.x - p.x) * t, y = p.y + (q.y - p.y) * t;
          if (x > b.x1 + 1 && x < b.x2 - 1 && y > b.y1 + 1 && y < b.y2 - 1) {
            bad.push([e.id(), n.id()]); return;
          }
        }
      });
    }
  });
  return bad;
}"""


def _cy(page, js):
    return page.evaluate("() => { const cy = document.getElementById('cy')._cyreg.cy; " + js + " }")


def test_scheme_steps_without_overlaps(page, base_url):
    _register(page, base_url, "sys7")
    row = page.locator(".source[data-provider=chatgpt]")
    row.locator("input[type=file]").set_input_files(str(SAMPLES / "chatgpt_export.zip"))
    row.locator("form.upload button").click()
    page.goto(base_url + "/graph/chatgpt")
    page.wait_for_selector("#cy canvas", state="attached")
    assert page.locator(".seg button[aria-pressed=true]").inner_text() == "Схема"
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[sk='topic']\").length > 0")
    # шаг 1–2: только нейросеть и темы
    assert _cy(page, "return cy.nodes(\"[sk='chat']\").length") == 0
    assert page.evaluate(CARD_OVERLAPS) == []
    steps = [
        ("topic", "[sk='sub']"),  # тема → подтемы с кружками «+N»
        ("sub", "[sk='chat']"),  # подтема → чаты
        ("chat", "[sk='prompt']"),  # чат → промпты
    ]
    for sk, appears in steps:
        _cy(page, f"cy.nodes(\"[sk='{sk}']\")[0].emit('tap')")
        _wait(page, f"document.getElementById('cy')._cyreg.cy.nodes(\"{appears}\").length > 0")
        page.wait_for_timeout(600)  # анимация перехода
        assert page.evaluate(CARD_OVERLAPS) == [], sk
    assert page.locator("#crumbs .crumb").count() == 4  # нейросеть › тема › подтема › чат
    # промпт: запрос и ответ; кружок файлов: файлы промпта
    _cy(page, "cy.nodes(\"[sk='prompt']\")[0].emit('tap')")
    page.wait_for_selector("#panel .msg.user")
    _cy(page, "cy.nodes(\"[sk='badge'][idx = 0]\")[0].emit('tap')")
    page.wait_for_selector("#panel h3:has-text('Ваши файлы')")
    # «крошки»: назад к нейросети
    page.locator("#crumbs .crumb").first.click()
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[sk='sub']\").length === 0")
    assert page.errors == []


def test_timeline_lines_never_cross_cards(page, base_url):
    _register(page, base_url, "sys8")
    row = page.locator(".source[data-provider=chatgpt]")
    row.locator("input[type=file]").set_input_files(str(SAMPLES / "chatgpt_export.zip"))
    row.locator("form.upload button").click()
    page.goto(base_url + "/graph/chatgpt")
    page.wait_for_selector("#cy canvas", state="attached")
    page.click("button[data-layout=time]")
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[sk='chat']\").length > 0")
    page.wait_for_timeout(600)
    assert page.evaluate(CARD_OVERLAPS) == []
    assert page.evaluate(EDGES_THROUGH_CARDS) == []
    # развернуть первый чат: под ним ветки промптов
    _cy(page, "cy.nodes(\"[sk='chat']\")[0].emit('tap')")
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[sk='prompt']\").length > 0")
    page.wait_for_timeout(700)
    assert page.evaluate(CARD_OVERLAPS) == []
    assert page.evaluate(EDGES_THROUGH_CARDS) == []
    assert page.errors == []


PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def test_claude_file_via_mcp_api_shows_in_graph(page, base_url):
    _register(page, base_url, "sys9")
    page.click("text=Подключить Claude")
    page.click("form[action$='/connect/tokens'] button")
    token = page.input_value("#token")
    assert token.startswith("nm_")
    resp = page.request.post(
        base_url + "/api/mcp/files",
        headers={"Authorization": f"Bearer {token}"},
        data={
            "filename": "chart.png",
            "content": PNG_B64,
            "encoding": "base64",
            "chat_title": "Диаграмма расходов",
            "user_request": "Нарисуй диаграмму расходов",
        },
    )
    assert resp.status == 201
    page.goto(base_url + "/graph/claude")
    page.wait_for_selector("#cy canvas", state="attached")
    page.click("button[data-layout=time]")
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[sk='chat']\").length === 1")
    _cy(page, "cy.nodes(\"[sk='chat']\")[0].emit('tap')")
    page.click("#panel a:has-text('chart.png')")
    page.wait_for_selector("#panel img.preview")
    _wait(page, "document.querySelector('#panel img.preview').naturalWidth === 1")  # CSP пустил
    href = page.get_attribute("#panel a.btn:has-text('Скачать')", "href")
    assert page.request.get(base_url + href).body() == base64.b64decode(PNG_B64)
    assert page.errors == []
