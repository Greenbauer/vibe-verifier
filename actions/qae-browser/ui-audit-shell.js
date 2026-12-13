// The layout audit's shell form, which ui-audit.js runs when it is the program node was started with (`node
// actions/qae-browser/ui-audit.js ...`): the same measures the hook takes in the QAE explorer's browser, on any page a
// browser can reach, before a push:
//
//     node actions/qae-browser/ui-audit.js [--width N]... [--storage-state FILE] [--channel chrome] [--copy FILE]
//                                          [--record FILE] [--offline] URL...
//
// --width defaults to 1280 and 375. --storage-state signs the browser in (Playwright's storage
// state file, as `npx playwright codegen --save-storage` writes it). --channel chrome uses the
// installed Google Chrome instead of the Playwright build's chromium. --copy FILE also writes the
// pages' copy record there, for `bin/vibe-verifier copy-audit`. --record FILE also writes each
// finding there as the hook's ui-audit.jsonl lines, for a gate to read (the email-audit gate).
// --offline sends no request to the network (a loopback address still answers), so a page saved
// to disk (a rendered email) is measured without it: a remote image keeps the size its tag sets. It prints
// one line per finding and exits 1 when there is one, 0 when there is none, 2 when a page cannot
// be opened.
const fs = require("fs");
const path = require("path");
const { record, recordIcons, recordModals, recordCopy } = require("./ui-audit.js");
const { recordContrast, recordDark, useToolchain } = require("./contrast.js");

// Playwright comes from the catalog's pinned browser toolchain (tools/qae-browser).
function parse(argv) {
  const options = { widths: [], urls: [] };
  for (let i = 0; i < argv.length; i++) {
    const flag = { "--width": "width", "--storage-state": "storageState", "--channel": "channel", "--copy": "copy", "--record": "recordFile" }[argv[i]];
    if (argv[i] === "--offline") options.offline = true;
    else if (flag === "width") options.widths.push(Number(argv[++i]));
    else if (flag) options[flag] = argv[++i];
    else options.urls.push(argv[i]);
  }
  return options;
}

// Offline, every request goes to a proxy that is not there, in every window the audit opens (the dark-mode and modal
// windows are contexts of their own): a file: or data: address needs no request.
function launchOptions(channel, offline) {
  const options = channel ? { channel } : {};
  if (offline) options.proxy = { server: "http://127.0.0.1:9" };
  return options;
}

async function main(argv) {
  const { widths, urls, storageState, channel, copy, recordFile, offline } = parse(argv);
  if (!urls.length || widths.some(width => !(width > 0))) {
    console.error("usage: node actions/qae-browser/ui-audit.js [--width N]... [--storage-state FILE] [--channel chrome] [--copy FILE] [--record FILE] [--offline] URL...");
    return 2;
  }
  const catalog = path.join(__dirname, "..", "..");
  const tools = require("child_process").execFileSync("python3", [path.join(catalog, "bin", "vibe-verifier"), "tool", "qae-browser"], { encoding: "utf8" }).trim();
  const { chromium } = require(require.resolve("playwright", { paths: [tools] }));
  useToolchain(tools);
  const browser = await chromium.launch(launchOptions(channel, offline));
  let count = 0, status = 0;
  const copied = new Set();
  if (copy) fs.writeFileSync(copy, "");
  if (recordFile) fs.writeFileSync(recordFile, "");
  try {
    for (const width of widths.length ? widths : [1280, 375]) {
      const context = await browser.newContext({ viewport: { width, height: 900 }, storageState });
      const page = await context.newPage();
      for (const url of urls) {
        try {
          await page.goto(url, { waitUntil: "load", timeout: 60000 });
        } catch (error) {
          console.error(`${url}: ${error.message.split("\n")[0]}`);
          status = 2;
          continue;
        }
        await page.waitForTimeout(1500);
        const print = line => {
          count++;
          if (recordFile) fs.appendFileSync(recordFile, JSON.stringify(line) + "\n");
          console.log(`${line.page} @${line.width}px ${line.rule}: ${line.text || line.at}${line.other ? ` / ${line.other}` : ""}: ${line.detail}`);
        };
        const written = new Set();
        await record(page, print, written);
        await recordContrast(page, print, written);
        await recordDark(page, print, written, new Set());
        await recordIcons(page, print, written, new Set(), Infinity);
        await recordModals(page, print, written, { pending: [], pages: new Map(), busy: false });
        if (copy) await recordCopy(page, line => fs.appendFileSync(copy, JSON.stringify(line) + "\n"), copied);
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
  console.error(`ui-audit: ${count} finding(s)`);
  return status || (count ? 1 : 0);
}

exports.parse = parse;
exports.run = argv => main(argv).then(code => process.exit(code), error => { console.error(error); process.exit(2); });
