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
function home() {
  const fbs = data.jobs.filter((j) => selected(j) && j.mode === 'fbs');
  const today = sum(
    fbs.filter((j) => j.sent && new Date((j.sent + 10800) * 1000).toISOString().slice(0, 10) === data.today),
    (j) => sum(j.lines, (l) => l.qty),
  );
  const photos = action(
    'go:orders',
    '<span class="hero-caption"><small>Сегодня передано в доставку по ФБС</small><strong>' +
      fmt(today) +
      ' шт</strong>' +
      icon('ArrowUpRight', 18) +
      '</span>',
    'work-photo main-photo',
  );
  const money = data.statements.filter((s) => selected(s) && s.month === data.today.slice(0, 7));
  const moneyCard = action(
    'go:money',
    '<span>' +
      (lead() ? 'К получению' : 'К оплате') +
      '</span><strong>' +
      rub(sum(money, (s) => (lead() && !scope ? Math.max(s.closing, 0) : s.closing))) +
      '</strong><small>За услуги склада</small>' +
      arrow,
    'work-card finance-card',
  );
  const ordersCard =
    '<section class="work-card order-card"><h2>ФБС</h2>' +
    [
      ['ordered', 'К сборке'],
      ['packing', 'В сборке'],
      ['delivery', 'В пути'],
    ]
      .map(([key, label]) =>
        action(
          'go:orders',
          '<span>' + label + '</span><b>' + fbs.filter((j) => j.state === key).length + '</b>' + arrow,
          'fbs-shortcut',
        ),
      )
      .join('') +
    '</section>';
  return (
    title('Главная') +
    installBanner() +
    (market ? photos + '<div class="work-grid">' + moneyCard + ordersCard + '</div>' : '') +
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
          'К подтверждению · ' +
            data.transfers.filter((t) => ['pending', 'requested'].includes(t.state)).length,
        ) +
        row('go:returns', 'RotateCcw', 'Возвраты', 'Принято на склад') +
        row('go:users', 'Users', 'Пользователи', lead() ? 'Магазины и разрешения' : 'Коллеги'),
    ) +
    card(pair('Активные кабинеты', data.users) + pair('Всего отгружено', fmt(data.shipped) + ' шт')) +
    '</div>'
  );
}
