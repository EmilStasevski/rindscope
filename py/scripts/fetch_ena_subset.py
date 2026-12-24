#!/usr/bin/env python3
"""Fetch a stratified subset of an ENA amplicon study.

Default target: PRJEB64600 (MetaPDOcheese 1, 16S of French PDO cheeses and milks).

Three steps, each resumable and each writing what it did to disk:

1. `plan`     query ENA, stratify over cheese families and PDO ids, write a manifest.
2. `labels`   pull per-sample attributes (ripening time, pH, region, ...) from sample XML.
3. `download` fetch the FASTQ files in the manifest, verifying ENA's md5 for every file.

Nothing is invented: every column comes from the ENA portal API or the sample XML, and a file
that fails its md5 is deleted rather than kept.

    python scripts/fetch_ena_subset.py plan --per-family 14
    python scripts/fetch_ena_subset.py labels
    python scripts/fetch_ena_subset.py download
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

PORTAL = "https://www.ebi.ac.uk/ena/portal/api/filereport"
SAMPLE_XML = "https://www.ebi.ac.uk/ena/browser/api/xml/"
USER_AGENT = "rindscope/0.1 (ENA portal client)"

FIELDS = [
    "run_accession",
    "sample_accession",
    "sample_title",
    "sample_alias",
    "library_strategy",
    "instrument_platform",
    "read_count",
    "base_count",
    "fastq_ftp",
    "fastq_md5",
    "fastq_bytes",
]

CHUNK = 1 << 20


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def http_get(url: str, params: dict[str, str] | None = None) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 - fixed https hosts
        return resp.read()


@dataclass
class Run:
    row: dict[str, str]

    @property
    def accession(self) -> str:
        return self.row["run_accession"]

    @property
    def family(self) -> str:
        """Cheese technology family code, e.g. PPC, or MILK for a milk-only sample."""
        title = self.row.get("sample_title", "").strip()
        head = title.split(" ", 1)[0]
        return head if "Cheese" in title and head.isupper() and head.isalpha() else "MILK"

    @property
    def pdo_id(self) -> str:
        """PDO identity from the sample alias, e.g. AOP34. The leakage-safe grouping key."""
        alias = self.row.get("sample_alias", "")
        head = alias.split("_", 1)[0]
        return head if head.upper().startswith("AOP") else ""

    @property
    def site(self) -> str:
        """Where in the cheese the sample came from, as spelled in the alias (coeur, croute...)."""
        parts = self.row.get("sample_alias", "").split("_")
        return parts[-1] if len(parts) > 2 else ""

    @property
    def total_bytes(self) -> int:
        return sum(int(b) for b in self.row.get("fastq_bytes", "").split(";") if b)

    @property
    def files(self) -> list[tuple[str, str]]:
        """(url, md5) per FASTQ file."""
        urls = [u for u in self.row.get("fastq_ftp", "").split(";") if u]
        md5s = [m for m in self.row.get("fastq_md5", "").split(";") if m]
        return [
            (f"https://{u}" if not u.startswith("http") else u, m)
            for u, m in zip(urls, md5s, strict=True)
        ]


def fetch_runs(study: str) -> list[Run]:
    raw = http_get(
        PORTAL,
        {
            "accession": study,
            "result": "read_run",
            "fields": ",".join(FIELDS),
            "format": "tsv",
            "limit": "0",
        },
    ).decode()
    reader = csv.DictReader(raw.splitlines(), delimiter="\t")
    return [Run(r) for r in reader if r.get("run_accession")]


def stratify(runs: list[Run], per_family: int, seed: int) -> list[Run]:
    """Pick `per_family` runs per cheese family, spread over as many distinct PDO ids as possible.

    Round-robin over PDO ids so no single cheese dominates a class; within a PDO id prefer the
    smaller run, which keeps the download small without dropping any group.
    """
    rng = random.Random(seed)
    by_family: dict[str, dict[str, list[Run]]] = defaultdict(lambda: defaultdict(list))
    for run in runs:
        if run.family == "MILK" or not run.pdo_id or not run.files:
            continue
        by_family[run.family][run.pdo_id].append(run)

    picked: list[Run] = []
    for family in sorted(by_family):
        groups = by_family[family]
        for runs_of_pdo in groups.values():
            runs_of_pdo.sort(key=lambda r: r.total_bytes)
        order = sorted(groups)
        rng.shuffle(order)
        cursors = dict.fromkeys(order, 0)
        chosen: list[Run] = []
        while len(chosen) < per_family:
            progressed = False
            for pdo in order:
                if len(chosen) >= per_family:
                    break
                i = cursors[pdo]
                if i < len(groups[pdo]):
                    chosen.append(groups[pdo][i])
                    cursors[pdo] = i + 1
                    progressed = True
            if not progressed:
                break
        if len(chosen) < per_family:
            print(
                f"  note: {family} has only {len(chosen)} usable runs (asked for {per_family})",
                file=sys.stderr,
            )
        picked.extend(chosen)
    return picked


MANIFEST_COLUMNS = [
    "run_accession",
    "sample_accession",
    "family",
    "pdo_id",
    "site",
    "sample_title",
    "sample_alias",
    "read_count",
    "base_count",
    "total_bytes",
    "fastq_ftp",
    "fastq_md5",
]


def cmd_plan(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"querying ENA for {args.study} ...")
    runs = fetch_runs(args.study)
    print(f"  {len(runs)} runs in the study")

    cheese = [r for r in runs if r.family != "MILK"]
    pdos = {r.pdo_id for r in cheese if r.pdo_id}
    print(f"  {len(cheese)} cheese runs across {len(pdos)} PDO ids")

    picked = stratify(runs, args.per_family, args.seed)
    total = sum(r.total_bytes for r in picked)
    print(f"  selected {len(picked)} runs, {total / 1e9:.2f} GB")

    manifest = out_dir / "manifest.tsv"
    with manifest.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST_COLUMNS, delimiter="\t")
        w.writeheader()
        for r in picked:
            w.writerow(
                {
                    "run_accession": r.accession,
                    "sample_accession": r.row["sample_accession"],
                    "family": r.family,
                    "pdo_id": r.pdo_id,
                    "site": r.site,
                    "sample_title": r.row["sample_title"],
                    "sample_alias": r.row["sample_alias"],
                    "read_count": r.row["read_count"],
                    "base_count": r.row["base_count"],
                    "total_bytes": r.total_bytes,
                    "fastq_ftp": r.row["fastq_ftp"],
                    "fastq_md5": r.row["fastq_md5"],
                }
            )

    per_family: dict[str, list[Run]] = defaultdict(list)
    for r in picked:
        per_family[r.family].append(r)
    print(f"\nwrote {manifest}")
    print(f"{'family':8} {'runs':>5} {'PDO ids':>8} {'GB':>7}")
    for fam in sorted(per_family):
        rs = per_family[fam]
        print(
            f"{fam:8} {len(rs):5d} {len({r.pdo_id for r in rs}):8d} "
            f"{sum(r.total_bytes for r in rs) / 1e9:7.2f}"
        )
    return 0


@dataclass
class SampleAttrs:
    accession: str
    attrs: dict[str, str] = field(default_factory=dict)


LABEL_KEYS = {
    "Ripening time": "ripening_days",
    "pH": "ph",
    "milk Treatment": "milk_treatment",
    "season": "season",
    "geographic location (region and locality)": "region",
    "collection date": "collection_date",
    "environmental medium": "environmental_medium",
    "food product organismal source": "milk_source",
    "LAB count MRS": "lab_count_mrs",
    "aerobic bacterial count BHI": "aerobic_count_bhi",
    "Fungal count YEGC": "fungal_count_yegc",
}


def fetch_sample_attrs(accessions: list[str]) -> dict[str, dict[str, str]]:
    """Sample attributes, fetched in batches. ENA accepts comma-separated accessions."""
    out: dict[str, dict[str, str]] = {}
    batch = 40
    for i in range(0, len(accessions), batch):
        chunk = accessions[i : i + batch]
        xml = http_get(SAMPLE_XML + ",".join(chunk))
        root = ET.fromstring(xml)  # noqa: S314 - ENA response, parsed for known tags only
        for sample in root.iter("SAMPLE"):
            acc = sample.get("accession", "")
            got: dict[str, str] = {}
            for attr in sample.iter("SAMPLE_ATTRIBUTE"):
                tag = (attr.findtext("TAG") or "").strip()
                val = (attr.findtext("VALUE") or "").strip()
                if tag in LABEL_KEYS:
                    got[LABEL_KEYS[tag]] = val
            out[acc] = got
        print(f"  attributes for {min(i + batch, len(accessions))}/{len(accessions)} samples")
    return out


def cmd_labels(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    manifest = out_dir / "manifest.tsv"
    if not manifest.exists():
        print(f"no manifest at {manifest}; run `plan` first", file=sys.stderr)
        return 1
    with manifest.open() as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    accessions = sorted({r["sample_accession"] for r in rows})
    print(f"fetching sample attributes for {len(accessions)} samples ...")
    attrs = fetch_sample_attrs(accessions)

    columns = [
        "run_accession",
        "sample_accession",
        "family",
        "pdo_id",
        "site",
        *LABEL_KEYS.values(),
    ]
    labels = out_dir / "labels.tsv"
    missing_ripening = 0
    with labels.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, delimiter="\t")
        w.writeheader()
        for r in rows:
            a = attrs.get(r["sample_accession"], {})
            if not a.get("ripening_days"):
                missing_ripening += 1
            w.writerow(
                {
                    "run_accession": r["run_accession"],
                    "sample_accession": r["sample_accession"],
                    "family": r["family"],
                    "pdo_id": r["pdo_id"],
                    "site": r["site"],
                    **{k: a.get(k, "") for k in LABEL_KEYS.values()},
                }
            )
    print(f"wrote {labels}")
    if missing_ripening:
        print(f"  {missing_ripening}/{len(rows)} runs have no ripening time recorded")
    return 0


def md5_of(path: Path) -> str:
    h = hashlib.md5()  # noqa: S324 - ENA publishes md5, not a security claim
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def download_file(url: str, dest: Path, md5: str, attempts: int = 5, base_wait: float = 2.0) -> str:
    """Download to `dest` unless an md5-matching copy is already there. Returns a status word.

    ENA's file host drops connections mid-transfer, and a dropped transfer looks like a clean EOF:
    the read loop ends, the file is short, and nothing raises. So the length is checked against
    `Content-Length` and a short file is retried, as is an md5 mismatch, which is what a silent
    truncation turns into. A mismatch that survives every attempt is reported, not hidden.
    """
    if dest.exists() and md5_of(dest) == md5:
        return "cached"
    tmp = dest.with_suffix(dest.suffix + ".part")
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with (
                urllib.request.urlopen(req, timeout=300) as resp,  # noqa: S310
                tmp.open("wb") as fh,
            ):
                declared = resp.headers.get("Content-Length")
                written = 0
                while block := resp.read(CHUNK):
                    fh.write(block)
                    written += len(block)
            if declared is not None and written != int(declared):
                raise OSError(f"short read: got {written} of {declared} bytes")
            got = md5_of(tmp)
            if got != md5:
                raise OSError(f"md5 mismatch: expected {md5}, got {got}")
            tmp.rename(dest)
            return "ok" if attempt == 1 else f"ok (after {attempt} attempts)"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)
            tmp.unlink(missing_ok=True)
            if attempt == attempts:
                return f"FAILED after {attempts} attempts ({last_error})"
            # 403 and refused connections mean ENA is rate-limiting; wait much longer for those.
            throttled = "403" in last_error or "Connection refused" in last_error
            wait = base_wait * attempt * (6.0 if throttled else 1.0)
            print(f"    retry {attempt}/{attempts - 1} in {wait:.0f}s: {last_error}")
            time.sleep(wait)
    return f"FAILED ({last_error})"


def cmd_download(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    manifest = out_dir / "manifest.tsv"
    if not manifest.exists():
        print(f"no manifest at {manifest}; run `plan` first", file=sys.stderr)
        return 1
    with manifest.open() as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    fastq_dir = out_dir / "fastq"
    fastq_dir.mkdir(parents=True, exist_ok=True)

    planned = sum(int(r["total_bytes"]) for r in rows)
    print(f"{len(rows)} runs, {planned / 1e9:.2f} GB planned -> {fastq_dir}")
    if args.limit:
        rows = rows[: args.limit]
        print(f"  limited to the first {len(rows)} runs")

    failures: list[str] = []
    done_bytes = 0
    for i, r in enumerate(rows, 1):
        urls = [u for u in r["fastq_ftp"].split(";") if u]
        md5s = [m for m in r["fastq_md5"].split(";") if m]
        for url, md5 in zip(urls, md5s, strict=True):
            full = url if url.startswith("http") else f"https://{url}"
            dest = fastq_dir / Path(urllib.parse.urlparse(full).path).name
            status = download_file(full, dest, md5, base_wait=args.base_wait)
            if args.pause and status != "cached":
                time.sleep(args.pause)
            if status.startswith(("MD5", "FAILED")):
                failures.append(f"{dest.name}: {status}")
                print(f"[{i}/{len(rows)}] {dest.name}: {status}", file=sys.stderr)
            else:
                done_bytes += dest.stat().st_size
                print(
                    f"[{i}/{len(rows)}] {dest.name} {status} "
                    f"({done_bytes / 1e9:.2f}/{planned / 1e9:.2f} GB)"
                )

    print(f"\n{done_bytes / 1e9:.2f} GB on disk, {len(failures)} failed")
    for f in failures:
        print(f"  {f}", file=sys.stderr)
    return 1 if failures else 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Re-check every downloaded file against ENA's md5, and R1 read counts against ENA's count.

    ENA's `read_count` counts both mates, so a paired run's R1 must hold exactly half of it.
    """
    out_dir = Path(args.out)
    manifest = out_dir / "manifest.tsv"
    if not manifest.exists():
        print(f"no manifest at {manifest}; run `plan` first", file=sys.stderr)
        return 1
    with manifest.open() as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    fastq_dir = out_dir / "fastq"

    problems: list[str] = []
    checked = 0
    for i, r in enumerate(rows, 1):
        urls = [u for u in r["fastq_ftp"].split(";") if u]
        md5s = [m for m in r["fastq_md5"].split(";") if m]
        paths: list[Path] = []
        for url, md5 in zip(urls, md5s, strict=True):
            dest = fastq_dir / Path(urllib.parse.urlparse(f"https://{url}").path).name
            if not dest.exists():
                problems.append(f"{dest.name}: missing")
                continue
            if md5_of(dest) != md5:
                problems.append(f"{dest.name}: md5 does not match ENA")
                continue
            paths.append(dest)
            checked += 1
        if args.read_counts and len(paths) == 2:
            r1_reads = count_fastq_reads(paths[0])
            expected = int(r["read_count"]) // 2
            if r1_reads != expected:
                problems.append(f"{paths[0].name}: {r1_reads} reads, ENA implies {expected}")
        if i % 20 == 0 or i == len(rows):
            print(f"  {i}/{len(rows)} runs checked")

    print(f"\n{checked} files verified against ENA md5, {len(problems)} problems")
    for p in problems:
        print(f"  {p}", file=sys.stderr)
    return 1 if problems else 0


