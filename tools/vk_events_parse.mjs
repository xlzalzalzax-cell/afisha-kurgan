/* Сбор встреч из вкладки «Афиша» сообществ ВК.
 *
 * У сообществ (особенно баров) предстоящие концерты часто лежат не в стене,
 * а во вкладке «Афиша» — это отдельные встречи ВК. Скрипт получает их список
 * через публичный веб-интерфейс ВК (анонимный токен страницы), открывает
 * каждую встречу и сохраняет текст для vk_to_drafts.
 *
 * Результат: tools/out/vk/<id>__events.json
 */
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { launch, sleep } from './lib/cdp.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)));
const OUT = join(ROOT, 'out', 'vk');
const SOURCES = join(ROOT, 'vk_sources.json');
const GROUPS = join(ROOT, 'source_groups.json');

const args = process.argv.slice(2);
const only = args.includes('--only') ? args[args.indexOf('--only') + 1] : null;

const config = JSON.parse(readFileSync(SOURCES, 'utf8'));
const groups = JSON.parse(readFileSync(GROUPS, 'utf8')).groups || [];
const eventGroups = new Set(groups.filter((g) => g.parser === 'vk' && (g.rules || {}).vk_events).map((g) => g.id));
const sources = (config.sources || []).filter((s) => eventGroups.has(s.group_id) && (!only || s.id === only));

if (!sources.length) {
  console.log('нет источников с вкладкой «Афиша»');
  process.exit(0);
}

mkdirSync(OUT, { recursive: true });
const app = await launch({ port: 9426, width: 1280, height: 900 });
const { cdp } = app;
let token = '';
let capturedGroup = '';

cdp.on((msg) => {
  if (msg.method !== 'Network.requestWillBeSent') return;
  const r = msg.params?.request || {};
  if (!r.url.includes('web.api.vk.ru') || !r.postData) return;
  if (!token) {
    const m = r.postData.match(/(?:^|&)access_token=([^&]+)/);
    if (m) token = decodeURIComponent(m[1]);
  }
  const g = r.postData.match(/(?:^|&)group_id=(\d+)/);
  if (g && !capturedGroup) capturedGroup = g[1];
});

async function fetchEvents(groupId) {
  const body = new URLSearchParams({
    group_id: String(groupId), tabs: 'events', content: 'events', extended: '1',
    fields: '', count: '100', start_from: '', access_token: token,
  });
  const res = await fetch('https://web.api.vk.ru/method/groups.getContentForTabs?v=5.291&client_id=6287487&vk_platform=web2', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
  });
  const data = await res.json();
  return data?.response?.events?.items || [];
}

try {
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');
  await cdp.send('Network.enable');

  for (const source of sources) {
    process.stdout.write(`${source.name}: `);
    capturedGroup = '';
    await cdp.send('Page.navigate', { url: source.url });
    await sleep(7000);
    const groupId = String(source.vk_group_id || capturedGroup || '');
    if (!groupId || !token) {
      console.log(`пропущен (нет ${!groupId ? 'id сообщества' : 'анонимного токена'})`);
      continue;
    }

    let events = [];
    try {
      events = await fetchEvents(groupId);
    } catch (err) {
      console.log(`ошибка списка встреч: ${err.message || err}`);
      continue;
    }

    const now = Date.now() / 1000;
    const future = events
      .filter((e) => e && e.start_date && e.start_date >= now - 3600)
      .sort((a, b) => a.start_date - b.start_date);

    const posts = [];
    for (const event of future) {
      const screen = event.screen_name || `event${event.id}`;
      const url = `https://vk.com/${screen}`;
      try {
        await cdp.send('Page.navigate', { url });
        await sleep(5000);
        const page = await cdp.eval(`
          const desc = document.querySelector('[data-testid="group-info-description"] [data-testid="showmoretext-in"]')
            || document.querySelector('[data-testid="group-info-description"]');
          const text = desc ? desc.innerText : (document.body ? document.body.innerText : '');
          return {
            text: (text || '').replace(/\\nMore\\s*$/, '').trim().slice(0, 16000),
            title: document.title || '',
          };
        `);
        const image = event.photo_200 || event.photo_base || '';
        posts.push({
          text: `${event.name}\n\n${page.text || ''}`.slice(0, 18000),
          url,
          image,
          images: image ? [image] : [],
          posted_at: '',
          event_id: event.id,
          event_title: event.name,
          event_start: new Date(event.start_date * 1000).toISOString(),
        });
      } catch (err) {
        console.log(`\n  встреча ${event.id}: ${err.message || err}`);
      }
    }

    writeFileSync(join(OUT, `${source.id}__events.json`), JSON.stringify({
      source: source.id,
      name: source.name,
      url: source.url,
      venue_id: source.venue_id || null,
      group_id: source.group_id || '',
      fetched_at: new Date().toISOString(),
      posts,
    }, null, 1), 'utf8');
    console.log(`встреч ${posts.length}`);
  }
} finally {
  app.close();
}

console.log('\nвстречи сохранены в tools/out/vk/');
