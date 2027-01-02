const intakeStages = {
  pending: 'Ожидает согласования',
  clarify: 'На уточнении',
  rejected: 'Отклонено',
  approval: 'Согласовать изменение',
  approved: 'Согласовано',
  processing: 'В обработке',
  ready: 'Готово к забору',
  pickup: 'Забор назначен',
  transit: 'В пути',
  received: 'Принято на склад',
};
const intakeActions = {
  pending: [
    ['approve', 'Согласовать'],
    ['clarify', 'Запросить уточнение'],
    ['reject', 'Отклонить'],
  ],
  clarify: [['revise', 'Отправить уточнение']],
  approval: [['agree', 'Согласовать изменение']],
  approved: [['start', 'Взять в работу']],
  processing: [['prepare', 'Готово к забору']],
  ready: [['pickup', 'Назначить забор']],
  pickup: [['load', 'Транспорт загружен']],
  transit: [['receive', 'Подтвердить приёмку']],
};
const intakeEvents = {
  approve: 'Заявка согласована',
  clarify: 'Запрошено уточнение',
  reject: 'Заявка отклонена',
  revise: 'Данные уточнены',
  agree: 'Изменения согласованы',
  start: 'Взято в работу',
  prepare: 'Готово к забору',
  pickup: 'Забор назначен',
  load: 'Транспорт загружен',
  receive: 'Принято на склад',
};
function intakeEvent(e) {
  const name = e.step === 'approve' && e.previous ? 'Предложены изменения' : intakeEvents[e.step];
  const info = [dateTime(e.at), e.window, e.note].filter(Boolean).map(safe).join(' · ');
  return '<div><b>' + (name || 'Изменение поставки') + '</b><small>' + info + '</small></div>';
}
function productFields(p = {}) {
  return (
    input('model', 'Модель', 'text', p.model) +
    input('sku', 'Артикул', 'text', p.sku) +
    input('size', 'Размер или вариант · если есть', 'text', p.size, true)
  );
}
function lineFields(l) {
  return (
    '<fieldset class="stack">' +
    productFields(l) +
    input('pieces', 'Шт · пусто до пересчёта', 'number', l.pieces ?? '', true, 'min="1"') +
    num('boxes', 'Короба', l.boxes || 0, 0) +
    '</fieldset>'
  );
}
function repeat(lines) {
  return (
    lines.map(lineFields).join('') +
    btn('Ещё позиция', (node) => node.insertAdjacentHTML('beforebegin', lineFields({})))
  );
}
function readLines(node) {
  return Array.from(node.querySelectorAll('fieldset'), (x) => {
    const f = Object.fromEntries(Array.from(x.querySelectorAll('input'), (i) => [i.name, i.value]));
    return { ...f, pieces: f.pieces ? +f.pieces : null, boxes: +f.boxes };
  });
}
function intakeForm() {
  const roleOpts = (role) => [
    ['', 'Без назначения'],
    ...opts(data.people.filter((p) => p.role === role && p.enabled !== 0)),
  ];
  const owners = data.people.filter((p) => ['owner', 'seller'].includes(p.role) && p.enabled !== 0);
  sheet(
    'Поставка с фабрики',
    op(
      'Заявить поставку',
      'intake',
      {},
      (scope
        ? pair('Владелец', safe(display(subject())))
        : lead()
          ? select('owner', 'Владелец', [['', 'Выбери селлера'], ...opts(owners)])
          : '') +
        input('date', 'Плановая дата', 'date', data.today) +
        select('approve', 'Согласование', roleOpts('approve'), '', true) +
        select('dispatch', 'Отправка', roleOpts('dispatch'), '', true) +
        repeat([{}]),
      (f, node) => ({
        owner: f.owner || subject().id,
        date: f.date,
        approve: f.approve || null,
        dispatch: f.dispatch || null,
        lines: readLines(node),
      }),
    ),
  );
}
function intakeDetail(b) {
  const role = {
    pending: 'approve',
    clarify: 'owner',
    approval: 'owner',
    approved: 'dispatch',
    processing: 'dispatch',
    pickup: 'dispatch',
  }[b.state];
  const buttons = lead() || b[role] === me().id ? intakeActions[b.state] || [] : [];
  const photo =
    lead() && b.state === 'transit'
      ? form(
          input('photo', 'Фото до 8 МБ', 'file', '', false, 'accept="image/png,image/jpeg,image/webp"'),
          'Добавить фото',
          async (f) => {
            await api('photo/' + b.id, f.photo);
            await refresh();
            const updated = data?.batches?.find((x) => x.id === b.id);
            if (updated) intakeDetail(updated);
          },
        )
      : '';
  sheet(
    intakeStages[b.state],
    list(b.lines, (l) =>
      card(
        itemName(l) +
          pair('Короба', l.boxes) +
          pair('Шт', l.pieces ?? 'До пересчёта') +
          (l.actual !== undefined
            ? pair('Принято', l.actual) + pair('Расхождение', l.difference ?? '—')
            : ''),
      ),
    ) +
      b.history.map(intakeEvent).join('') +
      b.photos
        .map((key) => '<div class="live"><img src="/api/photo/' + key + '" alt="Фото приёмки"></div>')
        .join('') +
      photo +
      buttons
        .map(([step, label]) => {
          const edit = ['approve', 'prepare', 'load', 'revise'].includes(step),
            receive = step === 'receive';
          return details(
            label,
            op(
              label,
              'advance',
              { key: b.id, step },
              (edit ? repeat(b.lines) : '') +
                (receive
                  ? b.lines.map((l, i) => num('n' + i, itemName(l) + ' · принято шт', '', 0)).join('')
                  : '') +
                (['prepare', 'pickup'].includes(step) ? input('window', 'Дата и время забора') : '') +
                input('note', 'Комментарий или причина расхождения', 'text', '', true),
              (f, node) => ({
                note: f.note,
                window: f.window || '',
                lines: edit ? readLines(node) : null,
                actual: receive ? b.lines.map((_, i) => +f['n' + i]) : null,
              }),
            ),
          );
        })
        .join(''),
  );
}
function intakes() {
  const show = (b) =>
    panel(
      row(
        bind(() => intakeDetail(b)),
        'Truck',
        b.date + ' · ' + intakeStages[b.state],
        (factory() ? '' : nameOf(b.owner) + ' · ') + b.lines.map(itemName).join(', '),
      ),
    );
  return (
    title('Приём с фабрики') +
    (factory() ? installBanner() : '') +
    stack(
      (factory() ? '' : btn('Новая поставка', intakeForm)) +
        data.batches.slice().reverse().map(show).join('') +
        historyList(show, data.batches.length ? '' : 'Пока нет записей'),
    )
  );
}
