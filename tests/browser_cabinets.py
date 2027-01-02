"""One real supervisor session, five isolated shop sessions and a second device."""

import os
import secrets
from pathlib import Path

from playwright.sync_api import sync_playwright


def click(page, label):
    page.get_by_role("button", name=label, exact=True).click()


def fill(page, **values):
    for field, value in values.items():
        page.locator(f'[name="{field}"]:visible').fill(str(value))


def shot(page, folder, name):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
    assert not page.locator("#issued-password, input[type=password]:valid").count()
    if folder:
        page.evaluate("document.fonts.ready")
        page.screenshot(path=str(Path(folder) / (name + ".png")), animations="disabled")


def activate(page, login, password, personal, identity, folder=None):
    click(page, "Активировать кабинет")
    fill(page, login=login, password=password)
    click(page, "Продолжить")
    for kind in ("terms", "privacy", "personal"):
        page.check(f"[name={kind}]")
    click(page, "Подтвердить и продолжить")
    page.locator("[name=surname]").wait_for()
    if personal == "chief01":
        fill(page, **identity)
    else:
        for key, value in identity.items():
            assert page.input_value(f"[name={key}]") == value
        if folder:
            shot(page, folder, "activation")
    permanent = secrets.token_urlsafe(18)
    fill(page, login=personal, password=permanent, repeat=permanent)
    click(page, "Активировать кабинет")
    page.locator(".market-tiles").wait_for()
    return permanent


def choose(page, market):
    page.locator(".market-tile").filter(
        has=page.get_by_alt_text(market, exact=True)
    ).click()
    page.get_by_role("heading", name="Главная", exact=True).wait_for()
    banner = page.get_by_role("button", name="Больше не показывать")
    if banner.count():
        banner.click()


