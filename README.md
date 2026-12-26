# rindscope

*[Deutsche Fassung](README.de.md) · This file is the English version.*

Predicting a cheese's family from the k-mer composition of its microbiome, end to end: a Rust
sketcher, models in Python, a Go inference service on ONNX Runtime, a TypeScript dashboard, and the
Snowflake and CI/CD scaffolding around them.

**The headline result is a negative one.** A pretrained genomic language model, both frozen and
LoRA fine-tuned, lost to a logistic regression over hashed k-mer counts. That is written up rather
than buried, because with 98 samples it is the result the data supports.

```
reads (FASTQ.gz, streamed)
   │
   ├─ [Rust]   rindkmer: canonical k-mer sketching, quality-masked, hashed to 2^20 bins
   │           6 881 Mbase in 7.3 s · 446 MB peak RSS · sparse Parquet out
   │
   ├─ [Python] baseline: logistic regression over k-mer abundances        63.3% balanced acc
   │           genomic LM (DNABERT-S) + attention MIL, frozen and LoRA    41.8% / 33.3%
   │           ONNX export, verified against sklearn to 2.4e-07
   │
   ├─ [Go]     rindapi: POST /predict on ONNX Runtime, batched
   │           p50 4.9 ms · 1 659 req/s · Prometheus · drift signal · CORS
   │
   ├─ [SQL]    Snowflake schema, views and data tests (written, not applied)
   │
   └─ [TS]     dashboard: cohort explorer, model comparison, sample map, attention
```

## What it does, honestly

Given a cheese microbiome sample's k-mer profile, it predicts which of **seven PDO cheese families**
the sample came from — pressed-cooked (the Swiss type: Comté, Beaufort), pressed-uncooked,
blue-veined, soft bloomy-rind, soft washed-rind, lactic fresh and lactic ripened.

**Measured: 63.3% balanced accuracy, macro F1 63.8%**, against a 14.3% chance level, under
leave-one-PDO-out cross-validation over 44 distinct cheeses. No model ever scored a cheese it had
been trained on.

**It does not predict late blowing, ripening defects, or Emmental specifically.** No public dataset
with those labels exists; `data/SOURCES.md` records that search and what was found instead.

## Quickstart

```bash
make onnxruntime        # fetch the native runtime (not vendored: 34 MB binary)
make up                 # build and start the API and dashboard
make demo               # the five-minute demo, measured live
open http://localhost:8081
```

`make help` lists every target. `make test` runs all four test suites.

## Measured results

Everything here was measured on this machine (RTX 5060 Ti, 16 GB VRAM, 31 GB RAM) and is recorded
with its method in [`docs/results.md`](docs/results.md).

### Models

| Model | Features | Balanced acc | Macro F1 |
| --- | ---: | ---: | ---: |
| **k-mer logistic regression (served)** | 8 192 | **63.3%** | **63.8%** |
| k-mer logistic regression (research) | 703 203 | 58.2% | 58.9% |
| k-mer gradient boosting | 703 203 | 53.1% | 53.3% |
| DNABERT-S embeddings, mean pooling | 768 | 41.8% | 38.2% |
| DNABERT-S embeddings, attention MIL | 768 | 34.7% | 33.1% |
| DNABERT-S, LoRA fine-tuned, attention MIL¹ | — | 33.3% | 13.2% |
| sequencing depth only (control) | 1 | 19.4% | 11.4% |
| most-frequent class (control) | 0 | 0.0% | 0.0% |

¹ One grouped split, not 44 folds; its k-mer control on the same split scored 51.6%.

### Pipeline

| Measurement | Value |
| --- | ---: |
| k-mer sketching, 98 runs | 6 881 Mbase in **7.3 s** (944 Mbase/s) |
| Peak RSS during sketching | **446 MB** (budget was 8 GB) |
| Decompression share of that time | **73%** — why there is no GPU k-mer path |
| LM inference | 554 reads/s, **1.08 GiB** peak VRAM |
| LoRA fine-tuning | 0.79M of 117.9M trainable, **2.54 GiB** peak VRAM |
| Inference latency, 1 client | p50 **4.94 ms**, p95 6.14 ms |
| Inference throughput, 16 clients | **1 659 req/s** |
| ONNX vs sklearn agreement | 2.4e-07 max difference, 100% argmax |

## Four findings worth the write-up

**1. Fewer features scored better.** Keeping the 8 192 most informative bins of 703 203 raised
balanced accuracy from 58.2% to 63.3%. At n=98, dropping 99% of the features regularises. The
selection runs *inside* each CV fold, so the gain is not leakage.

