const warning =
  '<small>В закрытой беседе руководитель склада может читать сообщения, но не может писать.</small>';
function chats() {
  if (!market) return title('Чаты') + '<small>Нет подключённых площадок</small>';
  const people = shops().filter((p) => p.id !== me().id);
  const create = lead()
    ? ''
    : details(
        'Новая беседа',
        op(
          'Создать',
          'room',
          { market },
          input('title', 'Название') +
            select('access', 'Доступ', [
              ['open', 'Все на площадке'],
              ['closed', 'Только выбранные'],
            ]) +
            warning +
            people.map((p) => tick(p.id, shop(p.id))).join(''),
          (f) => {
            const members = people.filter((p) => f[p.id]).map((p) => p.id);
            if (f.access === 'closed' && !members.length) throw Error('Выбери участников');
            return { title: f.title, members: f.access === 'closed' ? members : [] };
          },
        ),
      );
  const rows = [
    { id: market, title: 'Общий чат · ' + market, members: [] },
    ...data.rooms.filter((r) => r.market === market),
  ];
  return (
    title('Чаты') +
    stack(
      create +
        list(rows, (r) =>
          panel(
            row(
              bind(() => conversation(r)),
              'MessagesSquare',
              safe(r.title),
              r.members.length ? 'Закрытая беседа' : 'Открытая беседа',
            ),
          ),
        ),
    )
  );
}
function conversation(r) {
  const messages = data.messages.filter((m) => m.channel === r.id);
  sheet(
    safe(r.title),
    (r.members.length ? warning + '<small>' + r.members.map(nameOf).join(', ') + '</small>' : '') +
      list(messages, (m) =>
        card('<small>' + nameOf(m.author) + ' · ' + dateTime(m.at) + '</small>' + safe(m.body)),
      ) +
      (lead() && r.members.length
        ? ''
        : form(input('body', 'Сообщение'), 'Отправить', async (f, n) => {
            await send('post', { channel: r.id, body: f.body }, n);
            conversation(r);
          })) +
      btn('Обновить', async () => {
        await refresh();
        if (r.id === market || data.rooms.some((x) => x.id === r.id)) conversation(r);
      }),
  );
  const body = el('.sheet-body');
  body.scrollTop = body.scrollHeight;
}
