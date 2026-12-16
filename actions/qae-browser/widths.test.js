// The width captures' own tests (widths.js), with a stand-in for the Playwright page. Run by tests/test_qae_widths.py;
// tests/test_qae_widths_live.py drives the real browser.
const assert = require("node:assert");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const widths = require("./widths.js");

const temp = () => fs.mkdtempSync(path.join(os.tmpdir(), "vv-widths-"));

// A page at 1280x800 whose accessibility tree reads `trees` in turn and that shows a popup when `popup` is true;
// `take` is its screenshot, which reports the width it was taken at.
function page({ popup = false, typed = false, trees = ["tree", "tree"], frames = true, type = "text/html" } = {}) {
  let size = { width: 1280, height: 800 };
  const sizes = [];
  return {
    sizes,
    viewportSize: () => size,
    setViewportSize: async given => { size = given; sizes.push(given.width); },
    // The frames wait (no argument) never settles on a page whose requestAnimationFrame is stubbed.
    // The typing check reads the page's tracker (widths.js TRACK_TYPING); the popup check takes its selectors.
    evaluate: (fn, arg) => (String(fn).includes("contentType") ? Promise.resolve(type)
      : String(fn).includes("__vibeVerifierTyped") ? Promise.resolve(typed)
      : arg !== undefined ? Promise.resolve(popup) : frames ? Promise.resolve() : new Promise(() => {})),
    waitForTimeout: async () => {},
    url: () => "https://site.example/api/options?recordId=7",
    // install() adds the typing tracker to every document, as Playwright's Page allows.
    addInitScript: async () => {},
    locator: () => ({ ariaSnapshot: async () => trees.shift() }),
    take: async function () { return Buffer.from(`shot at ${size.width}`); },
  };
}

const record = dir => fs.readFileSync(path.join(dir, widths.RECORD), "utf8").trim().split("\n").map(line => JSON.parse(line));
const sha256 = text => crypto.createHash("sha256").update(text).digest("hex");

test("the widths are the file's, once each, whole numbers above zero; none without a file", () => {
  const dir = temp();
  fs.writeFileSync(path.join(dir, "widths"), "1280\n375\n375\n\nmobile\n0\n");
  assert.deepStrictEqual(widths.widths(path.join(dir, "widths")), [1280, 375]);
  assert.deepStrictEqual(widths.widths(path.join(dir, "missing")), []);
});

test("each other width is captured, measured and recorded by the explorer's screenshot, and the window put back", async () => {
  const dir = temp(), tab = page(), measured = [];
  const shot = Buffer.from("the explorer's shot");
  await widths.capture(tab, tab.take, {}, shot, { dir, wanted: [1280, 375, 768], measure: async p => measured.push(p.viewportSize().width) });
  assert.deepStrictEqual(tab.sizes, [375, 768, 1280]);
  assert.deepStrictEqual(measured, [375, 768]);
  const lines = record(dir);
  assert.deepStrictEqual(lines.map(line => [line.shot, line.width, line.disturbed]),
    [[sha256(shot), 375, false], [sha256(shot), 768, false]]);
  assert.strictEqual(fs.readFileSync(path.join(dir, lines[0].file), "utf8"), "shot at 375");
});

test("a page whose tree reads differently after the round trip is recorded as disturbed", async () => {
  const dir = temp(), tab = page({ trees: ["menu open", "menu closed"] });
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375] });
  assert.strictEqual(record(dir)[0].disturbed, true);
});

test("an open menu, listbox, tooltip or map popup is never resized", async () => {
  const dir = temp(), tab = page({ popup: true });
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375] });
  assert.deepStrictEqual(tab.sizes, []);
  assert.deepStrictEqual(record(dir).map(line => line.skipped), ["a menu, listbox, tooltip or map popup was open"]);
});

test("a page that is not HTML (a JSON response) is never resized: its type is recorded instead", async () => {
  // A consumer, 2026-12-16: two large JSON responses outlasted the capture's time limit at 375.
  const dir = temp(), tab = page({ type: "application/json" });
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375] });
  assert.deepStrictEqual(tab.sizes, []);
  // The address without its query: what the gate finds in the run's network record.
  assert.deepStrictEqual(record(dir), [{ shot: sha256("x"), not_html: "application/json", url: "https://site.example/api/options" }]);
});

