/** Cohort explorer: every sample, filterable, with the prediction the model made for it.
 *
 * The predictions shown are out-of-fold, from leave-one-PDO-out cross-validation. No sample's
 * prediction came from a model that had seen any sample of the same cheese, which is the only
 * version of this table that means anything.
 */
import { useMemo, useState } from "react";
import { Heatmap } from "../components/Charts";
import { Callout, Card, Tile, TableView } from "../components/Chrome";
import { formatNumber, formatPercent } from "../format";
import type { Cohort as CohortData, CohortSample, Confusion } from "../api/types";

type SortKey = keyof Pick<
  CohortSample,
  "run_accession" | "family" | "pdo_id" | "ripening_days" | "ph" | "confidence" | "occupied_bins"
>;

const FAMILY_NAMES: Record<string, string> = {
  PPC: "pressed, cooked (Swiss-type)",
  PPNC: "pressed, uncooked",
  PPS: "blue-veined",
  PMCF: "soft, bloomy rind",
  PMCL: "soft, washed rind",
  PLCF: "lactic, fresh",
  PLCL: "lactic, ripened",
};

export function Cohort({ cohort, confusion }: { cohort: CohortData; confusion: Confusion }) {
  const [family, setFamily] = useState("all");
  const [site, setSite] = useState("all");
  const [outcome, setOutcome] = useState("all");
  const [sortKey, setSortKey] = useState<SortKey>("run_accession");
  const [ascending, setAscending] = useState(true);

  const sites = useMemo(
    () => Array.from(new Set(cohort.samples.map((s) => s.site).filter(Boolean))) as string[],
    [cohort],
  );

  const filtered = useMemo(() => {
    const rows = cohort.samples.filter(
      (sample) =>
        (family === "all" || sample.family === family) &&
        (site === "all" || sample.site === site) &&
        (outcome === "all" ||
          (outcome === "correct" && sample.correct) ||
          (outcome === "wrong" && !sample.correct)),
    );
    return [...rows].sort((a, b) => {
      const left = a[sortKey];
      const right = b[sortKey];
      if (left === null) return 1;
      if (right === null) return -1;
      const comparison = typeof left === "number" && typeof right === "number"
        ? left - right
        : String(left).localeCompare(String(right));
      return ascending ? comparison : -comparison;
    });
  }, [cohort, family, site, outcome, sortKey, ascending]);

  const correct = filtered.filter((s) => s.correct).length;
  const pdos = new Set(filtered.map((s) => s.pdo_id)).size;
  const meanConfidence =
    filtered.length > 0 ? filtered.reduce((sum, s) => sum + s.confidence, 0) / filtered.length : 0;

  function sortBy(key: SortKey) {
    if (key === sortKey) setAscending(!ascending);
    else {
      setSortKey(key);
      setAscending(true);
    }
  }

  return (
    <>
      <Callout kind="info">
        Predictions here are <strong>out-of-fold</strong>: each sample was scored by a model trained
        without any sample of its PDO cheese. {confusion.protocol}.
      </Callout>

      <div className="tiles">
        <Tile label="Samples shown" value={formatNumber(filtered.length)} note={`of ${cohort.samples.length}`} />
        <Tile label="Distinct PDO cheeses" value={formatNumber(pdos)} />
        <Tile
          label="Correct"
          value={filtered.length ? formatPercent(correct / filtered.length, 0) : "—"}
          note={`${correct} of ${filtered.length}`}
        />
        <Tile
          label="Mean confidence"
          value={formatPercent(meanConfidence, 0)}
          note="higher than accuracy: overconfident"
        />
      </div>

      <Card
        title="Where the families get confused"
        description={
          <>
            Rows are the true family, columns the prediction. Cells are shaded by their share of the
            row, so the question each row answers is "where did this family go?". Hover for counts.
          </>
        }
      >
        <Heatmap classes={confusion.classes} counts={confusion.counts} />
        <div style={{ marginTop: 10 }}>
          <TableView label="confusion counts">
            <table>
              <thead>
                <tr>
                  <th>True \ predicted</th>
                  {confusion.classes.map((c) => (
                    <th className="num" key={c}>
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {confusion.classes.map((trueClass) => (
                  <tr key={trueClass}>
                    <td>
                      {trueClass}{" "}
                      <span style={{ color: "var(--text-secondary)" }}>
                        {FAMILY_NAMES[trueClass] ?? ""}
                      </span>
                    </td>
                    {confusion.classes.map((predicted) => (
                      <td className="num" key={predicted}>
                        {confusion.counts[trueClass]?.[predicted] ?? 0}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </TableView>
        </div>
      </Card>

      <Card title="Samples">
        <div className="filters">
          <label>
            family
            <select value={family} onChange={(e) => setFamily(e.target.value)}>
              <option value="all">all</option>
              {cohort.classes.map((c) => (
                <option key={c} value={c}>
                  {c} — {FAMILY_NAMES[c] ?? c}
                </option>
              ))}
            </select>
          </label>
          <label>
            site
            <select value={site} onChange={(e) => setSite(e.target.value)}>
              <option value="all">all</option>
              {sites.map((s) => (
                <option key={s} value={s}>
                  {s === "coeur" ? "coeur (core)" : s === "surf" ? "surf (rind)" : s}
                </option>
              ))}
            </select>
          </label>
          <label>
            outcome
            <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              <option value="all">all</option>
              <option value="correct">correct</option>
              <option value="wrong">wrong</option>
            </select>
          </label>
        </div>

        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th onClick={() => sortBy("run_accession")}>Run</th>
                <th onClick={() => sortBy("family")}>True</th>
                <th>Predicted</th>
                <th onClick={() => sortBy("confidence")} className="num">
                  Confidence
                </th>
                <th onClick={() => sortBy("pdo_id")}>PDO</th>
                <th>Site</th>
                <th onClick={() => sortBy("ripening_days")} className="num">
                  Ripening (d)
                </th>
                <th onClick={() => sortBy("ph")} className="num">
                  pH
                </th>
                <th>Milk</th>
                <th onClick={() => sortBy("occupied_bins")} className="num">
                  Bins
                </th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((sample) => (
                <tr key={sample.run_accession}>
                  <td className="mono">{sample.run_accession}</td>
                  <td>{sample.family}</td>
                  <td>
                    <span className={sample.correct ? "chip good" : "chip bad"}>
                      {sample.correct ? "✓" : "✗"} {sample.predicted_family}
                    </span>
                  </td>
                  <td className="num">{formatPercent(sample.confidence, 0)}</td>
                  <td className="mono">{sample.pdo_id}</td>
                  <td>{sample.site ?? "—"}</td>
                  <td className="num">{sample.ripening_days ?? "—"}</td>
                  <td className="num">{sample.ph?.toFixed(2) ?? "—"}</td>
                  <td>{sample.milk_source?.replace(/\s*\[.*/, "") ?? "—"}</td>
                  <td className="num">{formatNumber(sample.occupied_bins)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  );
}
