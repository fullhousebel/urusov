const el = (s) => document.querySelector(s);
const dialog = el('dialog');
const app = el('#app');
const fmt = (n) => n.toLocaleString('ru-RU');
const rub = (n) => fmt(n / 100) + ' ₽';
const safe = (v) =>
  String(v)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const icon = (name, size = 21) => icons[name].replaceAll('SIZE', size);
const arrow = icon('ChevronRight', 17);
const action = (a, label, cls = '') =>
  `<button type="button" class="${cls}" data-act="${a}">${label}</button>`;
const round = (a, sym, title, tone = '') =>
  `<button type="button" class="circle ${tone}" aria-label="${title}" data-act="${a}">${icon(sym, 20)}</button>`;
const cta = (a, title, symbol, tone = '') =>
  action(a, (symbol ? icon(symbol, 20) : '') + title, 'cta ' + tone);
const tile = (sym, tone = '') => `<span class="tile ${tone}">${icon(sym)}</span>`;
const row = (a, sym, title, detail, tone = '') =>
  action(
    a,
    `${tile(sym, tone)}<span class="fill"><b>${title}</b><small>${detail}</small></span>${arrow}`,
    'item',
  );
const group = (title, link = '') => `<div class="line group"><h2>${title}</h2>${link}</div>`;
const pair = (name, value) => `<div class="line"><span>${name}</span><b>${value}</b></div>`;
const stack = (content) => '<div class="stack">' + content + '</div>';
const panel = (content) => '<section class="panel">' + content + '</section>';
const markets = ['Ozon', 'Wildberries'],
  roles = {
    lead: 'Руководитель',
    owner: 'селлер',
    seller: 'селлер',
    approve: 'Представитель фабрики',
    dispatch: 'Координатор отгрузок',
  };
const trader = (p) => ['seller', 'owner'].includes(p.role);
const levelOf = (p) => p.profile?.level || (p.flags?.includes('distribute') ? 'Plus' : 'seller');
const roleLabel = (p) =>
  trader(p)
    ? safe(p.profile?.title || (levelOf(p) === 'seller' ? 'Селлер' : 'Селлер ' + levelOf(p)))
    : roles[p.role];
let data = null,
  page = 'home',
  market = '',
  scope = '',
  actions = [],
  busy = false;
const me = () => data.me,
  lead = () => me().role === 'lead',
  factory = () => ['approve', 'dispatch'].includes(me().role);
const subject = () => data.cabinet || me();
const feature = (k) => me().flags.includes(k) || (k === 'distribute' && !!data.cabinet);
const choices = () =>
  lead() && !data.cabinet ? markets : markets.filter((m) => Object.hasOwn(subject().shops, m));
const sum = (list, fn) => list.reduce((n, x) => n + fn(x), 0);
const who = (id) => data.people?.find((p) => p.id === id);
const display = (p) =>
  [p?.surname || p?.profile?.surname, p?.name || p?.profile?.name, p?.patronymic || p?.profile?.patronymic]
    .filter(Boolean)
    .join(' ') ||
  p?.login ||
  'Участник';
const nameOf = (id) => safe(display(who(id)));
const shop = (id, m = market) => safe(who(id)?.shops[m] || display(who(id)));
const shops = () =>
  data.people.filter((p) => Object.hasOwn(p.shops, market) && p.enabled !== 0 && (!scope || p.id === scope));
const selected = (r) => r.market === market && (!scope || r.shop === scope);
const dateTime = (t) =>
  new Date(t * 1000).toLocaleString('ru-RU', {
    dateStyle: 'short',
    timeStyle: 'short',
    timeZone: 'Europe/Moscow',
  });
const itemName = (p) => safe([p.model, p.sku, p.size].filter(Boolean).join(' · '));
const title = (t) => '<div class="heading"><h1>' + t + '</h1></div>';
const card = (body) => panel('<div class="live stack">' + body + '</div>');
const list = (rows, fn, empty = 'Пока нет записей') =>
  rows.map(fn).join('') || '<small>' + empty + '</small>';
const details = (label, content) =>
  '<details><summary>' + label + '</summary>' + stack(content) + '</details>';
