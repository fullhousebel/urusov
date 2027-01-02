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
from tests.navigation import choose_market
from tests.sync_fixture import mock_browser_sync


def public_entry(browser, origin):
    """Cover compact phones, wide phones, tablet and desktop without signing in."""
    for width, height in (
        (320, 568),
        (375, 667),
        (393, 852),
        (430, 932),
        (768, 1024),
        (1280, 800),
    ):
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(origin)
        page.locator(".entry-public").wait_for()
        assert page.evaluate(
            "document.documentElement.scrollWidth <= innerWidth"
        ), width
        assert (
            page.get_by_role("button", name="У меня есть кабинет", exact=True).count()
            == 1
        )
        assert (
            page.get_by_role("button", name="Активировать кабинет", exact=True).count()
            == 1
        )
        assert not page.locator("[name=login]").count()
        page.get_by_role("button", name="Активировать кабинет", exact=True).click()
        page.get_by_role("textbox", name="Временный логин").wait_for()
        assert page.get_by_role("button", name="Продолжить", exact=True).count() == 1
        page.get_by_role("button", name="Назад", exact=True).click()
        page.get_by_role("button", name="У меня есть кабинет", exact=True).click()
        assert page.get_by_role("button", name="Войти", exact=True).count() == 1
        assert page.locator(".entry-photo img").evaluate(
            "i=>i.decode().then(()=>i.naturalWidth>0)"
        )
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


def ui_assert(condition, name):
    if not condition:
        print(f"FAIL: test_{name} (tests.browser.Checks.test_{name})", flush=True)
        raise AssertionError(name)


