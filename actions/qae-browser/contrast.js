// The layout audit's low-contrast rule: text a person cannot read against what is painted behind it, judged by axe-core's
// color-contrast check (contrast-page.js), the engine a consumer's own accessibility tests use, so the two agree.
//
// ui-audit.js runs it at two places:
//
// - In the explorer's tab, at each of the audit's measures (recordContrast), in whatever theme the tab shows: light
//   unless the explorer switched it. Open dialogs and other states the explorer passes through are measured too.
// - Once per page, in a window of its own with the system set to dark (recordDark): signed in as the explorer is,
//   from its storage state, with prefers-color-scheme: dark, the page loaded again and measured. The window shares the
//   explorer's sign-in with the app's real server, so, like the modal replays' (modal-dismiss.js), it can only read. A site that picks its
//   theme from the system setting at load shows its dark theme there, which the explorer's walk, in light, never
//   measures (a subscribed app's dark-mode status band, 2026-12-07: pale chips on a lime band read at 1.29:1 and
//   1.82:1). A site that keeps its theme in storage the explorer's toggle wrote shows that theme instead. Its findings
//   carry `theme: "dark"` and a detail that starts "dark mode:"; one whose colours are the ones the explorer's tab
//   measured for the same element is the same defect and is not written again.
//
// axe-core comes from the browser toolchain (tools/qae-browser), which the explorer's playwright-mcp runs from: the
// hook's process is `node <toolchain>/node_modules/@playwright/mcp/cli.js`, so its script's folder is inside it. The
// shell form and the tests name the toolchain with useToolchain. A page axe-core cannot run on is left unmeasured.
const fs = require("fs");
const path = require("path");

const read = name => fs.readFileSync(path.join(__dirname, name), "utf8");
const script = `(async () => {\n${read("ui-audit-page.js")}\n${read("contrast-page.js")}\nreturn contrastFindings();\n})()`;
const RULE = "low-contrast";
// Whether axe-core is on the page already: it is put there once per document, not at every measure.
const probe = "typeof window.axe === 'object' && typeof window.axe.run === 'function'";

let toolchain = path.dirname(process.argv[1] || ".");
let axeSource;

function useToolchain(dir) {
  toolchain = dir;
  axeSource = undefined;
}

function axe() {
  if (axeSource === undefined) axeSource = fs.readFileSync(require.resolve("axe-core/axe.min.js", { paths: [toolchain] }), "utf8");
  return axeSource;
}

// Measures the page and hands each low-contrast finding not written before to `write`, labelled with `where` and `width`
// (the explorer's page and width, for a window of the hook's own, even a width of null) and, for that window, its theme. Never the explorer's problem: a
// page that navigates mid-measure, or that axe-core cannot run on, is measured at the next chance.
async function recordContrast(page, write, written, { where, width, theme } = {}) {
  try {
    const { pageOf } = require("./ui-audit.js");
    const at = pageOf(page.url());
    where = where || at;
    if (width === undefined) width = (page.viewportSize() || {}).width || null;
    if (!(await page.evaluate(probe))) await page.evaluate(axe());
    const found = await page.evaluate(script);
    if (pageOf(page.url()) !== at) return;
    for (const finding of found) {
      // The colours are in the key: the dark window's finding with the colours the tab measured for that element is the
      // same defect, so it is not written. The tab's is written whatever the dark window found first.
      const key = seen => JSON.stringify([where, width, RULE, finding.at, finding.detail, seen]);
      if (written.has(key(theme || "tab")) || (theme && written.has(key("tab")))) continue;
      written.add(key(theme || "tab"));
      write({ page: where, width, ...finding, ...(theme ? { theme, detail: `${theme} mode: ${finding.detail}` } : {}) });
    }
  } catch {
    // the tab navigated or closed mid-measure, or axe-core could not run there
  }
}

// Loads the explorer's page once in a window of its own with the system set to dark and measures its contrast there.
// Nothing when the page was measured dark before or the browser gives no second context. The address is read once, as
// recordWide in ui-audit.js reads it. A window sent elsewhere (a sign-in page, when the app keeps its session in
// session storage or IndexedDB, which a storage state does not carry) is not the explorer's page and is not measured.
async function recordDark(page, write, written, measured) {
  let context;
  try {
    const { pageOf } = require("./ui-audit.js");
    // The explorer's width labels the findings, as its tab's measure labels them (null with no fixed window); 1280 only
    // sizes the window then.
    const url = page.url(), where = pageOf(url), width = (page.viewportSize() || {}).width || null;
    const browser = page.context().browser();
    if (measured.has(where) || !browser || !/^(https?|file):/.test(url)) return;
    measured.add(where);
    const { readOnlyContext } = require("./modal-dismiss.js");
    context = await readOnlyContext(browser, { viewport: { width: width || 1280, height: 900 }, colorScheme: "dark",
      storageState: await page.context().storageState() });
    const dark = await context.newPage();
    await dark.goto(url, { waitUntil: "load", timeout: 20000 });
    await dark.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});   // text its data fills late
    await dark.waitForTimeout(500);
    if (pageOf(dark.url()) !== where) return;
    await recordContrast(dark, write, written, { where, width, theme: "dark" });
  } catch {
    // a page that will not load a second time, or a browser that cannot open a second context
  } finally {
    if (context) await context.close().catch(() => {});
  }
}

module.exports = { recordContrast, recordDark, useToolchain, script, probe, RULE };
