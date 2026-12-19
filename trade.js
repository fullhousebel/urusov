import { accounts, available, date, sum } from './model.js?v=31';

export const trades = state => state.trades || [];
export const tradeEvents = state => state.tradeEvents || [];
export const ownGoods = item => !item.onConsignment;
const shop = id => !['lead', 'factory'].includes(id) && Object.hasOwn(accounts, id);
const count = n => Number.isSafeInteger(n) && n > 0 && n <= 999999;
const validDate = day => /^\d{4}-\d{2}-\d{2}$/.test(day) &&
  Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0, 10) === day && day <= date();

export function giveGoods(state, { product: id, size, recipient, qty, price, mode, day }, actor) {
  const product = state.products.find(item => item.id === id);
  if (!product || !ownGoods(product) || !canAct(actor, product.owner) || !shop(recipient) ||
      recipient === product.owner || !Object.hasOwn(product.sizes, size) || !count(qty) ||
      qty > available(state, product, size) || !Number.isSafeInteger(price) || price <= 0 ||
      price > 100000000 || !validDate(day) || !['consignment', 'purchase'].includes(mode)) throw new Error('Проверьте товар, остаток, магазин и цену.');
  const trade = { id: crypto.randomUUID(), supplier: product.owner, recipient, product: id, market: product.market,
    name: product.name, sku: product.sku, size, qty, price, mode, day, returned: 0 };
  product.sizes[size] -= qty;
  state.products.push({ id: trade.id, owner: recipient, market: trade.market, name: trade.name, sku: trade.sku,
    sizes: { [size]: qty }, onConsignment: mode === 'consignment' });
  (state.trades ||= []).push(trade);
  return trade.id;
}
const canAct = (actor, shopId) => actor === 'lead' || actor === shopId;
export const involved = (actor, trade) => canAct(actor, trade.supplier) || canAct(actor, trade.recipient);

export function returnGoods(state, id, qty, actor) {
  const trade = trades(state).find(item => item.id === id);
  const batch = state.products.find(item => item.id === id);
  if (!trade || !batch || !involved(actor, trade) || !count(qty) ||
      qty > Math.min(available(state, batch, trade.size), trade.qty - trade.returned)) throw new Error('Количество превышает доступный остаток партии.');
  const source = state.products.find(item => item.id === trade.product);
  batch.sizes[trade.size] -= qty;
  source.sizes[trade.size] += qty;
  trade.returned += qty;
  (state.tradeEvents ||= []).push({ trade: id, kind: 'stock-return', qty, day: date() });
}

export function soldNet(state, tradeId) {
  return sum(tradeEvents(state).filter(event => event.trade === tradeId)
    .map(event => event.kind === 'sale' ? event.qty : event.kind === 'buyer-return' ? -event.qty : 0));
}

export function recordTradeEvent(state, id, { kind, day, qty }, actor) {
  const trade = trades(state).find(item => item.id === id);
  if (!trade || trade.mode !== 'consignment' || !involved(actor, trade) ||
      !['sale', 'buyer-return'].includes(kind) || !count(qty) || !validDate(day) || day < trade.day) {
    throw new Error('Проверьте дату и количество.');
  }
  const batch = state.products.find(item => item.id === id);
  const away = trade.qty - trade.returned - batch.sizes[trade.size];
  const event = { trade: id, kind, day, qty };
  const perDay = new Map();
  for (const entry of [...tradeEvents(state), event]) {
    if (entry.trade !== id || !['sale', 'buyer-return'].includes(entry.kind)) continue;
    perDay.set(entry.day, (perDay.get(entry.day) || 0) + (entry.kind === 'sale' ? entry.qty : -entry.qty));
  }
  let net = 0;
  for (const [, delta] of [...perDay].sort(([first], [second]) => first.localeCompare(second))) {
    net += delta;
    if (net < 0) throw new Error('Возвратов больше, чем учтённых продаж на эту дату.');
  }
  if (net > away) throw new Error('Продаж больше, чем единиц этой партии передано в доставку или отгружено.');
  (state.tradeEvents ||= []).push(event);
}

export function recordTradePayment(state, id, { day, amount }, actor) {
  const trade = trades(state).find(item => item.id === id);
  if (!trade || !involved(actor, trade) || !validDate(day) || day < trade.day ||
      !Number.isSafeInteger(amount) || amount <= 0 || amount > 10000000000) {
    throw new Error('Проверьте сумму и дату оплаты.');
  }
  (state.tradeEvents ||= []).push({ trade: id, kind: 'payment', amount, day });
}

export function tradeReceiptLimit(state, item) {
  const trade = trades(state).find(entry => entry.id === item.id);
  if (!trade) return Infinity;
  const shipmentCount = sum(state.orders.filter(order => order.product === trade.id && order.status === 'shipped').map(order => order.qty)) +
    sum((state.fbs || []).filter(entry => entry.product === trade.id).map(entry => entry.qty));
  return Math.min(trade.qty - trade.returned - item.sizes[trade.size],
    shipmentCount - (trade.receivedBack || 0)) - soldNet(state, trade.id);
}

export function recordTradeReceipt(state, item, qty) {
  const trade = trades(state).find(entry => entry.id === item.id);
  if (trade) trade.receivedBack = (trade.receivedBack || 0) + qty;
}

export function tradeAmount(trade, event) {
  if (event.kind === 'payment') return -event.amount;
  if (event.kind === 'sale' || event.kind === 'purchase') return event.qty * trade.price;
  if (event.kind === 'buyer-return' || (event.kind === 'stock-return' && trade.mode === 'purchase')) return -event.qty * trade.price;
  return 0;
}