def run(origin, first):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM", "/usr/bin/chromium"),
            args=["--no-sandbox"],
        )
        public_entry(browser, origin)
        errors = []

        reverse = os.getenv("URUSOV_MOBILE_LEAD") == "1"

        def session(width):
            device = "iPhone 13" if reverse else "Pixel 5"
            options = dict(pw.devices[device]) if width < 600 else {}
            options.pop("default_browser_type", None)
            options["viewport"] = dict(width=width, height=820)
            page = browser.new_page(**options)
            page.set_default_timeout(20000)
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

        def new_login(page, login, pwd, personal):
            click(page, "Активировать кабинет")
            fill(page, login=login, password=pwd)
            page.locator(".secret-field button").click()
            assert page.locator("[name=password]").get_attribute("type") == "text"
            page.locator(".secret-field button").click()
            click(page, "Продолжить")
            page.locator("dialog[open] [name=terms]").wait_for()
            assert not page.locator("[name=surname],#install-banner").count()
            assert page.locator("dialog").evaluate("d=>d.scrollWidth<=d.clientWidth")
            page.keyboard.press("Escape")
            assert page.locator("dialog[open]").count() == 1
            assert page.locator("input:checked").count() == 0
            assert page.locator("input[type=checkbox]").count() == 3
            ui_assert(
                page.locator("[name=terms]").evaluate(
                    "el=>getComputedStyle(el).appearance"
                )
                == "none",
                "agreement_checkbox_style",
            )
            click(page, "Подтвердить и продолжить")
            assert not page.locator("[name=surname]").count()
            assert page.locator("dialog .decision").count() == 3
            assert not page.locator(
                "dialog select, dialog [name=portrait], dialog [name=cookies]"
            ).count()
            assert "publication" not in page.locator("dialog").inner_text()
            notice = page.locator("dialog summary").filter(has_text="cookies")
            notice.click()
            assert "cookies" in page.locator("dialog .edition:visible").inner_text()
            notice.click()
            for item in page.locator("dialog .decision").all():
                item.locator("summary").click()
                assert (
                    item.get_attribute("data-kind")
                    in item.locator(".edition").inner_text()
                )
                item.locator("summary").click()
            for kind in ("terms", "privacy", "personal"):
                page.check(f"[name={kind}]")
            click(page, "Подтвердить и продолжить")
            page.locator("[name=surname]").wait_for()
            if personal == "Магазин1":
                assert page.input_value("[name=phone]") == "+70000000000"
                assert page.input_value("[name=surname]") == "Проверка"
            assert page.locator("[name=Ozon]").count() == 0
            assert page.locator(".secret-field button").count() == 2
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert (
                page.locator("[name=password]").get_attribute("pattern")
                == "[!-~]{6,128}"
            )
            permanent = secrets.token_urlsafe(18)
            fill(
                page,
                login=personal,
                name="Участник",
                surname="Проверка",
                password=permanent,
                repeat=permanent,
                phone="+70000000000",
            )
            click(page, "Активировать кабинет")
            page.get_by_role("heading", name="Выбор площадки").wait_for()
            assert not page.locator("#install-banner").count()
            return permanent

        def check_marketplace_picker(page):
            assert page.locator(".market-tiles .market-tile").count() == 2
            assert page.locator(".market-tiles .market-mark").count() == 2
            assert page.locator(".market-context").count() == 0
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for market in ("Wildberries", "Ozon"):
                choose_market(page, market)
                page.locator("#install-banner").wait_for()
                assert page.locator("nav").evaluate(
                    "n=>getComputedStyle(n).position==='fixed'"
                )
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                if market == "Wildberries":
                    page.locator(".market-context").click()
                    page.get_by_role("heading", name="Выбор площадки").wait_for()
            print("Marketplace picker and fixed navigation OK", flush=True)

        a = session(375 if reverse else 1280)
        permanent = new_login(a, "issued-chief", first, "chief01")
        check_marketplace_picker(a)
        a.locator('[data-act="go:users"]').first.click()
        a.get_by_role("heading", name="Селлеры").wait_for()
        click(a, "Создать пользователя")
        ui_assert(
            a.locator("[name=role] option[value=owner]").count() == 0,
            "no_duplicate_owner_role",
        )
        ui_assert(a.locator("[name=role]").input_value() == "seller", "seller_default")
        ui_assert(
            a.locator("[name=useOzon]").evaluate("el=>getComputedStyle(el).appearance")
            == "none",
            "market_checkbox_style",
        )
        a.select_option("[name=role]", "seller")
        for m in ["Ozon", "Wildberries"]:
            a.check(f"[name=use{m}]")
        fill(
            a,
            surname="Проверка",
            name="Участник",
            phone="+70000000000",
            storeOzon="Озон склада",
            storeWildberries="Магазин WB",
            idOzon="123456",
        )
        a.locator("dialog").get_by_role("button", name="Создать пользователя").click()
        temporary = a.locator("#issued-password").inner_text()
        login = a.locator("#issued-login").inner_text()
        a.evaluate(
            "Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{window.saved=t}}})"
        )
        click(a, "Скопировать логин")
        assert a.evaluate("expected=>saved===expected", login)
        click(a, "Скопировать одноразовый пароль")
        assert a.evaluate("expected=>saved===expected", temporary)
        click(a, "Скопировать оба")
        assert a.evaluate(
            "([l,p])=>saved.includes(l)&&saved.includes(p)", [login, temporary]
        )
        a.evaluate("delete window.saved")
        click(a, "Готово")
        a.locator("#issued-password").wait_for(state="detached")
        b = session(1280 if reverse else 375)
        seller_pass = new_login(b, login, temporary, "Магазин1")
        check_marketplace_picker(b)
        click(b, "Профиль")
        b.get_by_text("Магазин1", exact=True).wait_for()
        b.locator("main").get_by_text("ФИО", exact=True).wait_for()
        assert "Проверка Участник" in b.locator("main").inner_text()
        assert not b.locator("main summary").filter(has_text="Обращения").count()
        click(b, "Сменить логин")
        fill(b, currentPassword=seller_pass, login="Пользователь2")
        click(b, "Сохранить")
        b.get_by_text("Пользователь2", exact=True).wait_for()
        click(b, "Сменить пароль")
        assert b.locator("dialog .secret-field button").count() == 3
        new_pass = secrets.token_urlsafe(16)
        fill(b, currentPassword=seller_pass, password=new_pass, repeat=new_pass)
        click(b, "Сохранить")
        b.locator("dialog").wait_for(state="hidden")
        click(b, "Выйти из аккаунта")
        click(b, "Выйти")
        click(b, "У меня есть кабинет")
        fill(b, login="ПОЛЬЗОВАТЕЛЬ2", password=new_pass)
        click(b, "Войти")
        choose_market(b)
        a.reload()
        choose_market(a)
        a.locator('[data-act="go:users"]').first.click()
        try:
            a.locator(".seller-row .circle").first.click()
            ui_assert(
                a.locator("[name=level]").input_value() == "seller",
                "seller_has_no_plus_by_default",
            )
            a.select_option("[name=level]", "Plus")
            click(a, "Сохранить настройки")
            a.locator("dialog").wait_for(state="hidden")
            a.locator("button.item").filter(has_text="Селлер Plus").first.wait_for()
            b.reload()
            choose_market(b)
            click(b, "Профиль")
            b.get_by_role("heading", name="Профиль", exact=True).wait_for()
            b.locator("main").get_by_text("Селлер Plus", exact=True).wait_for()
            b.locator("main").get_by_text(
                "передача своего товара другим селлерам", exact=False
            ).wait_for()
            a.locator(".seller-row").filter(has_text="Селлер Plus").locator(
                ".circle"
            ).click()
            a.select_option("[name=level]", "seller")
            click(a, "Сохранить настройки")
            a.locator("dialog").wait_for(state="hidden")
            ui_assert(
                not a.locator("button.item").filter(has_text="Селлер Plus").count(),
                "seller_plus_revocation",
            )
            a.locator(".seller-row .circle").first.click()
        except Exception:
            print(
                "FAIL: test_plus_account_flow (tests.browser.Checks.test_plus_account_flow)",
                flush=True,
            )
            raise
        a.locator("dialog summary").filter(has_text="сбросить пароль").click()
        click(a, "Выдать одноразовый пароль")
        reset = a.locator("#issued-password").inner_text()
        assert a.locator("#issued-login").inner_text() == "Пользователь2"
        click(a, "Готово")
        b.reload()
        click(b, "Активировать кабинет")
        fill(b, login="Пользователь2", password=reset)
        click(b, "Продолжить")
        b.locator("[name=repeat]").wait_for()
        assert not b.locator("[name=surname]").count()
        recovered = secrets.token_urlsafe(16)
        fill(b, password=recovered, repeat=recovered)
        click(b, "Сохранить пароль")
        choose_market(b)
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
        choose_market(b)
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
        assert not b.get_by_text("Ручная сверка").count()
        click(b, "Закрыть")
        click(b, "Главная")
        assert b.locator(".main-photo strong").inner_text() == "Нет данных"
        mock_browser_sync(empty=True)
        b.evaluate("checkMarket()")
        assert b.locator(".main-photo strong").inner_text() == "0 пар"
        assert "Данные на" in b.locator(".main-photo").inner_text()
        assert not b.get_by_text("Итоги склада").count()
        b.locator(".main-photo").click()
        b.locator("dialog[open]").get_by_text("Сегодня", exact=True).wait_for()
        assert not b.locator('[data-act="go:orders"]').count()
        click(b, "Закрыть")
        a.reload()
        choose_market(a)
        a.locator(".finance-card").click()
        a.locator("summary").filter(has_text="Тарифы").click()
        fill(a, price=30)
        click(a, "Сохранить ставку")
        a.get_by_text("Сборка за шт ·", exact=False).first.wait_for(state="attached")
        click(a, "Главная")
        assert a.locator(".main-photo strong").inner_text() == "0 пар"
        assert not a.locator(".order-card").count()
        mock_browser_sync()
        a.reload()
        choose_market(a)
        assert a.locator(".main-photo strong").inner_text() == "6 пар"
        b.reload()
        choose_market(b)
        assert b.locator(".main-photo strong").inner_text() == "6 пар"
        b.locator(".main-photo").click()
        b.locator("dialog[open]").get_by_text("Сегодня", exact=True).wait_for()
        assert not b.locator('[data-act="go:orders"]').count()
        assert b.get_by_text("100-20-1", exact=False).count() == 0
        assert b.locator("dialog b").all_text_contents()[:3] == ["6 пар"] * 3
        b.locator("dialog summary").click()
        b.locator("dialog details").get_by_text("6 пар").wait_for()
        click(b, "Закрыть")
        b.locator(".finance-card").filter(has_text="180").wait_for()
        assert b.evaluate(
            "!data.jobs && selectedFbs().today === 6 && !data.shipments[0].invoice"
        )
        job = b.evaluate("async () => (await api('state')).jobs[0].id")
        b.locator(".finance-card").click()
        b.get_by_role("heading", name="Услуги склада").wait_for()
        assert b.evaluate(
            """job => {
            const row = data.shipments[0];
            const bill = data.statements.find(r => r.shipments.includes(row.id));
            return !data.jobs && row.posted && row.priced && row.id !== job &&
                row.qty === 6 && bill.billed === 18000 &&
                billText(bill).split('100-20-1').length === 2;
        }""",
            job,
        )
        fill(b, amount=180)
        click(b, "Средства доступны к получению")
        b.get_by_text("Ожидает подтверждения", exact=False).wait_for()
        a.reload()
        choose_market(a)
        a.locator(".finance-card").click()
        fill(a, received=160)
        click(a, "Подтвердить получение")
        a.get_by_text("Нет ожидающих платежей").wait_for()
        b.reload()
        choose_market(b)
        b.locator(".finance-card").filter(has_text="20").wait_for()
        click(b, "ФБО")
        click(b, "Новая заявка")
        b.locator("dialog input[name=destination]").wait_for()
        assert not b.locator("dialog input[name=ref]").count()
        fill(b, destination="Пункт")
        b.locator("dialog input[type=number]").first.fill("8")
        click(b, "Подать заявку")
        b.get_by_text("ФБО-", exact=False).first.wait_for()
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


def main(scenario=run):
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        with patch.dict(os.environ, URUSOV_DB=tmp + "/db", URUSOV_ORIGIN=origin):
            init()
            first = secrets.token_urlsafe(22)
            with transaction() as db:
                bootstrap(db, "issued-chief", first)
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
                scenario(origin, first)
            finally:
                server.terminate()
                server.wait()


if __name__ == "__main__":
    main()
