/** Chart primitives, in plain SVG.
 *
 * Rules applied throughout, from the project's data-viz guidance:
 *   * Bars are thin, with 4px rounded data-ends anchored to the baseline.
 *   * Magnitude uses one hue, light to dark. Identity uses the categorical slots in fixed order,
 *     never cycled, and never more than three at once in a scatter.
 *   * Grid and axes recede; values and labels wear text inks, never a series colour.
 *   * Every chart has a hover layer and a companion table view.
 */
import { useState } from "react";
import { sequentialStep } from "../format";
import { Tooltip, type TooltipState } from "./Chrome";

export interface BarDatum {
  label: string;
  value: number;
  /** Optional colour override, for the one bar that is the subject. */
  color?: string;
  note?: string;
  tooltip?: string[];
}

/** Horizontal bars for magnitude. One hue; the baseline is at x=0 and the ends are rounded. */
export function HorizontalBars({
  data,
  max,
  reference,
  referenceLabel,
  valueFormat = (v) => v.toFixed(3),
  labelWidth = 190,
  height = 22,
}: {
  data: BarDatum[];
  max?: number;
  reference?: number;
  referenceLabel?: string;
  valueFormat?: (value: number) => string;
  labelWidth?: number;
  height?: number;
}) {
  const [tip, setTip] = useState<TooltipState | null>(null);
  const top = max ?? Math.max(...data.map((d) => d.value), reference ?? 0) * 1.08;
  const width = 560;
  const plot = width - labelWidth - 56;
  const barHeight = Math.min(14, height - 8);

  return (
    <>
      <svg
        width="100%"
        viewBox={`0 0 ${width} ${data.length * height + 24}`}
        role="img"
        aria-label="Horizontal bar chart"
      >
        {reference !== undefined ? (
          <g>
            <line
              x1={labelWidth + (reference / top) * plot}
              x2={labelWidth + (reference / top) * plot}
              y1={0}
              y2={data.length * height}
              stroke="var(--axis)"
              strokeWidth={1}
              strokeDasharray="3 3"
            />
            <text
              x={labelWidth + (reference / top) * plot}
              y={data.length * height + 15}
              fontSize={11}
              fill="var(--text-secondary)"
              textAnchor="middle"
            >
              {referenceLabel ?? valueFormat(reference)}
            </text>
          </g>
        ) : null}
        {data.map((datum, i) => {
          const barWidth = Math.max(2, (datum.value / top) * plot);
          return (
            <g
              key={datum.label}
              transform={`translate(0 ${i * height})`}
              onMouseMove={(event) =>
                setTip({
                  x: event.clientX,
                  y: event.clientY,
                  title: datum.label,
                  rows: datum.tooltip ?? [valueFormat(datum.value), datum.note ?? ""].filter(Boolean),
                })
              }
              onMouseLeave={() => setTip(null)}
            >
              <rect x={0} y={0} width={width} height={height} fill="transparent" />
              <text
                x={labelWidth - 10}
                y={height / 2}
                dominantBaseline="middle"
                textAnchor="end"
                fontSize={12}
                fill="var(--text-primary)"
              >
                {datum.label}
              </text>
              <rect
                x={labelWidth}
                y={(height - barHeight) / 2}
                width={barWidth}
                height={barHeight}
                rx={4}
                fill={datum.color ?? "var(--series-1)"}
              />
              <text
                x={labelWidth + barWidth + 8}
                y={height / 2}
                dominantBaseline="middle"
                fontSize={12}
                fill="var(--text-secondary)"
                style={{ fontVariantNumeric: "tabular-nums" }}
              >
                {valueFormat(datum.value)}
              </text>
            </g>
          );
        })}
      </svg>
      <Tooltip state={tip} />
    </>
  );
}

