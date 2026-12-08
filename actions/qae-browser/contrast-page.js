// The low-contrast rule's page half. contrast.js runs this file inside a page together with ui-audit-page.js (for
// `cssPath` and `shown`), once axe-core is on the page, and `contrastFindings()` returns one finding for each element
// whose text fails axe-core's color-contrast check, WCAG 2.1 AA: 4.5:1, or 3:1 for large text (24px, or 18.66px bold).
//
//     {rule: "low-contrast", at, text, detail: "1.29:1, #fdc975 text on #eff471; needs 4.5:1"}
//
// axe-core works out the colour actually painted behind the text: a see-through fill laid over what is under it, a
// faded ancestor, a box placed over another. Text it cannot judge (over an image or a gradient, under a text shadow,
// partly covered) it reports as incomplete, and that is not a finding. Disabled controls are exempt, as WCAG has them.
async function contrastFindings() {
  const results = await window.axe.run(document, {
    runOnly: { type: "rule", values: ["color-contrast"] },
    resultTypes: ["violations"],
    elementRef: true,
    iframes: false,   // this document only: never a message into the app's frames
  });
  return results.violations.flatMap(violation => violation.nodes).filter(node => node.element).map(node => {
    const data = (node.any[0] || {}).data || {};
    return {
      rule: "low-contrast",
      at: cssPath(node.element),
      text: shown(node.element),
      detail: `${data.contrastRatio}:1, ${data.fgColor} text on ${data.bgColor}; needs ${data.expectedContrastRatio}`,
    };
  });
}

if (typeof module !== "undefined") module.exports = contrastFindings;
