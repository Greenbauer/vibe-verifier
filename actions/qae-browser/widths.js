// The QAE harness's width captures. ui-audit.js installs this on every tab playwright-mcp opens (--init-page).
//
// A repository may ask for each criterion to be seen at more than one viewport width (the qae-artifacts gate's
// --widths, which actions/qae-inputs writes to qae-inputs/widths, one per line). The explorer used to do that
// itself: resize, reach the state again, screenshot, resize back. In 660 walked runs of the subscribed
// repositories (2026-11-09) that was 27% of its tool calls, and none of 185 distinct FAIL verdicts came from it: the two
// about a width were at a width the criterion itself named, which the explorer still walks.
//
// So the harness does it. Every time the explorer saves a screenshot of the viewport (browser_take_screenshot,
// which calls Page.screenshot with no clip, or its own code's page.screenshot to a step screenshot's file), and
// before that call returns, the same page is resized in place to
// each other width the file lists, given two frames (at most a second) and a moment to lay out, screenshotted,
// measured by the layout audit at that width, and put back. Each capture goes to widths/<digest>-<width>.png in
// the run's output directory, and one line to widths.jsonl:
//
//     {"shot": "<sha256 of the explorer's screenshot>", "width": 375, "file": "widths/<...>-375.png",
//      "disturbed": false}
//
// The qae-artifacts gate finds a step's captures by its screenshot's digest, so neither the hook nor the gate
// needs the file name the explorer chose, which playwright-mcp only picks after the screenshot is taken.
// Every step is captured, not only a criterion's end state, which no hook can tell apart from the steps before it.
//
// In place, because the state a step shows (a dialog, a filled form, a selected row) is often not at any address
// a second window could load. The explorer's own width checks resized in place too, in 72% of the 3,665 sampled.
// A resize can change a page's state (a menu that closes, a component a breakpoint swaps), so a capture is skipped
// while a popup floats over the page (a menu, listbox, tooltip or map popup the next action may need), and `disturbed` says when
// the page's accessibility tree read differently after the round trip than before it. The capture runs inside
// the explorer's own tool call, so it never races the explorer's next action.
//
// A page that is not an HTML document (an API's JSON response, which Chrome shows as text) has no layout to see at
// another width, so it is not resized: its type and address are recorded instead,
// {"shot": "<sha256>", "not_html": "application/json", "url": "https://site.example/api/items"}, and the gate holds a
// criterion whose steps all showed such pages to no width, for a record whose address the run's network record
// (console-pages.js) shows loaded as a page answered with a type that is not HTML. Resizing one was no check, and a large
// one outlasted CAPTURE_WAIT and was refused for a missing 375 pixel capture (a consumer, 2026-12-16).
//
// Never the explorer's problem: anything that fails here leaves the explorer's screenshot as it was taken.
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