/** A confusion matrix as a sequential heatmap: magnitude, so one hue. */
export function Heatmap({
  classes,
  counts,
  rowTotalLabel = "n",
}: {
  classes: string[];
  counts: Record<string, Record<string, number>>;
  rowTotalLabel?: string;
}) {
  const [tip, setTip] = useState<TooltipState | null>(null);
  const cell = 46;
  const left = 56;
  const topPad = 24;

  return (
    <>
      <svg
        width="100%"
        viewBox={`0 0 ${left + classes.length * cell + 52} ${topPad + classes.length * cell + 16}`}
        role="img"
        aria-label="Confusion matrix"
      >
        {classes.map((predicted, column) => (
          <text
            key={`h-${predicted}`}
            x={left + column * cell + cell / 2}
            y={topPad - 8}
            fontSize={11}
            fill="var(--text-secondary)"
            textAnchor="middle"
          >
            {predicted}
          </text>
        ))}
        {classes.map((trueClass, row) => {
          const rowCounts = counts[trueClass] ?? {};
          const rowTotal = Object.values(rowCounts).reduce((a, b) => a + b, 0);
          return (
            <g key={trueClass}>
              <text
                x={left - 8}
                y={topPad + row * cell + cell / 2}
                fontSize={11}
                fill="var(--text-secondary)"
                textAnchor="end"
                dominantBaseline="middle"
              >
                {trueClass}
              </text>
              {classes.map((predicted, column) => {
                const value = rowCounts[predicted] ?? 0;
                // Shade by within-row share: the question is "where did this family go?", which a
                // row-normalised cell answers and a globally normalised one hides behind class size.
                const share = rowTotal > 0 ? value / rowTotal : 0;
                return (
                  <g
                    key={predicted}
                    onMouseMove={(event) =>
                      setTip({
                        x: event.clientX,
                        y: event.clientY,
                        title: `${trueClass} predicted as ${predicted}`,
                        rows: [
                          `${value} of ${rowTotal} samples`,
                          `${(share * 100).toFixed(0)}% of true ${trueClass}`,
                          trueClass === predicted ? "correct" : "confusion",
                        ],
                      })
                    }
                    onMouseLeave={() => setTip(null)}
                  >
                    <rect
                      x={left + column * cell + 1}
                      y={topPad + row * cell + 1}
                      width={cell - 2}
                      height={cell - 2}
                      rx={4}
                      fill={sequentialStep(share)}
                      stroke={trueClass === predicted ? "var(--text-secondary)" : "none"}
                      strokeWidth={trueClass === predicted ? 1 : 0}
                    />
                    {value > 0 ? (
                      <text
                        x={left + column * cell + cell / 2}
                        y={topPad + row * cell + cell / 2}
                        fontSize={12}
                        textAnchor="middle"
                        dominantBaseline="middle"
                        style={{ fontVariantNumeric: "tabular-nums" }}
                        fill={share > 0.55 ? "#ffffff" : "var(--text-primary)"}
                      >
                        {value}
                      </text>
                    ) : null}
                  </g>
                );
              })}
              <text
                x={left + classes.length * cell + 10}
                y={topPad + row * cell + cell / 2}
                fontSize={11}
                fill="var(--text-secondary)"
                dominantBaseline="middle"
                style={{ fontVariantNumeric: "tabular-nums" }}
              >
                {rowTotal}
              </text>
            </g>
          );
        })}
        <text
          x={left + classes.length * cell + 10}
          y={topPad - 8}
          fontSize={11}
          fill="var(--text-secondary)"
        >
          {rowTotalLabel}
        </text>
      </svg>
      <Tooltip state={tip} />
    </>
  );
}

export interface ScatterPoint {
  x: number;
  y: number;
  id: string;
  highlighted: boolean;
  tooltip: string[];
  title: string;
}

/** One facet of a faceted scatter: the subject family in series slot 1, everything else neutral.
 *
 * Faceting rather than colouring: seven families cannot be told apart by hue in a scatter (the
 * all-pairs colour-vision floor caps a scatter at three), so each family gets its own small panel
 * and the colour channel carries one bit instead of seven.
 */
export function ScatterFacet({
  points,
  size = 170,
  label,
  count,
}: {
  points: ScatterPoint[];
  size?: number;
  label: string;
  count: number;
}) {
  const [tip, setTip] = useState<TooltipState | null>(null);
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const pad = 12;
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const scaleX = (v: number) => pad + ((v - minX) / (maxX - minX || 1)) * (size - 2 * pad);
  const scaleY = (v: number) => size - pad - ((v - minY) / (maxY - minY || 1)) * (size - 2 * pad);

  // Draw the neutral points first so the highlighted family is never hidden behind them.
  const ordered = [...points].sort((a, b) => Number(a.highlighted) - Number(b.highlighted));

  return (
    <div className="facet">
      <div className="facet-title">
        <span>{label}</span>
        <span className="n">{count}</span>
      </div>
      <svg width="100%" viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${label} samples`}>
        {ordered.map((point) => (
          <circle
            key={point.id}
            cx={scaleX(point.x)}
            cy={scaleY(point.y)}
            r={point.highlighted ? 5 : 3}
            fill={point.highlighted ? "var(--series-1)" : "var(--neutral-mark)"}
            stroke={point.highlighted ? "var(--surface-1)" : "none"}
            strokeWidth={point.highlighted ? 2 : 0}
            opacity={point.highlighted ? 1 : 0.5}
            onMouseMove={(event) =>
              setTip({ x: event.clientX, y: event.clientY, title: point.title, rows: point.tooltip })
            }
            onMouseLeave={() => setTip(null)}
          />
        ))}
      </svg>
      <Tooltip state={tip} />
    </div>
  );
}
