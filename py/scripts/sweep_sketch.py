#!/usr/bin/env python3
"""Measure how k and the feature width behave on real runs, instead of assuming a setting works.

A hashed sketch is only useful while it is not saturated. If nearly every bin is occupied, distinct
k-mers are sharing bins wholesale and the profile stops carrying composition. This script runs
`rindkmer` over a few real runs across a grid of k and bit widths and reports the load factor,
throughput and output size for each, so the choice in `docs/results.md` is a measurement.

    python scripts/sweep_sketch.py --limit 6
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def parse_output(text: str) -> dict[str, float]:
    """Pull the numbers out of `rindkmer one`'s report."""
    want = {
        "reads": r"reads\s+(\d+)",
        "bases": r"bases\s+(\d+)",
        "kmers": r"k-mers counted\s+(\d+)",
        "skipped": r"windows skipped\s+(\d+)",
        "occupied": r"bins occupied\s+(\d+) of (\d+)",
        "load": r"load factor\s+([\d.]+)%",
        "throughput": r"throughput\s+([\d.]+) Mbase/s",
    }
    out: dict[str, float] = {}
    for key, pattern in want.items():
        m = re.search(pattern, text)
        if not m:
            continue
        if key == "occupied":
            out["occupied_bins"] = float(m.group(1))
            out["bins"] = float(m.group(2))
        else:
            out[key] = float(m.group(1))
    return out


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--binary", default=str(repo_root() / "target" / "release" / "rindkmer"))
    p.add_argument("--manifest", default=str(repo_root() / "data" / "raw" / "manifest.tsv"))
    p.add_argument("--fastq-dir", default=str(repo_root() / "data" / "raw" / "fastq"))
    p.add_argument("--out", default=str(repo_root() / "docs" / "sketch_sweep.json"))
    p.add_argument("--limit", type=int, default=6, help="how many runs to sweep over")
    p.add_argument("--k", type=int, nargs="+", default=[13, 15, 21, 31])
    p.add_argument("--bits", type=int, nargs="+", default=[18, 20, 22])
    args = p.parse_args()

    manifest = Path(args.manifest).read_text().splitlines()
    header = manifest[0].split("\t")
    run_col, ftp_col = header.index("run_accession"), header.index("fastq_ftp")
    runs = []
    for line in manifest[1 : args.limit + 1]:
        fields = line.split("\t")
        files = [
            str(Path(args.fastq_dir) / url.rsplit("/", 1)[-1])
            for url in fields[ftp_col].split(";")
            if url
        ]
        runs.append((fields[run_col], files))

    print(f"sweeping {len(runs)} runs over k={args.k}, bits={args.bits}")
    results = []
    for k in args.k:
        for bits in args.bits:
            totals: dict[str, float] = {}
            started = time.perf_counter()
            for _accession, files in runs:
                cmd = [args.binary, "one", *files, "--k", str(k), "--bits", str(bits)]
                proc = subprocess.run(cmd, capture_output=True, text=True, check=True)  # noqa: S603
                parsed = parse_output(proc.stdout)
                for key, value in parsed.items():
                    totals[key] = totals.get(key, 0.0) + value
                totals.setdefault("runs", 0.0)
                totals["runs"] += 1
            elapsed = time.perf_counter() - started
            n = totals["runs"]
            row = {
                "k": k,
                "bits": bits,
                "bins": int(totals["bins"] / n),
                "mean_occupied_bins": int(totals["occupied_bins"] / n),
                "mean_load_factor": round(totals["load"] / n / 100, 4),
                "mean_kmers_per_run": int(totals["kmers"] / n),
                "mean_skipped_windows": int(totals["skipped"] / n),
                "mbase_per_s": round(totals["bases"] / 1e6 / elapsed, 2),
                "seconds_total": round(elapsed, 1),
                "runs": int(n),
            }
            results.append(row)
            print(
                f"  k={k:2d} bits={bits:2d}  load {row['mean_load_factor']:6.1%}  "
                f"{row['mean_occupied_bins']:>9,} of {row['bins']:>9,} bins  "
                f"{row['mbase_per_s']:6.2f} Mbase/s"
            )

    Path(args.out).write_text(json.dumps(results, indent=2) + "\n")
    print(f"\nwrote {args.out}")

    usable = [r for r in results if r["mean_load_factor"] < 0.5]
    if usable:
        print("\nsettings with load factor below 50% (sketch not saturated):")
        for r in usable:
            print(f"  k={r['k']}, bits={r['bits']}: load {r['mean_load_factor']:.1%}")
    else:
        print("\nevery setting tested is saturated above 50%; widen the sketch or raise min_count")
    return 0


if __name__ == "__main__":
    sys.exit(main())
