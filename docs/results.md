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

## Milestone 2 (data)

| Metric | Value | Command |
| --- | --- | --- |
| Runs downloaded | 98 of 2 296 cheese runs in PRJEB64600 | `fetch_ena_subset.py plan --per-family 14` |
| Files / size | 196 FASTQ.gz, 3.66 GB | `fetch_ena_subset.py download` |
| Reads | 27 414 208 (both mates), 2 x 251 bp | ENA `read_count` |
| md5 verified | 196 / 196 against ENA | `fetch_ena_subset.py verify --read-counts` |
| Read counts verified | 98 / 98 runs, R1 = read_count / 2 | same |
| gzip integrity | 196 / 196 | `gzip -t` |

### Finding: ENA truncates transfers silently

Downloading with `urllib` produced **16 truncated files out of 89** in the first pass. A dropped
transfer arrives as a clean EOF: `read()` returns empty, the loop ends, the file is short and
nothing raises. `curl` fetched the same URLs with matching md5s, so this was a client bug, not bad
data. The md5 check caught every bad file, but the retry logic only covered exceptions.

Fixed by comparing bytes written against `Content-Length` and treating both a short read and an
md5 mismatch as retryable. A second finding followed: ENA rate-limits a fast sequential client
with `403 Forbidden` and refused connections, so the backoff is now 6x longer for those two errors
and `--pause` spaces the requests. With `--pause 3 --base-wait 15` the remaining files came down
clean.

The lesson worth keeping for the Rust reader: **a short read is not an error on most APIs.** Any
streaming stage in this pipeline has to check the length it was promised.
