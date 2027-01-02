let conversationId = '';
const warning = '<small>Руководитель видит закрытую беседу, но не может писать в неё.</small>';

function newRoom() {
  const people = shops().filter((p) => p.id !== me().id);
  sheet(
    'Новая беседа',
    form(
      input('title', 'Название') +
        select('access', 'Доступ', [
          ['open', 'Все на площадке'],
          ['closed', 'Только выбранные'],
        ]) +
        '<fieldset class="members stack" hidden><legend>Участники</legend>' +
        warning +
        list(people, (p) => tick(p.id, safe(display(p))), 'Нет других участников') +
        '</fieldset>',
      'Создать',
      async (f, node) => {
        const members = f.access === 'closed' ? people.filter((p) => f[p.id]).map((p) => p.id) : [];
        if (f.access === 'closed' && !members.length) throw Error('Выбери участников');
        await send('room', { market, title: f.title, members }, node);
      },
    ),
  );
  const visibility = el('dialog select');
  visibility.onchange = () => {
    el('.members').hidden = visibility.value !== 'closed';
  };
}
function chats() {
  if (!market) return title('Чаты') + '<small>Нет подключённых площадок</small>';
  const rows = [
    { id: market, title: 'Общий чат · ' + market, members: [] },
    ...data.rooms.filter((r) => r.market === market),
  ];
  const current = rows.find((r) => r.id === conversationId);
  if (current) return conversation(current);
  conversationId = '';
  const latest = new Map(data.messages.map((m) => [m.channel, m]));
  return (
    title('Чаты') +
    stack(
      (lead() ? '' : cta(bind(newRoom), 'Новая беседа', 'Plus')) +
        panel(
          list(rows, (r) => {
            const last = latest.get(r.id);
            return row(
              bind(() => {
                conversationId = r.id;
                render();
                scrollTo(0, 0);
              }),
              r.members.length ? 'LockKeyhole' : 'MessagesSquare',
              safe(r.title),
              last
                ? nameOf(last.author) + ' · ' + safe(last.body.slice(0, 72))
                : r.members.length
                  ? 'Закрытая беседа'
                  : 'Открытая беседа',
            );
          }),
        ),
    )
  );
}
function messageLog(r) {
  const messages = data.messages.filter((m) => m.channel === r.id);
  return (
    (r.members.length
      ? details('Участники · ' + r.members.length, warning + r.members.map(nameOf).join(', '))
      : '') +
    list(
      messages,
      (m) =>
        '<article class="thread-message' +
        (m.author === me().id ? ' mine' : '') +
        '"><b>' +
        nameOf(m.author) +
        '</b><p>' +
        safe(m.body) +
        '</p><small>' +
        dateTime(m.at) +
        '</small></article>',
      'Здесь пока нет сообщений',
    )
  );
}
function conversation(r) {
  const readonly = lead() && r.members.length;
  const back = bind(() => {
    conversationId = '';
    render();
  });
  const status =
    (scope ? 'Руководитель · ' + safe(display(subject())) + ' · ' : '') +
    (r.members.length ? 'Закрытая беседа' : market);
  return (
    '<div class="thread-head">' +
    round(back, 'ArrowLeft', 'Назад к беседам') +
    '<div class="fill"><h1>' +
    safe(r.title) +
    '</h1><small>' +
    status +
    '</small></div>' +
    round(bind(refreshConversation), 'RotateCcw', 'Обновить сообщения') +
    '</div>' +
    '<div class="thread-log" role="log" aria-label="История сообщений">' +
    messageLog(r) +
    '</div>' +
    (readonly
      ? '<div class="thread-foot">' + warning + '</div>'
      : '<form class="thread-foot" data-submit="' +
        bind((f, n) => send('post', { channel: r.id, body: f.body }, n)) +
        '">' +
        '<textarea rows="2" name="body" aria-label="Сообщение" placeholder="Сообщение" maxlength="1500" required></textarea>' +
        '<button class="cta" aria-label="Отправить" type="submit">' +
        icon('Send') +
        '</button><small role="alert"></small></form>')
  );
}
async function refreshConversation() {
  const draft = el('.thread-foot textarea')?.value;
  await refresh();
  const field = el('.thread-foot textarea');
  if (field && draft) field.value = draft;
}
// Fetch fresh history without replacing drafts, changing scroll position or opening a new session.
setInterval(async () => {
  const previous = data;
  if (busy || document.hidden || !conversationId || page !== 'chats' || dialog.open) return;
  const thread = el('.thread-log');
  if (!thread) return;
  try {
    const next = await readScreen('chats', market, scope);
    if (busy || previous !== data || !thread.isConnected || dialog.open) return;
    if (
      !next.messages ||
      next.me.id !== me().id ||
      (conversationId !== market && !next.rooms.some((r) => r.id === conversationId))
    )
      return signedOut();
    const seen = new Set(previous.messages.map((m) => m.id));
    const incoming = next.messages.filter((m) => m.channel === conversationId && !seen.has(m.id));
    if (!incoming.length) return;
    const bottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 48;
    data.messages = next.messages;
    data.people = next.people;
    const prev = thread.scrollTop;
    thread.innerHTML = messageLog(
      next.rooms.find((r) => r.id === conversationId) || { id: market, members: [] },
    );
    thread.scrollTop = bottom ? thread.scrollHeight : prev;
  } catch {
    /* The refresh button retries without clearing the draft. */
  }
}, 12000);
