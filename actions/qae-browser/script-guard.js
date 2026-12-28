// Refuses a script of the QAE explorer's that would put anything on the page, before it runs.
//
// The harness measures what each page shows (ui-audit.js: its layout, its text), and cannot tell what a script put
// there from what the site rendered. On a consumer's run of 2026-12-24 the explorer sent a request from a script and
// prepended a <pre> with the raw JSON answer to the app's <main>, to have it in the step's screenshot. The line did not
// wrap, so the audit failed the run on a sideways scroll the site does not have. A React page also throws on its next
// update when a script rewrote its elements (2026-12-05). The prompt forbids both; this holds the explorer to it.
//
// session-log.js calls it before the handler of each tool that runs the explorer's code, so the harness's own scripts
// never pass through it. It reads the code, not the page: a script that only reads, sends a request, or builds an element
// it never inserts (a canvas to read a color from) runs as before. `append` is also how FormData, Headers and
// URLSearchParams take a value, so it counts only on an element the code names or beside an element the code makes; a
// script that appends bare text through a variable is not seen.
const fs = require("fs");

const TOOLS = ["browser_evaluate", "browser_run_code_unsafe"];
const PUTS = [
  /\.\s*(?:appendChild|insertBefore|insertAdjacent(?:HTML|Element|Text)|replaceChild|replaceChildren|replaceWith|prepend|before|after)\s*\(/,
  /\.\s*(?:innerHTML|outerHTML|textContent|innerText)\s*\+?=(?!=)/,
  /\bdocument\s*\.\s*write(?:ln)?\s*\(/,
  /\.\s*(?:setContent|addStyleTag|addScriptTag)\s*\(/,   // Playwright's own, from browser_run_code_unsafe
  /(?:\b(?:body|head|documentElement)|\b(?:querySelector|getElementById)\([^)]*\))\s*[?!]?\s*\.\s*append\s*\(/,
];
const MAKES = /\b(?:createElement(?:NS)?|createTextNode|createContextualFragment|cloneNode)\s*\(|\bnew\s+(?:Image|Option|Audio)\b/;
const APPEND = /\.\s*append\s*\(/;

// The part of `code` that would put something on the page, or "" when nothing would.
function puts(code) {
  for (const pattern of PUTS) {
    const found = pattern.exec(code);
    if (found) return found[0];
  }
  return MAKES.test(code) && APPEND.test(code) ? APPEND.exec(code)[0] : "";
}

// Throws, for the explorer to read as the call's error, when tool `name` called with `params` would run such code.
// browser_run_code_unsafe may name a file to load its code from, resolved as the tool itself does.
async function check(name, params, response) {
  if (!TOOLS.includes(name)) return;
  const file = name === "browser_run_code_unsafe" && params.filename;
  const code = file ? fs.readFileSync(await response.resolveClientFilename(file), "utf8") : params.function || params.code;
  const found = puts(String(code || ""));
  if (found) throw new Error(`Not run, and nothing in it was sent: this script would put something on the page (${found.trim()}). `
    + "The harness measures what the page shows, and would report what a script put there as the site's own defect. "
    + "Return what the script read instead, and quote it in the step's line; the screenshot shows the page as the site left it.");
}

module.exports = { check, puts };
