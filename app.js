import { accounts, markets, statuses, initial, sum, date, reserved, available, reserve, changeOrder, orderSteps } from './model.js?v=31';
import { trades, tradeEvents, ownGoods, giveGoods, involved, returnGoods, recordTradeEvent,
  recordTradePayment, tradeReceiptLimit, recordTradeReceipt, tradeAmount } from './trade.js?v=31';

const carton = (x, y, marked = false) => `<g transform="translate(${x} ${y})" stroke-width="1.05">
  <path d="M0 2.8 5 0l5 2.8L5 5.6z" fill="currentColor" fill-opacity=".12"/>
  <path d="M0 2.8 5 5.6v5L0 7.8z" fill="currentColor" fill-opacity=".22"/>
  <path d="m5 5.6 5-2.8v5l-5 2.8z" fill="currentColor" fill-opacity=".42"/>
  ${marked ? '<path d="m6.3 7.7 1.25-2 1.25.65m-1.25-.65v2.55" stroke-width="1.15"/>' : ''}
</g>`;

const icons = {
  home: '<path d="M3.3 10.4 11 4l7.8 6.4V21H3.3z" fill="currentColor" fill-opacity=".12"/><path d="m18.8 10.4 2.2-1.5v10.5L18.8 21z" fill="currentColor" fill-opacity=".4"/><path d="M1.5 11.6 11 3.5l4.8 1.2 6.9 5.8-3.1 2.3L11 5.6l-8.3 7z" fill="currentColor" fill-opacity=".3"/><path d="M6.5 21v-6h3.2v6m4.2-7.5h2.3v2.7h-2.3z" stroke-width="1.35"/>',
  boxes: `${carton(1, 11)}${carton(13, 11)}${carton(7, 2, true)}`,
  marketplace: '<path d="M4.6 11.3h13V21h-13z" fill="currentColor" fill-opacity=".14"/><path d="m17.6 11.3 2.8-1.7v9.8L17.6 21z" fill="currentColor" fill-opacity=".38"/><path d="M2.4 10.6 5.6 5h12.6l3.2 5.6v1.3a2.1 2.1 0 0 1-4.2 0 2.1 2.1 0 0 1-4.2 0 2.1 2.1 0 0 1-4.2 0 2.1 2.1 0 0 1-4.2 0l-2.2-.5z" fill="currentColor" fill-opacity=".2"/><path d="M8.8 5 7.2 10.5m5-5.5v5.5m2.8-5.5 1.6 5.5M7 21v-4h3.1v4m3-4h2.2" stroke-width="1.25"/>',
  box: '<path d="m12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5m-9 5v8M7.5 5.5l9 5"/>',
  clipboard: '<rect x="5" y="5" width="14" height="16" rx="2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 12h6m-6 4h6"/>',
  chat: '<path d="M10 7.3h7a4 4 0 0 1 4 4v3.8l1.5 3.2-4-.7H10z" fill="currentColor" fill-opacity=".32"/><path d="M6.4 4.1h7.5a4.6 4.6 0 0 1 4.6 4.6v2.6a4.6 4.6 0 0 1-4.6 4.6H7l-4.6 2 .8-4a4.7 4.7 0 0 1-1.4-3.3V8.7a4.6 4.6 0 0 1 4.6-4.6z" fill="var(--paper)"/><path d="M6.1 8.7h7.8m-7.8 3.1H11" stroke-width="1.25"/>',
  pin: '<path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="2.5"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
  route: '<circle cx="6" cy="18" r="2"/><circle cx="18" cy="6" r="2"/><path d="M8 18h8a3 3 0 0 0 0-6H8a3 3 0 0 1 0-6h8"/>',
  truck: '<path d="M4 17H2.5V5.5h12v5H18l3.5 4V17H20m-5.5-6.5V17H9m5.5 0h1"/><circle cx="6.5" cy="17.5" r="2.4"/><circle cx="17.7" cy="17.5" r="2.4"/>',
  delivery: '<path d="M2.3 5h11.8v9.9H2.3z" fill="currentColor" fill-opacity=".17"/><path d="m2.3 5 2.4-1.6h11.8L14.1 5z" fill="currentColor" fill-opacity=".35" stroke-width="1.2"/><path d="M14.1 9.5h4.2l3.3 3.8v3.9h-2.1m-5.4-7.7v7.7m0 0h1m-5.7 0h4.7M4.7 17.2H2.3v-2.3" stroke-width="1.45"/><path d="M15.9 10.8h1.7l1.8 2.1h-3.5z" fill="currentColor" fill-opacity=".35" stroke-width=".8"/><circle cx="7" cy="17.5" r="2.2" fill="var(--paper)"/><circle cx="17.3" cy="17.5" r="2.2" fill="var(--paper)"/>',
  scan: '<path d="M3 8V4h4m10 0h4v4m0 8v4h-4m-10 0H3v-4M7 8v8m3-8v8m4-8v8m3-8v8"/>',
  wallet: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M21 10h-6a2 2 0 0 0 0 4h6m-6-2h1"/>',
  basket: '<path d="M2.5 10h19M4 10l2 10h12l2-10M7 10l3-6m7 6-3-6m-4.5 9 .5 4m4.5-4-.5 4"/>',
  users: '<circle cx="10" cy="8" r="3"/><path d="M4 20v-2a6 6 0 0 1 12 0v2m1-15a3 3 0 0 1 0 6m4 9v-2a6 6 0 0 0-3-5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  search: '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 5 5"/>',
  send: '<path d="m22 2-7 20-4-9-9-4zM22 2 11 13"/>',
};

