export const accounts = {
  factory: { name: 'Фабрика', role: 'Представитель фабрики', initials: 'Ф', tone: 'green' },
  lead: { name: 'Таулан', role: 'Руководитель', initials: 'Т', tone: 'blue' },
  otabek: { name: 'Отабек', role: 'Амбассадор', initials: 'О', tone: 'violet' },
  rus: { name: 'РУСЬ ЭВА', role: 'Селлер', initials: 'РЭ', tone: 'green' },
  him: { name: 'ХимХаус', role: 'Селлер', initials: 'ХХ', tone: 'orange' },
};

export const markets = { ozon: 'Ozon', wb: 'Wildberries' };
export const statuses = { reserved: 'В обработке', assembling: 'В сборке', ready: 'Ожидает отгрузки', shipped: 'Отгружена', canceled: 'Отменена' };
export const orderSteps = { reserved: 'assembling', assembling: 'ready', ready: 'shipped' };
export const holdsStock = status => Object.hasOwn(orderSteps, status);
export const initial = {
  market: 'ozon',
  avatars: {},
  products: [
    { id: 'mats', owner: 'rus', market: 'ozon', name: 'Коврики EVA', sku: 'EVA-GR-01', sizes: { S: 24, M: 56, L: 42, XL: 20 } },
    { id: 'clean', owner: 'him', market: 'ozon', name: 'Очиститель универсальный', sku: 'HH-CLEAN', sizes: { '500 мл': 112, '1 л': 58 } },
    { id: 'hood', owner: 'otabek', market: 'ozon', name: 'Худи базовое', sku: 'OT-HOOD-02', sizes: { S: 24, M: 43, L: 38, XL: 16 } },
    { id: 'mats-wb', owner: 'rus', market: 'wb', name: 'Коврики EVA · чёрные', sku: 'EVA-BK-02', sizes: { S: 25, M: 70, L: 40 } },
    { id: 'foam', owner: 'him', market: 'wb', name: 'Активная пена', sku: 'HH-FOAM', sizes: { '500 мл': 65, '1 л': 35 } },
    { id: 'shirt', owner: 'otabek', market: 'wb', name: 'Футболка базовая', sku: 'OT-TEE-01', sizes: { S: 14, M: 27, L: 34 } },
  ],
  orders: [
    { id: '101', product: 'mats', size: 'M', qty: 18, destination: 'Невинномысск', status: 'reserved', created: '2026-12-09' },
    { id: '100', product: 'clean', size: '500 мл', qty: 24, destination: 'Ростов-на-Дону', status: 'shipped', created: '2026-12-08', shipped: '2026-12-08' },
    { id: '102', product: 'shirt', size: 'M', qty: 8, destination: 'Краснодар', status: 'reserved', created: '2026-12-09' },
  ],
  payments: [
    { owner: 'rus', name: 'Хранение · декабрь', amount: 2400, paid: false },
    { owner: 'him', name: 'Упаковка и маркировка', amount: 3200, paid: true },
    { owner: 'otabek', name: 'Приёмка и пересчёт', amount: 1800, paid: true },
  ],
  pickups: [],

};

export const sum = numbers => numbers.reduce((total, number) => total + number, 0);
export const date = () => new Date().toLocaleDateString('sv-SE');
export const reserved = (state, product, size) => sum(state.orders
  .filter(order => order.product === product && holdsStock(order.status) && (size === undefined || order.size === size))
  .map(order => order.qty));
export const available = (state, product, size) => product.sizes[size] - reserved(state, product.id, size);

export function reserve(state, { product: id, size, qty, method, cluster, destination = '' }) {
  const product = state.products.find(item => item.id === id);
  if (!product || !Object.hasOwn(product.sizes, size) || !Number.isSafeInteger(qty) ||
      qty < 1 || qty > available(state, product, size)) {
    throw new Error('Проверьте товар, размер и количество.');
  }
  const route = [method, cluster, destination].map(value => typeof value === 'string' ? value.trim() : '');
  if (!route[0] || !route[1] || route.some(value => value.length > 100)) {
    throw new Error('Укажите способ поставки и кластер.');
  }
  state.orders.unshift({ id: String(Math.max(100, ...state.orders.map(order => Number(order.id))) + 1),
    product: id, size, qty, method: route[0], cluster: route[1], destination: route[2], status: 'reserved', created: date() });
}

export function changeOrder(state, id, status) {
  const order = state.orders.find(item => item.id === id);
  if (!order || !holdsStock(order.status) || (status !== 'canceled' && orderSteps[order.status] !== status)) {
    throw new Error('Заявка уже обработана или недоступна.');
  }
  if (status === 'shipped') {
    const product = state.products.find(item => item.id === order.product);
    if (!product || !(product.sizes[order.size] >= order.qty)) throw new Error('Недостаточно товара для отгрузки.');
    product.sizes[order.size] -= order.qty;
    order.shipped = date();
  }
  order.status = status;
}
