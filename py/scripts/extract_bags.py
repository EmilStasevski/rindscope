#!/usr/bin/env python3
"""Extract a fixed-size bag of reads per sample, for multiple-instance learning.

A sample is a bag of reads and a label belongs to the bag, not to any single read. Reading whole
FASTQ files every epoch would dominate training time, so each run is sampled once, once and for
all, into a small Parquet file of sequences.

The sampling is a reservoir over the streamed file: every read in the run has the same chance of
being picked, without holding the run in memory and without favouring the start of the file, where
Illumina tiles are correlated.

Reads are quality-masked exactly as `rindkmer` masks them (bases below Q20 become N), so the
language model and the k-mer baseline see the same sequence. A read whose masked fraction is too
high is rejected, because a bag of N-riddled reads teaches nothing.

    python scripts/extract_bags.py --per-sample 512
"""

from __future__ import annotations

import argparse
import csv
import gzip
import random
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

PHRED_OFFSET = 33


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def mask_low_quality(seq: str, quality: str, min_quality: int) -> tuple[str, int]:
    """Replace bases below `min_quality` with N. Mirrors `rindkmer::qc::mask_low_quality`."""
    if min_quality <= 0:
        return seq, 0
    out = []
    masked = 0
    for base, q in zip(seq, quality, strict=False):
        if ord(q) - PHRED_OFFSET < min_quality:
            out.append("N")
            masked += 1
        else:
            out.append(base)
    if len(seq) > len(quality):
        out.extend(seq[len(quality) :])
    return "".join(out), masked


def stream_fastq(path: Path):
    """Yield `(sequence, quality)` from a gzipped FASTQ without loading it."""
    with gzip.open(path, "rt") as fh:
        while True:
            header = fh.readline()
            if not header:
                return
            seq = fh.readline().strip()
            fh.readline()  # the '+' line
            qual = fh.readline().strip()
            if not qual:
                return
            yield seq, qual


def reservoir_sample(
    path: Path,
    size: int,
    rng: random.Random,
    min_quality: int,
    max_masked_fraction: float,
    min_length: int,
) -> tuple[list[str], int, int]:
    """Uniform sample of `size` acceptable reads from one FASTQ. Returns (reads, seen, rejected)."""
    reservoir: list[str] = []
    seen = 0
    rejected = 0
    for seq, qual in stream_fastq(path):
        if len(seq) < min_length:
            rejected += 1
            continue
        masked_seq, masked = mask_low_quality(seq, qual, min_quality)
        if masked / max(len(masked_seq), 1) > max_masked_fraction:
            rejected += 1
            continue
        seen += 1
        if len(reservoir) < size:
            reservoir.append(masked_seq)
        else:
            j = rng.randrange(seen)
            if j < size:
                reservoir[j] = masked_seq
    return reservoir, seen, rejected


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--manifest", default=str(repo_root() / "data" / "raw" / "manifest.tsv"))
    p.add_argument("--fastq-dir", default=str(repo_root() / "data" / "raw" / "fastq"))
    p.add_argument("--out", default=str(repo_root() / "data" / "bags" / "bags.parquet"))
    p.add_argument("--per-sample", type=int, default=512, help="reads per bag")
    p.add_argument("--min-quality", type=int, default=20)
    p.add_argument("--max-masked-fraction", type=float, default=0.1)
    p.add_argument("--min-length", type=int, default=150)
    p.add_argument("--mate", choices=["R1", "R2", "both"], default="R1")
    p.add_argument("--seed", type=int, default=20261224)
    args = p.parse_args()

    with Path(args.manifest).open() as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    print(f"{len(rows)} runs, {args.per_sample} reads each from {args.mate}")

    runs: list[str] = []
    sequences: list[str] = []
    stats = []
    for i, row in enumerate(rows, 1):
        files = [u for u in row["fastq_ftp"].split(";") if u]
        names = [Path(u).name for u in files]
        if args.mate == "R1":
            names = [n for n in names if "_1." in n] or names[:1]
        elif args.mate == "R2":
            names = [n for n in names if "_2." in n] or names[-1:]
        paths = [Path(args.fastq_dir) / n for n in names]

        # One generator per run, seeded by the run itself: re-running one sample reproduces it.
        rng = random.Random(f"{args.seed}:{row['run_accession']}")
        picked: list[str] = []
        seen = rejected = 0
        for path in paths:
            reads, s, r = reservoir_sample(
                path,
                args.per_sample,
                rng,
                args.min_quality,
                args.max_masked_fraction,
                args.min_length,
            )
            picked.extend(reads)
            seen += s
            rejected += r
        if len(picked) > args.per_sample:
            picked = rng.sample(picked, args.per_sample)

        runs.extend([row["run_accession"]] * len(picked))
        sequences.extend(picked)
        stats.append((row["run_accession"], len(picked), seen, rejected))
        if i % 10 == 0 or i == len(rows):
            print(f"  {i}/{len(rows)} runs, {len(sequences)} reads collected")

    short = [s for s in stats if s[1] < args.per_sample]
    if short:
        print(f"  {len(short)} runs yielded fewer than {args.per_sample} reads")
        for accession, got, seen, rejected in short[:5]:
            print(f"    {accession}: {got} reads ({seen} acceptable, {rejected} rejected)")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    table = pa.table({"run_accession": runs, "sequence": sequences})
    table = table.replace_schema_metadata(
        {
            "rindscope.per_sample": str(args.per_sample),
            "rindscope.min_quality": str(args.min_quality),
            "rindscope.max_masked_fraction": str(args.max_masked_fraction),
            "rindscope.min_length": str(args.min_length),
            "rindscope.mate": args.mate,
            "rindscope.seed": str(args.seed),
        }
    )
    pq.write_table(table, out, compression="zstd")
    print(f"\nwrote {len(sequences)} reads for {len(set(runs))} runs to {out}")
    print(f"  {out.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
