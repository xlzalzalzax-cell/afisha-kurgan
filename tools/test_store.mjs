/* Тесты логики афиши: node tools/test_store.mjs
   Часовой пояс процесса намеренно не курганский — проверяем, что даты берутся
   из Asia/Yekaterinburg, а не из локальной зоны устройства. */

import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const appData = join(here, '..', 'app', 'data');

const data = JSON.parse(readFileSync(join(appData, 'events.json'), 'utf8'));
const venues = JSON.parse(readFileSync(join(appData, 'venues.json'), 'utf8'));

globalThis.window = { AFISHA_DATA: { ...data, venues: venues.venues } };
const S = require(join(here, '..', 'app', 'js', 'store.js'));

let passed = 0;
const failures = [];
function check(name, cond, extra = '') {
  if (cond) passed++;
  else failures.push(`${name}${extra ? ' — ' + extra : ''}`);
}
const eq = (name, a, b) => check(name, JSON.stringify(a) === JSON.stringify(b), `получено ${JSON.stringify(a)}, ожидалось ${JSON.stringify(b)}`);

// ── данные ────────────────────────────────────────────────
check('события загружены', S.events.length > 0, `len=${S.events.length}`);
check('площадки загружены', S.venues.length >= 5, `len=${S.venues.length}`);
check('у всех событий есть площадка', S.events.every((e) => !!S.venueById(e.venue_id)));
check('ids уникальны', new Set(S.events.map((e) => e.id)).size === S.events.length);

// ── даты и пояс ───────────────────────────────────────────
eq('dateKey не зависит от пояса', S.dateKey('2026-12-05T15:00:00+05:00'), '2026-12-05');
eq('fmtTime', S.fmtTime('2026-12-05T15:00:00+05:00'), '15:00');
eq('fmtTime поздний вечер', S.fmtTime('2026-12-07T21:30:00+05:00'), '21:30');
eq('fmtDay', S.fmtDay('2026-12-05T15:00:00+05:00'), '5 декабря');
eq('fmtLongDate', S.fmtLongDate('2026-12-05T15:00:00+05:00'), 'сб, 5 декабря · 15:00');
eq('день недели субботы', S.parts('2026-12-05T15:00:00+05:00').wd, 6);

const now = new Date('2026-12-05T10:00:00+05:00');
check('isToday', S.isToday('2026-12-05T19:00:00+05:00', now));
check('isTomorrow', S.isTomorrow('2026-12-06T12:00:00+05:00', now));
check('isPast для прошедшего', S.isPast('2026-12-04T19:00:00+05:00', now));
check('не isPast для сегодняшнего вечера', !S.isPast('2026-12-05T19:00:00+05:00', now));
check('выходные включают 5 и 6 декабря', ['2026-12-05', '2026-12-06'].every((k) => S.weekendKeys(now).has(k)),
  [...S.weekendKeys(now)].join(','));
eq('dayLabel сегодня', S.dayLabel('2026-12-05T18:00:00+05:00', now), 'Сегодня');
eq('dayLabel завтра', S.dayLabel('2026-12-06T18:00:00+05:00', now), 'Завтра');

// ── цены ─────────────────────────────────────────────────
eq('цена одного билета', S.priceLabel({ price_min: 600, price_max: 600 }), '600 ₽');
eq('цена диапазоном', S.priceLabel({ price_min: 1200, price_max: 2600 }), 'от 1 200 ₽');
eq('бесплатно', S.priceLabel({ is_free: true, price_min: 0, price_max: 0 }), 'Бесплатно');
eq('цена неизвестна', S.priceLabel({}), 'Цена на сайте');
eq('диапазон', S.priceRange({ price_min: 350, price_max: 500 }), '350 ₽ – 500 ₽');
eq('склонение 1', S.plural(1, 'событие', 'события', 'событий'), 'событие');
eq('склонение 3', S.plural(3, 'событие', 'события', 'событий'), 'события');
eq('склонение 11', S.plural(11, 'событие', 'события', 'событий'), 'событий');

