"""Viewport and navigation checks, only against the temporary DB in tests.browser.main."""

import os
import time

from playwright.sync_api import sync_playwright

from server import accounts, core, documents
from server.acceptance import Fact, import_fbs, retry_fbs
from server.market_coverage import WINDOW, Coverage
from tests.browser import main
from tests.browser_mirror import check_mirror
from tests.legal_fixture import choice
from tests.navigation import choose_market
from tests.sync_fixture import pending_fbs, setup
from tests.test_live import Stock

SIZES = (
    (320, 568),
    (568, 320),
    (375, 667),
    (375, 812),
    (393, 852),
    (430, 932),
    (768, 1024),
    (1280, 800),
)


def activated_session(db, user):
    docs = documents.current(db, user)
    documents.record(
        core.Work(db, user),
        {key: choice(docs[key], status) for key, status in documents.REQUIRED.items()},
    )
    return accounts.session(db, user, int(time.time()))


def sessions():
    """No login or password needed for synthetic, already activated role fixtures."""
    tokens = {}
    with core.transaction() as db:
        db.execute("UPDATE users SET temporary=0,expires=NULL WHERE role='lead'")
        for role in ("seller", "owner", "approve", "dispatch"):
            shops = {"Wildberries": "Магазин" * 10} if role == "seller" else {}
            db.execute(
                "INSERT INTO users(id,login,password,role,profile,shops,flags,temporary) VALUES(?,?,?,?,'{}',?,'[]',0)",
                (core.uid(), role, "unused", role, core.dump(shops)),
            )
        for user, role in db.execute("SELECT id,role FROM users").fetchall():
            tokens[role] = activated_session(db, user)
    return tokens


def sweep(page, label, *, modal=False, last=None):
    """Fixed navigation must not cover the last action. A dialog must scroll on its own."""
    for width, height in SIZES:
        page.set_viewport_size(dict(width=width, height=height))
        failure = page.evaluate(
            """async ([modal, last]) => {
                await document.fonts.ready;
                const root = document.documentElement;
                if (root.scrollWidth > innerWidth + 1) return 'document width';
                const nav = document.querySelector('nav');
                const head = document.querySelector('header');
                if (nav && (getComputedStyle(nav).position !== 'fixed' ||
                    nav.getBoundingClientRect().bottom > innerHeight + 1)) return 'navigation';
                const body = document.querySelector('dialog[open] .sheet-body');
                if (modal) {
                    const close = document.querySelector('dialog button[data-act="close"]');
                    if (!body || body.clientHeight < 50 || body.scrollWidth > body.clientWidth + 1)
                        return 'dialog size';
                    body.scrollTop = body.scrollHeight;
                    const rect = close.getBoundingClientRect();
                    if (rect.top < 0 || rect.right > innerWidth ||
                        !close.contains(document.elementFromPoint(rect.x + 10, rect.y + 10)))
                        return 'close';
                } else {
                    window.scrollTo({top:root.scrollHeight,behavior:'instant'});
                    if (head && head.getBoundingClientRect().top < -1) return 'header';
                }
                if (last) {
                    const action = document.querySelector(last).getBoundingClientRect();
                    const limit = modal ? body.getBoundingClientRect().bottom : nav.getBoundingClientRect().top;
                    if (action.bottom > limit + 1 || action.bottom > innerHeight) return 'last button';
                }
                if (body) body.scrollTop = 0;
                else window.scrollTo({top:0,behavior:'instant'});
            }""",
            [modal, last],
        )
        assert not failure, (label, width, height, failure)
    print(label, len(SIZES), "sizes OK", flush=True)


