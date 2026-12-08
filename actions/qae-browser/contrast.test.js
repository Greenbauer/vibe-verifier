// The low-contrast rule's recording (contrast.js), with a stand-in for the Playwright page. Run by tests/test_ui_audit.py;
// tests/test_qae_ui_audit_contrast.py measures real pages, light and dark, where a browser is installed.
const assert = require("node:assert");
const { test } = require("node:test");

const contrast = require("./contrast.js");

const faint = (at, detail) => ({ rule: "low-contrast", at, text: "Short buffer", detail });

// A page at `url` whose contrast measures answer each of `answers` in turn; axe-core is on it once `loaded`.
function page(url, answers, { loaded = true } = {}) {
  const calls = [];
  return {
    calls,
    url: () => url,
    viewportSize: () => ({ width: 1280 }),
    evaluate: async script => {
      calls.push(script === contrast.probe ? "probe" : script === contrast.script ? "measure" : "axe");
      if (script === contrast.probe) return loaded;
      if (script === contrast.script) return answers.shift() || [];
      loaded = true;
    },
  };
}

test("a finding is written once per page, width and element, with the page's query dropped", async () => {
  const written = [], seen = new Set();
  const tab = page("https://site.test/shipments/1?tab=live", [[faint("main > span", "4.34:1")], [faint("main > span", "4.34:1")]]);
  await contrast.recordContrast(tab, line => written.push(line), seen);
  await contrast.recordContrast(tab, line => written.push(line), seen);
  assert.deepStrictEqual(written, [{ page: "https://site.test/shipments/1", width: 1280, ...faint("main > span", "4.34:1") }]);
});

test("axe-core is put on a page once, and only when it is not there, from the toolchain named", async () => {
  // A toolchain folder holding a stand-in axe-core, as tools/qae-browser's npm ci leaves the real one.
  const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
  const toolchain = fs.mkdtempSync(path.join(os.tmpdir(), "vv-contrast-"));
  fs.mkdirSync(path.join(toolchain, "node_modules", "axe-core"), { recursive: true });
  fs.writeFileSync(path.join(toolchain, "node_modules", "axe-core", "axe.min.js"), "window.axe = {};");
  fs.writeFileSync(path.join(toolchain, "node_modules", "axe-core", "package.json"), '{"name": "axe-core"}');
  contrast.useToolchain(toolchain);
  const tab = page("https://site.test/", [[], []], { loaded: false });
  await contrast.recordContrast(tab, () => {}, new Set());
  await contrast.recordContrast(tab, () => {}, new Set());
  assert.deepStrictEqual(tab.calls, ["probe", "axe", "measure", "probe", "measure"]);
});

test("a dark-mode finding names its theme, under the explorer's page, and one with the light colours is not repeated", async () => {
  const written = [], seen = new Set();
  await contrast.recordContrast(page("https://site.test/s", [[faint("p", "4.34:1, #6b7370 text on #f4f2ea; needs 4.5:1")]]),
    line => written.push(line), seen);
  // The window of the hook's own: the same faint label, unchanged by the dark theme, and a chip the dark theme broke.
  const dark = page("https://site.test/s?redirected=1", [[faint("p", "4.34:1, #6b7370 text on #f4f2ea; needs 4.5:1"),
    faint("span", "1.29:1, #fdc975 text on #eff471; needs 4.5:1")]]);
  await contrast.recordContrast(dark, line => written.push(line), seen, { where: "https://site.test/s", width: 1280, theme: "dark" });
  assert.deepStrictEqual(written.map(line => [line.page, line.width, line.at, line.theme, line.detail]), [
    ["https://site.test/s", 1280, "p", undefined, "4.34:1, #6b7370 text on #f4f2ea; needs 4.5:1"],
    ["https://site.test/s", 1280, "span", "dark", "dark mode: 1.29:1, #fdc975 text on #eff471; needs 4.5:1"],
  ]);
});

