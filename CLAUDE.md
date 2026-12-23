# Project: rindscope

Instructions for Claude (local, Claude Code). Read fully, then begin at "First session".

## One-liner
Predict Swiss-type cheese properties (variety, ripening stage, defect risk such as late blowing) from shotgun or amplicon microbiome reads. The pipeline combines a GPU-accelerated Rust k-mer stage, a fine-tuned genomic language model with a multiple-instance-learning head, a Go inference service on TensorRT/ONNX Runtime, Snowflake as the analytics and model-registry layer, and a TypeScript dashboard. All of it is run with real MLOps/DevOps practice.

Assumption: "Swiss cheese focus" means Swiss-type cheese microbiology (Emmental, Gruyère, Appenzeller; starters such as *Streptococcus thermophilus*, *Lactobacillus helveticus*, *Propionibacterium freudenreichii*; defect organism *Clostridium tyrobutyricum*). If the user says otherwise, adapt the domain and keep the architecture.

## Why this project (career goals the user cares about)
- Germany, NRW Werkstudent roles: Rust, Go, Snowflake, TypeScript, Docker, CI/CD, MLOps, GPU inference. A visible portfolio piece for all of them.
- Swiss career later: agri-food and life-science (food biotech, dairy, pharma, ETH/SIB/Agroscope-style research). A cheese microbiome project is a credible local-domain story.
- Must be honest, reproducible and demoable in 5 minutes.

## Hardware (verify, do not assume)
- 16 GB system RAM, NVIDIA GeForce RTX 5060 Ti with 16 GB VRAM (Blackwell, compute capability 12.0 / sm_120).
- Blackwell needs a recent driver and CUDA 12.8 or newer. Before writing GPU code: run `nvidia-smi`, check the driver and CUDA toolkit version, and install a PyTorch build that explicitly supports sm_120 (CUDA 12.8+ wheels). Verify with a one-line matmul smoke test. If an ecosystem piece (TensorRT, onnxruntime-gpu, cudarc, Triton, flash-attention) does not yet support sm_120, say so, use the nearest working alternative, and record it in `docs/results.md`. Do not guess versions: look them up.
- Budget: peak system RSS under 8 GB, peak VRAM under 14 GB. Stream data. Never load a full FASTQ or full index into memory.
- Use bf16 mixed precision, gradient checkpointing, gradient accumulation and LoRA/QLoRA so models fit in 16 GB. Evaluate FP8/FP4 inference only as an optional, measured experiment.

## Hard constraints
- Public data only. Do NOT invent accession numbers. Find real cheese or dairy metagenome/amplicon projects via ENA/NCBI SRA search, record only accessions you actually verified in `data/SOURCES.md`, and start with a small subset (a few GB at most). Ask before downloading more than 5 GB.
- If real labelled data is too thin, say so plainly and fall back to a clearly labelled synthetic-plus-real hybrid (mock communities simulated from public genomes). Never present synthetic results as real.
- Only use pretrained models whose license allows the use; record model name, version and license in `docs/MODELS.md`. Prefer models that fit in 16 GB VRAM with LoRA (small DNA language models in the roughly 100M to 500M parameter range). Look up what is currently best and available rather than relying on memory; candidates to check include Nucleotide Transformer family, DNABERT-S, HyenaDNA, Caduceus and smaller Evo-family checkpoints.
- No secrets in the repo. Snowflake credentials via env vars or a gitignored `.env`.

## Architecture
```
reads (FASTQ.gz, streamed)
  -> [Rust] rindkmer: canonical k-mer sketching + abundance profile
       CPU path (rayon, needletail) always; optional GPU path (cudarc or CubeCL) behind a feature flag, benchmarked against CPU
  -> features + read-chunk tokens (Parquet / Arrow)
  -> [Python, GPU] stage A: baseline (logistic regression / gradient boosting on k-mer profile)
                   stage B: pretrained genomic LM, LoRA fine-tune, read embeddings
                   stage C: attention-based multiple-instance-learning head (a sample = a bag of reads)
                   MLflow tracking; export ONNX; build TensorRT engine if sm_120 supported
  -> [Go] rindapi: REST + gRPC, onnxruntime (CUDA/TensorRT EP, CPU fallback), batching, job queue, Prometheus + OpenTelemetry
  -> [Snowflake] samples, profiles, predictions, model_runs; Snowflake ML Model Registry; Snowpark for batch scoring; Cortex for optional natural-language queries over results
  -> [TypeScript] dashboard (Vite + React + TS): prediction view, cohort explorer, model-run comparison, embedding map (UMAP/WebGL)
```
Languages: Rust = hot path and optional GPU kernels. Go = service and orchestration. Python = modeling only. TypeScript = UI and typed API client (OpenAPI-generated). SQL = Snowflake.

## What makes it cutting edge (keep these, but measure each)
1. Sample-level learning with a pretrained genomic language model plus MIL attention, not just k-mer counts. Attention weights highlight which reads or taxa drive a prediction (explainability).
2. Self-supervised or contrastive adaptation on unlabeled cheese reads (cheap on a 16 GB GPU with LoRA) before supervised fine-tuning.
3. Rust GPU k-mer path compared honestly against the CPU path (throughput, peak RAM, VRAM).
4. Inference via ONNX Runtime/TensorRT behind a Go service, with dynamic batching, optionally via NVIDIA Triton in Docker if it supports the GPU.
5. Snowflake-native MLOps: model registry, scheduled drift check, batch scoring with Snowpark.
6. Full supply chain hygiene: reproducible builds, SBOM, signed container images, pinned dependencies.

