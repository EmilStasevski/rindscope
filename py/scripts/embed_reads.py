#!/usr/bin/env python3
"""Embed every read of every bag with a frozen pretrained genomic language model.

Measure the cheap thing first. A frozen encoder plus a small attention head answers "does a genomic
LM see anything a k-mer profile does not" for a few minutes of GPU time, before spending an hour on
LoRA fine-tuning. The embeddings are cached so the head can be retrained in seconds.

The model is loaded from a **pinned commit**, not from `main`. These checkpoints ship custom
modelling code that `trust_remote_code=True` executes locally, so the exact revision is recorded in
`docs/MODELS.md` and asserted here; an unpinned load would silently run different code tomorrow.

    python scripts/embed_reads.py --model zhihan1996/DNABERT-S
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import torch

# Pinned revisions, recorded in docs/MODELS.md. Resolved on 2026-12-24.
PINNED_REVISIONS = {
    "zhihan1996/DNABERT-S": "00e47f96cdea35e4b6f5df89e5419cbe47d490c6",
    "LongSafari/hyenadna-small-32k-seqlen-hf": "8fe770c78eb13fe33bf81501612faeddf4d6f331",
}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_backbone(model_name: str, revision: str | None, device: str, dtype: torch.dtype):
    """Load tokenizer and backbone at a pinned revision."""
    from transformers import AutoModel, AutoTokenizer

    if revision is None:
        revision = PINNED_REVISIONS.get(model_name)
    if revision is None:
        raise SystemExit(
            f"{model_name} has no pinned revision. Add its commit SHA to PINNED_REVISIONS and to "
            "docs/MODELS.md, or pass --revision explicitly. Loading hub code from a moving ref "
            "makes the run unreproducible."
        )

    tokenizer = AutoTokenizer.from_pretrained(model_name, revision=revision, trust_remote_code=True)
    model = AutoModel.from_pretrained(
        model_name, revision=revision, trust_remote_code=True, dtype=dtype
    )
    disable_stale_triton_kernels(model)
    model.eval().to(device)
    return tokenizer, model, revision


def disable_stale_triton_kernels(model) -> bool:
    """Fall back to the checkpoint's own PyTorch attention when its Triton kernel is too old.

    DNABERT-S ships a 2023-era Triton flash-attention that calls `tl.dot(trans_b=...)`, removed in
    Triton 3. Its `bert_layers.py` already falls back to a plain PyTorch attention whenever
    `flash_attn_qkvpacked_func` is None, so clearing that global takes the supported path instead
    of patching the kernel. Mathematically the same attention, slower.
    """
    module = sys.modules.get(type(model).__module__)
    if module is not None and getattr(module, "flash_attn_qkvpacked_func", None) is not None:
        module.flash_attn_qkvpacked_func = None
        print("  Triton flash-attention disabled; using the checkpoint's PyTorch attention")
        return True
    return False


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--bags", default=str(repo_root() / "data" / "bags" / "bags.parquet"))
    p.add_argument("--out-dir", default=str(repo_root() / "data" / "embeddings"))
    p.add_argument("--model", default="zhihan1996/DNABERT-S")
    p.add_argument("--revision", default=None, help="commit SHA; defaults to the pinned one")
    p.add_argument("--batch-size", type=int, default=128, help="reads per forward pass")
    p.add_argument("--max-length", type=int, default=128, help="tokens per read")
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument(
        "--dtype",
        default="float32",
        choices=["float32", "bfloat16"],
        help="float32 by default: DNABERT-S's PyTorch attention fallback builds its ALiBi bias in "
        "float32 and mixing it with bf16 activations raises. 117M parameters fit comfortably in "
        "fp32 for inference, so there is nothing to gain from forcing bf16 here.",
    )
    args = p.parse_args()

    table = pq.read_table(args.bags)
    runs = table.column("run_accession").to_pylist()
    sequences = table.column("sequence").to_pylist()
    print(f"{len(sequences)} reads from {len(set(runs))} runs")

    dtype = getattr(torch, args.dtype) if args.device == "cuda" else torch.float32
    print(f"loading {args.model} on {args.device} in {dtype}")
    tokenizer, model, revision = load_backbone(args.model, args.revision, args.device, dtype)
    hidden = int(getattr(model.config, "hidden_size", getattr(model.config, "d_model", 0)))
    params = sum(p.numel() for p in model.parameters())
    print(f"  revision {revision}, {params / 1e6:.1f}M parameters, hidden size {hidden}")

    if args.device == "cuda":
        torch.cuda.reset_peak_memory_stats()

    embeddings = np.zeros((len(sequences), hidden), dtype=np.float32)
    started = time.perf_counter()
    with torch.inference_mode():
        for start in range(0, len(sequences), args.batch_size):
            batch = sequences[start : start + args.batch_size]
            encoded = tokenizer(
                batch,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=args.max_length,
            ).to(args.device)
            output = model(**encoded)
            states = output.last_hidden_state if hasattr(output, "last_hidden_state") else output[0]
            mask = encoded["attention_mask"].unsqueeze(-1).to(states.dtype)
            pooled = (states * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1.0)
            embeddings[start : start + len(batch)] = pooled.float().cpu().numpy()
            done = start + len(batch)
            if done % (args.batch_size * 40) == 0 or done == len(sequences):
                rate = done / (time.perf_counter() - started)
                print(f"  {done}/{len(sequences)} reads ({rate:.0f} reads/s)")

    elapsed = time.perf_counter() - started
    peak_vram = torch.cuda.max_memory_allocated() / 1024**3 if args.device == "cuda" else 0.0

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    np.save(out_dir / "read_embeddings.npy", embeddings)
    (out_dir / "read_runs.json").write_text(json.dumps(runs))
    meta = {
        "model": args.model,
        "revision": revision,
        "parameters": params,
        "hidden_size": hidden,
        "reads": len(sequences),
        "runs": len(set(runs)),
        "max_length": args.max_length,
        "batch_size": args.batch_size,
        "dtype": str(dtype),
        "device": args.device,
        "seconds": round(elapsed, 1),
        "reads_per_second": round(len(sequences) / elapsed, 1),
        "peak_vram_gib": round(peak_vram, 2),
    }
    (out_dir / "embedding_meta.json").write_text(json.dumps(meta, indent=2) + "\n")

    print(f"\nwrote {embeddings.shape} embeddings to {out_dir}")
    print(
        f"  {elapsed:.1f}s at {len(sequences) / elapsed:.0f} reads/s, peak VRAM {peak_vram:.2f} GiB"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