const bind = (fn) => 'fn:' + (actions.push(fn) - 1);
const btn = (label, fn) => cta(bind(fn), label, null, 'light');
const input = (key, label, type = 'text', value = '', optional = false, extra = '') =>
  `<label class="live-field">${label}<input type="${type}" name="${key}" value="${safe(value)}" ${optional ? '' : 'required'} ${extra}></label>`;
const num = (k, l, v = '', min = 1) =>
  input(k, l, 'number', v, false, 'min="' + min + '" max="999999" step="1"');
const money = (k, l, v = '') =>
  input(k, l + ' · ₽', 'text', v, false, 'inputmode="decimal" pattern="[0-9]+([.,][0-9]{1,2})?"');
const kop = (s) => Math.round(Number(s.replace(',', '.')) * 100);
const tick = (k, label, v = false, required = false) =>
  `<label class="row"><input type="checkbox" name="${k}" ${v ? 'checked' : ''} ${required ? 'required' : ''}>${label}</label>`;
const select = (key, label, options, v = '', optional = false) =>
  `<label>${label}<select name="${key}" ${optional ? '' : 'required'}>${options.map(([id, text]) => `<option value="${safe(id)}" ${id === v ? 'selected' : ''}>${safe(text)}</option>`).join('')}</select></label>`;
