#!/usr/bin/env python3
"""Export the k-mer classifier to ONNX for the Go service, and measure what serving costs.

The research model takes 703 203 features. A request carrying that is 2.8 MB of float32, which is
not an API. So the served model is restricted to the most informative bins, and the accuracy lost
by that restriction is **measured on the same leave-one-PDO-out protocol** rather than assumed to
be negligible.

Feature selection happens inside each CV fold. Selecting bins on all the data and then
cross-validating would leak the test samples into the choice of features, which is the subtler
cousin of splitting by sample instead of by cheese.

Outputs, all into `models/`:

- `kmer_classifier.onnx`  the graph the Go service loads
- `kmer_classifier.json`  bin ids, class names and the k-mer settings the client must match

    python scripts/export_onnx.py --top-k 8192
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, f1_score
from sklearn.model_selection import LeaveOneGroupOut
from sklearn.pipeline import make_pipeline

from rindscope.features import load_profiles, normalise, prune_rare_bins, save_json
from rindscope.labels import load_labels


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--profiles", default=str(repo_root() / "data" / "profiles" / "profiles_k21_b20.parquet")
    )
    p.add_argument("--labels", default=str(repo_root() / "data" / "raw" / "labels.tsv"))
    p.add_argument("--out-dir", default=str(repo_root() / "models"))
    p.add_argument("--top-k", type=int, default=8192, help="bins the served model keeps")
    p.add_argument("--min-samples", type=int, default=5)
    p.add_argument("--report", default=str(repo_root() / "docs" / "export_results.json"))
    args = p.parse_args()

    profiles = load_profiles(args.profiles)
    samples = {s.run_accession: s for s in load_labels(args.labels)}
    runs = [r for r in profiles.runs if r in samples]
    matrix = profiles.select(runs)
    pruned, kept_bins = prune_rare_bins(matrix, min_samples=args.min_samples)
    features = normalise(pruned, "log1p_relative")
    classes = sorted({samples[r].family for r in runs})
    y = np.array([classes.index(samples[r].family) for r in runs])
    groups = np.array([samples[r].pdo_id for r in runs])
    print(f"{len(runs)} samples, {features.shape[1]} candidate bins, top-k {args.top_k}")

    top_k = min(args.top_k, features.shape[1])
    pipeline = make_pipeline(
        SelectKBest(f_classif, k=top_k),
        LogisticRegression(max_iter=4000, class_weight="balanced"),
    )

    print("\nscoring the served model on leave-one-PDO-out (selection inside each fold)")
    cv = LeaveOneGroupOut()
    predictions = np.zeros(len(y), dtype=int)
    started = time.perf_counter()
    dense = features.toarray().astype(np.float32)
    for i, (train_idx, test_idx) in enumerate(cv.split(dense, y, groups), 1):
        from sklearn.base import clone

        fitted = clone(pipeline).fit(dense[train_idx], y[train_idx])
        predictions[test_idx] = fitted.predict(dense[test_idx])
        if i % 10 == 0 or i == 44:
            print(f"  fold {i}/44 ({time.perf_counter() - started:.0f}s)")

    served = {
        "balanced_accuracy": float(balanced_accuracy_score(y, predictions)),
        "macro_f1": float(f1_score(y, predictions, average="macro")),
        "top_k": top_k,
    }
    print(
        f"  served model: balanced acc {served['balanced_accuracy']:.3f}  "
        f"macro F1 {served['macro_f1']:.3f}"
    )
    print("  (milestone 4 full-feature model: balanced acc 0.582, macro F1 0.589)")

    print("\nfitting the final model on all samples and exporting")
    final = make_pipeline(
        SelectKBest(f_classif, k=top_k),
        LogisticRegression(max_iter=4000, class_weight="balanced"),
    ).fit(dense, y)
    selected = final.named_steps["selectkbest"].get_support(indices=True)
    served_bins = kept_bins[selected]

    # Export only the classifier: selection is a column subset the client already applies by
    # sending exactly those bins, so the graph's input is the selected features themselves.
    from skl2onnx import to_onnx

    classifier = final.named_steps["logisticregression"]
    sample_input = dense[:1][:, selected]
    onnx_model = to_onnx(
        classifier,
        sample_input,
        target_opset=18,
        options={id(classifier): {"zipmap": False}},
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = out_dir / "kmer_classifier.onnx"
    onnx_path.write_bytes(onnx_model.SerializeToString())

    sidecar = {
        "model": "kmer_logreg_topk",
        "classes": classes,
        "class_descriptions": {c: "" for c in classes},
        "feature_bins": served_bins.tolist(),
        "n_features": int(len(served_bins)),
        "kmer": {
            "k": profiles.k,
            "bits": profiles.bits,
            "min_count": profiles.min_count,
            "min_quality": 20,
            "normalisation": "log1p of relative abundance scaled by 1e6",
        },
        "input_name": onnx_model.graph.input[0].name,
        "output_names": [o.name for o in onnx_model.graph.output],
        "leave_one_pdo_out": served,
        "note": (
            "Counts must be normalised exactly as at training: divide each bin by the sample's "
            "total over ALL bins of the full 2^bits profile, multiply by 1e6, then log1p."
        ),
    }
    sidecar_path = out_dir / "kmer_classifier.json"
    sidecar_path.write_text(json.dumps(sidecar, indent=2) + "\n")

    # Verify the exported graph reproduces sklearn, rather than trusting the converter.
    import onnxruntime as ort

    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    onnx_out = session.run(None, {sidecar["input_name"]: dense[:, selected]})
    onnx_probabilities = np.asarray(onnx_out[1])
    sklearn_probabilities = classifier.predict_proba(dense[:, selected])
    max_difference = float(np.abs(onnx_probabilities - sklearn_probabilities).max())
    agreement = float(
        (onnx_probabilities.argmax(axis=1) == sklearn_probabilities.argmax(axis=1)).mean()
    )
    print(
        f"  ONNX vs sklearn: max probability difference {max_difference:.2e}, "
        f"argmax agreement {agreement:.1%}"
    )
    if max_difference > 1e-4 or agreement < 1.0:
        raise SystemExit("exported graph disagrees with sklearn; not shipping it")

    save_json(
        args.report,
        {
            "served_model": served,
            "full_model_reference": {"balanced_accuracy": 0.582, "macro_f1": 0.589},
            "onnx": {
                "path": str(onnx_path),
                "bytes": onnx_path.stat().st_size,
                "opset": 18,
                "max_probability_difference_vs_sklearn": max_difference,
                "argmax_agreement": agreement,
            },
            "features": {"candidates": int(features.shape[1]), "served": int(len(served_bins))},
        },
    )
    print(f"\nwrote {onnx_path} ({onnx_path.stat().st_size / 1024:.1f} KB)")
    print(f"wrote {sidecar_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
