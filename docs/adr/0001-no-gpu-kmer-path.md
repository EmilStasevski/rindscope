# ADR 0001: no GPU k-mer path

Status: **accepted** (2026-12-24). Supersedes the plan in `CLAUDE.md` milestone 6, which asked for
a time-boxed GPU sketching path kept "only if it earns its complexity".

## Context

Milestone 6 proposed a `gpu` feature on `rindkmer` using cudarc or CubeCL, benchmarked against the
CPU path. The motivation was that k-mer counting is arithmetic over billions of windows, which is
the shape of problem a GPU is for.

## Measurement

The CPU path, after the fixes in milestone 3, processes the 98-run subset (3.66 GB gzipped,
6 881 Mbase, 27.4 M reads) in **6.9-7.3 s at ~1 000 Mbase/s**, 446 MB peak RSS.

Decompressing the same files and discarding the bytes, 16-way parallel:

```
ls data/raw/fastq/*.fastq.gz | xargs -P 16 -I{} sh -c "zcat {} > /dev/null"
  5.32 s wall, 1475% CPU
```

Against the full pipeline:

```
rindkmer sketch --manifest ... --fastq-dir ...
  7.30 s wall, 1212% CPU
```

**Gzip decompression is 5.32 s of 7.30 s: 73% of wall clock.** Everything else -- FASTQ parsing,
quality masking, rolling both strands, hashing 38.6 M k-mers per run into 2^20 bins, merging
per-thread sketches, and writing 13.1 M rows of zstd Parquet -- accounts for roughly 2 s.

## Decision

Do not build the GPU path.

Amdahl's law sets the ceiling: even an **infinitely fast** k-mer kernel could remove at most 27% of
wall time, taking 7.3 s to 5.3 s. In exchange the project would carry a second implementation of
the sketching logic, a CUDA toolkit dependency (`nvcc` is not installed on the target machine), a
feature flag, property tests proving both paths agree, and a CI story for hardware CI does not
have.

The honest bottleneck is I/O and decompression, not arithmetic. The things that would actually pay:

1. A faster gzip (`libdeflate`, or `igzip` from ISA-L) -- addresses the real 73%.
2. Keeping decompressed data off the disk entirely, which the streaming design already does.
3. Nothing about the GPU.

## Consequences

- `rindkmer` keeps its `gpu` feature flag declared but unimplemented, so the intent stays visible
  in the code and nobody re-discovers this from scratch. The flag changes nothing today.
- The project's GPU story lives where the GPU is actually warranted: the genomic language model
  (milestone 5), which measured 1.08 GiB peak VRAM for inference and 2.54 GiB for LoRA training.
- This ADR is the deliverable for milestone 6. A negative result, measured and written down, is
  worth more than an unused CUDA kernel.

## What would change this decision

A workload where decompression is not dominant: uncompressed or pre-decompressed input, much
longer reads, a far larger k-mer space than 2^20, or sketching the same data many times, for
instance a parameter sweep over k where the bytes are already in memory. None of those is this
project.
