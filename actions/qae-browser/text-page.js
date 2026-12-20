// The copy rules of the layout audit (ui-audit-page.js, whose header lists every rule): text-wall, long-sentence,
// raw-value and clipped-text, judged on each element that lays out text of its own. They were moved out of
// ui-audit-page.js to keep that file under the repository's file-size limit. ui-audit.js runs this file beside
// ui-audit-page.js, overlap-page.js and room-page.js as one script, so `visible`, `TOL`, `overlap`, text-overlap's
// measures of where text is drawn (`textPlace`, `clips`, `clipTo`, `escaping`) and `contentEdges` come from there.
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

// The inside of `n`'s border on `side` ("left" or "right").
function innerEdge(n, side) {
  const r = n.getBoundingClientRect(), border = parseFloat(getComputedStyle(n)[side === "right" ? "borderRightWidth" : "borderLeftWidth"]);
  return side === "right" ? r.right - border : r.left + border;
}

// What may stand beside a label in a box that grows with it: a picture, an icon or a field.
const PICTURE = "img, svg, canvas, video, input, select";
const GROWS = 6;   // boxes a walk climbs that grow with a label, at most

// Whether `n`'s content box is filled side to side by its text and pictures, so it is as wide as they are (a flex item
// holding one nowrap label, a highlighted match inside it). Its block boxes do not count: a block fills its container
// whatever it holds, so a card's right-aligned or short text leaves it unfilled. Nothing drawn (text or a field not
// rendered, a hidden input) has no width or height, and does not count. `run.filled` keeps each box's answer.
function filled(n, run) {
  if (run.filled.has(n)) return run.filled.get(n);
  const range = document.createRange(), walker = document.createTreeWalker(n, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  let left = Infinity, right = -Infinity;
  for (let x = walker.nextNode(); x; x = walker.nextNode()) {
    if (x.nodeType === 3 && x.textContent.trim()) range.selectNodeContents(x);
    else if (x.nodeType === 1 && x.matches(PICTURE)) range.selectNode(x);
    else continue;
    const r = range.getBoundingClientRect();
    if (r.width || r.height) [left, right] = [Math.min(left, r.left), Math.max(right, r.right)];
  }
  const content = contentEdges(n);   // room-page.js
  const full = right - left >= content.right - content.left - 1;
  run.filled.set(n, full);
  return full;
}

// Whether `el`'s text cannot wrap (white-space nowrap or pre).
function unwrapped(el) {
  const s = getComputedStyle(el);
  return s.textWrapMode ? s.textWrapMode === "nowrap" : /^(nowrap|pre)$/.test(s.whiteSpace);
}

// Whether line `r` of `el` runs out, on `side`, of a box between `block` (the box laying it out) and `clipper`: out of
// `block` itself, or, when the text cannot wrap, out of a box further out that each box on the way grows with (filled:
// a nowrap label in a flex item of an option, which grows to hold it). A choice in a list whose boxes all grow with its
// label up to the list, alone on its line (an option as wide as its name, however it is inset), ran past the
// list's far edge with them, and counts too; one further along a row of choices (a strip of date chips that scrolls)
// is a choice peeking in by design. A box its
// text does not fill holds the text: cut off, it is cut off whole with it (a carousel's next card, peeking in by
// design); and so, outside a list, does a box that grows with it straight to the box that cuts it (a tab or a crumb in
// a strip that hides the rest, which a person scrolls to).
function spills(r, side, el, block, clipper, run) {
  const sign = side === "right" ? 1 : -1, end = side === "right" ? r.right : r.left, nowrap = unwrapped(el);
  let climbed = 0, n = block, top = block;
  for (; n && n !== clipper; n = n.parentElement) {
    if (getComputedStyle(n).display === "contents") continue;
    if (sign * (end - innerEdge(n, side)) > 1) return true;
    if (!nowrap || ++climbed > GROWS || !filled(n, run)) return false;
    top = n;
  }
  return n === clipper && Boolean(el.closest(CHOICE)) && aloneOnLine(top);
}

// Whether no other box beside `box` shares its line: no sibling drawn with more than half of the shorter one's height
// level with it (the chips of a strip, the cells of a grid row). A sibling a person cannot see (a screen-reader-only
// count) or one placed out of the line's flow while `box` is in it (a highlight bar or a check mark set over the
// option) shares no line with it. Boxes placed out of flow alike (the rows of a list that draws only what is in view)
// are still judged against each other.
function aloneOnLine(box) {
  const r = box.getBoundingClientRect(), placed = outOfFlow(box);
  return ![...box.parentElement.children].some(other => {
    if (other === box || !visible(other) || outOfFlow(other) !== placed) return false;
    const o = other.getBoundingClientRect();
    return overlap(o.top, o.bottom, r.top, r.bottom) > Math.min(o.height, r.height) / 2;
  });
}

function outOfFlow(n) {
  const position = getComputedStyle(n).position;
  return position === "absolute" || position === "fixed";
}

// [px, the box that cuts it]: the most of `el`'s own text, run out of its box (spills), that a box further out cuts off
// sideways (cutsOff), or [0] for none. A box that clips its own text is clippedText's first check. A line a box hides
// above or below (an answer folded to no height) is not judged.
function cutBeyond(el, run) {
  const [block, s] = layingOut(el);
  if (s.overflowX !== "visible" || !textPlace(block, run)) return [0];
  if (!run.sides.has(block)) run.sides.set(block, sideClip(block));
  const box = run.sides.get(block);
  let worst = [0];
  for (const r of ownLines(el)) {
    if (overlap(r.top, r.bottom, box.top, box.bottom) <= (r.bottom - r.top) / 2 || overlap(r.left, r.right, box.left, box.right) <= TOL) continue;
    for (const [side, cut, by] of [["right", r.right - box.right, box.rightBy], ["left", box.left - r.left, box.leftBy]]) {
      if (cut > Math.max(worst[0], TOL) && cutsOff(by, el) && spills(r, side, el, block, by, run)) worst = [cut, by];
    }
  }
  return worst;
}

// clipped-text: text `el`'s own box cuts off with no ellipsis, or its text a box around it cuts off (cutBeyond).
function clippedText(add, el, run) {
  const s = getComputedStyle(el);
  if (el.scrollWidth > el.clientWidth + 1 && /hidden|clip/.test(s.overflowX) && s.textOverflow !== "ellipsis") add("clipped-text", el, `${el.scrollWidth - el.clientWidth}px of text cut off`);
  let cut = 0, by;
  try {
    [cut, by] = cutBeyond(el, run);
  } catch {
    // one odd element never costs the page's other findings, as in the other rule files
  }
  if (cut > TOL) add("clipped-text", el, `${Math.round(cut)}px of its text, spilled out of its box, cut off by a box around it`, by);
}

function copyRules(add) {
  const blocks = [...document.querySelectorAll("p, li, dd, td, th, label, span, div, h1, h2, h3, h4, h5, h6, a, button, strong, b, em, small")]
    .filter(el => visible(el) && [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()));
  const run = { places: new Map(), rows: new Map(), sides: new Map(), filled: new Map() };   // where text is drawn, measured once per audit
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
