/* Парсер QuickTickets: афиша всех курганских организаторов, у которых там продажи.

   node tools/parse_qt.mjs            # черновики в tools/out/drafts-qt.json
   node tools/parse_qt.mjs --debug    # показать распознанные сеансы
   node tools/parse_qt.mjs --no-posters

   Страницы рисуются скриптом, поэтому открываем их в Chrome и разбираем текст
   построчно: заголовок «Спектакль "В Стране слонов" 0+», затем сеансы
   «06 декабря (вс) 11:00»; пометка «(мест нет)» идёт следующей строкой.

   Постеры: у каждого спектакля один раз открывается его страница и берётся og:image. */

import { launch, sleep } from './lib/cdp.mjs';
import { writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const OUT = join(here, 'out');

const MONTHS = {
  января: 1, февраля: 2, марта: 3, апреля: 4, мая: 5, июня: 6,
  июля: 7, августа: 8, сентября: 9, октября: 10, ноября: 11, декабря: 12,
};

const ORGANIZERS = [
  { slug: 'kurgan-teatr-kukol-guliver', venue: 'ven-gulliver', label: 'Театр кукол «Гулливер»' },
  { slug: 'kurgan-filarmoniya', venue: 'ven-filarmonia', label: 'Филармония' },
  { slug: 'kurgan-teatr-dramy', venue: 'ven-drama', label: 'Театр драмы' },
  { slug: 'kurgan-dk-mashinostroitelej', venue: 'ven-dkm', label: 'ДК машиностроителей' },
  { slug: 'kurgan-ochen-malenkij-teatr', venue: 'ven-malenkiy-teatr', label: 'Очень маленький театр' },
  { slug: 'kurgan-teatr-kontekst', venue: 'ven-kontekst', label: 'Театр «Контекст»' },
];

const HORIZON_DAYS = 365;
const TITLE_RE = /^(?<prefix>спектакль|беби-спектакль|бэби-спектакль|концерт|шоу)?\s*[«"]?(?<name>[^«»"]{2,90})[»"]?\s*(?<age>\d{1,2}\+)?$/i;
const SESSION_RE = /^(?<day>\d{1,2})\s+(?<month>января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s*\([^)]*\)\s*(?<hour>\d{1,2}):(?<minute>\d{2})$/i;

const debug = process.argv.includes('--debug');
const withPosters = !process.argv.includes('--no-posters');

const pad = (n) => String(n).padStart(2, '0');

function makeId(dateIso, title) {
  let hash = 0;
  for (const ch of `${title}|${dateIso}`) hash = (hash * 31 + ch.charCodeAt(0)) % 1e9;
  return `ev-qt-${dateIso.slice(0, 10)}-${String(hash).padStart(6, '0')}`;
}

function isTitleLine(line) {
  if (line.length > 110) return false;
  if (/подробнее|мест нет|адрес|показать|очистить|мероприяти|билет|пушкинск|заказов|войти|регистрац/i.test(line)) return false;
  if (!/[«"]/.test(line)) return false;
  return TITLE_RE.test(line);
}

/** og:image со страницы спектакля — один запрос на постановку. */
async function fetchPoster(url, cache) {
  if (!url || cache.has(url)) return cache.get(url) || null;
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 12000);
    const res = await fetch(url, {
      headers: { 'User-Agent': 'Mozilla/5.0 AfishaKurganMVP/0.1' },
      signal: controller.signal,
    });
    clearTimeout(timer);
    if (!res.ok) { cache.set(url, null); return null; }
    const html = await res.text();
    const og = html.match(/<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["']/i)
      || html.match(/<meta[^>]+content=["']([^"']+)["'][^>]+property=["']og:image["']/i);
    const poster = og ? og[1] : null;
    cache.set(url, poster);
    return poster;
  } catch {
    cache.set(url, null);
    return null;
  }
}

const app = await launch({ port: 9356, width: 1280, height: 1100 });
const { cdp } = app;
const nowMs = Date.now();
const allDrafts = [];
const posterCache = new Map();

try {
  for (const org of ORGANIZERS) {
    const url = `https://quicktickets.ru/${org.slug}/`;
    await cdp.send('Page.navigate', { url });
    await sleep(7000);
    for (let i = 0; i < 5; i++) {
      await cdp.send('Runtime.evaluate', { expression: 'window.scrollBy(0, 1400)' });
      await sleep(1000);
    }

    let page = null;
    for (let attempt = 0; attempt < 3 && !page; attempt++) {
      try {
        page = await cdp.eval(`
          if (!document.body) return null;
          const lines = (document.body.innerText || '')
            .replace(/\\u00a0/g, ' ')
            .split('\\n').map((l) => l.trim()).filter(Boolean);
          const links = [...document.querySelectorAll('a[href*="/${org.slug}/"]')]
            .map((a) => ({ href: a.href, text: (a.innerText || '').trim() }))
            .filter((x) => x.text.length > 1 && !/reviews/.test(x.href));
          return { title: document.title, lines, links };
        `);
      } catch (e) {
        page = null;
      }
      if (!page && attempt < 2) await sleep(5000);
    }
    if (!page) {
      console.log(`\n${org.label}: страница не загрузилась (возможна защита DDoS-Guard) — пропускаю`);
      continue;
    }
    const { lines, links } = page;
    let current = null;
    let soldOutNext = false;
    let cards = 0;
    const orgDrafts = [];

    const pushSession = (session) => {
      if (!current || soldOutNext) return;
      const month = MONTHS[session.groups.month.toLowerCase()];
      const day = +session.groups.day;
      const hour = +session.groups.hour;
      const minute = +session.groups.minute;
      const now = new Date(nowMs);
      let year = now.getUTCFullYear();
      let dt = Date.UTC(year, month - 1, day, hour - 5, minute);
      if (dt < nowMs - 30 * 86400e3) {
        year += 1;
        dt = Date.UTC(year, month - 1, day, hour - 5, minute);
      }
      if (dt < nowMs || dt > nowMs + HORIZON_DAYS * 86400e3) return;

      const iso = `${year}-${pad(month)}-${pad(day)}T${pad(hour)}:${pad(minute)}:00+05:00`;
      const id = makeId(iso, current.title);
      if (orgDrafts.some((d) => d.id === id)) return;

      orgDrafts.push({
        id,
        title: current.title,
        genre: current.genre,
        date_start: iso,
        venue_id: org.venue,
        hall: null,
        price_min: null,
        price_max: null,
        is_free: false,
        price_text: null,
        age_limit: current.age,
        description: null,
        image_url: null,
        ticket_url: current.link,
        ticket_partner: 'QuickTickets',
        source: 'quicktickets',
        source_url: url,
        tags: current.age && /^[036]\+$/.test(current.age) ? ['Детям'] : [],
        status: 'draft',
        created_at: new Date(nowMs).toISOString(),
        updated_at: new Date(nowMs).toISOString(),
      });
      if (debug) console.log(`   · ${iso.slice(0, 16).replace('T', ' ')} ${current.title.slice(0, 50)} ${current.age || ''}`);
    };

    for (const line of lines) {
      if (line === '(мест нет)') { soldOutNext = true; continue; }

      if (isTitleLine(line)) {
        const m = line.match(TITLE_RE);
        const name = (m.groups.name || '').replace(/^(спектакль|концерт|шоу)\s+/i, '').trim();
        const matched = links.find((l) => l.text.toLowerCase().includes(name.toLowerCase().slice(0, 12)));
        current = {
          title: name,
          age: m.groups.age || null,
          link: matched ? matched.href : url,
          genre: /концерт/i.test(line) || /филармон/i.test(org.label) ? 'Концерт' : 'Спектакль',
        };
        soldOutNext = false;
        cards += 1;
        continue;
      }

      const session = line.match(SESSION_RE);
      if (session) {
        pushSession(session);
        soldOutNext = false;
        continue;
      }

      if (!/^\d\.\d$/.test(line)) soldOutNext = false;
    }

    // постеры: одна страница на постановку
    if (withPosters) {
      const byTitle = new Map();
      for (const draft of orgDrafts) {
        if (!byTitle.has(draft.title)) byTitle.set(draft.title, draft);
      }
      for (const [title, draft] of byTitle) {
        const poster = await fetchPoster(draft.ticket_url, posterCache);
        if (poster) {
          for (const d of orgDrafts) if (d.title === title) d.image_url = poster;
        }
      }
    }

    allDrafts.push(...orgDrafts);
    console.log(`${org.label}: карточек ${cards}, сеансов ${orgDrafts.length}${withPosters ? `, постеров ${orgDrafts.filter((d) => d.image_url).length}` : ''}`);
  }
} finally {
  app.close();
}

allDrafts.sort((a, b) => a.date_start.localeCompare(b.date_start));
mkdirSync(OUT, { recursive: true });
writeFileSync(join(OUT, 'drafts-qt.json'), JSON.stringify({
  generated_at: new Date(nowMs).toISOString(),
  source: 'quicktickets.ru',
  count: allDrafts.length,
  events: allDrafts,
}, null, 2), 'utf8');

console.log(`\nЧерновиков QuickTickets: ${allDrafts.length} -> tools/out/drafts-qt.json`);
const byVenue = {};
for (const d of allDrafts) byVenue[d.venue_id] = (byVenue[d.venue_id] || 0) + 1;
for (const [vid, n] of Object.entries(byVenue).sort((a, b) => b[1] - a[1])) console.log(`  ${String(n).padStart(3)}  ${vid}`);