test("an HTML page is still captured at each other width", async () => {
  const dir = temp(), tab = page({ type: "text/html" });
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375] });
  assert.deepStrictEqual(tab.sizes, [375, 1280]);
  assert.deepStrictEqual(record(dir).map(line => line.width), [375]);
});

test("a page with typed, unsent input in a text field is never resized", async () => {
  const dir = temp(), tab = page({ typed: true });
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375] });
  assert.deepStrictEqual(tab.sizes, []);
  assert.deepStrictEqual(record(dir).map(line => line.skipped), ["a text field held unsent input"]);
});

test("a capture that fails puts the window back before the failure reaches the hook", async () => {
  const dir = temp(), tab = page();
  const failing = async () => { throw new Error("tab closed"); };
  await assert.rejects(widths.capture(tab, failing, {}, Buffer.from("x"), { dir, wanted: [1280, 375] }), /tab closed/);
  assert.deepStrictEqual(tab.sizes, [375, 1280]);
});

test("a page that draws no frame is still captured, after a bounded wait, and put back", async () => {
  const dir = temp(), tab = page({ frames: false });
  const started = Date.now();
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375] });
  assert.ok(Date.now() - started < 4 * widths.FRAMES_WAIT, "the frames wait is bounded");
  assert.deepStrictEqual(tab.sizes, [375, 1280]);
  assert.deepStrictEqual(record(dir).map(line => line.width), [375]);
});

test("a capture that outlasts its budget is given up: the window is put back, the step recorded as skipped", async () => {
  const dir = temp(), tab = page();
  const stalled = () => new Promise(() => {});   // a screenshot that never comes back
  const started = Date.now();
  await widths.capture(tab, stalled, {}, Buffer.from("x"), { dir, wanted: [1280, 375, 768], budget: 200 });
  assert.ok(Date.now() - started < 2000, "given up after its budget");
  assert.deepStrictEqual(tab.sizes, [375, 1280]);   // the first width, then put back; never the second
  assert.deepStrictEqual(record(dir).map(line => line.skipped), ["the capture took longer than 200 ms a width"]);
  await new Promise(resolve => setTimeout(resolve, 300));
  assert.deepStrictEqual(tab.sizes, [375, 1280], "the abandoned capture resizes nothing more");
});

test("a screenshot that comes back after the budget leaves no capture and no further resize or measure", async () => {
  const dir = temp(), tab = page(), measured = [];
  const late = () => new Promise(resolve => setTimeout(() => resolve(Buffer.from("late")), 400));
  await widths.capture(tab, late, {}, Buffer.from("x"), { dir, wanted: [1280, 375, 768], budget: 100,
    measure: async p => measured.push(p.viewportSize().width) });
  await new Promise(resolve => setTimeout(resolve, 700));   // the abandoned capture's screenshot has come back
  assert.deepStrictEqual(tab.sizes, [375, 1280]);
  assert.deepStrictEqual(measured, []);
  assert.ok(!fs.existsSync(path.join(dir, "widths")), "no capture file");
  assert.deepStrictEqual(record(dir).map(line => line.skipped), ["the capture took longer than 100 ms a width"]);
});

// A tab whose class carries Page.screenshot, as Playwright's does, so install() wraps it; it writes `path` as Playwright
// does and reports the width it was taken at.
function tab() {
  class Tab {
    async screenshot(options = {}) {
      const data = Buffer.from(`shot at ${this.viewportSize().width}`);
      if (options.path) fs.writeFileSync(options.path, data);
      return data;
    }
  }
  return Object.assign(new Tab(), page());
}

