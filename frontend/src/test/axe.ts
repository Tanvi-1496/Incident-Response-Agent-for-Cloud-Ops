import axe from "axe-core";

/** Run axe-core against a container and return violations (colour contrast is checked separately; jsdom cannot compute it). */
export async function axeViolations(container: Element) {
  const result = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`);
}
