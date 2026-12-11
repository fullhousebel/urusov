import { accounts, markets, statuses, initial, sum, date, reserved, available, reserve, changeOrder } from './model.js';

const icons = {
  home: '<path d="m3 10 9-7 9 7v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 21v-7h6v7"/>',
  box: '<path d="m12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5m-9 5v8M7.5 5.5l9 5"/>',
  clipboard: '<rect x="5" y="5" width="14" height="16" rx="2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 12h6m-6 4h6"/>',
  chat: '<path d="M20 11.5a8.5 8.5 0 0 1-8.5 8.5H4l1.5-3.5a8.5 8.5 0 1 1 14.5-5z"/><path d="M8 11h7m-7 4h4"/>',
  pin: '<path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="2.5"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
  route: '<circle cx="6" cy="18" r="2"/><circle cx="18" cy="6" r="2"/><path d="M8 18h8a3 3 0 0 0 0-6H8a3 3 0 0 1 0-6h8"/>',
  truck: '<path d="M2 5h13v13H2zm13 4h4l3 4v5h-7"/><circle cx="6" cy="18" r="2" fill="white"/><circle cx="18" cy="18" r="2" fill="white"/>',
  scan: '<path d="M3 8V4h4m10 0h4v4m0 8v4h-4m-10 0H3v-4M7 8v8m3-8v8m4-8v8m3-8v8"/>',
  wallet: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M21 10h-6a2 2 0 0 0 0 4h6m-6-2h1"/>',
  shop: '<path d="M4 10v10h16V10M3 10l2-6h14l2 6zM9 20v-6h6v6"/>',
  users: '<circle cx="10" cy="8" r="3"/><path d="M4 20v-2a6 6 0 0 1 12 0v2m1-15a3 3 0 0 1 0 6m4 9v-2a6 6 0 0 0-3-5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  search: '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 5 5"/>',
  send: '<path d="m22 2-7 20-4-9-9-4zM22 2 11 13"/>',
};

