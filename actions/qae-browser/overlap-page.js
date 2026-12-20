// The text-overlap rule of the layout audit (ui-audit-page.js, whose header lists every rule): two runs of text a
// person sees printed one over the other. A subscribed app's phone bar (2026-12-07) gave each of six items a 54px
// column and an 11px label that could not wrap, so "Transactions" spilled out of its column over "Shipments" beside it;
// clipped-text judges only text a box cuts off, not text left showing over its neighbour, and touching only bordered or filled controls, so nothing measured
// it. ui-audit.js runs this file beside the other rule files as one script, so TOL, CLEAR, `overlap`, `rendered` and
// `iconText` come from there.
//
// Text is compared only with text of its own layer: the page, the nearest fixed or absolutely placed box around it, or
// the sticky boxes of one row (the header cells of one table, a sheet's sticky footer), each row a layer of its own,
// where two sticky boxes that lie over each other (a flat list's headings piled up as it scrolls) are not compared. A
// box laid over other text (a sticky header, an open menu, a toast) covers it by design, so text in two layers is never
// judged, and two absolutely placed labels that collide are not found either. Text is measured where it is drawn: cut
// to the boxes that clip it (an answer folded to no height), and left out when a person does not see it (hidden, faded
// out, transparent: a copy kept to hold a button's width, or a flip card's back face; in a closed <details>, which the
// browser lays out on request over the text after it and never draws: ui-audit-page.js's `rendered`) or when it is
// turned (a column header at 45 degrees, whose box is wider than its letters). A clip path is not measured, and text
// in an svg (a chart's axis labels) is not judged.
// Two lines set tighter than their font share about a third of their height at most, so runs must share more than half
// the shorter one's height, and more than TOL of width, to count.
const SHARE = 0.5;
const NO_TEXT = "svg, select, option, textarea, script, style, noscript, template";

// A transform that turns or skews the box, so its rectangle is not where its letters are: a matrix's terms that mix
// one axis into another (b and c of matrix(a, b, c, d, e, f); in matrix3d also the z terms). A flat 3D layer hint
// (translateZ(0) under a perspective) turns nothing.
function turned(s) {
  if (s.rotate && s.rotate !== "none") return true;
  if (s.transform === "none") return false;
  const v = s.transform.slice(s.transform.indexOf("(") + 1, -1).split(",").map(parseFloat);
  return (v.length === 16 ? [1, 2, 4, 6, 8, 9] : [1, 2]).some(i => Math.abs(v[i]) > 0.01);
}

// Whether `n`, set to hide its back, shows its back: a flip card's back face before the card turns. Its normal is
// turned by its own transform and by each ancestor's it shares a 3D space with (one that preserves 3D).
function backTurned(n, s) {
  if (s.backfaceVisibility !== "hidden") return false;
  let m = new DOMMatrix(s.transform === "none" ? undefined : s.transform);
  for (let up = n.parentElement; up && getComputedStyle(up).transformStyle === "preserve-3d"; up = up.parentElement) {
    const t = getComputedStyle(up).transform;
    if (t !== "none") m = new DOMMatrix(t).multiply(m);
  }
  return m.m33 <= 0;
}

// Whether `n` (style `s`) hides what it holds from a person (the old `clip` of a placed box, a back face turned away)
// or turns it, so its rectangles are not where its letters are.
function hides(n, s) {
  return (s.clip !== "auto" && /absolute|fixed/.test(s.position)) || turned(s) || backTurned(n, s);
}

// Cut `box` to the inside of `n`'s border on each axis its overflow clips.
function clipTo(box, n, s) {
  const r = n.getBoundingClientRect();
  if (s.overflowX !== "visible") {
    box.left = Math.max(box.left, r.left + parseFloat(s.borderLeftWidth));
    box.right = Math.min(box.right, r.right - parseFloat(s.borderRightWidth));
  }
  if (s.overflowY !== "visible") {
    box.top = Math.max(box.top, r.top + parseFloat(s.borderTopWidth));
    box.bottom = Math.min(box.bottom, r.bottom - parseFloat(s.borderBottomWidth));
  }
}

// Whether a box (style `s`) holds fixed boxes inside it, as it holds absolutely placed ones: a transform (a card's
// hover lift), one of its parts (Tailwind 4's translate and scale), perspective, a filter or backdrop filter, 3D,
// containment, content left unrendered off screen, or the promise of one of them.
const HOLDING = ["transform", "translate", "scale", "rotate", "perspective", "filter", "backdropFilter"];
function holdsFixed(s) {
  return HOLDING.some(k => s[k] && s[k] !== "none") || s.transformStyle === "preserve-3d" || s.contentVisibility === "auto"
    || /paint|layout|strict|content/.test(s.contain) || /transform|translate|scale|rotate|perspective|filter/.test(s.willChange);
}

// Whether a box (style `s`) clips text that reached it as `escape` says: "flow", text in the flow, which every box
// clips; "absolute", text in an absolutely placed box, which only the box it is placed in clips (positioned, or holding
// fixed boxes); "fixed", text in a fixed box, which only a box holding fixed boxes clips.
function clips(escape, s) {
  return escape === "flow" || holdsFixed(s) || (escape === "absolute" && s.position !== "static");
}

// How the text reaches the boxes further out once past this one: a box that does not clip it is skipped; one that does
// passes it on as its own placement says.
function escaping(escape, s) {
  if (!clips(escape, s)) return escape;
  if (s.position === "fixed") return "fixed";
  return s.position === "absolute" ? "absolute" : "flow";
}