def audit(origin, _first):
    tokens = sessions()
    fixture = Stock()
    with core.transaction(False) as db:
        fixture.lead = db.execute("SELECT id FROM users WHERE role='lead'").fetchone()[
            0
        ]
    fixture.a = fixture.member(markets=["Ozon"])
    with core.transaction() as db:
        db.execute(
            "UPDATE users SET shops=? WHERE id=?",
            (core.dump({"Ozon": "Магазин"}), fixture.a),
        )
        tokens["ozon_seller"] = activated_session(db, fixture.a)
    first_lot = fixture.receive(4)
    other_lot = fixture.receive(4)
    fixture.allocate(other_lot, 4, bucket="held")
    account = setup(
        dict(shop=fixture.a, market="Ozon", lines=fixture.view()["positions"][0:1])
    )
    assert (
        import_fbs(account, Fact("100-20-1", int(time.time()), (("1", 6),))) == "review"
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM", "/usr/bin/chromium")
        )
        page = browser.new_page()
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def enter(role, heading):
            page.context.add_cookies(
                [dict(name="local_urusov", value=tokens[role], url=origin)]
            )
            page.goto(origin)
            page.get_by_role("heading", name=heading, exact=True).wait_for()
            assert page.locator("html").get_attribute("data-mp") == "hub"

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        enter("lead", "Выбор площадки")
        sweep(page, "Picker", last=".hub-foot .item")
        # A failed refresh must not silently apply the requested shop or its palette.
        page.route(
            "**/api/state",
            lambda route: route.fulfill(
                status=503, json={"error": "Temporary failure"}
            ),
            times=1,
        )
        page.get_by_alt_text("Ozon", exact=True).click()
        page.get_by_text("Temporary failure").wait_for()
        click("Обновить")
        page.locator("dialog").wait_for(state="hidden")
        assert page.locator(".market-tile").count() == 2
        assert (
            page.evaluate(
                "getComputedStyle(document.documentElement).getPropertyValue('--paper').trim()"
            )
            == "#081b10"
        )
        assert not page.get_by_text("Текущая площадка").count()
        click("ФБО")
        page.get_by_text("Выбери площадку для поставок ФБО.").wait_for()
        choose_market(page, "Wildberries", "Поставки ФБО")
        sweep(page, "FBO")
        page.locator(".market-context").click()
        choose_market(page)
        sweep(page, "Ozon")
        assert page.evaluate(
            """() => {
            const keep = data, previous = scope;
            const now = Date.parse('2027-01-02T00:05:00+03:00')/1000;
            const good = {shop:'one',market:'Ozon',mode:'fbs',through:now,since:now-86400,state:'current'};
            const other = {...good,shop:'two',state:'off'};
            try {
                data = {...data,today:'2027-01-02',shipments:[],sources:{rows:[good,other]}};
                const mixed = heroStatus().includes('Данные неполные') && !heroStatus().includes('0 пар');
                scope = 'one';
                const empty = heroStatus().includes('0 пар') && heroStatus().includes('00:05');
                const week = !sourceSummary('fbs','2026-12-28').through;
                good.through = now - 301;
                const midnight = !heroStatus().includes('0 пар');
                good.through = now;
                good.state = 'stale';
                return mixed && empty && week && midnight && !heroStatus().includes('0 пар');
            } finally {data = keep;scope = previous;}
        }"""
        )
        assert (
            page.evaluate(
                """() => {
                const sent = (iso, qty, overrides = {}) => ({
                    mode:'fbs', state:'sent', source:'api', market:'Ozon', shop:'one',
                    sent:Date.parse(iso)/1000, qty, ...overrides
                });
                const now = '2027-01-01T21:00:00Z';
                const jobs = [
                    sent(now, 5, {cancelled:true, returned:1, lines:[{qty:3}, {qty:2}]}),
                    sent('2027-01-01T20:59:59Z', 2),
                    sent('2026-12-27T21:00:00Z', 4),
                    sent('2026-12-27T20:59:59Z', 8),
                    sent(now, 16, {market:'Wildberries'}),
                    sent(now, 32, {shop:'two'}),
                    sent(now, 64, {mode:'fbo'}),
                    sent(now, 128, {state:'cancelled'}),
                    sent(now, 256, {state:'delivery'}),
                    sent(now, 512, {sent:null}),
                    sent(now, 1024, {source:'manual'}),
                ];
                const all = fbsSummary(jobs.filter(selected), '2027-01-02');
                const original = scope;
                scope = 'one';
                const single = fbsSummary(jobs.filter(selected), '2027-01-02');
                scope = original;
                return [all.today, single.today, single.week, single.month, single.days];
            }"""
            )
            == [
                37,
                5,
                11,
                7,
                {"2027-01-02": 5, "2027-01-01": 2, "2026-12-28": 4, "2026-12-27": 8},
            ]
        )
        page.locator(".main-photo").click()
        page.locator("dialog summary").filter(has_text="По дням").click()
        page.locator("dialog summary").filter(has_text="Требуют сверки").click()
        assert "6 пар" in page.locator("dialog").inner_text()
        assert "Сверить остаток" in page.locator("dialog").inner_text()
        assert "Проверить тариф" in page.locator("dialog").inner_text()
        assert page.evaluate(
            """async () => {
            const report = await readScreen('money',market,scope);
            return report.statements.some(r => r.fbs===6 && !r.billed &&
                billText(r,report).includes('стоимость уточняется'));
        }"""
        )
        sweep(page, "FBS report", modal=True, last='dialog [data-act="go:orders"]')
        click("Заказы ФБС")
        page.get_by_role("heading", name="Заказы ФБС").wait_for()
        assert page.evaluate("!shipments('fbs').includes('Добавить заказ')")
        click("Главная")
        page.locator(".main-photo").wait_for()
        fixture.call(
            "allocate",
            fixture.a,
            position=other_lot,
            market="Ozon",
            bucket="held",
            qty=0,
            previous=4,
            verified=False,
        )
        receipt = pending_fbs(fixture.view())[0]["id"]
        assert retry_fbs(account, receipt) == "review"
        page.locator(".main-photo").click()
        page.locator("dialog summary").filter(has_text="Требуют сверки").click()
        report = page.locator("dialog").inner_text()
        assert (
            "Несколько партий" in report
            and first_lot[-6:] in report
            and other_lot[-6:] in report
        )
        sweep(
            page,
            "Review candidate lots",
            modal=True,
            last='dialog [data-act="go:orders"]',
        )
        assert "Нет ставки на дату сдачи" in report
        assert "Итог неполный" in page.locator(".finance-card").inner_text()
        assert page.evaluate(
            """async () => {
                const report = await readScreen('money',market,scope);
                return report.statements.some(r => r.unpriced && billText(r,report).includes('итог неполный'));
            }"""
        )
        click("Уточнить стоимость")
        page.locator("dialog [name=line0]").fill("30,00")
        click("Проверить расчёт")
        assert page.locator("dialog [name=reason]:invalid").count()
        page.locator("dialog [name=reason]").fill("Согласование №17")
        sweep(page, "Price form", modal=True, last="dialog form button[type=submit]")
        click("Проверить расчёт")
        page.get_by_text("Предварительный расчёт", exact=True).wait_for()
        assert "180 ₽" in page.locator("dialog").inner_text()
        assert "100-20-1" in page.locator("dialog").inner_text()
        assert not fixture.view()["priceDecisions"]
        sweep(page, "Price preview", modal=True, last="dialog form button[type=submit]")
        click("Исправить")
        assert page.locator("dialog [name=line0]").input_value() == "30,00"
        assert page.locator("dialog [name=reason]").input_value() == "Согласование №17"
        click("Проверить расчёт")
        click("Подтвердить начисление")
        page.locator("dialog").wait_for(state="hidden")
        assert page.evaluate(
            "data.statements.some(r => r.closing === 18000 && !r.closingPending)"
        )
        assert page.evaluate(
            "async () => (await readScreen('fbs',market,scope)).fbsReviews[0].issues.join() === 'ambiguous'"
        )
        assert "Итог неполный" not in page.locator(".finance-card").inner_text()
        page.locator(".finance-card").click()
        page.locator("summary").filter(has_text="История уточнений ФБС").click()
        assert page.evaluate(
            "data.statements.some(r => r.billed === 18000 && !r.closingPending)"
        )
        page.get_by_text("Согласование №17", exact=True).first.wait_for()
        sweep(page, "Price history")
        # Save before navigating. The user's click must load the new evidence
        # itself, without a second refresh racing the navigation response.
        now = int(time.time())
        coverage = Coverage(account, "fbs", now - WINDOW, now)
        coverage.problems["100-20-1"] = "changed"
        assert coverage.save()
        click("Главная")
        page.get_by_role("heading", name="Главная", exact=True).wait_for()
        page.locator(".main-photo").click()
        page.locator("dialog summary").filter(has_text="Требуют сверки").click()
        assert "Площадка изменила данные сдачи" in page.locator("dialog").inner_text()
        assert "6 пар" in page.locator("dialog").inner_text()
        sweep(
            page,
            "Late evidence change",
            modal=True,
            last='dialog [data-act="go:orders"]',
        )
        click("Закрыть")
        # Exercise the real card and dialog with long, synthetic display strings.
        page.set_viewport_size(dict(width=320, height=568))
        amount = page.locator(".finance-card strong")
        amount.evaluate("el => el.textContent = '9 999 999 999,00 ₽'")
        assert amount.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        page.locator(".context-store").click()
        page.set_viewport_size(dict(width=568, height=320))
        title = page.locator(".sheet-head h2")
        title.evaluate("el => el.textContent = 'Модель'.repeat(60)")
        assert title.evaluate(
            "el => el.clientHeight <= innerHeight * 0.3 && el.scrollHeight > el.clientHeight"
        )
        assert page.locator(".sheet-body").evaluate("el => el.clientHeight > 50")
        page.locator("dialog").get_by_role(
            "button", name="Все селлеры", exact=True
        ).click()
        page.locator("dialog").wait_for(state="hidden")
        click("Приём")
        click("Новая поставка")
        click("Ещё позиция")
        assert page.locator("dialog [name=model]").count() == 2
        click("Заявить поставку")
        assert page.locator("dialog input:invalid").count()
        sweep(page, "Intake", modal=True, last="dialog form button[type=submit]")
        page.keyboard.press("Escape")
        page.locator("dialog").wait_for(state="hidden")
        click("Профиль")
        page.locator("#install-control").wait_for()
        sweep(page, "Profile")
        page.locator(".elbrus-link").click()
        page.locator(".hub-foot button").click()
        click("Создать пользователя")
        sweep(page, "New user", modal=True, last="dialog form button[type=submit]")
        click("Закрыть")
        page.locator("dialog").wait_for(state="hidden")
        enter("ozon_seller", "Выбор площадки")
        choose_market(page)
        assert page.evaluate(
            "!data.priceDecisions && !data.fbsReviews && !JSON.stringify(data).includes('Согласование №17')"
        )
        hero = page.locator(".main-photo")
        assert "Сегодня отгружено ФБС" in hero.inner_text()
        assert hero.locator("strong").inner_text() == "6 пар"
        assert "Данные неполные" in hero.inner_text()
        assert page.evaluate(
            "!data.jobs && !data.owners && !data.positions && !data.messages"
        )
        page.locator(".finance-card").click()
        page.get_by_role("heading", name="Услуги склада").wait_for()
        assert page.evaluate(
            "data.statements.some(r => r.billed===18000 && billText(r).includes('180 ₽'))"
        )
        assert page.evaluate(
            """() => {
            const row = data.shipments[0];
            const month = data.statements.find(r => r.shipments.includes(row.id));
            return !data.jobs && !data.priceDecisions && !data.fbsReviews &&
                !JSON.stringify(data).includes('Согласование №17') &&
                !('unpostedFbs' in data) && data.shipments.length === 1 &&
                !row.posted && row.priced && row.qty === 6 &&
                month.fbs === row.qty && month.shipments.length === 1 &&
                billText(month).split('100-20-1').length === 2;
        }"""
        )
        click("Главная")
        hero.wait_for()
        assert page.evaluate("selectedFbs().today === 6")
        assert "changed" not in page.evaluate("JSON.stringify(data.sources)")
        page.route(
            "**/api/market-clock",
            lambda route: route.fulfill(status=503, json={"error": "SQLite"}),
            times=1,
        )
        page.evaluate(
            "Object.defineProperty(navigator,'onLine',{value:true, configurable:true})"
        )
        assert page.evaluate("navigator.onLine")
        page.evaluate("checkMarket()")
        assert page.evaluate("marketWarning") == "Связь не подтверждена"
        page.evaluate("checkMarket()")
        assert not page.evaluate("marketWarning")
        page.evaluate("delete navigator.onLine")
        assert not page.locator('[data-act="go:orders"]').count()
        hero.click()
        page.locator("dialog summary").click()
        text = page.locator("dialog").inner_text()
        assert text.count("Данные неполные") == 1
        for label in ("Сегодня", "С понедельника", "С начала месяца", "По дням"):
            assert label in text
        for label in (
            "Требуют сверки",
            "Площадка изменила данные сдачи",
            "Заказы ФБС",
            "К сборке",
            "В пути",
            "Добавить заказ",
            "Несколько партий",
            first_lot[-6:],
            other_lot[-6:],
        ):
            assert label not in text
        assert text.count("6 пар") == 4
        sweep(page, "Seller confirmed handover", modal=True)
        click("Закрыть")
        enter("seller", "Выбор площадки")
        assert page.locator(".market-tile").count() == 1
        sweep(page, "Single store", last=".hub-foot .item")
        click("Чаты")
        page.get_by_text("Выбери площадку для чатов.").wait_for()
        choose_market(page, "Wildberries", "Чаты")
        click("Главная")
        page.get_by_role("heading", name="Главная").wait_for()
        sweep(page, "Wildberries")
        assert page.locator(".main-photo strong").inner_text() == "Нет данных"
        assert page.evaluate(
            "data.sources.rows.every(r=>r.market==='Wildberries' && r.shop===data.me.id)"
        )
        assert page.evaluate("[0,1,2,11,21,24].map(pairs)") == [
            "0 пар",
            "1 пара",
            "2 пары",
            "11 пар",
            "21 пара",
            "24 пары",
        ]
        page.locator(".main-photo").click()
        page.locator("dialog summary").click()
        assert not page.locator('[data-act="go:orders"]').count()
        sweep(
            page,
            "Seller FBS",
            modal=True,
            last="dialog .sheet-body>.stack>small:last-child",
        )
        click("Закрыть")
        click("ФБО")
        page.get_by_role("heading", name="Поставки ФБО").wait_for()
        sweep(page, "Seller FBO")
        enter("owner", "Главная")
        assert not page.locator(".market-context,.market-tile").count()
        for role in ("approve", "dispatch"):
            enter(role, "Приём с фабрики")
            assert not page.locator(".market-tile").count()
            assert page.locator("nav button").all_text_contents() == [
                "Приём",
                "Профиль",
            ]
            click("Профиль")
            page.get_by_role("heading", name="Профиль").wait_for()
            click("Приём")
            page.get_by_role("heading", name="Приём с фабрики").wait_for()
        # Reach an action from a second page, without duplicating the first one.
        with core.transaction(False) as db:
            approver = db.execute(
                "SELECT id FROM users WHERE role='approve'"
            ).fetchone()[0]
        for n in range(52):
            key = fixture.call(
                "intake",
                owner=fixture.a,
                approve=approver,
                date="2026-12-01",
                lines=[dict(model="Проверка", sku=f"HIST-{n:03}", pieces=1)],
            )
            fixture.call("advance", key=key, step="reject", note=f"Причина {n}")
        enter("approve", "Приём с фабрики")
        assert page.locator("main .item").count() == 50
        assert not page.get_by_text("HIST-000", exact=False).count()
        sweep(page, "History page")
        click("Показать ещё")
        page.get_by_text("HIST-000", exact=False).click()
        page.locator("dialog").get_by_text("Причина 0", exact=False).wait_for()
        assert page.locator("main .item").count() == 52
        assert not page.get_by_text("Показать ещё").count()
        click("Закрыть")
        enter("dispatch", "Приём с фабрики")
        assert not page.get_by_text("HIST-", exact=False).count()
        assert not errors, errors
        page.close()
        check_mirror(browser, SIZES)
        print("Roles OK", flush=True)
        browser.close()


if __name__ == "__main__":
    from tests.browser_cabinets import walkthrough

    # Static diagnostic identifiers only: never print fixture values or exception text.
    import traceback

    for check, label in ((walkthrough, "cabinets"), (audit, "roles")):
        try:
            main(check)
        except Exception as exc:
            for entry in traceback.extract_tb(exc.__traceback__):
                name = os.path.basename(entry.filename)
                if name in {"browser_cabinets.py", "browser_audit.py", "browser.py",
                            "browser_mirror.py", "navigation.py"}:
                    test = f"test_{label}_{name.removesuffix('.py')}_line_{entry.lineno}"
                    print(f"FAIL: {test} (tests.browser_audit.Audit.{test})", flush=True)
            raise
