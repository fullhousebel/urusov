const stages = {
  packing: 'В сборке',
  pending: 'На рассмотрении',
  confirmed: 'Подтверждена',
  ready: 'Готова к отгрузке',
  sent: 'Отгружена',
  cancelled: 'Отменена',
};
function newSupply() {
  const id = me().id;
  const rows = data.positions.filter((p) => p.holder === id && p.free + alloc(p).held);
  if (!rows.length) return sheet('Пока нет товара', cta('go:stock', 'К остаткам'));
  sheet(
    'Заявка ФБО · ' + market,
    op(
      'Подать заявку',
      'shipment',
      { market, mode: 'fbo', shop: id },
      input(
        'destination',
        'Склад назначения',
        'text',
        '',
        false,
        'placeholder="Точное название на площадке"',
      ) +
        rows
          .map((p) =>
            card(
              positionLabel(p) +
                pair('Владелец', nameOf(p.owner)) +
                pair('Свободно / отложено', p.free + ' / ' + alloc(p).held) +
                num(p.id, 'Всего шт', 0, 0) +
                num('h' + p.id, 'Из них уже отложено', 0, 0),
            ),
          )
          .join(''),
      (f) => ({
        destination: f.destination || null,
        lines: rows
          .filter((p) => +f[p.id] || +f['h' + p.id])
          .map((p) => ({ position: p.id, qty: +f[p.id], held: +f['h' + p.id] || 0 })),
      }),
    ),
  );
}
function jobCard(j) {
  const fbo = j.mode === 'fbo';
  if (j.received) return card(pair(safe(j.ref), 'Передано · сверка остатка') + shop(j.shop));
  const status = fbo
    ? stages[j.state]
    : { sent: 'Отгружен', cancelled: 'Отменён' }[j.state] || 'Ожидает сдачи';
  const progress = (step, l, fields = '', build) =>
    op(l, 'progress', { key: j.id, step, expected: j.state }, fields, build);
  let controls = '';
  if (j.state === 'sent') {
    controls =
      pair(j.source === 'api' ? 'Принято площадкой' : 'Сдано', dateTime(j.sent)) +
      (j.invoice
        ? pair('Услуги', rub(j.invoice.total)) +
          pair(fbo ? 'Оплата сразу' : 'Рекомендуемая оплата', j.invoice.due)
        : pair('Услуги', 'Стоимость уточняется'));
    if (fbo && j.sourceReview)
      controls += '<small>Нужна повторная сверка акта с площадкой. Исходная приёмка сохранена.</small>';
    if (!fbo && j.history?.some((h) => h.step === 'local_cancel_conflict'))
      controls += '<small>Сдача подтверждена площадкой после местной отмены.</small>';
    if (!fbo)
      controls +=
        j.lateCancel || j.cancelSeen
          ? '<small>Отмена после сдачи. Услуги сохранены.</small>'
          : details('Отмена после сдачи', progress('cancel', 'Отметить отмену без сторно'));
  } else if (j.state !== 'cancelled') {
    if (j.cancellation)
      controls =
        '<b>Запрошена отмена</b>' +
        (lead()
          ? progress('approve_cancel', 'Подтвердить отмену') + progress('deny_cancel', 'Отклонить отмену')
          : '');
    else {
      if (lead() && fbo) {
        controls += details(
          'Дата отгрузки',
          progress('plan', 'Назначить', input('planned', 'План', 'date', j.planned), (f) => f),
        );
        const label = {
          pending: 'Подтвердить',
          confirmed: 'Начать сборку',
          packing: 'Готова к отгрузке',
        }[j.state];
        if (label) controls += progress('next', label);
      }
      if (!lead() && fbo) controls += progress('request_cancel', 'Запросить отмену');
      if (!fbo)
        controls += details(
          'Отмена до сдачи',
          progress(
            'cancel',
            'Подтвердить отмену',
            tick('relist', 'Вернулись в продажу на площадке'),
            (f) => ({ relist: !!f.relist }),
          ),
        );
    }
  }
  return card(
    '<b>' +
      safe(j.ref) +
      ' · ' +
      status +
      '</b><small>' +
      shop(j.shop) +
      ' · ' +
      dateTime(j.at) +
      '</small>' +
      (fbo ? pair('Направление', safe(j.destination)) + (j.planned ? pair('План', j.planned) : '') : '') +
      j.lines.map((l) => pair(positionLabel(l), l.qty + ' шт')).join('') +
      (j.partial && j.state !== 'cancelled'
        ? '<small>Частичная приёмка. Сданные позиции в истории. Остаток зарезервирован до сверки.</small>'
        : j.state !== 'sent' && j.state !== 'cancelled'
          ? j.review
            ? '<small>Нужна сверка с площадкой. Списаний и начислений нет.</small>'
            : '<small>Ожидаем данные площадки. Без факта приёмки списаний и начислений нет.</small>'
          : '') +
      controls,
  );
}
function shipments(mode) {
  const fbo = mode === 'fbo';
  const rows = data.jobs.filter((j) => selected(j) && j.mode === mode).reverse();
  const pick =
    lead() && !fbo
      ? details(
          'Общий лист подбора',
          list(
            data.picking.filter((x) => x.market === market),
            (x) =>
              card(
                pair(itemName(x), x.qty + ' шт') +
                  x.orders
                    .map((o) => pair(shop(o.shop) + ' · ' + safe(o.ref) + ' · ' + o.lot.slice(-6), o.qty))
                    .join(''),
              ),
          ),
        )
      : '';
  const create = !lead() && market && fbo ? btn('Новая заявка', newSupply) : '';
  const done = (j) => ['sent', 'cancelled'].includes(j.state);
  return (
    title(fbo ? 'Поставки ФБО' : 'Заказы ФБС') +
    stack(
      create +
        (fbo ? sourceDetails(mode) : '') +
        pick +
        list(
          rows.filter((j) => !done(j)),
          jobCard,
        ) +
        details('История', list(rows.filter(done), jobCard)),
    )
  );
}
function returnsLink() {
  return row('go:returns', 'RotateCcw', 'Возвраты', lead() ? 'Приём и история' : 'История возвратов');
}
function returnsScreen() {
  const forms = lead()
    ? details(
        'Принять возврат',
        list(
          data.jobs.filter((j) => selected(j) && j.state === 'sent'),
          (j) =>
            card(
              safe(j.ref) +
                ' · ' +
                shop(j.shop) +
                j.lines
                  .map((l, index) =>
                    l.qty > l.returned
                      ? details(
                          positionLabel(l) + ' · доступно ' + (l.qty - l.returned),
                          op(
                            'Принято на склад',
                            'returned',
                            { key: j.id, index },
                            input('reference', 'Номер возврата') +
                              num('qty', 'Шт') +
                              tick('usable', 'Пригодный товар физически принят', false, true),
                            (f) => ({ reference: f.reference, qty: +f.qty, usable: !!f.usable }),
                          ),
                        )
                      : '',
                  )
                  .join(''),
            ),
        ),
      )
    : '';
  return (
    title('Возвраты') +
    stack(
      forms +
        list(
          data.returns.filter((r) => !market || selected(r) || r.owner === me().id),
          (r) =>
            card(
              pair(itemName(r), r.qty + ' шт') +
                shop(r.shop, r.market) +
                ' · ' +
                r.market +
                ' · ' +
                (r.mode === 'fbo' ? 'ФБО' : 'ФБС') +
                '<small>' +
                dateTime(r.at) +
                ' · ' +
                safe(r.reference) +
                '</small>',
            ),
        ),
    )
  );
}
