"""Mobile UI and platform event emulation against an isolated loopback origin."""

from server.core import transaction
from server.documents import publish
from tests.legal_fixture import bundle
from tests.navigation import choose_market


def mobile(pw, browser, origin, password):
    errors = []
    for device, width in [("iPhone 13", 320), ("Pixel 5", 393)]:
        options = dict(pw.devices[device])
        options.pop("default_browser_type", None)
        options["viewport"] = dict(width=width, height=740)
        page = browser.new_page(**options)
        page.set_default_timeout(15000)
        page.on("pageerror", lambda e: errors.append(str(e)))

        def click(text):
            page.get_by_role("button", name=text, exact=True).click()

        def fits():
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), device

        page.goto(origin)
        click("Документы и соглашения")
        page.locator("dialog summary").first.wait_for()
        assert page.locator("dialog summary").count() == 5
        page.locator("dialog summary").first.click()
        assert "<em>" in page.locator("dialog .edition").first.inner_text()
        assert page.locator("dialog .edition em").count() == 0
        click("Закрыть")
        click("У меня есть кабинет")
        page.fill("[name=login]", "chief01")
        page.fill("[name=password]", password)
        click("Войти")
        choose_market(page)
        banner = page.locator("#install-banner")
        banner.wait_for()
        fits()
        if device.startswith("iPhone"):
            click("Как установить")
            assert "Safari" in page.locator("dialog").inner_text()
            click("Закрыть")
        else:
            assert "Android" in banner.inner_text()
            page.evaluate("installEvent=null;showInstalled()")
            click("Установить")
            assert "Chrome" in page.locator("dialog").inner_text()
            click("Закрыть")
        click("Скрыть до обновления страницы")
        assert not banner.count()
        page.reload()
        choose_market(page)
        banner.wait_for()
        click("Больше не показывать")
        assert not banner.count()
        page.reload()
        choose_market(page)
        assert not banner.count()
        assert page.evaluate("Object.keys(localStorage)") == ["urusov.hideInstall"]
        click("Профиль")
        page.locator("#install-control").wait_for()
        fits()
        assert (
            page.locator("#install-control + #profile-documents:not([open])").count()
            == 1
        )
        assert page.locator(".avatar svg").count() == 1
        assert (
            page.evaluate("navigator.serviceWorker.ready.then(r=>r.scope)")
            == origin + "/maket/operations/"
        )
        assert not page.evaluate("caches.keys()")
        if device.startswith("iPhone"):
            page.evaluate("installEvent=null")
            click("Установить приложение")
            assert "Safari" in page.locator("dialog").inner_text()
            assert "На экран Домой" in page.locator("dialog").inner_text()
            click("Закрыть")
            page.evaluate(
                "Object.defineProperty(navigator,'standalone',{value:true});showInstalled()"
            )
        else:
            cdp = page.context.new_cdp_session(page)
            cdp.send("Page.enable")
            report = cdp.send("Page.getAppManifest")
            assert not report["errors"], report["errors"]
            assert report["url"] == origin + "/maket/operations/manifest.webmanifest"
            page.evaluate("""() => {
              const event=new Event('beforeinstallprompt',{cancelable:true});
              event.prompt=async()=>{window.prompted=true;return {outcome:'dismissed'}};
              window.dispatchEvent(event);
            }""")
            assert "Можно установить" in page.locator("#install-control").inner_text()
            click("Установить приложение")
            assert page.evaluate("window.prompted")
            assert "Установлено" not in page.locator("#install-control").inner_text()
            page.evaluate("window.dispatchEvent(new Event('appinstalled'))")
        assert page.locator("#install-control").inner_text() == "Установлено"
        page.locator("#profile-documents > summary").click()
        page.locator("#profile-documents .decision").first.wait_for()
        assert page.locator("#profile-documents .decision").count() == 5
        assert not page.locator("#profile-documents [data-kind=portrait] button, #profile-documents [data-kind=cookies] button").count()
        assert "publication" not in page.locator("#profile-documents").inner_text()
        assert not page.locator("[name=portrait]").count()
        click("Добавить фото")
        assert not page.is_checked("[name=portrait]")
        page.locator("dialog summary").click()
        assert "portrait" in page.locator("dialog .edition").inner_text()
        fits()
        assert page.locator("dialog").evaluate("d=>d.scrollWidth<=d.clientWidth")
        click("Отказаться")
        page.locator("dialog").wait_for(state="hidden")
        assert page.locator(".avatar svg").count() == 1

        def add_photo(label, ask):
            click(label)
            page.locator("[name=portraitFile]").wait_for()
            page.set_input_files("[name=portraitFile]", "maket/operations/media/touch-180.png")
            if ask:
                assert not page.is_checked("[name=portrait]")
                click("Сохранить фото")
                assert page.locator("dialog[open]").count()
                page.check("[name=portrait]")
            else:
                assert not page.locator("[name=portrait]").count()
            click("Сохранить фото")
            page.locator("dialog").wait_for(state="hidden")
            page.locator(".avatar img").wait_for()
            fits()

        add_photo("Добавить фото", True)
        add_photo("Заменить фото", False)
        click("Удалить фото")
        page.locator(".avatar svg").wait_for()
        add_photo("Добавить фото", False)
        page.locator("#profile-documents > summary").click()
        click("Отозвать и удалить фото")
        page.locator(".avatar svg").wait_for()
        click("Добавить фото")
        assert not page.is_checked("[name=portrait]")
        click("Закрыть")
        assert not page.evaluate("caches.keys()")
        if device == "Pixel 5":
            revised = bundle()
            revised["documents"]["terms"].update(
                version=2, body="Только для проверки второй редакции"
            )
            with transaction() as db:
                publish(db, revised)
            page.reload()
            page.locator("[name=terms]").wait_for()
            fits()
            assert page.locator("input[type=checkbox]").count() == 1
            assert not page.is_checked("[name=terms]")
            page.check("[name=terms]")
            click("Подтвердить и продолжить")
            click("Профиль")
            click("Сменить логин")
            page.fill("dialog input[name=login]", "Незавершённый ввод")
            page.route(
                "**/api/build", lambda route: route.fulfill(json={"build": "changed"})
            )
            page.evaluate("checkBuild()")
            page.locator("#app-update").wait_for()
            page.on("dialog", lambda d: d.dismiss())
            page.locator("#app-update").evaluate("el=>el.click()")
            assert page.locator("#install-control").count() == 1
            assert (
                page.locator("dialog input[name=login]").input_value() == "Незавершённый ввод"
            )
            page.context.set_offline(True)
            page.reload()
            assert "Нет связи" in page.locator("body").inner_text()
            assert not page.evaluate("caches.keys()")
        page.context.close()
        print(device, width, "OK")
    assert not errors, errors
