# CV material

Phrasing for applications, in both languages. Every number here is measured and traceable to
`docs/results.md`; nothing is rounded up.

## Bullets (EN)

- Built an end-to-end ML system predicting cheese family from microbiome k-mer profiles across
  **Rust, Python, Go, TypeScript, SQL and Terraform**, reaching **63.3% balanced accuracy over
  seven classes** (14.3% chance) under leave-one-PDO-out cross-validation on real public ENA data.
- Wrote a streaming k-mer sketcher in **Rust** processing **6.9 Gbase in 7.3 seconds at 446 MB peak
  RSS**; diagnosed and fixed a parallelisation fault that had cost **30x throughput**, verified with
  property-based tests and criterion benchmarks.
- Served the model from a **Go** service on **ONNX Runtime** with request batching: **p50 4.94 ms,
  1 659 req/s**. Profiling showed per-batch session construction, not inference, was 70% of latency.
- Fine-tuned a **genomic language model (DNABERT-S, 117M parameters)** with **LoRA** in 2.54 GiB of
  VRAM, and reported honestly that it **lost to a linear k-mer baseline** at this sample size,
  rather than selecting a flattering comparison.
- Measured that gzip decompression was **73% of pipeline wall time** and used that to **decline** a
  planned GPU kernel, recording the decision and its evidence as an architecture decision record.
- Shipped a **React/TypeScript** dashboard with a client generated from an **OpenAPI** spec, and a
  CI check that fails when the generated client drifts from the contract.
- **Docker** images for CPU and CUDA, **docker compose**, **GitHub Actions** across five languages,
  **SBOM** generation, **Terraform** for Snowflake with a validation rule making a runaway warehouse
  unexpressible.

## Stichpunkte (DE)

- Vollständiges ML-System zur Vorhersage der Käsefamilie aus Mikrobiom-K-mer-Profilen in **Rust,
  Python, Go, TypeScript, SQL und Terraform**; **63,3 % ausgewogene Genauigkeit** über sieben
  Klassen (Zufall 14,3 %), validiert mit Leave-one-PDO-out auf echten öffentlichen ENA-Daten.
- Streaming-K-mer-Sketcher in **Rust**: **6,9 Gbase in 7,3 Sekunden bei 446 MB Spitzenspeicher**;
  einen Parallelisierungsfehler diagnostiziert und behoben, der den **30-fachen Durchsatz** kostete,
  abgesichert durch Property-Tests und Criterion-Benchmarks.
- **Go**-Inferenzdienst auf **ONNX Runtime** mit Request-Batching: **p50 4,94 ms, 1 659
  Anfragen/s**. Die Messung zeigte, dass der Sessionaufbau, nicht die Inferenz, 70 % der Latenz
  ausmachte.
- **Genomisches Sprachmodell (DNABERT-S, 117 Mio. Parameter)** mit **LoRA** in 2,54 GiB VRAM
  feinabgestimmt — und ehrlich dokumentiert, dass es der linearen K-mer-Baseline **unterlag**.
- Nachgewiesen, dass die Dekomprimierung **73 % der Laufzeit** ausmacht, und daraufhin einen
  geplanten GPU-Kernel **begründet verworfen** (Architecture Decision Record).
- **React/TypeScript**-Dashboard mit aus **OpenAPI** generiertem Client; CI schlägt fehl, wenn der
  generierte Client vom Vertrag abweicht.
- **Docker** (CPU und CUDA), **docker compose**, **GitHub Actions** über fünf Sprachen, **SBOM**,
  **Terraform** für Snowflake.

## The honest line, if asked "what went wrong?"

"The deep learning lost. I fine-tuned a genomic language model expecting it to beat k-mer counting,
and it did not — frozen or with LoRA, it scored 33-42% against 63%. With 98 samples across 44
cheeses there is not enough data to train a 117-million-parameter encoder, and the write-up says so.
The most useful thing I built was the measurement discipline that let me find that out in an
afternoon instead of believing it for a month."

## Talking points

| If asked about | Point to |
| --- | --- |
| Debugging under uncertainty | The 30x k-mer merge fault, and the silent ENA truncation |
| Knowing when not to build | ADR 0001: the GPU path declined on an Amdahl's-law measurement |
| Statistical rigour | Grouping by PDO, not sample; selection inside the fold; calibration reported |
| Production thinking | Drift metric, model refusing to start without a model, accuracy in the API |
| Catching your own errors | The dashboard reproduction that disagreed with the docs at 0.531 vs 0.582 |
