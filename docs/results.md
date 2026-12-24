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

## Milestone 3 (Rust k-mer sketching)

Hardware as in `docs/hardware.md`; 16 logical cores. Input is the 98-run subset (3.66 GB gzipped,
6 881 Mbase, 27.4 M reads of 2 x 251 bp).

| Metric | Value | Command |
| --- | --- | --- |
| Throughput, all 98 runs | **1 004.7 Mbase/s** | `rindkmer sketch` |
| Wall clock, all 98 runs | **6.87 s** | `/usr/bin/time -v` |
| Peak RSS | **446 MB** (budget 8 GB) | `/usr/bin/time -v` |
| CPU utilisation | 1 312% of 1 600% | `/usr/bin/time -v` |
| Output | 13 098 558 rows, 53 MB Parquet (zstd) | `ls -lh` |
| Mean per run | 279 737 reads, 70.2 Mbase, 38.6 M k-mers, 242 733 bins kept | `sketch_stats.tsv` |
| Default settings | k=21, 2^20 bins, min_count=2, min_quality=Q20 | |

### Finding 1: the merge strategy cost 30x the throughput

The first implementation used `par_iter().fold()` with a per-item identity sketch. A `2^20` sketch
is a 4 MB array, so that allocated and zeroed one per fold item and merged million-element arrays
thousands of times per file. Measured: **1 483% CPU to move 1.6 MB/s of compressed input, 50 M
minor page faults, 1.09 GB peak RSS**, and an extrapolated 38 minutes for the subset.

Two changes fixed it:

1. One sketch per worker thread, not per record (`par_chunks` over the batch).
2. One run per thread, each sketching serially, for the manifest path. Whole runs are independent,
   so this needs no cross-thread merge at all.

| | Before | After | Change |
| --- | --- | --- | --- |
| Throughput | ~10 Mbase/s | 1 004.7 Mbase/s | **~100x** |
| Wall clock, 98 runs | ~38 min (extrapolated) | 6.87 s | **~330x** |
| Peak RSS | 1 094 MB | 446 MB | 2.5x lower |
| Minor page faults | 50 476 860 | ~185 000 (8-run run) | 270x fewer |

The lesson is not "use rayon correctly" but that the unit of parallelism has to be larger than the
thing being merged.

### Finding 2: the sketch was saturated, and quality masking fixed it

Load factor, measured over 6 real runs (`docs/sketch_sweep.json`):

| k | 2^18 bins | 2^20 bins | 2^22 bins |
| ---: | ---: | ---: | ---: |
| 13 | 99.9% | 84.5% | 39.1% |
| 15 | 100.0% | 89.0% | 44.9% |
| 21 | 100.0% | **94.5%** | 55.0% |
| 31 | 100.0% | 97.5% | 64.2% |

Nearly every bin occupied means distinct k-mers were sharing bins wholesale and the profile had
stopped carrying composition. The cause is sequencing error: one wrong base invents up to k k-mers
that exist in no genome, and a 251 bp read with a 1% error rate carries a few of them.

The FASTQ already says which bases to distrust. Masking bases below Q20 to `N`, so the k-mer window
breaks there, on one real run at k=21, 2^20 bins:

| min_quality | Bases masked | k-mers counted | Bins occupied | Load factor |
| --- | ---: | ---: | ---: | ---: |
| Q0 (off) | 0 | 31 373 576 | 940 223 | 89.7% |
| **Q20** | 8.44% | 18 513 820 | **144 901** | **13.8%** |
| Q30 | 15.68% | 16 131 350 | 115 791 | 11.0% |

Masking 8.4% of bases removed **85% of the occupied bins** while removing 41% of counted k-mers.
That ratio is the evidence that most occupied bins were error artefacts rather than biology. Q20 is
the default; Q30 buys little more and discards twice as much real sequence.

Caveat worth keeping: quality masking also discards real rare variants, and a hashed sketch still
collides. The 13.8% load factor means collisions are now rare, not absent.

## Milestone 4 (classical baseline)

Protocol: **leave-one-PDO-out** over 44 PDO groups, out-of-fold predictions for all 98 samples.
Features: k=21 profiles, bins seen in >= 5 samples kept (703 203 of 1 048 576), relative abundance
then `log1p`. Ripening time is **excluded from the features**; it is a target.

| Model | Balanced acc | Macro F1 | Log loss | ECE | Mean confidence |
| --- | ---: | ---: | ---: | ---: | ---: |
| `dummy_most_frequent` (control) | 0.000 | 0.000 | - | - | - |
| `depth_only_logreg` (control) | 0.194 | 0.114 | - | - | - |
| **`kmer_logreg_svd96`** | **0.582** | **0.589** | 1.479 | 0.275 | 0.857 |
| `kmer_svd64_hgb` | 0.531 | 0.533 | 2.176 | 0.349 | 0.866 |

Chance is 1/7 = 0.143. The dummy scores **0.000**, not 0.143, because leave-one-PDO-out removes a
class's held-out cheese from training, so the most frequent remaining class is never the right
answer. Depth alone reaches 0.194, slightly above chance: a small real confound, reported rather
than hidden.

