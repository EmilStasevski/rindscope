#!/usr/bin/env python3
"""Milestone 5b: does LoRA fine-tuning close the gap the frozen encoder left?

The frozen DNABERT-S encoder reached 0.418 balanced accuracy against 0.582 for k-mer counting
(`docs/results.md`). This script tests the obvious next move: train the encoder too, with LoRA.

Protocol differs from milestones 4 and 5 **on purpose, and the difference is the point**:
leave-one-PDO-out means 44 folds, and one fold of end-to-end fine-tuning costs minutes, so 44 of
them is hours. Instead this uses a **single stratified group split**, and scores the k-mer
baseline on that same split so the comparison is still like for like. The test set is small, so
the result is indicative, not a replacement for the 44-fold numbers.

Memory is kept inside 16 GB by three things: LoRA (only adapters carry gradients), encoding a bag
in chunks, and gradient checkpointing on each chunk.

    .venv-lm/bin/python scripts/train_lora_mil.py --epochs 8
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import torch
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, classification_report, f1_score
from sklearn.model_selection import StratifiedGroupKFold
from torch import nn
from torch.utils.checkpoint import checkpoint

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rindscope.features import (  # noqa: E402
    load_profiles,
    normalise,
    prune_rare_bins,
    save_json,
)
from rindscope.labels import load_labels  # noqa: E402
from rindscope.mil import GatedAttentionPooling  # noqa: E402

PINNED_REVISION = "00e47f96cdea35e4b6f5df89e5419cbe47d490c6"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


class LoRABagClassifier(nn.Module):
    """DNABERT-S with LoRA adapters, mean-pooled per read, gated-attention-pooled per bag."""

    def __init__(self, backbone: nn.Module, hidden_size: int, n_classes: int, chunk: int = 32):
        super().__init__()
        self.backbone = backbone
        self.chunk = chunk
        self.projection = nn.Sequential(nn.Linear(hidden_size, 256), nn.GELU(), nn.Dropout(0.3))
        self.pool = GatedAttentionPooling(256, 256)
        self.classifier = nn.Linear(256, n_classes)

    def encode_reads(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        """Mean-pooled token states per read, in chunks with gradient checkpointing."""
        outputs = []
        for start in range(0, input_ids.shape[0], self.chunk):
            ids = input_ids[start : start + self.chunk]
            mask = attention_mask[start : start + self.chunk]

            def run(ids=ids, mask=mask):
                out = self.backbone(input_ids=ids, attention_mask=mask)
                states = out.last_hidden_state if hasattr(out, "last_hidden_state") else out[0]
                weights = mask.unsqueeze(-1).to(states.dtype)
                return (states * weights).sum(dim=1) / weights.sum(dim=1).clamp(min=1.0)

            if self.training:
                outputs.append(checkpoint(run, use_reentrant=False))
            else:
                outputs.append(run())
        return torch.cat(outputs, dim=0)

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor, bag_sizes: list[int]):
        reads = self.encode_reads(input_ids, attention_mask)
        projected = self.projection(reads)
        logits = []
        attentions = []
        offset = 0
        for size in bag_sizes:
            bag = projected[offset : offset + size].unsqueeze(0)
            pooled, attention = self.pool(bag)
            logits.append(self.classifier(pooled))
            attentions.append(attention.squeeze(0))
            offset += size
        return torch.cat(logits, dim=0), attentions


def build_model(device: str, n_classes: int, lora_rank: int, chunk: int):
    """Load the pinned checkpoint, disable its stale Triton kernel, attach LoRA."""
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModel, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        "zhihan1996/DNABERT-S", revision=PINNED_REVISION, trust_remote_code=True
    )
    backbone = AutoModel.from_pretrained(
        "zhihan1996/DNABERT-S", revision=PINNED_REVISION, trust_remote_code=True
    )

    module = sys.modules.get(type(backbone).__module__)
    if module is not None and getattr(module, "flash_attn_qkvpacked_func", None) is not None:
        module.flash_attn_qkvpacked_func = None
        print("  Triton flash-attention disabled; using the checkpoint's PyTorch attention")

    hidden = backbone.config.hidden_size
    # Wqkv is MosaicBERT's packed query/key/value projection; `dense` is the attention output.
    config = LoraConfig(
        r=lora_rank,
        lora_alpha=2 * lora_rank,
        lora_dropout=0.1,
        bias="none",
        target_modules=["Wqkv", "dense"],
    )
    backbone = get_peft_model(backbone, config)
    model = LoRABagClassifier(backbone, hidden, n_classes, chunk=chunk).to(device)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    print(f"  {trainable / 1e6:.2f}M trainable of {total / 1e6:.1f}M ({trainable / total:.2%})")
    return tokenizer, model, trainable, total


def kmer_baseline_on_split(
    profiles_path: Path,
    labels_path: Path,
    runs: list[str],
    train_idx: np.ndarray,
    test_idx: np.ndarray,
    classes: list[str],
    y: np.ndarray,
) -> dict:
    """The k-mer model scored on exactly this split, so the comparison is honest."""
    profiles = load_profiles(profiles_path)
    matrix = profiles.select(runs)
    pruned, _ = prune_rare_bins(matrix, min_samples=5)
    features = normalise(pruned, "log1p_relative")
    model = LogisticRegression(max_iter=4000, class_weight="balanced")
    model.fit(features[train_idx], y[train_idx])
    predictions = model.predict(features[test_idx])
    return {
        "model": "kmer_logreg_same_split",
        "balanced_accuracy": float(balanced_accuracy_score(y[test_idx], predictions)),
        "macro_f1": float(f1_score(y[test_idx], predictions, average="macro")),
    }


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--bags", default=str(repo_root() / "data" / "bags" / "bags2048.parquet"))
    p.add_argument("--labels", default=str(repo_root() / "data" / "raw" / "labels.tsv"))
    p.add_argument(
        "--profiles", default=str(repo_root() / "data" / "profiles" / "profiles_k21_b20.parquet")
    )
    p.add_argument("--out", default=str(repo_root() / "docs" / "lora_results.json"))
    p.add_argument("--epochs", type=int, default=8)
    p.add_argument("--train-bag", type=int, default=192, help="reads sampled per bag per epoch")
    p.add_argument("--eval-bag", type=int, default=512, help="reads per bag at evaluation")
    p.add_argument("--bags-per-step", type=int, default=2)
    p.add_argument("--chunk", type=int, default=32, help="reads encoded per forward chunk")
    p.add_argument("--max-length", type=int, default=128)
    p.add_argument("--lora-rank", type=int, default=8)
    p.add_argument("--learning-rate", type=float, default=2e-4)
    p.add_argument("--head-learning-rate", type=float, default=1e-3)
    p.add_argument("--seed", type=int, default=20261224)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    args = p.parse_args()

    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)

    table = pq.read_table(args.bags)
    read_runs = table.column("run_accession").to_pylist()
    sequences = table.column("sequence").to_pylist()
    samples = {s.run_accession: s for s in load_labels(args.labels)}

    by_run: dict[str, list[str]] = {}
    for run, seq in zip(read_runs, sequences, strict=True):
        if run in samples:
            by_run.setdefault(run, []).append(seq)
    runs = sorted(by_run)
    classes = sorted({samples[r].family for r in runs})
    y = np.array([classes.index(samples[r].family) for r in runs])
    groups = np.array([samples[r].pdo_id for r in runs])
    print(f"{len(runs)} bags, {len(classes)} classes, {len(set(groups))} PDO groups")

    splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=args.seed)
    train_idx, test_idx = next(iter(splitter.split(np.zeros(len(runs)), y, groups)))
    train_groups = {groups[i] for i in train_idx}
    test_groups = {groups[i] for i in test_idx}
    assert not (train_groups & test_groups), "a PDO must not appear on both sides"
    print(
        f"split: {len(train_idx)} train bags ({len(train_groups)} PDOs), "
        f"{len(test_idx)} test bags ({len(test_groups)} PDOs)"
    )

    print("\nk-mer baseline on this exact split:")
    kmer = kmer_baseline_on_split(
        Path(args.profiles), Path(args.labels), runs, train_idx, test_idx, classes, y
    )
    print(f"  balanced acc {kmer['balanced_accuracy']:.3f}  macro F1 {kmer['macro_f1']:.3f}")

    print(f"\nloading DNABERT-S on {args.device} with LoRA rank {args.lora_rank}")
    tokenizer, model, trainable, total = build_model(
        args.device, len(classes), args.lora_rank, args.chunk
    )

    head_params = [p for n, p in model.named_parameters() if not n.startswith("backbone")]
    lora_params = [
        p for n, p in model.named_parameters() if n.startswith("backbone") and p.requires_grad
    ]
    optimiser = torch.optim.AdamW(
        [
            {"params": lora_params, "lr": args.learning_rate},
            {"params": head_params, "lr": args.head_learning_rate},
        ],
        weight_decay=0.01,
    )
    counts = np.bincount(y[train_idx], minlength=len(classes)).astype(float)
    weights = np.where(counts > 0, counts.sum() / (len(classes) * np.maximum(counts, 1)), 1.0)
    loss_fn = nn.CrossEntropyLoss(
        weight=torch.tensor(weights, dtype=torch.float32, device=args.device)
    )

    def encode(batch_sequences: list[str]):
        encoded = tokenizer(
            batch_sequences,
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=args.max_length,
        )
        return encoded["input_ids"].to(args.device), encoded["attention_mask"].to(args.device)

    if args.device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    started = time.perf_counter()
    history = []

    for epoch in range(1, args.epochs + 1):
        model.train()
        order = rng.permutation(train_idx)
        epoch_loss = 0.0
        steps = 0
        for start in range(0, len(order), args.bags_per_step):
            batch = order[start : start + args.bags_per_step]
            if len(batch) == 0:
                continue
            bag_sequences: list[str] = []
            bag_sizes: list[int] = []
            for i in batch:
                reads = by_run[runs[i]]
                picked = rng.choice(len(reads), size=min(args.train_bag, len(reads)), replace=False)
                bag_sequences.extend(reads[j] for j in picked)
                bag_sizes.append(len(picked))
            ids, mask = encode(bag_sequences)
            optimiser.zero_grad(set_to_none=True)
            logits, _ = model(ids, mask, bag_sizes)
            loss = loss_fn(logits, torch.tensor(y[batch], device=args.device))
            loss.backward()
            torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
            optimiser.step()
            epoch_loss += float(loss.detach())
            steps += 1
        mean_loss = epoch_loss / max(steps, 1)
        history.append({"epoch": epoch, "train_loss": mean_loss})
        print(
            f"  epoch {epoch}/{args.epochs}: loss {mean_loss:.4f} "
            f"({time.perf_counter() - started:.0f}s)"
        )

    print("\nevaluating on held-out PDOs")
    model.eval()
    predictions = np.zeros(len(test_idx), dtype=int)
    probabilities = np.zeros((len(test_idx), len(classes)))
    with torch.inference_mode():
        for position, i in enumerate(test_idx):
            reads = by_run[runs[i]][: args.eval_bag]
            ids, mask = encode(reads)
            logits, _ = model(ids, mask, [len(reads)])
            probability = torch.softmax(logits.float(), dim=1).cpu().numpy()[0]
            probabilities[position] = probability
            predictions[position] = int(probability.argmax())

    elapsed = time.perf_counter() - started
    truth = y[test_idx]
    report = {
        "model": "lora_attention_mil",
        "balanced_accuracy": float(balanced_accuracy_score(truth, predictions)),
        "accuracy": float((predictions == truth).mean()),
        "macro_f1": float(f1_score(truth, predictions, average="macro")),
        "per_class": classification_report(
            truth,
            predictions,
            labels=range(len(classes)),
            target_names=classes,
            output_dict=True,
            zero_division=0,
        ),
        "seconds": round(elapsed, 1),
        "trainable_parameters": int(trainable),
        "total_parameters": int(total),
    }
    if args.device == "cuda":
        report["peak_vram_gib"] = round(torch.cuda.max_memory_allocated() / 1024**3, 2)

    print(
        f"  lora_attention_mil  balanced acc {report['balanced_accuracy']:.3f}  "
        f"macro F1 {report['macro_f1']:.3f}"
    )
    print(f"  peak VRAM {report.get('peak_vram_gib', 0):.2f} GiB, {elapsed / 60:.1f} min")

    save_json(
        args.out,
        {
            "protocol": (
                "single stratified group split, not the 44-fold protocol of milestones 4-5"
            ),
            "split": {
                "train_bags": int(len(train_idx)),
                "test_bags": int(len(test_idx)),
                "train_pdos": sorted(train_groups),
                "test_pdos": sorted(test_groups),
            },
            "training": vars(args) | {"history": history},
            "models": [kmer, report],
            "verdict": {
                "lora_beats_kmer_on_this_split": bool(
                    report["balanced_accuracy"] > kmer["balanced_accuracy"]
                ),
                "note": "One small test set. Treat as indicative, not as a 44-fold result.",
            },
        },
    )
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
