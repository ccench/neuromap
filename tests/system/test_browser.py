"""Системные тесты в браузере (Playwright). Запуск: uv run pytest -m system.

Приложение поднимается в потоке на SQLite: Docker и PostgreSQL не нужны.
"""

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
    count = page.evaluate("document.getElementById('cy')._cyreg.cy.nodes(\"[kind='chat']\").length")
    assert count == 30
    # клик по чату открывает карточку
    page.evaluate("document.getElementById('cy')._cyreg.cy.nodes(\"[kind='chat']\")[0].emit('tap')")
    page.wait_for_selector("#panel dl")
    assert page.locator("#panel .kind").inner_text().lower() == "чат"
    assert page.locator("#panel .msg").count() >= 1
    assert page.errors == []


def test_layouts_search_and_filters(page, base_url):
    _register(page, base_url, "sys3")
    row = page.locator(".source[data-provider=deepseek]")
    row.locator("input[type=file]").set_input_files(str(SAMPLES / "deepseek_export.json"))
    row.locator("form.upload button").click()
    page.goto(base_url + "/graph/deepseek")
    page.wait_for_selector("#cy canvas", state="attached")
    page.click("button[data-layout=time]")
    _wait(page, "document.getElementById('cy')._cyreg.cy.nodes(\"[kind='month']\").length > 0")
    page.fill("#q", "docker")
    hits = page.evaluate("document.getElementById('cy')._cyreg.cy.nodes('.hit').length")
    assert hits >= 1
    page.uncheck("#files")
    hidden = page.evaluate(
        "document.getElementById('cy')._cyreg.cy"
        ".nodes(\"[kind='file']\").every(n => n.hasClass('hidden'))"
    )
    assert hidden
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
