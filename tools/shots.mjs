/* Скриншоты и проверка консоли через Chrome DevTools Protocol.
   node tools/shots.mjs [--base http://127.0.0.1:8765] [--out shots]

   Поднимает headless Chrome с эмуляцией телефона, снимает карту, список,
   карточку события и площадку в светлой и тёмной теме, падает при ошибках JS. */

import { spawn, execFileSync } from 'node:child_process';

function killTree(pid) {
  if (!pid) return;
  try {
    if (process.platform === 'win32') execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore', timeout: 10000 });
    else process.kill(-pid, 'SIGKILL');
  } catch (_) { /* уже завершился */ }
}
import { writeFileSync, mkdirSync, readFileSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { tmpdir } from 'node:os';

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const arg = (name, def) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : def;
};

const BASE = arg('--base', 'http://127.0.0.1:8765').replace(/\/$/, '');
const OUT = join(here, '..', arg('--out', 'shots'));
const PORT = 9341;  // отдельный порт: свежий профиль, без кэша общего Chrome
const CHROME = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

mkdirSync(OUT, { recursive: true });

const events = JSON.parse(readFileSync(join(here, '..', 'app', 'data', 'events.json'), 'utf8')).events;
const withImage = events.find((e) => e.image_url);
const heroEvent = withImage || events[0];
const freeEvent = events.find((e) => e.is_free) || events[0];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function json(url, opts) {
  const res = await fetch(url, opts);
  return res.json();
}

async function waitForChrome() {
  for (let i = 0; i < 60; i++) {
    try {
      const v = await json(`http://127.0.0.1:${PORT}/json/version`);
      if (v.webSocketDebuggerUrl) return v;
    } catch (_) { /* ещё не поднялся */ }
    await sleep(250);
  }
  throw new Error('Chrome не поднялся на отладочном порту');
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.listeners = [];
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
      } else if (msg.method) {
        for (const l of this.listeners) l(msg);
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  on(fn) { this.listeners.push(fn); }
}

const shots = [];
async function capture(cdp, { name, path, theme, wait = 2600 }) {
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 390, height: 844, deviceScaleFactor: 2, mobile: true,
  });
  await cdp.send('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-color-scheme', value: theme }],
  });
  await cdp.send('Page.navigate', { url: `${BASE}${path}` });
  await sleep(wait);
  const { data } = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 86, captureBeyondViewport: false });
  const file = join(OUT, `${name}.jpg`);
  writeFileSync(file, Buffer.from(data, 'base64'));
  shots.push(file);
  console.log(`  ✓ ${name}.jpg  (${path} · ${theme})`);
}

function killChromeOnPort(port) {
  try {
    execFileSync('powershell', ['-NoProfile', '-Command',
      `Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" | Where-Object { $_.CommandLine -like '*remote-debugging-port=${port}*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }`,
    ], { stdio: 'ignore', timeout: 20000 });
  } catch (_) { /* нечего чистить */ }
}

