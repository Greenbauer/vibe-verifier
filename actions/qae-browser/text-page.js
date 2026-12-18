// The copy rules of the layout audit (ui-audit-page.js, whose header lists every rule): text-wall, long-sentence,
// raw-value and clipped-text, judged on each element that lays out text of its own. They were moved out of
// ui-audit-page.js to keep that file under the repository's file-size limit. ui-audit.js runs this file beside
// ui-audit-page.js and overlap-page.js as one script, so `visible`, `TOL`, `overlap` and text-overlap's measures of
// where text is drawn (`textPlace`, `clips`, `clipTo`, `escaping`) come from there.
const RAW = /\b(undefined|null|NaN)\b|\[object Object\]|\b[a-z]+_[a-z_]+\b|\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/;
// A choice in a list a person picks from (an open listbox's option, a menu's item): read once and picked, so a list
// that scrolls it sideways to show the rest of its name is no design.
const CHOICE = "[role=option], [role=menuitem], [role=menuitemcheckbox], [role=menuitemradio], [role=treeitem]";

// The part of the window the text of `block` can show in, cut by the boxes further out that clip it (text-overlap's
// measures, overlap-page.js), and the box that sets each side: {left, right, top, bottom, leftBy, rightBy}. Above and
// below, only a box that hides what runs past it cuts: a line a list scrolls out of view is a scroll away. The page
// itself is not one: a body that hides what runs past the window is page-scroll's (squeeze-page.js).
function sideClip(block) {
  const box = { left: -Infinity, top: -Infinity, right: Infinity, bottom: Infinity, leftBy: null, rightBy: null };
  let escape = "flow";
  for (let n = block; n && n !== document.body; n = n.parentElement) {
    const s = getComputedStyle(n), { left, right, top, bottom } = box;
    if (clips(escape, s)) clipTo(box, n, s);
    if (!/hidden|clip/.test(s.overflowY)) Object.assign(box, { top, bottom });
    if (box.left > left) box.leftBy = n;
    if (box.right < right) box.rightBy = n;
    escape = escaping(escape, s);
  }
  return box;
}

// Whether `clipper` cutting `el`'s text off sideways leaves it unreadable: it hides what runs past it, or it scrolls
// a list of choices sideways.
function cutsOff(clipper, el) {
  return Boolean(clipper) && (/hidden|clip/.test(getComputedStyle(clipper).overflowX) || Boolean(el.closest(CHOICE)));
}

// The rectangles of the lines of `el`'s own text, each line's as laid out, before any box cuts it.
function ownLines(el) {
  const range = document.createRange();
  return [...el.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim()).flatMap(n => {
    range.selectNodeContents(n);
    return [...range.getClientRects()];
  });
}

// The box that lays out `el`'s text, `el` itself unless it is inline: [box, its style].
function layingOut(el) {
  let block = el;
  while (block.parentElement && /^(inline|contents)$/.test(getComputedStyle(block).display)) block = block.parentElement;
  return [block, getComputedStyle(block)];
}

// The inside of `n`'s border on `side` ("left" or "right"), or with `content` the edge of its content box.
function innerEdge(n, side, content) {
  const s = getComputedStyle(n), r = n.getBoundingClientRect(), k = side === "right" ? "Right" : "Left";
  const inset = parseFloat(s["border" + k + "Width"]) + (content ? parseFloat(s["padding" + k]) : 0);
  return side === "right" ? r.right - inset : r.left + inset;
}

// Whether line `r` runs out, on `side`, of a box between `block` (the box laying it out) and `clipper`: out of `block`
// itself, or, the text on `oneLine`, out of a box further out that each box on the way grows with, ending where the
// text ends (a nowrap label in a flex item of an option, which grows to hold it). A box that ends short of its text's
// end holds it: cut off, it is cut off whole with its text (a carousel's next card, peeking in by design).
function spills(r, side, block, clipper, oneLine) {
  const sign = side === "right" ? 1 : -1, end = side === "right" ? r.right : r.left;
  for (let n = block; n && n !== clipper; n = n.parentElement) {
    if (getComputedStyle(n).display === "contents") continue;
    if (sign * (end - innerEdge(n, side, false)) > 1) return true;
    if (!oneLine || sign * (innerEdge(n, side, true) - end) > 1) return false;
  }
  return false;
}

// [px, the box that cuts it]: the most of `el`'s own text, run out of its box (spills), that a box further out cuts off
// sideways (cutsOff), or [0] for none. A box that clips its own text is clippedText's first check. A line a box hides
// above or below (an answer folded to no height) is not judged.
function cutBeyond(el, run) {
  const [block, s] = layingOut(el);
  if (s.overflowX !== "visible" || !textPlace(block, run)) return [0];
  if (!run.sides.has(block)) run.sides.set(block, sideClip(block));
  const box = run.sides.get(block), lines = ownLines(el);
  let worst = [0];
  for (const r of lines) {
    if (overlap(r.top, r.bottom, box.top, box.bottom) <= (r.bottom - r.top) / 2 || overlap(r.left, r.right, box.left, box.right) <= TOL) continue;
    for (const [side, cut, by] of [["right", r.right - box.right, box.rightBy], ["left", box.left - r.left, box.leftBy]]) {
      if (cut > Math.max(worst[0], TOL) && cutsOff(by, el) && spills(r, side, block, by, lines.length === 1)) worst = [cut, by];
    }
  }
  return worst;
}

// clipped-text: text `el`'s own box cuts off with no ellipsis, or its text a box around it cuts off (cutBeyond).
function clippedText(add, el, run) {
  const s = getComputedStyle(el);
  if (el.scrollWidth > el.clientWidth + 1 && /hidden|clip/.test(s.overflowX) && s.textOverflow !== "ellipsis") add("clipped-text", el, `${el.scrollWidth - el.clientWidth}px of text cut off`);
  const [cut, by] = cutBeyond(el, run);
  if (cut > TOL) add("clipped-text", el, `${Math.round(cut)}px of its text, spilled out of its box, cut off by a box around it`, by);
}

function copyRules(add) {
  const blocks = [...document.querySelectorAll("p, li, dd, td, th, label, span, div, h1, h2, h3, h4, h5, h6, a, button, strong, b, em, small")]
    .filter(el => visible(el) && [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()));
  const run = { places: new Map(), rows: new Map(), sides: new Map() };   // where text is drawn, measured once per audit
  for (const el of blocks) {
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(" ");
    const text = (el.matches("p, li, dd") ? el.innerText : own).replace(/\s+/g, " ").trim();
    const words = text.split(" ").filter(Boolean).length;
    if (el.matches("p, li, dd, div") && !el.closest("td, th, [contenteditable], textarea") && words > 60) add("text-wall", el, `${words} words in one block`);
    const longest = Math.max(...text.split(/(?<=[.!?])\s+/).map(sentence => sentence.split(" ").filter(Boolean).length));
    if (longest > 32) add("long-sentence", el, `a ${longest}-word sentence`);
    const raw = own.match(RAW);
    if (raw && !el.closest("code, pre, kbd, samp")) add("raw-value", el, `shows "${raw[0]}"`);
    clippedText(add, el, run);
  }
}

if (typeof module !== "undefined") module.exports = copyRules;
