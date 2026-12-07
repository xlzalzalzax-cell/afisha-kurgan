/* Проверка веб-админки в headless Chrome: рендер, редактор, создание, скриншоты.

   node tools/shots_admin.mjs --base http://127.0.0.1:8792 --token test-token --out ../assets/admin

   Требует запущенного tools/admin_server.py (см. tools/test_admin_ui.py). */

import { launch, sleep } from './lib/cdp.mjs';
import { writeFileSync, mkdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const arg = (name, def) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : def;
};

const BASE = arg('--base', 'http://127.0.0.1:8792').replace(/\/$/, '');
const TOKEN = arg('--token', 'test-token');
const OUT = join(here, '..', arg('--out', 'shots'));
const LOGIN = arg('--login', '');
const PASSWORD = arg('--password', '');
const PAGE = LOGIN ? `${BASE}/admin/` : `${BASE}/admin/?token=${encodeURIComponent(TOKEN)}`;

mkdirSync(OUT, { recursive: true });

let passed = 0;
const failures = [];
const check = (name, cond, extra = '') => {
  if (cond) { passed++; console.log(`  ✓ ${name}`); }
  else { failures.push(name); console.log(`  ✗ ${name}${extra ? ' — ' + extra : ''}`); }
};

const app = await launch({ port: 9337, width: 1280, height: 900 });
const { cdp } = app;

async function shot(name) {
  const { data } = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 86 });
  writeFileSync(join(OUT, `${name}.jpg`), Buffer.from(data, 'base64'));
  console.log(`  · ${name}.jpg`);
}