const icon = (name, size = 22) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
const escape = value => String(value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
const fmt = new Intl.NumberFormat('ru-RU');
const money = amount => `${fmt.format(amount)} ₽`;
const main = document.querySelector('#main');
const dialog = document.querySelector('#dialog');
const toast = document.querySelector('#toast');
const storageKey = 'fulltaur:v1';
const read = () => {
  try { return JSON.parse(localStorage.getItem(storageKey)) || structuredClone(initial); }
  catch { return structuredClone(initial); }
};

let state = read();
const sessionKey = 'fulltaur:identity';
const clients = Object.keys(accounts).filter(id => id !== 'lead');
let identity = 'lead';
try {
  const saved = sessionStorage.getItem(sessionKey);
  if (saved === 'signed-out') identity = null;
  else if (Object.hasOwn(accounts, saved)) identity = saved;
} catch { /* Use the initial demo account. */ }
let account = identity;
let viewOnly = false;
const visibleClients = () => identity === 'lead' ? clients :
  clients.filter(id => id !== identity && state.grants?.[identity]?.includes(id));
let search = '';
let catalogQuery = '';
let catalogStatus = '';
let channelId = 'ozon';
let timer;
const tabs = { home: ['home', 'Главная'], stock: ['box', 'Склад'], fbo: [null, 'Поставки'], platforms: ['shop', 'Площадки'], chats: ['chat', 'Чаты'] };
const current = () => {
  const page = location.hash.slice(1);
  if (page === 'ozon') return 'platforms';
  return Object.hasOwn(tabs, page) ? page : 'home';
};
const owns = owner => account === 'lead' || owner === account;
const editable = () => Boolean(identity) && !viewOnly;
const products = () => state.products.filter(item => owns(item.owner) && item.market === state.market);
const orders = () => state.orders.filter(order => products().some(item => item.id === order.product));
const payments = () => state.payments.filter(payment => owns(payment.owner));

function notify(message) {
  toast.textContent = message;
  toast.classList.add('visible');
  clearTimeout(timer);
  timer = setTimeout(() => toast.classList.remove('visible'), 3200);
}

async function commit(update) {
  if (!editable()) return notify('Кабинет открыт для просмотра.');
  const save = () => {
    const next = read();
    next.market = state.market;
    update(next);
    localStorage.setItem(storageKey, JSON.stringify(next));
    state = next;
  };
  if (navigator.locks) await navigator.locks.request(storageKey, save);
  else save();
}

function avatar(id, size = '') {
  const profile = accounts[id];
  const image = state.avatars[id];
  return `<span class="avatar ${profile.tone} ${size}">${image ? `<img alt="" src="${escape(image)}">` : profile.initials}</span>`;
}

const button = (label, action, symbol, className = 'primary') => `<button class="${className}" data-action="${action}">${symbol ? icon(symbol, 18) : ''}${label}</button>`;
const empty = text => `<div class="empty">${escape(text)}</div>`;
const marketSwitch = () => `<div class="market-switch" aria-label="Маркетплейс">${Object.entries(markets).map(([id, name]) =>
  `<button class="${id}" data-action="market:${id}" aria-pressed="${state.market === id}"><span></span>${name}</button>`).join('')}</div>`;
const pageHead = (title, action = '') => `<div class="page-head"><div class="page-title"><h1>${title}</h1>${action}</div>${marketSwitch()}</div>`;
const statePill = status => `<span class="pill ${status}">${statuses[status]}</span>`;

const sectionTitle = title => `<h2 class="section-title">${title}</h2>`;

const cycleStages = {
  pickup: ['Вывоз', 'Забираем груз по указанному адресу: с производства, со склада или из другой точки. Привозим его на склад «УРУСОВ».'],
  intake: ['Приёмка', 'На складе пересчитываем товар и размещаем его на хранение. Свободный остаток виден в разделе «Склад».'],
  packing: ['Упаковка', 'Собираем, упаковываем и маркируем товар по требованиям Ozon или Wildberries.'],
  dispatch: ['Отгрузка', 'Передаём заказы в доставку по FBS или отвозим поставки на склад маркетплейса по FBO.'],
};
function welcome(action) {
  return `<section class="welcome welcome-compact"><div class="welcome-content">
    <h1>Фулфилмент для маркетплейсов</h1>
    ${action}</div></section>`;
}

function home() {
  const visible = account === identity ? visibleClients() : [];
  const pickupAction = button('Забрать груз', 'pickup', 'truck');
  return `${account === 'lead' ? welcome(pickupAction) : `<section class="welcome"><div class="welcome-content">
    <p class="welcome-context">${viewOnly ? 'Режим просмотра' : 'Кабинет'}</p><h1>${accounts[account].name}</h1>
    <p class="welcome-copy">Твои остатки, поставки и заявки в одном месте.</p>${pickupAction}</div></section>`}
    ${visible.length ? `<section class="cabinet-section">${sectionTitle(identity === 'lead' ? 'Рабочие кабинеты' : 'Кабинеты с доступом')}
    <div class="client-list">${visible.map(id => `<button class="client" data-action="account:${id}">${avatar(id)}<span><strong>${accounts[id].name}</strong><small>${accounts[id].role}</small></span>${icon('chevron', 17)}</button>`).join('')}</div></section>` : ''}`;
}

function stock() {
  const items = products();
  const total = sum(items.map(item => sum(Object.values(item.sizes))));
  const held = sum(items.map(item => reserved(state, item.id)));
  const dispatched = sum((state.fbs || []).filter(entry => items.some(item => item.id === entry.product)).map(entry => entry.qty));
  const balance = sum(payments().filter(item => !item.paid).map(item => item.amount));
  return `${pageHead('Склад КЧР', editable() ? button('Приход', 'movement:receipt', 'plus') : '')}
    <div class="stock-stats">
      <div class="card metric"><span>Свободно на складе</span><strong>${fmt.format(total - held)} шт.</strong></div>
      <a href="#fbo" class="card metric"><span>Отложено под FBO ${icon('chevron', 15)}</span><strong>${fmt.format(held)} шт.</strong><small>К поставкам</small></a>
      <div class="card metric"><span>Передано в доставку FBS</span><strong>${fmt.format(dispatched)} шт.</strong></div>
      <button data-action="finance" class="card metric"><span>Финансы и оплата ${icon('chevron', 15)}</span><strong class="balance">${money(balance)}</strong><small>К оплате · все площадки</small></button>
    </div>
    <div class="list-head">${sectionTitle('Остатки по моделям')}</div>
    <label class="search">${icon('search', 18)}<input id="stock-search" type="search" placeholder="Поиск по названию или SKU" aria-label="Поиск по товарам" value="${escape(search)}"></label>
    <div id="stock-list">${stockList()}</div>`;
}

function stockList() {
  const items = products().filter(item => [item.name, item.sku, accounts[item.owner].name].some(value =>
    value.toLowerCase().includes(search.trim().toLowerCase())));
  return items.map(item => {
    const held = reserved(state, item.id);
    return `<button class="card stock-row" data-action="sizes:${item.id}"><span class="tile blue">${icon('box', 20)}</span><span class="product"><strong>${escape(item.name)}</strong><small>${escape(item.sku)} · Резерв FBO: ${held} шт.</small></span>
      <span class="stock-count"><strong>${sum(Object.values(item.sizes)) - held} шт.</strong><small>Свободно</small></span>${icon('chevron', 16)}</button>`;
  }).join('') || empty('Товары не найдены.');
}

const marketplaceExamples = {
  mats: { option: 'M · графит', active: true, fbs: 30, fbo: 12 },
  clean: { option: '500 мл', active: true, fbs: 0, fbo: 27 },
  hood: { option: 'L · чёрный', active: false, fbs: 0, fbo: 0 },
  'mats-wb': { option: 'M · чёрный', active: true, fbs: 28, fbo: 14 },
  foam: { option: '500 мл', active: true, fbs: 16, fbo: 0 },
  shirt: { option: 'M', active: true, fbs: 0, fbo: 0 },
};

function catalog() {
  return `${pageHead('Товары на площадках')}<p class="hint catalog-note">Демо-данные. FBS и FBO — доступность товара на выбранной площадке.</p>
    <div class="catalog-filters">
      <label class="search">${icon('search', 18)}<input id="catalog-search" type="search" aria-label="Поиск по каталогу" placeholder="Модель или артикул" value="${escape(catalogQuery)}"></label>
      <select id="catalog-status" aria-label="Статус товара">${[['','Все статусы'],['live','В продаже'],['empty','Нет в наличии'],['hidden','Карточка скрыта']].map(([value,label]) =>
        `<option value="${value}" ${value === catalogStatus ? 'selected' : ''}>${label}</option>`).join('')}</select>
    </div><div id="catalog-list" class="catalog-list">${catalogList()}</div>`;
}

function catalogList() {
  const entries = state.products.filter(item => owns(item.owner) && item.market === state.market && marketplaceExamples[item.id]);
  const query = catalogQuery.trim().toLowerCase();
  return entries.filter(item => [item.name, item.sku, marketplaceExamples[item.id].option].some(value => value.toLowerCase().includes(query))).map(item => {
      const offer = marketplaceExamples[item.id];
      const status = !offer.active ? 'hidden' : offer.fbs > 0 || offer.fbo > 0 ? 'live' : 'empty';
      if (catalogStatus && catalogStatus !== status) return '';
      const label = { live: 'В продаже', empty: 'Нет в наличии', hidden: 'Карточка скрыта' }[status];
      return `<article class="card offer"><div class="offer-head"><div><strong>${escape(item.name)}</strong>
        <small>${escape(offer.option)} · ${escape(item.sku)} · ${accounts[item.owner].name}</small></div>
        <span class="pill ${status === 'live' ? 'shipped' : ''}">${label}</span></div>
        <dl><div><dt>FBS</dt><dd>${offer.fbs} шт.</dd></div><div><dt>FBO</dt><dd>${offer.fbo} шт.</dd></div></dl></article>`;
    }).join('') || empty('Товары не найдены.');
}

function fbo() {
  return `${pageHead('Поставки FBO', editable() ? button('Из остатков', 'reserve', 'plus') : '')}
    <div class="actions">${button('Журнал отгрузок', 'report', 'clipboard', 'secondary')}</div>
    <section class="card panel"><div class="list-head"><h2>Поставки · ${markets[state.market]}</h2></div>
    ${orders().map(order => {
      const product = state.products.find(item => item.id === order.product);
      return `<button class="card stock-row order-row" data-action="order:${order.id}"><span class="tile blue">${icon('clipboard', 20)}</span>
        <span class="product"><strong>№ ${order.id} · ${escape(order.destination)}</strong><small>${account === 'lead' ? accounts[product.owner].name + ' · ' : ''}${escape(product.name)} · ${escape(order.size)} · ${order.qty} шт.</small></span>
        ${statePill(order.status)}${icon('chevron', 16)}</button>`;
    }).join('') || empty('Поставок пока нет.')}</section>`;
}

function chats() {
  const entries = state.channelMessages?.[channelId] || [];
  return `<div class="market-switch" role="group" aria-label="Чаты по площадкам">${Object.entries(markets).map(([id, name]) =>
    `<button data-action="channel:${id}" aria-pressed="${id === channelId}">${name}</button>`).join('')}</div>
    <div class="conversation">
      <div class="messages" role="log" aria-label="Чат ${markets[channelId]}">${entries.map(entry =>
        `<div class="message ${entry.author === accounts[identity].name ? 'mine' : ''}"><small>${escape(entry.author)} · ${escape(entry.time)}</small><p>${escape(entry.body)}</p></div>`).join('') || empty('Сообщений пока нет.')}</div>
      ${editable() ? `<form id="message" class="compose"><input name="body" aria-label="Сообщение" placeholder="Написать сообщение…" maxlength="1500" required><button class="primary" aria-label="Отправить">${icon('send', 18)}</button></form>` : '<p class="readonly">Режим просмотра</p>'}</div>`;
}

function render() {
  const page = current();
  const theme = !identity || page === 'home' ? 'brand' :
    page === 'chats' ? channelId : state.market;
  document.documentElement.dataset.market = theme;
  document.documentElement.dataset.page = identity ? page : 'login';
  document.querySelector('.top').hidden = Boolean(identity) && page !== 'home';
  document.querySelector('meta[name="theme-color"]').content = theme === 'brand' ? '#0b241c' : '#f7efe5';
  document.querySelector('#work-flow').innerHTML = !identity || page === 'home' ? `
    <img class="process-art" src="./assets/process.webp" width="1100" height="367" alt="">
    <ol>${Object.entries(cycleStages).map(([id, [label]]) =>
      `<li><button type="button" class="cycle-stage" data-action="stage:${id}" aria-haspopup="dialog">${label}</button></li>`).join('')}</ol>` : '';
  document.querySelector('#showcase').innerHTML = identity && page === 'home' ?
    `<button class="shop" data-action="shop">${icon('shop', 17)}<strong>Витрина</strong><small>Появится позже</small>${icon('chevron', 14)}</button>` : '';
  if (!identity) {
    document.querySelector('#account').innerHTML = '';
    document.querySelector('#navigation').innerHTML = '';
    main.innerHTML = welcome(button('Войти в кабинет', 'begin-login', 'arrow'));
    return;
  }
  document.querySelector('#account').innerHTML = `<button class="account" data-action="account:${account}">${avatar(account)}<span><strong>${accounts[account].name}</strong><small>${viewOnly ? 'Просмотр' : accounts[account].role}</small></span>${icon('down', 15)}</button>`;
  document.querySelector('#navigation').innerHTML = Object.entries(tabs).map(([id, [symbol, title]]) =>
    `<a href="#${id}" ${id === page ? 'aria-current="page"' : ''}>${symbol ? icon(symbol, 21) : '<strong class="nav-fbo">ФБО</strong>'}<span>${title}</span></a>`).join('');
  main.innerHTML = { home, stock, fbo, platforms: catalog, chats }[page]();
  const messages = main.querySelector('.messages');
  if (messages) messages.scrollTop = messages.scrollHeight;
}

function modal(title, content, className = '') {
  dialog.className = className;
  dialog.innerHTML = `<div class="dialog-head"><h2 id="dialog-title">${title}</h2><button class="icon-button" data-action="close" aria-label="Закрыть">${icon('x')}</button></div>${content}<div id="form-error" class="form-error" role="alert"></div>`;
  if (!dialog.open) dialog.showModal();
}

function profile(id) {
  if (!identity || (id !== account && (account !== identity || !visibleClients().includes(id)))) return;
  const person = accounts[id];
  const ownProfile = id === identity;
  modal(`${person.name} · ${person.role}`, `<div class="profile">${avatar(id, 'large')}</div>
    ${ownProfile ? `<label class="file-label">Загрузить аватар<input type="file" id="avatar-input" accept="image/png,image/jpeg,image/webp"></label>
      ${identity === 'lead' ? button('Доступ к кабинетам', 'grants', 'users', 'secondary full') : ''}
      ${button('Выйти из кабинета', 'logout', null, 'secondary full')}`
    : id === account ? button('Вернуться в свой кабинет', 'own', 'arrow', 'secondary full')
    : `${identity === 'lead' ? loginForm(id) : ''}${button('Открыть для просмотра', `view:${id}`, null, 'secondary full')}`}`);
}

function loginForm(id) {
  return `<form id="login" ${id ? `data-id="${id}"` : ''}>
  ${id ? '' : '<label>Логин<input name="username" autocomplete="username" autocapitalize="off" required></label>'}
  <label>Демо-пароль<input type="password" name="password" required autocomplete="off"></label>
  ${id ? '<p class="hint">Для проверки используйте пароль <strong>2468</strong>.</p>' : ''}
  <button class="primary full">Войти в кабинет</button><div class="form-error" role="alert"></div></form>`;
}

function setAccount(id, readonly = false) {
  account = id;
  viewOnly = readonly;
  search = '';
  catalogQuery = '';
  catalogStatus = '';
  channelId = 'ozon';
  if (dialog.open) dialog.close();
  if (current() === 'home') render();
  else location.hash = 'home';
}

function signIn(id) {
  identity = id;
  try { sessionStorage.setItem(sessionKey, id || 'signed-out'); } catch { /* In-memory session. */ }
  setAccount(id);
}

function grants() {
  if (identity !== 'lead' || account !== identity) return;
  const options = clients.map(id => `<option value="${id}">${accounts[id].name}</option>`).join('');
  const existing = clients.flatMap(recipient => (state.grants?.[recipient] || []).map(target =>
    `<div class="finance-row"><div><strong>${accounts[recipient].name} → ${accounts[target].name}</strong><small>Только просмотр</small></div>
      ${button('Отозвать', `revoke:${recipient}:${target}`, null, 'secondary')}</div>`));
  modal('Доступ к кабинетам', `<form id="grant"><label>Кому открыть доступ<select name="recipient">${options}</select></label>
    <label>Какой кабинет открыть<select name="target">${options}</select></label><button class="primary full">Разрешить просмотр</button></form>
    ${existing.join('') || empty('Дополнительных доступов пока нет.')}`);
}

function sizes(id) {
  const product = products().find(item => item.id === id);
  if (!product) return;
  modal(escape(product.name), `<p class="hint">${escape(product.sku)} · ${accounts[product.owner].name}</p>
    <table><thead><tr><th>Размер</th><th>Свободно</th><th>В резерве</th></tr></thead><tbody>${Object.keys(product.sizes).map(size =>
      `<tr><th scope="row">${escape(size)}</th><td>${available(state, product, size)} шт.</td><td>${reserved(state, id, size)} шт.</td></tr>`).join('')}</tbody></table>
    ${editable() ? button('Добавить в поставку', `reserve:${id}`, 'plus', 'primary full') + button('Передать в доставку FBS', `movement:fbs:${id}`, 'truck', 'secondary full') : ''}`, 'sheet');
}

function movement(kind, selectedId) {
  const receipt = kind === 'receipt';
  const items = products().filter(item => (!selectedId || item.id === selectedId) &&
    (receipt || Object.keys(item.sizes).some(size => available(state, item, size) > 0)));
  const title = receipt ? 'Приход на склад' : 'Передача в доставку FBS';
  if (!items.length) return modal(title, empty('Нет товаров для этой операции.'));
  modal(title, `<form id="movement" data-kind="${kind}"><label>Товар<select name="product">${items.map(item =>
    `<option value="${item.id}" ${item.id === selectedId ? 'selected' : ''}>${escape(item.name)}</option>`).join('')}</select></label>
    <label>Размер<select name="size"></select></label><div class="hint" id="available"></div>
    <label>Количество, шт.<input name="qty" type="number" min="1" step="1" required></label>
    <button class="primary full">${receipt ? 'Принять на склад' : 'Подтвердить передачу'}</button></form>`, 'sheet');
  fillSizes();
}

function reserveForm(id) {
  if (!editable()) return;
  const items = products().filter(product => Object.keys(product.sizes).some(size => available(state, product, size) > 0));
  if (!items.length) return modal('Новая заявка FBO', empty('Нет свободного остатка для резервирования.'));
  modal('Новая заявка FBO', `<form id="reserve">
    <label>Товар · свободный остаток<select name="product">${items.map(item => {
      const free = sum(Object.keys(item.sizes).map(size => available(state, item, size)));
      const owner = account === 'lead' ? `${accounts[item.owner].name} · ` : '';
      return `<option value="${item.id}" ${item.id === id ? 'selected' : ''}>${escape(item.name)} · ${owner}${free} шт.</option>`;
    }).join('')}</select></label>
    <fieldset class="size-picker"><legend>Размер · свободно на складе</legend><div id="reserve-sizes"></div></fieldset>
    <div class="hint" id="available" aria-live="polite"></div>
    <label>Количество, шт.<input name="qty" type="number" min="1" step="1" value="1" required></label>
    <label>Пункт назначения<input name="destination" placeholder="Город или склад" maxlength="100" required></label>
    <button class="primary full">Отправить заявку и зарезервировать</button></form>`);
  fillSizes();
}

function fillSizes() {
  const form = dialog.querySelector('#reserve, #movement');
  const product = products().find(item => item.id === form.elements.product.value);
  const sizes = Object.keys(product.sizes);
  if (form.id === 'reserve') {
    const first = sizes.find(size => available(state, product, size) > 0);
    form.querySelector('#reserve-sizes').innerHTML = sizes.map(size => {
      const free = available(state, product, size);
      return `<label class="size-choice"><input type="radio" name="size" value="${escape(size)}"
        ${size === first ? 'checked' : ''} ${free ? '' : 'disabled'}>
        <span><strong>${escape(size)}</strong><small>${free} шт.</small></span></label>`;
    }).join('');
  } else {
    form.elements.size.innerHTML = sizes.filter(size => form.dataset.kind === 'receipt' || available(state, product, size) > 0)
      .map(size => `<option>${escape(size)}</option>`).join('');
  }
  showAvailable();
}

function showAvailable() {
  const form = dialog.querySelector('#reserve, #movement');
  const product = products().find(item => item.id === form.elements.product.value);
  const max = available(state, product, form.elements.size.value);
  if (form.dataset.kind !== 'receipt') form.elements.qty.max = max;
  form.querySelector('#available').textContent = `Свободно: ${max} шт.`;
}

function orderDetails(id) {
  const order = orders().find(item => item.id === id);
  if (!order) return;
  const product = state.products.find(item => item.id === order.product);
  modal(`Поставка № ${id}`, `<dl class="details"><dt>Статус</dt><dd>${statePill(order.status)}</dd><dt>Товар</dt><dd>${escape(product.name)} · ${escape(order.size)}</dd>
    <dt>Количество</dt><dd>${order.qty} шт.</dd><dt>Назначение</dt><dd>${escape(order.destination)}</dd><dt>Создана</dt><dd>${escape(order.created)}</dd>
    ${order.shipped ? `<dt>Дата отгрузки</dt><dd>${escape(order.shipped)}</dd>` : ''}</dl>
    ${editable() && order.status === 'reserved' ? `<div class="actions">${button('Отметить отгрузку', `shipped:${id}`, 'truck')}${button('Снять резерв', `canceled:${id}`, null, 'secondary')}</div>` : ''}`);
}

function finance() {
  modal('Финансы и оплаты', `<div class="finance-total"><span>К оплате</span><strong>${money(sum(payments().filter(item => !item.paid).map(item => item.amount)))}</strong></div>
    ${payments().map((item) => `<div class="finance-row"><div><strong>${escape(item.name)}</strong><small>${accounts[item.owner].name} · ${money(item.amount)}</small></div>
      ${item.paid ? '<span class="pill shipped">Оплачено</span>' : account === 'lead' && editable() ? button('Отметить оплату', `pay:${state.payments.indexOf(item)}`, null, 'secondary') : '<span class="pill reserved">К оплате</span>'}</div>`).join('') || empty('Начислений пока нет.')}`);
}

function pickup() {
  modal('Вывоз груза', `${editable() ? `<form id="pickup" class="pickup-form">${account === 'lead' ? `<label>Селлер<select name="owner">${Object.entries(accounts).filter(([id]) => id !== 'lead').map(([id, item]) =>
    `<option value="${id}">${item.name}</option>`).join('')}</select></label>` : ''}
    <label>Откуда забрать груз<input name="origin" maxlength="150" required placeholder="Например, Черкесск, ул. Ленина, 10"></label>
    <label>Груз и комментарий<textarea name="cargo" maxlength="400" required placeholder="Количество коробок, удобное время"></textarea></label>
    <button class="primary full">Отправить заявку на вывоз</button></form>` : ''}
    ${state.pickups.filter(item => owns(item.owner)).map(item => `<div class="finance-row"><div><strong>${escape(item.origin)}</strong><small>${accounts[item.owner].name} · ${escape(item.cargo)}</small></div><span class="pill reserved">Новая</span></div>`).join('') || empty('Заявок на вывоз пока нет.')}`);
}

function report() {
  const shipped = orders().filter(order => order.status === 'shipped');
  const months = [...new Set([date().slice(0, 7), ...shipped.map(order => order.shipped.slice(0, 7))])].sort().reverse();
  modal('Журнал отгрузок', `<label>Месяц<select id="report-month">${months.map(month => `<option value="${month}">${new Intl.DateTimeFormat('ru', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${month}-01T00:00:00Z`))}</option>`).join('')}</select></label><div id="report-list"></div>`);
  updateReport();
}

function updateReport() {
  const month = dialog.querySelector('#report-month').value;
  dialog.querySelector('#report-list').innerHTML = orders().filter(order => order.status === 'shipped' && order.shipped.startsWith(month))
    .map(order => `<div class="finance-row"><div><strong>№ ${order.id} · ${escape(order.destination)}</strong><small>${escape(order.shipped)}</small></div><strong>${order.qty} шт.</strong></div>`).join('') || empty('За этот месяц отгрузок нет.');
}

document.addEventListener('click', async event => {
  const target = event.target.closest('[data-action]');
  if (!target) return;
  const [action, id, productId] = target.dataset.action.split(':');
  try {
    switch (action) {
      case 'market':
        state.market = id;
        // The theme is available in read-only mode as well.
        try { localStorage.setItem('fulltaur:market', id); } catch { /* Session-only theme. */ }
        search = '';
        render();
        break;
      case 'account': profile(id); break;
      case 'stage': {
        const stage = cycleStages[id];
        if (stage) modal(stage[0], `<p class="cycle-explanation">${stage[1]}</p>`);
        break;
      }
      case 'begin-login':
        if (!identity) modal('Вход в «УРУСОВ»', loginForm());
        break;
      case 'own': setAccount(identity); break;
      case 'logout': signIn(null); break;
      case 'view':
        if (account === identity && visibleClients().includes(id)) setAccount(id, true);
        break;
      case 'grants': grants(); break;
      case 'revoke':
        if (identity !== 'lead' || account !== identity) return;
        await commit(next => { next.grants[id] = next.grants[id].filter(item => item !== productId); });
        grants();
        break;
      case 'sizes': sizes(id); break;
      case 'reserve': reserveForm(id); break;
      case 'movement': if (editable()) movement(id, productId); break;
      case 'order': orderDetails(id); break;
      case 'report': report(); break;
      case 'finance': finance(); break;
      case 'channel':
        if (current() === 'chats' && Object.hasOwn(markets, id)) {
          channelId = id;
          render();
          main.querySelector('[aria-pressed="true"]').focus();
        }
        break;
      case 'pickup': pickup(); break;
      case 'shop': modal('Витрина', '<p class="hint">Появится позже.</p>'); break;
      case 'close': dialog.close(); break;
      case 'shipped':
      case 'canceled':
        if (!editable() || !orders().some(order => order.id === id)) return;
        target.disabled = true;
        await commit(next => changeOrder(next, id, action));
        dialog.close();
        render();
        notify(action === 'shipped' ? 'Отгрузка учтена' : 'Товар возвращён в свободный остаток');
        break;
      case 'pay':
        if (account !== 'lead' || !editable()) return;
        target.disabled = true;
        await commit(next => { next.payments[Number(id)].paid = true; });
        render();
        finance();
        notify('Оплата отмечена');
        break;
    }
  } catch (error) {
    target.disabled = false;
    notify(error.message);
  }
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!['login', 'grant', 'reserve', 'movement', 'pickup', 'message'].includes(form.id)) return;
  event.preventDefault();
  const inputs = Object.fromEntries(new FormData(form));
  const submit = event.submitter || form.querySelector('button');
  submit.disabled = true;
  try {
    switch (form.id) {
      case 'login': {
        const id = form.dataset.id || inputs.username?.trim().toLowerCase();
        if (!Object.hasOwn(accounts, id) || inputs.password !== '2468' ||
            (form.dataset.id ? identity !== 'lead' || account !== identity : identity !== null)) {
          throw new Error('Проверьте логин и демо-пароль.');
        }
        signIn(id);
        return;
      }
      case 'grant': {
        if (identity !== 'lead' || account !== identity) return;
        const { recipient, target } = inputs;
        if (recipient === target || !clients.includes(recipient) || !clients.includes(target)) {
          throw new Error('Выберите два разных кабинета.');
        }
        await commit(next => {
          next.grants ||= {};
          next.grants[recipient] = [...new Set([...(next.grants[recipient] || []), target])];
        });
        grants();
        notify('Доступ выдан');
        break;
      }
      case 'reserve': {
        if (!editable() || !products().some(item => item.id === inputs.product)) return;
        await commit(next => reserve(next, { ...inputs, qty: Number(inputs.qty) }));
        dialog.close();
        if (current() === 'fbo') render();
        else location.hash = 'fbo';
        notify('Товар отложен под FBO');
        break;
      }
      case 'movement': {
        if (!editable() || !products().some(item => item.id === inputs.product)) return;
        const qty = Number(inputs.qty);
        const receipt = form.dataset.kind === 'receipt';
        await commit(next => {
          const item = next.products.find(product => product.id === inputs.product);
          const quantity = item.sizes[inputs.size];
          if (!Number.isSafeInteger(qty) || qty <= 0 || !Number.isSafeInteger(quantity + qty) ||
              (!receipt && qty > available(next, item, inputs.size))) throw new Error('Проверьте размер и количество.');
          item.sizes[inputs.size] += receipt ? qty : -qty;
          if (!receipt) (next.fbs ||= []).push({ product: item.id, size: inputs.size, qty, date: date() });
        });
        dialog.close();
        render();
        notify(receipt ? 'Приход учтён' : 'Передача FBS учтена');
        break;
      }
      case 'pickup': {
        if (!editable()) return;
        const origin = inputs.origin.trim();
        const cargo = inputs.cargo.trim();
        if (!origin || !cargo) throw new Error('Укажите адрес и описание груза.');
        await commit(next => next.pickups.unshift({ owner: account === 'lead' ? inputs.owner : account, origin, cargo, date: date() }));
        pickup();
        notify('Заявка на вывоз сохранена');
        break;
      }
      case 'message': {
        if (!editable() || !inputs.body.trim()) return;
        const entry = { body: inputs.body.trim(), author: accounts[account].name,
          time: new Date().toLocaleTimeString('ru', { hour: '2-digit', minute: '2-digit' }) };
        const channel = channelId;
        await commit(next => {
          next.channelMessages ||= {};
          (next.channelMessages[channel] ||= []).push(entry);
        });
        render();
        main.querySelector('[name="body"]').focus();
        break;
      }
    }
  } catch (error) {
    const box = form.querySelector('.form-error') || (dialog.open && dialog.querySelector('#form-error'));
    if (box) box.textContent = error.message;
    else notify(error.message);
  } finally {
    submit.disabled = false;
  }
});

document.addEventListener('input', event => {
  if (event.target.id === 'catalog-search') {
    catalogQuery = event.target.value;
    document.querySelector('#catalog-list').innerHTML = catalogList();
  }
  if (event.target.id === 'stock-search') {
    search = event.target.value;
    document.querySelector('#stock-list').innerHTML = stockList();
  }
});

document.addEventListener('change', async event => {
  const input = event.target;
  if (input.id === 'catalog-status') {
    catalogStatus = input.value;
    document.querySelector('#catalog-list').innerHTML = catalogList();
  }
  if (['reserve', 'movement'].includes(input.form?.id) && input.name === 'product') fillSizes();
  if (['reserve', 'movement'].includes(input.form?.id) && input.name === 'size') showAvailable();
  if (input.id === 'report-month') updateReport();
  if (input.id !== 'avatar-input' || !input.files.length || !editable()) return;
  const owner = account;
  const file = input.files[0];
  if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 12_000_000) {
    return notify('Выберите PNG, JPEG или WebP до 12 МБ.');
  }
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 192;
    const size = Math.min(image.naturalWidth, image.naturalHeight);
    canvas.getContext('2d').drawImage(image, (image.naturalWidth - size) / 2, (image.naturalHeight - size) / 2,
      size, size, 0, 0, 192, 192);
    if (owner !== account || !editable()) return;
    await commit(next => { next.avatars[owner] = canvas.toDataURL('image/jpeg', 0.85); });
    render();
    if (dialog.open && dialog.contains(input)) profile(owner);
    notify('Аватар сохранён');
  } catch {
    notify('Не удалось сохранить изображение.');
  } finally {
    URL.revokeObjectURL(url);
  }
});

function loadMarket() {
  try {
    const market = localStorage.getItem('fulltaur:market');
    if (Object.hasOwn(markets, market)) state.market = market;
  } catch { /* Default market remains available. */ }
}
window.addEventListener('storage', event => {
  if (event.key !== storageKey) return;
  state = read();
  loadMarket();
  if (viewOnly && !visibleClients().includes(account)) setAccount(identity);
  else render();
});
window.addEventListener('hashchange', () => {
  if (dialog.open) dialog.close();
  render();
  window.scrollTo(0, 0);
});
loadMarket();
render();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js').catch(console.warn);
