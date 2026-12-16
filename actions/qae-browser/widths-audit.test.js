// The width capture's audit timing (widths-audit.js). The capture paths that use it are tested in widths.test.js.
const assert = require("node:assert");
const { test } = require("node:test");

const audit = require("./widths-audit.js");

test("within gives the promise's value, or `late` once the time passes", async () => {
  assert.strictEqual(await audit.within(Promise.resolve(7), 100, "late"), 7);
  assert.strictEqual(await audit.within(new Promise(() => {}), 10, "late"), "late");
});

// A CDP session whose evaluate answers at once when the page is idle, or only after terminateExecution when busy.
function session(busy) {
  const sent = [];
  let release;
  const blocked = new Promise(resolve => { release = resolve; });
  return {
    sent,
    send: async method => {
      sent.push(method);
      if (method === "Runtime.terminateExecution") release();
      if (method === "Runtime.evaluate" && busy) await blocked;
      return {};
    },
  };
}

const tab = cdp => ({ context: () => ({ newCDPSession: async () => cdp }) });

test("the stopper ends a busy page's script, then its own queued no-op takes any termination left over", async () => {
  const cdp = session(true);
  await audit.stopper(tab(cdp))();
  assert.deepStrictEqual(cdp.sent, ["Runtime.evaluate", "Runtime.terminateExecution", "Runtime.evaluate"]);
});

test("the stopper sends no termination to an idle page: it would end the page's own next script", async () => {
  // terminateExecution ends the current execution or, when none runs, the next one.
  const cdp = session(false);
  await audit.stopper(tab(cdp))();
  assert.deepStrictEqual(cdp.sent, ["Runtime.evaluate"]);
});

test("the stopper attaches its session when it is made, before any script of ours runs; a browser with none is a no-op", async () => {
  const made = [];
  audit.stopper({ context: () => ({ newCDPSession: async p => { made.push(p); return session(false); } }) });
  await new Promise(resolve => setImmediate(resolve));
  assert.strictEqual(made.length, 1);
  await audit.stopper({})();
  await audit.stopper({ context: () => ({ newCDPSession: async () => { throw new Error("not Chromium"); } }) })();
});
