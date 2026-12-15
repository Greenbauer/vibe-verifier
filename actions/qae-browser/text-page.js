// The copy rules of the layout audit (ui-audit-page.js, whose header lists every rule): text-wall, long-sentence,
// raw-value and clipped-text, judged on each element that lays out text of its own. Moved out of ui-audit-page.js
// unchanged to keep that file under the repository's file-size limit. ui-audit.js runs this file beside
// ui-audit-page.js as one script, so `visible` comes from there.
const RAW = /\b(undefined|null|NaN)\b|\[object Object\]|\b[a-z]+_[a-z_]+\b|\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/;

function copyRules(add) {
  const blocks = [...document.querySelectorAll("p, li, dd, td, th, label, span, div, h1, h2, h3, h4, h5, h6, a, button, strong, b, em, small")]
    .filter(el => visible(el) && [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()));
  for (const el of blocks) {
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(" ");
    const text = (el.matches("p, li, dd") ? el.innerText : own).replace(/\s+/g, " ").trim();
    const words = text.split(" ").filter(Boolean).length;
    if (el.matches("p, li, dd, div") && !el.closest("td, th, [contenteditable], textarea") && words > 60) add("text-wall", el, `${words} words in one block`);
    const longest = Math.max(...text.split(/(?<=[.!?])\s+/).map(sentence => sentence.split(" ").filter(Boolean).length));
    if (longest > 32) add("long-sentence", el, `a ${longest}-word sentence`);
    const raw = own.match(RAW);
    if (raw && !el.closest("code, pre, kbd, samp")) add("raw-value", el, `shows "${raw[0]}"`);
    const s = getComputedStyle(el);
    if (el.scrollWidth > el.clientWidth + 1 && /hidden|clip/.test(s.overflowX) && s.textOverflow !== "ellipsis") add("clipped-text", el, `${el.scrollWidth - el.clientWidth}px of text cut off`);
  }
}

if (typeof module !== "undefined") module.exports = copyRules;
