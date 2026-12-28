// The QAE harness's session log, whole. Loaded into playwright-mcp's server with `node --require`, before its cli.js.
//
// playwright-mcp's --save-session writes a tool call to session-*/session.md only when the call succeeds
// (BrowserBackend.callTool in the pinned 0.0.81 logs after the tool's handler and the result's rendering return). A call
// that throws is answered with its error and never written: a browser_run_code_unsafe snippet whose wait timed out
// after it had signed out and opened an API URL, a click whose navigation broke the snapshot. The gates read that log as
// the list of what the explorer did (gates/_session_log.py), so the requests the dropped call sent read as the page's
// own, and the console entries it caused were credited to the next call that succeeded. On a consumer's QA run of
// 2026-12-10 the explorer signed out and opened an API URL in such a call, the site answered 401, and with that call
// missing from the log qae-artifacts failed a run whose criteria all passed.
//
// So no call is left out:
//   - a tool's handler that throws reports the error on its response instead (what callTool's own catch tells the
//     explorer), so callTool goes on to render the result, with the page and the console entries the call caused, and
//     logs it like any other call;
//   - a call callTool still answers without logging (its result failed to render, an unknown tool, invalid arguments)
//     is logged with the answer the explorer got, when it was answered, as the build logs every other call.
// A script that would put something on the page is refused here, before its handler runs (script-guard.js), and logged as
// a call that threw.
// A build without BrowserBackend.callTool or browserTools stops the server: a silent miss would bring the gap back.
// Playwright names an error after the library call nearest a frame outside it, so a call that fails inside a tool's
// handler now reads `object.handle: ...` where it read `browserBackend.callTool: ...`; a script's own calls keep their
// names (`page.waitForURL: ...`). No gate reads that prefix.
const { createRequire } = require("module");
const path = require("path");
const guard = require("./script-guard.js");

const WRAPPED = Symbol.for("vibe-verifier.session-log");

function install(core) {
  const { BrowserBackend, browserTools } = core.tools || {};
  if (typeof BrowserBackend?.prototype?.callTool !== "function" || !Array.isArray(browserTools))
    throw new Error("session-log.js: this playwright-mcp build has no BrowserBackend.callTool or browserTools to log every call through");
  if (BrowserBackend.prototype[WRAPPED]) return;
  BrowserBackend.prototype[WRAPPED] = true;
  for (const tool of browserTools) {
    const handle = tool.handle;
    tool.handle = async function (context, params, response, signal) {
      try {
        await guard.check(tool.schema.name, params, response);
        return await handle.call(this, context, params, response, signal);
      } catch (error) {
        response.addError(String(error));
      }
    };
  }
  const callTool = BrowserBackend.prototype.callTool;
  BrowserBackend.prototype.callTool = async function (name, rawArguments = {}, signal) {
    const log = this._sessionLog;
    if (!log) return callTool.call(this, name, rawArguments, signal);
    if (!log[WRAPPED]) {
      // The answers the log holds, by identity: calls may run at once, so a flag per log would mix them up.
      const logged = new WeakSet(), logResponse = log.logResponse;
      log.logResponse = function (toolName, toolArgs, responseObject) {
        logged.add(responseObject);
        return logResponse.call(this, toolName, toolArgs, responseObject);
      };
      log[WRAPPED] = logged;
    }
    const answer = await callTool.call(this, name, rawArguments, signal);
    if (!log[WRAPPED].has(answer)) {
      const { _meta, ...given } = rawArguments || {};
      log.logResponse(name, given, answer);
    }
    return answer;
  };
}

// The playwright-core the server loads: the one beside the cli.js node was asked to run (process.argv[1]).
function load(argv = process.argv) {
  if (!argv[1]) throw new Error("session-log.js: load it with node --require before playwright-mcp's cli.js");
  return createRequire(path.resolve(argv[1]))("playwright-core/lib/coreBundle");
}

// Under --require it runs before any main module; a test that requires it installs it itself.
if (require.main === undefined) install(load());

module.exports = { install, load };