## Repo layout
```
rindscope/
  CLAUDE.md
  README.md
  data/             # gitignored except SOURCES.md and tiny fixtures
  crates/rindkmer/  # Rust: lib + CLI, criterion benches, optional `gpu` feature
  py/               # training, eval, export, pyproject.toml (uv)
  go/rindapi/       # Go service
  web/              # Vite + React + TypeScript
  sql/              # Snowflake DDL, views, tests
  infra/            # Dockerfiles (CUDA base for GPU), docker-compose, Terraform (Snowflake provider), GitHub Actions
  docs/             # ADRs, results, MODELS.md, limitations
```

## Milestones (in order, commit after each, keep each small)
1. **Scaffold and hardware check**: repo, `.gitignore`, README, toolchain checks (`rustc`, `go`, `node`, `uv`, `docker`, NVIDIA container toolkit), `nvidia-smi` and sm_120 PyTorch smoke test, pre-commit, GitHub Actions skeleton (CPU-only jobs in CI; GPU tests marked and run locally).
2. **Data**: verify 2 to 4 public cheese or dairy microbiome projects, write `data/SOURCES.md` (accession, size, license, labels), download a small subset.
3. **Rust `rindkmer` CPU**: streaming canonical k-mer counting (k=21 default, hashed into a fixed 2^20 to 2^22 feature space), multithreaded, Parquet output, tests, criterion benchmark, memory measurement (`/usr/bin/time -v`).
4. **Baseline**: classical model on k-mer profiles. Everything later must beat this or we say it did not.
5. **Genomic LM + MIL**: LoRA fine-tune, bf16, MLflow, split **by project and by sample source, never by random read** (leakage is the classic mistake). Report calibration and per-class metrics, not just accuracy.
6. **Rust GPU path (optional, time-boxed)**: `gpu` feature with cudarc or CubeCL, equal output to the CPU path (property tests), benchmark. Keep it only if it earns its complexity; otherwise document the negative result.
7. **Go `rindapi`**: `POST /predict`, `GET /healthz`, gRPC, ONNX Runtime with CUDA/TensorRT provider and CPU fallback, request batching, structured logs, Prometheus, OpenTelemetry traces, graceful shutdown, tests, CUDA-based Dockerfile and a distroless CPU variant.
8. **Snowflake**: DDL for `SAMPLES`, `PROFILES`, `PREDICTIONS`, `MODEL_RUNS`; model registry entry; Snowpark batch scoring; analytical views (accuracy per cheese type, drift over time). Free trial, XS warehouse, auto-suspend 60 s. Tell the user the expected cost footprint before creating anything.
9. **TypeScript dashboard**: OpenAPI-generated client, cohort explorer, prediction view with attention explanation, model-run comparison, embedding map.
10. **DevOps and MLOps polish**: docker-compose with GPU passthrough (`--gpus all`) for local run, CI builds all images, DVC for data versioning, MLflow model registry promotion step, scheduled drift job, Terraform for Snowflake objects, SBOM and image signing, release tags.
11. **Write-up**: README with architecture diagram, measured results with honest limitations, 5-minute demo script, and a short bilingual (DE/EN) summary plus CV bullets suitable for a Werkstudent application and later Swiss roles.

## Engineering rules
- Small commits, conventional commit messages. Never commit data, model weights or credentials.
- Every milestone ends green: `cargo test`, `go test ./...`, `pytest`, `npm test`, linters (`clippy`, `golangci-lint`, `ruff`, `eslint`).
- Measure before optimizing. Record numbers (throughput, peak RAM, peak VRAM, latency p50/p95, model vs baseline) in `docs/results.md`.
- Prefer boring, well-maintained libraries. Check current versions in the registries instead of guessing.
- When something is uncertain (dataset labels, licenses, GPU support, Snowflake pricing), verify it and state what you verified.
- Ask the user at most one question at a time, and only at real decision points (large downloads, paid services, destructive actions).

## First session (start here)
1. Run `nvidia-smi`, check driver, CUDA, and the installed toolchains; report what is missing. Install only with the user's consent.
2. Confirm PyTorch sees the RTX 5060 Ti and runs a bf16 matmul. If it does not, fix that before anything else.
3. Create the repo scaffold from the layout above and make the first commit.
4. Search ENA/SRA for candidate cheese or dairy metagenome projects; summarize 3 to 5 options (accession, reads, size, labels, license) in a short table and recommend one starter subset. Also list 2 to 3 candidate pretrained genomic models with license and VRAM needs.
5. Stop and show the user both tables and the plan for milestone 2 before downloading anything.

## Definition of done
`docker compose up` brings up the API (GPU if available, CPU otherwise), the dashboard and a local MLflow; a sample goes in, a prediction with an explanation comes out and lands in Snowflake; CI is green; `docs/results.md` contains measured numbers (k-mer throughput CPU vs GPU, peak RAM and VRAM, inference latency, model vs baseline) and a plain limitations section.
