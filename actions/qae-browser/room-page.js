// The wasted-width rule of the layout audit (ui-audit-page.js, whose header lists every rule): a column of text wrapped
// into a sliver while the space beside its lines stays empty. A subscribed app's cargo-ready email at a 375px window
// (2026-12-11) set each line's item description in a table cell about 80px wide, "Swage XH / MSS-SP95 / A/SA234 /
// WPB TXT / Zinc Plated" a line each and the item number "1300-" above "100431", while the quantity and date cells
// beside it held one line at the top and the rest of the row, some 240px, stood empty. No other rule measures how
// text uses the width it has: nested-inset judges the boxes around a card, not the columns inside it. ui-audit.js
// runs this file beside ui-audit-page.js and wrap-page.js as one script, so `boxed`, `visible`, `hidden`, CONTROL,
// REGION (row-page.js's page regions), INSET and `pageWidth` (inset-page.js) come from there.
//
// It judges a phone's window only (narrower than INSET.phone, 600px, as nested-inset does), where every column competes
// for some 340px. On a desktop a narrow column beside empty space is the layout's choice, not a squeeze: Wikipedia's
// comparison of email clients at 1280 wraps its 20-odd column headers to three lines of six characters beside headers
// that took two.
//
// A block of text is wasting width when all three hold:
// - it wraps: at least `wraps` of its lines end because the column ran out, not at a <br> or the end of a block, so an
//   address or a list of short lines set one under the other on purpose is not judged;
// - its lines are slivers, a word or two each: under `chars` characters a line on average. English words average about
//   five letters, so two of them and the space between make 11 or 12 characters, where a phone's content width (375px
//   less 16px a side) holds about 40 of 14 to 16px text. A narrow heading or a footer's column of links holds three
//   words a line or more (gov.uk's home page at 1280: 17 to 19 characters), and text set to a reading measure on
//   purpose (45 to 75 characters) is never one;
// - the width is there: beside at least `wraps` of the lines that wrapped, the empty space within the box around it (a
//   card's content box, else the page's region) is at least `room` times as wide as the text itself, so the text could
//   take three times its width and a third of its lines. The space beside a wrapped table cell, under a neighbour's
//   short value, is partly that neighbour column's, which other rows fill: with the cell's own width again as the bar,
//   Wikipedia's population table flagged country names beside 1.3 to 1.6 times their width at 1280. The digest's
//   mockup had 2.5 times beside an item description. Ragged-right prose never has the room: the space after a short line is one word.
const WASTE = { wraps: 2, chars: 15, room: 2 };
const WASTE_OBSTACLE = "img, svg, video, canvas, iframe, input, select, textarea, button, [role=button]";

// The box whose display makes `n` a block of its own: the nearest ancestor (or `n`) laid out as a box, not inline.
function blockOf(n) {
  for (let el = n.nodeType === 1 ? n : n.parentElement; el; el = el.parentElement) {
    if (!/^inline|contents/.test(getComputedStyle(el).display)) return el;
  }
  return document.body;
}

// Every block of the page with the text nodes it lays out itself (a nested block's are its own), skipping text a
// person cannot see or does not read as prose: in a control, an svg, code, or a host `skip` names (hidden from sight).
function textBlocks(skip = hidden) {
  const blocks = new Map();
  for (const host of document.querySelectorAll("body, body *")) {
    const texts = [...host.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim());
    if (!texts.length || host.closest("svg, code, pre, kbd, samp, " + CONTROL) || skip(host)) continue;
    const block = blockOf(host);
    if (!blocks.has(block)) blocks.set(block, []);
    blocks.get(block).push(...texts);
  }
  return blocks;
}

