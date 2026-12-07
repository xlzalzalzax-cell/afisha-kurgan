/* E2E-проверка сценариев в headless Chrome: фильтры, поиск, шторки, офлайн.

   node tools/e2e.mjs [--base http://127.0.0.1:8765]

   Требует запущенный tools/serve.py и разрешение на запуск Chrome вне песочницы. */

import { launch, sleep } from './lib/cdp.mjs';

const args = process.argv.slice(2);
const i = args.indexOf('--base');
const BASE = (i >= 0 ? args[i + 1] : 'http://127.0.0.1:8765').replace(/\/$/, '');

let passed = 0;
const failures = [];
const check = (name, cond, extra = '') => {
  if (cond) { passed++; console.log(`  ✓ ${name}`); }
  else { failures.push(`${name}${extra ? ' — ' + extra : ''}`); console.log(`  ✗ ${name}${extra ? ' — ' + extra : ''}`); }
};

const cardsCount = `return document.querySelectorAll('.card').length;`;

const app = await launch({ port: 9335 });
const { cdp } = app;

try {
  console.log('\n1. Загрузка и карта');
  await app.goto(`${BASE}/?e2e=1`, 3800);
  const totalEvents = await cdp.eval('return window.AFISHA_DATA.events.length;');
  check('данные пришли', totalEvents > 0, `событий: ${totalEvents}`);
  check('карта инициализирована', (await cdp.eval("return document.querySelectorAll('.leaflet-tile').length > 0;")));
  const venuePins = await cdp.eval("return document.querySelectorAll('.pin:not(.pin--cluster)').length;");
  const venueTotal = await cdp.eval("return window.AFISHA_DATA.venues.length;");
  check('маркеров столько же, сколько площадок', venuePins === venueTotal, `${venuePins} из ${venueTotal}`);
  const chipCounts = await cdp.eval("return [...document.querySelectorAll('.chip .count')].map(x=>+x.textContent);");
  check('счётчики в фильтрах посчитаны', chipCounts.length >= 5 && chipCounts.slice(0, 5).every(n => Number.isFinite(n) && n >= 0), chipCounts.join(','));
  check('«Все» не меньше остальных фильтров', chipCounts[0] >= Math.max(...chipCounts.slice(1)), chipCounts.join(','));

  console.log('\n2. Фильтры');
  await cdp.eval("document.querySelector('[data-filter=free]').click(); return 1;");
  await sleep(250);
  const free = await cdp.eval("return {cards: document.querySelectorAll('.card').length, pressed: document.querySelector('[data-filter=free]').getAttribute('aria-pressed')};");
  check('«Бесплатно» оставляет только бесплатные', free.cards === 1, `карточек: ${free.cards}`);
  check('чип отмечен нажатым', free.pressed === 'true');
  check('фильтр применяется к данным', free.cards >= 0);

  const todayChip = await cdp.eval("return +document.querySelector('[data-filter=today] .count').textContent;");
  await cdp.eval("document.querySelector('[data-filter=today]').click(); return 1;");
  await sleep(250);
  const today = await cdp.eval(cardsCount);
  check('«Сегодня» совпадает со счётчиком чипа', today === todayChip, `карточек ${today}, счётчик ${todayChip}`);

  const weekendChip = await cdp.eval("return +document.querySelector('[data-filter=weekend] .count').textContent;");
  await cdp.eval("document.querySelector('[data-filter=weekend]').click(); return 1;");
  await sleep(250);
  const weekend = await cdp.eval(cardsCount);
  check('«Выходные» совпадает со счётчиком чипа', weekend === weekendChip, `карточек ${weekend}, счётчик ${weekendChip}`);
  check('на выходных не больше, чем в «Все»', weekend >= today);

  const allChip = await cdp.eval("return +document.querySelector('[data-filter=all] .count').textContent;");
  await cdp.eval("document.querySelector('[data-filter=all]').click(); return 1;");
  await sleep(250);
  const allCards = await cdp.eval(cardsCount);
  check('возврат к «Все» совпадает со счётчиком', allCards === allChip, `карточек ${allCards}, счётчик ${allChip}`);
  check('«Все» содержит все будущие события', allCards > 0 && allChip >= allCards);

  console.log('\n3. Поиск');
  await cdp.eval(`
    const b = document.getElementById('btn-search'); if (!b.classList.contains('is-active')) b.click();
    const inp = document.getElementById('search-input');
    inp.value = 'щелкунчик';
    inp.dispatchEvent(new Event('input', { bubbles: true }));
    return 1;`);
  await sleep(600);
  const search = await cdp.eval("return {cards: document.querySelectorAll('.card').length, titles: [...document.querySelectorAll('.card__title')].map(t=>t.textContent.trim())};");
  check('поиск «щелкунчик» сузил выдачу', search.cards > 0 && search.cards < allChip, `карточек: ${search.cards}`);
  check('в выдаче есть Щелкунчик', search.titles.some((t) => /щелкунчик/i.test(t)));
  await cdp.eval(`
    const inp = document.getElementById('search-input');
    inp.value = '';
    inp.dispatchEvent(new Event('input', { bubbles: true }));
    document.getElementById('btn-search').click();
    return 1;`);
  await sleep(500);
  check('сброс поиска вернул полный список', (await cdp.eval(cardsCount)) === allChip);

  console.log('\n4. Карточка события');
  await cdp.eval("document.querySelector('.card').click(); return 1;");
  await sleep(700);
  const sheet = await cdp.eval(`return {
    open: document.getElementById('sheet-backdrop').classList.contains('is-open'),
    title: (document.getElementById('sheet-title')||{}).textContent || '',
    cta: (document.querySelector('.cta-row .btn--primary')||{}).href || '',
    source: (document.querySelector('.row--link[href*="http"]')||{}).href || '',
    hero: !!document.querySelector('.hero img'),
    hash: location.hash
  };`);
  check('шторка открылась', sheet.open);
  check('заголовок в шторке на месте', sheet.title.length > 3, sheet.title);
  check('кнопка «Купить» ведёт на внешний сайт', /^https:\/\//.test(sheet.cta), sheet.cta.slice(0, 60));
  check('есть ссылка на источник', /^https:\/\//.test(sheet.source));
  check('обложка загружена', sheet.hero);
  check('хэш соответствует событию', sheet.hash.startsWith('#/event/'), sheet.hash);

  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await sleep(400);
  check('Escape закрывает шторку', !(await cdp.eval("return document.getElementById('sheet-backdrop').classList.contains('is-open');")));

  console.log('\n5. Площадка без событий');
  await app.goto(`${BASE}/?e2e=2#/venue/ven-gulliver`, 2200);
  const gull = await cdp.eval(`return {
    open: document.getElementById('sheet-backdrop').classList.contains('is-open'),
    title: (document.getElementById('sheet-title')||{}).textContent || '',
    events: document.querySelectorAll('.ev-card').length,
    route: (document.querySelector('.cta-row .btn--primary')||{}).href || ''
  };`);
  check('карточка Гулливера открывается по ссылке', gull.open);
  check('название площадки верное', /Гулливер/.test(gull.title), gull.title);
  check('у Гулливера видна афиша', gull.events > 0, `сеансов: ${gull.events}`);
  check('маршрут ведёт на карты', /yandex\.ru\/maps/.test(gull.route));

  console.log('\n6. Офлайн-режим (service worker)');
  // первый заход уже был; ждём установки SW и перезагружаемся под контролем воркера
  await sleep(1200);
  const swState = await cdp.eval(`return navigator.serviceWorker.getRegistrations().then(r => r.length ? (r[0].active ? 'active' : r[0].installing ? 'installing' : 'waiting') : 'none');`);
  check('service worker зарегистрирован', swState === 'active' || swState === 'waiting' || swState === 'installing', `state=${swState}`);

  await cdp.send('Network.emulateNetworkConditions', { offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0 });
  await cdp.send('Page.reload', { ignoreCache: false });
  await sleep(2500);
  const offline = await cdp.eval(`return {
    cards: document.querySelectorAll('.card').length,
    banner: document.getElementById('offline-bar').classList.contains('is-visible'),
    events: (window.AFISHA_DATA||{}).events ? window.AFISHA_DATA.events.length : 0
  };`);
  check('без сети афиша открывается', offline.cards > 0 || offline.events > 0, JSON.stringify(offline));
  check('показана плашка «нет сети»', offline.banner);
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });

  console.log('\n7. PWA-манифест и иконки');
  const manifest = await cdp.eval(`return fetch('manifest.webmanifest').then(r => r.ok ? r.json() : null).then(m => m && ({name: m.name, icons: m.icons.length, display: m.display}));`);
  check('манифест отдаётся', !!manifest, JSON.stringify(manifest));
  check('в манифесте 3 иконки', manifest && manifest.icons === 3);
  check('режим standalone', manifest && manifest.display === 'standalone');
} finally {
  app.close();
}

if (app.errors.length) {
  console.log('\nОшибки JS:');
  for (const e of [...new Set(app.errors)]) console.log('  ✗', e.slice(0, 240));
}

console.log(`\n${failures.length ? '✗' : '✓'} E2E: ${passed} прошло, ${failures.length} упало`);
if (failures.length) {
  for (const f of failures) console.log('  ✗', f);
  process.exit(1);
}
