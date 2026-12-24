"""Load and validate the sample label table produced by `scripts/fetch_ena_subset.py`.

The point of this module is to make the leakage trap hard to fall into: `Sample.group` is the PDO
identity, and `grouped_split` refuses to put one PDO on both sides of a split. Splitting by read,
or even by sample, would leak a cheese's own microbiota into the test set.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

#: Cheese technology families seen in MetaPDOcheese (PRJEB64600) sample titles.
#: The readings are inferred from the metadata and from French cheese technology; the exact
#: expansion of each acronym is still to be confirmed against the project's publication.
FAMILIES: dict[str, str] = {
    "PPC": "pressed, cooked (Swiss-type: Comte, Beaufort)",
    "PPNC": "pressed, uncooked",
    "PPS": "blue-veined (persille)",
    "PMCF": "soft, bloomy rind",
    "PMCL": "soft, washed rind",
    "PLCF": "lactic-set, bloomy rind",
    "PLCL": "lactic-set, washed rind",
}

#: The Swiss-type class this project is about.
SWISS_TYPE_FAMILY = "PPC"


def _to_float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Sample:
    """One sequencing run with its cheese metadata. Missing numbers stay `None`, never 0."""

    run_accession: str
    sample_accession: str
    family: str
    pdo_id: str
    site: str
    ripening_days: float | None
    ph: float | None
    milk_treatment: str
    season: str
    region: str
    milk_source: str

    @property
    def group(self) -> str:
        """The grouping key for leakage-safe splits: the PDO cheese this sample came from."""
        return self.pdo_id

    @property
    def is_swiss_type(self) -> bool:
        return self.family == SWISS_TYPE_FAMILY

    @property
    def is_rind(self) -> bool:
        """True for a rind sample, False for a core sample, per the submitter's alias."""
        return self.site.startswith("surf")


def load_labels(path: str | Path) -> list[Sample]:
    """Read `labels.tsv`. Raises on an unknown family code rather than guessing."""
    with Path(path).open() as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    samples: list[Sample] = []
    for r in rows:
        family = r["family"]
        if family not in FAMILIES:
            raise ValueError(f"{r['run_accession']}: unknown cheese family {family!r}")
        samples.append(
            Sample(
                run_accession=r["run_accession"],
                sample_accession=r["sample_accession"],
                family=family,
                pdo_id=r["pdo_id"],
                site=r["site"],
                ripening_days=_to_float(r.get("ripening_days", "")),
                ph=_to_float(r.get("ph", "")),
                milk_treatment=r.get("milk_treatment", ""),
                season=r.get("season", ""),
                region=r.get("region", ""),
                milk_source=r.get("milk_source", "").split(" [")[0],
            )
        )
    return samples


def grouped_split(
    samples: Sequence[Sample],
    test_groups: Iterable[str],
) -> tuple[list[Sample], list[Sample]]:
    """Split by PDO identity. Every sample of a test PDO goes to test, none of it to train."""
    test_set = set(test_groups)
    unknown = test_set - {s.group for s in samples}
    if unknown:
        raise ValueError(f"no samples for group(s): {sorted(unknown)}")
    train = [s for s in samples if s.group not in test_set]
    test = [s for s in samples if s.group in test_set]
    return train, test


def group_counts(samples: Sequence[Sample]) -> dict[str, int]:
    """Distinct PDO ids per family — how much room a grouped split actually has."""
    out: dict[str, set[str]] = {}
    for s in samples:
        out.setdefault(s.family, set()).add(s.group)
    return {fam: len(groups) for fam, groups in sorted(out.items())}
