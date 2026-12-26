const documentTitle = 'Документы и соглашения';
const awaitingApproval =
  '<p>Документы на утверждении. Доступ к кабинету откроется после их публикации и подтверждения.</p>';
const decisionLabels = {
  terms: ['Принимаю условия', 'accepted'],
  privacy: ['С политикой ознакомился', 'acknowledged'],
  personal: ['Даю согласие на обработку персональных данных', 'granted'],
  cookies: ['Разрешаю необязательные cookies', 'granted'],
  portrait: ['Разрешаю использовать фото в профиле', 'granted'],
  publication: ['Разрешаю публичное распространение фото', 'granted'],
};
const decisionStatus = {
  accepted: 'Принято',
  acknowledged: 'Ознакомление подтверждено',
  granted: 'Согласие дано',
  declined: 'Отказ',
  revoked: 'Согласие отозвано',
};

function readEdition(doc) {
  return details(
    safe(doc.title) + ' · ред. ' + doc.version,
    '<div class="edition">' + safe(doc.body) + '</div>',
  );
}
function documentLink() {
  return btn(documentTitle, async () => {
    const docs = Object.values(await api(data && !data.setup ? 'agreements' : 'documents'));
    sheet(
      documentTitle,
      !docs.length
        ? awaitingApproval
        : docs.map((doc) => (data && !data.setup ? decisionPanel(doc, false) : readEdition(doc))).join(''),
    );
  });
}
function changeFor(doc, status) {
  return { revision: doc.revision, status };
}
async function decide(changes) {
  await api('agreements', changes);
  await refresh();
}
function decisionPanel(doc, first) {
  const [label, positive] = decisionLabels[doc.kind];
  const confirmed = doc.status === positive;
  const status = doc.status
    ? decisionStatus[doc.status] + ' · ' + dateTime(doc.stamp) + ' мск'
    : doc.required
      ? 'Нужно подтверждение'
      : 'Разрешение не дано';
  let control = '';
  if (confirmed && !doc.required) {
    control = btn(doc.kind === 'portrait' ? 'Отозвать и удалить фото' : 'Отозвать согласие', () =>
      decide({ [doc.kind]: changeFor(doc, 'revoked') }),
    );
  } else if (!confirmed && doc.required && first) {
    control = tick(doc.kind, label, false, true);
    if (!doc.status)
      control += action(
        bind(() => decide({ [doc.kind]: changeFor(doc, 'declined') })),
        'Отказаться',
        'link',
      );
  } else if (!confirmed && !doc.required) {
    if (first) {
      control = select(
        doc.kind,
        label,
        [
          ['', 'Без согласия'],
          ['declined', 'Отказываюсь'],
          ['granted', 'Разрешаю'],
        ],
        '',
        true,
      );
    } else {
      control = btn(label, () => decide({ [doc.kind]: changeFor(doc, positive) }));
      if (!doc.status) control += btn('Отказаться', () => decide({ [doc.kind]: changeFor(doc, 'declined') }));
    }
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
  const docs = Object.values(data.pending);
  const body = !docs.length
    ? awaitingApproval + btn('Обновить', () => refresh())
    : '<p>Нажми на название, чтобы прочитать документ. Для входа нужны только обязательные подтверждения.</p>' +
      form(
        docs
          .filter((d) => d.required)
          .map((d) => decisionPanel(d, true))
          .join('') +
          '<h2>По желанию</h2><small>Без разрешения необязательные cookies и фото отключены. Выбор можно изменить в профиле.</small>' +
          docs
            .filter((d) => !d.required)
            .map((d) => decisionPanel(d, true))
            .join(''),
        'Подтвердить и продолжить',
        (f) => {
          const changes = {};
          for (const d of docs) {
            const status = d.required ? f[d.kind] && decisionLabels[d.kind][1] : f[d.kind];
            if (status && status !== d.status) changes[d.kind] = changeFor(d, status);
          }
          return decide(changes);
        },
      );
  sheet(documentTitle, body + op('Выйти из аккаунта', 'logout', {}));
  dialog.querySelector('.sheet-head button').remove();
  dialog.querySelector('h2').id = 'legal-title';
  dialog.setAttribute('aria-labelledby', 'legal-title');
}
function avatarControl() {
  const face = data.avatar ? '<img src="/api/avatar" alt="Моя фотография">' : icon('UserRound', 34);
  return (
    '<div class="avatar">' +
    face +
    '</div>' +
    (!data.portrait
      ? '<small>Стандартная аватарка. Использование фото можно разрешить в разделе «Документы и соглашения».</small>'
      : form(
          input(
            'portraitFile',
            'Фото профиля',
            'file',
            '',
            false,
            'accept="image/jpeg,image/png,image/webp"',
          ),
          data.avatar ? 'Заменить фото' : 'Сохранить фото',
          async (f) => {
            await api('avatar', f.portraitFile);
            await refresh();
          },
        ) +
        (data.avatar
          ? btn('Удалить фото', async () => {
              await api('avatar', new File([], 'empty'));
              await refresh();
            })
          : ''))
  );
}
