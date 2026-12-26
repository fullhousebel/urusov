const documentTitle = 'Документы и соглашения';
const awaitingApproval =
  '<p>Документы на утверждении. Доступ к кабинету откроется после их публикации и подтверждения.</p>';
const decisionLabels = {
  terms: ['Принимаю пользовательское соглашение', 'accepted'],
  privacy: ['С политикой конфиденциальности ознакомлен', 'acknowledged'],
  personal: ['Даю согласие на обработку персональных данных', 'granted'],
  optional_cookies: ['Разрешаю необязательные cookies', 'granted'],
  portrait: ['Разрешаю использовать фото в профиле', 'granted'],
};
const decisionStatus = {
  accepted: 'Принято',
  acknowledged: 'Ознакомление подтверждено',
  granted: 'Согласие дано',
  declined: 'Отказ',
  revoked: 'Согласие отозвано',
};

function readEdition(doc, extra = '') {
  return details(
    safe(doc.title) + ' · ред. ' + doc.version,
    '<div class="edition" tabindex="0">' + safe(doc.body) + '</div>' + extra,
  );
}
function documentLink() {
  return btn(documentTitle, async () => {
    const docs = Object.values(await api('documents'));
    sheet(documentTitle, docs.length ? docs.map((doc) => readEdition(doc)).join('') : awaitingApproval);
  });
}
function profileDocuments() {
  return (
    '<details id="profile-documents"><summary>' +
    documentTitle +
    '</summary><div class="stack"></div></details>'
  );
}
async function loadProfileDocuments() {
  const panel = this.lastElementChild;
  if (!this.open || panel.childElementCount) return;
  panel.innerHTML = '<small role="status">Загружаем документы…</small>';
  try {
    const docs = Object.values(await api('agreements'));
    if (this.isConnected)
      panel.innerHTML = docs.map((doc) => decisionPanel(doc, false)).join('') || awaitingApproval;
  } catch (error) {
    panel.textContent = error.message + ' Закрой список и открой снова.';
  }
}
function changeFor(doc, status) {
  return { revision: doc.revision, status };
}
async function decide(changes) {
  await api('agreements', changes);
  await refresh();
}
function decisionPanel(doc, first) {
  if (doc.kind === 'cookies') {
    const withdraw = doc.status === 'granted'
      ? btn('Отозвать прежнее согласие на необязательные cookies', () =>
          decide({ cookies: changeFor(doc, 'revoked') }),
        )
      : '';
    return '<section class="decision" data-kind="cookies">' + readEdition(doc) + withdraw + '</section>';
  }
  const [label, positive] = decisionLabels[doc.kind];
  const confirmed = doc.status === positive;
  const status = doc.status
    ? decisionStatus[doc.status] + ' · ' + dateTime(doc.stamp) + ' мск'
    : doc.required
      ? 'Нужно подтверждение'
      : 'Разрешение не дано';
  if (first && doc.required) {
    const decline = doc.status
      ? ''
      : action(
          bind(() => decide({ [doc.kind]: changeFor(doc, 'declined') })),
          'Отказаться',
          'link',
        );
    return (
      '<section class="decision required" data-kind="' +
      doc.kind +
      '">' +
      readEdition(doc, decline) +
      (confirmed
        ? '<small>' + status + '</small>'
        : (doc.status ? '<small>Отказ сохранён. Без подтверждения вход закрыт.</small>' : '') +
          tick(doc.kind, label, false, true)) +
      '</section>'
    );
  }
  let control = '';
  if (confirmed && !doc.required) {
    control = btn(doc.kind === 'portrait' ? 'Отозвать и удалить фото' : 'Отозвать согласие', () =>
      decide({ [doc.kind]: changeFor(doc, 'revoked') }),
    );
  } else if (doc.kind === 'optional_cookies') {
    control = btn(label, () => decide({ [doc.kind]: changeFor(doc, positive) }));
    if (!doc.status) control += btn('Отказаться', () => decide({ [doc.kind]: changeFor(doc, 'declined') }));
  }
  return (
    '<section class="decision stack" data-kind="' +
    doc.kind +
    '"><small>' +
    (doc.required ? 'Обязательно' : 'По желанию') +
    ' · ' +
    status +
    '</small>' +
    readEdition(doc) +
    control +
    '</section>'
  );
}
function gate() {
  const docs = Object.values(data.pending).filter((d) => d.required);
  const body = !docs.length
    ? awaitingApproval + btn('Обновить', () => refresh())
    : '<small>Нажми на название, чтобы прочитать документ.</small>' +
      form(
        docs.map((d) => decisionPanel(d, true)).join('') +
          readEdition(data.pending.cookies),
        'Подтвердить и продолжить',
        (f) => {
          const changes = {};
          for (const d of docs) {
            if (f[d.kind]) changes[d.kind] = changeFor(d, decisionLabels[d.kind][1]);
          }
          return decide(changes);
        },
      );
  sheet(
    documentTitle,
    body +
      action(
        bind(() => send('logout', {}, dialog)),
        'Выйти из аккаунта',
        'link',
      ),
  );
  dialog.querySelector('.sheet-head button').remove();
  dialog.querySelector('h2').id = 'legal-title';
  dialog.setAttribute('aria-labelledby', 'legal-title');
  const heading = dialog.querySelector('h2');
  heading.tabIndex = -1;
  heading.focus();
}
async function addPortrait() {
  const { portrait } = await api('agreements');
  const ask = portrait.status !== 'granted';
  sheet(
    data.avatar ? 'Заменить фото' : 'Добавить фото',
    form(
      (ask
        ? readEdition(portrait) + tick('portrait', decisionLabels.portrait[0], false, true)
        : '') +
        input('portraitFile', 'Фото профиля', 'file', '', false, 'accept="image/jpeg,image/png,image/webp"'),
      'Сохранить фото',
      async (f) => {
        if (ask && !f.portrait) throw Error('Для добавления фото нужно согласие.');
        await api('avatar', f.portraitFile, undefined, ask ? portrait.revision : undefined);
        await refresh();
      },
    ) +
      (ask
        ? btn('Отказаться', () =>
            portrait.status === 'declined'
              ? dialog.close()
              : decide({ portrait: changeFor(portrait, 'declined') }),
          )
        : ''),
  );
}
function avatarControl() {
  const face = data.avatar ? '<img src="/api/avatar" alt="Моя фотография">' : icon('UserRound', 34);
  return (
    '<div class="avatar">' +
    face +
    '</div>' +
    btn(data.avatar ? 'Заменить фото' : 'Добавить фото', addPortrait) +
    (data.avatar
      ? btn('Удалить фото', async () => {
          await api('avatar', new File([], 'empty'));
          await refresh();
        })
      : '')
  );
}
