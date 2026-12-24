/** Types the dashboard uses, re-exported from the generated OpenAPI schema where the API defines
 * them, and declared here where the shape comes from the static export instead.
 *
 * `schema.ts` is generated from `api/openapi.yaml` by `npm run generate:api`. Nothing in it is
 * hand-edited: a change to the API starts in the YAML.
 */
import type { components } from "./schema";

export type Profile = components["schemas"]["Profile"];
export type Prediction = components["schemas"]["Prediction"];
export type ModelInfo = components["schemas"]["ModelInfo"];
export type Health = components["schemas"]["Health"];
export type ApiError = components["schemas"]["Error"];

/** One sample, with the out-of-fold prediction the research model made for it. */
export interface CohortSample {
  run_accession: string;
  sample_accession: string;
  family: string;
  pdo_id: string;
  site: string | null;
  ripening_days: number | null;
  ph: number | null;
  milk_source: string | null;
  milk_treatment: string | null;
  season: string | null;
  region: string | null;
  total_kmers: number;
  occupied_bins: number;
  predicted_family: string;
  correct: boolean;
  confidence: number;
  probabilities: Record<string, number>;
}

export interface Cohort {
  classes: string[];
  samples: CohortSample[];
}

export interface Confusion {
  classes: string[];
  counts: Record<string, Record<string, number>>;
  protocol: string;
  model: string;
}

export interface ModelRow {
  name: string;
  stage: string;
  protocol: string;
  balanced_accuracy: number | null;
  macro_f1: number | null;
  log_loss: number | null;
  ece: number | null;
  features: number | null;
}

export interface ModelTable {
  models: ModelRow[];
  note: string;
  chance_level: number;
}

export interface EmbeddingPoint {
  run_accession: string;
  family: string;
  pdo_id: string;
  predicted_family: string;
  correct: boolean;
  ripening_days: number | null;
  kmer: [number, number];
  lm?: [number, number];
}

export interface Embedding {
  kmer_explained_variance: number[];
  lm_explained_variance: number[] | null;
  points: EmbeddingPoint[];
}

export interface AttentionSample {
  run_accession: string;
  family: string | null;
  n_reads: number;
  max_weight: number;
  top10_share: number;
  effective_reads: number;
  top_weights: number[];
}

export interface Attention {
  available: boolean;
  note?: string;
  samples: AttentionSample[];
}
