/** Attention diagnostics for the multiple-instance-learning head.
 *
 * This view explains a model that was NOT shipped. The MIL head scored below plain mean pooling
 * over the same read bags, so its attention weights are evidence about a failure, not an
 * explanation of the served prediction. Presenting them as "the reads that drove the prediction"
 * would be the most flattering reading and the wrong one.
 */
import { useMemo, useState } from "react";
import { sequentialStep } from "../format";
import { Callout, Card, Tile, TableView } from "../components/Chrome";
import { formatPercent } from "../format";
import type { Attention as AttentionData } from "../api/types";

export function Attention({ attention }: { attention: AttentionData }) {
  const [selected, setSelected] = useState(attention.samples[0]?.run_accession ?? "");

  const summary = useMemo(() => {
    if (attention.samples.length === 0) return null;
    const mean = (pick: (s: AttentionData["samples"][number]) => number) =>
      attention.samples.reduce((sum, s) => sum + pick(s), 0) / attention.samples.length;
    return {
      maxWeight: mean((s) => s.max_weight),
      top10: mean((s) => s.top10_share),
      effective: mean((s) => s.effective_reads),
      reads: attention.samples[0].n_reads,
    };
  }, [attention]);

  if (!attention.available || !summary) {
    return (
      <Callout>
        No attention weights were exported. They come from{" "}
        <span className="mono">py/scripts/train_mil.py</span>.
      </Callout>
    );
  }

  const sample = attention.samples.find((s) => s.run_accession === selected);

  return (
    <>
      <Callout>
        <strong>Diagnostic only.</strong> {attention.note}
      </Callout>

      <div className="tiles">
        <Tile
          label="Effective reads attended"
          value={summary.effective.toFixed(0)}
          note={`of ${summary.reads} in each bag`}
        />
        <Tile label="Mean weight on the top read" value={formatPercent(summary.maxWeight, 2)} />
        <Tile label="Mean share held by the top 10" value={formatPercent(summary.top10)} />
        <Tile label="Samples" value={String(attention.samples.length)} />
      </div>

      <Card
        title="How concentrated the attention is"
        description={
          <>
            The effective count is the perplexity of the weight distribution: it equals the bag size
            when attention is uniform and 1 when the head reads a single sequence. At{" "}
            {summary.effective.toFixed(0)} of {summary.reads} the head is using a small fraction of
            each bag, which is the behaviour that an entropy bonus was added to mitigate — and
            which still left it below mean pooling.
          </>
        }
      >
        <div className="filters">
          <label>
            sample
            <select value={selected} onChange={(e) => setSelected(e.target.value)}>
              {attention.samples.map((s) => (
                <option key={s.run_accession} value={s.run_accession}>
                  {s.run_accession} — {s.family}
                </option>
              ))}
            </select>
          </label>
        </div>

        {sample ? (
          <>
            <h3 style={{ marginBottom: 8 }}>
              Top 40 read weights in {sample.run_accession} ({sample.family})
            </h3>
            <svg
              width="100%"
              viewBox={`0 0 ${sample.top_weights.length * 13} 110`}
              role="img"
              aria-label="Attention weight per read, highest first"
            >
              {sample.top_weights.map((weight, index) => {
                const maximum = sample.top_weights[0] || 1;
                const height = Math.max(2, (weight / maximum) * 92);
                return (
                  <rect
                    key={index}
                    x={index * 13}
                    y={100 - height}
                    width={11}
                    height={height}
                    rx={4}
                    fill={sequentialStep(weight / maximum)}
                  >
                    <title>{`read ${index + 1}: ${(weight * 100).toFixed(3)}% of the bag's attention`}</title>
                  </rect>
                );
              })}
              <line x1={0} y1={100} x2={sample.top_weights.length * 13} y2={100} stroke="var(--axis)" />
            </svg>
            <p style={{ color: "var(--text-secondary)", fontSize: 13 }}>
              Reads ordered by weight, highest first. The top read holds{" "}
              {formatPercent(sample.max_weight, 2)} and the top ten hold{" "}
              {formatPercent(sample.top10_share)} of all attention over {sample.n_reads} reads;
              uniform attention would give each read {formatPercent(1 / sample.n_reads, 3)}.
            </p>
          </>
        ) : null}

        <TableView label="per-sample concentration">
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Family</th>
                <th className="num">Reads</th>
                <th className="num">Top read</th>
                <th className="num">Top 10</th>
                <th className="num">Effective reads</th>
              </tr>
            </thead>
            <tbody>
              {attention.samples.map((s) => (
                <tr key={s.run_accession}>
                  <td className="mono">{s.run_accession}</td>
                  <td>{s.family ?? "—"}</td>
                  <td className="num">{s.n_reads}</td>
                  <td className="num">{formatPercent(s.max_weight, 2)}</td>
                  <td className="num">{formatPercent(s.top10_share)}</td>
                  <td className="num">{s.effective_reads.toFixed(0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableView>
      </Card>
    </>
  );
}
