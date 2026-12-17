/** A small driver for headless Chrome over the DevTools protocol. No packages needed. */
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, normalize } from 'node:path';

const CHROME = process.env.CHROME ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml' };
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

/** Serves dist/ under a sub-path, as GitHub Pages does. */
export async function serve(root, prefix = '/disputeos/') {
  const server = createServer((request, response) => {
    const path = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
    const rest = path.startsWith(prefix) ? path.slice(prefix.length) || 'index.html' : null;
    const file = rest === null ? null : join(root, normalize(rest));
    if (!file || !file.startsWith(root) || !existsSync(file)) return response.writeHead(404).end('not found');
    response.writeHead(200, { 'content-type': TYPES[extname(file)] ?? 'application/octet-stream' }).end(readFileSync(file));
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  return { url: `http://127.0.0.1:${server.address().port}${prefix}`, close: () => server.close() };
}

export async function launch() {
  const profile = mkdtempSync(join(tmpdir(), 'disputeos-chrome-'));
  const child = spawn(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', `--user-data-dir=${profile}`, '--remote-debugging-port=0', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
  let output = '';
  child.stderr.on('data', (chunk) => { output = (output + chunk).slice(-4000); });
  const portFile = join(profile, 'DevToolsActivePort');
  const readPort = () => (existsSync(portFile) ? readFileSync(portFile, 'utf8').split('\n')[0] : '');
  // A first start on a fresh machine can take longer than ten seconds.
  for (let i = 0; i < 1200 && !readPort() && child.exitCode === null; i += 1) await sleep(50);
  const port = readPort();
  if (!port) {
    child.kill();
    throw new Error(`Chrome did not open its debugging port (exit code ${child.exitCode}).\n${output}`);
  }
  let target;
  for (let i = 0; i < 100 && !target; i += 1) {
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    target = list.find((t) => t.type === 'page');
    if (!target) await sleep(50);
  }
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = fail; });
  let id = 0;
  const pending = new Map();
  const errors = [];
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) {
      const { done, fail } = pending.get(message.id);
      pending.delete(message.id);
      return message.error ? fail(new Error(message.error.message)) : done(message.result);
    }
    const p = message.params;
    if (message.method === 'Runtime.exceptionThrown') errors.push(p.exceptionDetails.exception?.description ?? p.exceptionDetails.text);
    if (message.method === 'Runtime.consoleAPICalled' && (p.type === 'error' || p.type === 'warning')) errors.push(p.args.map((a) => a.value ?? a.description).join(' '));
    if (message.method === 'Log.entryAdded' && p.entry.level === 'error') errors.push(`${p.entry.text} ${p.entry.url ?? ''}`);
  };
  const send = (method, params = {}) => new Promise((done, fail) => { pending.set(++id, { done, fail }); socket.send(JSON.stringify({ id, method, params })); });
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Log.enable');

  const evaluate = async (expression) => {
    const { result, exceptionDetails } = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  };
  const settle = () => evaluate('new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 30))))');
  const waitFor = async (expression, what = expression) => {
    for (let i = 0; i < 100; i += 1) {
      if (await evaluate(expression)) return true;
      await sleep(30);
    }
    throw new Error(`timed out waiting for ${what}`);
  };
  /** The element for a selector, optionally the one containing a text. */
  const locate = (selector, text) =>
    `[...document.querySelectorAll(${JSON.stringify(selector)})].find((e) => ${text ? `e.textContent.includes(${JSON.stringify(text)})` : 'true'})`;

  const key = async (name) => {
    const codes = { Enter: 13, Tab: 9, ArrowRight: 39, ArrowLeft: 37, ArrowDown: 40, ArrowUp: 38, ' ': 32 };
    const base = { key: name, code: name === ' ' ? 'Space' : name, windowsVirtualKeyCode: codes[name], nativeVirtualKeyCode: codes[name] };
    await send('Input.dispatchKeyEvent', { type: 'keyDown', ...base, ...(name === 'Enter' ? { text: '\r' } : name === ' ' ? { text: ' ' } : {}) });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', ...base });
    await settle();
  };

  return {
    errors,
    evaluate,
    settle,
    waitFor,
    key,
    async viewport(width, height, mobile = false) {
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile });
    },
    async open(url) {
      await send('Page.navigate', { url });
      await waitFor('document.readyState === "complete" && !!document.querySelector("main h1, main h2")', url);
      await settle();
    },
    async go(hash) {
      await evaluate(`location.hash = ${JSON.stringify(hash)}`);
      await settle();
      // A view's code is loaded when it is first opened.
      await waitFor('!document.querySelector(".loading") && !!document.querySelector("main h1")', hash);
      await settle();
    },
    async reload() {
      await send('Page.reload');
      await sleep(100);
      await waitFor('document.readyState === "complete" && !!document.querySelector("main h1")', 'reload');
      await settle();
    },
    /** A real mouse click at the element's center. */
    async click(selector, text) {
      const found = locate(selector, text);
      await waitFor(`!!(${found})`, `${selector} ${text ?? ''}`);
      const box = await evaluate(`(() => { const e = ${found}; e.scrollIntoView({ block: 'center', inline: 'center' }); const r = e.getClientRects()[0]; return { x: r.x + Math.min(r.width / 2, 40), y: r.y + r.height / 2 }; })()`);
      for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x: box.x, y: box.y, button: 'left', clickCount: 1 });
      await settle();
    },
    async type(selector, value) {
      await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); e.focus(); e.select?.(); })()`);
      if (value === '') await evaluate(`(() => { const e = document.activeElement; const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; set.call(e, ''); e.dispatchEvent(new Event('input', { bubbles: true })); })()`);
      else await send('Input.insertText', { text: value });
      await settle();
    },
    async select(selector, value) {
      await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); const set = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set; set.call(e, ${JSON.stringify(value)}); e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
      await settle();
    },
    async screenshot(path, width, mobile = false) {
      await send('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile });
      await settle();
      const height = await evaluate('Math.ceil(document.documentElement.scrollHeight)');
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile });
      await evaluate('window.scrollTo(0, 0); document.activeElement?.blur()');
      await settle();
      const { data } = await send('Page.captureScreenshot', { format: 'png' });
      writeFileSync(path, Buffer.from(data, 'base64'));
      return { width, height };
    },
    async close() {
      socket.close();
      child.kill();
      await sleep(200);
      rmSync(profile, { recursive: true, force: true });
    },
  };
}
