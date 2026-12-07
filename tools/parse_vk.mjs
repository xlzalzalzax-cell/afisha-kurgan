/* Парсер сообществ ВК: рендерит стену в headless Chrome и достаёт анонсы.

   node tools/parse_vk.mjs              # черновики в tools/out/drafts-vk.json
   node tools/parse_vk.mjs --debug      # показать, что распознано

   ВК отдаёт стены только скриптом, поэтому работаем через браузер.
   Текст поста — свободный, дата и цена угадываются эвристикой; такие черновики
   публикует человек через админку (status=draft), автоматически они не попадают. */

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

const COMMUNITIES = [
  { url: 'https://vk.com/publicgdntd', venue: 'ven-gdnt', label: 'ГДНТ / КДЦ' },
  { url: 'https://vk.com/hyper_city', venue: 'ven-hypercity', label: 'Гипер Сити' },
  { url: 'https://vk.com/dk.gorky', venue: 'ven-gdk-gorkogo', label: 'ДК им. Горького' },
  { url: 'https://vk.com/sovremennikkurgan', venue: 'ven-sovremennik', label: 'Современник' },
  { url: 'https://vk.com/svobodakurgan', venue: 'ven-svoboda', label: 'Свобода' },
  { url: 'https://vk.com/club206860016', venue: 'ven-sputnik', label: 'Спутник' },
  { url: 'https://vk.com/club194731933', venue: 'ven-cheremushki', label: 'КЦ «Черёмушки»' },
];

// без этих слов пост вряд ли про событие
const EVENT_WORDS = [
  'концерт', 'спектакл', 'афиша', 'приглашаем', 'выступлен', 'премьер',
  'фестивал', 'выставк', 'мастер-класс', 'вечер', 'программа', 'билет',
  'начало', 'вход', 'показ', 'встреча', 'дискотек', 'ёлк', 'елк',
];

// служебные строки интерфейса, которые попадают в текст
const NOISE = /^(действия|показать|поделиться|комментари|нравится|запись закреплена|ещё|еще)\b/i;

const WINDOW_DAYS = 120;

function dayStartUtc(ms) {
  return Math.floor(ms / 86400000) * 86400000;
}

