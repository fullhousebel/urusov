"""Shared browser checks for explicit storefront selection."""


def choose_market(page, market="Ozon", heading="Главная"):
    page.get_by_role("heading", name="Выбор площадки", exact=True).wait_for()
    root = page.locator("html")
    assert root.get_attribute("data-mp") == "hub"
    assert not page.locator(".market-context, .context-store").count()
    page.locator(".market-tile").filter(
        has=page.get_by_alt_text(market, exact=True)
    ).click()
    page.get_by_role("heading", name=heading, exact=True).wait_for()
    assert (
        root.get_attribute("data-mp") == {"Ozon": "ozon", "Wildberries": "wb"}[market]
    )
    assert page.locator(".market-context img").get_attribute("alt") == market
