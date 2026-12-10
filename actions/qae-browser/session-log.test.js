// session-log.js against a stand-in for the pinned playwright-mcp's BrowserBackend: what its callTool and SessionLog do
// (BrowserBackend.callTool and SessionLog.logResponse in the coreBundle.js of the playwright-core @playwright/mcp 0.0.81
// pins), so the hook's two layers run with no browser. tests/test_qae_session_log.py drives the real build.
const assert = require("assert");
const test = require("node:test");
const { install, load } = require("./session-log.js");

// A stand-in for the build: callTool logs a call only when its handler and the rendering both return, and answers a
// call that throws, an unknown tool or invalid arguments with an error it never logs.
function build() {
  class BrowserBackend {
    constructor(tools, lines) {
      this._tools = tools;
      this._sessionLog = { logResponse: (name, args, answer) => lines.push({ name, args, answer }) };
    }

    async callTool(name, rawArguments = {}) {
      const tool = this._tools.find(tool => tool.schema.name === name);
      if (!tool) return { content: [{ type: "text", text: `### Error\nTool "${name}" not found` }], isError: true };
      if (rawArguments.invalid) return { content: [{ type: "text", text: "### Error\nInvalid arguments" }], isError: true };
      const errors = [];
      const response = { addError: error => errors.push(error) };
      let answer;
      try {
        await tool.handle({}, rawArguments, response);
        if (rawArguments.unrenderable) throw new Error("Target page, context or browser has been closed");
        answer = { content: [{ type: "text", text: errors.length ? "### Error\n" + errors.join("\n") : "### Result\nok" },
                             { type: "text", text: "- New console entries: console.log#L1" }], ...(errors.length ? { isError: true } : {}) };
        this._sessionLog.logResponse(name, rawArguments, answer);
      } catch (error) {
        answer = { content: [{ type: "text", text: "### Error\n" + String(error) }], isError: true };
      }
      return answer;
    }
  }
  const handlers = {
    browser_navigate: async () => {},
    browser_run_code_unsafe: async (_, params) => {
      if (params.code.includes("throw")) throw new Error("TimeoutError: page.waitForURL: Timeout 500ms exceeded.");
    },
  };
  const browserTools = Object.entries(handlers).map(([name, handle]) => ({ schema: { name }, handle }));
  return { tools: { BrowserBackend, browserTools } };
}

function backend(core, lines) {
  // As the build does: the server's tools are copies of browserTools made after the hook ran (filteredTools).
  return new core.tools.BrowserBackend(core.tools.browserTools.map(tool => ({ ...tool })), lines);
}

test("a call whose handler throws is logged in its place, with the console entries it caused", async () => {
  const core = build(), lines = [];
  install(core);
  const server = backend(core, lines);
  await server.callTool("browser_navigate", { url: "http://site/" });
  const answer = await server.callTool("browser_run_code_unsafe", { code: "async (page) => { await page.goto('/api/report'); throw 1 }" });
  await server.callTool("browser_navigate", { url: "http://site/login" });
  assert.deepStrictEqual(lines.map(line => line.name), ["browser_navigate", "browser_run_code_unsafe", "browser_navigate"]);
  assert.strictEqual(answer.isError, true);
  assert.match(answer.content[0].text, /^### Error\nError: TimeoutError: page\.waitForURL/);
  assert.match(lines[1].answer.content[1].text, /New console entries/);
});

test("without the hook the build leaves that call out: the gap the hook closes", async () => {
  const core = build(), lines = [];
  const server = backend(core, lines);
  await server.callTool("browser_navigate", { url: "http://site/" });
  await server.callTool("browser_run_code_unsafe", { code: "throw" });
  assert.deepStrictEqual(lines.map(line => line.name), ["browser_navigate"]);
});

test("a call answered without being logged is logged with the answer the explorer got, its own arguments only", async () => {
  const core = build(), lines = [];
  install(core);
  const server = backend(core, lines);
  const unrenderable = await server.callTool("browser_navigate", { url: "http://site/", unrenderable: true, _meta: { cwd: "/w" } });
  await server.callTool("browser_resize", { width: 375 });
  await server.callTool("browser_navigate", { invalid: true });
  assert.deepStrictEqual(lines.map(line => [line.name, line.args]),
    [["browser_navigate", { url: "http://site/", unrenderable: true }], ["browser_resize", { width: 375 }],
     ["browser_navigate", { invalid: true }]]);
  assert.strictEqual(lines[0].answer, unrenderable);
  assert.ok(lines.every(line => line.answer.isError));
});

test("every call is logged once, also when calls run at once", async () => {
  const core = build(), lines = [];
  install(core);
  const server = backend(core, lines);
  await Promise.all([
    server.callTool("browser_navigate", { url: "http://site/a" }),
    server.callTool("browser_run_code_unsafe", { code: "throw" }),
    server.callTool("browser_navigate", { url: "http://site/b", unrenderable: true }),
    server.callTool("browser_navigate", { url: "http://site/c" }),
  ]);
  assert.strictEqual(lines.length, 4);
  assert.deepStrictEqual(new Set(lines.map(line => line.args.url || line.args.code)),
    new Set(["http://site/a", "throw", "http://site/b", "http://site/c"]));
});

test("installing twice wraps once, and a server with no session log is left alone", async () => {
  const core = build(), lines = [];
  install(core);
  install(core);
  const server = backend(core, lines);
  await server.callTool("browser_run_code_unsafe", { code: "throw" });
  assert.strictEqual(lines.length, 1);
  const quiet = backend(core, []);
  quiet._sessionLog = undefined;
  assert.strictEqual((await quiet.callTool("browser_run_code_unsafe", { code: "throw" })).isError, true);
});

test("a build without the pieces it wraps stops the server", () => {
  assert.throws(() => install({ tools: { browserTools: [] } }), /no BrowserBackend\.callTool or browserTools/);
  assert.throws(() => install({ tools: { BrowserBackend: class { async callTool() {} } } }), /no BrowserBackend\.callTool or browserTools/);
  assert.throws(() => load(["node"]), /load it with node --require/);
});