const icon = (name, size = 22) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
const escape = value => String(value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
const fmt = new Intl.NumberFormat('ru-RU');
const money = amount => `${fmt.format(amount)} руб.`;
const main = document.querySelector('#main');
const dialog = document.querySelector('#dialog');
const toast = document.querySelector('#toast');
const storageKey = 'fulltaur:v1';
const read = () => {
  try { return JSON.parse(localStorage.getItem(storageKey)) || structuredClone(initial); }
  catch { return structuredClone(initial); }
};

let state = read();
const sessionKey = 'urusov-photo:identity';
const clients = Object.keys(accounts).filter(id => !['lead', 'factory'].includes(id));
const isFactory = () => identity === 'factory';
let identity = null;
try {
  const saved = sessionStorage.getItem(sessionKey);
  if (saved === 'signed-out') identity = null;
  else if (Object.hasOwn(accounts, saved)) identity = saved;
} catch { /* Use the initial demo account. */ }
let account = identity;
let viewOnly = false;
const sharedCabinet = (owner, viewer) =>
  state.cabinetSharing?.[owner]?.includes(viewer) || state.grants?.[viewer]?.includes(owner);
const visibleClients = () => identity === 'lead' ? clients :
  clients.filter(id => id !== identity && sharedCabinet(id, identity));
const profileAudience = () => clients.filter(id =>
  id !== identity && (visibleClients().includes(id) || state.profileVisibility?.[id]?.includes(identity)));
let search = '';
let catalogQuery = '';
let catalogStatus = '';
let channelId = 'ozon';
let timer;
const tabs = { home: ['home', 'Главная'], stock: ['boxes', 'Склад'], fbo: ['delivery', 'ФБО'], platforms: ['marketplace', 'OZON | WB'], chats: ['chat', 'Чаты'] };
const managerTabs = { home: ['home', 'Сводка'], fbo: ['delivery', 'Заявки'], stock: ['boxes', 'Склад'],
  finance: ['wallet', 'Финансы'], shops: ['marketplace', 'Пользователи'] };
const current = () => {
  if (isFactory()) return 'home';
  const page = location.hash.slice(1);
  if (page === 'ozon') return 'platforms';
  return Object.hasOwn(tabs, page) || (identity === 'lead' && Object.hasOwn(managerTabs, page)) ? page : 'home';
};
const owns = owner => account === 'lead' || owner === account;
const editable = () => Boolean(identity) && !viewOnly;
const products = () => state.products.filter(item => owns(item.owner) && item.market === state.market);
const managesFbo = () => identity === 'lead' && account === identity && editable();
const orders = () => {
  const relevant = new Set((managesFbo() ? state.products : products()).map(item => item.id));
  return state.orders.filter(order => relevant.has(order.product));
};
const pendingFbo = () => managesFbo() ? orders().filter(order => order.status === 'reserved').length : 0;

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

const button = (label, action, symbol, className = 'primary') => `<button type="button" class="${className}" data-action="${action}">${symbol ? icon(symbol, 18) : ''}${label}</button>`;
const empty = text => `<div class="empty">${escape(text)}</div>`;
const marketSwitch = () => `<div class="market-switch" aria-label="Маркетплейс">${Object.entries(markets).map(([id, name]) =>
  `<button class="${id}" data-action="market:${id}" aria-pressed="${state.market === id}"><span></span>${name}</button>`).join('')}</div>`;
const pageHead = (title, action = '') => `<div class="page-head"><div class="page-title"><h1>${title}</h1>${action}</div>${marketSwitch()}</div>`;
const statePill = status => `<span class="pill ${status}">${statuses[status]}</span>`;

const sectionTitle = title => `<h2 class="section-title">${title}</h2>`;

const cycleStages = {
  pickup: ['Фабрика', 'Забираем груз с фабрики, со склада или из другой точки по указанному адресу. Привозим его на склад «УРУСОВ».'],
  intake: ['Склад', 'На складе пересчитываем товар и размещаем его на хранение. Свободный остаток виден в разделе «Склад».'],
  packing: ['Упаковка', 'Собираем, упаковываем и маркируем товар по требованиям Ozon или Wildberries.'],
  dispatch: ['Отгрузка', 'Передаём заказы в доставку по FBS или отвозим поставки на склад маркетплейса по FBO.'],
};
const role = id => state.cabinetRoles?.[id] || accounts[id].role;
function cabinetList(ids, action) {
  return `<div class="client-list">${ids.map(id => `<button class="client" data-action="${action}:${id}">${avatar(id)}<span><strong>${accounts[id].name}</strong><small>${role(id)}</small></span>${icon('chevron', 17)}</button>`).join('')}</div>`;
}

function shops(showTitle = true) {
  const rows = clients.filter(id => id !== identity).map(id => {
    const canOpen = visibleClients().includes(id);
    return `<div class="client shop-directory-row">${avatar(id)}<span><strong>${accounts[id].name}</strong><small>${role(id)}</small></span>
      ${canOpen ? button('Открыть', `view:${id}`, null, 'secondary') :
        profileAudience().includes(id) ? button('Профиль', `account:${id}`, null, 'secondary') : ''}</div>`;
  }).join('');
  return `${showTitle ? sectionTitle('Пользователи') : ''}<div class="client-list">${rows}</div>
    ${managesFbo() ? `<div class="actions team-actions">${button('Настроить доступ', 'grants', 'users', 'secondary')}${button('Роли команды', 'team-roles', null, 'secondary')}${button('Доступ к вывозам', 'pickup-access', null, 'secondary')}</div>` : ''}`;
}

function managerHome() {
  const count = status => orders().filter(order => order.status === status).length;
  const due = sum(clients.map(id => Math.max(0, serviceAccount(id).debt)));
  const pickupsOpen = (state.pickups || []).filter(item => !item.completed).length;
  return `<section class="cabinet-header"><div><p>Кабинет руководителя</p><h1>Управление фулфилментом</h1></div>${icon('boxes', 36)}</section>
    <section class="manager-section">${sectionTitle('В работе')}
    <div class="manager-grid">
      <a class="card manager-tile" href="#fbo">${icon('delivery', 23)}<strong>Заявки ФБО</strong>
        <span>${count('reserved')} в обработке · ${count('assembling')} в сборке · ${count('ready')} к отгрузке</span></a>
      <button class="card manager-tile" data-action="pickup-list">${icon('truck', 23)}<strong>Заявки на вывоз</strong>
        <span>Открыто · ${pickupsOpen}</span></button>
      <a class="card manager-tile manager-payments" href="#finance">${icon('wallet', 23)}<strong>Оплаты за фулфилмент</strong>
        <span>К получению · ${money(due / 100)}</span></a>
      <a class="card manager-tile" href="#stock">${icon('boxes', 23)}<strong>Общий склад</strong>
        <span>Остатки по магазинам</span></a>
    </div></section>
    <div class="actions">${button('Распределить товар', 'trade-give', 'arrow')}
      <a class="secondary" href="#chats">Чаты</a><a class="secondary" href="#platforms">Ozon | WB</a></div>`;
}

function home() {
  if (isFactory()) return `<section class="cabinet-header"><h1>Вывозы фабрики</h1></section><section class="cabinet-section">${pickupCards()}</section>`;
  if (managesFbo()) return managerHome();
  return `<section class="cabinet-header"><div><p>${viewOnly ? 'Просмотр кабинета' : role(account)}</p>
    <h1>${accounts[account].name}</h1></div>${avatar(account, 'large')}</section>
    ${account === identity ? `<section class="cabinet-section seller-services">${sectionTitle('Работа со складом')}
      <div class="client-list">
        <button class="client" data-action="finance">${icon('wallet')}
          <span><strong>Расчёты за услуги склада</strong><small>${accountBalance(serviceAccount(account).debt)}</small></span>${icon('chevron', 16)}</button>
        <button class="client" data-action="pickup-list">${icon('truck')}
          <span><strong>Вывоз с фабрики</strong><small>Заявки и история</small></span>${icon('chevron', 16)}</button>
        <button class="client" data-action="user-directory">${icon('users')}
          <span><strong>Пользователи</strong></span>${icon('chevron', 16)}</button>
      </div></section>` : ''}`;

}

const warehouseItems = () => managesFbo() ? state.products : products();
const sellerName = id => state.profiles?.[id]?.name || '';
const orderSender = id => escape([accounts[id].name, sellerName(id)].filter(Boolean).join(' · '));

function stock() {
  const items = warehouseItems();
  const total = sum(items.map(item => sum(Object.values(item.sizes))));
  const held = sum(items.map(item => reserved(state, item.id)));
  const dispatched = sum((state.fbs || []).filter(entry => items.some(item => item.id === entry.product)).map(entry => entry.qty));
  const balance = managesFbo() ? 0 : serviceAccount(account).debt;
  return `${pageHead('Склад КЧР', editable() ? button('Принять на склад', 'movement:receipt', 'box') : '')}
    <div class="stock-stats">
      <button class="card metric" data-action="free-stock"><span>Свободно на складе ${icon('chevron', 15)}</span><strong>${fmt.format(total - held)} шт.</strong></button>
      <button data-action="fbo-held" class="card metric"><span>Товары в заявках ФБО ${icon('chevron', 15)}</span><strong>${fmt.format(held)} шт.</strong><small>По магазинам и заявкам</small></button>
      <button class="card metric" data-action="fbs-history"><span>Отгружено по FBS ${icon('chevron', 15)}</span><strong>${fmt.format(dispatched)} шт.</strong></button>
      ${managesFbo() ? `<button class="card metric" data-action="stock-total"><span>Всего единиц товара</span><strong>${fmt.format(total)} шт.</strong></button>` :
      `<button data-action="finance" class="card metric"><span>Расчёты за услуги ${icon('chevron', 15)}</span><strong class="balance">${accountBalance(balance)}</strong></button>`}
    </div>
    <div class="actions stock-actions">${editable()
      ? button('Забрать с фабрики', 'pickup', 'truck', 'secondary') + button(managesFbo() ? 'Распределить по магазинам' : 'Передать другому магазину', 'trade-give', 'arrow', 'secondary')
      : button('Заявки на вывоз', 'pickup-list', 'truck', 'secondary')}
      ${button('История передач', 'trade-list', 'clipboard', 'secondary')}</div>
    <div class="list-head">${sectionTitle(managesFbo() ? 'Остатки по магазинам' : 'Остатки по моделям')}</div>
    <label class="search">${icon('search', 18)}<input id="stock-search" type="search" placeholder="Поиск по названию или SKU" aria-label="Поиск по товарам" value="${escape(search)}"></label>
    <div id="stock-list">${stockList()}</div>`;
}

function fbsHistory() {
  const items = new Map(warehouseItems().map(item => [item.id, item]));
  const rows = (state.fbs || []).filter(entry => items.has(entry.product)).reverse();
  modal('Отгрузки FBS', rows.map(entry => {
    const item = items.get(entry.product);
    return `<div class="card stock-row"><span class="product"><strong>${escape(item.name)}</strong>
      <small>${orderSender(item.owner)} · ${markets[item.market]} · ${escape(item.sku)} · ${escape(entry.size)} · ${pickupDate(entry.date)}</small></span><strong>${fmt.format(entry.qty)} шт.</strong></div>`;
  }).join('') || empty('Отгрузок FBS пока нет.'), 'sheet');
}

function heldOrders() {
  const active = orders().filter(order => Object.hasOwn(orderSteps, order.status));
  modal('Товары в заявках ФБО', active.map(order => {
    const item = state.products.find(product => product.id === order.product);
    return `<button class="card stock-row" data-action="order:${order.id}"><span class="product">
      <strong>${orderSender(item.owner)}</strong><small>№${order.id} · ${escape(item.name)} · ${escape(order.size)}</small></span>
      <span class="stock-count"><strong>${fmt.format(order.qty)} шт.</strong>${statePill(order.status)}</span>${icon('chevron', 16)}</button>`;
  }).join('') || empty('Товаров под ФБО пока нет.'), 'sheet');
}

function stockList(freeOnly = false, showAll = false) {
  const items = warehouseItems().filter(item => freeOnly
    ? Object.keys(item.sizes).some(size => available(state, item, size) > 0)
    : showAll || [item.name, item.sku, accounts[item.owner].name].some(value =>
    value.toLowerCase().includes(search.trim().toLowerCase())));
  if (managesFbo()) {
    return clients.map(owner => {
      const owned = items.filter(item => item.owner === owner);
      if (!owned.length && (freeOnly || (!showAll && search.trim()))) return '';
      const grouped = new Map();
      for (const item of owned) {
        const key = JSON.stringify([item.name, item.sku, item.market]);
        if (!grouped.has(key)) grouped.set(key, { item, sizes: new Map() });
        const { sizes } = grouped.get(key);
        for (const size of Object.keys(item.sizes)) {
          const totals = sizes.get(size) || { free: 0, held: 0 };
          totals.free += available(state, item, size);
          totals.held += reserved(state, item.id, size);
          sizes.set(size, totals);
        }
      }
      const free = sum(owned.map(item => sum(Object.keys(item.sizes).map(size => available(state, item, size)))));
      const held = sum(owned.map(item => reserved(state, item.id)));
      return `<details class="card warehouse-shop" ${search.trim() || freeOnly || showAll ? 'open' : ''}><summary>
        <span><strong>${orderSender(owner)}</strong><small>${fmt.format(free)} свободно · ${fmt.format(held)} под ФБО</small></span>${icon('chevron', 16)}</summary>
        ${[...grouped.values()].map(({ item, sizes }) => `<div class="warehouse-model">
          <strong>${escape(item.name)}</strong><small>${escape(item.sku)} · ${markets[item.market]}</small>
          <table><thead><tr><th>Размер</th><th>Свободно</th><th>Под ФБО</th></tr></thead><tbody>
          ${[...sizes].filter(([, totals]) => !freeOnly || totals.free > 0).map(([size, totals]) =>
            `<tr><th scope="row">${escape(size)}</th><td>${fmt.format(totals.free)}</td><td>${fmt.format(totals.held)}</td></tr>`).join('')}
          </tbody></table></div>`).join('') || empty('На складе пока нет товаров.')}</details>`;
    }).join('') || empty('Товары не найдены.');
  }
  return items.map(item => {
    const held = reserved(state, item.id);
    return `<button class="card stock-row" data-action="sizes:${item.id}"><span class="tile blue">${icon('box', 20)}</span><span class="product"><strong>${escape(item.name)}</strong><small>${escape(item.sku)} · Резерв FBO: ${held} шт.${item.onConsignment ? ' · На реализации' : ''}</small></span>
      <span class="stock-count"><strong>${sum(Object.values(item.sizes)) - held} шт.</strong><small>Свободно</small></span>${icon('chevron', 16)}</button>`;
  }).join('') || empty(freeOnly ? 'Свободного товара пока нет.' : 'Товары не найдены.');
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
      const low = status === 'live' && offer.fbo + offer.fbs <= 20;
      const label = low ? 'Мало товара' : { live: 'В продаже', empty: 'Нет в наличии', hidden: 'Карточка скрыта' }[status];
      return `<article class="card offer"><div class="offer-head"><div><strong>${escape(item.name)}</strong>
        <small>${escape(offer.option)} · ${escape(item.sku)} · ${accounts[item.owner].name}</small></div>
        <span class="pill ${low ? 'reserved' : status === 'live' ? 'shipped' : status === 'empty' ? 'stock-empty' : ''}">${label}</span></div>
        <dl><div><dt>FBS</dt><dd>${offer.fbs} шт.</dd></div><div><dt>FBO</dt><dd>${offer.fbo} шт.</dd></div></dl></article>`;
    }).join('') || empty('Товары не найдены.');
}