**2. The bottleneck was never the arithmetic.** Gzip decompression is 5.32 s of the 7.30 s
pipeline. An infinitely fast GPU k-mer kernel could remove at most 27% of wall time, so the GPU path
in the plan was not built; [ADR 0001](docs/adr/0001-no-gpu-kmer-path.md) records the measurement
instead.

**3. The ONNX session, not the graph, was the latency.** Creating a session per batch cost p50
15.9 ms for a seven-class logistic regression. One reused session plus a corrected 1 ms batching
wait brought that to 4.94 ms.

**4. ENA truncates transfers silently.** 16 of 89 downloads arrived short, and a dropped transfer
looks like a clean EOF. Comparing bytes written against `Content-Length` and verifying md5 caught
it; without that check the models would have trained on truncated reads.

## Limitations

- **98 samples, 44 cheeses.** Every number carries that uncertainty. A 63.3% balanced accuracy over
  seven classes on 98 samples has a wide confidence interval, and the per-class figures rest on 14
  samples each.
- **Probabilities are not calibrated.** Mean confidence runs well above accuracy (ECE 0.275 for the
  research model). The service states this with every prediction rather than hiding it.
- **16S amplicon, not shotgun.** The reads are a marker gene, so "k-mer profile" here is closer to a
  community fingerprint than to a metagenome. The architecture takes shotgun reads unchanged; the
  public data does not exist yet.
- **Family, not variety.** PDO family is what the public metadata supports. Emmental, Gruyère and
  Appenzeller have no public metagenome at all.
- **Snowflake is written, not applied.** Terraform validates and the loader dry-runs; SQL semantics
  are unverified because that needs an account. Cost footprint is in
  [`docs/snowflake.md`](docs/snowflake.md).
- **No MLflow tracking.** The plan called for it; results are in versioned JSON and
  `docs/results.md` instead. MLflow runs in compose but nothing logs to it yet.
- **The dashboard's prediction view is in-sample.** The served model is fitted on all 98 samples, so
  its confidence there is optimistic by construction. The cohort view shows out-of-fold predictions,
  which are the honest ones.

## Layout

| Path | What |
| --- | --- |
| `crates/rindkmer/` | Rust k-mer sketcher: library, CLI, 44 tests, criterion benches |
| `py/` | training, evaluation, ONNX export, dashboard data export |
| `go/rindapi/` | inference service: HTTP, ONNX Runtime, batching, metrics |
| `web/` | Vite + React + TypeScript dashboard, client generated from OpenAPI |
| `api/openapi.yaml` | the API contract; CI fails if the generated client drifts |
| `sql/` | Snowflake DDL, views, data tests |
| `infra/` | Dockerfiles, compose, Terraform, Prometheus |
| `docs/` | measured results, ADRs, model licences, hardware verification |
| `data/SOURCES.md` | every accession used, verified, with licences |

## Data and licences

ENA project **PRJEB64600** (MetaPDOcheese), 16S rRNA amplicon, public. A 98-run stratified subset,
3.66 GB, all md5-verified against ENA's own checksums. Model licences are recorded in
[`docs/MODELS.md`](docs/MODELS.md); DNABERT-S is Apache-2.0. Raw reads and model weights are not in
this repository.

## Zusammenfassung (DE)

*Die vollständige deutsche Fassung dieses Dokuments steht in [README.de.md](README.de.md).*

**rindscope** sagt die Käsefamilie aus dem Mikrobiom-Profil einer Käseprobe voraus. Die Pipeline
umfasst einen Rust-K-mer-Sketcher (6 881 Mbase in 7,3 s, 446 MB RSS), klassische und
Deep-Learning-Modelle in Python, einen Go-Inferenzdienst auf ONNX Runtime (p50 4,94 ms, 1 659
Anfragen/s), ein TypeScript-Dashboard sowie Snowflake-, Docker- und CI/CD-Infrastruktur.

Gemessen: **63,3 % ausgewogene Genauigkeit** über sieben Familien (Zufallsniveau 14,3 %), validiert
mit Leave-one-PDO-out über 44 verschiedene Käsesorten. Das zentrale Ergebnis ist negativ und wird
als solches dokumentiert: ein vortrainiertes genomisches Sprachmodell (DNABERT-S) unterlag der
logistischen Regression auf K-mer-Häufigkeiten — eingefroren wie auch nach LoRA-Feinabstimmung. Bei
98 Proben reicht die Datenmenge für ein 117-Millionen-Parameter-Modell nicht aus.
