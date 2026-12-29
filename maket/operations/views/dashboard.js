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
// Use Moscow dates even when the phone is in another time zone.
const moscowDay = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Moscow' });
function fbsSummary(jobs, today) {
  const monday = new Date(today + 'T00:00:00Z');
  monday.setUTCDate(monday.getUTCDate() - ((monday.getUTCDay() + 6) % 7));
  const weekStart = monday.toISOString().slice(0, 10);
  const monthStart = today.slice(0, 7) + '-01';
  const days = {};
  let week = 0,
    month = 0;
  for (const j of jobs) {
    if (j.mode !== 'fbs' || j.state !== 'sent' || j.source !== 'api' || !j.sent) continue;
    const date = moscowDay.format(j.sent * 1000);
    if (date > today) continue;
    const qty = sum(j.lines, (l) => l.qty);
    days[date] = (days[date] || 0) + qty;
    if (date >= weekStart) week += qty;
    if (date >= monthStart) month += qty;
  }
  return { today: days[today] || 0, week, month, days, weekStart, monthStart };
}
const shipmentsWithFacts = () => [...data.jobs, ...data.unpostedFbs];
const selectedFbs = () => fbsSummary(shipmentsWithFacts().filter(selected), data.today);

function sourceSummary(mode, start = data.today) {
  const sources = data.sources.rows.filter((r) => selected(r) && r.mode === mode);
  const from = Date.parse(start + 'T00:00:00+03:00') / 1000;
  const fresh = sources.filter(
    (s) =>
      s.state === 'current' &&
      s.through &&
      (mode === 'fbo' || (s.since <= from && moscowDay.format(s.through * 1000) === data.today)),
  );
  const covered = new Set(fresh.map((s) => s.shop));
  const missingShop =
    lead() &&
    !scope &&
    shipmentsWithFacts().some(
      (j) => selected(j) && j.mode === mode && j.source === 'api' && j.sent >= from && !covered.has(j.shop),
    );
  const complete = !marketWarning && !missingShop && fresh.length && fresh.length === sources.length;
  const through = complete ? Math.min(...fresh.map((s) => s.through)) : null;
  const hasData = sources.some((s) => s.through || s.last);
  const issue = hasData ? 'Данные неполные' : 'Нет данных';
  return { sources, through, issue };
}
function asOf(t) {
  const time = new Date(t * 1000).toLocaleTimeString('ru-RU', {
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'Europe/Moscow',
  });
  return 'Данные на ' + time + ' МСК';
}
function heroStatus() {
  const status = sourceSummary('fbs');
  const qty = selectedFbs().today;
  const showCount = status.through || qty;
  return (
    '<span>Сегодня отгружено ФБС</span>' +
    (showCount
      ? '<strong>' + pairs(qty) + '</strong>'
      : '<strong class="unknown">' + status.issue + '</strong>') +
    (showCount
      ? '<small>' + (status.through ? asOf(status.through) : 'Данные неполные') + '</small>'
      : marketWarning
        ? '<small>Связь не подтверждена</small>'
        : '')
  );
}
function sourceDetails(mode) {
  const { sources, through, issue } = sourceSummary(mode);
  const states = {
    off: 'Обмен выключен',
    idle: 'Нет поставок для проверки',
    waiting: 'Ждём первую сверку',
    stale: 'Данные устарели',
    checking: 'Идёт сверка',
    interrupted: 'Сверка прервана',
    partial: 'Данные неполные',
    current: 'Сверка завершена',
  };
  const causes = {
    incomplete_list: 'Список получен не полностью',
    rate_limit: 'Лимит запросов площадки',
    access: 'Проверить доступ к площадке',
    server_error: 'Ошибка сервиса площадки',
    transport: 'Нет ответа площадки',
    interrupted: 'Сверка прервана',
    backlog: 'Догружается история',
    detail: 'Нужно сверить состав или дату',
    idle: 'Нет поставок для проверки',
  };
  const note = marketWarning || (through ? asOf(through) : issue);
  const body = list(
    sources,
    (s) => {
      const heading = lead()
        ? shop(s.shop) + (s.warehouse ? ' · склад ' + safe(s.warehouse) : '') + ' · '
        : '';
      const period = s.through
        ? '<small>Проверено с ' + dateTime(s.since) + ' по ' + dateTime(s.through) + ' МСК</small>'
        : '';
      const last = s.last ? '<small>Последняя сдача · ' + dateTime(s.last) + ' МСК</small>' : '';
      const attempt = s.attempt ? '<small>Последняя попытка · ' + dateTime(s.attempt) + ' МСК</small>' : '';
      const gap =
        s.gap && s.state !== 'idle'
          ? '<small>Пропуск с ' + dateTime(s.gap) + ' по ' + dateTime(s.gapEnd) + ' МСК</small>'
          : '';
      const reason =
        s.reason && s.state !== 'idle' ? '<small>' + (causes[s.reason] || 'Нужна сверка') + '</small>' : '';
      const lag =
        s.lag >= data.sources.staleAfter
          ? '<small>Отставание · ' + fmt(Math.floor(s.lag / 60)) + ' мин</small>'
          : '';
      return (
        '<div class="source-row">' +
        (!heading && states[s.state] === note ? '' : '<span>' + heading + states[s.state] + '</span>') +
        period +
        lag +
        last +
        attempt +
        gap +
        reason +
        '</div>'
      );
    },
    'Нет подключённых магазинов',
  );
  return (
    '<section class="source-status" data-mode="' +
    mode +
    '">' +
    '<small class="source-note" role="status">' +
    note +
    '</small>' +
    (mode === 'fbo' || sources.length > 1 ? details('Сверка с площадкой', body) : body) +
    '</section>'
  );
}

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
function fbsTotals(report) {
  const coveredToday = sourceSummary('fbs').through;
  const count = (label, qty, start = data.today) => {
    if (!coveredToday) return pair(label, qty ? pairs(qty) : '—');
    if (sourceSummary('fbs', start).through) return pair(label, pairs(qty));
    return pair(label, qty ? pairs(qty) + '<small>Данные неполные</small>' : 'Данные неполные');
  };
  return card(
    count('Сегодня', report.today) +
      count('С понедельника', report.week, report.weekStart) +
      count('С начала месяца', report.month, report.monthStart),
  );
}
async function fbsDetails() {
  // A handover or the start of a new day may have changed the totals.
  await refresh();
  if (!market || page !== 'home') return;
  const report = selectedFbs();
  sheet(
    'Отгружено ФБС',
    '<small>' +
      safe(market) +
      (scope ? ' · ' + shop(scope) : '') +
      '</small>' +
      '<div class="fbs-totals">' +
      fbsTotals(report) +
      '</div>' +
      sourceDetails('fbs') +
      details(
        'По дням',
        list(
          Object.keys(report.days).sort().reverse(),
          (date) => pair(date.split('-').reverse().join('.'), pairs(report.days[date])),
          sourceSummary('fbs').through ? 'Сдач пока нет' : 'Нет подтверждённых записей',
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
    '<span class="hero-caption">' + heroStatus() + '</span>' + icon('ArrowUpRight', 18),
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