def walkthrough(origin, first, folder=None):
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM", "/usr/bin/chromium")
        )

        def device(width=393, height=852):
            p = browser.new_page(viewport=dict(width=width, height=height))
            p.set_default_timeout(10000)
            p.on("pageerror", lambda exc: errors.append(type(exc).__name__))
            p.goto(origin)
            p.get_by_role("button", name="Активировать кабинет").wait_for()
            return p

        a = device()
        shot(a, folder, "entry")
        activate(
            a,
            "issued-chief",
            first,
            "chief01",
            dict(name="Артём", surname="Демидов", phone="+70000000000"),
        )
        shot(a, folder, "hub")
        choose(a, "Ozon")
        shot(a, folder, "home")
        a.locator('[data-act="go:users"]').first.click()
        oz, wb = "Ozon", "Wildberries"
        accounts = []
        for i, (surname, name, store, markets) in enumerate(
            (
                ("Белова", "Анна", "Линия", [oz, wb]),
                ("Петров", "Денис", "Город", [oz]),
                ("Котова", "Алиса", "Апрель", [wb]),
                ("Ким", "Олег", "Маяк", [oz, wb]),
                ("Громов", "Иван", "Вершина", [oz]),
            )
        ):
            identity = dict(
                name=name,
                surname=surname,
                phone=f"+7000000000{i+1}",
                patronymic="Ивановна" if not i else "",
            )
            click(a, "Создать пользователя")
            fill(a, **identity)
            for m in markets:
                a.check(f"[name=use{m}]")
                fill(a, **{"store" + m: store})
            if not i:
                a.evaluate("document.querySelector('.sheet-body').scrollTop=0")
                shot(a, folder, "create")
            click(a.locator("dialog"), "Создать пользователя")
            login = a.locator("#issued-login").inner_text()
            temporary = a.locator("#issued-password").inner_text()
            click(a, "Готово")
            a.locator(".seller-open").filter(has_text=surname).wait_for()
            key = a.evaluate(
                "s=>data.people.find(p=>p.profile.surname===s).id", surname
            )
            accounts.append((login, temporary, identity, markets, key))
        assert a.locator(".seller-open").count() == 5
        a.evaluate("scrollTo(0,0)")
        shot(a, folder, "directory")
        a.set_viewport_size(dict(width=1280, height=900))
        shot(a, folder, "desktop")
        a.set_viewport_size(dict(width=768, height=1024))
        fill(a, findSeller="Линия")
        assert a.locator(".seller-open:visible").count() == 1
        a.locator(".seller-open:visible").click()
        a.locator(".context-back").wait_for()
        shot(a, folder, "delegated")
        assert a.evaluate("data.cabinet.temporary && data.me.role==='lead'")
        click(a, "Профиль")
        a.select_option("[name=level]", "Plus")
        fill(a, title="Амбассадор", bindOzon="123456")
        click(a, "Сохранить настройки")
        a.locator("main").get_by_text("Амбассадор", exact=True).wait_for()
        assert a.evaluate("data.cabinet.profile.level==='Plus'")
        assert a.evaluate("data.cabinet.storeIds.Ozon==='123456'")
        a.evaluate("scrollTo(0,0)")
        shot(a, folder, "settings")
        click(a, "Главная")
        a.locator(".finance-card").click()
        fill(a, amount="1500")
        click(a, "Записать уведомление об оплате")
        fill(a, received="1500")
        click(a, "Подтвердить получение")
        a.locator("[name=received]").wait_for(state="detached")
        assert a.evaluate("data.payments.length===1 && data.payments[0].by===me().id")
        click(a, "Приём")
        click(a, "Новая поставка")
        fill(a, model="Кеды Сити", sku="CT-01", pieces=60, boxes=5)
        click(a, "Заявить поставку")
        a.locator("main .item").filter(has_text="В пути").first.click()
        a.locator("dialog summary").first.click()
        shot(a, folder, "intake")
        fill(a, n0=60)
        click(a, "Подтвердить приёмку")
        a.locator("dialog").wait_for(state="hidden")
        click(a, "Остатки")
        # The receipt list also contains this model until navigation completes.
        a.get_by_role("heading", name="Остатки", exact=True).wait_for()
        a.locator("main .item").filter(has_text="Кеды Сити").first.wait_for()
        assert a.evaluate("data.positions[0].physical===60")
        assert a.evaluate("data.positions[0].owner===scope")
        shot(a, folder, "stock")
        a.locator("main .item").filter(has_text="Кеды Сити").click()
        a.locator("dialog summary").filter(has_text="Передать товар").click()
        recipient = a.locator("dialog [name=recipient]")
        assert recipient.input_value() == ""
        assert recipient.evaluate("el=>el.validity.valueMissing")
        click(a, "Закрыть")
        click(a, "ФБО")
        click(a, "Новая заявка")
        fill(a, destination="Склад приёмки", **{a.evaluate("data.positions[0].id"): 5})
        click(a, "Подать заявку")
        a.locator("dialog").wait_for(state="hidden")
        assert a.evaluate("data.jobs[0].shop===scope")
        shot(a, folder, "fbo")
        click(a, "К себе")
        a.locator(".context-back").wait_for(state="detached")
        assert a.evaluate("!scope && data.me.role==='lead' && page==='home'")
        click(a, "Приём")
        click(a, "Новая поставка")
        assert a.locator("dialog [name=owner]").evaluate("el=>el.validity.valueMissing")
        click(a, "Закрыть")
        click(a, "Профиль")
        a.locator("main .item").filter(has_text="Переключить кабинет").click()
        a.locator("dialog .seller-open").filter(has_text="Котова").click()
        a.locator(".market-tile").wait_for()
        assert a.locator(".market-tile").count() == 1
        choose(a, wb)
        assert a.evaluate("data.free===0")
        click(a, "К себе")
        a.locator(".context-back").wait_for(state="detached")
        assert a.evaluate("!scope && data.me.role==='lead'")
        print("Five pending cabinets, management, receipt and FBO OK", flush=True)
        sellers = []
        for i, (login, temp, identity, markets, key) in enumerate(accounts):
            p = device()
            secret = activate(
                p, login, temp, f"Store0{i}", identity, folder if i == 0 else None
            )
            assert (
                p.locator(".market-tile img").evaluate_all("els=>els.map(e=>e.alt)")
                == markets
            )
            assert p.evaluate("data.me.id") == key
            choose(p, markets[0])
            assert p.evaluate("data.free") == (0 if i else 55)
            assert not p.locator(".context-store,.context-back").count()
            if not i:
                assert p.evaluate("data.me.profile.title==='Амбассадор'")
                shot(p, folder, "seller")
                p.locator(".main-photo").click()
                p.locator("dialog[open]").wait_for()
                assert not p.locator('[data-act="go:orders"]').count()
                click(p, "Закрыть")
                second = device(1280, 800)
                click(second, "У меня есть кабинет")
                fill(second, login="store00", password=secret)
                click(second, "Войти")
                choose(second, wb)
                assert second.evaluate("data.free===55 && data.me.login==='Store00'")
                assert (
                    second.evaluate(
                        """id=>fetch('/api/state',{headers:{
                    'X-Urusov':'1','X-Urusov-View':'stock','X-Urusov-Shop':id}}).then(r=>r.status)""",
                        accounts[1][4],
                    )
                    == 403
                )
                second.close()
                click(p, "Профиль")
                p.locator("#install-control").wait_for()
                shot(p, folder, "profile")
            sellers.append(p)
        print("Five activations, assigned stores and second device OK", flush=True)
        one, two, _, other, _ = sellers
        click(one, "Чаты")
        click(one, "Новая беседа")
        fill(one, title="Приёмка обуви")
        one.select_option("dialog select", "closed")
        one.check(f'dialog [name="{accounts[1][4]}"]')
        click(one, "Создать")
        one.locator("main .item").filter(has_text="Приёмка обуви").click()
        fill(one, body="Добрый день! Поставка принята на склад?")
        click(one, "Отправить")
        one.locator(".thread-message").first.wait_for()
        click(two, "Чаты")
        two.locator("main .item").filter(has_text="Приёмка обуви").click()
        two.locator(".thread-message").first.wait_for()
        fill(two, body="Да, все пять коробов на месте.")
        click(two, "Отправить")
        two.locator(".thread-message").nth(1).wait_for()
        for width, height in ((320, 568), (768, 1024), (1280, 800), (393, 852)):
            two.set_viewport_size(dict(width=width, height=height))
            assert two.locator(".thread-foot textarea").evaluate(
                "el=>el.getBoundingClientRect().bottom<=innerHeight"
            )
            assert two.locator(".thread-message").first.evaluate(
                """m=>
                m.querySelector('p').getBoundingClientRect().top>=m.querySelector('b').getBoundingClientRect().bottom &&
                m.querySelector('small').getBoundingClientRect().top>=m.querySelector('p').getBoundingClientRect().bottom"""
            )
        shot(two, folder, "chat")
        fill(two, body="Ещё не отправлено")
        previous = two.locator("textarea").element_handle()
        click(two, "Обновить сообщения")
        previous.wait_for_element_state("hidden")
        two.locator("textarea").wait_for()
        assert two.input_value("textarea") == "Ещё не отправлено"
        click(two, "Назад к беседам")
        two.locator("main .item").filter(has_text="Общий чат").wait_for()
        click(other, "Чаты")
        other.locator("main .item").filter(has_text="Общий чат").wait_for()
        assert not other.evaluate("data.rooms.length || data.messages.length")
        assert not errors, errors
        print("Chat membership and conversation navigation OK", flush=True)
        browser.close()


if __name__ == "__main__":
    from tests.browser import main

    main(walkthrough)