async function main() {
  const profile = join(tmpdir(), `afisha-shots-${Date.now()}`);
  // если на порту остался Chrome от прошлого запуска — гасим его
  killChromeOnPort(PORT);

  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--hide-scrollbars', '--mute-audio',
    '--no-first-run', '--no-default-browser-check', '--disable-extensions',
    '--disable-background-networking', '--disable-features=Translate,MediaRouter',
    `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
    '--window-size=430,900', 'about:blank',
  ], { stdio: 'ignore', detached: false });

  const errors = [];
  try {
    await waitForChrome();
    const target = await json(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' });
    const ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.addEventListener('open', res); ws.addEventListener('error', rej); });
    const cdp = new CDP(ws);

    cdp.on((msg) => {
      if (msg.method === 'Runtime.exceptionThrown') {
        errors.push('exception: ' + (msg.params.exceptionDetails?.exception?.description || msg.params.exceptionDetails?.text));
      }
      if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
        errors.push('console.error: ' + msg.params.args.map((a) => a.value ?? a.description).join(' '));
      }
      if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
        const text = msg.params.entry.text || '';
        if (!/favicon|manifest|Service-Worker|net::ERR_INTERNET|ERR_NAME_NOT_RESOLVED/i.test(text)) {
          errors.push('log: ' + text);
        }
      }
    });

    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Log.enable');
    await cdp.send('Network.enable');
    await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
    await cdp.send('Network.setBypassServiceWorker', { bypass: true });

    console.log('Снимаю экраны:');
    await capture(cdp, { name: '01-map', path: '/?shot=1#/map', theme: 'light', wait: 6000 });
    await capture(cdp, { name: '02-list', path: '/?shot=2#/list', theme: 'light' });
    await capture(cdp, { name: '03-event', path: `/?shot=3#/event/${heroEvent.id}`, theme: 'light' });
    await capture(cdp, { name: '04-venue', path: '/?shot=4#/venue/ven-filarmonia', theme: 'light' });
    await capture(cdp, { name: '05-list-dark', path: '/?shot=5#/list', theme: 'dark' });
    await capture(cdp, { name: '06-event-dark', path: `/?shot=6#/event/${freeEvent.id}`, theme: 'dark' });
    await capture(cdp, { name: '07-map-dark', path: '/?shot=7#/map', theme: 'dark', wait: 6000 });

    // приближенная карта: подписи площадок появляются с zoom >= 14.6
    await capture(cdp, { name: '09-map-zoom', path: '/?shot=9#/map', theme: 'light', wait: 4200 });
    await cdp.send('Runtime.evaluate', { expression: 'window.AfishaMap.focus("ven-filarmonia")' });
    await sleep(1600);
    const zoomInfo = await cdp.send('Runtime.evaluate', {
      returnByValue: true,
      expression: `(() => {
        const map = document.getElementById('map');
        const names = [...document.querySelectorAll('.pin__name')];
        return {
          compact: map.classList.contains('map-compact'),
          pins: document.querySelectorAll('.pin').length,
          namesVisible: names.filter(n => getComputedStyle(n).display !== 'none').length,
          labels: names.map(n => n.textContent).join(' | '),
        };
      })()`,
    });
    console.log('  после приближения:', JSON.stringify(zoomInfo.result.value));
    const zoomShot = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 86 });
    writeFileSync(join(OUT, '09-map-zoom.jpg'), Buffer.from(zoomShot.data, 'base64'));

    // сортировки: цена и площадка
    for (const [name, mode] of [['10-sort-price', 'price'], ['11-sort-venue', 'venue']]) {
      await cdp.send('Page.navigate', { url: `${BASE}/?shot=${name}#/list` });
      await sleep(2200);
      await cdp.send('Runtime.evaluate', {
        expression: `document.querySelector('[data-sort="${mode}"]')?.click()`,
      });
      await sleep(900);
      const sortShot = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 86 });
      writeFileSync(join(OUT, `${name}.jpg`), Buffer.from(sortShot.data, 'base64'));
      console.log(`  ✓ ${name}.jpg  (сортировка: ${mode})`);
    }

    // проверки состояния страницы: открываем карточку и смотрим, что шторка сверху
    await capture(cdp, { name: '08-event-fixed', path: `/?shot=8#/event/${heroEvent.id}`, theme: 'light' });
    const checks = await cdp.send('Runtime.evaluate', {
      expression: `(() => {
        const data = window.AFISHA_DATA || {};
        const sheet = document.getElementById('sheet');
        const backdrop = document.getElementById('sheet-backdrop');
        const hero = sheet.querySelector('.hero');
        const cta = sheet.querySelector('.cta-row');
        const r = sheet.getBoundingClientRect();
        const mid = document.elementFromPoint(195, Math.min(760, r.top + 360));
        const inSheet = !!(mid && mid.closest('#sheet'));
        return {
          events: (data.events || []).length,
          venues: (data.venues || []).length,
          cards: document.querySelectorAll('.card').length,
          chips: document.querySelectorAll('.chip').length,
          pins: document.querySelectorAll('.pin').length,
          tiles: document.querySelectorAll('.leaflet-tile').length,
          sheetOpen: backdrop.classList.contains('is-open'),
          sheetHeight: Math.round(r.height),
          sheetTop: Math.round(r.top),
          heroHeight: hero ? Math.round(hero.getBoundingClientRect().height) : 0,
          contentOnTop: inSheet,
          ctaVisible: !!(cta && cta.getBoundingClientRect().bottom <= window.innerHeight + 1),
          ctaText: cta ? cta.textContent.trim().slice(0, 40) : '',
          rowDecoration: (() => {
            const b = sheet.querySelector('.row--link b');
            return b ? getComputedStyle(b).textDecorationLine : 'n/a';
          })(),
          rowsHovered: [...sheet.querySelectorAll('.row--link')].map((x) => x.matches(':hover')),
          hoverNone: matchMedia('(hover: none)').matches,
          mapHeight: Math.round((document.getElementById('map') || {getBoundingClientRect:()=>({height:0})}).getBoundingClientRect().height),
        };
      })()`,
      returnByValue: true,
    });
    console.log('\nСостояние страницы:', JSON.stringify(checks.result.value, null, 0));

    ws.close();
  } finally {
    killTree(chrome.pid);
    killChromeOnPort(PORT);
    // профиль Chrome занимает сотни мегабайт — убираем после съёмки, с повторами
    for (let attempt = 0; attempt < 6; attempt++) {
      try {
        rmSync(profile, { recursive: true, force: true, maxRetries: 2 });
        break;
      } catch (_) {
        await sleep(300);
      }
    }
  }

  if (errors.length) {
    console.log('\nОшибки в консоли:');
    for (const e of [...new Set(errors)]) console.log('  ✗', e.slice(0, 300));
    process.exitCode = 1;
  } else {
    console.log('\n✓ Ошибок JS в консоли нет');
  }
  console.log('Скриншоты:', OUT);
}

main().catch((e) => {
  console.error('Сбой:', e.message);
  process.exit(1);
});
