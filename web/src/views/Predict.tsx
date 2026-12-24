/** Live prediction against the running service.
 *
 * This is the only view that talks to rindapi. Everything else reads the static export, so the
 * dashboard still opens when the service is down -- and this view says so plainly instead of
 * showing an empty chart.
 */
import { useEffect, useState } from "react";
import { api, type Result } from "../api/client";
import { HorizontalBars } from "../components/Charts";
import { Callout, Card, Tile, TableView } from "../components/Chrome";
import { formatNumber, formatPercent } from "../format";
import type { Cohort, Health, ModelInfo, Prediction as PredictionT, Profile } from "../api/types";

function useService() {
  const [health, setHealth] = useState<Result<Health> | null>(null);
  const [model, setModel] = useState<Result<ModelInfo> | null>(null);
  useEffect(() => {
    void api.health().then(setHealth);
    void api.model().then(setModel);
  }, []);
  return { health, model };
}

export function Predict({ cohort }: { cohort: Cohort }) {
  const { health, model } = useService();
  const [selected, setSelected] = useState(cohort.samples[0]?.run_accession ?? "");
  const [prediction, setPrediction] = useState<Result<PredictionT> | null>(null);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState<number | null>(null);

  const sample = cohort.samples.find((s) => s.run_accession === selected);
  const reachable = health?.ok === true;

  async function send() {
    if (!sample || !model?.ok) return;
    setBusy(true);
    setPrediction(null);

    // The browser does not hold the k-mer profiles: they are 13 million rows. The profile is
    // fetched as JSON that `export_dashboard_data.py` would write per sample, and when that file
    // is absent the view says what to run rather than inventing a profile.
    const started = performance.now();
    try {
      const response = await fetch(
        `${import.meta.env.BASE_URL}data/profiles/${sample.run_accession}.json`,
      );
      if (!response.ok) {
        setPrediction({
          ok: false,
          status: response.status,
          error:
            `no exported profile for ${sample.run_accession}. ` +
            `Run: python py/scripts/export_dashboard_data.py --profiles`,
        });
        return;
      }
      const profile = (await response.json()) as Profile;
      setPrediction(await api.predict(profile));
      setElapsed(performance.now() - started);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {health === null ? null : health.ok ? (
        <Callout kind="info">
          Connected to <span className="mono">{api.base}</span> — model{" "}
          <strong>{health.value.model}</strong>, provider{" "}
          <span className="mono">{health.value.provider}</span>, version {health.value.version}.
        </Callout>
      ) : (
        <Callout>
          <strong>The service is not reachable.</strong> {health.error} Start it with{" "}
          <span className="mono">
            go run ./cmd/rindapi -model models/kmer_classifier.json
          </span>{" "}
          from <span className="mono">go/rindapi</span>. Every other view works without it.
        </Callout>
      )}

      {model?.ok ? (
        <>
          <div className="tiles">
            <Tile
              label="Balanced accuracy"
              value={formatPercent(model.value.leave_one_pdo_out?.balanced_accuracy)}
              note="leave-one-PDO-out, 7 families"
            />
            <Tile
              label="Macro F1"
              value={formatPercent(model.value.leave_one_pdo_out?.macro_f1)}
            />
            <Tile
              label="Features served"
              value={formatNumber(model.value.features)}
              note="of 703,203 candidates"
            />
            <Tile label="k-mer length" value={`k = ${model.value.kmer?.k ?? "?"}`} note={`2^${model.value.kmer?.bits ?? "?"} bins`} />
          </div>
          <Callout>
            <strong>Calibration.</strong> {model.value.calibration_warning}
          </Callout>
        </>
      ) : null}

      <Card
        title="Score a sample"
        description={
          <>
            Sends the sample's sparse k-mer profile to <span className="mono">POST /predict</span>{" "}
            and shows what came back. <strong>These 98 samples trained the served model</strong>,
            which is fitted on all of them, so the confidence here is in-sample and will look far
            better than the model really is. The honest number is the leave-one-PDO-out accuracy
            above; the Cohort tab shows out-of-fold predictions, where no model had seen the cheese
            it was scoring.
          </>
        }
      >
        <div className="filters">
          <label>
            sample
            <select value={selected} onChange={(e) => setSelected(e.target.value)}>
              {cohort.samples.map((s) => (
                <option key={s.run_accession} value={s.run_accession}>
                  {s.run_accession} — {s.family} — {s.pdo_id}
                </option>
              ))}
            </select>
          </label>
          <button className="action primary" onClick={() => void send()} disabled={busy || !reachable}>
            {busy ? "scoring…" : "predict"}
          </button>
        </div>

        {sample ? (
          <p style={{ color: "var(--text-secondary)", fontSize: 13 }}>
            True family <strong style={{ color: "var(--text-primary)" }}>{sample.family}</strong>,
            cheese <span className="mono">{sample.pdo_id}</span>
            {sample.ripening_days !== null ? `, ripened ${sample.ripening_days} days` : ""}.
          </p>
        ) : null}

        {prediction === null ? null : prediction.ok ? (
          <div style={{ marginTop: 16 }}>
            <div className="tiles">
              <Tile
                label="Predicted family"
                value={prediction.value.predicted_class ?? "—"}
                note={sample?.family === prediction.value.predicted_class ? "matches the truth" : `truth is ${sample?.family}`}
              />
              <Tile label="Confidence" value={formatPercent(prediction.value.confidence)} note="not calibrated" />
              <Tile
                label="Bins matched"
                value={`${formatNumber(prediction.value.matched_bins)} / ${formatNumber(prediction.value.model_bins)}`}
                note="overlap with the model's features"
              />
              {elapsed !== null ? (
                <Tile label="Round trip" value={`${elapsed.toFixed(0)} ms`} note="including the fetch" />
              ) : null}
            </div>

            <h3 style={{ marginBottom: 8 }}>Probability per family</h3>
            <HorizontalBars
              data={Object.entries(prediction.value.probabilities ?? {})
                .sort((a, b) => b[1] - a[1])
                .map(([family, probability]) => ({
                  label: family,
                  value: probability,
                  color:
                    family === prediction.value.predicted_class
                      ? "var(--series-1)"
                      : "var(--seq-200)",
                  tooltip: [
                    formatPercent(probability, 2),
                    family === sample?.family ? "this is the true family" : "",
                  ].filter(Boolean),
                }))}
              max={1}
              valueFormat={(v) => formatPercent(v, 1)}
              labelWidth={90}
            />
            <TableView label="raw response">
              <pre className="mono" style={{ margin: 0, padding: 12, overflow: "auto" }}>
                {JSON.stringify(prediction.value, null, 2)}
              </pre>
            </TableView>
          </div>
        ) : (
          <Callout>
            <strong>Request failed ({prediction.status}).</strong> {prediction.error}
          </Callout>
        )}
      </Card>
    </>
  );
}