const WRAPPED = Symbol.for("vibe-verifier.widths");
const RECORD = "widths.jsonl";
const SETTLE = 250;   // ms after two frames: a layout that animates into place (a drawer, a reflowing grid)
// The longest the two frames are waited for. A page that stubs requestAnimationFrame (an explorer freezing an intro
// animation to time it, as both of a consumer's did on 2026-11-10) never draws another frame, and an unbounded wait
// held the explorer's screenshot call until its job timed out, 30 minutes later, with nothing walked.
const FRAMES_WAIT = 1000;
// The longest one width's capture may take (resize, frames, screenshot) before the whole capture is given up: the page
// can stall the hook in ways no single wait above anticipates, and the hook must never hold the explorer. A width took
// about 1.5 s in the live tests. Given up, the window is put back and the step is recorded as skipped, as a step a popup
// covered is. The layout audit at that width has a limit of its own, below, so a slow audit no longer costs the capture.
const CAPTURE_WAIT = 8000;
// The longest the layout audit may take at a captured width, larger than CAPTURE_WAIT: it no longer risks the capture,
// only holds the explorer a little longer on a very large page. It walks every element: on a consumer's list of 1,128
// quotes (49,447 elements, a desktop table and its phone cards both in the page, 2026-12-16) it took 2.9 s of a 4.7 s
// capture on a fast laptop, and the runner's whole capture outlasted CAPTURE_WAIT, so the step had no 375 pixel capture
// and the gate refused its criterion. Past this limit the audit's findings are dropped, the capture stands, and only the
// page-scroll rule's stand (it runs first, within QUICK_WAIT, and measures one box's widths before it looks at any
// element), so the overflow a phone width shows most is still caught. widths.jsonl says so: "audit": "page-scroll only",
// and the qae-artifacts gate names each such step and width in a note that does not block, so a person sees what the
// audit did not measure.
const MEASURE_WAIT = 20000;
const QUICK_WAIT = 2000;
// How long past MEASURE_WAIT the audit is waited for: it checks its deadline between rule groups, so one group may run on.
const STOP_GRACE = 1000;
const TIMED_OUT = Symbol("timed out");
// A popup the explorer's next action may be about to use, which a resize could close: a menu, listbox or tooltip that
// shows and floats over the page (it, or a wrapper up to FLOAT_DEPTH levels above, is positioned absolute or fixed, as
// a dropdown's or tooltip's popper is). A menu in the page's flow (navigation marked role=menu) is not one, and neither
// is a trigger's aria-expanded: a subscribed app's sidebar toggle says expanded for as long as the sidebar shows, and
// read as an open popup it stopped every capture on every page (2026-11-09). Neither is a menu in a header or
// navigation landmark (a fixed header's role=menu navigation floats as a dropdown does, and is always there), nor one
// smaller than MIN_POPUP pixels a side (a tooltip kept for screen readers): either would stop every capture too. A
// dropdown a header opens still counts when its library portals it out of the header (Radix, MUI); one rendered in
// place there (Headless UI without an anchor) is resized like the rest of the page, and `disturbed` records it.
// A map's popup counts too (Leaflet's, Mapbox GL's, MapLibre's), though it carries no role: a resize refits or pans
// the map, the popup moves with its marker, and the map's own box clips it. A consumer's shipment map refit on the round
// trip and carried an open group popup's Close above the map's edge, so the explorer's next click, on that Close, landed
// on the page around it, a different popup step on each run (2026-11-15).
const POPUP = "[role=menu], [role=listbox], [role=tooltip], .leaflet-popup, .mapboxgl-popup, .maplibregl-popup";
// A step screenshot's file, as the prompt names it (qae/ACn-step-k.png, qae/features/<id>-step-k.png) and the gate
// reads it. An explorer that walks a criterion in browser_run_code_unsafe saves each step with page.screenshot({path}):
// one of a consumer's explorers saved all but three of its steps that way (2026-11-10), and with every such file
// skipped as a script's own, nine criteria had no capture and the gate refused them. Any other file a script writes is
// still left alone.
const STEP_FILE = /-step-[0-9]+\.png$/i;
const STANDING = "header, nav, [role=banner], [role=navigation], [role=menubar]";
const FLOAT_DEPTH = 4;
const MIN_POPUP = 8;

// The widths qae-inputs/widths lists (VV_QAE_WIDTHS names another file); [] without one.
function widths(file = process.env.VV_QAE_WIDTHS || "qae-inputs/widths") {
  if (!fs.existsSync(file)) return [];
  return [...new Set(fs.readFileSync(file, "utf8").split(/\s+/).filter(Boolean).map(Number).filter(n => Number.isInteger(n) && n > 0))];
}

const sha256 = data => crypto.createHash("sha256").update(data).digest("hex");

// `promise`'s value, or `late` when `ms` pass first. Timed here, in the hook, not in the page: a page that stubs
// requestAnimationFrame may stub its timers too.
async function within(promise, ms, late) {
  let timer;
  try {
    return await Promise.race([promise, new Promise(resolve => { timer = setTimeout(() => resolve(late), ms); })]);
  } finally {
    clearTimeout(timer);
  }
}

async function settle(page) {
  const frames = page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  frames.catch(() => {});   // abandoned when the wait runs out; the tab may close under it later
  await within(frames, FRAMES_WAIT);
  await page.waitForTimeout(SETTLE);
}

async function popupOpen(page) {
  return page.evaluate(([selector, standing, depth, least]) => [...document.querySelectorAll(selector)].some(el => {
    const box = el.getBoundingClientRect(), style = getComputedStyle(el);
    if (box.width < least || box.height < least || style.visibility === "hidden" || Number(style.opacity) === 0) return false;
    if (el.parentElement && el.parentElement.closest(standing)) return false;
    for (let node = el, level = 0; node && node !== document.body && level <= depth; node = node.parentElement, level++) {
      if (["absolute", "fixed"].includes(getComputedStyle(node).position)) return true;
    }
    return false;
  }), [POPUP, STANDING, FLOAT_DEPTH, MIN_POPUP]);
}

