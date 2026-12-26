const appBuild = document.querySelector('meta[name=urusov-build]').content;
const standalone = matchMedia('(display-mode: standalone)');
let installEvent,
  installedHere = false;
function installed() {
  return installedHere || standalone.matches || navigator.standalone === true;
}
const apple =
  /iPhone|iPod|iPad/.test(navigator.userAgent) ||
  (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const bannerPreference = 'urusov.hideInstall';
let bannerClosed = false;
function installHint() {
  if (apple) return 'iPhone и iPad · Добавь через меню «Поделиться» в Safari.';
  const device = /Android/.test(navigator.userAgent) ? 'Android · ' : '';
  return device + (installEvent ? 'Можно установить прямо сейчас.' : 'Установка через меню браузера.');
}
function installControl() {
  return (
    '<div id="install-control">' +
    (installed()
      ? '<b role="status">Установлено</b>'
      : cta(bind(installApp), 'Установить приложение') +
        '<small role="status">' +
        installHint() +
        '</small>') +
    '</div>'
  );
}
function hideBanner(permanent) {
  bannerClosed = true;
  document.querySelector('#install-banner')?.remove();
  if (permanent) {
    try {
      localStorage.setItem(bannerPreference, '1');
    } catch {
      sheet(
        'Баннер скрыт',
        '<p>Браузер запрещает сохранять настройки. После перезагрузки баннер может появиться снова.</p>',
      );
    }
  }
}
function installBanner() {
  if (installed() || bannerClosed) return '';
  try {
    if (localStorage.getItem(bannerPreference) === '1') return '';
  } catch {
    // The browser may disable storage even when the page works online.
  }
  return (
    '<aside id="install-banner" aria-label="Установка УРУСОВ">' +
    '<img src="media/touch-180.png" alt="" width="44" height="44">' +
    '<div><b>УРУСОВ на главном экране</b><small role="status">' +
    installHint() +
    '</small></div>' +
    round(
      bind(() => hideBanner(false)),
      'X',
      'Скрыть до обновления страницы',
    ) +
    '<div class="install-actions">' +
    cta(bind(installApp), apple ? 'Как установить' : 'Установить') +
    action(
      bind(() => hideBanner(true)),
      'Больше не показывать',
      'link',
    ) +
    '</div></aside>'
  );
}
function showInstalled() {
  const banner = document.querySelector('#install-banner');
  if (banner) {
    if (installed()) banner.remove();
    else banner.querySelector('small').textContent = installHint();
  }
  const node = document.querySelector('#install-control');
  if (node) node.outerHTML = installControl();
}
window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  installEvent = event;
  showInstalled();
});
window.addEventListener('appinstalled', () => {
  installedHere = true;
  installEvent = null;
  showInstalled();
});
standalone.addEventListener?.('change', showInstalled);
async function installApp() {
  if (!apple && installEvent) {
    const prompt = installEvent;
    installEvent = null;
    showInstalled();
    try {
      await prompt.prompt();
      return;
    } catch {
      /* Browser menu remains available. */
    }
  }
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
