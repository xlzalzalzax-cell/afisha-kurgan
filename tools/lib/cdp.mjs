/* Запуск headless Chrome и минимальный клиент DevTools Protocol.
   Используется в tools/shots.mjs и tools/e2e.mjs. */

import { spawn, execFileSync } from 'node:child_process';
import { rmSync, readdirSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

/* Chrome запускает десятки дочерних процессов: гасим всё дерево, иначе
   они держат профиль и копятся в памяти. */
function killTree(pid) {
  if (!pid) return;
  try {
    if (process.platform === 'win32') {
      execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore', timeout: 10000 });
    } else {
      process.kill(-pid, 'SIGKILL');
    }
  } catch (_) {
    try { process.kill(pid, 'SIGKILL'); } catch (_) { /* уже завершился */ }
  }
}

/* Профили Chrome весят сотни мегабайт. Если процесс не успел отпустить файлы,
   подчищаем всё, что старше получаса, при следующем запуске. */
function sweepOldProfiles() {
  const dir = tmpdir();
  try {
    for (const name of readdirSync(dir)) {
      if (!/^afisha-(cdp|shots)-/.test(name)) continue;
      const full = join(dir, name);
      try {
        if (Date.now() - statSync(full).mtimeMs > 30 * 60 * 1000) {
          rmSync(full, { recursive: true, force: true, maxRetries: 2 });
        }
      } catch (_) { /* занято — попробуем в следующий раз */ }
    }
  } catch (_) { /* нет доступа к TEMP — не критично */ }
}

const CHROME = process.env.CHROME_PATH || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const SHARED_PORT = Number(process.env.CHROME_CDP_PORT || 9333);
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* Если Chrome уже запущен с отладкой (например, один раз вне песочницы),
   подключаемся к нему вместо запуска нового процесса. */
async function existingBrowser() {
  try {
    const res = await fetch(`http://127.0.0.1:${SHARED_PORT}/json/version`, { signal: AbortSignal.timeout(1500) });
    if (!res.ok) return null;
    return await res.json();
  } catch (_) {
    return null;
  }
}

export class CDP {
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
        if (msg.error) reject(new Error(`${msg.error.message} (${msg.error.code})`));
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

  async eval(expression) {
    const res = await this.send('Runtime.evaluate', {
      expression: `(() => { ${expression} })()`,
      returnByValue: true,
      awaitPromise: true,
    });
    if (res.exceptionDetails) {
      throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
    }
    return res.result.value;
  }
}

export async function launch({ port = 9334, width = 390, height = 844 } = {}) {
  sweepOldProfiles();
  const shared = await existingBrowser();
  const usePort = shared ? SHARED_PORT : port;
  let proc = null;
  let profile = null;

  if (!shared) {
    profile = join(tmpdir(), `afisha-cdp-${Date.now()}`);
    proc = spawn(CHROME, [
      '--headless=new', '--disable-gpu', '--hide-scrollbars', '--mute-audio',
      ...(process.platform === 'win32' ? [] : ['--no-sandbox', '--disable-dev-shm-usage']),
      '--disable-blink-features=AutomationControlled',
      '--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36',
      '--no-first-run', '--no-default-browser-check', '--disable-extensions',
      '--disable-background-networking', '--disable-features=Translate,MediaRouter',
      `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
      `--window-size=${width + 40},${height + 60}`, 'about:blank',
    ], { stdio: 'ignore' });
  }

  let version = shared;
  for (let i = 0; i < 80 && !version; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${usePort}/json/version`);
      version = await res.json();
      break;
    } catch (_) { await sleep(250); }
  }
  if (!version) {
    proc?.kill();
    throw new Error('Chrome не поднялся: запустите tools\\browser.ps1 один раз вне песочницы');
  }

  const target = await (await fetch(`http://127.0.0.1:${usePort}/json/new?about:blank`, { method: 'PUT' })).json();
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener('open', res);
    ws.addEventListener('error', () => rej(new Error('WebSocket к Chrome не открылся')));
  });

  const cdp = new CDP(ws);
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');
  await cdp.send('Log.enable');
  await cdp.send('Network.enable');
  await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 2, mobile: true });

  const errors = [];
  cdp.on((msg) => {
    if (msg.method === 'Runtime.exceptionThrown') {
      errors.push('exception: ' + (msg.params.exceptionDetails?.exception?.description || msg.params.exceptionDetails?.text));
    }
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      errors.push('console.error: ' + msg.params.args.map((a) => a.value ?? a.description).join(' '));
    }
  });

  return {
    cdp,
    errors,
    async goto(url, wait = 2200) {
      await cdp.send('Page.navigate', { url });
      await sleep(wait);
    },
    close() {
      try { ws.close(); } catch (_) { /* noop */ }
      killTree(proc?.pid);
      // профиль Chrome весит сотни мегабайт — не оставляем мусор в TEMP
      if (profile) {
        try { rmSync(profile, { recursive: true, force: true, maxRetries: 3 }); } catch (_) { /* noop */ }
      }
    },
  };
}
