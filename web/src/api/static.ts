/** Loaders for the statically exported analytics.
 *
 * These files are produced by `py/scripts/export_dashboard_data.py` from the same local artefacts
 * the models were trained on, so the dashboard's numbers agree with docs/results.md by
 * construction. `sql/002_views.sql` defines the equivalent Snowflake views for when an account is
 * available; see docs/snowflake.md for why the demo path does not require one.
 */
import type { Attention, Cohort, Confusion, Embedding, ModelTable } from "./types";

async function load<T>(name: string): Promise<T> {
  const response = await fetch(`${import.meta.env.BASE_URL}data/${name}`);
  if (!response.ok) {
    throw new Error(
      `cannot load data/${name} (${response.status}). Run py/scripts/export_dashboard_data.py.`,
    );
  }
  return (await response.json()) as T;
}

export const staticData = {
  cohort: () => load<Cohort>("cohort.json"),
  confusion: () => load<Confusion>("confusion.json"),
  models: () => load<ModelTable>("models.json"),
  embedding: () => load<Embedding>("embedding.json"),
  attention: () => load<Attention>("attention.json"),
};