// ── фильтры ──────────────────────────────────────────────
const all = S.selectEvents({ filter: 'all', now });
const today = S.selectEvents({ filter: 'today', now });
const weekend = S.selectEvents({ filter: 'weekend', now });
const free = S.selectEvents({ filter: 'free', now });

check('фильтр «все» непустой', all.length > 0, `len=${all.length}`);
check('«сегодня» ⊆ «все»', today.every((e) => all.includes(e)));
check('«выходные» ⊆ «все»', weekend.every((e) => all.includes(e)));
check('«сегодня» ⊆ «выходные» (5 декабря — суббота)', today.every((e) => weekend.includes(e)));
check('в «сегодня» только те, что идут 5 декабря',
  today.every((e) => S.displayDay(e, now) === '2026-12-05'),
  today.filter((e) => S.displayDay(e, now) !== '2026-12-05').map((e) => e.title).slice(0, 3).join(', '));
check('в «выходные» только те, что задевают сб/вс',
  weekend.every((e) => S.occurrenceDays(e).some((day) => S.weekendKeys(now).has(day))));
check('в «бесплатно» только бесплатные', free.every((e) => e.is_free));
check('прошедшие не попадают',
  all.every((e) => !S.isPast(e.date_start, now) || (e.date_end || '') >= '2026-12-05'));

const counts = S.filterCounts(now, null);
eq('счётчик «все» совпадает с выборкой', counts.all, all.length);
eq('счётчик «сегодня» совпадает', counts.today, today.length);

// ── поиск ────────────────────────────────────────────────
const search = S.selectEvents({ filter: 'all', now, query: 'балет' });
check('поиск «балет» находит Щелкунчика', search.some((e) => /щелкунчик/i.test(e.title)), search.map((e) => e.title).join(' | '));
eq('поиск по пустой строке = все', S.selectEvents({ filter: 'all', now, query: '   ' }).length, all.length);
check('поиск по площадке', S.selectEvents({ filter: 'all', now, query: 'драмтеатр' }).length > 0);
check('поиск по залу', S.selectEvents({ filter: 'all', now, query: 'камерный' }).length > 0);
check('бессмысленный запрос пуст', S.selectEvents({ filter: 'all', now, query: 'кккккк' }).length === 0);

// ── сортировка и группировка ─────────────────────────────
const byPrice = S.sortEvents(all, 'price', null);
check('сортировка по цене', byPrice.every((e, i) => i === 0 || (e.price_min ?? 1e9) >= (byPrice[i - 1].price_min ?? 1e9)));
const groups = S.groupByDay(all, now);
check('группы по дням не пустые', groups.length > 0 && groups.every((g) => g.items.length > 0));
check('группы в хронологическом порядке',
  groups.every((g, i) => i === 0 || g.key >= groups[i - 1].key));
eq('сумма групп = число событий', groups.reduce((n, g) => n + g.items.length, 0), all.length);

// ── расстояния ───────────────────────────────────────────
const fil = S.venueById('ven-filarmonia');
const drama = S.venueById('ven-drama');
const d = S.distanceKm(fil, drama);
check('расстояние филармония—драмтеатр 0.5–1.5 км', d > 0.5 && d < 1.5, `${d.toFixed(2)} км`);
check('формат метрах', S.fmtDistance(0.42).endsWith('м'), S.fmtDistance(0.42));
check('формат километрах', S.fmtDistance(1.24).includes('км'), S.fmtDistance(1.24));

// ── площадки ─────────────────────────────────────────────
const vc = S.venueCounts(now);
check('у филармонии есть события', (vc.get('ven-filarmonia') || 0) > 0);
check('heroEvent — ближайшее событие площадки', S.heroEvent('ven-filarmonia', now).date_start <= S.venueEvents('ven-filarmonia', now)[1].date_start);

console.log(`\n${failures.length ? '✗' : '✓'} Тесты: ${passed} прошло, ${failures.length} упало`);
if (failures.length) {
  for (const f of failures) console.log('  ✗', f);
  process.exit(1);
}
