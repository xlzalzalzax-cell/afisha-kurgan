/* Сбор постов из сообществ ВК без входа в аккаунт.
 *
 *   node tools/vk_parse.mjs                  # все источники из tools/vk_sources.json
 *   node tools/vk_parse.mjs --only kodnt45   # один источник
 *
 * Результат: tools/out/vk/<id>.json — посты (текст, ссылка, картинка, дата поста).
 * Сбор идёт в headless-браузере: ВК отдаёт стену сообщества публично, но рисует её скриптами.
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
    await sleep(5000);

    // подгружаем ленту: несколько прокруток
    for (let i = 0; i < 4; i++) {
      await cdp.eval('window.scrollBy(0, 1400); return "ok";');
      await sleep(1200);
    }

    const posts = await cdp.eval(`
      const result = [];
      const seen = new Set();
      const nodes = document.querySelectorAll('.wall_text');
      for (const node of nodes) {
        const text = (node.innerText || '').trim();
        if (!text || text.length < 12 || seen.has(text)) continue;
        seen.add(text);

        const post = node.closest('.post[data-post-id]') || node.closest('[data-post-id]') || node.parentElement;
        let url = '';
        if (post && post.dataset && /^-?\\d+_\\d+$/.test(post.dataset.postId || '')) {
          url = 'https://vk.com/wall' + post.dataset.postId;
        }

        let image = '';
        if (post) {
          for (const img of post.querySelectorAll('img')) {
            const src = img.currentSrc || img.src || '';
            if (/vkuserphoto|sun9|userapi/i.test(src) && img.naturalWidth > 150) { image = src; break; }
          }
        }

        const dateNode = post ? post.querySelector('[class*="PostHeaderSubtitle"], .rel_date, time') : null;
        result.push({ text, url, image, posted_at: dateNode ? dateNode.innerText.trim() : '' });
      }
      return result;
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
