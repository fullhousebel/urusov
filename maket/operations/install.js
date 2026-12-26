const appBuild = document.querySelector('meta[name=urusov-build]').content;
const standalone = matchMedia('(display-mode: standalone)');
let installEvent,
  installedHere = false;
function installed() {
  return installedHere || standalone.matches || navigator.standalone === true;
}
function installControl() {
  return (
    '<div id="install-control">' +
    (installed() ? '<b role="status">Установлено</b>' : cta(bind(installApp), 'Установить приложение')) +
    '</div>'
  );
}
function showInstalled() {
  const node = document.querySelector('#install-control');
  if (node) node.outerHTML = installControl();
}
window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  installEvent = event;
  installedHere = false;
  showInstalled();
});
window.addEventListener('appinstalled', () => {
  installedHere = true;
  installEvent = null;
  showInstalled();
});
standalone.addEventListener?.('change', showInstalled);
async function installApp() {
  if (installEvent) {
    const prompt = installEvent;
    installEvent = null;
    try {
      await prompt.prompt();
      return;
    } catch {
      /* Browser menu remains available. */
    }
  }
  const apple =
    /iPhone|iPod|iPad/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  sheet(
    'Установить приложение',
    apple
      ? '<p>1. Открой эту страницу в Safari.</p><p>2. Нажми «Поделиться» и выбери «На экран Домой». Если пункт скрыт, нажми «Ещё».</p><p>3. Включи «Открывать как веб-приложение», если есть такой выбор, и нажми «Добавить».</p><small>Запусти УРУСОВ с экрана «Домой». Может понадобиться повторный вход.</small>'
      : '<p>В Chrome открой меню ⋮ и выбери «Установить приложение» или «Добавить на главный экран» → «Установить».</p><small>Если пункта нет, открой страницу в обычной вкладке обновлённого Chrome. Возможно, приложение уже установлено.</small>',
  );
}
if ('serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('./sw.js', { scope: './', updateViaCache: 'none' }).catch(() => {});
}
async function checkBuild() {
  if (document.hidden || document.querySelector('#app-update')) return;
  try {
    const response = await fetch('/api/build', { cache: 'no-store', credentials: 'omit' });
    if (!response.ok) return;
    const { build } = await response.json();
    if (!build || build === appBuild || document.querySelector('#app-update')) return;
    const update = document.createElement('button');
    update.id = 'app-update';
    update.className = 'cta';
    update.textContent = 'Доступна новая версия · Обновить';
    update.onclick = () => {
      if (confirm('При обновлении несохранённый ввод пропадёт. Обновить сейчас?')) location.reload();
    };
    document.body.append(update);
  } catch {
    /* Retry when connected. */
  }
}
window.addEventListener('pageshow', checkBuild);
window.addEventListener('online', checkBuild);
document.addEventListener('visibilitychange', checkBuild);
setInterval(checkBuild, 300000);