def count_fastq_reads(path: Path) -> int:
    """Count records in a gzipped FASTQ by streaming it; never loads the file into memory."""
    lines = 0
    with gzip.open(path, "rb") as fh:
        while block := fh.read(CHUNK):
            lines += block.count(b"\n")
    return lines // 4


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--study", default="PRJEB64600", help="ENA study accession")
    p.add_argument("--out", default=str(repo_root() / "data" / "raw"), help="output directory")
    sub = p.add_subparsers(dest="cmd", required=True)

    plan = sub.add_parser("plan", help="select a stratified subset and write the manifest")
    plan.add_argument("--per-family", type=int, default=14)
    plan.add_argument("--seed", type=int, default=20261224)
    plan.set_defaults(func=cmd_plan)

    labels = sub.add_parser("labels", help="fetch per-sample attributes for the manifest")
    labels.set_defaults(func=cmd_labels)

    dl = sub.add_parser("download", help="download the manifest's FASTQ files, verifying md5")
    dl.add_argument("--limit", type=int, default=0, help="only the first N runs (for a dry run)")
    dl.add_argument(
        "--pause", type=float, default=0.0, help="seconds to wait between files, to stay polite"
    )
    dl.add_argument(
        "--base-wait", type=float, default=2.0, help="base seconds for the retry backoff"
    )
    dl.set_defaults(func=cmd_download)

    ver = sub.add_parser("verify", help="re-check md5s, and optionally read counts, on disk")
    ver.add_argument(
        "--read-counts",
        action="store_true",
        help="also stream every R1 and compare its record count with ENA's read_count",
    )
    ver.set_defaults(func=cmd_verify)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
