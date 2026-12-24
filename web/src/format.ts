/** Formatting helpers, kept out of the component files so fast refresh stays intact. */

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return "\u2014";
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return "\u2014";
  return value.toLocaleString("en-GB");
}

const SEQ = [
  "--seq-100",
  "--seq-200",
  "--seq-300",
  "--seq-400",
  "--seq-500",
  "--seq-600",
  "--seq-700",
];

/** Pick a sequential step for a 0..1 magnitude. One hue, light to dark. */
export function sequentialStep(fraction: number): string {
  if (fraction <= 0) return "var(--grid)";
  const index = Math.min(SEQ.length - 1, Math.max(0, Math.round(fraction * (SEQ.length - 1))));
  return `var(${SEQ[index]})`;
}