const opts = (rows) => rows.map((p) => [p.id, display(p) + (p.shops[market] ? ' · ' + p.shops[market] : '')]);
function form(fields, label, submit) {
  return `<form class="stack" data-submit="${bind(submit)}">${fields}<button class="cta" type="submit">${label}</button><small role="alert"></small></form>`;
}
function op(label, endpoint, args, fields = '', build = () => ({})) {
  return form(fields, label, (f, node) => send(endpoint, { ...args, ...build(f, node) }, node));
}
function sheet(label, body) {
  dialog.removeAttribute('aria-labelledby');
  dialog.innerHTML =
    '<div class="sheet-head line"><h2>' +
    label +
    '</h2>' +
    round('close', 'X', 'Закрыть') +
    '</div><div class="sheet-body">' +
    stack(body) +
    '</div>';
  if (!dialog.open) dialog.showModal();
  el('.sheet-body').scrollTop = 0;
}
function deadline(ms) {
  if (AbortSignal.timeout) return AbortSignal.timeout(ms);
  const controller = new AbortController();
  setTimeout(() => controller.abort(), ms);
  return controller.signal;
}
function readScreen(screen, selectedMarket, shopId, after = '') {
  return api('state', undefined, undefined, undefined, {
    'X-Urusov-View': screen,
    'X-Urusov-Market': selectedMarket,
    'X-Urusov-Shop': shopId,
    'X-Urusov-After': after,
  });
}
function historyList(draw, empty) {
  const snapshot = data;
  function more(cursor) {
    if (!cursor) return '';
    return btn('Показать ещё', async (node) => {
      const result = await readScreen(snapshot.screen, snapshot.market, snapshot.scope, cursor);
      if (data !== snapshot || !node.isConnected) return;
      if (!result.history) return refresh();
      node.insertAdjacentHTML('beforebegin', result.history.map(draw).join('') + more(result.nextPage));
      node.remove();
    });
  }
  return list(snapshot.history, draw, empty) + more(snapshot.nextPage);
}
async function api(path, args, nonce, portraitConsent, viewHeaders) {
  const post = args !== undefined,
    raw = args instanceof File;
  const headers = { 'X-Urusov': '1', 'X-Urusov-Build': appBuild, ...viewHeaders };
  if (post && data?.me && path !== 'login') headers['X-Urusov-Actor'] = me().id;
  if (scope && path !== 'state' && path !== 'logout') headers['X-Urusov-Shop'] = scope;
  if (path === 'state') headers['X-Urusov-Shipments'] = '1';
  if (post && !raw) headers['Content-Type'] = 'application/json';
  if (portraitConsent) headers['X-Urusov-Portrait-Consent'] = portraitConsent;
  if (nonce) headers['Idempotency-Key'] = nonce;
  const r = await fetch('/api/' + path, {
    method: post ? 'POST' : 'GET',
    signal: path === 'state' ? deadline(15000) : undefined,
    headers,
    body: post ? (raw ? args : JSON.stringify(args)) : undefined,
    cache: 'no-store',
  });
  const out = await r.json();
  if (!r.ok) {
    if (r.status === 401 && path !== 'login') signedOut();
    if (r.status === 428 || (r.status === 409 && (path === 'agreements' || path === 'avatar')))
      await refresh();
    throw Error(out.error || 'Обнови данные');
  }
  if (viewHeaders && !out.pending && !out.setup && !out.screen && !out.history)
    throw Error('Версия кабинета изменилась. Перезагрузи страницу');
  if (path === 'state' && out.statements && !out.shipments)
    throw Error('Версия отчётов изменилась. Перезагрузи страницу');
  return out;
}
async function send(path, args, node) {
  const key = ['setup', 'login', 'credentials'].includes(path) ? path : JSON.stringify(args);
  if (node.previous !== key) {
    node.nonce = crypto.randomUUID();
    node.previous = key;
  }
  const result = await api(path, args, node.nonce);
  if (['logout', 'revoke_sessions'].includes(path)) return signedOut();
  if (result.temporary) return issued(result);
  if (result.repeated && ['invite', 'reset'].includes(path)) {
    await refresh();
    throw Error('Пароль уже выдавался. Если он не сохранился, выдай новый в разделе «Селлеры».');
  }
  await refresh();
}
function signedOut() {
  entryMode = conversationId = '';
  data = null;
  scope = market = '';
  page = 'home';
  render();
  scrollTo(0, 0);
}
async function refresh(next = page, nextMarket = market, nextScope = scope, view = next) {
  const previous = data;
  try {
    const screen = !previous?.me || previous.setup ? 'hub' : view;
    if (screen === 'users') nextScope = '';
    const result = await readScreen(screen, nextMarket, nextScope);
    if (result.cabinet && result.cabinet.id !== nextScope) throw Error('Кабинет изменился');
    // Another tab can replace the session while this tab is open.
    if (previous?.me && result.me && previous.me.id !== result.me.id) {
      signedOut();
      return refresh();
    }
    data = result;
    marketWarning = '';
  } catch (error) {
    if (data?.sources && market) warnMarket('Связь не подтверждена');
    throw error;
  }
  // Apply context only after a successful refresh. Never infer a selection
  // from the first assigned shop, even for a single-market account.
  const entering = !previous?.me || previous.setup;
  if (data.pending || data.setup) {
    scope = market = '';
    page = 'home';
  } else {
    const allowed = choices();
    if (entering || (nextMarket && !allowed.includes(nextMarket))) {
      nextMarket = nextScope = '';
      next = allowed.length ? 'hub' : 'home';
    }
    market = nextMarket;
    scope = nextScope && data.scope === nextScope ? nextScope : '';
    page = next;
    if (factory() && page !== 'profile') page = 'factory';
    else if (!allowed.length && page === 'hub') page = 'home';
  }
  if (page !== 'chats' || previous?.market !== market || previous?.scope !== scope) conversationId = '';
  render();
  if (entering) scrollTo(0, 0);
}
async function navigate(next, nextMarket = market, nextScope = scope) {
  await refresh(next, nextMarket, nextScope);
  scrollTo(0, 0);
}
function render() {
  dialog.close();
  dialog.innerHTML = '';
  actions = [];
  if (!data || data.setup || data.pending) {
    document.documentElement.dataset.mp = 'entry';
    if (data?.pending) {
      app.innerHTML =
        '<main class="gate-cover" aria-hidden="true"><img src="media/emblem.png" alt=""></main>';
      gate();
    } else app.innerHTML = entry();
    return;
  }
  document.documentElement.dataset.mp =
    !market || page === 'hub' ? 'hub' : market === markets[0] ? 'ozon' : 'wb';
  const view = {
    home,
    hub,
    profile,
    users: directory,
    factory: intakes,
    stock: stockScreen,
    requests: transfers,
    jobs: () => shipments('fbo'),
    orders: () => (lead() ? shipments('fbs') : home()),
    returns: returnsScreen,
    money: finance,
    report: ownerReport,
    chats,
  };
  const needsMarket = !market && choices().length && ['jobs', 'chats'].includes(page);
  const screen = needsMarket ? hub(page) : view[page]();
  if (conversationId && page === 'chats') {
    app.innerHTML = '<main class="thread">' + screen + '</main>';
    const log = el('.thread-log');
    log.scrollTop = log.scrollHeight;
    return;
  }
  app.innerHTML = shellHeader() + '<main class="desk desk-' + page + '">' + screen + '</main>' + nav();
  if (page === 'profile' && !scope) el('#profile-documents').ontoggle = loadProfileDocuments;
}
async function run(fn, node) {
  if (busy) return;
  busy = true;
  try {
    await fn();
  } catch (e) {
    const alert = node?.isConnected && node.querySelector('[role=alert]');
    if (alert) alert.textContent = e.message;
    else if (data?.pending) {
      const error = dialog.querySelector('[role=alert]');
      if (error) error.textContent = e.message;
    } else if (data || !app.innerHTML || node)
      sheet('Проверь данные', '<p>' + safe(e.message) + '</p>' + btn('Обновить', () => refresh()));
  } finally {
    busy = false;
  }
}
dialog.addEventListener('cancel', (e) => {
  if (data?.pending) e.preventDefault();
});
dialog.addEventListener('close', () => {
  if (dialog.open) return;
  const wasIssued = !!el('#issued-values');
  dialog.replaceChildren();
  if (wasIssued) run(() => refresh());
});
document.addEventListener('submit', (e) => {
  e.preventDefault();
  const node = e.target;
  const args = Object.fromEntries(new FormData(node));
  run(() => actions[node.dataset.submit.split(':')[1]](args, node), node);
});
document.addEventListener('click', (e) => {
  const target = e.target.closest('[data-act]');
  if (!target) return;
  const [act, arg] = target.dataset.act.split(':');
  run(async () => {
    if (act === 'fn') await actions[arg](target);
    if (act === 'go') await navigate(arg === 'home' && !market && choices().length ? 'hub' : arg);
    if (act === 'close') dialog.close();
  });
});
// Never restore a previous user's screen through browser back/forward navigation.
window.addEventListener('pageshow', (event) => {
  if (event.persisted) location.reload();
});
window.addEventListener('pagehide', (event) => {
  if (!event.persisted) return;
  data = null;
  actions = [];
  dialog.close();
  dialog.replaceChildren();
  app.replaceChildren();
});
document.addEventListener('input', (event) => {
  if (event.target.form) event.target.form.dataset.dirty = '1';
});
// Only the authenticated revision is polled. Never replace a form or a dialog in use.
let marketWarning = '',
  pollingMarket = false;
