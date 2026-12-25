const statuses = {
  listed: 'В продаже',
  offline: 'Карточка есть, размер не в продаже',
  absent: 'Карточка не найдена',
  unknown: 'Статус неизвестен',
};
const alloc = (p) =>
  p.allocations.find((a) => a.market === market) || { listed: 0, held: 0, status: 'unknown' };
const positionLabel = (p) => itemName(p) + ' · партия ' + p.lot.slice(-6);
const amounts = (p) =>
  pair('Свободно', p.free) +
  pair('В продаже ФБС', p.listed) +
  pair('Заказано', p.ordered) +
  pair('Резерв ФБО', p.held) +
  pair('В заявках ФБО', p.active) +
  pair('На подтверждении', p.pending) +
  pair('Физически', p.physical);
const sameItem = (p, q) => p.sku === q.sku && p.size === q.size && p.model === q.model;
function ask(p) {
  const owners = data.people.filter((x) => ['owner', 'seller'].includes(x.role) && x.id !== me().id);
  const held = p
    ? sum(
        data.positions.filter((x) => sameItem(x, p)),
        (x) => x.free,
      )
    : 0;
  sheet(
    'Запросить товар',
    op(
      'Отправить запрос',
      'request_goods',
      { market },
      (p ? itemName(p) + pair('Свободно', held) : productFields()) +
        select('owner', 'Владелец', opts(owners)) +
        num('qty', 'Нужно шт') +
        (p ? '<output>После принятия полного количества</output>' : ''),
      (f) => ({
        qty: +f.qty,
        owner: f.owner,
        product: { sku: p?.sku ?? f.sku, size: p?.size ?? f.size, model: p?.model ?? f.model },
      }),
    ),
  );
  if (p)
    el('dialog input[name=qty]').oninput = (e) =>
      (el('dialog output').textContent = 'Если примешь всё · ' + (held + Number(e.target.value)) + ' шт');
}
function offerFields(t, p) {
  const rows = p ? [p] : data.positions.filter((x) => x.owner === me().id && sameItem(x, t) && x.free);
  if (!rows.length) return '<small>Нет свободных партий</small>';
  return op(
    'Предложить',
    'offer',
    { request: t?.id || null },
    select(
      'position',
      'Партия',
      rows.map((x) => [x.id, x.lot.slice(-6) + ' · свободно ' + x.free]),
    ) +
      (t
        ? ''
        : select(
            'recipient',
            'Получатель и площадка',
            data.people
              .filter((x) => x.id !== me().id)
              .flatMap((x) =>
                Object.entries(x.shops).map(([m, title]) => [
                  x.id + ':' + m,
                  display(x) + ' · ' + m + ' · ' + title,
                ]),
              ),
          )) +
      num('qty', 'Предложить шт') +
      (feature('cost')
        ? input('cost', 'Цена за шт · ₽', 'text', '', true, 'pattern="[0-9]+([.,][0-9]{1,2})?"')
        : ''),
    (f) => ({
      position: f.position,
      recipient: t?.recipient || f.recipient.split(':')[0],
      market: t?.market || f.recipient.split(':')[1],
      qty: +f.qty,
      cost: f.cost ? kop(f.cost) : null,
    }),
  );
}
function giveBack(p, all) {
  const positions = all ? data.positions.filter((x) => x.owner === p.owner && x.free) : [p];
  sheet(
    'Вернуть · ' + nameOf(p.owner),
    list(positions, (x) => pair(positionLabel(x), x.free + ' шт свободно')) +
      '<small>Сначала сними нужное количество с продажи на площадках и проверь новые заказы.</small>' +
      op(
        'Вернуть поставщику',
        'give_back',
        { owner: p.owner, all_free: all },
        (all ? '' : num('qty', 'Шт')) + tick('verified', 'Продажи и заказы сверены', false, true),
        (f) => ({
          verified: !!f.verified,
          amounts: Object.fromEntries(positions.map((x) => [x.id, all ? x.free : +f.qty])),
        }),
      ),
  );
}
function positionDetail(p) {
  const a = alloc(p);
  const allocation = (key, label) =>
    details(
      label,
      op(
        'Сохранить',
        'allocate',
        { position: p.id, market, bucket: key, previous: a[key] },
        num('qty', 'Новое количество', a[key], 0) +
          (key === 'listed' ? tick('verified', 'Сверил продажу и заказы на площадке', false, true) : ''),
        (f) => ({ qty: +f.qty, verified: !!f.verified }),
      ),
    );
  const controls =
    (market
      ? group(market) +
        pair('Карточка', statuses[a.status]) +
        (a.mismatch ? '<small>Расхождение · на площадке ' + a.reported + ' шт. Нужна сверка.</small>' : '') +
        details(
          'Ручная сверка',
          op(
            'Записать сверку',
            'reconcile',
            { position: p.id, market },
            select('status', 'Карточка', Object.entries(statuses), a.status) +
              num('reported', 'На площадке в продаже', a.listed, 0),
            (f) => ({ status: f.status, reported: +f.reported }),
          ),
        ) +
        allocation('listed', 'В продаже ФБС · ' + a.listed) +
        allocation('held', 'Отложить или освободить ФБО · ' + a.held) +
        btn('Запросить товар', () => ask(p))
      : '') +
    (p.transfer
      ? btn('Вернуть часть', () => giveBack(p, false)) +
        btn('Все свободные этому владельцу', () => giveBack(p, true))
      : feature('distribute')
        ? details('Передать товар', offerFields(null, p))
        : '');
  sheet(
    positionLabel(p),
    pair('Владелец', nameOf(p.owner)) +
      pair('Держатель', nameOf(p.holder)) +
      amounts(p) +
      (lead() ? '' : controls),
  );
}
function stockScreen() {
  const rows = data.positions.filter((p) => !scope || p.holder === scope);
  return (
    title('Остатки') +
    stack(
      panel(
        row('go:requests', 'Package', 'Запросы и передачи', 'История и подтверждения') +
          row('go:report', 'ClipboardList', 'Мои партии', 'Движение товара') +
          row('go:returns', 'RotateCcw', 'Возвраты', 'Принято на склад'),
      ) +
        (!lead() && market ? btn('Запросить товар', () => ask()) : '') +
        list(rows, (p) =>
          panel(
            row(
              bind(() => positionDetail(p)),
              'Boxes',
              positionLabel(p),
              nameOf(p.holder) +
                ' · свободно ' +
                p.free +
                ' шт' +
                (alloc(p).mismatch ? ' · расхождение' : ''),
            ),
          ),
        ),
    )
  );
}
const states = {
  requested: 'Запрошено',
  pending: 'На подтверждении',
  accepted: 'Принято',
  short: 'Размер в дефиците',
  none: 'Нет в наличии',
  declined: 'Отклонено',
  cancelled: 'Отменено',
};
function transferCard(t) {
  const sender = t.owner === me().id,
    recipient = t.recipient === me().id;
  const decision = (decision, label) => op(label, 'decide', { key: t.id, decision });
  const relevant = data.positions.filter((p) => sameItem(p, t));
  const status = relevant.length === 1 ? alloc(relevant[0]).status : 'unknown';
  let controls = '';
  if (sender && t.state === 'requested')
    controls =
      (feature('distribute') ? offerFields(t) : '') +
      decision('short', states.short) +
      decision('none', states.none);
  if ((sender && t.state === 'pending') || (recipient && t.state === 'requested'))
    controls = decision('cancel', 'Отменить');
  if (recipient && t.state === 'pending')
    controls =
      pair('Карточка', statuses[status]) +
      '<small>Проверь карточку на площадке.</small>' +
      decision('accept', 'Принять') +
      decision('decline', 'Отклонить');
  if ((sender || recipient) && ['cancelled', 'declined', 'short', 'none'].includes(t.state))
    controls =
      (recipient && t.state === 'declined' && data.now < t.decidedAt + 30
        ? decision('reconsider', 'Передумал, принять · до 30 секунд')
        : '') + decision('hide', 'Убрать из списка');
  if (t.state === 'accepted')
    controls =
      pair('Возвращено', t.back) +
      pair('Осталось', t.remaining) +
      (t.recall ? pair('Запрошен возврат', t.recall) : '') +
      (sender && t.remaining
        ? op('Попросить вернуть', 'recall', { key: t.id }, num('qty', 'Шт'), (f) => ({ qty: +f.qty }))
        : '') +
      (recipient && t.remaining
        ? btn('Вернуть поставщику', () =>
            giveBack(
              data.positions.find((x) => x.id === t.position),
              false,
            ),
          )
        : '');
  return card(
    '<b>' +
      itemName(t) +
      ' · ' +
      states[t.state] +
      '</b><small>' +
      dateTime(t.at) +
      ' · ' +
      nameOf(t.owner) +
      ' → ' +
      shop(t.recipient, t.market) +
      ' · ' +
      t.market +
      '</small>' +
      pair('Запрошено / предложено / принято', [t.requested, t.offered, t.taken].join(' / ')) +
      (t.cost != null ? pair('Цена товара за шт', rub(t.cost)) : '') +
      controls,
  );
}
function transfers() {
  const rows = data.transfers
    .filter(
      (t) =>
        (!market || t.market === market || t.owner === me().id) &&
        (!scope || [t.owner, t.recipient].includes(scope)),
    )
    .reverse();
  const closed = (t) => !['pending', 'requested', 'accepted'].includes(t.state);
  return (
    title('Запросы и передачи') +
    stack(
      list(
        rows.filter((t) => !closed(t)),
        transferCard,
      ) +
        details(
          'Отменённые и отклонённые',
          list(rows.filter(closed), transferCard) +
            (lead() ? '' : op('Очистить отменённые', 'clear_closed', {})),
        ),
    )
  );
}
