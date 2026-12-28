function nav() {
  if (factory()) return '';
  const links = [
    ['home', 'House', 'Главная'],
    ['factory', 'Truck', 'Приём'],
    ['stock', 'Boxes', 'Остатки'],
    ['jobs', 'Warehouse', 'ФБО'],
    ['chats', 'MessagesSquare', 'Чаты'],
  ];
  const active =
    { requests: 'stock', returns: 'stock', orders: 'home', money: 'home', report: 'stock' }[page] || page;
  return (
    '<nav aria-label="Основные разделы">' +
    links
      .map(
        ([key, symbol, label]) =>
          `<button type="button" data-act="go:${key}" ${key === active ? 'class="active" aria-current="page"' : ''}><span aria-hidden="true">${icon(symbol, 22)}</span>${label}</button>`,
      )
      .join('') +
    '</nav>'
  );
}
function fbsSummary(jobs, today) {
  // Use Moscow dates even when the phone is in another time zone.
  const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Moscow' });
  const monday = new Date(today + 'T00:00:00Z');
  monday.setUTCDate(monday.getUTCDate() - ((monday.getUTCDay() + 6) % 7));
  const weekStart = monday.toISOString().slice(0, 10);
  const monthStart = today.slice(0, 7) + '-01';
  const days = {};
  let week = 0,
    month = 0;
  for (const j of jobs) {
    if (j.mode !== 'fbs' || j.state !== 'sent' || j.source !== 'api' || !j.sent) continue;
    const date = day.format(j.sent * 1000);
    if (date > today) continue;
    const qty = sum(j.lines, (l) => l.qty);
    days[date] = (days[date] || 0) + qty;
    if (date >= weekStart) week += qty;
    if (date >= monthStart) month += qty;
  }
  return { today: days[today] || 0, week, month, days };
}
const shipmentsWithFacts = () => [...data.jobs, ...data.unpostedFbs];
const selectedFbs = () => fbsSummary(shipmentsWithFacts().filter(selected), data.today);
function reviewFbs() {
  if (!lead()) return '';
  const rows = data.fbsReviews.filter(selected);
  if (!rows.length) return '';
  const reason = {
    changed: 'Площадка изменила данные сдачи. Сохранены исходные количество и дата. Нужна сверка.',
    unverified: 'Повторная проверка не подтвердила данные сдачи. Исходная запись сохранена.',
    local_cancel: 'Площадка подтвердила сдачу после местной отмены.',
    late_order: 'Заказ создан после сдачи. Проверьте резерв. Списания пока нет.',
    stock: 'Сверить остаток и резерв. Списания пока нет.',
    product: 'Нет привязки артикула. Проверьте соответствие на дату сдачи.',
    mapping: 'Изменилась привязка артикула. Проверьте исправление и дату его действия.',
    reserve: 'Состав резерва не совпадает с отгрузкой. Резерв сохранён.',
    ambiguous: 'Несколько партий. Нельзя однозначно определить, откуда списать товар.',
    lot_balance: 'Не сходится движение партии. Проверьте приёмку, передачи и возвраты.',
    tariff: 'Проверить тариф и скидку на дату сдачи. Начисления пока нет.',
  };
  return details(
    'Требуют сверки · ' + rows.length,
    list(rows, (r) =>
      card(
        pair(shop(r.shop), pairs(r.qty)) +
          '<small>' +
          safe(r.ref) +
          ' · ' +
          dateTime(r.sent) +
          '</small>' +
          r.issues.map((code) => '<small>' + reason[code] + '</small>').join('') +
          (r.candidates || [])
            .map((id) => data.positions.find((p) => p.id === id))
            .filter(Boolean)
            .map((p) => '<small>' + positionLabel(p) + ' · ' + nameOf(p.owner) + '</small>')
            .join('') +
          priceControl(r.pricing) +
          (r.cancelled ? '<small>Отмена после сдачи</small>' : ''),
      ),
    ),
  );
}
function pairs(qty) {
  const end = qty % 10;
  const unit =
    qty % 100 >= 11 && qty % 100 <= 14 ? 'пар' : end === 1 ? 'пара' : end >= 2 && end <= 4 ? 'пары' : 'пар';
  return fmt(qty) + ' ' + unit;
}
async function fbsDetails() {
  // A handover or the start of a new day may have changed the totals.
  await refresh();
  if (!market || page !== 'home') return;
  const report = selectedFbs();
  const count = (label, qty) => pair(label, pairs(qty));
  sheet(
    'Отгружено ФБС',
    '<small>' +
      safe(market) +
      (scope ? ' · ' + shop(scope) : '') +
      '</small>' +
      card(
        count('Сегодня', report.today) +
          count('С понедельника', report.week) +
          count('С начала месяца', report.month),
      ) +
      details(
        'По дням',
        list(
          Object.keys(report.days).sort().reverse(),
          (date) => count(date.split('-').reverse().join('.'), report.days[date]),
          'Сдач пока нет',
        ),
      ) +
      '<small>По дате фактической сдачи. Время московское.</small>' +
      (market === 'Wildberries'
        ? '<small>WB не передаёт точное время приёмки каждой пары. Отгрузки без подтверждённой даты в итог не входят.</small>'
        : '') +
      reviewFbs() +
      (lead() ? cta('go:orders', 'Заказы ФБС') : ''),
  );
}
function home() {
  const photo = action(
    bind(fbsDetails),
    '<span class="hero-caption"><span>Сегодня отгружено ФБС</span><strong>' +
      pairs(selectedFbs().today) +
      '</strong></span>' +
      icon('ArrowUpRight', 18),
    'work-photo main-photo',
  );
  const money = data.statements.filter((s) => selected(s) && s.month === data.today.slice(0, 7));
  const moneyCard = action(
    'go:money',
    tile('HandCoins') +
      '<span class="finance-label"><b>' +
      (lead() ? 'К получению' : 'К оплате') +
      '</b><small>' +
      (money.some((s) => s.closingPending) ? 'Итог неполный' : 'За услуги склада') +
      '</small></span><strong>' +
      rub(sum(money, (s) => (lead() && !scope ? Math.max(s.closing, 0) : s.closing))) +
      '</strong>' +
      arrow,
    'finance-card',
  );
  return (
    title('Главная') +
    installBanner() +
    (market ? photo + moneyCard : '') +
    '<div class="work-stack">' +
    panel(
      row(
        'go:stock',
        'Boxes',
        'Свободный остаток на складе',
        fmt(
          sum(
            data.positions.filter((p) => !scope || p.holder === scope),
            (p) => p.free,
          ),
        ) + ' шт · На обе площадки',
      ) +
        row(
          'go:requests',
          'Package',
          'Запросы и передачи',
          'Ожидают ответа · ' +
            visibleTransfers().filter((t) => ['pending', 'requested'].includes(t.state)).length,
        ) +
        returnsLink() +
        row('go:users', 'Users', 'Пользователи', lead() ? 'Магазины и разрешения' : 'Коллеги'),
    ) +
    (lead()
      ? details(
          'Весь склад · все магазины',
          card(
            pair('Активные кабинеты', data.users) + pair('ФБС и ФБО за всё время', fmt(data.shipped) + ' шт'),
          ),
        )
      : '') +
    '</div>'
  );
}
