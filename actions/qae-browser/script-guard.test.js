// script-guard.js: which of the explorer's scripts are refused, on the shapes explorers wrote and on the reading
// scripts nearest to them. tests/test_qae_ui_audit_script.py drives the pinned playwright-mcp with it.
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const test = require("node:test");
const { check, puts } = require("./script-guard.js");
const { install } = require("./session-log.js");

const REFUSED = {
  "an answer prepended to the app's main": "async () => { const r = await fetch('/api/quotes', { method: 'POST' }); const p = document.createElement('pre'); p.textContent = r.status + ' ' + await r.text(); document.querySelector('main').prepend(p); return p.textContent; }",
  "an answer appended to the body": "() => { const p = document.createElement('pre'); document.body.append(p); }",
  "an element appended through a variable": "() => { const p = document.createElement('pre'), main = document.querySelector('main'); main.append(p); }",
  "bare text appended to an element the code names": "() => document.querySelector('main')?.append('403 Forbidden')",
  "bare text appended to the body": "() => document.body.append('403 Forbidden')",
  "bare text appended to a frame's body": "() => document.querySelector('iframe').contentDocument.body.append('403 Forbidden')",
  "appendChild": "() => { const box = document.createElement('div'); document.body.appendChild(box); }",
  "HTML inserted beside an element": "() => document.querySelector('h1').insertAdjacentHTML('afterend', '<p>403</p>')",
  "the page's own text set": "async (page) => { await page.locator('main').evaluate((el, r) => { el.textContent = JSON.stringify(r, null, 2) }, 1); }",
  "the page's own HTML added to": "() => { document.body.innerHTML += '<pre>403</pre>'; }",
  "document.write": "() => document.write('403')",
  "Playwright's setContent": "async page => { const tab = await page.context().newPage(); await tab.setContent('<pre>403</pre>'); }",
  "a style of the script's own": "async page => { await page.addStyleTag({ content: '*{animation:none}' }); }",
};
const RUN = {
  "a request whose answer is returned": "async () => { const r = await fetch('/api/quotes', { method: 'POST' }); return r.status + ' ' + await r.text(); }",
  "text and HTML read and compared": "() => [...document.querySelectorAll('button')].filter(x => x.textContent === 'Menu' || x.innerText == 'More').map(x => x.innerHTML)",
  "a request's own form, headers and query": "async () => { const form = new FormData(); form.append('file', new Blob(['x']), 'x.txt'); const q = new URLSearchParams(); q.append('a', '1'); return (await fetch('/upload?' + q, { method: 'POST', body: form })).status; }",
  "a request's form in a variable named body": "async () => { const body = new URLSearchParams(); body.append('a', '1'); return (await fetch('/x', { method: 'POST', body })).status; }",
  "HTML parsed with DOMParser": "() => new DOMParser().parseFromString('<h1>x</h1>', 'text/html').querySelector('h1').textContent",
  "a canvas that is never inserted": "() => { const c = document.createElement('canvas').getContext('2d'); c.fillStyle = 'red'; return c.fillStyle; }",
  "clicks and fields": "async page => { await page.getByRole('button', { name: 'Save' }).click(); await page.getByLabel('Name').fill('x'); }",
  "a result object with a textContent key": "() => ({ textContent: document.title })",
};

test("a script that would put something on the page is found, and one that only reads is not", () => {
  for (const [name, code] of Object.entries(REFUSED)) assert.notStrictEqual(puts(code), "", name);
  for (const [name, code] of Object.entries(RUN)) assert.strictEqual(puts(code), "", name);
});

test("a refused script never reaches the tool, and its call is answered with why and logged", async () => {
  const ran = [], lines = [];
  const browserTools = ["browser_evaluate", "browser_type"].map(name => ({ schema: { name }, handle: async (_, params) => { ran.push(params); } }));
  class BrowserBackend {
    async callTool(name, params) {
      const errors = [], tool = browserTools.find(tool => tool.schema.name === name);
      await tool.handle({}, params, { addError: error => errors.push(error) });
      const answer = { errors };
      this._sessionLog.logResponse(name, params, answer);
      return answer;
    }
  }
  install({ tools: { BrowserBackend, browserTools } });
  const server = new BrowserBackend();
  server._sessionLog = { logResponse: (name, params, answer) => lines.push([name, answer]) };
  const refused = await server.callTool("browser_evaluate", { function: REFUSED["an answer prepended to the app's main"] });
  assert.match(refused.errors[0], /^Error: Not run, .*\(\.prepend\(\).*Return what the script read instead/);
  assert.deepStrictEqual(ran, []);
  assert.deepStrictEqual(lines, [["browser_evaluate", refused]]);
  // What the explorer types is not a script, whatever it says.
  const typed = { text: "el.innerHTML = 'x'" };
  await server.callTool("browser_type", typed);
  await server.callTool("browser_evaluate", { function: "() => document.title" });
  assert.deepStrictEqual(ran, [typed, { function: "() => document.title" }]);
});

test("code browser_run_code_unsafe loads from a file is read as the tool reads it", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vv-script-guard-"));
  try {
    fs.writeFileSync(path.join(dir, "show.js"), REFUSED["Playwright's setContent"]);
    const response = { resolveClientFilename: async name => path.join(dir, name) };
    await assert.rejects(check("browser_run_code_unsafe", { filename: "show.js", code: "async page => 1" }, response), /\.setContent\(/);
    // browser_evaluate's filename is where its result goes, not where its code is.
    await check("browser_evaluate", { filename: "missing.txt", function: "() => 1" }, response);
  } finally {
    fs.rmSync(dir, { recursive: true });
  }
});
