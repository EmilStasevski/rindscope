"""Tests for profile loading, normalisation and pruning."""

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from scipy import sparse

from rindscope.features import (
    describe,
    load_profiles,
    normalise,
    prune_rare_bins,
)

BITS = 4  # 16 bins, small enough to reason about by hand


@pytest.fixture
def profiles_file(tmp_path):
    """Two runs: ERR1 occupies bins 0,1,2 and ERR2 occupies bins 1,3 (bin 1 is shared)."""
    table = pa.table(
        {
            "run_accession": ["ERR1", "ERR1", "ERR1", "ERR2", "ERR2"],
            "bin": pa.array([0, 1, 2, 1, 3], type=pa.uint32()),
            "count": pa.array([10, 20, 70, 5, 5], type=pa.uint32()),
        }
    )
    table = table.replace_schema_metadata(
        {
            "rindkmer.k": "21",
            "rindkmer.bits": str(BITS),
            "rindkmer.min_count": "2",
        }
    )
    path = tmp_path / "profiles.parquet"
    pq.write_table(table, path)
    return path


def test_load_pivots_long_rows_into_a_matrix(profiles_file):
    profiles = load_profiles(profiles_file)
    assert profiles.runs == ["ERR1", "ERR2"]
    assert profiles.k == 21
    assert profiles.bits == BITS
    assert profiles.min_count == 2
    assert profiles.matrix.shape == (2, 16)
    dense = profiles.matrix.toarray()
    assert dense[0, 0] == 10
    assert dense[0, 2] == 70
    assert dense[1, 1] == 5
    assert dense[1, 0] == 0


def test_select_returns_rows_in_the_requested_order(profiles_file):
    profiles = load_profiles(profiles_file)
    picked = profiles.select(["ERR2", "ERR1"]).toarray()
    assert picked[0, 3] == 5
    assert picked[1, 2] == 70


def test_select_rejects_an_unknown_run(profiles_file):
    profiles = load_profiles(profiles_file)
    with pytest.raises(KeyError, match="no profile"):
        profiles.select(["ERR1", "ERR404"])


def test_relative_normalisation_makes_rows_sum_to_one(profiles_file):
    profiles = load_profiles(profiles_file)
    out = normalise(profiles.matrix, "relative")
    sums = np.asarray(out.sum(axis=1)).ravel()
    assert np.allclose(sums, 1.0)


def test_normalisation_removes_a_pure_depth_difference():
    """Two samples with the same composition at different depths must look identical."""
    shallow = sparse.csr_matrix(np.array([[1.0, 2.0, 7.0, 0.0]]))
    deep = sparse.csr_matrix(np.array([[100.0, 200.0, 700.0, 0.0]]))
    a = normalise(shallow, "log1p_relative").toarray()
    b = normalise(deep, "log1p_relative").toarray()
    assert np.allclose(a, b)


def test_log1p_relative_compresses_the_abundant_tail(profiles_file):
    profiles = load_profiles(profiles_file)
    relative = normalise(profiles.matrix, "relative").toarray()
    logged = normalise(profiles.matrix, "log1p_relative").toarray()
    # In relative terms bin 2 is 7x bin 1; after log1p the ratio must shrink.
    assert relative[0, 2] / relative[0, 1] == pytest.approx(3.5)
    assert logged[0, 2] / logged[0, 1] < 3.5


def test_clr_centres_each_row_on_its_own_mean(profiles_file):
    profiles = load_profiles(profiles_file)
    out = normalise(profiles.matrix, "clr")
    for i in range(out.shape[0]):
        start, end = out.indptr[i], out.indptr[i + 1]
        assert out.data[start:end].mean() == pytest.approx(0.0, abs=1e-12)


def test_none_normalisation_keeps_raw_counts(profiles_file):
    profiles = load_profiles(profiles_file)
    assert np.array_equal(normalise(profiles.matrix, "none").toarray(), profiles.matrix.toarray())


def test_unknown_normalisation_is_rejected(profiles_file):
    profiles = load_profiles(profiles_file)
    with pytest.raises(ValueError, match="unknown normalisation"):
        normalise(profiles.matrix, "zscore")  # type: ignore[arg-type]


def test_normalisation_tolerates_an_all_zero_row():
    """An empty profile must not divide by zero."""
    matrix = sparse.csr_matrix(np.array([[0.0, 0.0], [1.0, 1.0]]))
    out = normalise(matrix, "relative").toarray()
    assert np.isfinite(out).all()
    assert out[0].sum() == 0.0


def test_prune_drops_bins_seen_in_one_sample_only(profiles_file):
    profiles = load_profiles(profiles_file)
    pruned, kept = prune_rare_bins(profiles.matrix, min_samples=2)
    # Only bin 1 appears in both runs.
    assert kept.tolist() == [1]
    assert pruned.shape == (2, 1)
    assert pruned.toarray().ravel().tolist() == [20.0, 5.0]


def test_prune_with_one_sample_minimum_keeps_everything_occupied(profiles_file):
    profiles = load_profiles(profiles_file)
    _, kept = prune_rare_bins(profiles.matrix, min_samples=1)
    assert kept.tolist() == [0, 1, 2, 3]


def test_describe_reports_shape_and_sparsity(profiles_file):
    profiles = load_profiles(profiles_file)
    d = describe(profiles.matrix)
    assert d["samples"] == 2
    assert d["bins"] == 16
    assert d["stored_values"] == 5
    assert d["density"] == pytest.approx(5 / 32)
    assert d["counts_total_max"] == 100