test("a step screenshot the explorer's own code saves to a file is captured; another file or a clip is not", async () => {
  // An explorer walking in browser_run_code_unsafe saves each step with page.screenshot({path}); the hook skipped
  // every screenshot with a path, so its criteria had no capture at the other width and the gate refused them.
  const dir = temp(), list = path.join(dir, "list");
  fs.writeFileSync(list, "1280\n375\n");
  process.env.VV_QAE_WIDTHS = list;
  try {
    const one = tab();
    widths.install(one, dir);
    fs.mkdirSync(path.join(dir, "qae", "features"), { recursive: true });
    await one.screenshot({ path: path.join(dir, "qae", "AC1-step-1.png"), fullPage: true });
    await one.screenshot({ path: path.join(dir, "qae", "features", "pick-step-2.png") });
    await one.screenshot({ path: path.join(dir, "export-row.png") });
    await one.screenshot({ clip: { x: 0, y: 0, width: 10, height: 10 } });
    await one.screenshot();
    const lines = fs.readFileSync(path.join(dir, widths.RECORD), "utf8").split("\n").filter(Boolean).map(line => JSON.parse(line));
    // The two step files and the plain viewport screenshot, each once at 375; neither the other file nor the clip.
    assert.deepStrictEqual(lines.map(line => [line.shot, line.width]), Array(3).fill([sha256("shot at 1280"), 375]));
    assert.strictEqual(fs.readFileSync(path.join(dir, "qae", "AC1-step-1.png"), "utf8"), "shot at 1280", "the explorer's file is its own");
    assert.deepStrictEqual(one.sizes, [375, 1280, 375, 1280, 375, 1280]);
  } finally {
    delete process.env.VV_QAE_WIDTHS;
  }
});

test("an audit that outlasts its limit keeps the capture, runs the page-scroll rule alone and drops its late findings", async () => {
  // A consumer's list of 1,128 quotes (49,447 elements, 2026-12-16): the full audit at 375 took most of the capture's
  // time, and the whole capture outlasted its limit, so the step had no 375 pixel capture.
  const dir = temp(), tab = page(), written = [], quick = [];
  const slow = async (p, live) => {   // ignores its deadline: past the limit and its grace, it is abandoned
    await new Promise(resolve => setTimeout(resolve, 1300));
    if (live()) written.push(p.viewportSize().width);
  };
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375], budget: 1000, measureBudget: 50,
    measure: slow, quick: async p => quick.push(p.viewportSize().width) });
  await new Promise(resolve => setTimeout(resolve, 400));   // the abandoned audit has finished, after the capture
  assert.deepStrictEqual(record(dir).map(line => [line.width, line.audit]), [[375, "page-scroll only"]]);
  assert.ok(fs.existsSync(path.join(dir, record(dir)[0].file)), "the 375 pixel capture was kept");
  assert.deepStrictEqual(quick, [375]);
  assert.deepStrictEqual(written, [], "the abandoned audit wrote nothing");
  assert.deepStrictEqual(tab.sizes, [375, 1280]);
});

test("the page-scroll rule runs before the whole audit, and an audit within its limit is recorded as a full one", async () => {
  // A page runs one script at a time: the page-scroll rule started after an audit that ran out would wait behind it.
  const dir = temp(), tab = page(), order = [];
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 375],
    measure: async () => order.push("audit"), quick: async () => order.push("page-scroll") });
  assert.deepStrictEqual(record(dir).map(line => [line.width, line.audit]), [[375, undefined]]);
  assert.deepStrictEqual(order, ["page-scroll", "audit"]);
});

test("an audit that stops itself at its deadline marks the capture, and the widths after it get the page-scroll rule alone", async () => {
  // A page runs one script at a time: a full audit at each later width would run out again and hold every screenshot.
  const dir = temp(), tab = page(), audits = [], quick = [];
  await widths.capture(tab, tab.take, {}, Buffer.from("x"), { dir, wanted: [1280, 768, 375], measureBudget: 50,
    measure: async (p, live, ms) => { audits.push([p.viewportSize().width, ms]); return false; },
    quick: async p => quick.push(p.viewportSize().width) });
  assert.deepStrictEqual(audits, [[768, 50]], "the audit is told its limit, and runs at the first width only");
  assert.deepStrictEqual(quick, [768, 375]);
  assert.deepStrictEqual(record(dir).map(line => [line.width, line.audit]), [[768, "page-scroll only"], [375, "page-scroll only"]]);
});