try {
  console.log('1. Загрузка админки');
  await app.goto(PAGE, 2400);

  if (LOGIN) {
    const form = await cdp.eval(`return {
      visible: getComputedStyle(document.getElementById('modal')).display !== 'none',
      hasForm: !!document.getElementById('login-form'),
    };`);
    check('форма входа показана вместо списка', form.visible && form.hasForm);
    await shot('admin-00-login');

    await cdp.eval(`const f = document.getElementById('login-form'); f.login.value = '${LOGIN}'; f.password.value = 'неверный-пароль'; f.requestSubmit(); return 1;`);
    await sleep(900);
    const bad = await cdp.eval(`return {
      shown: !document.getElementById('login-error').hidden,
      text: (document.getElementById('login-error') || {}).textContent || '',
    };`);
    check('неверный пароль даёт понятную ошибку', bad.shown && bad.text.length > 3, bad.text);

    await cdp.eval(`const f = document.getElementById('login-form'); f.login.value = '${LOGIN}'; f.password.value = '${PASSWORD}'; f.requestSubmit(); return 1;`);
    await sleep(1600);
    const after = await cdp.eval(`return {
      modal: getComputedStyle(document.getElementById('modal')).display,
      badge: ((document.getElementById('user-badge') || {}).textContent || '').trim(),
      items: document.querySelectorAll('.item').length,
      sub: ((document.getElementById('sub') || {}).textContent || ''),
    };`);
    check('вход выполнен, форма скрылась', after.modal === 'none');
    check('в шапке видно имя администратора', after.badge.length > 0, after.badge);
    check('после входа загрузился список', after.items > 0, `строк: ${after.items}`);
    check('подпись со счётчиками появилась', /опубликовано/.test(after.sub), after.sub);
  }

  const boot = await cdp.eval(`return {
    sub: (document.getElementById('sub')||{}).textContent || '',
    chips: [...document.querySelectorAll('.chip')].map(c => c.textContent.replace(/\\s+/g,' ').trim()),
    items: document.querySelectorAll('.item').length,
    drafts: document.querySelectorAll('.item--draft').length,
    tokenInUrl: location.search.includes('token'),
    modalVisible: getComputedStyle(document.getElementById('modal')).display !== 'none',
    editorVisible: getComputedStyle(document.getElementById('editor')).display !== 'none',
  };`);
  check('шапка показывает счётчики', /\d+ опубликовано/.test(boot.sub), boot.sub);
  if (!LOGIN) check('токен убран из адресной строки', !boot.tokenInUrl);
  check('модалка токена не висит поверх списка', !boot.modalVisible);
  check('редактор скрыт до выбора события', !boot.editorVisible);
  check('фильтры построены', boot.chips.length === 3, boot.chips.join(' | '));
  check('список черновиков не пуст', boot.drafts > 0, `черновиков: ${boot.drafts}`);
  check('черновики идут первыми (фильтр по умолчанию)', boot.items === boot.drafts);
  await shot('admin-01-list');

  console.log('\n2. Редактор черновика');
  await cdp.eval("document.querySelector('.item--draft').click(); return 1;");
  await sleep(500);
  const editor = await cdp.eval(`return {
    open: !document.getElementById('editor').hidden,
    title: document.querySelector('input[name=title]').value,
    date: document.querySelector('input[name=date_start]').value,
    venue: document.querySelector('select[name=venue_id]').value,
    publishVisible: !document.getElementById('btn-publish').hidden,
    hint: (document.getElementById('source-hint')||{}).textContent || '',
  };`);
  check('редактор открылся', editor.open);
  check('поля заполнены из записи', editor.title.length > 3 && editor.date.length === 16, `${editor.date}`);
  check('площадка выбрана', editor.venue.startsWith('ven-'), editor.venue);
  check('кнопка публикации доступна', editor.publishVisible);
  check('виден источник', editor.hint.includes('Источник'), editor.hint.slice(0, 60));
  await shot('admin-02-editor');

  console.log('\n3. Новое событие');
  await cdp.eval("document.getElementById('btn-close').click(); document.getElementById('btn-new').click(); return 1;");
  await sleep(400);
  const fresh = await cdp.eval(`return {
    open: !document.getElementById('editor').hidden,
    empty: document.querySelector('input[name=title]').value === '',
    saveLabel: document.getElementById('btn-save').textContent.trim(),
    publishHidden: document.getElementById('btn-publish').hidden,
  };`);
  check('форма создания открылась', fresh.open && fresh.empty);
  check('кнопка сохраняет и публикует', fresh.saveLabel.includes('Добавить'), fresh.saveLabel);
  check('кнопка публикации скрыта (её заменяет сохранение)', fresh.publishHidden);
  await shot('admin-03-new');

  console.log('\n4. Опубликованные');
  await cdp.eval("document.getElementById('btn-close').click(); document.querySelector('[data-filter=published]').click(); return 1;");
  await sleep(400);
  const pub = await cdp.eval(`return {
    shown: document.querySelectorAll('.item').length,
    drafts: document.querySelectorAll('.item--draft').length,
    publishHidden: document.getElementById('btn-publish').hidden,
  };`);
  check('во вкладке «Опубликованные» только они', pub.drafts === 0 && pub.shown > 0, `показано ${pub.shown}`);
  await cdp.eval("document.querySelector('.item').click(); return 1;");
  await sleep(400);
  const pubEditor = await cdp.eval("return document.getElementById('btn-publish').hidden;");
  check('у опубликованного нет кнопки «Опубликовать»', pubEditor);
  await cdp.eval("document.getElementById('btn-close').click(); return 1;");

  console.log('\n5. Поиск');
  await cdp.eval(`const s = document.getElementById('search'); s.value = 'щелкунчик'; s.dispatchEvent(new Event('input', {bubbles:true})); return 1;`);
  await sleep(300);
  const found = await cdp.eval(`return {
    items: document.querySelectorAll('.item').length,
    titles: [...document.querySelectorAll('.item__title')].map(t => t.textContent),
  };`);
  check('поиск сузил список', found.items > 0 && found.items < pub.shown, `${found.items}`);
  check('нашёл нужное', found.titles.some((t) => /щелкунчик/i.test(t)), found.titles.join(' | ').slice(0, 80));

  console.log('\n6. Мобильная вёрстка');
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await cdp.send('Page.navigate', { url: PAGE });
  await sleep(2200);
  const mobile = await cdp.eval(`return {
    items: document.querySelectorAll('.item').length,
    overflowX: document.documentElement.scrollWidth <= window.innerWidth + 1,
    sub: (document.getElementById('sub')||{}).textContent || '',
  };`);
  check('список отрисован на узком экране', mobile.items > 0);
  check('нет горизонтальной прокрутки', mobile.overflowX);
  await shot('admin-04-mobile');

  console.log('\n7. Выход из админки');
  await cdp.eval("document.getElementById('btn-logout').click(); return 1;");
  await sleep(900);
  const out = await cdp.eval(`return {
    modal: getComputedStyle(document.getElementById('modal')).display,
    badge: document.getElementById('user-badge').hidden,
    list: document.querySelectorAll('.item').length,
  };`);
  check('после выхода снова просят войти', out.modal !== 'none');
  check('имя пользователя скрыто', out.badge);
  check('список очищен', out.list === 0, `строк: ${out.list}`);

  if (app.errors.length) {
    console.log('\nОшибки JS:');
    for (const e of [...new Set(app.errors)]) console.log('  ✗', e.slice(0, 200));
  }
} finally {
  app.close();
}

console.log(`\n${failures.length ? '✗' : '✓'} Админка в браузере: ${passed} прошло, ${failures.length} упало`);
if (failures.length) process.exit(1);