const orderDestination = order => order.cluster || order.destination || 'Без назначения';

function fbo() {
  return `${pageHead('Заявки ФБО', editable() ? button('Создать заявку', 'reserve', 'plus') : '')}
    <div class="actions">${button('Журнал отгрузок', 'report', 'clipboard', 'secondary')}</div>
    <section class="card panel"><div class="list-head"><h2>${managesFbo() ? 'Все магазины · обе площадки' : 'Заявки · ' + markets[state.market]}</h2></div>
    ${orders().map(order => {
      const product = state.products.find(item => item.id === order.product);
      return `<button class="card stock-row order-row" data-action="order:${order.id}"><span class="tile blue">${icon('clipboard', 20)}</span>
        <span class="product"><strong>${orderSender(product.owner)}</strong>
          <span class="order-route">${escape(order.method || 'Способ не указан')} · ${escape(orderDestination(order))}</span>
          <small>№${order.id} · ${markets[product.market]} · ${escape(product.name)} · ${escape(order.size)} · ${order.qty} шт.</small></span>
        ${statePill(order.status)}${icon('chevron', 16)}</button>`;
    }).join('') || empty('Заявок пока нет.')}</section>`;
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
    <img class="process-art" src="./assets/process-v28.webp" width="1100" height="367" alt="">
    <ol>${Object.entries(cycleStages).map(([id, [label]]) =>
      `<li><button type="button" class="cycle-info" data-action="stage:${id}" aria-label="Об этапе «${label}»" aria-haspopup="dialog"><span class="cycle-dot" aria-hidden="true"></span><strong class="cycle-label">${label}</strong></button></li>`).join('')}</ol>` : '';
  document.querySelector('#showcase').innerHTML = identity && page === 'home' ?
    `<button class="shop" data-action="shop">${icon('basket', 17)}<strong>Витрина</strong><small>Появится позже</small>${icon('chevron', 14)}</button>` : '';
  if (!identity) {
    document.querySelector('#account').innerHTML = '';
    document.querySelector('#navigation').innerHTML = '';
    main.innerHTML = `<div class="entry-panel">
      <section class="entry-intro"><h1>Фулфилмент Урусов</h1>
        <p>От фабрики до Ozon и Wildberries. Забираем, храним, упаковываем и отгружаем товар.</p>
        <p>В личном кабинете можно подать заявку на поставку и следить за остатками и отгрузками.</p>
      </section>
      <section class="role-picker">${sectionTitle('Выберите кабинет')}
        ${cabinetList(Object.keys(accounts), 'choose-login')}</section></div>`;
    return;
  }
  document.querySelector('#account').innerHTML = `<button class="account" data-action="account:${account}">${avatar(account)}<span><strong>${accounts[account].name}</strong><small>${viewOnly ? 'Просмотр' : role(account)}</small></span>${icon('down', 15)}</button>`;
  document.querySelector('#navigation').innerHTML = Object.entries(isFactory() ? { home: ['truck', 'Вывозы'] } : identity === 'lead' ? managerTabs : tabs).map(([id, [symbol, title]]) =>
    `<a href="#${id}" ${viewOnly && ['shops', 'finance'].includes(id) ? 'data-action="manager-tab:' + id + '"' : ''} ${id === page ? 'aria-current="page"' : ''} ${id === 'fbo' ? 'aria-label="Заявки ФБО"' : ''}>${icon(symbol, 24)}<span>${title}</span>${id === 'fbo' && pendingFbo() ? `<small class="nav-counter" aria-label="В обработке: ${pendingFbo()}">${pendingFbo()}</small>` : ''}</a>`).join('');
  main.innerHTML = (viewOnly ? `<div class="view-banner card"><span><strong>${accounts[identity].name} · ${role(identity)}</strong><small>Просмотр кабинета ${accounts[account].name}</small></span>${button('К себе', 'own', null, 'secondary')}</div>` : '') +
    { home, stock, fbo, platforms: catalog, chats, shops, finance: financePage }[page]();
  const messages = main.querySelector('.messages');
  if (messages) messages.scrollTop = messages.scrollHeight;
}

function modal(title, content, className = '') {
  dialog.className = className;
  dialog.innerHTML = `<div class="dialog-head"><h2 id="dialog-title">${title}</h2><button class="icon-button" data-action="close" aria-label="Закрыть">${icon('x')}</button></div>${content}<div id="form-error" class="form-error" role="alert"></div>`;
  if (!dialog.open) dialog.showModal();
}

function profile(id) {
  if (!identity || (id !== account && (account !== identity || !profileAudience().includes(id)))) return;
  const person = accounts[id];
  const ownProfile = id === identity;
  const details = state.profiles?.[id] || {};
  const showDetails = ownProfile || identity === 'lead' || state.profileVisibility?.[id]?.includes(identity);
  const fields = showDetails ? profileFields.filter(([key]) => details[key]).map(([key, label]) =>
    `<dt>${label}</dt><dd>${escape(details[key])}</dd>`).join('') : '';
  modal(`${person.name} · ${role(id)}`, `<div class="profile">${avatar(id, 'large')}</div>${fields ? `<dl class="details">${fields}</dl>` : ''}
    ${ownProfile ? `${button('Настроить профиль', 'profile-settings', null, 'secondary full')}<label class="file-label">Загрузить аватар<input type="file" id="avatar-input" accept="image/png,image/jpeg,image/webp"></label>
      ${identity === 'lead' ? button('Доступ к кабинетам', 'grants', 'users', 'secondary full') + button('Роли команды', 'team-roles', null, 'secondary full') : ''}
      ${button('Выйти из кабинета', 'logout', null, 'secondary full')}`
    : id === account ? button('Вернуться в свой кабинет', 'own', 'arrow', 'secondary full')
    : `${visibleClients().includes(id) ? button('Открыть для просмотра', `view:${id}`, null, 'secondary full') : ''}`}`);
}

const profileFields = [
  ['name', 'Имя и фамилия', 'text', 'name'],
  ['ozonStore', 'Название магазина на Ozon', 'text', 'off'],
  ['wbStore', 'Название магазина на Wildberries', 'text', 'off'],
  ['phone', 'Телефон', 'tel', 'tel'],
  ['city', 'Город', 'text', 'address-level2'],
];

function profileSettings() {
  if (!editable() || identity !== account) return;
  const details = state.profiles?.[account] || {};
  modal('Настройки профиля', `${button('К профилю', `account:${account}`, 'arrow', 'secondary')}
    <form id="profile-settings">${profileFields.map(([key, label, type, autocomplete]) =>
      `<label>${label}<input name="${key}" type="${type}" autocomplete="${autocomplete}" value="${escape(details[key] || '')}" maxlength="100"></label>`).join('')}
    ${idVisibility(account, 'profileVisibility', 'Кто видит данные моего профиля', 'Имя, телефон, город и названия магазинов.') }
    ${idVisibility(account, 'cabinetSharing', 'Кто может открыть мой кабинет', 'Просмотр остатков и заявок без права менять данные. Доступ руководителя сохраняется.') }
    <button class="primary full">Сохранить профиль</button></form>`);
}

function idVisibility(owner, key, title, hint) {
  if (owner === 'lead') return '';
  return `<fieldset class="form-group"><legend>${title}</legend><p class="hint">${hint}</p>
    ${clients.filter(id => id !== owner).map(id => {
      const byManager = key === 'cabinetSharing' && state.grants?.[id]?.includes(owner);
      return `<label class="check-row"><input type="checkbox" name="${key}" value="${id}"
        ${byManager || state[key]?.[owner]?.includes(id) ? 'checked' : ''} ${byManager ? 'disabled' : ''}>
        <span>${accounts[id].name}${byManager ? ' · доступ от руководителя' : ''}</span></label>`;
    }).join('')}</fieldset>`;
}

function teamRoles() {
  if (identity !== 'lead' || account !== identity) return;
  modal('Роли команды', `<form id="team-roles">${clients.map(id => `<label>${accounts[id].name}
    <select name="${id}">${['Селлер', 'Амбассадор'].map(value => `<option ${role(id) === value ? 'selected' : ''}>${value}</option>`).join('')}</select>
    </label>`).join('')}<button class="primary full">Сохранить роли</button></form>`);
}

function loginForm(id) {
  return `<form id="login" ${id ? `data-id="${id}"` : ''}>
  ${id ? '' : '<label>Логин<input name="username" autocomplete="username" autocapitalize="off" required></label>'}
  <label>Пароль<input type="password" name="password" required autocomplete="off"></label>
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
    `<div class="finance-row"><div><strong>${accounts[recipient].name} ${icon('arrow', 13)} ${accounts[target].name}</strong><small>Только просмотр</small></div>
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
  const items = warehouseItems().filter(item => (!selectedId || item.id === selectedId) &&
    (receipt || Object.keys(item.sizes).some(size => available(state, item, size) > 0)));
  const title = receipt ? 'Принять на склад' : 'Отгрузить по FBS';
  if (!items.length) return modal(title, empty('Нет товаров для этой операции.'));
  modal(title, `<form id="movement" data-kind="${kind}"><label>Товар<select name="product">${items.map(item =>
    `<option value="${item.id}" ${item.id === selectedId ? 'selected' : ''}>${escape(item.name)}${managesFbo() ? ` · ${orderSender(item.owner)} · ${markets[item.market]}` : ''}</option>`).join('')}</select></label>
    <label>Размер<select name="size"></select></label><div class="hint" id="available"></div>
    <label>Количество, шт.<input name="qty" type="number" min="1" step="1" required></label>
    <button class="primary full">${receipt ? 'Принять на склад' : 'Подтвердить передачу'}</button></form>`, 'sheet');
  fillSizes();
}

function reserveForm(id) {
  if (!editable()) return;
  const items = products().filter(product => Object.keys(product.sizes).some(size => available(state, product, size) > 0));
  if (!items.length) return modal('Новая заявка ФБО', empty('Нет свободного остатка для резервирования.'));
  modal('Новая заявка ФБО', `<p class="hint">Площадка · ${markets[state.market]}</p><form id="reserve">
    <label>Товар · свободный остаток<select name="product">${items.map(item => {
      const free = sum(Object.keys(item.sizes).map(size => available(state, item, size)));
      const owner = account === 'lead' ? `${accounts[item.owner].name} · ` : '';
      return `<option value="${item.id}" ${item.id === id ? 'selected' : ''}>${escape(item.name)} · ${owner}${free} шт.</option>`;
    }).join('')}</select></label>
    <fieldset class="size-picker"><legend>Размер · свободно на складе</legend><div id="reserve-sizes"></div></fieldset>
    <div class="hint" id="available" aria-live="polite"></div>
    <label>Количество, шт.<input name="qty" type="number" min="1" step="1" value="1" required></label>
    <label>Способ поставки<input name="method" placeholder="Например, напрямую или кросс-докинг" maxlength="100" required></label>
    <label>Кластер<input name="cluster" placeholder="Как указан на площадке" maxlength="100" required></label>
    <label>Склад назначения · если известен<input name="destination" placeholder="Название склада" maxlength="100"></label>
    <button class="primary full">Отправить заявку и зарезервировать</button></form>`);
  fillSizes();
}

function fillSizes() {
  const form = dialog.querySelector('#reserve, #movement');
  const product = (form.id === 'movement' ? warehouseItems() : products()).find(item => item.id === form.elements.product.value);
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
  const product = (form.id === 'movement' ? warehouseItems() : products()).find(item => item.id === form.elements.product.value);
  const max = available(state, product, form.elements.size.value);
  if (form.dataset.kind !== 'receipt') form.elements.qty.max = max;
  form.querySelector('#available').textContent = `Свободно: ${max} шт.`;
}

function orderDetails(id) {
  const order = orders().find(item => item.id === id);
  if (!order) return;
  const product = state.products.find(item => item.id === order.product);
  modal(`Поставка #${id}`, `<dl class="details"><dt>Статус</dt><dd>${statePill(order.status)}</dd><dt>Магазин</dt><dd>${orderSender(product.owner)} · ${markets[product.market]}</dd><dt>Товар</dt><dd>${escape(product.name)} · ${escape(order.size)}</dd>
    <dt>Количество</dt><dd>${order.qty} шт.</dd>
    ${order.method ? `<dt>Способ поставки</dt><dd>${escape(order.method)}</dd>` : ''}
    ${order.cluster ? `<dt>Кластер</dt><dd>${escape(order.cluster)}</dd>` : ''}
    ${order.destination ? `<dt>${order.cluster ? 'Склад назначения' : 'Назначение'}</dt><dd>${escape(order.destination)}</dd>` : ''}
    <dt>Создана</dt><dd>${escape(order.created)}</dd>
    ${order.shipped ? `<dt>Дата отгрузки</dt><dd>${escape(order.shipped)}</dd>` : ''}</dl>
    ${managesFbo() && Object.hasOwn(orderSteps, order.status) ? `<div class="actions order-actions">
      ${button({ reserved: 'Начать сборку', assembling: 'Собрано', ready: 'Отметить отгрузку' }[order.status], `fbo-step:${id}`)}
      ${button('Отменить заявку', `fbo-cancel:${id}`, null, 'secondary')}</div>` : ''}`);
}

function serviceAccount(owner) {
  const legacy = state.payments.filter(item => item.owner === owner).flatMap(item => {
    const charge = { kind: 'charge', amount: Math.round(item.amount * 100), note: item.name };
    return item.paid ? [charge, { ...charge, kind: 'receipt' }] : [charge];
  });
  const entries = [...(state.serviceLedger || []).filter(item => item.owner === owner).reverse(), ...legacy];
  const received = sum(entries.filter(item => item.kind === 'receipt').map(item => item.amount));
  const charged = sum(entries.filter(item => item.kind === 'charge').map(item => item.amount));
  return { entries, received, debt: charged - received };
}

function accountBalance(debt) {
  if (!debt) return 'Расчёт закрыт';
  return debt > 0 ? `Долг · ${money(debt / 100)}` : `Аванс · ${money(-debt / 100)}`;
}

function financePage() {
  const summaries = clients.map(id => ({ id, ...serviceAccount(id) }));
  return `<h1>Финансы склада</h1><div class="manager-grid">
    <div class="card manager-tile manager-payments"><strong>Получено за услуги</strong><span>${money(sum(summaries.map(item => item.received)) / 100)}</span></div>
    <div class="card manager-tile"><strong>К получению</strong><span>${money(sum(summaries.map(item => Math.max(0, item.debt))) / 100)}</span></div>
    </div><section class="manager-section">${sectionTitle('По магазинам')}
    ${summaries.map(({ id, received, debt }) => `<button class="card finance-shop finance-link" data-action="finance:${id}">
      <strong>${orderSender(id)}</strong><div class="finance-shop-totals">
      <div><small>Получено</small><strong>${money(received / 100)}</strong></div>
      <div class="${debt > 0 ? 'debt' : debt < 0 ? 'credit' : ''}"><small>Баланс</small><strong>${accountBalance(debt)}</strong></div>
      </div></button>`).join('')}</section><div class="actions">${button('Расчёты за товар', 'trade-month', 'clipboard', 'secondary')}</div>`;
}

function finance(owner = account) {
  if (!clients.includes(owner) || (!managesFbo() && owner !== account)) return;
  const { entries, debt } = serviceAccount(owner);
  modal(`Расчёты · ${accounts[owner].name}`, `<div class="finance-total"><span>Баланс за услуги склада</span><strong>${accountBalance(debt)}</strong></div>
    ${managesFbo() ? `<div class="actions">${button('Начислить за услуги', `service-charge:${owner}`, 'plus')}
    ${button('Записать полученную сумму', `service-receipt:${owner}`, 'wallet', 'secondary')}</div>` : ''}
    <h3>История расчётов</h3>${entries.map(item => `<div class="finance-row"><div>
      <strong>${item.kind === 'receipt' ? 'Получено' : 'Начислено'}</strong>
      <small>${[item.day ? pickupDate(item.day) : '', item.note].filter(Boolean).map(escape).join(' · ')}</small>
      </div><strong>${money(item.amount / 100)}</strong></div>`).join('') || empty('Операций пока нет.')}`);
}

function serviceForm(owner, kind) {
  if (!managesFbo() || !clients.includes(owner)) return;
  const receipt = kind === 'receipt';
  modal(receipt ? 'Записать полученную сумму' : 'Начислить за услуги', `<form id="service-entry" data-owner="${owner}" data-kind="${kind}">
    <p class="hint">${orderSender(owner)} · ${accountBalance(serviceAccount(owner).debt)}</p>
    <label>${receipt ? 'Фактически получено, руб.' : 'Сумма за услуги, руб.'}<input name="amount" inputmode="decimal" required></label>
    <label>${receipt ? 'Комментарий' : 'За что начисление'}<textarea name="note" maxlength="240" ${receipt ? '' : 'required'}></textarea></label>
    <button class="primary full">Сохранить</button></form>`);
}

const tradeNames = { consignment: 'На реализацию', purchase: 'Продажа магазину' };
const tradeLabels = { giveaway: 'Дали товар', purchase: 'Продажа магазину', sale: 'Продажа покупателю',
  'buyer-return': 'Возврат покупателя', 'stock-return': 'Вернули товар', payment: 'Выплата' };
const visibleTrades = () => trades(state).filter(trade => involved(account, trade));
const tradePrice = value => money(value / 100);
const kopecks = value => {
  const [whole, fraction = ''] = value.split('.');
  return /^\d+(?:\.\d{1,2})?$/.test(value) ? Number(whole) * 100 + Number(fraction.padEnd(2, '0')) : NaN;
};

function tradeGive() {
  const items = products().filter(item => ownGoods(item) && Object.keys(item.sizes).some(size => available(state, item, size) > 0));
  if (!items.length) return modal('Передать товар', empty('Нет свободного собственного товара.'));
  modal('Передать товар', `<form id="trade-give"><fieldset class="form-group"><legend>Что передаём</legend><label>Товар<select name="product">${items.map(item =>
    `<option value="${item.id}">${escape(item.name)} · ${escape(item.sku)}${account === 'lead' ? ' · ' + accounts[item.owner].name : ''}</option>`).join('')}</select></label>
    <label>Размер<select name="size"></select></label></fieldset>
    <fieldset class="form-group"><legend>Кому и на каких условиях</legend>
    <div id="trade-recipients" class="recipient-list"></div><p id="trade-allocation" class="hint" aria-live="polite"></p>
    <label>Условия<select name="mode"><option value="consignment">На реализацию · оплата по продажам</option><option value="purchase">Продажа магазину · оплата за партию</option></select></label>
    <label>Дата передачи<input name="day" type="date" value="${date()}" max="${date()}" required></label>
    <label>Цена за штуку, руб.<input name="price" type="number" min="0.01" max="1000000" step="0.01" required></label>
    </fieldset><button type="submit" class="primary full">Подтвердить передачу</button></form>`);
  tradeGiveChoices();
}

function tradeGiveChoices() {
  const form = dialog.querySelector('#trade-give');
  const item = products().find(product => product.id === form.elements.product.value);
  const sizes = Object.keys(item.sizes).filter(size => available(state, item, size) > 0);
  form.elements.size.innerHTML = sizes.map(size =>
    `<option value="${escape(size)}">${escape(size)} · ${available(state, item, size)} шт. свободно</option>`).join('');
  form.querySelector('#trade-recipients').innerHTML = clients.filter(id => id !== item.owner).map(id =>
    `<div class="recipient-row" data-recipient="${id}">
      <label class="check-row"><input type="checkbox" name="recipient" value="${id}"><span>${accounts[id].name}</span></label>
      <label class="allocation-qty" hidden>Штук для ${accounts[id].name}<input name="qty-${id}" type="number" min="1" step="1" disabled required></label>
    </div>`).join('');
  tradeGiveLimit();
}

function tradeGiveLimit() {
  const form = dialog.querySelector('#trade-give');
  const item = products().find(product => product.id === form.elements.product.value);
  const max = available(state, item, form.elements.size.value);
  let total = 0;
  for (const row of form.querySelectorAll('.recipient-row')) {
    const selected = row.querySelector('[name="recipient"]').checked;
    const label = row.querySelector('.allocation-qty');
    const qty = label.querySelector('input');
    row.classList.toggle('selected', selected);
    label.hidden = !selected;
    qty.disabled = !selected;
    qty.max = Math.min(max, 999999);
    if (selected) total += Number(qty.value);
  }
  form.querySelector('#trade-allocation').textContent = `Распределено ${total} из ${max} шт.`;
  form.querySelector('button[type="submit"]').disabled = total > max;
}

function tradeList() {
  const lines = visibleTrades().slice().reverse().map(trade =>
    `<button class="finance-row pickup-record" type="button" data-action="trade-detail:${trade.id}">
      <span><strong>${escape(trade.name)} · ${escape(trade.size)}</strong>
      <small>${accounts[trade.supplier].name} ${icon('arrow', 13)} ${accounts[trade.recipient].name} · ${trade.qty} шт. · ${pickupDate(trade.day)} · ${tradeNames[trade.mode]}</small></span>${icon('chevron', 17)}</button>`).join('');
  modal('История передач', `<div class="actions">${button('Расчёты','trade-month',null,'secondary')}</div>${lines || empty('Передач пока нет.')}`);
}

function tradeDetail(id) {
  const trade = visibleTrades().find(item => item.id === id);
  if (!trade) return;
  const batch = state.products.find(item => item.id === id);
  const free = Math.min(available(state, batch, trade.size), trade.qty - trade.returned);
  return modal('Товар между магазинами', `${button('К истории передач','trade-list',null,'secondary')}
    <dl class="details"><dt>Товар</dt><dd>${escape(trade.name)} · ${escape(trade.sku)} · ${escape(trade.size)}</dd>
    <dt>От кого</dt><dd>${accounts[trade.supplier].name}</dd><dt>Кому</dt><dd>${accounts[trade.recipient].name}</dd>
    <dt>Условия</dt><dd>${tradeNames[trade.mode]} · ${tradePrice(trade.price)} за шт.</dd>
    <dt>Дали товар</dt><dd>${trade.qty} шт. · ${pickupDate(trade.day)}</dd>
    <dt>Свободно в партии</dt><dd>${free} шт.</dd></dl>
    ${tradeEvents(state).filter(event => event.trade === id).slice().reverse().map(event =>
      `<div class="finance-row"><div><strong>${tradeLabels[event.kind]}</strong><small>${pickupDate(event.day)}</small></div>
        <span>${event.kind === 'payment' ? tradePrice(event.amount) : event.qty + ' шт.'}</span></div>`).join('')}
    ${editable() ? `<div class="actions">
      ${free ? button('Вернуть товар', `trade-entry:return:${id}`, null, 'secondary') : ''}
      ${trade.mode === 'consignment' ? button('Продажа или возврат', `trade-entry:sale:${id}`, null, 'secondary') : ''}
      ${button('Записать выплату', `trade-entry:payment:${id}`, null, 'secondary')}</div>` : ''}`);
}

function tradeEntry(mode, id) {
  const trade = visibleTrades().find(item => item.id === id);
  if (!trade || !editable()) return;
  const titles = { return: 'Вернуть товар', sale: 'Продажа или возврат', payment: 'Записать выплату' };
  const batch = state.products.find(item => item.id === id);
  if (!Object.hasOwn(titles, mode)) return;
  modal(titles[mode], `<p class="hint">${escape(trade.sku)} · ${accounts[trade.recipient].name} ${icon('arrow', 13)} ${accounts[trade.supplier].name}</p>
    <form id="trade-entry" data-id="${id}" data-mode="${mode}">
    ${mode === 'return' ? `<label>Сколько вернуть, шт.<input name="qty" type="number" min="1"
      max="${Math.min(available(state, batch, trade.size), trade.qty - trade.returned, 999999)}" step="1" required></label>`
    : `<label>Дата операции<input name="day" type="date" value="${date()}" min="${trade.day}" max="${date()}" required></label>
      ${mode === 'payment' ? '<label>Сумма, руб.<input name="amount" type="number" min="0.01" step="0.01" required></label>'
      : `<label>Операция<select name="kind"><option value="sale">Продажа покупателю</option><option value="buyer-return">Возврат покупателя</option></select></label>
        <label>Количество, шт.<input name="qty" type="number" min="1" step="1" required></label>`}`}
      <button class="primary full">${mode === 'return' ? 'Вернуть товар' : 'Записать'}</button></form>`);
}

function tradeMonth() {
  const batches = visibleTrades();
  const ids = new Set(batches.map(trade => trade.id));
  const months = [...new Set([date().slice(0,7), ...batches.map(trade => trade.day.slice(0,7)),
    ...tradeEvents(state).filter(event => ids.has(event.trade)).map(event => event.day.slice(0,7))])].sort().reverse();
  modal('Расчёты за товар', `<label>Месяц<select id="trade-month">${months.map(month =>
    `<option value="${month}">${new Intl.DateTimeFormat('ru', { month:'long', year:'numeric', timeZone:'UTC' }).format(new Date(`${month}-01T00:00:00Z`))}</option>`).join('')}</select></label>
    <div id="trade-month-summary"></div>`, 'pickup-dialog');
  updateTradeMonth();
}

function updateTradeMonth() {
  const month = dialog.querySelector('#trade-month').value;
  const pairs = new Map();
  for (const trade of visibleTrades()) {
    if (trade.day.slice(0,7) > month) continue;
    const key = `${trade.recipient}:${trade.supplier}`;
    const pair = pairs.get(key) || { trade, given:0, sold:0, returned:0, stockBack:0, accrual:0, paid:0, balance:0 };
    pairs.set(key, pair);
    const events = [{ day:trade.day, qty:trade.qty, kind:trade.mode === 'purchase' ? 'purchase' : 'giveaway' },
      ...tradeEvents(state).filter(event => event.trade === trade.id)];
    for (const event of events) {
      const period = event.day.slice(0,7);
      if (period > month) continue;
      const amount = tradeAmount(trade, event);
      pair.balance += amount;
      if (period !== month) continue;
      if (event.kind === 'giveaway' || event.kind === 'purchase') pair.given += event.qty;
      if (event.kind === 'sale') pair.sold += event.qty;
      if (event.kind === 'buyer-return') pair.returned += event.qty;
      if (event.kind === 'stock-return') pair.stockBack += event.qty;
      if (event.kind === 'payment') pair.paid += event.amount;
      else pair.accrual += amount;
    }
  }
  dialog.querySelector('#trade-month-summary').innerHTML = [...pairs.values()].map(pair =>
    `<section class="pickup-summary">
      <strong>${accounts[pair.trade.recipient].name} ${icon('arrow', 13)} ${accounts[pair.trade.supplier].name}</strong>
      <p>Дали за месяц: ${pair.given} шт. · вернули поставщику: ${pair.stockBack} шт.</p>
      <p>Продажи на реализации: ${pair.sold} шт. · возвраты покупателей: ${pair.returned} шт.</p>
      <p>Начислено за месяц: ${tradePrice(pair.accrual)} · выплачено: ${tradePrice(pair.paid)}</p>
      <strong>${pair.balance < 0 ? 'Переплата на конец месяца' : 'К выплате на конец месяца'}: ${tradePrice(Math.abs(pair.balance))}</strong>
    </section>`).join('') || empty('Нет расчётов за этот период.');
}

const pickupDate = value => new Intl.DateTimeFormat('ru-RU', { timeZone: 'UTC' }).format(new Date(`${value}T00:00:00Z`));
const validCount = value => Number.isSafeInteger(value) && value > 0;
const canDispatch = (data = state) => !viewOnly && (identity === 'lead' || (clients.includes(identity) && data.pickupStaff?.includes(identity)));
const pickupStatus = item => item.completed ? 'Принято на склад' : ({
  requested: 'Ожидает подтверждения', factory: 'На согласовании с фабрикой', proposed: 'Фабрика ответила',
  scheduled: 'Вывоз назначен', transit: 'В пути',
})[item.stage] || 'Ожидает подтверждения';
const pickupItems = () => state.pickups.map((item, index) => ({
  ...item, id: item.id || `legacy-${state.pickups.length - index}`,
})).filter(item => isFactory() ? item.factory === identity : !viewOnly && (canDispatch() || item.owner === identity));
const canCompletePickup = () => canDispatch();


function pickupRow(row = {}) {
  return `<div class="pickup-size">
    <label>Размер<input data-field="size" value="${escape(row.size || '')}" maxlength="24" required placeholder="Например, 42"></label>
    <label>Кол-во, шт.<input data-field="quantity" value="${row.quantity || ''}" type="number" min="1" max="999999" step="1" required></label>
    <button type="button" class="icon-button" data-action="pickup-remove-size" aria-label="Убрать размер">${icon('x', 16)}</button></div>`;
}

function pickupArticle(article) {
  return `<fieldset class="pickup-article"><legend>Позиция</legend>
    <label>Артикул<input data-field="sku" value="${escape(article?.sku || '')}" maxlength="60" required placeholder="Например, EVA-GR-01"></label>
    <div class="pickup-sizes">${article ? article.sizes.map(pickupRow).join('') : pickupRow()}</div>
    ${button('Добавить размер', 'pickup-add-size', 'plus', 'secondary')}
    <label>Штук в коробе<input data-field="perBox" value="${article?.perBox || ''}" type="number" min="1" max="999999" step="1" required></label>
    ${button('Убрать артикул', 'pickup-remove-article', null, 'secondary')}</fieldset>`;
}

function pickup() {
  if (!editable() || isFactory()) return pickupList();
  modal('Забрать груз с фабрики', `<div class="pickup-actions">${button('Заявки и история', 'pickup-list', 'clipboard', 'secondary')}</div>
    <form id="pickup" class="pickup-form">${canDispatch() ? `<label>Для какого магазина<select name="owner" required>
    <option value="">Выберите магазин</option>${clients.map(id => `<option value="${id}">${accounts[id].name}</option>`).join('')}</select></label>`
    : `<p class="hint">Магазин · ${accounts[account].name}</p>`}
    <label>Откуда забрать груз<input name="origin" maxlength="150" required placeholder="Город и адрес"></label>
    ${canDispatch() ? '<label>Фабрика<select name="factory"><option value="">Без представителя</option><option value="factory">Представитель фабрики</option></select></label>' : ''}
    <label>Предлагаемая дата<input type="date" name="scheduled" value="${date()}" required></label>
    <div id="pickup-articles">${pickupArticle()}</div>
    ${button('Добавить артикул', 'pickup-add-article', 'plus', 'secondary')}
    <label>Комментарий к вывозу<textarea name="cargo" maxlength="400" placeholder="Например, удобное время или контакт на месте"></textarea></label>
    <section class="pickup-summary" id="pickup-summary" aria-label="Итог заявки"></section>
    <button class="primary full">Отправить заявку на вывоз</button></form>`, 'pickup-dialog');
  updatePickupSummary();
}

function readPickupArticles(form) {
  return [...form.querySelectorAll('.pickup-article')].map(article => ({
    sku: article.querySelector('[data-field="sku"]').value.trim(),
    perBox: Number(article.querySelector('[data-field="perBox"]').value),
    sizes: [...article.querySelectorAll('.pickup-size')].map(row => ({
      size: row.querySelector('[data-field="size"]').value.trim(),
      quantity: Number(row.querySelector('[data-field="quantity"]').value),
    })),
  }));
}

function findPickup(data, id) {
  return data.pickups.find((item, index) => (item.id || `legacy-${data.pickups.length - index}`) === id);
}

function checkedPickupArticles(form, allowZero = false) {
  const articles = readPickupArticles(form);
  if (!articles.length || articles.some(article => !article.sku || !validCount(article.perBox) ||
    !article.sizes.length || article.sizes.some(row => !row.size || !(validCount(row.quantity) || (allowZero && row.quantity === 0))))) {
    throw new Error('Заполните артикул, размеры, количество и штук в коробе.');
  }
  return articles;
}

function pickupTotals(articles) {
  return articles.map(article => {
    const quantity = sum(article.sizes.map(row => validCount(row.quantity) ? row.quantity : 0));
    return { ...article, quantity, boxes: validCount(article.perBox) ? Math.ceil(quantity / article.perBox) : null };
  });
}

function pickupSummary(articles) {
  const totals = pickupTotals(articles);
  const qty = sum(totals.map(article => article.quantity));
  const boxes = totals.every(article => article.boxes !== null) ? sum(totals.map(article => article.boxes)) : null;
  return `<strong>Итого · ${fmt.format(qty)} шт. · ${boxes === null ? '—' : fmt.format(boxes)} кор.</strong>
    ${totals.map(article => `<p>${escape(article.sku || 'Артикул')}: ${fmt.format(article.quantity)} шт. · ${article.boxes === null ? '—' : fmt.format(article.boxes)} кор.</p>`).join('')}
    <small>Неполный короб считается за один. Короба считаются отдельно по каждому артикулу.</small>`;
}

function updatePickupSummary() {
  const form = dialog.querySelector('#pickup');
  if (!form) return;
  form.querySelector('#pickup-summary').innerHTML = pickupSummary(readPickupArticles(form));
  const articles = form.querySelectorAll('.pickup-article');
  for (const article of articles) {
    article.querySelector('[data-action="pickup-remove-article"]').hidden = articles.length < 2;
    const sizes = article.querySelectorAll('.pickup-size');
    for (const row of sizes) row.querySelector('[data-action="pickup-remove-size"]').hidden = sizes.length < 2;
  }
}

function pickupCards() {
  const items = pickupItems();
  const cards = done => items.filter(item => Boolean(item.completed) === done).map(item =>
    `<button class="finance-row pickup-record" type="button" data-action="pickup-detail:${item.id}"><span><strong>${accounts[item.owner].name} · ${pickupStatus(item)}</strong>
      <small>${pickupDate(item.scheduled || item.date)} · ${escape(item.origin)}</small></span>${icon('chevron', 17)}</button>`).join('');
  return `<h3>В работе</h3>${cards(false) || empty('Нет открытых заявок.')}
    <h3>История</h3>${cards(true) || empty('Завершённых заявок пока нет.')}`;
}

function pickupList() {
  modal('Заявки на вывоз', `${editable() && !isFactory() ? button('Новая заявка','pickup','plus','secondary') : ''}${pickupCards()}`, 'pickup-dialog');
}

function pickupDetail(id) {
  const item = pickupItems().find(request => request.id === id);
  if (!item) return;
  const lines = articles => articles?.map(article => `<div class="finance-row"><div><strong>${escape(article.sku)}</strong><small>${article.sizes.map(row =>
    `${escape(row.size)} · ${fmt.format(row.quantity)} шт.`).join(' / ')} · ${fmt.format(article.perBox)} шт. в коробе</small></div></div>`).join('') || '';
  const stage = item.stage || 'requested';
  const actions = !item.completed && canCompletePickup() ? ({
    requested: button('Назначить вывоз', `pickup-schedule:${id}`, null),
    proposed: button('Подтвердить ответ фабрики', `pickup-step:${id}:accept`, null),
    scheduled: button('Груз забран', `pickup-step:${id}:collect`, null),
    transit: `<form id="pickup-complete" data-id="${id}">
      <label>Результат<select name="condition" required><option value="match">Всё совпало</option><option value="mismatch">Есть расхождения</option></select></label>
      <div id="pickup-articles" hidden>${pickupArticle()}</div>
      <button type="button" class="secondary" data-action="pickup-add-article" hidden>Добавить позицию</button>
      <label>Комментарий<textarea name="comment" maxlength="400"></textarea></label>
      <button class="primary full">Принять на склад</button></form>`,
  })[stage] || '' : '';
  modal('Заявка на вывоз', `${button('К заявкам и истории','pickup-list',null,'secondary')}
    <dl class="details"><dt>Статус</dt><dd>${pickupStatus(item)}</dd><dt>Магазин</dt><dd>${accounts[item.owner].name}</dd>
    <dt>Дата</dt><dd>${pickupDate(item.scheduled || item.date)}</dd><dt>Адрес</dt><dd>${escape(item.origin)}</dd>
    ${item.cargo ? `<dt>Комментарий</dt><dd>${escape(item.cargo)}</dd>` : ''}</dl>
    <h3>${item.agreed ? 'Согласованный груз' : 'Запрошенный груз'}</h3>${lines(item.agreed || item.articles)}
    ${item.proposal ? `<h3>Ответ фабрики · ${pickupDate(item.proposal.day)}</h3>${lines(item.proposal.articles)}<p>${escape(item.proposal.note)}</p>` : ''}
    ${item.completed?.comment ? `<p>${escape(item.completed.comment)}</p>` : ''}
    ${item.completed?.received ? `<h3>Фактически принято</h3>${lines(item.completed.received)}` : ''}
    ${isFactory() && stage === 'factory' ? button('Ответить на заявку', `pickup-reply:${id}`, null) : ''}${actions}`, 'pickup-dialog');
  const actual = dialog.querySelector('#pickup-complete');
  if (actual) for (const input of actual.querySelectorAll('#pickup-articles input')) input.disabled = true;
}

function pickupEdit(id, reply) {
  const item = pickupItems().find(request => request.id === id);
  if (!item || (reply ? !isFactory() || item.stage !== 'factory' : !canDispatch() || (item.stage || 'requested') !== 'requested')) return;
  modal(reply ? 'Ответ фабрики' : 'Назначить вывоз', `<form id="${reply ? 'pickup-proposal' : 'pickup-date'}" data-id="${id}">
    <label>Дата вывоза<input type="date" name="scheduled" value="${escape(item.scheduled || item.date)}" required></label>
    ${reply ? `<div id="pickup-articles">${(item.articles || [null]).map(pickupArticle).join('')}</div>
      ${button('Добавить позицию', 'pickup-add-article', 'plus', 'secondary')}<label>Комментарий<textarea name="note" maxlength="400"></textarea></label>`
      : '<label>Отправить фабрике<select name="factory"><option value="">Согласовано по телефону</option><option value="factory">Представитель фабрики</option></select></label>'}
    <button class="primary full">Сохранить</button></form>`, 'pickup-dialog');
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
    .map(order => `<div class="finance-row"><div><strong>#${order.id} · ${escape(orderDestination(order))}</strong><small>${escape(order.shipped)}${order.method ? ` · ${escape(order.method)}` : ''}</small></div><strong>${order.qty} шт.</strong></div>`).join('') || empty('За этот месяц отгрузок нет.');
}