test("the tab's finding is written though the dark window found the same colours first (content that loads late)", async () => {
  const written = [], seen = new Set(), same = faint("p", "4.34:1, #6b7370 text on #f4f2ea; needs 4.5:1");
  await contrast.recordContrast(page("https://site.test/s", [[same]]), line => written.push(line), seen, { theme: "dark" });
  await contrast.recordContrast(page("https://site.test/s", [[same]]), line => written.push(line), seen);
  assert.deepStrictEqual(written.map(line => line.theme), ["dark", undefined]);
});

// A browser whose read-only window loads `landed` (the explorer's page, or where the app sent it) and measures `found` there.
function darkBrowser(landed, found) {
  const window = { goto: async () => {}, waitForLoadState: async () => {}, waitForTimeout: async () => {}, url: () => landed,
    viewportSize: () => ({ width: 1280 }), evaluate: async script => (script === contrast.script ? found : true) };
  return { newContext: async options => ({ options, route: async () => {}, routeWebSocket: async () => {}, newPage: async () => window,
    close: async () => {} }) };
}
const explorerOn = (url, browser, viewport = { width: 1280 }) => ({ url: () => url, viewportSize: () => viewport,
  context: () => ({ browser: () => browser, storageState: async () => ({ cookies: [], origins: [] }) }) });

test("the dark window's findings are filed under the explorer's page, and a window sent elsewhere writes none", async () => {
  const chip = faint("span", "1.29:1, #fdc975 text on #eff471; needs 4.5:1"), written = [];
  await contrast.recordDark(explorerOn("https://site.test/app?id=1", darkBrowser("https://site.test/app?id=1", [chip])),
    line => written.push(line), new Set(), new Set());
  // The app keeps its sign-in in session storage, which a storage state does not carry: the window lands on its sign-in page.
  await contrast.recordDark(explorerOn("https://site.test/other", darkBrowser("https://site.test/login", [chip])),
    line => written.push(line), new Set(), new Set());
  assert.deepStrictEqual(written.map(line => [line.page, line.theme, line.detail]),
    [["https://site.test/app", "dark", "dark mode: 1.29:1, #fdc975 text on #eff471; needs 4.5:1"]]);
});

test("with no fixed window the dark window sizes itself at 1280 but labels as the tab does, so a label faint in both is written once", async () => {
  const label = faint("p", "4.34:1, #6b7370 text on #f4f2ea; needs 4.5:1"), written = [], seen = new Set();
  const tab = { ...page("https://site.test/s", [[label]]), viewportSize: () => null };
  await contrast.recordContrast(tab, line => written.push(line), seen);
  const browser = darkBrowser("https://site.test/s", [label]), opened = [];
  const newContext = browser.newContext;
  browser.newContext = async options => { opened.push(options.viewport.width); return newContext(options); };
  await contrast.recordDark(explorerOn("https://site.test/s", browser, null), line => written.push(line), seen, new Set());
  assert.deepStrictEqual(opened, [1280]);
  assert.deepStrictEqual(written.map(line => [line.width, line.theme]), [[null, undefined]]);
});

test("a measure the page's navigation interrupts writes nothing and does not throw", async () => {
  const written = [];
  const gone = { url: () => "https://site.test/", viewportSize: () => null, evaluate: async () => { throw new Error("Execution context was destroyed"); } };
  await contrast.recordContrast(gone, line => written.push(line), new Set());
  assert.deepStrictEqual(written, []);
});

test("the dark window is opened once per page, and a page with no second context is left alone", async () => {
  const opened = [];
  const browser = { newContext: async options => { opened.push(options.colorScheme); throw new Error("no second context"); } };
  const tab = { url: () => "https://site.test/s?x=1", viewportSize: () => ({ width: 375 }),
    context: () => ({ browser: () => browser, storageState: async () => ({ cookies: [], origins: [] }) }) };
  const measured = new Set();
  await contrast.recordDark(tab, () => {}, new Set(), measured);
  await contrast.recordDark({ ...tab, url: () => "https://site.test/s?x=2" }, () => {}, new Set(), measured);
  assert.deepStrictEqual(opened, ["dark"]);
  await contrast.recordDark({ ...tab, url: () => "about:blank" }, () => {}, new Set(), new Set());
  assert.deepStrictEqual(opened, ["dark"]);
});