test("a later width that runs out of time skips only itself: the widths captured before it stand", async () => {
  const dir = temp(), tab = page();
  let shots = 0;
  const take = async function () {   // the second capture's screenshot never comes back in time
    shots += 1;
    if (shots === 2) await new Promise(resolve => setTimeout(resolve, 400));
    return Buffer.from(`shot ${shots}`);
  };
  await widths.capture(tab, take, {}, Buffer.from("x"), { dir, wanted: [1280, 768, 375], budget: 100 });
  const lines = record(dir);
  assert.deepStrictEqual(lines.map(line => line.width || line.skipped), [768, "the capture took longer than 100 ms a width"]);
  assert.ok(fs.existsSync(path.join(dir, lines[0].file)), "the 768 pixel capture was kept");
  assert.strictEqual(tab.sizes[tab.sizes.length - 1], 1280, "the window is put back");
});

test("an audit that outlasts its limit and its grace is ended in the page; one that finishes is left alone", async () => {
  // A page that freezes its clock never reaches the audit's in-page deadline, and one rule group can run long.
  const dir = temp(), stops = [];
  const hung = async () => new Promise(() => {});   // never returns, as an audit on a frozen clock would not
  await widths.capture(page(), page().take, {}, Buffer.from("x"), { dir, wanted: [1280, 375], measureBudget: 50,
    measure: hung, stop: async () => stops.push("stop") });
  assert.deepStrictEqual(stops, ["stop"]);
  assert.deepStrictEqual(record(dir).map(line => line.audit), ["page-scroll only"]);
  const done = temp(), none = [];
  await widths.capture(page(), page().take, {}, Buffer.from("x"), { dir: done, wanted: [1280, 375],
    measure: async () => {}, stop: async () => none.push("stop") });
  assert.deepStrictEqual(none, []);
});

test("a page-scroll rule that outlasts its limit is ended before the audit starts", async () => {
  const dir = temp(), order = [];
  await widths.capture(page(), page().take, {}, Buffer.from("x"), { dir, wanted: [1280, 375],
    quick: async () => new Promise(() => {}), stop: async () => order.push("stop"), measure: async () => order.push("audit") });
  assert.deepStrictEqual(order, ["stop", "audit"]);
});

test("install() wires the page's stop: an audit that hangs on an installed tab is ended through its CDP session", async () => {
  const dir = temp(), list = path.join(dir, "list"), sent = [];
  fs.writeFileSync(list, "1280\n375\n");
  process.env.VV_QAE_WIDTHS = list;
  try {
    const one = tab();
    let release;
    const blocked = new Promise(resolve => { release = resolve; });
    let started;
    one.context = () => ({ newCDPSession: async () => ({
      on: (event, handler) => { if (event === "Runtime.bindingCalled") started = () => handler({ name: "__vibeVerifierStarted" }); },
      send: async method => {   // a busy page: evaluate waits
        sent.push(method);
        if (method === "Runtime.terminateExecution") release();
        if (method === "Runtime.evaluate") await blocked;
        return {};
      },
    }) });
    // An audit that says it started (as ui-audit.js's scripts do) and never returns.
    widths.install(one, dir, async () => { started(); return new Promise(() => {}); }, undefined, { measureBudget: 50 });
    await one.screenshot();   // the explorer's screenshot, through the hook install() set up
    assert.ok(sent.includes("Runtime.terminateExecution"), sent.join(", "));
  } finally {
    delete process.env.VV_QAE_WIDTHS;
  }
});

test("a capture whose page-scroll rule and audit both hang, each then stopped, is still kept: the stops are in its time", async () => {
  // Each stop may take a busy probe and a grace (widths-audit.js); the capture's limit counts both.
  const dir = temp();
  const hang = async () => new Promise(() => {});
  const stop = async () => new Promise(resolve => setTimeout(resolve, 1200));
  await widths.capture(page(), page().take, {}, Buffer.from("x"), { dir, wanted: [1280, 375], budget: 100, measureBudget: 50,
    quick: hang, measure: hang, stop });
  assert.deepStrictEqual(record(dir).map(line => [line.width, line.audit, line.skipped]), [[375, "page-scroll only", undefined]]);
});
