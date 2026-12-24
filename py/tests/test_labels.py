"""Tests for the label loader, including the leakage guard."""

import pytest

from rindscope.labels import FAMILIES, Sample, group_counts, grouped_split, load_labels

HEADER = (
    "run_accession\tsample_accession\tfamily\tpdo_id\tsite\tripening_days\tph\t"
    "milk_treatment\tseason\tregion\tcollection_date\tenvironmental_medium\tmilk_source\t"
    "lab_count_mrs\taerobic_count_bhi\tfungal_count_yegc"
)

ROWS = [
    "ERR1\tSAM1\tPPC\tAOP34\tcoeur\t278\t5.65\tNo\tSummer\tBourgogne-Franche-Comte\t"
    "2016-09-01\tcheese_core [FOODON_00003841]\tDairy cow [FOODON:03411201]\t57000000\t242000\t50",
    "ERR2\tSAM2\tPPC\tAOP34\tsurf\t278\t5.70\tNo\tSummer\tBourgogne-Franche-Comte\t"
    "2016-09-01\tcheese_rind [FOODON:00003842]\tDairy cow [FOODON:03411201]\t60000000\t250000\t90",
    "ERR3\tSAM3\tPLCF\tAOP14\tsurf\t\t5.85\tNo\tWinter\tCentre_Val-de-Loire\t"
    "2017-03-28\tcheese_rind [FOODON:00003842]\tGoat [FOODON:03411328)\t2540000000\t0\t179000000",
]


@pytest.fixture
def labels_file(tmp_path):
    path = tmp_path / "labels.tsv"
    path.write_text("\n".join([HEADER, *ROWS]) + "\n")
    return path


def test_load_parses_metadata(labels_file):
    samples = load_labels(labels_file)
    assert len(samples) == 3
    first = samples[0]
    assert first.is_swiss_type
    assert first.ripening_days == 278.0
    assert first.milk_source == "Dairy cow"
    assert not first.is_rind
    assert samples[1].is_rind


def test_missing_number_stays_none_not_zero(labels_file):
    """A missing ripening time must not silently become 0 days of ripening."""
    goat = load_labels(labels_file)[2]
    assert goat.ripening_days is None
    assert goat.ph == 5.85


def test_unknown_family_is_rejected(tmp_path):
    path = tmp_path / "bad.tsv"
    path.write_text("\n".join([HEADER, ROWS[0].replace("PPC", "XXX", 1)]) + "\n")
    with pytest.raises(ValueError, match="unknown cheese family"):
        load_labels(path)


def test_grouped_split_keeps_a_pdo_on_one_side(labels_file):
    samples = load_labels(labels_file)
    train, test = grouped_split(samples, ["AOP34"])
    assert {s.run_accession for s in test} == {"ERR1", "ERR2"}
    assert {s.run_accession for s in train} == {"ERR3"}
    assert not {s.group for s in train} & {s.group for s in test}


def test_grouped_split_rejects_an_unseen_group(labels_file):
    with pytest.raises(ValueError, match="no samples for group"):
        grouped_split(load_labels(labels_file), ["AOP999"])


def test_group_counts_reports_room_for_splitting(labels_file):
    assert group_counts(load_labels(labels_file)) == {"PPC": 1, "PLCF": 1}


def test_every_family_code_has_a_reading():
    assert set(FAMILIES) == {"PPC", "PPNC", "PPS", "PMCF", "PMCL", "PLCF", "PLCL"}
    assert all(FAMILIES.values())


def test_sample_is_immutable():
    s = Sample("ERR1", "SAM1", "PPC", "AOP1", "coeur", 100.0, 5.5, "No", "Summer", "x", "cow")
    with pytest.raises(AttributeError):
        s.family = "PPNC"  # type: ignore[misc]
