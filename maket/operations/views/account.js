function entry() {
  if (data?.pending) return gate();
  const login = op(
    'Войти',
    'login',
    {},
    input('login', 'Логин', 'text', '', false, 'autocomplete="username"') +
      input('password', 'Пароль', 'password', '', false, 'autocomplete="current-password"'),
    (f) => f,
  );
  if (!data)
    return (
      '<main>' +
      title('УРУСОВ') +
      card(
        login +
          '<small>Вход по приглашению руководителя. Если забыл пароль, попроси новый временный пароль.</small>' +
          documentLink(),
      ) +
      '</main>'
    );
  const p = me().profile,
    shops = Object.keys(me().shops);
  return (
    '<main>' +
    title('Настройка кабинета') +
    card(
      op(
        'Сохранить и войти',
        'setup',
        {},
        (me().temporary
          ? input(
              'password',
              'Новый пароль · от 12 символов',
              'password',
              '',
              false,
              'minlength="12" autocomplete="new-password"',
            )
          : '') +
          input('name', 'Имя', 'text', p.name) +
          input('surname', 'Фамилия', 'text', p.surname) +
          input('phone', 'Телефон с кодом страны без пробелов', 'tel', p.phone) +
          shops.map((m) => input(m, 'Магазин · ' + m, 'text', me().shops[m])).join('') +
          documentLink(),
        (f) => ({
          password: f.password || '',
          name: f.name,
          surname: f.surname,
          phone: f.phone,
          shops: Object.fromEntries(shops.map((m) => [m, f[m]])),
        }),
      ) + logout(),
    ) +
    '</main>'
  );
}
function logout() {
  return btn('Выйти из аккаунта', () => sheet('Завершить сеанс?', op('Выйти', 'logout', {})));
}
function shellHeader() {
  const mark = '<span class="elbrus-strip"><img src="media/header-reference.webp" alt="УРУСОВ"></span>';
  const top =
    '<div class="brand-bar">' +
    action('go:hub', mark, 'elbrus-link') +
    round('go:profile', 'UserRound', 'Профиль', 'account-shortcut') +
    '</div>';
  const mpControl = market
    ? action(
        'go:hub',
        '<span class="market m' +
          markets.indexOf(market) +
          '">' +
          market +
          '</span>' +
          icon('ChevronDown', 14),
        'context-button market-context',
      )
    : '';
  const store = lead()
    ? scope
      ? shop(scope)
      : 'Все магазины'
    : safe(me().shops[market] || roles[me().role]);
  return (
    '<header class="work-head">' +
    top +
    '<div class="work-context">' +
    action('go:' + (factory() ? 'factory' : 'home'), 'Склад УРУСОВ', 'context-button') +
    mpControl +
    action(lead() ? bind(pickShop) : 'go:profile', store + icon('ChevronDown', 13), 'context-store') +
    '</div></header>'
  );
}
function pickShop() {
  sheet(
    'Магазин',
    [['', 'Все магазины'], ...opts(shops())]
      .map(([key, l]) =>
        btn(safe(l), async () => {
          scope = key;
          await refresh('home');
        }),
      )
      .join(''),
  );
}
function hub() {
  return (
    title('Выбор площадки') +
    stack(
      choices()
        .map((m) =>
          btn(m + (me().shops[m] ? ' · ' + safe(me().shops[m]) : ''), async () => {
            market = m;
            scope = '';
            await refresh('home');
          }),
        )
        .join('') + cta('go:home', 'На главную'),
    )
  );
}
const flags = {
  distribute: 'Распределение своего товара',
  cost: 'Учёт стоимости товара',
  demand: 'Динамика спроса',
};
function invite() {
  sheet(
    'Пригласить',
    op(
      'Создать кабинет',
      'invite',
      {},
      input('login', 'Индивидуальный логин') +
        select('role', 'Роль', Object.entries(roles).slice(1)) +
        ['name', 'surname', 'phone']
          .map((k, i) => input(k, ['Имя', 'Фамилия', 'Телефон'][i], 'text', '', true))
          .join('') +
        '<small>Селлеру нужна хотя бы одна площадка. Для фабрики оставь обе выключенными.</small>' +
        markets
          .map((m) => tick('use' + m, m) + input(m, 'Магазин · можно заполнить при входе', 'text', '', true))
          .join(''),
      (f) => ({
        login: f.login,
        role: f.role,
        name: f.name,
        surname: f.surname,
        phone: f.phone,
        shops: Object.fromEntries(markets.filter((m) => f['use' + m]).map((m) => [m, f[m]])),
      }),
    ),
  );
}
function permissions(p) {
  sheet(
    safe(display(p)),
    pair('Логин', safe(p.login)) +
      pair('Роль', roles[p.role]) +
      pair('Телефон', safe(p.profile.phone || '—')) +
      op(
        'Сохранить права',
        'access',
        { target: p.id },
        tick('enabled', 'Доступ в кабинет', p.enabled) +
          (['seller', 'owner'].includes(p.role)
            ? Object.entries(flags)
                .map(([k, l]) => tick(k, l, p.flags.includes(k)))
                .join('')
            : ''),
        (f) => ({ enabled: !!f.enabled, flags: Object.keys(flags).filter((k) => f[k]) }),
      ) +
      (p.enabled
        ? details(
            'Завершить сеансы и сбросить пароль',
            op('Выдать новый временный пароль', 'reset', { target: p.id }),
          )
        : ''),
  );
}
function directory() {
  const rows = data.people
    .map((p) => {
      const label = safe(display(p)) + ' · ' + roles[p.role];
      const detail =
        safe(Object.values(p.shops).join(' · ')) +
        (p.enabled === 0 ? ' · доступ закрыт' : p.temporary ? ' · приглашён' : '');
      if (lead() && p.id !== me().id)
        return row(
          bind(() => permissions(p)),
          'UserRound',
          label,
          detail,
        );
      if (data.colleagues.includes(p.id))
        return row(
          bind(async () => {
            const r = await api('colleague/' + p.id);
            sheet(
              'Только просмотр · ' + safe(display(p)),
              list(r, (x) =>
                card(
                  itemName(x) +
                    ['free', 'listed', 'ordered', 'held', 'active']
                      .map((k, i) =>
                        x[k] === undefined
                          ? ''
                          : pair(['Свободно', 'В продаже', 'Заказано', 'Отложено', 'В заявках'][i], x[k]),
                      )
                      .join(''),
                ),
              ) + cta('close', 'Вернуться к себе'),
            );
          }),
          'Eye',
          label,
          detail + ' · Посмотреть',
        );
      return '<div class="live">' + label + '<small>' + detail + '</small></div>';
    })
    .join('');
  return (
    title('Люди') +
    stack(
      (lead() ? btn('Пригласить', invite) : '') +
        panel(rows) +
        (lead()
          ? card(
              details(
                'Журнал доступа',
                list(
                  data.journal,
                  (j) =>
                    '<small>' +
                    dateTime(j.stamp) +
                    ' · ' +
                    nameOf(j.uid) +
                    ' · ' +
                    safe(j.action) +
                    ' · ' +
                    nameOf(j.target) +
                    '<br>' +
                    safe(j.details) +
                    '</small>',
                ),
              ),
            )
          : ''),
    )
  );
}
function sharing(kind) {
  const g = data.grants.find((x) => x.scope === kind) || { viewers: [] };
  const others = data.people.filter((p) => p.id !== me().id && ['seller', 'owner'].includes(p.role));
  return details(
    kind === 'free' ? 'Показать свободный запас' : 'Показать занятый товар',
    op(
      'Сохранить просмотр',
      'share',
      { kind },
      tick('everyone', 'Всем коллегам', g.everyone) +
        others.map((p) => tick(p.id, safe(display(p)), g.viewers.includes(p.id))).join(''),
      (f) => ({ everyone: !!f.everyone, viewers: others.filter((p) => f[p.id]).map((p) => p.id) }),
    ),
  );
}
function profile() {
  return (
    title('Профиль') +
    stack(
      card(
        avatarControl() +
          pair('Имя', safe(display(me()))) +
          pair('Права', roles[me().role]) +
          pair('Телефон', safe(me().profile.phone)),
      ) +
        card(installControl() + documentLink()) +
        (!factory()
          ? panel(row('go:users', 'Users', 'Люди', 'Коллеги и магазины')) +
            cta('go:hub', 'К выбору площадки') +
            (!lead() ? card(sharing('stock') + sharing('free')) : '')
          : '') +
        card(
          details(
            'Обращения',
            list(
              data.feedback,
              (m) => '<p>' + nameOf(m.author) + ' · ' + dateTime(m.at) + '<br>' + safe(m.body) + '</p>',
            ) +
              op(
                'Отправить',
                'feedback',
                {},
                (lead()
                  ? select(
                      'target',
                      'Ответить',
                      opts(data.people.filter((p) => p.id !== me().id && p.enabled)),
                    )
                  : '') + input('body', 'Сообщение'),
                (f) => f,
              ),
          ),
        ) +
        (factory() ? cta('go:factory', 'Приём') : '') +
        logout() +
        details('Сеансы', op('Выйти на всех устройствах', 'revoke_sessions', {})),
    )
  );
}
