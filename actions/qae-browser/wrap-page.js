// The wrapped-label rule of the layout audit (ui-audit-page.js, whose header lists every rule): a short label in a
// pill, badge, button or tab laid out on more than one line. A subscribed app's quote panel showed its margin pill
// as an arrow above "12.5%", in a card with room for both on one line (2026-11-06); the glyph rule judges only a
// mark of three characters or fewer, and nothing else measured lines. ui-audit.js runs this file beside
// ui-audit-page.js and glyph-page.js as one script, so `boxed`, `visible`, `radius` and CONTROL come from there.
const LABEL = { words: 4, chars: 24 };   // a label longer than this may wrap: it is a sentence, not a label
const TAB = '[role=tab], [role=status], [role=switch]';

// Text a screen reader reads and a person does not see: a clipped or collapsed box (a .sr-only span).
function hidden(node) {
  const s = getComputedStyle(node);
  return !visible(node) || (s.position === "absolute" && (s.clip !== "auto" || s.clipPath !== "none"));
}

// An icon drawn from a font's ligature ("add", "close"): an icon font first in the stack (system stacks end in
// "Segoe UI Symbol", which every label inherits), or an icon class of its own.
const ICON_CLASS = /(^|\s)(icon|material-[\w-]+|fa[srbl]?|bi|glyphicon)(\s|$)/i;
const iconText = node => /icon|symbol|glyph|awesome/i.test(getComputedStyle(node).fontFamily.split(",")[0]) || ICON_CLASS.test(node.className);

// The rectangles a person reads as the label: each line of its text, and each icon beside it.
function pieces(el, icons) {
  const out = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (n.nodeType === 3) {
      if (!n.textContent.trim() || hidden(n.parentElement) || (!icons && iconText(n.parentElement))) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      out.push(...[...range.getClientRects()].filter(r => r.width > 0 && r.height > 0));
    } else if (icons && (n.tagName.toLowerCase() === "svg" || n.tagName === "IMG") && visible(n)) {
      out.push(n.getBoundingClientRect());
    }
  }
  return out;
}

// How many lines the rectangles fill: two that share more than 1px of height are one line.
function lines(rects) {
  const bands = [];
  for (const r of [...rects].sort((a, b) => a.top - b.top)) {
    const band = bands.find(b => r.top < b.bottom - 1 && r.bottom > b.top + 1);
    if (band) { band.top = Math.min(band.top, r.top); band.bottom = Math.max(band.bottom, r.bottom); }
    else bands.push({ top: r.top, bottom: r.bottom });
  }
  return bands.length;
}

// A pill or badge: boxed and every corner rounded to half its height, so it was drawn for one line.
function pill(el, r) {
  if (r.height > 96 || !boxed(el)) return false;
  const s = getComputedStyle(el);
  return ["TopLeft", "TopRight", "BottomLeft", "BottomRight"].every(k => radius(s, k, r) >= r.height / 2 - 1);
}

function wrapRules(add) {
  for (const el of document.querySelectorAll("body *")) {
    const r = el.getBoundingClientRect();   // size first: it is the cheap test, and most elements fail it
    if (r.height < 10 || r.height > 96 || el.closest("svg") || (el.parentElement && el.parentElement.closest(CONTROL + ", " + TAB))) continue;
    const text = el.textContent.replace(/\s+/g, " ").trim();
    if (!text || text.length > LABEL.chars || text.split(" ").length > LABEL.words || !visible(el)) continue;
    // A pill's icon and text count as its label; a button's or tab's icon (an svg, an img or an icon font's
    // ligature) may sit above its text by design. Text only a screen reader reads is no line a person sees.
    const isPill = pill(el, r);
    if (!isPill && !el.matches(CONTROL + ", " + TAB)) continue;
    let n = 0;
    try { n = lines(pieces(el, isPill)); } catch (e) { continue; }   // one odd element never costs the page's other findings
    if (n > 1) add("wrapped-label", el, `its label "${text}" takes ${n} lines; a label this short belongs on one`);
  }
}

// The broken-number rule: a number laid out on more than one line. A subscribed app's dashboard tile showed its count
// of 739 transactions as "73" above "9" (2026-12-02): the value allowed a break anywhere (`overflow-wrap: anywhere`) and
// a sparkline beside it took the room. Nothing a person reads as one quantity may break; an identifier (a tracking or
// account number, an order id) may have to break to fit a phone (`identifier` below).
const NUMBER = /\d(?:[\d,.]*\d)?/g;

// How many lines one run of text takes: its boxes are one font's, so a box starting more than half its height below the
// last starts a line. `lines` cannot tell: lines set tighter than the font's own height overlap (a 26px number at
// line-height 1.1 draws each line's box 31px tall, 28.6px below the last, so two lines share 3px), and a label's
// boxes of different sizes (a corner count over a button's text) overlap by little and are one line.
function numberLines(rects) {
  let count = 0, last = -Infinity;
  for (const r of [...rects].sort((a, b) => a.top - b.top)) {
    if (r.top > last + r.height / 2) { count++; last = r.top; }
  }
  return count;
}

// The whitespace-separated word of `text` around position `at`, and whether it is an identifier, not a quantity: longer
// than 16 characters, or a letter against a digit or joined to it by a hyphen or underscore (INV-2026-000123, a UUID, a
// commit hash, v2.3.1), which a narrow cell set to `word-break: break-all` may break inside one of its digit runs. A
// currency's letters stand apart from the digits by its symbol (CA$1,234.00, R$12), and a unit follows them (739ms,
// 12.5%): both are quantities.
function word(text, at) {
  const start = text.slice(0, at).search(/\S*$/), rest = text.slice(at).search(/\s|$/);
  return text.slice(start, at + rest);
}
const identifier = w => w.length > 16 || /[A-Za-z][-_]?\d/.test(w);

// Each number in text node `n` that takes more than one line, with how many it takes.
function brokenNumbers(n) {
  const out = [];
  const text = n.textContent;
  for (const m of text.matchAll(NUMBER)) {
    if (m[0].length < 2 || identifier(word(text, m.index))) continue;
    const range = document.createRange();
    range.setStart(n, m.index);
    range.setEnd(n, m.index + m[0].length);
    const count = numberLines([...range.getClientRects()].filter(r => r.width > 0 && r.height > 0));
    if (count > 1) out.push([m[0], count]);
  }
  return out;
}

function numberRules(add) {
  for (const el of document.querySelectorAll("body *")) {
    const texts = [...el.childNodes].filter(n => n.nodeType === 3 && /\d[\d,.]*\d/.test(n.textContent));
    if (!texts.length || el.closest("svg") || hidden(el)) continue;
    for (const [number, count] of texts.flatMap(brokenNumbers)) add("broken-number", el, `the number "${number}" breaks across ${count} lines`);
  }
}

if (typeof module !== "undefined") module.exports = wrapRules;
