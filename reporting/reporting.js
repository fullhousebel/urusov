import { reportingConfig as config } from './config.js';

const signin = document.querySelector('#signin');
const workspace = document.querySelector('#workspace');
const status = document.querySelector('#status');
const logout = document.querySelector('#logout');
const filters = document.querySelector('#filters');
const form = document.querySelector('#report');
const number = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const monthNow = new Date().toLocaleDateString('sv-SE').slice(0, 7);
const sessionKey = 'urusov:reporting-session';
let session;
let selected;
let busy = false;

function storeSession(value) {
  session = value;
  if (value) localStorage.setItem(sessionKey, JSON.stringify(value));
  else localStorage.removeItem(sessionKey);
}

const configured = /^https:\/\/[a-z0-9-]+\.supabase\.co$/.test(config.url) &&
  /^sb_publishable_[a-zA-Z0-9_-]+$/.test(config.publishableKey);

async function call(path, { method = 'GET', body, token, returning } = {}) {
  const headers = { apikey: config.publishableKey };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body) headers['Content-Type'] = 'application/json';
  if (returning) headers.Prefer = 'return=representation';
  const response = await fetch(config.url + path, { method, headers, body: body && JSON.stringify(body) });
  if (!response.ok) {
    const error = new Error('Сервер отклонил запрос. Проверьте доступ и попробуйте ещё раз.');
    error.status = response.status;
    throw error;
  }
  return response.status === 204 ? null : response.json();
}

function showLogin() {
  signin.hidden = false;
  workspace.hidden = true;
  logout.hidden = true;
  form.hidden = true;
  selected = null;
}

async function token() {
  if (!session) throw new Error('Войдите в рабочий кабинет.');
  if (session.expires_at > Date.now() / 1000 + 60) return session.access_token;
  try {
    storeSession(await call('/auth/v1/token?grant_type=refresh_token', {
      method: 'POST', body: { refresh_token: session.refresh_token },
    }));
    return session.access_token;
  } catch (error) {
    if (![400, 401, 403].includes(error.status)) throw error;
    storeSession(null);
    showLogin();
    throw new Error('Срок входа закончился. Войдите снова.');
  }
}

async function api(path, options) {
  return call('/rest/v1/' + path, { ...options, token: await token() });
}

async function openWorkspace() {
  const shops = await api('reporting_shops?select=id,name&order=name');
  filters.elements.shop.replaceChildren(...shops.map(shop => new Option(shop.name, shop.id)));
  filters.elements.month.value = monthNow;
  signin.hidden = true;
  workspace.hidden = !shops.length;
  logout.hidden = false;
  status.textContent = shops.length ? 'Выберите магазин, площадку и месяц.' : 'У этого аккаунта пока нет доступа к магазину.';
}

function reportQuery(row) {
  return 'monthly_market_reports?' + new URLSearchParams({
    shop_id: 'eq.' + row.shop_id,
    marketplace: 'eq.' + row.marketplace,
    month: 'eq.' + row.month,
  });
}

function updateNet() {
  const net = parseMoney(form.elements.sales.value) - parseMoney(form.elements.returns.value);
  document.querySelector('#net').textContent = Number.isFinite(net) ? `После возвратов: ${number.format(net / 100)} руб.` : '';
}

function parseMoney(value) {
  if (!/^[0-9]{1,11}(?:[.,][0-9]{1,2})?$/.test(value)) return NaN;
  const [whole, fraction = ''] = value.split(/[.,]/);
  return Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
}

async function openReport() {
  const month = filters.elements.month.value;
  if (!/^\d{4}-\d{2}$/.test(month)) throw new Error('Укажите месяц отчёта.');
  const key = { shop_id: filters.elements.shop.value, marketplace: filters.elements.market.value, month: month + '-01' };
  const [record] = await api(reportQuery(key));
  const values = {
    sold: record?.sold ?? 0,
    returned: record?.returned ?? 0,
    sales: ((record?.sales_kopecks ?? 0) / 100).toFixed(2),
    returns: ((record?.returns_kopecks ?? 0) / 100).toFixed(2),
    note: record?.note ?? '',
  };
  Object.entries(values).forEach(([name, value]) => { form.elements[name].value = value; });
  selected = { key, revision: record?.revision };
  document.querySelector('#report-title').textContent =
    `${filters.elements.shop.selectedOptions[0].text} · ${filters.elements.market.selectedOptions[0].text} · ${month}`;
  form.hidden = false;
  updateNet();
}

async function saveReport() {
  if (!selected) return;
  const values = {
    sold: Number(form.elements.sold.value),
    returned: Number(form.elements.returned.value),
    sales_kopecks: parseMoney(form.elements.sales.value),
    returns_kopecks: parseMoney(form.elements.returns.value),
    note: form.elements.note.value.trim(),
  };
  if (!Object.values(values).slice(0, 4).every(Number.isSafeInteger)) throw new Error('Проверьте суммы и количество.');
  const { key, revision } = selected;
  const exists = revision !== undefined;
  let rows;
  try {
    rows = await api(exists ? reportQuery(key) + '&revision=eq.' + revision : 'monthly_market_reports', {
      method: exists ? 'PATCH' : 'POST',
      body: exists ? values : { ...key, ...values },
      returning: true,
    });
  } catch (error) {
    if (error.status !== 409) throw error;
  }
  if (!rows?.length) throw new Error('Отчёт уже изменён на другом устройстве. Откройте его заново перед сохранением.');
  selected = { key, revision: rows[0].revision };
  status.textContent = 'Отчёт сохранён в общей базе.';
}

async function run(action) {
  if (busy) return;
  busy = true;
  const controls = [...document.querySelectorAll('button, input, select, textarea')].filter(el => !el.disabled);
  try {
    status.textContent = '';
    controls.forEach(el => { el.disabled = true; });
    await action();
  } catch (error) {
    status.textContent = error instanceof TypeError ? 'Не удалось связаться с базой. Проверьте интернет.' : error.message;
  } finally {
    controls.forEach(el => { el.disabled = false; });
    busy = false;
  }
}

document.querySelector('#login').addEventListener('submit', event => {
  event.preventDefault();
  const inputs = new FormData(event.currentTarget);
  run(async () => {
    try {
      storeSession(await call('/auth/v1/token?grant_type=password', {
        method: 'POST', body: { email: inputs.get('email').trim(), password: inputs.get('password') },
      }));
    } catch (error) {
      if (error.status === 400 || error.status === 401) throw new Error('Проверьте почту и пароль.');
      throw error;
    }
    event.target.reset();
    await openWorkspace();
  });
});
filters.addEventListener('submit', event => {
  event.preventDefault();
  run(openReport);
});
filters.addEventListener('change', () => {
  selected = null;
  form.hidden = true;
});
form.addEventListener('submit', event => {
  event.preventDefault();
  run(saveReport);
});
form.addEventListener('input', updateNet);
logout.addEventListener('click', () => run(async () => {
  try {
    if (session) await call('/auth/v1/logout?scope=local', { method: 'POST', token: await token() });
  } finally {
    storeSession(null);
    showLogin();
  }
}));

if (configured) {
  try { session = JSON.parse(localStorage.getItem(sessionKey)); }
  catch { localStorage.removeItem(sessionKey); }
  if (session) {
    logout.hidden = false;
    run(openWorkspace);
  } else showLogin();
} else {
  status.textContent = 'Рабочая база пока не подключена.';
}