/** Ищет в тексте дату события и время. Возвращает {iso, hasTime} или null. */
function extractDate(text, nowMs) {
  const clean = text.replace(/\s+/g, ' ');

  let day = null, month = null, year = null, matchIndex = -1;

  const withMonth = clean.match(/(\d{1,2})\s*(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:\s*(\d{4}))?/i);
  if (withMonth) {
    day = +withMonth[1];
    month = MONTHS[withMonth[2].toLowerCase()];
    year = withMonth[3] ? +withMonth[3] : null;
    matchIndex = withMonth.index ?? -1;
  } else {
    const numeric = clean.match(/(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?/);
    if (!numeric) return null;
    day = +numeric[1];
    month = +numeric[2];
    if (numeric[3]) {
      year = +numeric[3];
      if (year < 100) year += 2000;
    }
    matchIndex = numeric.index ?? -1;
  }
  if (!day || !month || month < 1 || month > 12 || day < 1 || day > 31) return null;

  // время ищем рядом с датой, чтобы не поймать «10:00–18:00» из режима работы
  const near = clean.slice(Math.max(0, matchIndex - 25), matchIndex + 170);
  let hour = null, minute = null;

  // «10:00–18:00» — это часы работы, а не начало события
  const isRange = /\d{1,2}[:.]\d{2}\s*[-–—]\s*\d{1,2}[:.]\d{2}/.test(near);
  const preferred = near.match(/(?:начало|старт|сбор гостей|в)\s*(?:в\s*)?(\d{1,2})[:.](\d{2})/i);
  const anyTime = near.match(/(\d{1,2})[:.](\d{2})/);
  const time = preferred || (isRange ? null : anyTime);
  if (time) {
    hour = +time[1];
    minute = +time[2];
    if (hour > 23 || minute > 59) { hour = null; minute = null; }
  }

  let guessYear = year || new Date(nowMs).getUTCFullYear();
  let dt = Date.UTC(guessYear, month - 1, day, (hour ?? 19) - 5, minute ?? 0);
  if (!year && dt < nowMs - 30 * 86400e3) {
    guessYear += 1;
    dt = Date.UTC(guessYear, month - 1, day, (hour ?? 19) - 5, minute ?? 0);
  }

  // только ближайшие месяцы: старые посты и «август 2027» отсекаем
  if (dt < nowMs - 3 * 3600e3) return null;
  if (dt > nowMs + WINDOW_DAYS * 86400e3) return null;

  const civil = new Date(Date.UTC(guessYear, month - 1, day));
  const y = civil.getUTCFullYear();
  const m = String(civil.getUTCMonth() + 1).padStart(2, '0');
  const d = String(civil.getUTCDate()).padStart(2, '0');
  const hh = String(hour ?? 19).padStart(2, '0');
  const mm = String(minute ?? 0).padStart(2, '0');

  return {
    iso: `${y}-${m}-${d}T${hh}:${mm}:00+05:00`,
    hasTime: hour != null,
  };
}

function extractPrice(text) {
  const match = text.match(/(\d[\d\s]{1,7})\s*₽/);
  if (!match) return null;
  const value = parseInt(match[1].replace(/\s/g, ''), 10);
  return Number.isFinite(value) && value > 0 && value < 100000 ? value : null;
}

function isEventPost(text) {
  const low = text.toLowerCase();
  if (text.length < 60) return false;
  if (NOISE.test(text.trim())) return false;
  return EVENT_WORDS.some((w) => low.includes(w));
}

function cleanTitle(text) {
  const lines = text.split('\n').map((l) => l.trim()).filter((l) => l.length > 0 && !NOISE.test(l));
  let title = lines.find((l) => l.length >= 10) || lines[0] || '';
  title = title
    .replace(/https?:\/\/\S+/g, '')
    .replace(/[#*|]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  title = title.replace(/^[^\p{L}\p{N}«"]+/u, '');
  title = title.replace(/^(сегодня|завтра)\s*[-–—:]?\s*/i, '');
  title = title.replace(/^\d{1,2}\s*(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s*[-–—:]?\s*/i, '');
  title = title.replace(/^\d{1,2}[.\/]\d{1,2}\s*[-–—:]?\s*/, '');
  if (title.length > 90) title = title.slice(0, 87).trimEnd() + '…';
  return title;
}

function makeId(dateIso, title) {
  let hash = 0;
  const base = `${title}|${dateIso}`;
  for (let i = 0; i < base.length; i++) hash = (hash * 31 + base.charCodeAt(i)) % 1e9;
  return `ev-vk-${dateIso.slice(0, 10)}-${String(hash).padStart(6, '0')}`;
}

const debug = process.argv.includes('--debug');
const app = await launch({ port: 9343, width: 1280, height: 1000 });
const { cdp } = app;
const nowMs = Date.now();
const drafts = [];
const unknown = [];

try {
  for (const community of COMMUNITIES) {
    await cdp.send('Page.navigate', { url: community.url });
    await sleep(4500);
    for (let i = 0; i < 8; i++) {
      await cdp.send('Runtime.evaluate', { expression: 'window.scrollBy(0, 1400)' });
      await sleep(1100);
    }

    const page = await cdp.eval(`
      const seen = new Map();
      for (const el of document.querySelectorAll('[data-post-id]')) {
        const id = el.getAttribute('data-post-id');
        if (!id || seen.has(id)) continue;
        const textEl = el.querySelector('[class*="post_text"]');
        if (!textEl) continue;
        const link = el.querySelector('a[href*="/wall"]');
        const dateEl = el.querySelector('[class*="date"], time');

        // картинка поста: первое вложение (VK отдаёт их с vkuserphoto.ru / userapi / impg)
        let image = null;
        const candidates = [...el.querySelectorAll('img')]
          .map((n) => n.src)
          .filter((src) => {
            if (!src || src.indexOf('http') !== 0) return false;
            if (src.indexOf('/emoji/') >= 0) return false;
            return src.indexOf('vkuserphoto') >= 0 || src.indexOf('userapi') >= 0 || src.indexOf('impg') >= 0;
          });
        if (candidates.length) image = candidates[0];
        if (!image) {
          for (const node of el.querySelectorAll('[style*="background-image"]')) {
            const style = node.getAttribute('style') || '';
            const isPoster = style.indexOf('userapi') >= 0 || style.indexOf('impg') >= 0 || style.indexOf('vk.com/images') >= 0;
            if (!isPoster) continue;
            const open = style.indexOf('url(');
            if (open < 0) continue;
            let candidate = style.slice(open + 4).trim();
            const close = candidate.indexOf(')');
            if (close >= 0) candidate = candidate.slice(0, close);
            candidate = candidate.trim();
            if (candidate.charAt(0) === '"' || candidate.charAt(0) === "'") candidate = candidate.slice(1);
            if (candidate.charAt(candidate.length - 1) === '"' || candidate.charAt(candidate.length - 1) === "'") {
              candidate = candidate.slice(0, -1);
            }
            if (candidate) { image = candidate; break; }
          }
        }

        seen.set(id, {
          id,
          text: (textEl.innerText || '').trim(),
          url: link ? link.href : null,
          image,
          published: dateEl ? (dateEl.innerText || dateEl.getAttribute('datetime') || '').trim() : '',
        });
      }
      return { title: document.title, url: location.href, posts: [...seen.values()] };
    `);

    let found = 0;
    for (const post of page.posts) {
      if (!post.text || !isEventPost(post.text)) continue;
      const date = extractDate(post.text, nowMs);
      if (!date) continue;
      const title = cleanTitle(post.text);
      if (!title || title.length < 10) continue;
      // поздравления и «дни чего-нибудь» — не события
      if (/^(ежегодно|сегодня|день\b|с днём|с днем)/i.test(title)) continue;
      const price = extractPrice(post.text);
      // без времени и без цены это скорее новость, чем афиша
      if (!date.hasTime && !price) continue;

      const record = {
        title,
        genre: /спектакл|театр|сказк/i.test(post.text) ? 'Спектакль' : 'Концерт',
        date_start: date.iso,
        venue_id: community.venue,
        venue_label: community.label,
        price,
        has_time: date.hasTime,
        url: post.url || page.url,
        image: post.image || null,
        age: (post.text.match(/\b(\d{1,2}\+)\b/) || [])[1] || null,
        free: /вход свободн|бесплатн/i.test(post.text),
        post_id: post.id,
      };

      if (!community.venue) {
        unknown.push(record);
        continue;
      }

      const id = makeId(record.date_start, title);
      if (drafts.some((d) => d.id === id)) continue;
      // на одну площадку в один день — один анонс, иначе плодятся дубли
      const slot = `${community.venue}|${record.date_start.slice(0, 10)}`;
      if (drafts.some((d) => `${d.venue_id}|${d.date_start.slice(0, 10)}` === slot)) continue;
      drafts.push({
        id,
        title,
        genre: record.genre,
        date_start: record.date_start,
        venue_id: community.venue,
        hall: null,
        price_min: record.price,
        price_max: null,
        is_free: record.free,
        price_text: record.price ? `от ${record.price} ₽` : null,
        age_limit: record.age,
        description: post.text.replace(/\\s+/g, ' ').slice(0, 400),
        image_url: record.image,
        ticket_url: record.url,
        ticket_partner: 'ВКонтакте',
        source: 'vk',
        source_url: record.url,
        tags: record.has_time ? [] : ['Время уточняется'],
        status: 'draft',
        created_at: new Date(nowMs).toISOString(),
        updated_at: new Date(nowMs).toISOString(),
      });
      found += 1;
      if (debug) console.log(`   · ${record.date_start.slice(0, 16)} ${record.has_time ? '' : '(время?) '}${title.slice(0, 70)}`);
    }

    console.log(`${community.label}: «${page.title.slice(0, 55)}» — постов ${page.posts.length}, событий ${found}`);
  }
} finally {
  app.close();
}

mkdirSync(OUT, { recursive: true });
const payload = {
  generated_at: new Date(nowMs).toISOString(),
  source: 'vk.com',
  count: drafts.length,
  events: drafts,
  unknown_venues: unknown.map((u) => ({
    community: u.venue_label, title: u.title, date: u.date_start, url: u.url,
  })),
};
writeFileSync(join(OUT, 'drafts-vk.json'), JSON.stringify(payload, null, 2), 'utf8');

console.log(`\nЧерновиков ВК: ${drafts.length} (без площадки: ${unknown.length}) -> tools/out/drafts-vk.json`);
const byVenue = {};
for (const d of drafts) byVenue[d.venue_id] = (byVenue[d.venue_id] || 0) + 1;
for (const [vid, n] of Object.entries(byVenue).sort((a, b) => b[1] - a[1])) console.log(`  ${vid}: ${n}`);
if (unknown.length) {
  console.log('\nБез привязки к площадке (КЦ «Черёмушки» — добавьте площадку, если нужна):');
  for (const u of unknown.slice(0, 5)) console.log(`  ${u.date.slice(0, 10)}  ${u.title.slice(0, 60)}`);
}
console.log('\nОпубликовать проверенные: python tools/admin.py export → правка → import');
