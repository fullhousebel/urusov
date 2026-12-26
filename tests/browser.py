"""Private, disposable browser smoke test on loopback. Never uses the deployment."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from server.accounts import bootstrap
from server.core import init, transaction


def public_entry(browser, origin):
    """Cover compact phones, wide phones, tablet and desktop without signing in."""
    for width, height in ((320, 568), (375, 667), (393, 852), (430, 932), (768, 1024), (1280, 800)):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(origin)
        page.locator(".entry-public").wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        assert page.get_by_role("button", name="Войти", exact=True).count() == 1
        assert page.locator(".entry-photo img").evaluate("i=>i.decode().then(()=>i.naturalWidth>0)")
        assert page.locator("[name=login]").is_visible()
        page.get_by_role("button", name="Посмотреть демо").click()
        assert page.locator("dialog[open] .entry-demo").count() == 5
        page.locator("dialog .entry-demo summary").first.click()
        assert page.locator("dialog .entry-demo output").first.is_visible()
        assert page.locator("dialog").evaluate("d=>d.scrollWidth<=d.clientWidth")
        page.get_by_role("button", name="Закрыть", exact=True).click()
        assert not page.locator("dialog[open]").count()
        assert not errors, errors
        page.close()
        print(f"Public entry {width}x{height} OK", flush=True)


def run(origin, first):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM", "/usr/bin/chromium"),
            args=["--no-sandbox"],
        )
        public_entry(browser, origin)
        errors = []

        def session(width):
            page = browser.new_page(viewport=dict(width=width, height=820))
            page.set_default_timeout(12000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "response",
                lambda r: (
                    errors.append(str(r.status) + " " + r.url)
                    if r.status >= 400 and r.status != 401
                    else None
                ),
            )
            page.goto(origin)
            return page

        def click(page, label):
            page.get_by_role("button", name=label, exact=True).click()

        def fill(page, **values):
            for k, v in values.items():
                page.locator(f'[name="{k}"]:visible').fill(str(v))

        def login(page, login, pwd):
            fill(page, login=login, password=pwd)
            page.locator(".secret-field button").click()
            assert page.locator("[name=password]").get_attribute("type") == "text"
            page.locator(".secret-field button").click()
            assert page.locator("[name=password]").get_attribute("type") == "password"
            click(page, "Войти")
            page.locator("[name=surname]").wait_for()
            fill(
                page,
                name="Участник",
                surname="Проверка",
                password=secrets.token_urlsafe(18),
                phone="+70000000000",
            )
            if login != "chief":
                fill(page, Ozon="Проверка OZ", Wildberries="Проверка WB")
            click(page, "Сохранить и войти")
            page.get_by_role("heading", name="Главная").wait_for()

        def check_marketplace_picker(page):
            page.locator(".market-context").click()
            page.get_by_role("heading", name="Выбор площадки").wait_for()
            assert page.locator(".market-tiles .market-tile").count() == 2
            assert page.locator(".market-tiles .market-mark").count() == 2
            assert page.locator(".market-context").count() == 0
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for market, theme in (("Wildberries", "wb"), ("Ozon", "ozon")):
                page.locator(".market-tile").filter(has=page.get_by_alt_text(market, exact=True)).click()
                page.get_by_role("heading", name="Главная").wait_for()
                assert page.locator("html").get_attribute("data-mp") == theme
                assert page.locator(".market-context img").get_attribute("alt") == market
                assert page.locator("nav").evaluate("n=>getComputedStyle(n).position==='fixed'")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if theme == "wb":
                    page.locator(".market-context").click()
                    page.get_by_role("heading", name="Выбор площадки").wait_for()
            print("Marketplace picker and fixed navigation OK", flush=True)

        a = session(1280)
        login(a, "chief", first)
        check_marketplace_picker(a)
        a.locator('[data-act="go:users"]').first.click()
        click(a, "Пригласить")
        fill(a, login="user")
        a.select_option("[name=role]", "seller")
        for m in ["Ozon", "Wildberries"]:
            a.check(f"[name=use{m}]")
        click(a, "Создать кабинет")
        temporary = a.locator("code").inner_text()
        click(a, "Готово")
        b = session(375)
        login(b, "user", temporary)
        check_marketplace_picker(b)
        click(b, "Приём")
        click(b, "Новая поставка")
        fill(b, model="Модель", sku="арт", pieces=60, boxes=5)
        click(b, "Заявить поставку")
        b.get_by_text("В пути", exact=False).first.wait_for()
        click(a, "Приём")
        a.locator("main .item").first.click()
        a.locator("summary").first.click()
        fill(a, n0=58, note="недостача")
        click(a, "Подтвердить приёмку")
        a.locator("dialog").wait_for(state="hidden")
        b.reload()
        b.get_by_text("58 шт", exact=False).wait_for()
        for page in [a, b]:
            for text in ["Остатки", "ФБО", "Чаты", "Приём", "Главная"]:
                click(page, text)
                page.locator("nav [aria-current]").filter(has_text=text).wait_for()
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                ), text
            page.locator(".finance-card").click()
            page.get_by_role("heading", name="Услуги склада").wait_for()
        click(b, "Остатки")
        b.locator("main button").filter(has_text="Модель").first.click()
        b.locator("summary").filter(has_text="В продаже ФБС").click()
        b.locator("input[name=qty]:visible").fill("40")
        b.locator("input[type=checkbox]:visible").check()
        click(b, "Сохранить")
        b.get_by_text("свободно 18 шт", exact=False).wait_for()
        click(b, "Главная")
        b.locator(".main-photo").click()
        click(b, "Добавить заказ")
        fill(b, ref="заказ")
        b.locator("dialog input[type=number]").fill("6")
        click(b, "Записать заказ")
        b.get_by_text("заказ · К сборке").wait_for()
        a.reload()
        a.locator(".finance-card").click()
        a.locator("summary").filter(has_text="Тарифы").click()
        fill(a, price=30)
        click(a, "Сохранить ставку")
        a.get_by_text("Сборка за шт ·", exact=False).first.wait_for(state="attached")
        click(a, "Главная")
        a.locator(".main-photo").click()
        for text in ["К сборке приступили", "В доставку", "Подтвердить сдачу ФБС"]:
            click(a, text)
        a.locator("main small:visible").filter(
            has_text="Пока нет записей"
        ).first.wait_for()
        b.reload()
        b.locator(".finance-card").filter(has_text="180").wait_for()
        b.locator(".finance-card").click()
        fill(b, amount=180)
        click(b, "Средства доступны к получению")
        b.get_by_text("Ожидает подтверждения", exact=False).wait_for()
        a.reload()
        a.locator(".finance-card").click()
        fill(a, received=160)
        click(a, "Подтвердить получение")
        a.get_by_text("Нет ожидающих платежей").wait_for()
        b.reload()
        b.locator(".finance-card").filter(has_text="20").wait_for()
        click(b, "ФБО")
        click(b, "Новая заявка")
        fill(b, ref="ФБО один", destination="Пункт")
        b.locator("dialog input[type=number]").first.fill("8")
        click(b, "Подать заявку")
        click(b, "Запросить отмену")
        b.get_by_text("Запрошена отмена").wait_for()
        click(a, "ФБО")
        click(a, "Подтвердить отмену")
        a.locator("main small:visible").filter(
            has_text="Пока нет записей"
        ).first.wait_for()
        assert not errors, errors
        browser.close()
        print("Chromium OK")


def main():
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        with patch.dict(
            os.environ, URUSOV_DB=tmp + "/db", URUSOV_ORIGIN=origin, URUSOV_CONSENT=""
        ):
            init()
            first = secrets.token_urlsafe(22)
            with transaction() as db:
                bootstrap(db, "chief", first)
            sock.close()
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "server.web:app",
                    "--port",
                    str(port),
                    "--no-access-log",
                ]
            )
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                            break
                    except OSError:
                        time.sleep(0.1)
                run(origin, first)
            finally:
                server.terminate()
                server.wait()


if __name__ == "__main__":
    main()
