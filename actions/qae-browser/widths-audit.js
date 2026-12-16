// The width capture's time limits and its layout audit at a captured width (widths.js): `within`, the audit's page-scroll
// rule first and the whole audit after it, and the stop that ends a script of ours still running in the page. Split from
// widths.js, which installs and captures.

const QUICK_WAIT = 2000;
// How long past MEASURE_WAIT the audit is waited for: it checks its deadline between rule groups, so one group may run on.
const STOP_GRACE = 1000;
const TIMED_OUT = Symbol("timed out");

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

// The layout audit of `page` at a captured width: first its page-scroll rule alone (`quick`, within QUICK_WAIT), then
// the whole audit (`measure`, null after an earlier width's ran out), told to stop itself in the page `wait` ms on
// and waited for a second more. {} when the whole audit finished; otherwise its late findings are dropped and
// {audit: "page-scroll only"}. The page-scroll rule runs first because a page runs one script at a time: started after
// an audit that ran out, it would wait behind it. The audit stops in the page, not only here, for the same reason: an
// audit still running there would hold the next width's screenshot and the explorer's next action. When a script of
// ours still runs in the page past its wait anyway (a page that freezes its clock never reaches the deadline; one rule
// group can run long), `stop` ends it from outside the page (stopper below).
// How many of our scripts had signalled their start (stopper's `started`) before the next one is run: a stop sent later
// ends only a script of ours that started after it.
const started = stop => (typeof stop.started === "function" ? stop.started() : 0);

async function audit(page, measure, quick, wait, stop = async () => {}) {
  if (quick) {
    const mark = started(stop);
    const scroll = Promise.resolve().then(() => quick(page));
    scroll.catch(() => {});
    if (await within(scroll, QUICK_WAIT, TIMED_OUT) === TIMED_OUT) await stop(mark);   // the audit must not start late
  }
  if (!measure) return { audit: "page-scroll only" };
  let live = true;
  const mark = started(stop);
  const full = Promise.resolve().then(() => measure(page, () => live, wait));
  full.catch(() => {});   // abandoned when the wait runs out; it writes nothing after
  // `measure` resolves false when the audit stopped at its deadline in the page.
  const done = await within(full, wait + STOP_GRACE, TIMED_OUT);
  if (done !== TIMED_OUT && done !== false) return {};
  live = false;
  if (done === TIMED_OUT) await stop(mark);   // its in-page deadline did not hold (a frozen clock, a long rule group)
  return { audit: "page-scroll only" };
}

// Ends the script of ours the page is running, from outside it: Chrome DevTools Protocol's Runtime.terminateExecution,
// sent on a session attached when the hook is installed, since a session attached while the page is busy waits behind
// the very script it would end. Measured in Chromium (2026-12-16): a busy evaluate ended in 6 ms, and the page's own
// state and click handlers worked after. A browser that gives no session (not Chromium) gets a stop that does nothing,
// and the in-page deadline alone.
//
// terminateExecution ends the current execution or, when none runs, the next one, and a busy page may be busy with its
// own code while our script waits in its queue. So it is sent only while a script of ours runs: each one calls the
// binding START as its first statement (ui-audit.js), which reaches us at once even while the script runs on (3 ms into
// a busy script, in Chromium), and a stop ends nothing unless a start came after its `mark` (stop.started() before the
// script was run). The app's own long task, with our script still queued behind it, sends no start, so it is never
// ended. Then a no-op evaluate goes first, on the same session: an answer within BUSY_PROBE means our script already
// finished and nothing runs. When busy, that no-op waits behind our script and runs right after it, and a second no-op
// follows the termination, so a termination that finds nothing running lands on our own no-ops.
const BUSY_PROBE = 500;
const START = "__vibeVerifierStarted";
function stopper(page) {
  let starts = 0;
  const session = Promise.resolve()
    .then(() => (typeof page.context === "function" && page.context().newCDPSession ? page.context().newCDPSession(page) : null))
    .then(async cdp => {
      if (!cdp) return null;
      cdp.on("Runtime.bindingCalled", event => { if (event.name === START) starts += 1; });
      await cdp.send("Runtime.addBinding", { name: START });
      return cdp;
    })
    .catch(() => null);
  const stop = async (mark = Infinity) => {
    const cdp = await session;
    if (!cdp || !(starts > mark)) return;   // no session, or no script of ours started: the page is busy with its own
    const probe = Promise.resolve().then(() => cdp.send("Runtime.evaluate", { expression: "0" })).catch(() => {});
    if (await within(probe.then(() => "idle"), BUSY_PROBE, "busy") === "idle") return;
    await Promise.resolve().then(() => cdp.send("Runtime.terminateExecution")).catch(() => {});
    // A second no-op after the termination, on the same session: it runs before any page code that queued behind it,
    // so a termination that found nothing running (the probe answered just late) lands here.
    const absorb = Promise.resolve().then(() => cdp.send("Runtime.evaluate", { expression: "0" })).catch(() => {});
    await within(Promise.all([probe, absorb]), STOP_GRACE);
  };
  stop.started = () => starts;
  return stop;
}

module.exports = { within, audit, stopper, TIMED_OUT, QUICK_WAIT, STOP_GRACE, BUSY_PROBE, START };
