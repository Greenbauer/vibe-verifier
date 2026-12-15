// The page-scroll and squeezed-column rules of the layout audit (ui-audit-page.js, whose header lists every rule): a page
// laid out wider than its window, and a column of text squeezed to a word or two a line by the column beside it. A
// subscribed app's transaction page (2026-12-15) set its cards in a grid of `1.8fr 1fr` tracks. Its tables are `width:
// max-content`, and a grid track never shrinks below its content (a grid item's `min-width: auto`), so with long line-item
// descriptions the left track took 1829px at a 1280px window and the Files card beside it a 2px track: "No linked" above
// "files", the words spilling out of the card, past the right edge. The app's shell scrolls its main region itself (a
// `main` with overflow auto beside the side nav), so the window never scrolled: that main area did, 1887px of content in
// a 1048px box. No rule measured it: wasted-width judges a phone, and only empty width beside the text; table-scroll a
// table that scrolls, where this one widened the page instead. Both rules come from one cause, so a page usually shows
// both: page-scroll names what sticks out, squeezed-column what it squeezed. ui-audit.js runs this file after
// room-page.js and inset-page.js as one script, so `textBlocks`, `lineBands`, `contentEdges`, WASTE, `pageWidth`,
// `visible`, `rendered` and TOL come from there.
//
// - page-scroll: the page scrolls sideways by more than TOL: the document, or the box that scrolls the page's main region
//   (the nearest box at or around a `main` or role=main that scrolls its overflow, as an app shell's does). A document
//   whose window hides its sideways overflow (`hidden` or `clip` on the root, or on the body when the root's overflow is
//   `visible`, as the body's then moves to the window) does not scroll, so it is not judged; one set
//   to scroll the other way (`html { overflow-y: scroll }`, which makes overflow-x `auto`) still scrolls sideways. The finding names the outermost elements that end past the scrolling box's right edge:
//   not one inside a box that clips or scrolls its own overflow (a table's scroll box), which cannot widen the page,
//   nor a fixed one, which scrolls with nothing.
// - squeezed-column: a block of text wrapped a word or two a line (WASTE's bars, as wasted-width), filling at least half
//   of a column of a grid or flex row, while a column beside it in that row is at least SQUEEZE.ratio times as wide. A
//   page's main area beside its side nav is the other way round, and a sidebar wide enough for a few words a line is a
//   layout's choice; a column that holds only one or two words a line beside one three times its width has lost the
//   width the row was meant to share. A badge or chip that wraps in a wide column is wrapped-label's, and does not fill
//   the column.
const SQUEEZE = { ratio: 3, fill: 0.5 };

const clipsX = el => !/^visible$/.test(getComputedStyle(el).overflowX);

// The outermost elements under `root` that end past `edge` (a right edge in the window's coordinates, as if unscrolled),
// skipping boxes that clip or scroll their own overflow, and fixed ones.
function pastEdge(root, edge, out) {
  for (const el of root.children) {
    const s = getComputedStyle(el);
    if (s.position === "fixed") continue;
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && r.right > edge + TOL) out.push(el);
    else if (!clipsX(el)) pastEdge(el, edge, out);
  }
  return out;
}

// The boxes that scroll the page: null for the document, when its root and body let it scroll sideways, and the nearest
// box at or around each main region that scrolls its overflow. A box between them that clips keeps the main region's
// overflow out of the scroller's width, so it needs no test of its own.
function pageScrollers() {
  // The window scrolls by the root's overflow, or the body's when the root's is `visible` both ways (the body's then moves
  // to the window); otherwise the body clips only its own box. `auto` is not hiding: html { overflow-y: scroll } makes x auto.
  const root = getComputedStyle(document.documentElement);
  const viewport = root.overflowX === "visible" && root.overflowY === "visible" ? document.body : document.documentElement;
  const out = /hidden|clip/.test(getComputedStyle(viewport).overflowX) ? [] : [null];
  for (const main of document.querySelectorAll("main, [role=main]")) {
    for (let n = main; n && n !== document.body; n = n.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(n).overflowX)) {
        if (!out.includes(n)) out.push(n);
        break;
      }
    }
  }
  return out;
}

