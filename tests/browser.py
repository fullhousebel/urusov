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
from server.documents import publish
from tests.legal_fixture import bundle
from tests.mobile import mobile


def run(origin, first):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM", "/usr/bin/chromium"),
            args=["--no-sandbox"],
        )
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
            click(page, "Войти")
            page.locator("[name=terms]").wait_for()
            assert page.locator("input:checked").count() == 0
            assert page.locator("input[type=checkbox]").count() == 3
            for kind in ("terms", "privacy", "personal"):
                page.check(f"[name={kind}]")
            for kind in ("cookies", "portrait", "publication"):
                page.select_option(f"[name={kind}]", "declined")
            click(page, "Подтвердить и продолжить")
            page.locator("[name=surname]").wait_for()
            permanent = secrets.token_urlsafe(18)
            fill(
                page,
                name="Участник",
                surname="Проверка",
                password=permanent,
                phone="+70000000000",
            )
            if login != "chief":
                fill(page, Ozon="Проверка OZ", Wildberries="Проверка WB")
            click(page, "Сохранить и войти")
            page.get_by_role("heading", name="Главная").wait_for()

            return permanent

        a = session(1280)
        permanent = login(a, "chief", first)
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
        a.close()
        b.close()
        mobile(pw, browser, origin, permanent)
        browser.close()
        print("Chromium OK")


def main():
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        with patch.dict(os.environ, URUSOV_DB=tmp + "/db", URUSOV_ORIGIN=origin):
            init()
            first = secrets.token_urlsafe(22)
            with transaction() as db:
                bootstrap(db, "chief", first)
                publish(db, bundle())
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
