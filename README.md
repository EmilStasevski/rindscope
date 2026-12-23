# rindscope

Predict Swiss-type cheese properties — variety, ripening stage, defect risk such as late blowing —
from shotgun or amplicon microbiome reads.

Status: **milestone 1, scaffold and hardware check.** No data, no model, no results yet.
Everything measured goes into [`docs/results.md`](docs/results.md); nothing is claimed before it
is measured.

## Pipeline

```
reads (FASTQ.gz, streamed)
  -> [Rust]   crates/rindkmer   canonical k-mer sketching -> Parquet (CPU; optional GPU feature)
  -> [Python] py/               baseline, genomic LM + LoRA, MIL attention head, ONNX export
  -> [Go]     go/rindapi        REST + gRPC inference service on ONNX Runtime (CUDA/TensorRT/CPU)
  -> [SQL]    sql/              Snowflake: samples, profiles, predictions, model runs, registry
  -> [TS]     web/              Vite + React dashboard: cohorts, predictions, embedding map
```

Rust owns the hot path, Go the service, Python the modeling only, TypeScript the UI.

## Layout

| Path | What |
| --- | --- |
| `crates/rindkmer/` | Rust library + CLI for streaming k-mer sketching |
| `py/` | training, evaluation, export (uv, Python 3.13) |
| `go/rindapi/` | inference service |
| `web/` | dashboard |
| `sql/` | Snowflake DDL and views |
| `infra/` | Dockerfiles, compose, Terraform, CI support |
| `docs/` | ADRs, measured results, model licenses, limitations |
| `data/` | gitignored except `SOURCES.md` and tiny fixtures |

## Develop

```bash
cargo test --all                                  # Rust
cd go/rindapi && go test ./...                    # Go
cd py && uv venv && uv pip install -e ".[dev]" && pytest -q -m "not gpu"
cd web && npm ci && npm test && npm run build     # TypeScript
pre-commit install
```

GPU checks are local-only; CI is CPU-only.

```bash
cd py && uv pip install torch && .venv/bin/python scripts/gpu_smoke.py
```

## Verified environment

See [`docs/hardware.md`](docs/hardware.md) for the checked driver, CUDA and toolchain versions.

## Data and licensing

Public data only. Accessions are recorded in [`data/SOURCES.md`](data/SOURCES.md) only after being
verified against ENA/SRA. Pretrained model names, versions and licenses go in `docs/MODELS.md`.
Any synthetic data is labelled as synthetic, always.