function warnMarket(text) {
  marketWarning = text;
  const caption = el('.hero-caption');
  if (caption) caption.innerHTML = heroStatus();
  const totals = el('dialog .fbs-totals');
  if (totals) totals.innerHTML = fbsTotals(selectedFbs());
  document.querySelectorAll('.source-note').forEach((n) => (n.textContent = text));
}
async function checkMarket() {
  if (
    pollingMarket ||
    busy ||
    document.hidden ||
    !market ||
    !data?.sources ||
    !['jobs', 'home'].includes(page)
  )
    return;
  const snapshot = data;
  pollingMarket = true;
  try {
    const response = await fetch('/api/market-clock', {
      headers: { 'X-Urusov-Shop': scope },
      cache: 'no-store',
      signal: deadline(8000),
    });
    if (snapshot !== data || busy) return;
    if (response.status === 401) return signedOut();
    if (!response.ok && response.status !== 428 && response.status !== 403) throw Error();
    const pulse = response.ok ? await response.json() : {};
    if (snapshot !== data || busy) return;
    if (response.ok && pulse.user !== me().id) return signedOut();
    if (snapshot.sources.version === pulse.version && !marketWarning) return;
    if (response.ok && (dialog.open || el('form:focus-within, form[data-dirty]'))) {
      warnMarket('Данные изменились. Обнови страницу');
      return;
    }
    if (!response.ok) signedOut();
    busy = true;
    try {
      await refresh();
    } finally {
      busy = false;
    }
  } catch {
    if (snapshot === data) warnMarket('Связь не подтверждена');
  } finally {
    pollingMarket = false;
  }
}
setInterval(checkMarket, 60000);
window.addEventListener('online', checkMarket);
window.addEventListener('offline', () => {
  if (data?.sources && market) warnMarket('Связь не подтверждена');
});

document.addEventListener('visibilitychange', () => {
  if (
    !document.hidden &&
    data &&
    !data.pending &&
    !data.setup &&
    !dialog.open &&
    !el('form:focus-within, form[data-dirty]')
  )
    run(() => refresh());
});
run(() => refresh());
