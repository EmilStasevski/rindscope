"""Export everything the dashboard reads as static JSON.

The dashboard is deliberately fed by files rather than by Snowflake. Snowflake holds the same
tables (`sql/002_views.sql` has the equivalent views) but applying it needs an account, and a
portfolio project that cannot be opened without credentials is not demoable. The JSON here is
produced from the same local artefacts the models were trained on, so the numbers agree with
`docs/results.md` by construction.

Writes into `web/public/data/`:
    cohort.json      one row per sample, with its out-of-fold prediction
    confusion.json   true x predicted counts
    models.json      every measured model, from the docs/*.json result files
    embedding.json   2-D coordinates per sample, from k-mer profiles and from LM embeddings
    attention.json   which reads the MIL head attended to, per sample
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.decomposition import PCA, TruncatedSVD
from sklearn.linear_model import LogisticRegression

from rindscope.features import load_profiles, normalise, prune_rare_bins
from rindscope.labels import load_labels

ROOT = Path(__file__).resolve().parents[2]


def out_of_fold_predictions(counts, samples, n_components: int = 96):
    """Leave-one-PDO-out predictions for every sample.

    This is the milestone-4 research model (SVD-96 + logistic regression, 0.582 balanced accuracy),
    not the served top-8192 model (0.633). The research model is used here because it refits in
    seconds while the served model's 44 folds of feature selection take 12 minutes, and because the
    dashboard's purpose is to show *where* the model confuses families, which both agree on.
    """
    features = normalise(counts, "log1p_relative")
    groups = np.array([sample.group for sample in samples])
    labels = np.array([sample.family for sample in samples])
    classes = sorted(set(labels))

    predicted = np.empty(len(samples), dtype=object)
    probabilities = np.zeros((len(samples), len(classes)))

    for group in sorted(set(groups)):
        test = groups == group
        train = ~test
        # The SVD basis is fitted on training samples only. Fitting it on everything would leak
        # the held-out PDO into the feature space, which is the subtle version of the mistake
        # grouped CV exists to prevent.
        # Identical to the pipeline in train_baseline.py: SVD to the row-space rank, then a
        # class-weighted logistic regression, no scaler. Any deviation here would produce a number
        # that disagrees with docs/results.md while claiming to be the same model.
        svd = TruncatedSVD(n_components=min(n_components, int(train.sum()) - 1), random_state=0)
        train_features = svd.fit_transform(features[train])
        test_features = svd.transform(features[test])

        model = LogisticRegression(max_iter=2000, class_weight="balanced", C=1.0)
        model.fit(train_features, labels[train])
        fold_probabilities = model.predict_proba(test_features)

        # A held-out PDO's family may be absent from the training fold, so the fold's class list is
        # a subset of the global one. Map by name, never by position.
        column_of = {name: i for i, name in enumerate(classes)}
        for row, index in enumerate(np.flatnonzero(test)):
            for fold_column, name in enumerate(model.classes_):
                probabilities[index, column_of[name]] = fold_probabilities[row, fold_column]
            predicted[index] = model.classes_[fold_probabilities[row].argmax()]

    return classes, predicted, probabilities


def two_dimensional(values: np.ndarray, seed: int = 0) -> np.ndarray:
    """Project to 2-D with PCA.

    PCA, not UMAP: with 98 points UMAP's neighbourhood structure is mostly noise, and a projection
    whose axes mean something ('this much of the variance') is more honest in a demo than one whose
    distances cannot be interpreted. The explained variance is exported alongside, so a reader can
    see how much the picture is actually showing.
    """
    projection = PCA(n_components=2, random_state=seed)
    coordinates = projection.fit_transform(values)
    return coordinates, projection.explained_variance_ratio_


def export_cohort(out: Path, force: bool = False) -> dict:
    """Build cohort.json and confusion.json, reusing the cached predictions unless forced.

    The 44-fold loop takes about 25 minutes on this machine. Caching it means iterating on the
    dashboard does not mean recomputing cross-validation, while `--force` still rebuilds it when
    the model or the data change.
    """
    samples = load_labels(ROOT / "data" / "raw" / "labels.tsv")
    cached = out / "cohort.json"
    profiles = load_profiles(ROOT / "data" / "profiles" / "profiles_k21_b20.parquet")
    order = {accession: i for i, accession in enumerate(profiles.runs)}
    samples = sorted(samples, key=lambda s: order[s.run_accession])
    counts = profiles.select([sample.run_accession for sample in samples])
    counts, _ = prune_rare_bins(counts, min_samples=5)

    print(f"  {len(samples)} samples, {counts.shape[1]} bins")

    if cached.exists() and not force:
        previous = json.loads(cached.read_text())
        by_run = {row["run_accession"]: row for row in previous["samples"]}
        if all(sample.run_accession in by_run for sample in samples):
            print("  reusing cached out-of-fold predictions (pass --force to recompute)")
            return {
                "samples": [by_run[sample.run_accession] for sample in samples],
                "classes": previous["classes"],
                "counts": counts,
                "ordered": samples,
            }

    classes, predicted, probabilities = out_of_fold_predictions(counts, samples)

    totals = np.asarray(counts.sum(axis=1)).ravel()
    occupied = np.diff(counts.tocsr().indptr)

    rows = []
    for i, sample in enumerate(samples):
        rows.append(
            {
                "run_accession": sample.run_accession,
                "sample_accession": sample.sample_accession,
                "family": sample.family,
                "pdo_id": sample.group,
                "site": sample.site,
                "ripening_days": sample.ripening_days,
                "ph": sample.ph,
                "milk_source": sample.milk_source,
                "milk_treatment": sample.milk_treatment,
                "season": sample.season,
                "region": sample.region,
                "total_kmers": int(totals[i]),
                "occupied_bins": int(occupied[i]),
                "predicted_family": str(predicted[i]),
                "correct": bool(predicted[i] == sample.family),
                "confidence": float(probabilities[i].max()),
                "probabilities": {
                    name: float(probabilities[i, j]) for j, name in enumerate(classes)
                },
            }
        )
    (out / "cohort.json").write_text(json.dumps({"classes": classes, "samples": rows}, indent=1))

    confusion = {true: {predicted_class: 0 for predicted_class in classes} for true in classes}
    for row in rows:
        confusion[row["family"]][row["predicted_family"]] += 1
    (out / "confusion.json").write_text(
        json.dumps(
            {
                "classes": classes,
                "counts": confusion,
                "protocol": "leave-one-PDO-out, 44 groups, out-of-fold",
                "model": "kmer_logreg_svd96",
            },
            indent=1,
        )
    )
    return {"samples": rows, "classes": classes, "counts": counts, "ordered": samples}


def export_embedding(out: Path, cohort: dict) -> None:
    features = normalise(cohort["counts"], "log1p_relative")
    kmer_coordinates, kmer_variance = two_dimensional(features)

    points = {
        row["run_accession"]: {
            "run_accession": row["run_accession"],
            "family": row["family"],
            "pdo_id": row["pdo_id"],
            "predicted_family": row["predicted_family"],
            "correct": row["correct"],
            "ripening_days": row["ripening_days"],
            "kmer": [float(kmer_coordinates[i, 0]), float(kmer_coordinates[i, 1])],
        }
        for i, row in enumerate(cohort["samples"])
    }

    payload = {
        "kmer_explained_variance": [float(v) for v in kmer_variance],
        "lm_explained_variance": None,
        "points": list(points.values()),
    }

    # The language-model view, if the embeddings were computed.
    embedding_dir = ROOT / "data" / "embeddings2048"
    if (embedding_dir / "read_embeddings.npy").exists():
        embeddings = np.load(embedding_dir / "read_embeddings.npy", mmap_mode="r")
        runs = json.loads((embedding_dir / "read_runs.json").read_text())
        runs = runs["runs"] if isinstance(runs, dict) else runs
        by_run: dict[str, list[int]] = {}
        for index, run in enumerate(runs):
            by_run.setdefault(run, []).append(index)
        accessions = [run for run in points if run in by_run]
        means = np.stack([np.asarray(embeddings[by_run[run]]).mean(axis=0) for run in accessions])
        lm_coordinates, lm_variance = two_dimensional(means)
        payload["lm_explained_variance"] = [float(v) for v in lm_variance]
        for i, run in enumerate(accessions):
            points[run]["lm"] = [float(lm_coordinates[i, 0]), float(lm_coordinates[i, 1])]
        print(f"  language-model embedding over {len(accessions)} samples")

    payload["points"] = list(points.values())
    (out / "embedding.json").write_text(json.dumps(payload, indent=1))


def export_models(out: Path) -> None:
    """Collect every measured model into one comparable table.

    The result files store `models` as a list of records, each carrying its own `model` name and
    whatever metrics that stage measured. Metrics absent from a stage stay null rather than being
    filled with a plausible-looking number.
    """
    docs = ROOT / "docs"

    def read(name: str) -> dict:
        path = docs / name
        return json.loads(path.read_text()) if path.exists() else {}

    stages = (
        ("baseline_results.json", "k-mer counting", "leave-one-PDO-out (44 folds)"),
        ("mil_results.json", "genomic LM, frozen encoder", "leave-one-PDO-out (44 folds)"),
        (
            "lora_results.json",
            "genomic LM, LoRA fine-tuned",
            "single grouped split (indicative only)",
        ),
    )

    entries = []
    for filename, stage, protocol in stages:
        payload = read(filename)
        for record in payload.get("models", []):
            name = record.get("model", "unnamed")
            # The LoRA run scores a k-mer control on its own split; it belongs to the k-mer stage,
            # not the language-model stage, or the comparison misattributes it.
            record_stage = "k-mer counting" if name.startswith("kmer_") else stage
            entries.append(
                {
                    "name": name,
                    "stage": record_stage,
                    "protocol": protocol,
                    "balanced_accuracy": record.get("balanced_accuracy"),
                    "macro_f1": record.get("macro_f1"),
                    "log_loss": record.get("log_loss"),
                    "ece": record.get("expected_calibration_error"),
                    "features": None,
                }
            )

    export = read("export_results.json")
    if served := export.get("served_model"):
        entries.append(
            {
                "name": "kmer_logreg_topk (served)",
                "stage": "served",
                "protocol": "leave-one-PDO-out (44 folds)",
                "balanced_accuracy": served.get("balanced_accuracy"),
                "macro_f1": served.get("macro_f1"),
                "log_loss": None,
                "ece": None,
                "features": served.get("top_k"),
            }
        )

    baseline = read("baseline_results.json")
    n_features = baseline.get("dataset", {}).get("n_features")
    for entry in entries:
        if entry["stage"] == "k-mer counting" and entry["features"] is None:
            entry["features"] = n_features

    entries.sort(key=lambda e: e["balanced_accuracy"] or -1, reverse=True)
    (out / "models.json").write_text(
        json.dumps(
            {
                "models": entries,
                "note": (
                    "Protocols differ. The LoRA rows are one grouped split, not 44 folds, and are "
                    "not comparable to the rest; they are shown because leaving a negative result "
                    "out would misrepresent what was tried."
                ),
                "chance_level": 1 / 7,
            },
            indent=1,
        )
    )
    print(f"  {len(entries)} models")


def export_attention(out: Path, cohort: dict) -> None:
    """Which reads the attention head weighted, per sample."""
    embedding_dir = ROOT / "data" / "embeddings2048"
    weights_path = embedding_dir / "attention_weights.npy"
    runs_path = embedding_dir / "attention_runs.json"
    if not weights_path.exists() or not runs_path.exists():
        print("  no attention weights; skipping")
        (out / "attention.json").write_text(
            json.dumps({"available": False, "samples": []}, indent=1)
        )
        return

    weights = np.load(weights_path)
    runs = json.loads(runs_path.read_text())
    runs = runs["runs"] if isinstance(runs, dict) else runs
    family_of = {row["run_accession"]: row["family"] for row in cohort["samples"]}

    samples = []
    for i, run in enumerate(runs):
        if i >= len(weights):
            break
        row = np.asarray(weights[i], dtype=float)
        row = row[row > 0]
        if row.size == 0:
            continue
        order = np.argsort(row)[::-1]
        samples.append(
            {
                "run_accession": run,
                "family": family_of.get(run),
                "n_reads": int(row.size),
                "max_weight": float(row.max()),
                "top10_share": float(row[order[:10]].sum()),
                # Effective number of reads attended to: the perplexity of the weight
                # distribution. 2048 means attention is uniform, 1 means it read one sequence.
                "effective_reads": float(np.exp(-(row * np.log(row + 1e-12)).sum())),
                "top_weights": [float(w) for w in row[order[:40]]],
            }
        )

    (out / "attention.json").write_text(
        json.dumps(
            {
                "available": True,
                "note": (
                    "Attention from the MIL head over 2048-read bags. The head scored worse than "
                    "a plain mean (docs/results.md, milestone 5), so these weights explain a model "
                    "that was not shipped. They are shown as a diagnostic, not as evidence."
                ),
                "samples": samples,
            },
            indent=1,
        )
    )
    print(f"  attention for {len(samples)} samples")


def export_profiles(out: Path) -> None:
    """Write one request-shaped profile per sample, for the dashboard's live prediction view.

    Each file is filtered to the bins the served model actually uses, which is what a real client
    would send, but `total_kmers` stays the sample's untruncated total: the model normalises by the
    sample's own depth, so filtering the bins without keeping the full denominator would inflate
    every feature. This is the same payload shape `api/openapi.yaml` documents.
    """
    sidecar_path = ROOT / "models" / "kmer_classifier.json"
    if not sidecar_path.exists():
        print("  no exported model; skipping (run scripts/export_onnx.py first)")
        return
    sidecar = json.loads(sidecar_path.read_text())
    wanted = set(sidecar["feature_bins"])
    k = sidecar["kmer"]["k"]
    bits = sidecar["kmer"]["bits"]

    import pyarrow.parquet as pq

    table = pq.read_table(ROOT / "data" / "profiles" / "profiles_k21_b20.parquet")
    runs = table.column("run_accession").to_pylist()
    bins = table.column("bin").to_pylist()
    counts = table.column("count").to_pylist()

    kept: dict[str, dict] = {}
    for run, this_bin, count in zip(runs, bins, counts, strict=True):
        entry = kept.setdefault(run, {"bins": [], "counts": [], "total": 0})
        entry["total"] += count
        if this_bin in wanted:
            entry["bins"].append(this_bin)
            entry["counts"].append(count)

    directory = out / "profiles"
    directory.mkdir(parents=True, exist_ok=True)
    for run, entry in kept.items():
        (directory / f"{run}.json").write_text(
            json.dumps(
                {
                    "run_accession": run,
                    "k": k,
                    "bits": bits,
                    "bins": entry["bins"],
                    "counts": entry["counts"],
                    "total_kmers": entry["total"],
                }
            )
        )
    size = sum(path.stat().st_size for path in directory.glob("*.json"))
    print(f"  {len(kept)} profiles, {size / 1e6:.1f} MB")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "web" / "public" / "data",
        help="directory to write the JSON into",
    )
    parser.add_argument(
        "--profiles",
        action="store_true",
        help="also write one request-shaped profile per sample for the live prediction view",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="recompute the out-of-fold predictions instead of reusing the cache",
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    print("cohort and out-of-fold predictions")
    cohort = export_cohort(args.out, force=args.force)
    print("embedding")
    export_embedding(args.out, cohort)
    print("models")
    export_models(args.out)
    print("attention")
    export_attention(args.out, cohort)
    if args.profiles:
        print("request profiles")
        export_profiles(args.out)

    accuracy = sum(row["correct"] for row in cohort["samples"]) / len(cohort["samples"])
    print(f"\nwrote {args.out}")
    print(f"  plain accuracy of the exported predictions: {accuracy:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
