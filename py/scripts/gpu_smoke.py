"""Verify PyTorch sees the GPU, supports its compute capability, and runs bf16 matmul."""

import sys

import torch


def main() -> int:
    print(f"torch              {torch.__version__}")
    print(f"built for CUDA     {torch.version.cuda}")
    print(f"cuda.is_available  {torch.cuda.is_available()}")
    if not torch.cuda.is_available():
        print("FAIL: no CUDA device visible to PyTorch")
        return 1

    cap = torch.cuda.get_device_capability(0)
    arch_list = torch.cuda.get_arch_list()
    props = torch.cuda.get_device_properties(0)
    print(f"device             {props.name}")
    print(f"compute capability sm_{cap[0]}{cap[1]}")
    print(f"VRAM               {props.total_memory / 1024**3:.1f} GiB")
    print(f"arch list          {arch_list}")
    if f"sm_{cap[0]}{cap[1]}" not in arch_list:
        print(f"FAIL: wheel has no kernels for sm_{cap[0]}{cap[1]}")
        return 1

    print(f"bf16 supported     {torch.cuda.is_bf16_supported()}")
    a = torch.randn(4096, 4096, device="cuda", dtype=torch.bfloat16)
    b = torch.randn(4096, 4096, device="cuda", dtype=torch.bfloat16)
    c = (a @ b).float()
    torch.cuda.synchronize()
    ref = a.float() @ b.float()
    err = (c - ref).abs().max().item() / ref.abs().max().item()
    print(f"bf16 matmul        ok, relative max error {err:.2e}")
    print(f"peak VRAM          {torch.cuda.max_memory_allocated() / 1024**3:.2f} GiB")
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