// The layer `n` starts, if any: a fixed or absolutely placed box, or the sticky boxes of the row `n` sticks in, one
// layer per row in `rows` (never the row's own box, which may be the layer of the text the sticky boxes cover).
function layerOf(n, s, rows) {
  if (/fixed|absolute/.test(s.position)) return n;
  if (s.position !== "sticky") return undefined;
  if (!rows.has(n.parentElement)) rows.set(n.parentElement, { stuckIn: n.parentElement });
  return rows.get(n.parentElement);
}

// Whether the letters of `el` are drawn: not hidden, and in a colour, or cut from a background (gradient text).
function inked(el, paintsText) {
  const s = getComputedStyle(el), fill = s.webkitTextFillColor || s.color;
  return !/hidden|collapse/.test(s.visibility) && (paintsText || !CLEAR.test(fill));
}

// Where the text of `el` is drawn: { box, layer }, the part of the window its text can show in and the layer it is
// compared within, or null when a person does not see it. `run` holds what one audit has measured.
function textPlace(el, run) {
  if (run.places.has(el)) return run.places.get(el);
  const box = { left: -Infinity, top: -Infinity, right: Infinity, bottom: Infinity };
  let opacity = 1, escape = "flow", layer, paintsText = false, seen = rendered(el);
  for (let n = el; seen && n && n !== document.documentElement; n = n.parentElement) {
    const s = getComputedStyle(n);
    opacity *= parseFloat(s.opacity);
    seen = opacity >= 0.05 && !hides(n, s);
    paintsText = paintsText || s.backgroundClip === "text" || s.webkitBackgroundClip === "text";
    if (clips(escape, s)) clipTo(box, n, s);
    if (layer === undefined) layer = layerOf(n, s, run.rows);
    escape = escaping(escape, s);
  }
  const where = seen && inked(el, paintsText) ? { box, layer: layer || null } : null;
  run.places.set(el, where);
  return where;
}

// The rectangles of text node `n`'s letters, each line's cut to `box`, without its leading and trailing spaces.
function runRects(n, box) {
  const text = n.textContent, start = text.search(/\S/), end = text.length - text.match(/\s*$/)[0].length;
  const range = document.createRange();
  range.setStart(n, start);
  range.setEnd(n, end);
  return [...range.getClientRects()].map(r => ({
    left: Math.max(r.left, box.left), right: Math.min(r.right, box.right), top: Math.max(r.top, box.top), bottom: Math.min(r.bottom, box.bottom),
  })).filter(r => r.right - r.left >= 1 && r.bottom - r.top >= 1);
}

// Each line of letters a person sees, with its element and layer, from the top of the page down.
function textRuns() {
  const run = { places: new Map(), rows: new Map() }, runs = [];
  for (const el of document.querySelectorAll("body, body *")) {
    const texts = [...el.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim());
    if (!texts.length || el.closest(NO_TEXT) || iconText(el)) continue;
    const where = textPlace(el, run);
    if (where) for (const n of texts) for (const r of runRects(n, where.box)) runs.push({ ...r, el, layer: where.layer });
  }
  return runs.sort((a, b) => a.top - b.top);
}

// Whether runs `a` and `b` of one row's sticky layer are in two sticky boxes that lie over each other: the headings of
// a flat list, which pile up at the top as it scrolls, each covering the last by design. The header cells of one
// table sit side by side, and a sheet's header and footer apart, so their text is still compared.
function piledUp(a, b) {
  const row = a.layer && a.layer.stuckIn;
  if (!row) return false;
  const [ca, cb] = [a, b].map(run => [...row.children].find(c => c.contains(run.el)));
  if (ca === cb) return false;
  const ra = ca.getBoundingClientRect(), rb = cb.getBoundingClientRect();
  return overlap(ra.left, ra.right, rb.left, rb.right) > TOL && overlap(ra.top, ra.bottom, rb.top, rb.bottom) > TOL;
}

// How many px of width runs `a` and `b` print over each other: 0 unless they are of one layer and two elements (not
// two piled-up sticky boxes), and share more than TOL of width and SHARE of the shorter one's height.
function printedOver(a, b) {
  if (a.el === b.el || a.layer !== b.layer || piledUp(a, b)) return 0;
  const across = overlap(a.left, a.right, b.left, b.right);
  return across > TOL && overlap(a.top, a.bottom, b.top, b.bottom) > SHARE * Math.min(a.bottom - a.top, b.bottom - b.top) ? across : 0;
}

function overlapRules(add) {
  const runs = textRuns(), worst = new Map();   // first element -> second element -> widest overlap
  runs.forEach((a, i) => {
    for (let j = i + 1; j < runs.length && runs[j].top < a.bottom; j++) {
      const b = runs[j], across = printedOver(a, b);
      if (!across) continue;
      const [first, second] = a.el.compareDocumentPosition(b.el) & Node.DOCUMENT_POSITION_FOLLOWING ? [a.el, b.el] : [b.el, a.el];
      const pairs = worst.get(first) || new Map();
      worst.set(first, pairs.set(second, Math.max(pairs.get(second) || 0, across)));
    }
  });
  for (const [first, pairs] of worst) {
    for (const [second, across] of pairs) add("text-overlap", first, `its text and the text beside it print over each other for ${Math.round(across)}px`, second);
  }
}

if (typeof module !== "undefined") module.exports = overlapRules;
