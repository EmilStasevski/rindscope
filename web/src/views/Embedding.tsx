/** Embedding map: samples projected to two dimensions, faceted by family.
 *
 * Faceted, not colour-coded. Seven families cannot be distinguished by hue in a scatter plot -- the
 * colour-vision separation floor caps a scatter at three simultaneous categorical hues -- so each
 * family gets its own panel and colour carries one bit (this family, or not) instead of seven.
 *
 * PCA, not UMAP. With 98 points UMAP's neighbourhood structure is mostly noise, and axes that mean
 * "this much of the variance" are more honest in a demo than distances that cannot be interpreted.
 * The explained variance is printed next to each projection so the reader can judge how much the
 * picture is showing.
 */
import { useMemo, useState } from "react";
import { ScatterFacet } from "../components/Charts";
import { Callout, Card, TableView } from "../components/Chrome";
import { formatPercent } from "../format";
import type { Embedding as EmbeddingData } from "../api/types";

export function Embedding({ embedding }: { embedding: EmbeddingData }) {
  const [space, setSpace] = useState<"kmer" | "lm">("kmer");
  const hasLm = embedding.points.some((point) => point.lm);

  const families = useMemo(
    () => Array.from(new Set(embedding.points.map((p) => p.family))).sort(),
    [embedding],
  );

  const variance = space === "kmer" ? embedding.kmer_explained_variance : embedding.lm_explained_variance;
  const usable = embedding.points.filter((point) => (space === "kmer" ? point.kmer : point.lm));

  return (
    <>
      <Callout kind="info">
        Each panel shows all {usable.length} samples; the highlighted points are the family named
        above it. Hover a point for its run and cheese.
      </Callout>

      <Card
        title="Sample map"
        description={
          <>
            {space === "kmer"
              ? "Principal components of log-transformed relative k-mer abundances, the features the served model uses."
              : "Principal components of mean DNABERT-S read embeddings per sample, the features the language model produced."}
            {variance ? (
              <>
                {" "}
                These two axes carry{" "}
                <strong>{formatPercent(variance[0] + variance[1])}</strong> of the total variance (
                {formatPercent(variance[0])} and {formatPercent(variance[1])}). The rest is not in
                this picture.
              </>
            ) : null}
          </>
        }
      >
        <div className="filters">
          <label>
            feature space
            <select
              value={space}
              onChange={(e) => setSpace(e.target.value as "kmer" | "lm")}
              disabled={!hasLm}
            >
              <option value="kmer">k-mer abundances (served model)</option>
              {hasLm ? <option value="lm">DNABERT-S embeddings</option> : null}
            </select>
          </label>
        </div>

        <div className="facets">
          {families.map((family) => {
            const points = usable.map((point) => {
              const coordinates = space === "kmer" ? point.kmer : point.lm!;
              return {
                id: point.run_accession,
                x: coordinates[0],
                y: coordinates[1],
                highlighted: point.family === family,
                title: point.run_accession,
                tooltip: [
                  `family ${point.family}`,
                  `predicted ${point.predicted_family}${point.correct ? " ✓" : " ✗"}`,
                  `cheese ${point.pdo_id}`,
                  point.ripening_days !== null ? `ripened ${point.ripening_days} d` : "",
                ].filter(Boolean),
              };
            });
            return (
              <ScatterFacet
                key={family}
                label={family}
                count={points.filter((p) => p.highlighted).length}
                points={points}
              />
            );
          })}
        </div>

        <div className="legend">
          <span className="item">
            <span className="swatch" style={{ background: "var(--series-1)" }} />
            the panel's family
          </span>
          <span className="item">
            <span className="swatch" style={{ background: "var(--neutral-mark)" }} />
            every other sample
          </span>
        </div>

        <div style={{ marginTop: 10 }}>
          <TableView label="coordinates">
            <table>
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Family</th>
                  <th>PDO</th>
                  <th className="num">Dim 1</th>
                  <th className="num">Dim 2</th>
                </tr>
              </thead>
              <tbody>
                {usable.map((point) => {
                  const coordinates = space === "kmer" ? point.kmer : point.lm!;
                  return (
                    <tr key={point.run_accession}>
                      <td className="mono">{point.run_accession}</td>
                      <td>{point.family}</td>
                      <td className="mono">{point.pdo_id}</td>
                      <td className="num">{coordinates[0].toFixed(2)}</td>
                      <td className="num">{coordinates[1].toFixed(2)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </TableView>
        </div>
      </Card>
    </>
  );
}