document.addEventListener('click', async event => {
  const target = event.target.closest('[data-action]');
  if (!target) return;
  const [action, id, productId] = target.dataset.action.split(':');
  try {
    if (isFactory() && !['account', 'logout', 'close', 'pickup-list', 'pickup-detail', 'pickup-reply', 'pickup-add-article', 'pickup-add-size', 'pickup-remove-article', 'pickup-remove-size', 'profile-settings'].includes(action)) return;
    switch (action) {
      case 'market':
        state.market = id;
        // The theme is available in read-only mode as well.
        try { localStorage.setItem('fulltaur:market', id); } catch { /* Session-only theme. */ }
        search = '';
        render();
        break;
      case 'account': profile(id); break;
      case 'profile-settings': profileSettings(); break;
      case 'stage': {
        const stage = cycleStages[id];
        if (stage) modal(stage[0], `<p class="cycle-explanation">${stage[1]}</p>`);
        break;
      }
      case 'choose-login':
        if (Object.hasOwn(accounts, id) && !identity) {
          modal(`Вход · ${accounts[id].name}`, loginForm(id));
        }
        break;
      case 'team-roles': teamRoles(); break;
      case 'free-stock': modal('Свободно на складе', stockList(true), 'sheet'); break;
      case 'fbo-held': heldOrders(); break;
      case 'fbs-history': fbsHistory(); break;
      case 'own': setAccount(identity); break;
      case 'logout': signIn(null); break;
      case 'manager-tab':
        account = identity;
        viewOnly = false;
        if (current() === id) render();
        else location.hash = id;
        break;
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
      case 'user-directory': if (identity && account === identity) modal('Пользователи', shops(false)); break;
      case 'finance':
        if (managesFbo() && !id) location.hash = 'finance';
        else finance(id || account);
        break;
      case 'service-charge': serviceForm(id, 'charge'); break;
      case 'service-receipt': serviceForm(id, 'receipt'); break;
      case 'stock-total': modal('Состав остатков на складе', stockList(false, true), 'sheet'); break;
      case 'channel':
        if (current() === 'chats' && Object.hasOwn(markets, id)) {
          channelId = id;
          render();
          main.querySelector('[aria-pressed="true"]').focus();
        }
        break;
      case 'trade-give': if (editable()) tradeGive(); break;
      case 'trade-list': tradeList(); break;
      case 'trade-detail': tradeDetail(id); break;
      case 'trade-entry': tradeEntry(id, productId); break;
      case 'trade-month': tradeMonth(); break;
      case 'pickup-access':
        if (identity === 'lead' && !viewOnly) modal('Доступ к вывозам', `<form id="pickup-access">${clients.map(shop => `<label class="check-row"><input type="checkbox" name="staff" value="${shop}" ${state.pickupStaff?.includes(shop) ? 'checked' : ''}>${accounts[shop].name}</label>`).join('')}<button class="primary full">Сохранить</button></form>`);
        break;
      case 'pickup-schedule': pickupEdit(id, false); break;
      case 'pickup-reply': pickupEdit(id, true); break;
      case 'pickup-step': {
        if (!canDispatch()) return;
        await commit(next => {
          const item = findPickup(next, id);
          if (!canDispatch(next) || !item || item.completed) throw new Error('Заявка недоступна.');
          if (productId === 'accept' && item.stage === 'proposed') {
            item.scheduled = item.proposal.day; item.agreed = item.proposal.articles; item.stage = 'scheduled';
          } else if (productId === 'collect' && item.stage === 'scheduled') item.stage = 'transit';
          else throw new Error('Статус заявки уже изменился.');
        });
        render(); pickupDetail(id); break;
      }
      case 'pickup': pickup(); break;
      case 'pickup-list': pickupList(); break;
      case 'pickup-detail': pickupDetail(id); break;
      case 'pickup-add-article':
        target.form.querySelector('#pickup-articles').insertAdjacentHTML('beforeend', pickupArticle());
        target.form.querySelector('.pickup-article:last-child input').focus();
        updatePickupSummary();
        break;
      case 'pickup-add-size': {
        const sizes = target.closest('.pickup-article').querySelector('.pickup-sizes');
        sizes.insertAdjacentHTML('beforeend', pickupRow());
        sizes.lastElementChild.querySelector('input').focus();
        updatePickupSummary();
        break;
      }
      case 'pickup-remove-size':
      case 'pickup-remove-article':
        target.closest(action === 'pickup-remove-size' ? '.pickup-size' : '.pickup-article').remove();
        updatePickupSummary();
        break;
      case 'shop': modal('Витрина', '<p class="hint">Появится позже.</p>'); break;
      case 'close': dialog.close(); break;
      case 'fbo-step':
      case 'fbo-cancel': {
        if (!managesFbo()) return;
        const order = orders().find(item => item.id === id);
        if (!order || !Object.hasOwn(orderSteps, order.status)) return;
        target.disabled = true;
        const status = action === 'fbo-cancel' ? 'canceled' : orderSteps[order.status];
        await commit(next => changeOrder(next, id, status));
        render();
        orderDetails(id);
        notify(statuses[status]);
        break;
      }

    }
  } catch (error) {
    target.disabled = false;
    notify(error.message);
  }
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (isFactory() && !['pickup-proposal', 'profile-settings'].includes(form.id)) return;
  if (!['login', 'pickup-date', 'pickup-proposal', 'pickup-access', 'service-entry', 'team-roles', 'profile-settings', 'grant', 'reserve', 'movement', 'pickup', 'pickup-complete', 'trade-give', 'trade-entry', 'message'].includes(form.id)) return;
  event.preventDefault();
  const inputs = Object.fromEntries(new FormData(form));
  const submit = event.submitter || form.querySelector('button');
  submit.disabled = true;
  try {
    switch (form.id) {
      case 'service-entry': {
        const { owner, kind } = form.dataset;
        if (!managesFbo() || !clients.includes(owner) || !['charge', 'receipt'].includes(kind)) return;
        const amount = kopecks(inputs.amount.trim().replace(',', '.'));
        const note = inputs.note.trim();
        if (!Number.isSafeInteger(amount) || amount <= 0 || amount > 1000000000 || (kind === 'charge' && !note)) {
          throw new Error('Проверьте сумму и описание начисления.');
        }
        await commit(next => { (next.serviceLedger ||= []).push({ owner, kind, amount, note, day: date() }); });
        render();
        finance(owner);
        notify('Запись сохранена');
        break;
      }
      case 'profile-settings': {
        if (!editable() || identity !== account) return;
        const id = account;
        const details = Object.fromEntries(profileFields.map(([key]) => [key, inputs[key].trim()]));
        await commit(next => {
          (next.profiles ||= {})[id] = details;
          for (const key of ['profileVisibility', 'cabinetSharing']) {
            (next[key] ||= {})[id] = new FormData(form).getAll(key).filter(viewer => clients.includes(viewer) && viewer !== id);
          }
        });
        profile(id);
        notify('Профиль сохранён');
        break;
      }
      case 'login': {
        const id = form.dataset.id || inputs.username?.trim().toLowerCase();
        if (!Object.hasOwn(accounts, id) || inputs.password !== '2468' ||
            !form.dataset.id || (identity !== null && (identity !== 'lead' || account !== identity))) {
          throw new Error('Проверьте пароль.');
        }
        signIn(id);
        return;
      }
      case 'team-roles': {
        if (identity !== 'lead' || account !== identity) return;
        const roles = Object.fromEntries(clients.map(id => [id, inputs[id]]));
        if (Object.values(roles).some(value => !['Селлер', 'Амбассадор'].includes(value))) return;
        await commit(next => { next.cabinetRoles = roles; });
        dialog.close();
        render();
        notify('Роли сохранены');
        break;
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
        if (!editable() || !warehouseItems().some(item => item.id === inputs.product)) return;
        const qty = Number(inputs.qty);
        const receipt = form.dataset.kind === 'receipt';
        await commit(next => {
          const item = next.products.find(product => product.id === inputs.product);
          const quantity = item.sizes[inputs.size];
          if (!Number.isSafeInteger(qty) || qty <= 0 || !Number.isSafeInteger(quantity + qty) ||
              (!receipt && qty > available(next, item, inputs.size)) ||
              (receipt && qty > tradeReceiptLimit(next, item))) throw new Error('Проверьте размер и количество.');
          item.sizes[inputs.size] += receipt ? qty : -qty;
          if (receipt) recordTradeReceipt(next, item, qty);
          else (next.fbs ||= []).push({ product: item.id, size: inputs.size, qty, date: date() });
        });
        dialog.close();
        render();
        notify(receipt ? 'Приход учтён' : 'Передача FBS учтена');
        break;
      }
      case 'trade-give': {
        if (!editable() || !products().some(item => item.id === inputs.product)) return;
        const recipients = [...new Set(new FormData(form).getAll('recipient'))];
        if (!recipients.length) throw new Error('Выберите хотя бы один магазин.');
        const price = kopecks(inputs.price);
        await commit(next => {
          for (const recipient of recipients) {
            giveGoods(next, { ...inputs, recipient, qty: Number(inputs[`qty-${recipient}`]), price }, account);
          }
        });
        render();
        tradeList();
        notify(`Передача сохранена · магазинов: ${recipients.length}`);
        break;
      }
      case 'trade-entry': {
        if (!editable()) return;
        const { id, mode } = form.dataset;
        await commit(next => {
          if (mode === 'return') returnGoods(next, id, Number(inputs.qty), account);
          else if (mode === 'payment') recordTradePayment(next, id, { day:inputs.day, amount:kopecks(inputs.amount) }, account);
          else recordTradeEvent(next, id, { ...inputs, qty:Number(inputs.qty) }, account);
        });
        render();
        tradeDetail(id);
        notify('Операция записана');
        break;
      }
      case 'pickup': {
        if (!editable()) return;
        const origin = inputs.origin.trim();
        const owner = canDispatch() ? inputs.owner : account;
        const articles = readPickupArticles(form);
        if (!clients.includes(owner) || !origin || !inputs.scheduled || !Number.isFinite(Date.parse(inputs.scheduled))) {
          throw new Error('Проверьте магазин, адрес и дату вывоза.');
        }
        if (articles.some(article => !article.sku || !validCount(article.perBox) ||
            article.sizes.some(row => !row.size || !validCount(row.quantity)))) {
          throw new Error('Для каждого артикула заполните размеры, количество и штук в коробе.');
        }
        if (new Set(articles.map(article => article.sku.toUpperCase())).size !== articles.length) {
          throw new Error('Добавьте разные размеры одного артикула в одну позицию.');
        }
        await commit(next => next.pickups.unshift({ id: crypto.randomUUID(), owner, origin, scheduled: inputs.scheduled,
          cargo: inputs.cargo.trim(), articles, date: date(), market: state.market,
          factory: canDispatch(next) && inputs.factory === 'factory' ? 'factory' : null,
          stage: canDispatch(next) && inputs.factory === 'factory' ? 'factory' : 'requested' }));
        pickupList();
        notify('Заявка на вывоз сохранена');
        break;
      }
      case 'pickup-access':
        if (identity !== 'lead' || viewOnly) return;
        await commit(next => { next.pickupStaff = new FormData(form).getAll('staff').filter(id => clients.includes(id)); });
        dialog.close(); notify('Доступ сохранён'); break;
      case 'pickup-date':
      case 'pickup-proposal': {
        const { id } = form.dataset;
        const reply = form.id === 'pickup-proposal';
        if (!/^\d{4}-\d{2}-\d{2}$/.test(inputs.scheduled) || !Number.isFinite(Date.parse(inputs.scheduled))) throw new Error('Укажите дату вывоза.');
        const articles = reply ? checkedPickupArticles(form) : null;
        await commit(next => {
          const item = findPickup(next, id);
          if (!item || item.completed) throw new Error('Заявка недоступна.');
          if (reply && isFactory() && item.factory === identity && item.stage === 'factory') {
            item.proposal = { day: inputs.scheduled, articles, note: inputs.note.trim() }; item.stage = 'proposed';
          } else if (!reply && canDispatch(next) && (item.stage || 'requested') === 'requested') {
            item.scheduled = inputs.scheduled; item.factory = inputs.factory === 'factory' ? 'factory' : null;
            item.stage = item.factory ? 'factory' : 'scheduled';
          } else throw new Error('Статус заявки уже изменился или нет доступа.');
        });
        render(); pickupDetail(id); break;
      }
      case 'pickup-complete': {
        if (!canCompletePickup()) return;
        const { id } = form.dataset;
        const comment = inputs.comment.trim();
        const mismatch = inputs.condition === 'mismatch';
        if (mismatch && !comment) throw new Error('Опишите расхождения.');
        const actual = mismatch ? checkedPickupArticles(form, true) : null;
        await commit(next => {
          const item = findPickup(next, id);
          if (!canDispatch(next) || !item || item.stage !== 'transit' || item.completed) throw new Error('Заявка недоступна.');
          const received = actual || item.agreed || item.articles;
          if (!received?.length) throw new Error('Укажите фактически принятый груз.');
          const market = item.market || next.market;
          for (const article of received) {
            let product = next.products.find(row => row.owner === item.owner && row.market === market && row.sku.toUpperCase() === article.sku.toUpperCase() && !row.onConsignment);
            if (!product) {
              product = { id: crypto.randomUUID(), owner: item.owner, market, sku: article.sku, name: article.sku, sizes: {} };
              next.products.push(product);
            }
            for (const row of article.sizes) if (row.quantity) Object.defineProperty(product.sizes, row.size, {
              value: (Object.hasOwn(product.sizes, row.size) ? product.sizes[row.size] : 0) + row.quantity,
              writable: true, enumerable: true, configurable: true,
            });
          }
          item.completed = { date: date(), condition: mismatch ? 'mismatch' : 'match', comment, received };
        });
        render(); pickupDetail(id); notify('Груз принят на склад'); break;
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
  if (event.target.form?.id === 'trade-give' && event.target.name.startsWith('qty-')) tradeGiveLimit();
  if (event.target.form?.id === 'pickup' && event.target.dataset.field) updatePickupSummary();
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
  if (event.target.form?.id === 'pickup-complete' && event.target.name === 'condition') {
    const form = event.target.form;
    const mismatch = event.target.value === 'mismatch';
    form.querySelector('#pickup-articles').hidden = !mismatch;
    form.querySelector('[data-action="pickup-add-article"]').hidden = !mismatch;
    for (const input of form.querySelectorAll('#pickup-articles input')) {
      input.disabled = !mismatch;
      if (input.dataset.field === 'quantity') input.min = 0;
    }
  }
  const input = event.target;
  if (input.id === 'trade-month') updateTradeMonth();
  if (input.form?.id === 'trade-give' && input.name === 'product') tradeGiveChoices();
  if (input.form?.id === 'trade-give' && ['size', 'recipient'].includes(input.name)) tradeGiveLimit();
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

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('./sw.js').catch(console.warn);
}
