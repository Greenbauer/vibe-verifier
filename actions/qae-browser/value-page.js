// The clipped-value rule of the layout audit (ui-audit-page.js, whose header lists every rule): a select's option, or
// a read-only, disabled or number field's value, wider than the field shows. A field a person types into scrolls what
// they typed, so it is cramped-field's (field-page.js). ui-audit.js runs this file beside ui-audit-page.js as one
// script, so `visible` comes from there.
function clippedValueRules(add) {
  const measure = document.createElement("canvas").getContext("2d");
  const fields = document.querySelectorAll("input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=range]):not([type=color]):not([type=password]), select");
  for (const el of fields) {
    const typed = el.tagName === "INPUT" && !el.readOnly && !el.disabled && el.type !== "number";   // it scrolls
    const text = el.tagName === "SELECT" ? (el.selectedOptions[0] || {}).text : el.value;
    if (typed || !text || el === document.activeElement || !visible(el)) continue;
    const s = getComputedStyle(el);
    measure.font = s.font;
    const room = el.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - (el.tagName === "SELECT" && s.appearance !== "none" ? 20 : 0);
    const need = measure.measureText(text).width;
    if (need > room + 1) add("clipped-value", el, `"${text.slice(0, 30)}" needs ${Math.ceil(need)}px, the field shows ${Math.floor(room)}px`);
  }
}

if (typeof module !== "undefined") module.exports = clippedValueRules;