// A text field holding what the explorer typed and has not sent. A page that swaps layouts at a breakpoint by
// rendering its route again (a split screen that becomes the phone page below 768px) drops that draft on the resize,
// and the explorer's next action then lands on an empty form it never left (a consumer's survey builder, 2026-11-10).
// The draft is the step's state, so it is never resized. "Typed" is an `input` event the page received: a field a
// framework keeps in sync (React copies each value it renders into defaultValue, so comparing the two never shows
// typing) and a contenteditable editor are seen, and a value a script set is not. A field counts while it is still on
// the page, enabled and not empty; a form's submit or reset ends its fields' drafts. Choices (a box, a slider, a file)
// and a select's option are not drafts.
const TRACK_TYPING = () => {
  if (window.__vibeVerifierTyped) return;
  const typed = (window.__vibeVerifierTyped = new Set());
  addEventListener("input", event => {
    const field = event.composedPath ? event.composedPath()[0] : event.target;
    if (field && field.nodeType === 1) typed.add(field);
  }, true);
  const sent = event => typed.forEach(field => event.target.contains(field) && typed.delete(field));
  addEventListener("submit", sent, true);
  addEventListener("reset", sent, true);
};
const CHOICES = ["checkbox", "radio", "range", "color", "file", "hidden", "submit", "button", "image", "reset"];
async function draftTyped(page) {
  return page.evaluate(choices => {
    const typed = window.__vibeVerifierTyped;
    if (!typed) return false;
    for (const field of [...typed]) {
      if (!field.isConnected || field.disabled) {
        typed.delete(field);
        continue;
      }
      if (field.tagName === "SELECT" || (field.tagName === "INPUT" && choices.includes(field.type))) continue;
      const text = field.isContentEditable ? field.textContent : "value" in field ? field.value : "";
      if (String(text || "").trim()) return true;
    }
    return false;
  }, CHOICES).catch(() => false);
}

// The page's document type when it is not HTML (document.contentType), or "" for an HTML page or one that cannot say.
async function notHtml(page) {
  const asked = page.evaluate(() => document.contentType);
  asked.catch(() => {});   // abandoned when the wait runs out, as the frames wait is
  const type = await within(asked, FRAMES_WAIT, "").catch(() => "");
  return typeof type === "string" && type && !/html/i.test(type) ? type : "";
}

// The page's address without its query or fragment: what the gate looks up in the run's network record, and no
// place for a credential a query carries to land.
const address = page => { try { const url = new URL(page.url()); return url.origin + url.pathname; } catch { return ""; } };

const tree = page => page.locator("body").ariaSnapshot({ timeout: 2000 }).catch(() => "");

// Captures `page` at each of `wanted` other than its own width, with Playwright's screenshot `take` and the
// explorer's `options`, after the explorer's screenshot `shot`; `measure(page, live)` is the layout audit for the page,
// writing only while `live()` is true, and `quick(page)` its page-scroll rule alone. The capture within `budget` ms a
// width and the audit within `measureBudget`, or none of it is recorded and the window is put back.
async function capture(page, take, options, shot, { dir, wanted, measure, quick, budget = CAPTURE_WAIT, measureBudget = MEASURE_WAIT }) {
  const size = page.viewportSize();
  const others = size ? wanted.filter(width => width !== size.width) : [];
  if (!others.length) return;
  const write = line => fs.appendFileSync(path.join(dir, RECORD), JSON.stringify(line) + "\n");
  const digest = sha256(shot);
  const type = await notHtml(page);
  if (type) {
    write({ shot: digest, not_html: type, url: address(page) });
    return;
  }
  if (await popupOpen(page)) {
    write({ shot: digest, skipped: "a menu, listbox, tooltip or map popup was open" });
    return;
  }
  if (await draftTyped(page)) {
    write({ shot: digest, skipped: "a text field held unsent input" });
    return;
  }
  const run = { over: false, taken: [] };
  const work = captures(page, take, options, { dir, digest, others, size, measure, quick, budget, measureBudget, run });
  work.catch(() => {});   // a failure after the budget ran out has no one left to tell
  const each = budget + (measure ? measureBudget + STOP_GRACE + (quick ? QUICK_WAIT : 0) : 0);
  const done = await within(work, each * others.length, TIMED_OUT);
  if (done === TIMED_OUT || done.over) {
    run.over = true;   // the abandoned capture resizes nothing more: the explorer has the page back
    await page.setViewportSize(size).catch(() => {});
    await settle(page).catch(() => {});   // laid out at its own width again before the explorer's next action
    // The widths captured before the one that ran out stand; the rest are skipped.
    for (const one of run.taken) write({ shot: digest, ...one });
    write({ shot: digest, skipped: "the capture took longer than %d ms a width".replace("%d", budget) });
    return;
  }
  for (const one of done.taken) write({ shot: digest, ...one, disturbed: done.disturbed });
}

