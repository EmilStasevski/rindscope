# Pretrained models

Checked against the Hugging Face API on 2026-12-24. **None downloaded or used yet.** Parameter
counts come from the `safetensors` metadata where the repo exposes it; "--" means the repo does
not, and it must be measured after download.

| Model | Params | Licence (card) | Context | Fit for 16S reads (~400-460 bp) | Verdict |
| --- | ---: | --- | --- | --- | --- |
| `zhihan1996/DNABERT-S` | -- | apache-2.0 | 512 BPE tokens (~3 kb) | good; trained for metagenome/species discrimination, which is close to this task | **first choice** |
| `zhihan1996/DNABERT-2-117M` | ~117 M | **none declared** | 512 BPE tokens | good | only if a licence is confirmed in the repo; otherwise excluded |
| `InstaDeepAI/nucleotide-transformer-v2-100m-multi-species` | 97.9 M | **cc-by-nc-sa-4.0** | 2 048 tokens (12 kb) | good | non-commercial and share-alike. Usable for a portfolio, not for anything commercial. Flag it loudly if used |
| `InstaDeepAI/nucleotide-transformer-v2-250m-multi-species` | -- | cc-by-nc-sa-4.0 | 2 048 tokens | good | same restriction, 2.5x the cost |
| `LongSafari/hyenadna-medium-450k-seqlen-hf` | 28.2 M | bsd-3-clause | 450 kb | oversized context for a single read; cheap to fine-tune | permissive fallback, and a candidate for whole-sample context |
| `kuleshov-group/caduceus-ps_seqlen-131k_d_model-256_n_layer-16` | 7.7 M | apache-2.0 | 131 kb | tiny; a baseline more than a backbone | cheap control |
| `togethercomputer/evo-1-8k-base` | 6.45 B | apache-2.0 | 8 kb | too large for LoRA on 15.5 GiB alongside a MIL head | excluded on VRAM |
| `arcinstitute/evo2_1b_base` | -- | apache-2.0 | long | possible, needs measurement | stretch option |

## Decisions pending

1. Confirm the DNABERT-2 weight licence, or drop it.
2. Decide whether the non-commercial Nucleotide Transformer licence is acceptable for this
   portfolio. If it is used, the README must say so plainly.
3. Measure real VRAM for the chosen backbone with LoRA + bf16 + a MIL head over a bag of reads,
   and record it in `docs/results.md`. Nothing here is a VRAM claim yet.
