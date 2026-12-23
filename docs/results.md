# Measured results

Empty on purpose. Each milestone appends its own numbers here, with the command that produced
them, so they can be reproduced and so nothing unmeasured gets claimed.

Planned measurements:

| Metric | Milestone | Status |
| --- | --- | --- |
| k-mer throughput, CPU (reads/s, MB/s) | 3 | not measured |
| k-mer peak RSS (`/usr/bin/time -v`) | 3 | not measured |
| Baseline per-class metrics and calibration | 4 | not measured |
| Genomic LM + MIL vs baseline | 5 | not measured |
| k-mer throughput, GPU vs CPU, peak VRAM | 6 | not measured |
| Inference latency p50/p95, CPU vs CUDA EP | 7 | not measured |

## Milestone 1

| Metric | Value | Command |
| --- | --- | --- |
| bf16 4096x4096 matmul relative error | 2.66e-03 | `py/scripts/gpu_smoke.py` |
| Peak VRAM, smoke test | 0.34 GiB | `py/scripts/gpu_smoke.py` |
