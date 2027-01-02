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
      passwordField(
        'currentPassword',
        document.documentElement.dataset.mirror
          ? 'Код входа или изменённый пароль зеркала'
          : 'Текущий пароль',
      ) +
        (login ? loginField('Новый логин · от 6 символов', true) : passwordPair()) +
        '<small>После сохранения остальные сеансы завершатся.</small>',
      (f) => f,
    ),
  );
}
// Public introduction. All examples below are static, fictional values, never cabinet data.
function publicOverview() {
  const examples = [
    [
      'Boxes',
      'Физический остаток',
      'Видно, сколько единиц конкретного товара действительно свободно на складе.',
      '120 в наличии · 12 в резерве · 108 свободно',
    ],
    [
      'ScanLine',
      'ФБС',
      'От сборки до фактической передачи заказа в логистику. Возвраты учитываются отдельно.',
      'Передано в логистику · 76 единиц',
    ],
    [
      'Truck',
      'ФБО',
      'Заявка на подготовку и отправку товаров на склады маркетплейсов.',
      'Заявка · 4 короба / 48 единиц',
    ],
    [
      'PackageOpen',
      'Приём товара',
      'Приёмка с подтверждением фактического количества.',
      'Принято · 120 единиц',
    ],
    [
      'HandCoins',
      'Расчёты за работу',
      'Выполненные складские операции, тарифы и начисления.',
      '120 единиц × 30 ₽ = 3 600 ₽',
    ],
  ];
  sheet(
    'Как помогает УРУСОВ',
    '<p class="entry-demo-note">Демонстрация на условных данных. Реальные магазины недоступны без входа.</p>' +
      examples
        .map(
          ([symbol, name, desc, value]) =>
            '<details class="entry-demo"><summary>' +
            icon(symbol, 21) +
            '<strong>' +
            name +
            '</strong>' +
            icon('ChevronDown', 17) +
            '</summary><p>' +
            desc +
            '</p><output>' +
            value +
            '</output></details>',
        )
        .join('') +
      '<small>Платформа ведёт работу конкретного склада. Она не заменяет личный кабинет продавца на маркетплейсе.</small>',
  );
}
function mirrorNotice() {
  const snapshot = document.documentElement.dataset.mirror;
  return snapshot
    ? '<div class="mirror-note" role="status"><strong>Закрытое зеркало · ' +
        dateTime(Number(snapshot)) +
        ' мск</strong><br>Новый снимок заменит все изменения</div>'
    : '';
}
function entry() {
  if (!data && document.documentElement.dataset.mirror)
    return (
      '<main class="live">' +
      mirrorNotice() +
      title('Вход руководителя') +
      card(
        '<p>Введи одноразовый код зеркала. Срок действия — 5 минут. Не вводи пароль основного сайта.</p>' +
          op('Войти', 'login', {}, passwordField('code', 'Одноразовый код'), (f) => f) +
          documentLink(),
      ) +
      '</main>'
    );
  if (!data)
    return (
      '<main class="entry-public front-main">' +
      '<div class="entry-brand"><img src="media/emblem.png" alt="" width="56" height="56"><div><h1>УРУСОВ</h1><p>Платформа управления фулфилментом</p></div></div>' +
      '<section class="entry-hero" aria-label="О платформе">' +
      '<figure class="entry-photo"><img src="../photo-review/warehouse.webp" width="1222" height="423" alt="Стеллажи, товары и сотрудники за сборкой на складе"><figcaption>Складской процесс · иллюстрация</figcaption></figure>' +
      '<div class="entry-intro"><h2>Фулфилмент<br>под контролем</h2><p>Остатки, приём и отгрузки Ozon и Wildberries. Всё по вашему складу, без лишних звонков и бумаги.</p>' +
      '<div class="entry-flow" aria-label="Приём, остатки, отгрузка">' +
      icon('PackageOpen', 19) +
      '<span>Приём</span>' +
      icon('ChevronRight', 13) +
      icon('Boxes', 19) +
      '<span>Остатки</span>' +
      icon('ChevronRight', 13) +
      icon('Truck', 19) +
      '<span>Отгрузка</span></div></div>' +
      '</section>' +
      '<div class="entry-access">' +
      '<section class="entry-form"><h2>Ваш кабинет</h2>' +
      (!entryMode
        ? stack(
            cta(
              bind(() => {
                entryMode = 'existing';
                render();
              }),
              'У меня есть кабинет',
              'UserRound',
            ) +
              cta(
                bind(() => {
                  entryMode = 'activate';
                  render();
                }),
                'Активировать кабинет',
                null,
                'light',
              ),
          )
        : (entryMode === 'activate' ? '<h3>Активация нового кабинета</h3>' : '<h3>Вход в кабинет</h3>') +
          op(
            entryMode === 'activate' ? 'Продолжить' : 'Войти',
            'login',
            {},
            loginField(entryMode === 'activate' ? 'Временный логин' : 'Логин') +
              passwordField('password', entryMode === 'activate' ? 'Временный пароль' : 'Пароль'),
            (f) => f,
          ) +
          (entryMode === 'activate' ? '<small>Данные для активации выдает руководитель.</small>' : '') +
          btn('Назад', () => {
            entryMode = '';
            render();
          })) +
      '</section>' +
      '<section class="entry-help"><h2>Как помогает УРУСОВ</h2><p>Посмотрите, как устроена работа склада, без входа в кабинет.</p>' +
      action(bind(publicOverview), icon('Play', 18) + 'Посмотреть демо' + arrow, 'entry-overview') +
      '</section>' +
      '</div><footer class="entry-footer">' +
      documentLink() +
      '</footer></main>'
    );
  const p = me().profile;
  const activation =
    (p.surname ? '<h2>Проверь свои данные</h2>' : '') +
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
    input('email', 'Email · необязательно', 'email', p.email, true, 'autocomplete="email"') +
    loginField('Личный логин · от 6 символов', true) +
    '<small>Русские и латинские буквы, цифры, точка, дефис, подчёркивание.</small>' +
    passwordPair();
  return (
    '<main>' +
    title(data.recovery ? 'Восстановление доступа' : 'Активация кабинета') +
    card(
      '<small>Заверши настройку в этом браузере.</small>' +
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
  const logo =
    '<span class="brand-lockup"><img src="media/emblem.png" alt="" width="44" height="44"><span class="brand-wordmark">УРУСОВ</span><span class="brand-mountains" aria-hidden="true"></span></span>';
  const inMarket = market && page !== 'hub';
  const selectMarket = inMarket
    ? action('go:hub', marketplaceMark(market) + icon('ChevronDown', 15), 'context-button market-context')
    : '';
  const label = scope ? display(subject()) : 'Все селлеры';
  const context = lead()
    ? action(
        bind(pickShop),
        icon('Users', 17) + '<span>' + safe(label) + '</span>' + icon('ChevronDown', 14),
        'context-store' + (scope ? ' delegated' : ''),
      )
    : '<span class="shop-name">' + safe((inMarket && me().shops[market]) || display(me())) + '</span>';
  return (
    '<header class="work-head">' +
    mirrorNotice() +
    '<div class="brand-bar">' +
    action(factory() ? 'go:factory' : 'go:hub', logo, 'elbrus-link') +
    selectMarket +
    '</div>' +
    ((page === 'hub' || (!market && ['jobs', 'chats'].includes(page))) && !scope
      ? ''
      : '<div class="work-context">' +
        context +
        (scope
          ? action(bind(exitCabinet), icon('ArrowLeft', 15) + 'К себе', 'context-back')
          : '<span class="warehouse-label">Склад УРУСОВ</span>') +
        '</div>') +
    '</header>'
  );
}
function exitCabinet() {
  return navigate(market ? 'home' : 'hub', market, '');
}
function enterCabinet(p) {
  const available = Object.keys(p.shops);
  const selectedMarket = available.includes(market) ? market : '';
  return navigate(selectedMarket || !available.length ? 'home' : 'hub', selectedMarket, p.id);
}
function sortedSellers(people) {
  return people.filter(trader).sort((a, b) => display(a).localeCompare(display(b), 'ru'));
}
function sellerStatus(p) {
  if (!p.enabled) return 'Доступ закрыт';
  if ([1, 3].includes(p.temporary)) return 'Ждёт активации';
  if (p.temporary) return 'Восстановление';
  return 'Активирован';
}
function sellerRows(people, picker = false) {
  return list(
    people,
    (p) => {
      const subtitle = Object.entries(p.shops)
        .map(([m, name]) => (m === 'Wildberries' ? 'WB' : m) + (name ? ' · ' + name : ''))
        .join(' / ');
      const open = action(
        bind(() => (p.enabled ? enterCabinet(p) : permissions(p))),
        '<span class="seller-initial">' +
          safe(display(p)[0].toUpperCase()) +
          '</span><span class="fill"><b>' +
          safe(display(p)) +
          '</b><small>' +
          safe(subtitle || 'Без площадки') +
          '</small><small class="seller-meta">' +
          roleLabel(p) +
          ' · ' +
          sellerStatus(p) +
          '</small></span>' +
          arrow,
        'item seller-open',
      );
      return (
        '<div class="seller-row">' +
        open +
        (picker || !p.enabled
          ? ''
          : round(
              bind(() => permissions(p)),
              'Settings2',
              'Настройки · ' + safe(display(p)),
            )) +
        '</div>'
      );
    },
    'Пока нет селлеров',
  );
}
function sellerList(people, picker = false) {
  return (
    '<section class="seller-list">' +
    (people.length > 3
      ? input('findSeller', 'Поиск по ФИО или магазину', 'search', '', true, 'autocomplete="off"')
      : '') +
    panel(sellerRows(people, picker)) +
    '<small class="nothing" hidden>Никого не нашли</small></section>'
  );
}
document.addEventListener('input', (e) => {
  if (e.target.name !== 'findSeller') return;
  const container = e.target.closest('.seller-list');
  const term = e.target.value.trim().toLowerCase();
  for (const node of container.querySelectorAll('.seller-row'))
    node.hidden = !node.textContent.toLowerCase().includes(term);
  container.querySelector('.nothing').hidden = !!container.querySelector('.seller-row:not([hidden])');
});
async function pickShop() {
  const directory = await readScreen('users', '', '');
  if (directory.me?.id !== me().id || !directory.people) return refresh();
  sheet(
    'Переключить кабинет',
    btn('Все селлеры', exitCabinet) +
      sellerList(
        sortedSellers(directory.people).filter((p) => p.enabled),
        true,
      ),
  );
}
function hub(destination = 'home') {
  const intro = {
    home: 'Остаток склада общий для всех площадок.',
    jobs: 'Выбери площадку для поставок ФБО.',
    chats: 'Выбери площадку для чатов.',
  };
  return (
    title('Выбор площадки') +
    '<p class="hub-intro">' +
    intro[destination] +
    '</p>' +
    '<div class="market-tiles">' +
    choices()
      .map((m) =>
        action(
          bind(() => navigate(destination, m, scope)),
          marketplaceMark(m) +
            '<span class="market-tile-copy"><strong>' +
            m +
            '</strong><small>' +
            safe(subject().shops[m] || 'Открыть кабинет') +
            '</small></span>' +
            arrow,
          'market-tile ' + (m === 'Ozon' ? 'market-ozon' : 'market-wb'),
        ),
      )
      .join('') +
    '</div><div class="hub-foot">' +
    (scope
      ? row('go:profile', 'Settings2', 'Настройки селлера', safe(display(subject())))
      : row(
          'go:users',
          'Users',
          lead() ? 'Селлеры' : 'Пользователи',
          lead() ? 'Кабинеты и доступ' : 'Коллеги',
        )) +
    '</div>'
  );
}
function createUser() {
  const identity =
    input('surname', 'Фамилия') +
    input('name', 'Имя') +
    input('patronymic', 'Отчество · необязательно', 'text', '', true) +
    input('phone', 'Телефон с кодом страны', 'tel', '', false, 'autocomplete="off"');
  sheet(
    'Новый кабинет',
    op(
      'Создать пользователя',
      'invite',
      {},
      select(
        'role',
        'Роль',
        Object.entries(roles).filter(([id]) => !['lead', 'owner'].includes(id)),
        'seller',
      ) +
        '<section class="seller-fields stack">' +
        identity +
        '<h3>Магазины</h3>' +
        markets
          .map(
            (m) =>
              '<div class="store-choice">' +
              tick('use' + m, m) +
              '<fieldset disabled hidden>' +
              input('store' + m, 'Название магазина') +
              input(
                'id' + m,
                m === 'Ozon' ? 'Client ID · необязательно' : 'SID · необязательно',
                'text',
                '',
                true,
                'autocomplete="off"',
              ) +
              '</fieldset></div>',
          )
          .join('') +
        '</section>',
      (f) => {
        const chosen = markets.filter((m) => f['use' + m]);
        if (f.role !== 'seller') return { role: f.role, markets: [] };
        if (!chosen.length) throw Error('Выбери площадку');
        return {
          role: f.role,
          markets: chosen,
          identity: Object.fromEntries(['surname', 'name', 'patronymic', 'phone'].map((k) => [k, f[k]])),
          storeNames: Object.fromEntries(chosen.map((m) => [m, f['store' + m]])),
          storeIds: Object.fromEntries(
            chosen.filter((m) => f['id' + m].trim()).map((m) => [m, f['id' + m].trim()]),
          ),
        };
      },
    ),
  );
  const fields = el('dialog .seller-fields');
  const toggle = () => {
    fields.hidden = el('dialog [name=role]').value !== 'seller';
    fields.querySelectorAll('input').forEach((n) => (n.disabled = fields.hidden));
    fields.querySelectorAll('.store-choice').forEach((n) => {
      const field = n.querySelector('fieldset');
      field.hidden = field.disabled = fields.hidden || !n.querySelector('input').checked;
    });
  };
  el('dialog form').onchange = toggle;
  toggle();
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
    .map(([m, name]) => m + (p.storeIds?.[m] ? ' · ' + p.storeIds[m] : '') + (name ? ' · ' + name : ''))
    .join(' / ');
}
function settingsForm(p) {
  const links = Object.entries(p.shops)
    .map(([m, name]) => {
      const id = p.storeIds?.[m];
      const verified = p.profile.apiMarkets?.includes(m);
      return (
        '<fieldset class="stack"><legend>' +
        m +
        '</legend><b>' +
        safe(name || 'Без названия') +
        '</b><small>' +
        (verified
          ? 'Профиль подтверждён через API'
          : id
            ? 'ID привязан · профиль не проверен'
            : 'ID не указан') +
        '</small>' +
        (id
          ? pair(m === 'Ozon' ? 'Client ID' : 'SID', safe(id))
          : input(
              'bind' + m,
              m === 'Ozon' ? 'Client ID продавца' : 'SID продавца',
              'text',
              '',
              true,
              'autocomplete="off"',
            )) +
        '</fieldset>'
      );
    })
    .join('');
  return op(
    'Сохранить настройки',
    'cabinet_settings',
    { target: p.id, expected: p.revision },
    select(
      'level',
      'Уровень',
      [
        ['seller', 'Селлер'],
        ['Plus', 'Plus'],
        ['Pro', 'Pro'],
        ['Ultra', 'Ultra'],
      ],
      levelOf(p),
    ) +
      input(
        'title',
        'Звание · необязательно',
        'text',
        p.profile.title,
        true,
        'maxlength="48" placeholder="Например, Амбассадор"',
      ) +
      (links
        ? '<h3>Подключение API</h3>' +
          links +
          '<small>Привязка ID постоянная. Ключ подключается отдельно на сервере. Не вводи его здесь.</small>'
        : ''),
    (f) => ({
      level: f.level,
      title: f.title,
      storeIds: Object.fromEntries(
        markets.filter((m) => f['bind' + m]?.trim()).map((m) => [m, f['bind' + m].trim()]),
      ),
    }),
  );
}
function permissions(p) {
  sheet(
    safe(display(p)),
    pair('Логин', safe(p.login)) +
      pair('Состояние', sellerStatus(p)) +
      pair('Телефон', safe(p.profile.phone || '—')) +
      (trader(p) && p.enabled ? settingsForm(p) : '') +
      details(
        'Доступ в кабинет',
        op(p.enabled ? 'Закрыть доступ' : 'Восстановить доступ', 'access', {
          target: p.id,
          enabled: !p.enabled,
          flags: p.flags,
          expected: p.revision,
        }),
      ) +
      (p.enabled
        ? details(
            'Завершить сеансы и сбросить пароль',
            '<small>Все открытые сеансы завершатся. Прежний пароль перестанет работать.</small>' +
              op('Выдать одноразовый пароль', 'reset', { target: p.id }),
          )
        : ''),
  );
}
function directory() {
  if (lead()) {
    const sellers = sortedSellers(data.people);
    const staff = data.people.filter((p) => ['approve', 'dispatch'].includes(p.role));
    return (
      title('Селлеры') +
      stack(
        cta(bind(createUser), 'Создать пользователя', 'UserRoundPlus') +
          sellerList(sellers) +
          (staff.length
            ? details(
                'Команда фабрики · ' + staff.length,
                list(staff, (p) =>
                  row(
                    bind(() => permissions(p)),
                    'Factory',
                    safe(display(p)),
                    roleLabel(p),
                  ),
                ),
              )
            : ''),
      )
    );
  }
  const rows = data.people
    .filter((p) => p.id !== me().id && trader(p))
    .map((p) => {
      const label = safe(display(p));
      if (data.colleagues.includes(p.id))
        return row(
          bind(async () => {
            const r = await api('colleague/' + p.id);
            sheet(
              'Только просмотр · ' + label,
              list(r, (x) =>
                card(
                  itemName(x) +
                    ['free', 'listed', 'ordered', 'held', 'active']
                      .map((k, i) =>
                        x[k] === undefined
                          ? ''
                          : pair(
                              ['Свободно', 'В продаже', 'В резерве ФБС', 'Отложено', 'В заявках'][i],
                              x[k],
                            ),
                      )
                      .join(''),
                ),
              ) + cta('close', 'Вернуться к себе'),
            );
          }),
          'Eye',
          label,
          safe(shopSummary(p)) + ' · Посмотреть',
        );
      return '<div class="live">' + label + '<small>' + safe(shopSummary(p)) + '</small></div>';
    })
    .join('');
  return title('Пользователи') + panel(rows || '<div class="live">Пока нет коллег</div>');
}
async function accessLog() {
  const result = await readScreen('users', '', '');
  if (result.me?.id !== me().id || !result.journal) return refresh();
  const person = (id) => safe(display(result.people.find((p) => p.id === id)));
  const captions = {
    invite: 'Создание кабинета',
    access: 'Доступ',
    cabinet_settings: 'Настройки селлера',
    reset: 'Новый временный пароль',
    share: 'Доступ коллег',
    revoke_sessions: 'Завершение сеансов',
    setup: 'Активация',
    login_changed: 'Смена логина',
    password_changed: 'Смена пароля',
    password_recovered: 'Восстановление пароля',
    lead_recovery_enrolled: 'Регистрация резервного кода',
    lead_recovery_issued: 'Одноразовый доступ руководителя',
  };
  sheet(
    'Журнал доступа',
    list(result.journal, (j) =>
      card(
        '<b>' +
          safe(captions[j.action] || j.action) +
          '</b><small>' +
          dateTime(j.stamp) +
          ' · ' +
          person(j.uid) +
          (j.target && j.target !== j.uid ? ' → ' + person(j.target) : '') +
          '</small>',
      ),
    ),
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
  const p = subject();
  const person = card(
    (scope ? '' : avatarControl()) +
      pair('ФИО', safe(display(p))) +
      pair('Телефон', safe(p.profile.phone || '—')) +
      (p.profile.email ? pair('Email', safe(p.profile.email)) : '') +
      pair('Статус', roleLabel(p)) +
      (p.flags.includes('distribute')
        ? '<small>Доступна передача своего товара другим селлерам.</small>'
        : '') +
      (shopSummary(p) ? pair('Магазины', safe(shopSummary(p))) : ''),
  );
  if (scope)
    return (
      title('Профиль селлера') +
      stack(
        person +
          panel(row(bind(pickShop), 'Users', 'Переключить кабинет', 'Все селлеры')) +
          card(settingsForm(p)),
      )
    );
  return (
    title('Профиль') +
    stack(
      person +
        (lead()
          ? panel(
              row(bind(pickShop), 'Users', 'Переключить кабинет', 'Работа со складом селлера') +
                row('go:users', 'Settings2', 'Селлеры', 'Уровни, магазины и доступ'),
            )
          : '') +
        card(
          group('Настройки') +
            pair('Логин', safe(me().login)) +
            btn('Сменить логин', () => editCredentials(true)) +
            btn('Сменить пароль', () => editCredentials(false)) +
            (!factory() && !lead() ? sharing('stock') + sharing('free') : '') +
            (lead() ? btn('Журнал доступа', accessLog) : '') +
            details('Сеансы', op('Выйти на всех устройствах', 'revoke_sessions', {})),
        ) +
        logout() +
        card(installControl() + profileDocuments()),
    )
  );
}
