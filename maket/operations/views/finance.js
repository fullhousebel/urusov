const serviceLabel = (k) => (k === 'unit' ? 'Сборка за шт' : 'Доставка короба ФБО');
function tariffs() {
  const active = list(
    data.rates,
    (r) =>
      pair(
        serviceLabel(r.service) +
          ' · ' +
          Object.entries(r.scope)
            .map(([k, v]) => (k === 'shop' ? shop(v, r.scope.market) : safe(v)))
            .join(' · '),
        rub(r.price),
      ) + op('Снять тариф', 'tariff', { ...r.scope, service: r.service, price: null }),
  );
  const price = op(
    'Сохранить ставку',
    'tariff',
    {},
    select('service', 'Услуга', [
      ['unit', serviceLabel('unit')],
      ['box', serviceLabel('box')],
    ]) +
      money('price', 'Цена') +
      select('shop', 'Магазин', [['', 'Все'], ...opts(shops())], '', true) +
      select(
        'market',
        'Площадка',
        [
          ['', 'Обе'],
          [market, market],
        ],
        '',
        true,
      ) +
      input('model', 'Модель', 'text', '', true) +
      input('size', 'Размер', 'text', '', true) +
      input('box', 'Тип короба', 'text', '', true),
    (f) => ({ ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)), price: kop(f.price) }),
  );
  const discount = op(
    'Применить скидку',
    'discount',
    { market },
    select('shop', 'Магазин · ' + market, opts(shops())) +
      num('unit', 'Сборка · %', 0, 0) +
      num('box', 'Короб · %', 0, 0),
    (f) => ({ shop: f.shop, unit: +f.unit, box: +f.box }),
  );
  const discounts = shops()
    .map((p) => {
      const x = data.discounts.findLast((d) => d.shop === p.id && d.market === market);
      return x ? pair(shop(p.id), x.unit + '% / ' + x.box + '%') : '';
    })
    .join('');
  return card(
    details('Тарифы', active + price) +
      details('Скидки · сборка и короб', discounts + discount) +
      details('Калькулятор затрат', calculator()),
  );
}
function calculator() {
  const fields = {
    transport: 'Транспорт за рейс',
    packaging: 'Упаковка',
    labels: 'Наклейки',
    tape: 'Скотч',
    rent: 'Аренда',
    other: 'Остальное',
  };
  return (
    op(
      'Рассчитать и сохранить',
      'calculation',
      {},
      num('boxes', 'Число коробов') +
        num('units', 'Товаров шт') +
        input('capacity', 'Коробов за рейс, если известно', 'number', '', true) +
        '<small>Или укажи размеры в см. Расчёт для одного типа короба, одинаковая ориентация, без зазоров.</small>' +
        ['truck', 'box']
          .map((k) =>
            input(
              k,
              k === 'truck' ? 'Кузов · длина ширина высота' : 'Короб · длина ширина высота',
              'text',
              '',
              true,
            ),
          )
          .join('') +
        Object.entries(fields)
          .map(([k, l]) => money(k, l, 0))
          .join(''),
      (f) => ({
        capacity: +f.capacity || null,
        boxes: +f.boxes,
        units: +f.units,
        truck: f.truck.trim() ? f.truck.trim().split(/\s+/).map(Number) : [],
        box: f.box.trim() ? f.box.trim().split(/\s+/).map(Number) : [],
        ...Object.fromEntries(Object.keys(fields).map((k) => [k, kop(f[k])])),
      }),
    ) +
    data.calculations
      .slice()
      .reverse()
      .map((c) =>
        card(
          pair('Итого за ' + c.units + ' шт', rub(c.total)) +
            pair('Коробов за рейс', c.capacity) +
            pair('Рейсы', c.trips),
        ),
      )
      .join('')
  );
}
function exportButtons(text) {
  return (
    btn('Скопировать', async (node) => {
      await navigator.clipboard.writeText(text);
      node.textContent = 'Скопировано';
    }) +
    btn('Скачать', () => {
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
      link.download = 'УРУСОВ.txt';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    })
  );
}
function billText(r) {
  const fee = (s) => s.qty + ' × ' + rub(s.price) + ' · скидка ' + s.discount + '% · ' + rub(s.total);
  return [
    who(r.shop).shops[r.market] + ' · ' + r.market + ' · ' + r.month,
    'Входящий остаток ' + rub(r.opening),
    'ФБС ' + r.fbs + ' шт · ФБО ' + r.fbo + ' шт · коробов ' + r.boxes,
    ...shipmentsWithFacts()
      .filter((j) => r.shipments.includes(j.id))
      .map((j) =>
        !j.invoice
          ? dateTime(j.sent) + ' · ФБС · ' + pairs(sum(j.lines, (l) => l.qty)) + ' · стоимость уточняется'
          : [
              dateTime(j.sent) + ' · ' + j.ref + ' · ' + (j.mode === 'fbs' ? 'ФБС' : 'ФБО'),
              ...(j.billingItems || j.lines).map((l, i) =>
                [l.model, l.sku, l.size, fee(j.invoice.services[i])].join(' '),
              ),
              j.boxes ? 'Короба ' + (j.box || '') + ' ' + fee(j.invoice.delivery) : '',
              'Начислено ' + rub(j.invoice.total) + ' · оплата ' + j.invoice.due,
            ]
              .filter(Boolean)
              .join('\n'),
      ),
    ...data.payments
      .filter((p) => r.payments.includes(p.id))
      .map(
        (p) => dateTime(p.confirmed) + ' · заявлено ' + rub(p.announced) + ' · получено ' + rub(p.received),
      ),
    'Начислено ' + rub(r.billed),
    'Подтверждено ' + rub(r.paid),
    'К оплате ' + rub(r.closing),
  ].join('\n');
}
function finance() {
  return (
    title('Услуги склада') +
    stack(
      (lead()
        ? tariffs()
        : card(
            op('Средства доступны к получению', 'payment', { market }, money('amount', 'Сумма'), (f) => ({
              amount: kop(f.amount),
            })),
          )) +
        list(
          data.payments.filter((p) => selected(p) && !p.confirmed),
          (p) =>
            card(
              pair(shop(p.shop), rub(p.announced)) +
                '<small>Ожидает подтверждения · ' +
                dateTime(p.at) +
                '</small>' +
                (lead()
                  ? op(
                      'Подтвердить получение',
                      'confirm',
                      { key: p.id },
                      money('received', 'Фактически получено'),
                      (f) => ({ received: kop(f.received) }),
                    )
                  : ''),
            ),
          'Нет ожидающих платежей',
        ) +
        list(data.statements.filter(selected).reverse(), (r) => {
          const text = billText(r);
          return card(
            pair(shop(r.shop) + ' · ' + r.month, rub(r.closing)) +
              (r.closing < 0
                ? '<small>Вы заплатили вперёд. Стоимость следующих услуг спишется из этой суммы автоматически.</small>'
                : '') +
              details('Отчёт за месяц', '<pre>' + safe(text) + '</pre>' + exportButtons(text)),
          );
        }),
    )
  );
}
function demandForm() {
  return details(
    'Динамика спроса',
    form(
      input('start', 'Начало', 'date', data.today) +
        input('end', 'Конец', 'date', data.today) +
        select('market', 'Площадка', [['', 'Все'], ...markets.map((m) => [m, m])], '', true),
      'Показать',
      async (f) => {
        const d = await api('demand?' + new URLSearchParams(f));
        sheet(
          'Заказы ФБС · ' + d.total + ' шт',
          list(d.models, (m) =>
            details(
              safe(m.model) + ' · ' + m.orders + ' шт · ' + m.share + '%',
              list(m.sizes, (s) =>
                card(
                  pair(safe(s.sku + ' ' + s.size), s.orders + ' шт · ' + s.share + '%') +
                    pair('Отменено', s.cancelled) +
                    pair('Возвраты', s.returns) +
                    pair('Физически на складе', s.physical),
                ),
              ),
            ),
          ),
        );
      },
    ),
  );
}
function ownerReport() {
  const groups = new Map();
  for (const x of data.owners) {
    const k = [display(who(x.owner)), x.model, x.group || 'Без группы'].join(' · ');
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(x);
  }
  let content = '',
    report = '';
  for (const [label, rows] of groups) {
    const text =
      rows
        .map((x) =>
          [
            x.sku +
              ' ' +
              x.size +
              ' · ' +
              x.lot.slice(-6) +
              ' · ' +
              display(who(x.holder)) +
              ' ' +
              (x.market || '') +
              ' · ' +
              dateTime(x.at),
            'Выдано ' + x.issued + ' · поставщику ' + x.back + ' · осталось ' + x.remaining,
            'ФБС ' + x.fbs + ' · возвраты ' + x.returns + ' · итог ФБС ' + x.net + ' · ФБО ' + x.fbo,
            ...x.events.map(
              (e) =>
                dateTime(e.at) +
                ' · ' +
                e.market +
                ' · ' +
                e.ref +
                ' · ' +
                (e.mode === 'fbs' ? 'ФБС' : 'ФБО') +
                ' ' +
                e.qty,
            ),
          ].join('\n'),
        )
        .join('\n\n') +
      '\nИтого ФБС ' +
      sum(rows, (r) => r.net) +
      ' · ФБО ' +
      sum(rows, (r) => r.fbo) +
      ' · осталось ' +
      sum(rows, (r) => r.remaining);
    report += label + '\n' + text + '\n\n';
    content += card('<b>' + safe(label) + '</b><pre>' + safe(text) + '</pre>');
  }
  return (
    title('Партии по получателям') +
    stack(
      (me().role === 'owner' && feature('demand') ? demandForm() : '') +
        (!lead() && data.owners.length
          ? details(
              'Группы размеров',
              op(
                'Сохранить группу',
                'size_group',
                {},
                select(
                  'position',
                  'Вариант',
                  data.owners.map((p) => [p.position, [p.model, p.sku, p.size].join(' ')]),
                ) + input('name', 'Название · пусто для снятия', 'text', '', true),
                (f) => ({ ...f, name: f.name || null }),
              ),
            )
          : '') +
        (content ? content + exportButtons(report) : '<small>Пока нет принятых партий</small>'),
    )
  );
}
