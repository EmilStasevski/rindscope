"""Toolchain smoke tests. GPU-dependent checks live in scripts/gpu_smoke.py."""

import pytest

import rindscope


def test_package_imports():
    assert rindscope is not None


@pytest.mark.gpu
def test_bf16_matmul_on_gpu():
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("no CUDA device")
    a = torch.randn(512, 512, device="cuda", dtype=torch.bfloat16)
    out = a @ a
    assert out.shape == (512, 512)
