/** rindscope dashboard.
 *
 * Four of the five views read static JSON exported from the same artefacts the models were trained
 * on, so the dashboard opens with no service and no Snowflake account. The prediction view is the
 * one that calls the live API, and it says so when the service is down.
 */
import { useEffect, useState } from "react";
import { staticData } from "./api/static";
import { ThemeToggle } from "./components/Chrome";
import { Attention } from "./views/Attention";
import { Cohort } from "./views/Cohort";
import { Embedding } from "./views/Embedding";
import { Models } from "./views/Models";
import { Predict } from "./views/Predict";
import type {
  Attention as AttentionData,
  Cohort as CohortData,
  Confusion,
  Embedding as EmbeddingData,
  ModelTable,
} from "./api/types";
import "./styles.css";

const TABS = [
  ["predict", "Predict"],
  ["cohort", "Cohort"],
  ["models", "Models"],
  ["map", "Sample map"],
  ["attention", "Attention"],
] as const;

type Tab = (typeof TABS)[number][0];

interface Loaded {
  cohort: CohortData;
  confusion: Confusion;
  models: ModelTable;
  embedding: EmbeddingData;
  attention: AttentionData;
}

export default function App() {
  const [tab, setTab] = useState<Tab>("predict");
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([
      staticData.cohort(),
      staticData.confusion(),
      staticData.models(),
      staticData.embedding(),
      staticData.attention(),
    ])
      .then(([cohort, confusion, models, embedding, attention]) =>
        setData({ cohort, confusion, models, embedding, attention }),
      )
      .catch((cause: unknown) => setError(cause instanceof Error ? cause.message : String(cause)));
  }, []);

  return (
    <div className="app">
      <header className="masthead">
        <h1>rindscope</h1>
        <span className="sub">
          cheese family from microbiome k-mer profiles · 98 samples, 44 PDO cheeses
        </span>
        <span className="spacer" />
        <ThemeToggle />
      </header>

      <nav className="tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      {error ? (
        <p className="callout">
          <strong>Could not load the exported data.</strong> {error}
        </p>
      ) : !data ? (
        <p style={{ color: "var(--text-secondary)" }}>loading…</p>
      ) : tab === "predict" ? (
        <Predict cohort={data.cohort} />
      ) : tab === "cohort" ? (
        <Cohort cohort={data.cohort} confusion={data.confusion} />
      ) : tab === "models" ? (
        <Models table={data.models} />
      ) : tab === "map" ? (
        <Embedding embedding={data.embedding} />
      ) : (
        <Attention attention={data.attention} />
      )}

      <footer style={{ marginTop: 32, color: "var(--text-secondary)", fontSize: 12 }}>
        Data: ENA project PRJEB64600 (MetaPDOcheese), 16S amplicon, public. Measured results and
        limitations are in <span className="mono">docs/results.md</span>.
      </footer>
    </div>
  );
}
