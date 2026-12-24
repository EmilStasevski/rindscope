"""Load sparse k-mer profiles written by `rindkmer` and turn them into a feature matrix.

The profiles arrive long and sparse: one row per occupied bin, per run. A model wants a
`(samples, bins)` matrix, so this module pivots them into CSR and applies the normalisation that
compositional count data needs.

Normalisation matters more than it looks. Sequencing depth varies several-fold between these runs
(3.2 M to 4.5 M reads per family), so raw counts would let the model read depth instead of biology.
Every transform here is relative to the sample's own total.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import pyarrow.parquet as pq
from scipy import sparse

Normalisation = Literal["none", "relative", "log1p_relative", "clr"]


@dataclass(frozen=True)
class ProfileMatrix:
    """A feature matrix with the run order and the k-mer settings that produced it."""

    runs: list[str]
    matrix: sparse.csr_matrix
    k: int
    bits: int
    min_count: int

    @property
    def n_bins(self) -> int:
        return self.matrix.shape[1]

    def row_of(self, run_accession: str) -> int:
        return self.runs.index(run_accession)

    def select(self, run_accessions: list[str]) -> sparse.csr_matrix:
        """Rows for the given runs, in the given order. Raises if one is missing."""
        index = {run: i for i, run in enumerate(self.runs)}
        missing = [r for r in run_accessions if r not in index]
        if missing:
            raise KeyError(f"no profile for {len(missing)} run(s): {missing[:5]}")
        return self.matrix[[index[r] for r in run_accessions]]


def _metadata_int(meta: dict[bytes, bytes], key: str, default: int) -> int:
    raw = meta.get(key.encode())
    return int(raw.decode()) if raw is not None else default


def load_profiles(path: str | Path) -> ProfileMatrix:
    """Read `profiles.parquet` into CSR, using the k-mer settings stored in its metadata."""
    table = pq.read_table(path)
    meta = table.schema.metadata or {}
    bits = _metadata_int(meta, "rindkmer.bits", 20)
    k = _metadata_int(meta, "rindkmer.k", 21)
    min_count = _metadata_int(meta, "rindkmer.min_count", 1)

    run_col = table.column("run_accession").to_pylist()
    bins = np.asarray(table.column("bin").to_numpy(zero_copy_only=False), dtype=np.int64)
    counts = np.asarray(table.column("count").to_numpy(zero_copy_only=False), dtype=np.float64)

    runs: list[str] = []
    row_of: dict[str, int] = {}
    rows = np.empty(len(run_col), dtype=np.int64)
    for i, run in enumerate(run_col):
        idx = row_of.get(run)
        if idx is None:
            idx = len(runs)
            row_of[run] = idx
            runs.append(run)
        rows[i] = idx

    matrix = sparse.csr_matrix(
        (counts, (rows, bins)),
        shape=(len(runs), 1 << bits),
        dtype=np.float64,
    )
    matrix.sum_duplicates()
    return ProfileMatrix(runs=runs, matrix=matrix, k=k, bits=bits, min_count=min_count)


def normalise(
    matrix: sparse.csr_matrix, how: Normalisation = "log1p_relative"
) -> sparse.csr_matrix:
    """Scale each sample by its own total, so depth cannot stand in for biology.

    - `relative`: counts / total, i.e. relative abundance.
    - `log1p_relative`: `log1p` of relative abundance scaled by 1e6, which compresses the long tail
      that a few very abundant starter organisms would otherwise dominate.
    - `clr`: centred log-ratio over the occupied bins, the standard transform for compositional
      data. Computed on the sparse entries only, so it treats absent bins as absent rather than as
      a pseudo-count, and is therefore an approximation of the dense CLR.
    - `none`: raw counts; only useful for showing that normalisation is doing something.
    """
    if how == "none":
        return matrix.copy()

    totals = np.asarray(matrix.sum(axis=1)).ravel()
    totals[totals == 0] = 1.0
    scaled = sparse.diags(1.0 / totals) @ matrix

    if how == "relative":
        return sparse.csr_matrix(scaled)
    if how == "log1p_relative":
        out = sparse.csr_matrix(scaled)
        out.data = np.log1p(out.data * 1e6)
        return out
    if how == "clr":
        out = sparse.csr_matrix(scaled)
        out.data = np.log(out.data)
        # Centre each row on the mean of its own observed log-ratios.
        for i in range(out.shape[0]):
            start, end = out.indptr[i], out.indptr[i + 1]
            if end > start:
                out.data[start:end] -= out.data[start:end].mean()
        return out
    raise ValueError(f"unknown normalisation {how!r}")


def prune_rare_bins(
    matrix: sparse.csr_matrix, min_samples: int = 2
) -> tuple[sparse.csr_matrix, np.ndarray]:
    """Drop bins seen in fewer than `min_samples` samples.

    A bin present in exactly one sample cannot generalise: with 98 samples it is either a
    sequencing error or a feature the model can only memorise. Returns the pruned matrix and the
    indices of the bins that were kept, so a prediction can still be traced back to a k-mer bin.
    """
    present = np.asarray((matrix > 0).sum(axis=0)).ravel()
    keep = np.flatnonzero(present >= min_samples)
    return sparse.csr_matrix(matrix[:, keep]), keep


def describe(matrix: sparse.csr_matrix) -> dict[str, float]:
    """Shape and sparsity, for the results table."""
    totals = np.asarray(matrix.sum(axis=1)).ravel()
    per_row = np.diff(matrix.indptr)
    return {
        "samples": float(matrix.shape[0]),
        "bins": float(matrix.shape[1]),
        "stored_values": float(matrix.nnz),
        "density": float(matrix.nnz / (matrix.shape[0] * matrix.shape[1])),
        "occupied_bins_min": float(per_row.min()) if len(per_row) else 0.0,
        "occupied_bins_median": float(np.median(per_row)) if len(per_row) else 0.0,
        "occupied_bins_max": float(per_row.max()) if len(per_row) else 0.0,
        "counts_total_min": float(totals.min()) if len(totals) else 0.0,
        "counts_total_max": float(totals.max()) if len(totals) else 0.0,
    }


def save_json(path: str | Path, payload: dict) -> None:
    """Write a small JSON report, creating the directory if needed."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n")
