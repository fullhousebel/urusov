let entryMode = '';
function loginField(label, personal = false) {
  return input(
    'login',
    label,
    'text',
    '',
    false,
    'autocomplete="username" autocapitalize="none" spellcheck="false" autocorrect="off"' +
      (personal ? ' minlength="6"' : ''),
  );
}
function passwordField(key, label, newPassword = false) {
  const id = 'secret-' + key;
  const toggle = bind((button) => {
    const field = button.previousElementSibling;
    const reveal = field.type === 'password';
    field.type = reveal ? 'text' : 'password';
    button.setAttribute('aria-pressed', String(reveal));
    button.setAttribute('aria-label', reveal ? 'Скрыть пароль' : 'Показать пароль');
    field.focus();
  });
  return `<div class="live-field secret-field"><label for="${id}">${label}</label>
    <div><input id="${id}" type="password" name="${key}" required autocomplete="${key === 'code' ? 'one-time-code' : newPassword ? 'new-password' : 'current-password'}" ${newPassword ? 'minlength="6" maxlength="128" pattern="[!-~]{6,128}" title="6–128 знаков: латинские буквы, цифры и спецсимволы, без пробелов" aria-describedby="password-rules"' : ''} autocapitalize="none" spellcheck="false" autocorrect="off">
    <button type="button" aria-label="Показать пароль" aria-pressed="false" aria-controls="${id}" data-act="${toggle}">${icon('Eye', 20)}</button></div></div>`;
}
function passwordPair() {
  return (
    '<small id="password-rules">6–128 знаков: латинские буквы, цифры и спецсимволы. Без пробелов.</small>' +
    passwordField('password', 'Новый пароль', true) +
    passwordField('repeat', 'Повтори пароль', true)
  );
}
function editCredentials(login) {
  sheet(
    login ? 'Смена логина' : 'Смена пароля',
    op(
      'Сохранить',
      'credentials',
      {},
      passwordField('currentPassword', document.documentElement.dataset.mirror ? 'Код входа или изменённый пароль зеркала' : 'Текущий пароль') +
        (login ? loginField('Новый логин · от 6 символов', true) : passwordPair()) +
        '<small>После сохранения остальные сеансы завершатся.</small>',
      (f) => f,
    ),
  );
}
// Public introduction. All examples below are static, fictional values, never cabinet data.
function publicOverview() {
  const examples = [
    ['Boxes', 'Физический остаток', 'Видно, сколько единиц конкретного товара действительно свободно на складе.', '120 в наличии · 12 в резерве · 108 свободно'],
    ['ScanLine', 'ФБС', 'От сборки до фактической передачи заказа в логистику. Возвраты учитываются отдельно.', 'Передано в логистику · 76 единиц'],
    ['Truck', 'ФБО', 'Заявка на подготовку и отправку товаров на склады маркетплейсов.', 'Заявка · 4 короба / 48 единиц'],
    ['PackageOpen', 'Приём товара', 'Приёмка с подтверждением фактического количества.', 'Принято · 120 единиц'],
    ['HandCoins', 'Расчёты за работу', 'Выполненные складские операции, тарифы и начисления.', '120 единиц × 30 ₽ = 3 600 ₽'],
  ];
  sheet('Как помогает УРУСОВ',
    '<p class="entry-demo-note">Демонстрация на условных данных. Реальные магазины недоступны без входа.</p>' +
    examples.map(([symbol, name, desc, value]) =>
      '<details class="entry-demo"><summary>' + icon(symbol, 21) + '<strong>' + name +
      '</strong>' + icon('ChevronDown', 17) + '</summary><p>' + desc +
      '</p><output>' + value + '</output></details>'
    ).join('') +
    '<small>Платформа ведёт работу конкретного склада. Она не заменяет личный кабинет продавца на маркетплейсе.</small>'
  );
}
function mirrorNotice() {
  const snapshot = document.documentElement.dataset.mirror;
  return snapshot
    ? '<div class="mirror-note" role="status"><strong>Закрытое зеркало · ' + dateTime(Number(snapshot)) +
      ' мск</strong><br>Новый снимок заменит все изменения</div>'
    : '';
}
function entry() {
  if (!data && document.documentElement.dataset.mirror)
    return '<main class="live">' + mirrorNotice() + title('Вход руководителя') +
      card('<p>Введи одноразовый код зеркала. Срок действия — 5 минут. Не вводи пароль основного сайта.</p>' +
        op('Войти', 'login', {}, passwordField('code', 'Одноразовый код'), (f) => f) +
        documentLink()) + '</main>';
  if (!data)
    return (
      '<main class="entry-public front-main">' +
      '<div class="entry-brand"><img src="media/emblem.png" alt="" width="56" height="56"><div><h1>УРУСОВ</h1><p>Платформа управления фулфилментом</p></div></div>' +
      '<section class="entry-hero" aria-label="О платформе">' +
        '<figure class="entry-photo"><img src="../photo-review/warehouse.webp" width="1222" height="423" alt="Стеллажи, товары и сотрудники за сборкой на складе"><figcaption>Складской процесс · иллюстрация</figcaption></figure>' +
        '<div class="entry-intro"><h2>Фулфилмент<br>под контролем</h2><p>Остатки, приём и отгрузки Ozon и Wildberries. Всё по вашему складу, без лишних звонков и бумаги.</p>' +
          '<div class="entry-flow" aria-label="Приём, остатки, отгрузка">' +
          icon('PackageOpen', 19) + '<span>Приём</span>' + icon('ChevronRight', 13) +
          icon('Boxes', 19) + '<span>Остатки</span>' + icon('ChevronRight', 13) +
          icon('Truck', 19) + '<span>Отгрузка</span></div></div>' +
      '</section>' +
      '<div class="entry-access">' +
        '<section class="entry-form"><h2>Ваш кабинет</h2>' +
          (!entryMode
            ? stack(cta(bind(() => { entryMode = 'existing'; render(); }), 'У меня есть кабинет', 'UserRound') +
              cta(bind(() => { entryMode = 'activate'; render(); }), 'Активировать кабинет', null, 'light'))
            : (entryMode === 'activate' ? '<h3>Активация нового кабинета</h3>' : '<h3>Вход в кабинет</h3>') +
              op(entryMode === 'activate' ? 'Продолжить' : 'Войти', 'login', {},
                loginField(entryMode === 'activate' ? 'Временный логин' : 'Логин') +
                passwordField('password', entryMode === 'activate' ? 'Временный пароль' : 'Пароль'), (f) => f) +
              (entryMode === 'activate' ? '<small>Данные для активации выдает руководитель.</small>' : '') +
              btn('Назад', () => { entryMode = ''; render(); })) +
          '</section>' +
        '<section class="entry-help"><h2>Как помогает УРУСОВ</h2><p>Посмотрите, как устроена работа склада, без входа в кабинет.</p>' +
          action(bind(publicOverview), icon('Play', 18) + 'Посмотреть демо' + arrow, 'entry-overview') +
        '</section>' +
      '</div><footer class="entry-footer">' + documentLink() + '</footer></main>'
    );
  const p = me().profile;
  const activation =
    loginField('Личный логин · от 6 символов', true) +
    '<small>Кириллица или латиница. Можно добавить цифры, точку, дефис или подчёркивание. Регистр важен только для пароля.</small>' +
    passwordPair() +
    input('surname', 'Фамилия', 'text', p.surname, false, 'autocomplete="family-name"') +
    input('name', 'Имя', 'text', p.name, false, 'autocomplete="given-name"') +
    input(
      'patronymic',
      'Отчество · необязательно',
      'text',
      p.patronymic,
      true,
      'autocomplete="additional-name"',
    ) +
    input('phone', 'Телефон с кодом страны', 'tel', p.phone, false, 'autocomplete="tel"') +
    input('email', 'Email · необязательно', 'email', p.email, true, 'autocomplete="email"');
  return (
    '<main>' +
    title(data.recovery ? 'Восстановление доступа' : 'Активация кабинета') +
    card(
      '<small>Одноразовый пароль уже использован. Заверши настройку в этом браузере.</small>' +
        op(
          data.recovery ? 'Сохранить пароль' : 'Активировать кабинет',
          'setup',
          {},
          data.recovery ? pair('Логин', safe(me().login)) + passwordPair() : activation,
          (f) => f,
        ) +
        documentLink() +
        logout(),
    ) +
    '</main>'
  );
}
function logout() {
  return btn('Выйти из аккаунта', () => sheet('Завершить сеанс?', op('Выйти', 'logout', {})));
}
function marketplaceMark(m) {
  const file = m === 'Ozon' ? 'ozon-mark.png' : 'wb-mark.png';
  return '<img class="market-mark" src="media/' + file + '" alt="' + safe(m) + '" width="48" height="48">';
}
function shellHeader() {
  const mark = '<span class="brand-lockup"><img src="media/emblem.png" alt="" width="46" height="46"><span class="brand-wordmark">УРУСОВ</span><span class="brand-mountains" aria-hidden="true"></span></span>';
  const top =
    '<div class="brand-bar">' +
    action('go:hub', mark, 'elbrus-link') +
    round('go:profile', 'UserRound', 'Профиль', 'account-shortcut') +
    '</div>';
  const inMarket = market && page !== 'hub';
  const mpControl = inMarket
    ? action('go:hub', marketplaceMark(market) + icon('ChevronDown', 14), 'context-button market-context')
    : '';
  const store = lead()
    ? scope
      ? shop(scope)
      : 'Все магазины'
    : safe(me().shops[market] || roleLabel(me()));
  return (
    '<header class="work-head">' +
    mirrorNotice() +
    top +
    '<div class="work-context">' +
    action('go:' + (factory() ? 'factory' : 'home'), 'Склад УРУСОВ', 'context-button') +
    mpControl +
    (inMarket ? action(lead() ? bind(pickShop) : 'go:profile', '<span>' + store + '</span>' + icon('ChevronDown', 13), 'context-store') : '') +
    '</div></header>'
  );
}
function pickShop() {
  sheet(
    'Магазин',
    [['', 'Все магазины'], ...opts(shops())]
      .map(([key, l]) => btn(safe(l), () => navigate('home', market, key)))
      .join(''),
  );
}
function hub(destination = 'home') {
  const intro = {
    home: 'Операции по выбранному маркетплейсу. Физический остаток склада общий.',
    jobs: 'Выбери площадку для поставок ФБО.',
    chats: 'Выбери площадку для чатов.',
  };
  return (
    title('Выбор площадки') +
    '<p class="hub-intro">' + intro[destination] + '</p>' +
    '<div class="market-tiles">' +
    choices().map((m) =>
      action(bind(() => navigate(destination, m, '')),
        marketplaceMark(m) +
        '<span class="market-tile-copy"><strong>' +
          (lead() ? 'Кабинеты площадки' : safe(me().shops[m] || 'Мой кабинет')) +
        '</strong><small>' + (m === market ? 'Текущая площадка' : 'Открыть кабинет') +
        '</small></span>' + arrow,
        'market-tile ' + (m === 'Ozon' ? 'market-ozon' : 'market-wb'),
      )
    ).join('') +
    '</div>' +
    '<div class="hub-foot">' + row('go:users', 'Users', 'Пользователи', 'Коллеги и магазины') + '</div>'
  );
}
const flags = {
  distribute: 'селлер Plus — передача своего товара',
  cost: 'Учёт стоимости товара',
  demand: 'Динамика спроса',
};
function createUser() {
  sheet(
    'Новый пользователь',
    op(
      'Создать пользователя',
      'invite',
      {},
      select('role', 'Роль', Object.entries(roles).filter(([id]) => !['lead', 'owner'].includes(id)), 'seller') +
        '<fieldset class="stack"><legend>Доступ к магазинам</legend>' +
        markets
          .map(
            (m) =>
              '<div class="store-choice">' +
              tick('use' + m, m) +
              input(
                'id' + m,
                m === 'Ozon' ? 'ID продавца Ozon · необязательно' : 'SID продавца WB · необязательно',
                'text',
                '',
                true,
                'autocomplete="off"',
              ) +
              '</div>',
          )
          .join('') +
        '</fieldset>' +
        '<small>Для селлера выбери хотя бы одну площадку. Для фабрики оставь обе выключенными. Название магазина появится после подключения API.</small>',
      (f) => ({
        role: f.role,
        markets: markets.filter((m) => f['use' + m]),
        storeIds: Object.fromEntries(
          markets.filter((m) => f['use' + m] && f['id' + m]?.trim()).map((m) => [m, f['id' + m].trim()]),
        ),
      }),
    ),
  );
}
async function copyIssued(button) {
  const field = button.closest('.issued-value');
  const login = el('#issued-login').textContent;
  const password = el('#issued-password').textContent;
  const text = field
    ? field.querySelector('code').textContent
    : `Логин: ${login}\nОдноразовый пароль: ${password}`;
  try {
    await navigator.clipboard.writeText(text);
    el('#copy-status').textContent = 'Скопировано';
  } catch {
    const selection = getSelection();
    selection.selectAllChildren(field?.querySelector('code') || el('#issued-values'));
    el('#copy-status').textContent = 'Скопируй выделенный текст через меню устройства';
  }
}
function issued(result) {
  const line = (id, label, value) =>
    `<div class="issued-value"><div><small>${label}</small><code id="issued-${id}">${safe(value)}</code></div>${round(bind(copyIssued), 'Copy', 'Скопировать ' + label.toLowerCase())}</div>`;
  sheet(
    'Данные для входа',
    '<div id="issued-values" class="stack">' +
      line('login', 'Логин', result.login) +
      line('password', 'Одноразовый пароль', result.temporary) +
      '</div>' +
      '<small>Передай лично. Пароль действует до первого входа, максимум 48 часов. После закрытия окна его нельзя посмотреть снова.</small>' +
      cta(bind(copyIssued), 'Скопировать оба', 'Copy') +
      '<small id="copy-status" role="status"></small>' +
      btn('Готово', () => dialog.close()),
  );
}
function shopSummary(p) {
  return Object.entries(p.shops)
    .map(
      ([m, name]) =>
        m + (p.storeIds?.[m] ? ' · ' + p.storeIds[m] : '') + (name ? ' · ' + name : ' · ожидает подключения'),
    )
    .join(' / ');
}
function permissions(p) {
  sheet(
    safe(display(p)),
    pair('Логин', safe(p.login)) +
      pair('Роль', roleLabel(p)) +
      (shopSummary(p) ? pair('Магазины', safe(shopSummary(p))) : '') +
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
            '<small>Текущий пароль перестанет работать. Все открытые сеансы пользователя завершатся.</small>' +
              op('Выдать одноразовый пароль', 'reset', { target: p.id }),
          )
        : ''),
  );
}
function directory() {
  const rows = data.people
    .map((p) => {
      const label = safe(display(p)) + ' · ' + roleLabel(p);
      const detail =
        safe(shopSummary(p)) + (p.enabled === 0 ? ' · доступ закрыт' : p.temporary ? ' · ожидает входа' : '');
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
                          : pair(['Свободно', 'В продаже', 'В резерве ФБС', 'Отложено', 'В заявках'][i], x[k]),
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
    title('Пользователи') +
    stack(
      (lead() ? btn('Создать пользователя', createUser) : '') +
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
                    ({
                      invite: 'Создание пользователя',
                      lead_recovery_enrolled: 'Зарегистрирован резервный код руководителя',
                      lead_recovery_issued: 'Выдан одноразовый доступ руководителю',
                      password_recovered: 'Пароль восстановлен',
                    }[j.action] || safe(j.action)) +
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
          pair('ФИО', safe([me().profile.surname, me().profile.name, me().profile.patronymic].filter(Boolean).join(' ') || display(me()))) +
          pair('Роль', roleLabel(me())) +
          (['seller', 'owner'].includes(me().role)
            ? '<small>Свой товар, заявки, отправки, отчёты и расчёты за работу склада.' +
              (me().flags.includes('distribute') ? ' Plus: передача своего товара другим селлерам.' : '') +
              (me().flags.includes('demand') ? ' Динамика спроса.' : '') +
              (me().flags.includes('cost') ? ' Учёт стоимости товара.' : '') + '</small>'
            : '') +
          pair('Телефон', safe(me().profile.phone || '—')) +
          (me().profile.email ? pair('Email', safe(me().profile.email)) : '') +
          (shopSummary(me()) ? pair('Магазины', safe(shopSummary(me()))) : ''),
      ) +
        card(
          pair('Логин', safe(me().login)) +
            btn('Сменить логин', () => editCredentials(true)) +
            btn('Сменить пароль', () => editCredentials(false)),
        ) +
        (!factory()
          ? panel(row('go:users', 'Users', 'Пользователи', 'Коллеги и магазины')) +
            (choices().length ? cta('go:hub', 'К выбору площадки') : '') +
            (!lead() ? card(sharing('stock') + sharing('free')) : '')
          : '') +
        (factory() ? cta('go:factory', 'Приём') : '') +
        logout() +
        details('Сеансы', op('Выйти на всех устройствах', 'revoke_sessions', {})) +
        card(installControl() + profileDocuments()),
    )
  );
}