const textRects = n => {
  const range = document.createRange();
  range.selectNodeContents(n);
  return [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
};

// The lines `block` lays its own text on, top to bottom, each {top, bottom, left, right, wrapped}: `wrapped` when the
// next line goes on with no <br> and no block between (one text node across two lines, or two inline runs).
function lineBands(block, nodes) {
  const own = new Set(nodes), bands = [];
  let last = null, broke = false;
  const walk = document.createTreeWalker(block, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (n.nodeType === 1) {
      if (n.tagName === "BR" || blockOf(n) === n) broke = true;
      continue;
    }
    if (!own.has(n)) continue;
    textRects(n).forEach((r, i) => {
      let band = bands.find(b => Math.min(b.bottom, r.bottom) - Math.max(b.top, r.top) > Math.min(b.bottom - b.top, r.height) / 2);
      if (!band) bands.push(band = { top: r.top, bottom: r.bottom, left: r.left, right: r.right, wrapped: false });
      else Object.assign(band, { top: Math.min(band.top, r.top), bottom: Math.max(band.bottom, r.bottom), left: Math.min(band.left, r.left), right: Math.max(band.right, r.right) });
      if (last && last !== band && (i > 0 || !broke)) last.wrapped = true;
      last = band;
      broke = false;
    });
  }
  return bands.sort((a, b) => a.top - b.top);
}

// The box whose content edges end the room beside `block`: a card (a box a person sees), a page region, or the body.
function roomBound(block) {
  for (let n = block.parentElement; n && n !== document.body; n = n.parentElement) {
    if (n.matches(REGION + ", dialog, [role=dialog]") || (!/^table-(row|row-group|header-group|footer-group)$/.test(getComputedStyle(n).display) && boxed(n))) return n;
  }
  return document.body;
}

// The content edges of `bound`, narrowed by the padding of every box between it and `block`: a card's padding cell is
// not room the text could take.
function roomEdges(block, bound) {
  const edges = contentEdges(bound);
  for (let n = block.parentElement; n && n !== bound; n = n.parentElement) {
    const inner = contentEdges(n);
    edges.left = Math.max(edges.left, inner.left);
    edges.right = Math.min(edges.right, inner.right);
  }
  return edges;
}

function contentEdges(el) {
  const r = el.getBoundingClientRect(), s = getComputedStyle(el), px = k => parseFloat(s[k]) || 0;
  return { left: r.left + px("borderLeftWidth") + px("paddingLeft"), right: r.right - px("borderRightWidth") - px("paddingRight") };
}

// What else a person sees inside `bound`: the lines of other text, images and controls, and boxes drawn around other
// content (a table's cells and rows are its own grid, not content).
function obstacles(bound, block, own) {
  const out = [], walk = document.createTreeWalker(bound, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (!own.has(n) && n.textContent.trim() && !n.parentElement.closest("svg") && !hidden(n.parentElement)) out.push(...textRects(n));
  }
  for (const el of bound.querySelectorAll("*")) {
    if (el.contains(block) || block.contains(el) || /^table/.test(getComputedStyle(el).display)) continue;
    if (el.matches(WASTE_OBSTACLE) ? visible(el) : visible(el) && boxed(el)) out.push(el.getBoundingClientRect());
  }
  return out;
}

// The empty width beside one line: from the text's column out to the nearest thing beside that line, or the bound.
function freeBeside(band, column, edges, things) {
  let left = edges.left, right = edges.right;
  for (const r of things) {
    if (Math.min(r.bottom, band.bottom) - Math.max(r.top, band.top) <= 1) continue;
    if (r.left >= column.right - 1) right = Math.min(right, r.left);
    else if (r.right <= column.left + 1) left = Math.max(left, r.right);
  }
  return Math.max(0, column.left - left) + Math.max(0, right - column.right);
}

function roomRules(add) {
  if (pageWidth() >= INSET.phone) return;
  for (const [block, nodes] of textBlocks()) {
    try {   // one odd element never costs the page's other findings
      if (!visible(block)) continue;   // a 1px box clips its text for a screen reader (an sr-only heading)
      const bands = lineBands(block, nodes), wrapped = bands.filter(b => b.wrapped);
      const chars = nodes.map(n => n.textContent).join(" ").replace(/\s+/g, " ").trim().length / Math.max(1, bands.length);
      if (wrapped.length < WASTE.wraps || chars >= WASTE.chars) continue;
      const column = { left: Math.min(...bands.map(b => b.left)), right: Math.max(...bands.map(b => b.right)) };
      const width = column.right - column.left, bound = roomBound(block);
      const things = obstacles(bound, block, new Set(nodes)), edges = roomEdges(block, bound);
      const roomy = wrapped.map(band => freeBeside(band, column, edges, things)).filter(free => free >= WASTE.room * width);
      if (roomy.length < WASTE.wraps) continue;
      add("wasted-width", block, `its text wraps onto ${bands.length} lines of about ${Math.round(chars)} characters in ${Math.round(width)}px, `
        + `and beside ${roomy.length} of them ${Math.round(Math.min(...roomy))}px or more stays empty: room for ${WASTE.room} times its width again`);
    } catch (e) { continue; }
  }
}

if (typeof module !== "undefined") module.exports = roomRules;