Per-class, for the best model:

| Family | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| **PPC (Swiss-type)** | **0.83** | **0.71** | **0.77** |
| PPS (blue) | 0.82 | 0.64 | 0.72 |
| PMCF | 0.89 | 0.57 | 0.70 |
| PLCF | 0.50 | 0.79 | 0.61 |
| PPNC | 0.47 | 0.57 | 0.52 |
| PLCL | 0.55 | 0.43 | 0.48 |
| PMCL | 0.31 | 0.36 | 0.33 |

The cooked-pressed class this project is about is the **best-recognised** one, which is the
expected result: a long-ripened cooked cheese has a distinctive propionibacteria-led community.
PMCL and PLCL are the worst, and those are exactly the families with 5 and 2 PDO groups.

Ripening time, as a regression on the same features and the same folds: **MAE 34.3 days** against
42.2 days for a predict-the-median baseline, Spearman 0.607 (n=96). Real but modest signal.

**Calibration is poor.** The best model is 85.7% confident on average while being 58% accurate:
ECE 0.275. Any deployment of this would need the probabilities recalibrated; an operator reading
"92% Comte" would be misled. This is the single largest gap between the numbers and something
usable.

## Milestone 5 (genomic language model + MIL): a negative result

Encoder: **DNABERT-S** (`zhihan1996/DNABERT-S`, Apache-2.0, pinned to commit `00e47f96cdea`),
117.1M parameters, frozen, mean-pooled token states, fp32, 554 reads/s, **1.08 GiB peak VRAM**.
Same samples, same PDO grouping, same leave-one-PDO-out protocol and metrics as milestone 4.

| Model | Bag size | Balanced acc | Macro F1 | Log loss | ECE |
| --- | ---: | ---: | ---: | ---: | ---: |
| `lm_logreg_mean` (control) | 512 | 0.357 | 0.317 | 1.73 | 0.121 |
| `lm_meanpool` | 512 | 0.378 | 0.363 | 1.86 | 0.187 |
| `lm_attention_mil` | 512 | 0.286 | 0.286 | 4.30 | 0.500 |
| `lm_logreg_mean` (control) | 2048 | 0.357 | 0.317 | 1.73 | 0.121 |
| **`lm_meanpool`** | 2048 | **0.418** | 0.382 | 1.86 | 0.187 |
| `lm_attention_mil` | 2048 | 0.347 | 0.331 | 1.99 | 0.227 |
| **`kmer_logreg_svd96`** (milestone 4) | all reads | **0.582** | **0.589** | 1.479 | 0.275 |

**The frozen genomic LM loses to k-mer counting, and attention pooling loses to a plain mean.**
That is the result; the architecture does not get credit for being more interesting.

Two things did improve, and both are informative:

- Quadrupling the bag from 512 to 2048 reads raised mean pooling from 0.378 to 0.418. The bag is
  still only **0.7% of a run's reads**, while the k-mer profile uses all 280 000 of them. Part of
  the gap is simply that MIL sees a sample of the community and the baseline sees the community.
- The attention collapsed: with 512 reads it put 0.55 of its weight on a single read and 88% on
  ten, an effective 24 reads of 512, and its ECE was 0.500. An attention-entropy bonus plus the
  larger bag spread it over an effective 378 of 2048 reads and cut ECE to 0.227. With 97 training
  bags, a learned pooling has enough freedom to memorise a few reads per class, and it does.

Not yet tested, and the honest caveat on this section: **LoRA fine-tuning**. Everything above uses
a frozen encoder. Fine-tuning may close the gap; until it is run, the claim is only that a frozen
DNABERT-S embedding plus a learned head does not beat k-mers here.

### Finding: research checkpoints and current runtimes

Neither candidate checkpoint loads on the project's main environment (torch 2.16, transformers 5):

- **DNABERT-S** raises `Tensor on device meta is not on the expected device cpu` because its hub
  code predates meta-device initialisation, and `low_cpu_mem_usage=False` does not help.
- **HyenaDNA** calls `torch.jit.script`, removed in torch 2.16.

Both need `trust_remote_code=True`, so this is hub code running locally; every revision is pinned
to a commit SHA in `docs/MODELS.md` rather than tracked from `main`.

The fix was a second pinned environment, `py/.venv-lm` (torch 2.14.1+cu130, transformers 4.57.6),
leaving the rest of the project on current versions. Inside it, DNABERT-S still fails on the GPU:
its bundled Triton flash-attention calls `tl.dot(trans_b=...)`, removed in Triton 3. Its own
`bert_layers.py` falls back to a PyTorch attention whenever the Triton function is absent, so the
loader clears that global and takes the supported path; and that path builds its ALiBi bias in
float32, which is why the encoder runs in fp32 rather than bf16. None of this changes the
mathematics, and all of it is a reminder that a 2023 checkpoint is not a 2026 dependency.
