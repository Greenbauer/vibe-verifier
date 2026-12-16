// The width capture's audit timing (widths-audit.js). The capture paths that use it are tested in widths.test.js.
const assert = require("node:assert");
const { test } = require("node:test");

const audit = require("./widths-audit.js");

test("within gives the promise's value, or `late` once the time passes", async () => {
  assert.strictEqual(await audit.within(Promise.resolve(7), 100, "late"), 7);
  assert.strictEqual(await audit.within(new Promise(() => {}), 10, "late"), "late");
});

// A CDP session whose evaluate answers at once when the page is idle, or only after terminateExecution when busy;
// `start()` is a script of ours calling the start binding (ui-audit.js), as Chromium reports it.
function session(busy) {
  const sent = [], handlers = {};
  let release;
  const blocked = new Promise(resolve => { release = resolve; });
  return {
    sent,
    on: (event, handler) => { handlers[event] = handler; },
    start: () => handlers["Runtime.bindingCalled"]({ name: audit.START }),
    send: async method => {
      if (method !== "Runtime.addBinding") sent.push(method);
      if (method === "Runtime.terminateExecution") release();
      if (method === "Runtime.evaluate" && busy) await blocked;
      return {};
    },
  };
}

const tab = cdp => ({ context: () => ({ newCDPSession: async () => cdp }) });
const attached = () => new Promise(resolve => setImmediate(resolve));

test("the stopper ends a script of ours that started and still runs, then its own queued no-ops take any leftover", async () => {
  const cdp = session(true), stop = audit.stopper(tab(cdp));
  await attached();
  const mark = stop.started();
  cdp.start();
  await stop(mark);
  assert.deepStrictEqual(cdp.sent, ["Runtime.evaluate", "Runtime.terminateExecution", "Runtime.evaluate"]);
});

test("the stopper ends nothing when no script of ours started: the page is busy with its own code", async () => {
  // Our script waits in the page's queue behind the app's long task; ending "the current script" would end the app's.
  const cdp = session(true), stop = audit.stopper(tab(cdp));
  await attached();
  const mark = stop.started();
  await stop(mark);
  assert.deepStrictEqual(cdp.sent, []);
});

test("the stopper sends no termination once our script finished: it would end the page's own next script", async () => {
  // terminateExecution ends the current execution or, when none runs, the next one.
  const cdp = session(false), stop = audit.stopper(tab(cdp));
  await attached();
  const mark = stop.started();
  cdp.start();
  await stop(mark);
  assert.deepStrictEqual(cdp.sent, ["Runtime.evaluate"]);
});

test("the stopper attaches its session and binding when it is made; a browser with none is a no-op", async () => {
  const made = [];
  audit.stopper({ context: () => ({ newCDPSession: async p => { made.push(p); return session(false); } }) });
  await attached();
  assert.strictEqual(made.length, 1);
  await audit.stopper({})(0);
  await audit.stopper({ context: () => ({ newCDPSession: async () => { throw new Error("not Chromium"); } }) })(0);
});
