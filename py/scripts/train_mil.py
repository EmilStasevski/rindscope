#!/usr/bin/env python3
"""Milestone 5: attention MIL over genomic-LM read embeddings, scored exactly like the baseline.

Same samples, same grouping key, same leave-one-PDO-out protocol, same metrics as
`train_baseline.py`. Anything else would make the comparison meaningless.

Three models are trained, because the interesting question is not "does it work" but "which part
earns its keep":

- `lm_attention_mil`: gated attention pooling over read embeddings. The attention weights are the
  explanation.
- `lm_meanpool`: the same network with the attention replaced by a mean. If this matches, the
  attention is decoration.
- `lm_logreg_mean`: logistic regression on the mean read embedding. If this matches, the whole
  neural head is decoration.

    python scripts/train_mil.py --epochs 60
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
)
from sklearn.model_selection import LeaveOneGroupOut
from torch import nn

from rindscope.features import save_json
from rindscope.labels import FAMILIES, load_labels
from rindscope.mil import MeanPoolBagClassifier, MILConfig, ReadBagClassifier


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def expected_calibration_error(
    probabilities: np.ndarray, correct: np.ndarray, bins: int = 10
) -> float:
    """Mean gap between confidence and accuracy over equal-width confidence bins."""
    confidence = probabilities.max(axis=1)
    edges = np.linspace(0.0, 1.0, bins + 1)
    error = 0.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        in_bin = (confidence > lo) & (confidence <= hi)
        if in_bin.sum() == 0:
            continue
        error += in_bin.mean() * abs(correct[in_bin].mean() - confidence[in_bin].mean())
    return float(error)


def _renormalise(probabilities: np.ndarray) -> np.ndarray:
    """Clip away zeros and restore rows to sum 1, which clipping alone breaks."""
    clipped = np.clip(probabilities, 1e-12, 1.0)
    return clipped / clipped.sum(axis=1, keepdims=True)


class PrecomputedEncoder(nn.Module):
    """Stands in for the language model when embeddings are already cached.

    `ReadBagClassifier` expects an encoder it can call per read; here the reads are already vectors,
    so this just hands them back. Keeping the same class shape means the LoRA path can replace this
    with the real encoder without touching the head.
    """

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        del attention_mask
        return input_ids


def load_bags(embeddings_dir: Path, labels_path: Path):
    """Group cached read embeddings into one tensor per run, with labels and PDO groups."""
    embeddings = np.load(embeddings_dir / "read_embeddings.npy")
    read_runs = json.loads((embeddings_dir / "read_runs.json").read_text())
    meta = json.loads((embeddings_dir / "embedding_meta.json").read_text())

    samples = {s.run_accession: s for s in load_labels(labels_path)}
    order: list[str] = []
    rows: dict[str, list[int]] = {}
    for i, run in enumerate(read_runs):
        if run not in samples:
            continue
        if run not in rows:
            rows[run] = []
            order.append(run)
        rows[run].append(i)

    sizes = {len(v) for v in rows.values()}
    if len(sizes) != 1:
        print(f"  bags have different sizes {sorted(sizes)}; truncating to the smallest")
    bag_size = min(sizes)

    bags = np.stack([embeddings[rows[run][:bag_size]] for run in order]).astype(np.float32)
    classes = sorted({samples[r].family for r in order})
    y = np.array([classes.index(samples[r].family) for r in order])
    groups = np.array([samples[r].pdo_id for r in order])
    return bags, y, groups, classes, order, meta


def train_fold(
    model: nn.Module,
    train_bags: torch.Tensor,
    train_y: torch.Tensor,
    epochs: int,
    learning_rate: float,
    weight_decay: float,
    class_weights: torch.Tensor,
    batch_size: int,
    generator: torch.Generator,
    attention_entropy_weight: float = 0.0,
) -> None:
    """Train one fold to a fixed number of epochs.

    No early stopping and no validation split: with 44 folds and two or three PDO groups in some
    classes there is nothing honest to hold out inside a fold, so the epoch count is fixed in
    advance for every fold and reported.
    """
    model.train()
    optimiser = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=weight_decay)
    loss_fn = nn.CrossEntropyLoss(weight=class_weights)
    n = train_bags.shape[0]
    for _ in range(epochs):
        order = torch.randperm(n, generator=generator, device=train_bags.device)
        for start in range(0, n, batch_size):
            index = order[start : start + batch_size]
            optimiser.zero_grad(set_to_none=True)
            chosen = train_bags[index]
            # Cached embeddings stand in for token states, so the "token mask" has their shape.
            # PrecomputedEncoder ignores it; the real encoder will use a true token mask.
            logits, attention = model(chosen, torch.ones_like(chosen))
            loss = loss_fn(logits, train_y[index])
            if attention_entropy_weight > 0.0:
                # Reward spread-out attention. Without this the head puts most of its weight on a
                # couple of reads and memorises them, which is exactly what 97 training bags invite.
                entropy = -(attention * torch.log(attention.clamp_min(1e-12))).sum(dim=1).mean()
                loss = loss - attention_entropy_weight * entropy
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()


def evaluate_mil(
    name: str,
    build,
    bags: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    classes: list[str],
    args,
    device: str,
) -> tuple[dict, np.ndarray]:
    """Leave-one-PDO-out out-of-fold predictions for a bag model."""
    cv = LeaveOneGroupOut()
    folds = list(cv.split(bags, y, groups))
    probabilities = np.zeros((len(y), len(classes)))
    attention_store = np.zeros((len(y), bags.shape[1]))
    started = time.perf_counter()
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()

    for i, (train_idx, test_idx) in enumerate(folds, 1):
        torch.manual_seed(args.seed + i)
        generator = torch.Generator(device=device).manual_seed(args.seed + i)
        model = build().to(device)

        train_bags = torch.from_numpy(bags[train_idx]).to(device)
        train_y = torch.from_numpy(y[train_idx]).long().to(device)
        counts = torch.bincount(train_y, minlength=len(classes)).float()
        weights = torch.where(
            counts > 0, counts.sum() / (len(classes) * counts), counts.new_ones(())
        )

        train_fold(
            model,
            train_bags,
            train_y,
            args.epochs,
            args.learning_rate,
            args.weight_decay,
            weights,
            args.batch_size,
            generator,
            args.attention_entropy,
        )

        model.eval()
        with torch.inference_mode():
            test_bags = torch.from_numpy(bags[test_idx]).to(device)
            logits, attention = model(test_bags, torch.ones_like(test_bags))
            probabilities[test_idx] = torch.softmax(logits.float(), dim=1).cpu().numpy()
            attention_store[test_idx] = attention.float().cpu().numpy()

        del model, train_bags, train_y
        if device == "cuda":
            torch.cuda.empty_cache()
        if i % 10 == 0 or i == len(folds):
            print(f"    {name}: fold {i}/{len(folds)} ({time.perf_counter() - started:.1f}s)")

    elapsed = time.perf_counter() - started
    predictions = probabilities.argmax(axis=1)
    correct = (predictions == y).astype(float)
    report = {
        "model": name,
        "balanced_accuracy": float(balanced_accuracy_score(y, predictions)),
        "accuracy": float(correct.mean()),
        "macro_f1": float(f1_score(y, predictions, average="macro")),
        "log_loss": float(
            log_loss(y, np.clip(probabilities, 1e-12, 1.0), labels=range(len(classes)))
        ),
        "expected_calibration_error": expected_calibration_error(probabilities, correct),
        "mean_confidence": float(probabilities.max(axis=1).mean()),
        "seconds": round(elapsed, 1),
        "epochs_per_fold": args.epochs,
        "per_class": classification_report(
            y, predictions, target_names=classes, output_dict=True, zero_division=0
        ),
        "confusion_matrix": confusion_matrix(y, predictions, labels=range(len(classes))).tolist(),
        "confusion_matrix_labels": classes,
    }
    if device == "cuda":
        report["peak_vram_gib"] = round(torch.cuda.max_memory_allocated() / 1024**3, 3)
    return report, attention_store


def evaluate_logreg_on_mean(
    bags: np.ndarray, y: np.ndarray, groups: np.ndarray, classes: list[str]
) -> dict:
    """Control: logistic regression on the mean read embedding, no learned pooling at all."""
    features = bags.mean(axis=1)
    cv = LeaveOneGroupOut()
    probabilities = np.zeros((len(y), len(classes)))
    started = time.perf_counter()
    for train_idx, test_idx in cv.split(features, y, groups):
        model = LogisticRegression(max_iter=4000, class_weight="balanced").fit(
            features[train_idx], y[train_idx]
        )
        proba = model.predict_proba(features[test_idx])
        for col, cls in enumerate(model.classes_):
            probabilities[test_idx, cls] = proba[:, col]
    predictions = probabilities.argmax(axis=1)
    correct = (predictions == y).astype(float)
    normalised = _renormalise(probabilities)
    return {
        "model": "lm_logreg_mean",
        "balanced_accuracy": float(balanced_accuracy_score(y, predictions)),
        "accuracy": float(correct.mean()),
        "macro_f1": float(f1_score(y, predictions, average="macro")),
        "log_loss": float(log_loss(y, normalised, labels=range(len(classes)))),
        "expected_calibration_error": expected_calibration_error(normalised, correct),
        "mean_confidence": float(normalised.max(axis=1).mean()),
        "seconds": round(time.perf_counter() - started, 1),
        "per_class": classification_report(
            y, predictions, target_names=classes, output_dict=True, zero_division=0
        ),
        "confusion_matrix": confusion_matrix(y, predictions, labels=range(len(classes))).tolist(),
        "confusion_matrix_labels": classes,
    }


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--embeddings", default=str(repo_root() / "data" / "embeddings"))
    p.add_argument("--labels", default=str(repo_root() / "data" / "raw" / "labels.tsv"))
    p.add_argument("--out", default=str(repo_root() / "docs" / "mil_results.json"))
    p.add_argument(
        "--attention-out",
        default=str(repo_root() / "data" / "embeddings" / "attention_weights.npy"),
    )
    p.add_argument("--epochs", type=int, default=60)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--learning-rate", type=float, default=1e-3)
    p.add_argument("--weight-decay", type=float, default=1e-2)
    p.add_argument("--hidden-dim", type=int, default=256)
    p.add_argument("--dropout", type=float, default=0.1)
    p.add_argument(
        "--attention-entropy",
        type=float,
        default=0.0,
        help="weight of an attention-entropy bonus; 0 disables it",
    )
    p.add_argument("--seed", type=int, default=20261224)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    args = p.parse_args()

    bags, y, groups, classes, runs, meta = load_bags(Path(args.embeddings), Path(args.labels))
    print(f"{bags.shape[0]} bags of {bags.shape[1]} reads, {bags.shape[2]}-dim embeddings")
    print(
        f"  encoder {meta['model']} @ {meta['revision'][:12]}, "
        f"{meta['parameters'] / 1e6:.1f}M params"
    )
    print(f"  {len(classes)} classes, {len(set(groups))} PDO groups, device {args.device}")
    for i, c in enumerate(classes):
        n_groups = len({g for g, label in zip(groups, y, strict=True) if label == i})
        print(f"    {c:5} n={int((y == i).sum()):3d} groups={n_groups:2d}  {FAMILIES[c]}")

    config = MILConfig(
        input_dim=bags.shape[2],
        hidden_dim=args.hidden_dim,
        n_classes=len(classes),
        dropout=args.dropout,
        chunk_size=bags.shape[1],
    )
    encoder = PrecomputedEncoder()

    results: dict[str, object] = {
        "dataset": {
            "bags": int(bags.shape[0]),
            "reads_per_bag": int(bags.shape[1]),
            "embedding_dim": int(bags.shape[2]),
            "classes": classes,
            "groups": len(set(groups)),
        },
        "encoder": meta,
        "cv": "leave-one-PDO-out, out-of-fold predictions (identical to the k-mer baseline)",
        "training": {
            "epochs_per_fold": args.epochs,
            "batch_size": args.batch_size,
            "learning_rate": args.learning_rate,
            "weight_decay": args.weight_decay,
            "hidden_dim": args.hidden_dim,
            "dropout": args.dropout,
            "attention_entropy_weight": args.attention_entropy,
            "seed": args.seed,
        },
        "models": [],
    }
    models: list[dict] = results["models"]  # type: ignore[assignment]

    print("\n--- control: no learned pooling ---")
    models.append(evaluate_logreg_on_mean(bags, y, groups, classes))
    print(
        f"  lm_logreg_mean         balanced acc {models[-1]['balanced_accuracy']:.3f}  "
        f"macro F1 {models[-1]['macro_f1']:.3f}"
    )

    print("\n--- mean pooling head ---")
    report, _ = evaluate_mil(
        "lm_meanpool",
        lambda: MeanPoolBagClassifier(encoder, config),
        bags,
        y,
        groups,
        classes,
        args,
        args.device,
    )
    models.append(report)
    print(
        f"  lm_meanpool            balanced acc {report['balanced_accuracy']:.3f}  "
        f"macro F1 {report['macro_f1']:.3f}"
    )

    print("\n--- gated attention MIL ---")
    report, attention = evaluate_mil(
        "lm_attention_mil",
        lambda: ReadBagClassifier(encoder, config),
        bags,
        y,
        groups,
        classes,
        args,
        args.device,
    )
    models.append(report)
    print(
        f"  lm_attention_mil       balanced acc {report['balanced_accuracy']:.3f}  "
        f"macro F1 {report['macro_f1']:.3f}"
    )
    print(
        f"  {'':22} log loss {report['log_loss']:.3f}  "
        f"ECE {report['expected_calibration_error']:.3f}  "
        f"mean confidence {report['mean_confidence']:.3f}"
    )

    # How peaked is the attention? Uniform would be 1/reads for every weight.
    uniform = 1.0 / attention.shape[1]
    concentration = {
        "uniform_weight": uniform,
        "mean_max_weight": float(attention.max(axis=1).mean()),
        "mean_top10_share": float(np.sort(attention, axis=1)[:, -10:].sum(axis=1).mean()),
        "mean_effective_reads": float(
            np.exp(-(attention * np.log(np.clip(attention, 1e-12, 1.0))).sum(axis=1)).mean()
        ),
    }
    results["attention_concentration"] = concentration
    print(
        f"\nattention: top read {concentration['mean_max_weight']:.4f} "
        f"(uniform {uniform:.4f}), top 10 reads hold "
        f"{concentration['mean_top10_share']:.1%}, effective reads "
        f"{concentration['mean_effective_reads']:.0f} of {attention.shape[1]}"
    )

    np.save(args.attention_out, attention)
    (Path(args.attention_out).with_name("attention_runs.json")).write_text(json.dumps(runs))

    best = max(models, key=lambda m: m["balanced_accuracy"])
    results["summary"] = {
        "best_model": best["model"],
        "best_balanced_accuracy": best["balanced_accuracy"],
        "attention_beats_meanpool": bool(
            models[2]["balanced_accuracy"] > models[1]["balanced_accuracy"]
        ),
        "head_beats_plain_logreg": bool(
            max(models[1]["balanced_accuracy"], models[2]["balanced_accuracy"])
            > models[0]["balanced_accuracy"]
        ),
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