function pageScrollRules(add) {
  for (const box of pageScrollers()) {
    const page = box || document.scrollingElement || document.documentElement, width = box ? box.clientWidth : pageWidth();
    const over = page.scrollWidth - width;
    if (!(over > TOL)) continue;
    // Where the box's content ends unscrolled, in the window's coordinates: an element's rectangle moves with the scroll.
    const left = box ? box.getBoundingClientRect().left + box.clientLeft : 0, scrolled = page.scrollLeft;
    const out = pastEdge(box || document.body, left + width - scrolled, []), first = out[0] || box || document.body;
    add("page-scroll", first, (box ? `the page's main area scrolls sideways: its content is ${page.scrollWidth}px wide in a ${width}px box, ${over}px past its edge`
      : `the page is ${page.scrollWidth}px wide in a ${width}px window, so it scrolls ${over}px sideways`)
      + (out.length ? `; this element ends ${Math.round(first.getBoundingClientRect().right + scrolled - left)}px from its left`
        + (out.length > 1 ? `, and ${out.length - 1} more past the edge beside it` : "") : ""), out[1]);
  }
}

const sideBySide = (a, b) => Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1 && (b.left >= a.right - 1 || b.right <= a.left + 1);

// The column of a grid or flex row that holds `block`, with a column beside it SQUEEZE.ratio times as wide, or null.
function squeezer(block) {
  for (let n = block; n.parentElement && n !== document.body; n = n.parentElement) {
    if (!/(^|-)(grid|flex)$/.test(getComputedStyle(n.parentElement).display)) continue;
    const r = n.getBoundingClientRect();
    const wider = [...n.parentElement.children].find(other => {
      if (other === n || !visible(other)) return false;
      const o = other.getBoundingClientRect();
      return sideBySide(r, o) && o.width >= SQUEEZE.ratio * r.width;
    });
    if (wider) return { column: n, wider };
  }
  return null;
}

// Text a person sees in its column: not hidden or transparent, and not in a label only a screen reader reads, which a positioned box
// shrinks to 1px (clipped, or parked off screen) however deep its words sit. A positioned card or dialog is judged. Not
// `visible`: a column squeezed to nothing leaves its text a box under visible's 2px floor; text the browser does not
// render (a closed <details>) is skipped by its block's `rendered` below.
function inColumn(host) {
  if (getComputedStyle(host).visibility === "hidden") return false;
  for (let n = host; n && n !== document.body; n = n.parentElement) {
    const s = getComputedStyle(n), r = n.getBoundingClientRect();
    if (parseFloat(s.opacity) <= 0.05) return false;   // not inherited, so each box is asked: a hover tooltip at opacity 0
    if (/absolute|fixed/.test(s.position) && (r.width <= 1 || r.height <= 1)) return false;
  }
  return true;
}

function squeezeRules(add) {
  for (const [block, nodes] of textBlocks(host => !inColumn(host))) {
    try {   // one odd element never costs the page's other findings
      if (!rendered(block)) continue;
      const bands = lineBands(block, nodes), wrapped = bands.filter(b => b.wrapped);
      const chars = nodes.map(n => n.textContent).join(" ").replace(/\s+/g, " ").trim().length / Math.max(1, bands.length);
      if (wrapped.length < WASTE.wraps || chars >= WASTE.chars) continue;
      const found = squeezer(block);
      if (!found) continue;
      const edges = contentEdges(found.column), text = Math.max(...bands.map(b => b.right)) - Math.min(...bands.map(b => b.left));
      if (text < SQUEEZE.fill * (edges.right - edges.left)) continue;
      const own = found.column.getBoundingClientRect().width, beside = found.wider.getBoundingClientRect().width;
      add("squeezed-column", found.column, `its text wraps onto ${bands.length} lines of about ${Math.round(chars)} characters in a `
        + `${Math.round(own)}px column, beside a ${Math.round(beside)}px one in the same ${getComputedStyle(found.column.parentElement).display} row`, found.wider);
    } catch (e) { continue; }
  }
}

function squeezedRules(add) {
  pageScrollRules(add);
  squeezeRules(add);
}

if (typeof module !== "undefined") module.exports = squeezedRules;
