#!/usr/bin/env python3
"""Milestone 4: classical baselines on k-mer profiles, evaluated without leakage.

Everything later in this project has to beat what this script reports, or the write-up says it did
not.

Three decisions make these numbers trustworthy rather than flattering:

1. **Leave-one-PDO-out cross-validation.** The grouping key is the PDO cheese, not the sample. Two
   samples of the same cheese (its rind and its core) share a microbiota, so splitting by sample
   would let the model recognise the cheese it already saw.
2. **Out-of-fold predictions.** With 44 PDO groups and 98 samples, a per-fold score would average
   over folds holding one class each. Instead every sample is predicted exactly once, while held
   out, and the metrics are computed over those predictions.
3. **Controls that must fail.** A `most_frequent` dummy and a depth-only model are scored the same
   way. If sequencing depth alone predicts the cheese family, the k-mer result means much less,
   and the table says so.

    python scripts/train_baseline.py --profiles ../data/profiles/profiles_k21_b20.parquet
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
from sklearn.base import clone
from sklearn.decomposition import TruncatedSVD
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
    mean_absolute_error,
)
from sklearn.model_selection import LeaveOneGroupOut
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from rindscope.features import describe, load_profiles, normalise, prune_rare_bins, save_json
from rindscope.labels import FAMILIES, load_labels


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def expected_calibration_error(
    probabilities: np.ndarray, correct: np.ndarray, bins: int = 10
) -> float:
    """Mean gap between confidence and accuracy, over equal-width confidence bins.

    Reported because accuracy alone says nothing about whether a 0.9 prediction is right 90% of
    the time, which is what matters when a prediction feeds a decision about a cheese.
    """
    confidence = probabilities.max(axis=1)
    edges = np.linspace(0.0, 1.0, bins + 1)
    error = 0.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        in_bin = (confidence > lo) & (confidence <= hi)
        if in_bin.sum() == 0:
            continue
        error += in_bin.mean() * abs(correct[in_bin].mean() - confidence[in_bin].mean())
    return float(error)


def out_of_fold(model, features, y: np.ndarray, groups: np.ndarray, label: str):
    """Leave-one-PDO-out predictions, computed in an explicit loop.

    `cross_val_predict` with `n_jobs=-1` ships the whole sparse matrix to a worker per fold, which
    on 44 folds costs more than the fits do. This loop keeps one process, prints progress, and
    refits nothing twice.
    """
    cv = LeaveOneGroupOut()
    n_classes = len(np.unique(y))
    probabilities = np.zeros((len(y), n_classes))
    predictions = np.zeros(len(y), dtype=int)
    folds = list(cv.split(features, y, groups))
    started = time.perf_counter()
    for i, (train_idx, test_idx) in enumerate(folds, 1):
        fitted = clone(model).fit(features[train_idx], y[train_idx])
        if hasattr(fitted, "predict_proba"):
            proba = fitted.predict_proba(features[test_idx])
            # A fold's training set can miss a class entirely; map back to the global columns.
            for col, cls in enumerate(fitted.classes_):
                probabilities[test_idx, cls] = proba[:, col]
            predictions[test_idx] = fitted.classes_[proba.argmax(axis=1)]
        else:
            predictions[test_idx] = fitted.predict(features[test_idx])
        if i % 10 == 0 or i == len(folds):
            print(f"    {label}: fold {i}/{len(folds)} ({time.perf_counter() - started:.1f}s)")
    return predictions, probabilities, time.perf_counter() - started


def evaluate(
    name: str,
    model,
    features,
    y: np.ndarray,
    groups: np.ndarray,
    classes: list[str],
) -> dict:
    """Score a model on out-of-fold predictions from leave-one-PDO-out CV."""
    predictions, probabilities, elapsed = out_of_fold(model, features, y, groups, name)

    correct = (predictions == y).astype(float)
    report = {
        "model": name,
        "balanced_accuracy": float(balanced_accuracy_score(y, predictions)),
        "accuracy": float(correct.mean()),
        "macro_f1": float(f1_score(y, predictions, average="macro")),
        "seconds": round(elapsed, 2),
        "per_class": classification_report(
            y, predictions, target_names=classes, output_dict=True, zero_division=0
        ),
        "confusion_matrix": confusion_matrix(y, predictions, labels=range(len(classes))).tolist(),
        "confusion_matrix_labels": classes,
    }
    if probabilities.any():
        # Rows can be short of 1.0 when a fold never saw a class; renormalise for log loss.
        totals = probabilities.sum(axis=1, keepdims=True)
        totals[totals == 0] = 1.0
        normalised = np.clip(probabilities / totals, 1e-12, 1.0)
        report["log_loss"] = float(log_loss(y, normalised, labels=range(len(classes))))
        report["expected_calibration_error"] = expected_calibration_error(normalised, correct)
        report["mean_confidence"] = float(normalised.max(axis=1).mean())
    return report


def regression_report(
    name: str,
    model,
    features,
    y: np.ndarray,
    groups: np.ndarray,
) -> dict:
    """Ripening time in days, scored on out-of-fold predictions in log space."""
    cv = LeaveOneGroupOut()
    log_y = np.log1p(y)
    predicted = np.zeros(len(y))
    for train_idx, test_idx in cv.split(features, log_y, groups):
        fitted = clone(model).fit(features[train_idx], log_y[train_idx])
        predicted[test_idx] = fitted.predict(features[test_idx])
    days = np.expm1(predicted)
    baseline = np.full_like(days, np.median(y))
    return {
        "model": name,
        "mae_days": float(mean_absolute_error(y, days)),
        "mae_days_median_baseline": float(mean_absolute_error(y, baseline)),
        "spearman": float(
            np.corrcoef(np.argsort(np.argsort(y)), np.argsort(np.argsort(days)))[0, 1]
        ),
        "n": int(len(y)),
    }


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--profiles", default=str(repo_root() / "data" / "profiles" / "profiles_k21_b20.parquet")
    )
    p.add_argument("--labels", default=str(repo_root() / "data" / "raw" / "labels.tsv"))
    p.add_argument("--out", default=str(repo_root() / "docs" / "baseline_results.json"))
    p.add_argument("--normalisation", default="log1p_relative")
    p.add_argument(
        "--min-samples",
        type=int,
        default=5,
        help="drop bins seen in fewer samples than this; a bin in 2 of 98 samples can only be "
        "memorised, not generalised, and dropping it also keeps the matrix tractable",
    )
    p.add_argument("--svd", type=int, default=64, help="components for the tree model")
    args = p.parse_args()

    print(f"loading profiles from {args.profiles}")
    profiles = load_profiles(args.profiles)
    print(f"  {len(profiles.runs)} runs, k={profiles.k}, {profiles.n_bins} bins")

    samples = load_labels(args.labels)
    by_run = {s.run_accession: s for s in samples}
    runs = [r for r in profiles.runs if r in by_run]
    if len(runs) != len(profiles.runs):
        print(f"  {len(profiles.runs) - len(runs)} profiled runs have no label; dropped")

    raw = profiles.select(runs)
    print("  raw matrix:", {k: round(v, 6) for k, v in describe(raw).items()})

    pruned, kept = prune_rare_bins(raw, min_samples=args.min_samples)
    print(f"  kept {len(kept)} bins seen in >= {args.min_samples} samples")
    features = normalise(pruned, args.normalisation)
    print("  features:", {k: round(v, 6) for k, v in describe(features).items()})

    classes = sorted({by_run[r].family for r in runs})
    y = np.array([classes.index(by_run[r].family) for r in runs])
    groups = np.array([by_run[r].pdo_id for r in runs])
    depth = np.asarray(raw.sum(axis=1)).reshape(-1, 1)

    print(f"\n{len(runs)} samples, {len(classes)} classes, {len(set(groups))} PDO groups")
    for i, c in enumerate(classes):
        n_groups = len({g for g, label in zip(groups, y, strict=True) if label == i})
        print(f"  {c:5} n={int((y == i).sum()):3d}  groups={n_groups:2d}  {FAMILIES[c]}")

    results: dict[str, object] = {
        "dataset": {
            "runs": len(runs),
            "classes": classes,
            "groups": len(set(groups)),
            "k": profiles.k,
            "bits": profiles.bits,
            "min_count": profiles.min_count,
            "normalisation": args.normalisation,
            "bins_kept": int(len(kept)),
            "matrix": describe(features),
        },
        "cv": "leave-one-PDO-out, out-of-fold predictions",
        "models": [],
    }
    models: list[dict] = results["models"]  # type: ignore[assignment]

    print("\n--- controls that should fail ---")
    models.append(
        evaluate(
            "dummy_most_frequent",
            DummyClassifier(strategy="most_frequent"),
            features,
            y,
            groups,
            classes,
        )
    )
    models.append(
        evaluate(
            "depth_only_logreg",
            make_pipeline(
                StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")
            ),
            depth,
            y,
            groups,
            classes,
        )
    )
    for m in models:
        print(
            f"  {m['model']:22} balanced acc {m['balanced_accuracy']:.3f}  "
            f"macro F1 {m['macro_f1']:.3f}"
        )

    print("\n--- k-mer models ---")
    # With 98 samples the matrix has rank <= 97, so an orthonormal basis of its row space loses
    # nothing. L2 is rotation-invariant and the optimum of an L2-penalised linear model lies in
    # the row space, so logistic regression on `full_rank` components is equivalent to fitting all
    # 700k features directly, at a fraction of the cost. The SVD sits inside the pipeline so it is
    # refitted per fold and no test sample informs the basis.
    full_rank = min(features.shape[0] - 2, features.shape[1])
    logreg = make_pipeline(
        TruncatedSVD(n_components=full_rank, random_state=0),
        LogisticRegression(max_iter=2000, class_weight="balanced", C=1.0),
    )
    models.append(evaluate(f"kmer_logreg_svd{full_rank}", logreg, features, y, groups, classes))

    svd_pipeline = make_pipeline(
        TruncatedSVD(n_components=min(args.svd, features.shape[0] - 2), random_state=0),
        HistGradientBoostingClassifier(max_iter=200, random_state=0),
    )
    models.append(evaluate(f"kmer_svd{args.svd}_hgb", svd_pipeline, features, y, groups, classes))

    for m in models[2:]:
        print(
            f"  {m['model']:22} balanced acc {m['balanced_accuracy']:.3f}  "
            f"macro F1 {m['macro_f1']:.3f}"
        )
        if "expected_calibration_error" in m:
            print(
                f"  {'':22} log loss {m['log_loss']:.3f}  ECE {m['expected_calibration_error']:.3f}"
                f"  mean confidence {m['mean_confidence']:.3f}"
            )

    # Ripening time, for the record: it is a target, never a feature of the family model.
    rip_runs = [r for r in runs if by_run[r].ripening_days is not None]
    if len(rip_runs) > 10:
        rip_rows = [runs.index(r) for r in rip_runs]
        rip_features = features[rip_rows]
        rip_y = np.array([by_run[r].ripening_days for r in rip_runs], dtype=float)
        rip_groups = np.array([by_run[r].pdo_id for r in rip_runs])
        svd_ridge = make_pipeline(
            TruncatedSVD(n_components=min(args.svd, rip_features.shape[0] - 2), random_state=0),
            Ridge(alpha=1.0),
        )
        rip = regression_report("kmer_svd_ridge", svd_ridge, rip_features, rip_y, rip_groups)
        results["ripening_regression"] = rip
        print(
            f"\nripening days: MAE {rip['mae_days']:.1f} d vs median baseline "
            f"{rip['mae_days_median_baseline']:.1f} d, "
            f"Spearman {rip['spearman']:.3f} (n={rip['n']})"
        )

    best = max(models[2:], key=lambda m: m["balanced_accuracy"])
    control = max(models[:2], key=lambda m: m["balanced_accuracy"])
    results["summary"] = {
        "best_kmer_model": best["model"],
        "best_kmer_balanced_accuracy": best["balanced_accuracy"],
        "best_control": control["model"],
        "best_control_balanced_accuracy": control["balanced_accuracy"],
        "beats_controls": bool(best["balanced_accuracy"] > control["balanced_accuracy"]),
    }
    save_json(args.out, results)
    print(f"\nwrote {args.out}")

    print("\nconfusion matrix for", best["model"])
    cm = np.array(best["confusion_matrix"])
    print("        " + " ".join(f"{c:>5}" for c in classes))
    for label, row in zip(classes, cm, strict=True):
        print(f"  {label:5} " + " ".join(f"{v:5d}" for v in row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
