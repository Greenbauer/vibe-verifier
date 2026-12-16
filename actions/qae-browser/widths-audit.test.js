// The width capture's audit timing (widths-audit.js). The capture paths that use it are tested in widths.test.js.
const assert = require("node:assert");
const { test } = require("node:test");

const audit = require("./widths-audit.js");

test("within gives the promise's value, or `late` once the time passes", async () => {
  assert.strictEqual(await audit.within(Promise.resolve(7), 100, "late"), 7);
  assert.strictEqual(await audit.within(new Promise(() => {}), 10, "late"), "late");
});

test("the stopper ends the page's script on a session attached when it is made; a browser with none is a no-op", async () => {
  const sent = [], made = [];
  const tab = { context: () => ({ newCDPSession: async p => { made.push(p); return { send: async method => sent.push(method) }; } }) };
  const stop = audit.stopper(tab);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepStrictEqual(made, [tab], "attached at once, before any script of ours runs");
  await stop();
  assert.deepStrictEqual(sent, ["Runtime.terminateExecution"]);
  await audit.stopper({})();   // no context, no session: nothing to end, and no error
  await audit.stopper({ context: () => ({ newCDPSession: async () => { throw new Error("not Chromium"); } }) })();
});
