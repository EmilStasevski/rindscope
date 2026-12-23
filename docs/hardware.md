# Verified environment

Checked on 2026-12-24 on the development machine. Re-run the commands before trusting these.

## GPU

| Item | Value | How checked |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 5060 Ti, 15.5 GiB usable VRAM | `nvidia-smi` |
| Compute capability | sm_120 (Blackwell) | `torch.cuda.get_device_capability` |
| Driver | 580.196.07 | `nvidia-smi` |
| Driver CUDA | 13.0 | `nvidia-smi` |
| CUDA toolkit (`nvcc`) | **not installed** | `nvcc --version` -> not found |
| Docker NVIDIA runtime | present (`nvidia` runtime registered) | `docker info` |

## Host

| Item | Value |
| --- | --- |
| System RAM | 31 GiB (CLAUDE.md assumed 16 GiB; the 8 GiB RSS budget is kept anyway) |
| Free disk on `/` | 131 GiB of 937 GiB |
| OS | Linux 6.17.0-1023-oem |

## Toolchains

| Tool | Version |
| --- | --- |
| rustc / cargo | 1.99.1 |
| go | 1.27.5 |
| node / npm | 20.20.2 / 10.8.2 |
| uv | 0.12.21 |
| python | 3.13.13 |
| docker | 29.10.2 |
| pre-commit | 4.7.0 |

## PyTorch on sm_120

`py/scripts/gpu_smoke.py` passes with **torch 2.16.0+cu132** (installed from PyPI):

```
arch list    ['sm_75', 'sm_80', 'sm_86', 'sm_90', 'sm_100', 'sm_120']
bf16         supported; 4096x4096 bf16 matmul, relative max error 2.66e-03
peak VRAM    0.34 GiB
```

Notes worth keeping:

- The wheel is built against CUDA 13.2 while the driver reports 13.0. That works through CUDA
  minor-version compatibility, and the smoke test confirms it rather than assuming it. If a later
  library breaks on this mismatch, the fallback is the `cu130` channel
  (`--index-url https://download.pytorch.org/whl/cu130`, torch 2.14.1), which matches the driver
  exactly.
- No `nvcc`. Not needed yet. The Rust `gpu` feature (milestone 6) and any custom kernel will need
  the CUDA toolkit installed; that is a separate, consented install.
- TensorRT and `onnxruntime-gpu` sm_120 support is **unverified** and must be checked before
  milestone 7 promises a TensorRT execution provider.
