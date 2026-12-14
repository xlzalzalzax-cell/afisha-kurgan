/* Сбор постов из сообществ ВК из tools/vk_sources.json.
 *
 *   node tools/vk_parse.mjs                  # все источники
 *   node tools/vk_parse.mjs --only kodnt45   # один источник
 *
 * Результат: tools/out/vk/<id>.json — текст, ссылка, картинка, дата поста.
 * Если запущен Chrome с залогиненным ВК на порту CHROME_CDP_PORT (9334),
 * используется эта сессия: стена сообщества отдаётся полнее.
 */
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { launch, sleep } from './lib/cdp.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)));
const OUT = join(ROOT, 'out', 'vk');
const SOURCES = join(ROOT, 'vk_sources.json');

const args = process.argv.slice(2);
const only = args.includes('--only') ? args[args.indexOf('--only') + 1] : null;

const config = JSON.parse(readFileSync(SOURCES, 'utf8'));
const sources = (config.sources || []).filter((s) => !only || s.id === only);

if (!sources.length) {
  console.error('нет источников — проверьте tools/vk_sources.json');
  process.exit(1);
}

mkdirSync(OUT, { recursive: true });

const app = await launch({ port: 9410, width: 1280, height: 900 });
const { cdp } = app;

try {
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');

  for (const source of sources) {
    process.stdout.write(`${source.name}: `);
    await cdp.send('Page.navigate', { url: source.url });
    await sleep(6000);
    await cdp.eval('window.__vkMap = {}; return "ok";');

    const scan = `
      const nodes = [...document.querySelectorAll('[data-post-id]')];
      for (const el of nodes) {
        const id = el.getAttribute('data-post-id');
        if (!id || id.includes('comment')) continue;
        const text = el.innerText || '';
        const prev = window.__vkMap[id];
        if (prev && prev.text.length >= text.length) continue;
        if (text.length < 12) continue;
        const images = [...el.querySelectorAll('img')].map(i => i.src)
          .filter(s => /vkuserphoto|userapi/.test(s) && !/ava=1|cs=100x100|100x100|50x50/.test(s))
          .filter((v, i, arr) => arr.indexOf(v) === i);
        const lines = text.split('\\n').map(s => s.trim()).filter(Boolean);
        window.__vkMap[id] = {
          text: text.slice(0, 12000).trim(),
          url: 'https://vk.com/wall' + id,
          image: images[0] || '',
          images: images.slice(0, 8),
          posted_at: lines.find(s => /назад|сегодня|вчера|\\d+ (?:янв|фев|мар|апр|ма|июн|июл|авг|сен|окт|ноя|дек)/i.test(s)) || '',
        };
      }
      return Object.keys(window.__vkMap).length;
    `;

    for (let i = 0; i < 20; i++) {
      await cdp.eval(scan);
      await cdp.eval(`
        window.scrollBy(0, 1600);
        document.querySelectorAll('button').forEach(b => {
          if (/Показать ещё|Показать еще|Show more/i.test(b.innerText || '')) {
            try { b.click(); } catch (e) {}
          }
        });
        return 'ok';
      `);
      await sleep(900);
    }

    const posts = await cdp.eval(`
      const map = window.__vkMap || {};
      return Object.values(map).map(p => ({
        text: p.text, url: p.url, image: p.image, images: p.images, posted_at: p.posted_at
      }));
    `);

    writeFileSync(join(OUT, `${source.id}.json`), JSON.stringify({
      source: source.id,
      name: source.name,
      url: source.url,
      venue_id: source.venue_id || null,
      fetched_at: new Date().toISOString(),
      posts,
    }, null, 1), 'utf8');

    console.log(`${posts.length} постов`);
  }
} finally {
  app.close();
}

console.log('\nсохранено в tools/out/vk/');