// The captures themselves, stopped between steps once `run.over` says the budget ran out.
async function captures(page, take, options, { dir, digest, others, size, measure, quick, budget, measureBudget, run }) {
  const before = await tree(page);
  const taken = run.taken;
  let full = Boolean(measure);   // false once one width's audit ran out: the rest get the page-scroll rule alone
  try {
    for (const width of others) {
      if (run.over) break;
      // The resize and screenshot within `budget`: the audit after it has a limit of its own.
      const shot = (async () => {
        await page.setViewportSize({ width, height: size.height });
        await settle(page);
        return run.over ? null : take.call(page, { ...options, path: undefined });
      })();
      shot.catch(() => {});
      const image = await within(shot, budget, TIMED_OUT);
      if (image === TIMED_OUT) run.over = true;
      if (run.over || !image) break;
      const file = `widths/${digest.slice(0, 16)}-${width}.png`;
      fs.mkdirSync(path.join(dir, "widths"), { recursive: true });
      fs.writeFileSync(path.join(dir, file), image);
      const audited = measure ? await audit(page, full ? measure : null, quick, measureBudget) : {};
      if (audited.audit) full = false;
      taken.push({ width, file, ...audited });
    }
  } finally {
    if (!run.over) {
      await page.setViewportSize(size);
      await settle(page).catch(() => {});
    }
  }
  return { taken, disturbed: (await tree(page)) !== before, over: run.over };
}

// The layout audit of `page` at a captured width: first its page-scroll rule alone (`quick`, within QUICK_WAIT), then
// the whole audit (`measure`, null after an earlier width's ran out), told to stop itself in the page `wait` ms on
// and waited for a second more. {} when the whole audit finished; otherwise its late findings are dropped and
// {audit: "page-scroll only"}. The page-scroll rule runs first because a page runs one script at a time: started after
// an audit that ran out, it would wait behind it. The audit stops in the page, not only here, for the same reason: an
// audit still running there would hold the next width's screenshot and the explorer's next action.
async function audit(page, measure, quick, wait) {
  if (quick) {
    const scroll = Promise.resolve().then(() => quick(page));
    scroll.catch(() => {});
    await within(scroll, QUICK_WAIT);
  }
  if (!measure) return { audit: "page-scroll only" };
  let live = true;
  const full = Promise.resolve().then(() => measure(page, () => live, wait));
  full.catch(() => {});   // abandoned when the wait runs out; it writes nothing after
  // `measure` resolves false when the audit stopped at its deadline in the page.
  const done = await within(full, wait + STOP_GRACE, TIMED_OUT);
  if (done !== TIMED_OUT && done !== false) return {};
  live = false;
  return { audit: "page-scroll only" };
}

// Wraps Page.screenshot, once for the process: the class is shared by every tab. `pages` maps a tab to what its
// capture needs, set by install.
const pages = new WeakMap();

function wrap(page) {
  const owner = Object.getPrototypeOf(page);
  if (owner[WRAPPED]) return;
  const original = owner.screenshot;
  if (typeof original !== "function") throw new Error("widths.js: this Playwright build has no Page.screenshot to capture widths after");
  let capturing = false;
  owner.screenshot = async function (options = {}) {
    const shot = await original.call(this, options);
    const setup = pages.get(this);
    // a hook's own sample, or a file a script writes that is no step's screenshot
    if (!setup || capturing || options.clip || (options.path && !STEP_FILE.test(String(options.path)))) return shot;
    capturing = true;
    try {
      await capture(this, original, options, shot, setup);
    } catch {
      // the tab navigated or closed mid-capture: the explorer's screenshot stands
    } finally {
      capturing = false;
    }
    return shot;
  };
  owner[WRAPPED] = true;
}

// Captures every viewport screenshot of `page` at the other widths qae-inputs/widths lists, into `dir`, measured
// by `measure`. Nothing without the file, or with one width only.
function install(page, dir, measure, quick) {
  const wanted = widths();
  if (wanted.length < 2) return;
  wrap(page);
  pages.set(page, { dir, wanted, measure, quick });
  // Typing is tracked from the page's first document on, and on the one already open.
  // A stand-in page without these (a test's, a scripted explorer's) is captured as before, untracked.
  if (typeof page.addInitScript === "function") page.addInitScript(TRACK_TYPING).catch(() => {});
  if (typeof page.evaluate === "function") Promise.resolve(page.evaluate(TRACK_TYPING)).catch(() => {});
  fs.appendFileSync(path.join(dir, RECORD), "");
}

exports.install = install;
exports.widths = widths;
exports.capture = capture;
exports.RECORD = RECORD;
exports.FRAMES_WAIT = FRAMES_WAIT;
exports.CAPTURE_WAIT = CAPTURE_WAIT;
exports.MEASURE_WAIT = MEASURE_WAIT;
