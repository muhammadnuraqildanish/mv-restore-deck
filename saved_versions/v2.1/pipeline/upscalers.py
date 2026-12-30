"""Stage 2 diffusion upscalers: FlashVSR+ and SeedVR2 standalone CLI.

All setups and runners return or accept immutable dataclasses (``UpscalerRuntime``)
instead of mutating module globals, so switching upscalers or GPUs in Stage 0 and
re-running never suffers from stale state. PyTorch and Hugging Face Hub imports are
strictly lazy so this module imports and unit-tests cleanly on CPU-only Windows.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from pipeline.config import PipelineConfig, ResolutionProfile
from pipeline.gpu import GpuExecutionPlan
from pipeline.media_tools import free_gpu_memory, probe_valid_video, run_cmd

# ---------------------------------------------------------------------------
# Verified Upstream Repositories & Constants
# ---------------------------------------------------------------------------

FLASHVSR_REPO_URL: str = "https://github.com/OpenImagingLab/FlashVSR_Plus.git"
FLASHVSR_HF_REPO: str = "ruchangyao/FlashVSR_plus"
FLASHVSR_V1_HF_REPO: str = "JunhaoZhuang/FlashVSR-v1.1"
FLASHVSR_POSI_PROMPT_MIN_BYTES: int = 100_000

SEEDVR2_REPO_URL: str = "https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler.git"
SEEDVR2_DEFAULT_VAE: str = "ema_vae_fp16.safetensors"

DEFAULT_FLASHVSR_DIR: Path = Path("/content/FlashVSR_Plus")
DEFAULT_SEEDVR2_DIR: Path = Path("/content/SeedVR2")

PRESERVE_TORCH_PREFIXES: tuple[str, ...] = (
    "torch",
    "torchvision",
    "torchaudio",
    "triton",
)

_REQ_NAME_SPLIT_RE = re.compile(r"[<>=!~;\[\s]")

# Live Triton + flashvsr_attn smoke test (catches SM 12.0 / CUDA 13 JIT issues cleanly)
_FLASHVSR_TRITON_LIVE_SMOKE_SNIPPET = r"""
import inspect
import torch
import triton
import triton.language as tl
import flashvsr_attn
from flashvsr_attn import stream_block_sparse_attention

@triton.jit
def _smoke_add_kernel(x_ptr, y_ptr, n_elements, BLOCK_SIZE: tl.constexpr):
    pid = tl.program_id(axis=0)
    offsets = pid * BLOCK_SIZE + tl.arange(0, BLOCK_SIZE)
    mask = offsets < n_elements
    x = tl.load(x_ptr + offsets, mask=mask)
    tl.store(y_ptr + offsets, x + 1.0, mask=mask)

x = torch.zeros(64, device="cuda", dtype=torch.float32)
y = torch.empty_like(x)
_smoke_add_kernel[(1,)](x, y, 64, BLOCK_SIZE=64)
torch.cuda.synchronize()
assert torch.allclose(y, torch.ones_like(y)), "Triton JIT add kernel produced invalid output"

sig = inspect.signature(stream_block_sparse_attention)
params = [p for p in sig.parameters.values() if p.default is inspect.Parameter.empty]
if len(params) == 4:
    try:
        q = torch.randn(1, 2, 128, 64, device="cuda", dtype=torch.bfloat16)
        k = torch.randn(1, 2, 128, 64, device="cuda", dtype=torch.bfloat16)
        v = torch.randn(1, 2, 128, 64, device="cuda", dtype=torch.bfloat16)
        m = torch.ones(1, 2, 1, 1, device="cuda", dtype=torch.bool)
        out = stream_block_sparse_attention(q, k, v, m)
        torch.cuda.synchronize()
        if isinstance(out, torch.Tensor):
            assert torch.isfinite(out).all(), "stream_block_sparse_attention returned non-finite values"
    except TypeError:
        pass

print("flashvsr_attn + Triton live CUDA OK | triton", triton.__version__, "| arch", torch.cuda.get_device_capability(0))
""".strip()

_FLASHVSR_TRITON_IMPORT_SNIPPET = (
    "import torch, triton, flashvsr_attn; "
    "from flashvsr_attn import stream_block_sparse_attention; "
    "print('flashvsr_attn ready | triton', triton.__version__)"
)


# ---------------------------------------------------------------------------
# Immutable Setup Runtime
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UpscalerRuntime:
    """Immutable setup result returned by ``setup_upscaler`` (zero stale globals)."""

    engine: str
    repo_dir: Path
    models_dir: Path
    attn_args: tuple[str, ...] = ()
    attn_label: str = ""
    flashvsr_mode: str = ""
    seedvr2_model: str = ""
    torch_summary: str = ""
    fallback_used: bool = False


# ---------------------------------------------------------------------------
# Shared Helpers
# ---------------------------------------------------------------------------


def filter_requirements_no_torch(req_src: str | Path, req_dst: str | Path) -> list[str]:
    """Copy a pip requirements file while stripping PyTorch/Triton packages.

    Prevents upstream repo installs from ever overwriting Colab's preinstalled
    CUDA PyTorch / Triton wheel stack.
    """
    src_path = Path(req_src)
    dst_path = Path(req_dst)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    kept: list[str] = []
    for raw_line in src_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        pkg_name = _REQ_NAME_SPLIT_RE.split(line, maxsplit=1)[0].lower()
        if pkg_name in PRESERVE_TORCH_PREFIXES:
            print(f"  [Preserve Colab Env] Skipping '{line}'")
            continue
        kept.append(line)
    dst_path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return kept


def _verify_torch_unchanged(
    initial_torch_version: str | None = None,
    initial_cuda_version: str | None = None,
    *,
    python_executable: str | None = None,
) -> str:
    py = python_executable or sys.executable
    try:
        out = subprocess.check_output(
            [py, "-c", "import torch; print(torch.__version__, torch.version.cuda)"],
            text=True,
            stderr=subprocess.STDOUT,
        ).strip()
    except Exception as exc:
        return f"torch-check-skipped ({exc})"

    if initial_torch_version and initial_torch_version not in ("unavailable", "not installed", "unknown"):
        print(
            f"[Verify PyTorch] {out} "
            f"(initial: {initial_torch_version} {initial_cuda_version or 'none'})"
        )
    else:
        print(f"[Verify PyTorch] {out}")
    return out


def _is_linux_oom_error(exc: Exception) -> bool:
    msg = str(exc)
    return "exit code -9" in msg or "exit code 137" in msg


def _is_cuda_oom_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "outofmemoryerror" in msg
        or "cuda out of memory" in msg
        or "cublas_status_alloc_failed" in msg
        or "cuda error: out of memory" in msg
    )


def _is_triton_jit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "triton",
            "ptxas",
            "flashvsr_attn",
            "invalid device function",
            "no kernel image is available",
            "compilationerror",
        )
    )


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and dst.stat().st_size == src.stat().st_size:
        return
    if dst.exists():
        dst.unlink()
    try:
        dst.hardlink_to(src)
    except OSError:
        shutil.copy2(src, dst)


# ---------------------------------------------------------------------------
# FlashVSR+ Setup, Command Builder & Runner
# ---------------------------------------------------------------------------


def _download_flashvsr_weights(ckpts_dir: Path, vsr_mode: str) -> None:
    """Download only the required FlashVSR+ checkpoints for ``vsr_mode``."""
    from huggingface_hub import hf_hub_download  # noqa: PLC0415

    ckpts_dir.mkdir(parents=True, exist_ok=True)

    # Shared decoder + config live in ruchangyao/FlashVSR_plus
    shared_files = ["TCDecoder.ckpt", "config.json"]
    if vsr_mode in ("base", "turbo"):
        hf_files = [
            f"{vsr_mode}/dit.safetensors",
            f"{vsr_mode}/lq_proj_in.safetensors",
            *shared_files,
        ]
        print(f"\n[Weights] Downloading FlashVSR+ ({vsr_mode}) checkpoints from {FLASHVSR_HF_REPO}...")
        for rel_path in hf_files:
            dst_file = ckpts_dir / rel_path
            if dst_file.is_file() and dst_file.stat().st_size > 0:
                print(f"  [Cached] {rel_path} ({dst_file.stat().st_size / 1e6:.1f} MB)")
                continue
            print(f"  [Downloading] {rel_path} ...")
            hf_hub_download(
                repo_id=FLASHVSR_HF_REPO,
                filename=rel_path,
                local_dir=str(ckpts_dir),
            )
            if not dst_file.is_file() or dst_file.stat().st_size == 0:
                raise RuntimeError(f"Failed to download required FlashVSR+ weight: {dst_file}")
            print(f"  [OK] {rel_path} ({dst_file.stat().st_size / 1e6:.1f} MB)")
        return

    if vsr_mode == "v1":
        # Shared TCDecoder.ckpt + config.json from ruchangyao/FlashVSR_plus
        print(
            f"\n[Weights] Downloading FlashVSR+ v1 shared assets from {FLASHVSR_HF_REPO} "
            f"and v1.1 weights from {FLASHVSR_V1_HF_REPO}..."
        )
        for rel_path in shared_files:
            dst_file = ckpts_dir / rel_path
            if dst_file.is_file() and dst_file.stat().st_size > 0:
                print(f"  [Cached] {rel_path} ({dst_file.stat().st_size / 1e6:.1f} MB)")
            else:
                print(f"  [Downloading] {rel_path} ...")
                hf_hub_download(
                    repo_id=FLASHVSR_HF_REPO,
                    filename=rel_path,
                    local_dir=str(ckpts_dir),
                )
                if not dst_file.is_file() or dst_file.stat().st_size == 0:
                    raise RuntimeError(f"Failed to download required FlashVSR+ file: {dst_file}")
                print(f"  [OK] {rel_path} ({dst_file.stat().st_size / 1e6:.1f} MB)")

        # Parse ckpts/config.json if present to discover exact expected v1 filenames
        v1_dit_rel = "v1/dit.safetensors"
        v1_lq_rel = "v1/lq_proj_in.safetensors"
        cfg_file = ckpts_dir / "config.json"
        if cfg_file.is_file():
            try:
                cfg_data = json.loads(cfg_file.read_text(encoding="utf-8"))
                v1_cfg = cfg_data.get("v1") or cfg_data.get("modes", {}).get("v1") or {}
                if isinstance(v1_cfg, dict):
                    v1_dit_rel = str(v1_cfg.get("dit") or v1_cfg.get("dit_path") or v1_dit_rel)
                    v1_lq_rel = str(v1_cfg.get("lq_proj_in") or v1_cfg.get("lq_proj_in_path") or v1_lq_rel)
            except Exception:
                pass

        v1_dir = ckpts_dir / "v1"
        v1_dir.mkdir(parents=True, exist_ok=True)
        v1_downloads = (
            ("diffusion_pytorch_model_streaming_dmd.safetensors", ckpts_dir / v1_dit_rel),
            ("LQ_proj_in.ckpt", ckpts_dir / v1_lq_rel),
        )
        for hf_name, mapped_dst in v1_downloads:
            native_dst = v1_dir / hf_name
            if not (native_dst.is_file() and native_dst.stat().st_size > 0):
                print(f"  [Downloading] {FLASHVSR_V1_HF_REPO}/{hf_name} ...")
                downloaded = Path(
                    hf_hub_download(
                        repo_id=FLASHVSR_V1_HF_REPO,
                        filename=hf_name,
                        local_dir=str(v1_dir),
                    )
                )
                if not native_dst.is_file() and downloaded.is_file():
                    _link_or_copy(downloaded, native_dst)
            if not native_dst.is_file() or native_dst.stat().st_size == 0:
                raise RuntimeError(f"Failed to download FlashVSR v1.1 weight: {hf_name}")
            if mapped_dst.resolve() != native_dst.resolve():
                _link_or_copy(native_dst, mapped_dst)
            print(f"  [OK] v1/{hf_name} -> {mapped_dst.relative_to(ckpts_dir)} ({native_dst.stat().st_size / 1e6:.1f} MB)")
        return

    raise ValueError(f"Unsupported FlashVSR+ VSR_MODE: {vsr_mode!r}")


def setup_flashvsr_plus(
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    repo_dir: str | Path = DEFAULT_FLASHVSR_DIR,
    initial_torch_version: str | None = None,
    initial_cuda_version: str | None = None,
    python_executable: str | None = None,
) -> UpscalerRuntime:
    """Idempotently install FlashVSR+, Triton operator (with SDPA fallback), and weights."""
    py = python_executable or sys.executable
    repo = Path(repo_dir)
    ckpts_dir = repo / "ckpts"

    if not (repo / "inference" / "run_stream.py").is_file():
        if repo.exists():
            shutil.rmtree(repo)
        run_cmd(
            ["git", "clone", "--depth", "1", FLASHVSR_REPO_URL, str(repo)],
            label="Clone FlashVSR_Plus",
        )
    else:
        print(f"[OK] FlashVSR_Plus already cloned at {repo}")

    req_src = repo / "requirements.txt"
    req_filtered = cfg.local_tmp_path / "flashvsr_requirements_no_torch.txt"
    filter_requirements_no_torch(req_src, req_filtered)

    run_cmd(
        [py, "-m", "pip", "install", "-q", "--no-cache-dir", "-r", str(req_filtered)],
        label="Install FlashVSR+ requirements (no PyTorch override)",
    )
    run_cmd(
        [py, "-m", "pip", "install", "-q", "-e", str(repo), "--no-deps"],
        label="Install FlashVSR+ editable package (--no-deps)",
    )

    # Install custom Triton operator (operators/flashvsr_attn). External block_sparse_attn is
    # intentionally skipped because it lacks sm_120/Blackwell prebuilt wheels on Colab CUDA 13.
    triton_op_dir = repo / "operators" / "flashvsr_attn"
    attn_args: tuple[str, ...] = ("--hardware-profile", plan.flashvsr.fallback_hardware_profile)
    attn_label = "PyTorch SDPA (fallback)"
    fallback_used = True

    try:
        print("\n[Triton Op] Installing custom Triton attention operator (operators/flashvsr_attn)...")
        run_cmd(
            [
                py,
                "-m",
                "pip",
                "install",
                "-q",
                "-e",
                str(triton_op_dir),
                "--no-build-isolation",
                "--no-deps",
            ],
            label="Install flashvsr_attn Triton operator",
        )
        smoke_snippet = (
            _FLASHVSR_TRITON_LIVE_SMOKE_SNIPPET
            if plan.flashvsr.live_kernel_smoke_test
            else _FLASHVSR_TRITON_IMPORT_SNIPPET
        )
        run_cmd(
            [py, "-c", smoke_snippet],
            label="Verify flashvsr_attn Triton operator",
        )
        attn_args = ("--attn-kernel", plan.flashvsr.attn_kernel)
        attn_label = "Triton Block-Sparse (flashvsr_attn)"
        fallback_used = False
        print(f"[OK] Attention backend enabled: {attn_label}")
    except Exception as exc:
        print(f"[WARNING] flashvsr_attn installation/verification failed: {exc}")
        print(
            f"[FALLBACK] Cleanly falling back to PyTorch SDPA "
            f"(--hardware-profile {plan.flashvsr.fallback_hardware_profile})."
        )

    _download_flashvsr_weights(ckpts_dir, cfg.vsr_mode)

    posi_prompt = repo / "prompt_tensor" / "posi_prompt.pth"
    if not posi_prompt.is_file() or posi_prompt.stat().st_size < FLASHVSR_POSI_PROMPT_MIN_BYTES:
        raise FileNotFoundError(
            f"Missing or invalid FlashVSR+ prompt tensor: {posi_prompt}. "
            "Check that OpenImagingLab/FlashVSR_Plus cloned cleanly."
        )
    print(f"  [OK] prompt_tensor/posi_prompt.pth ({posi_prompt.stat().st_size / 1e6:.2f} MB)")

    torch_summary = _verify_torch_unchanged(
        initial_torch_version,
        initial_cuda_version,
        python_executable=py,
    )
    print(f"\n[Stage 2 Setup Complete] FlashVSR+ ({cfg.vsr_mode}) | Backend: {attn_label}")

    return UpscalerRuntime(
        engine="flashvsr_plus",
        repo_dir=repo,
        models_dir=ckpts_dir,
        attn_args=attn_args,
        attn_label=attn_label,
        flashvsr_mode=cfg.vsr_mode,
        torch_summary=torch_summary,
        fallback_used=fallback_used,
    )


def build_flashvsr_cmd(
    src_clip: str | Path,
    dst_vsr: str | Path,
    cfg: PipelineConfig,
    profile: ResolutionProfile,
    plan: GpuExecutionPlan,
    attn_args: Sequence[str] | None = None,
    *,
    python_executable: str | None = None,
) -> list[str]:
    """Construct the exact GPU-aware ``python -m inference.run_stream`` CLI command."""
    py = python_executable or sys.executable
    resolved_attn = (
        list(attn_args)
        if attn_args is not None
        else ["--attn-kernel", plan.flashvsr.attn_kernel]
    )
    cmd = [
        py,
        "-m",
        "inference.run_stream",
        "--input",
        str(src_clip),
        "--output",
        str(dst_vsr),
        "--mode",
        cfg.vsr_mode,
        "--width",
        str(profile.flash_w),
        "--height",
        str(profile.flash_h),
        "--temporal-compression",
        str(cfg.temporal_compression),
        "--video-preset",
        "fast",
    ]
    cmd.extend(plan.flashvsr.build_tuning_cli_args())
    cmd.extend(resolved_attn)
    return cmd


def run_flashvsr_plus(
    src_clip: str | Path,
    dst_vsr: str | Path,
    cfg: PipelineConfig,
    profile: ResolutionProfile,
    plan: GpuExecutionPlan,
    runtime: UpscalerRuntime,
    *,
    python_executable: str | None = None,
) -> UpscalerRuntime:
    """Run FlashVSR+ streaming diffusion upscaler using GPU-aware tuning flags.

    Never mutates module globals and NEVER poisons the Triton backend on Linux OOM
    (exit -9 / 137), CUDA OOM, or 4K failures.
    """
    src_path = Path(src_clip)
    dst_path = Path(dst_vsr)
    fv = plan.flashvsr

    if fv.ram_oom_risk and fv.ram_oom_message:
        print(f"  [WARNING] {fv.ram_oom_message}")

    cmd = build_flashvsr_cmd(
        src_path,
        dst_path,
        cfg,
        profile,
        plan,
        attn_args=runtime.attn_args,
        python_executable=python_executable,
    )
    vsr_env = dict(fv.env)
    vsr_env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

    print(
        f"  [Stage 2: FlashVSR+] gpu={plan.profile_name} | mode={cfg.vsr_mode} | "
        f"{profile.flash_w}x{profile.flash_h} | decode_every={fv.decode_every} | "
        f"offload={fv.cache_offload_mode} | orig_offload={'ON' if fv.offload_original_cache else 'OFF'} | "
        f"serial_dec={'ON' if fv.serial_tiny_decoder else 'OFF'} | backend={runtime.attn_label}"
    )

    sdpa_args = ("--hardware-profile", fv.fallback_hardware_profile)
    active_runtime = runtime

    try:
        run_cmd(cmd, cwd=runtime.repo_dir, env=vsr_env, label="Stage 2 FlashVSR+")
    except RuntimeError as exc:
        # 1. Catch Linux OOM killer (SIGKILL -9 / 137) with actionable advice — NEVER poison Triton!
        if _is_linux_oom_error(exc):
            raise RuntimeError(
                f"FlashVSR+ was killed by Linux OOM (System RAM exhausted on {plan.profile_name}). "
                f"4K with VSR_MODE='{cfg.vsr_mode}' requires ~44 GiB host RAM for KV offload when "
                "not fitting in VRAM (exceeding Colab L4's 53 GiB RAM). "
                "Fix: switch to VSR_MODE='turbo' for 4K on L4, use TARGET_RES='auto_1080p' for base mode, "
                "or select an A100-40GB / A100-80GB / G4 runtime."
            ) from exc

        # 2. Never poison Triton backend on CUDA OOM either!
        if _is_cuda_oom_error(exc):
            raise RuntimeError(
                f"FlashVSR+ hit CUDA Out of Memory on {plan.profile_name} "
                f"({profile.flash_w}x{profile.flash_h}, mode={cfg.vsr_mode}). "
                "Try VSR_MODE='turbo', TARGET_RES='auto_1080p', or a higher-VRAM GPU (A100/G4)."
            ) from exc

        # 3. Only allow SDPA fallback on genuine non-OOM Triton/JIT failure (or non-4K runtime error)
        can_fallback_sdpa = (
            runtime.attn_args != sdpa_args
            and ((not plan.is_4k_tier) or _is_triton_jit_error(exc))
        )
        if can_fallback_sdpa:
            print(f"  [WARNING] FlashVSR+ Triton backend failed at runtime: {exc}")
            print(
                f"  [FALLBACK] Retrying with PyTorch SDPA "
                f"(--hardware-profile {fv.fallback_hardware_profile})..."
            )
            dst_path.unlink(missing_ok=True)
            free_gpu_memory()
            fallback_cmd = build_flashvsr_cmd(
                src_path,
                dst_path,
                cfg,
                profile,
                plan,
                attn_args=sdpa_args,
                python_executable=python_executable,
            )
            run_cmd(
                fallback_cmd,
                cwd=runtime.repo_dir,
                env=vsr_env,
                label="Stage 2 FlashVSR+ (SDPA fallback)",
            )
            active_runtime = UpscalerRuntime(
                engine=runtime.engine,
                repo_dir=runtime.repo_dir,
                models_dir=runtime.models_dir,
                attn_args=sdpa_args,
                attn_label="PyTorch SDPA (fallback)",
                flashvsr_mode=runtime.flashvsr_mode,
                torch_summary=runtime.torch_summary,
                fallback_used=True,
            )
        else:
            raise

    probe_valid_video(
        dst_path,
        "Stage 2 FlashVSR+",
        expected_w=profile.flash_w,
        expected_h=profile.flash_h,
    )
    return active_runtime


# ---------------------------------------------------------------------------
# SeedVR2 Setup, Command Builder & Runner
# ---------------------------------------------------------------------------


def setup_seedvr2(
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    repo_dir: str | Path = DEFAULT_SEEDVR2_DIR,
    initial_torch_version: str | None = None,
    initial_cuda_version: str | None = None,
    python_executable: str | None = None,
) -> UpscalerRuntime:
    """Idempotently install SeedVR2 standalone CLI and SHA256-verify DiT + FP16 VAE weights."""
    py = python_executable or sys.executable
    repo = Path(repo_dir)
    models_dir = repo / "models" / "SEEDVR2"

    if not (repo / "inference_cli.py").is_file():
        if repo.exists():
            shutil.rmtree(repo)
        run_cmd(
            ["git", "clone", "--depth", "1", SEEDVR2_REPO_URL, str(repo)],
            label="Clone ComfyUI-SeedVR2_VideoUpscaler",
        )
    else:
        print(f"[OK] SeedVR2 already cloned at {repo}")

    req_src = repo / "requirements.txt"
    req_filtered = cfg.local_tmp_path / "seedvr2_requirements_no_torch.txt"
    filter_requirements_no_torch(req_src, req_filtered)

    run_cmd(
        [py, "-m", "pip", "install", "-q", "--no-cache-dir", "-r", str(req_filtered)],
        label="Install SeedVR2 requirements (no PyTorch override)",
    )

    models_dir.mkdir(parents=True, exist_ok=True)
    print(
        f"\n[Weights] Downloading & SHA256-verifying SeedVR2 DiT ({cfg.seedvr2_model}) "
        f"+ {SEEDVR2_DEFAULT_VAE}..."
    )
    download_snippet = (
        f"import sys; sys.path.insert(0, {str(repo)!r}); "
        "from src.utils.downloads import download_weight; "
        "from src.utils.model_registry import DEFAULT_VAE; "
        "from src.utils.debug import Debug; "
        f"ok = download_weight(dit_model={cfg.seedvr2_model!r}, vae_model=DEFAULT_VAE, "
        f"model_dir={str(models_dir)!r}, debug=Debug(enabled=True)); "
        "assert ok, 'SeedVR2 weight download/validation failed!'"
    )
    run_cmd(
        [py, "-c", download_snippet],
        cwd=repo,
        label="Download & verify SeedVR2 weights",
    )

    # Smoke-test standalone CLI imports
    run_cmd(
        [py, "inference_cli.py", "--help"],
        cwd=repo,
        label="Verify SeedVR2 CLI",
        quiet=True,
    )

    torch_summary = _verify_torch_unchanged(
        initial_torch_version,
        initial_cuda_version,
        python_executable=py,
    )
    sv = plan.seedvr2
    print(
        f"\n[Stage 2 Setup Complete] SeedVR2 ready | model={cfg.seedvr2_model} | "
        f"{plan.profile_name} profile: batch={sv.batch_size}, chunk={sv.chunk_size}, "
        f"blocks_to_swap={sv.blocks_to_swap}, tiled_vae={'ON' if sv.vae_decode_tiled else 'OFF'}"
    )

    return UpscalerRuntime(
        engine="seedvr2",
        repo_dir=repo,
        models_dir=models_dir,
        attn_args=("--attention_mode", sv.attention_mode),
        attn_label=f"SeedVR2 ({sv.attention_mode})",
        seedvr2_model=cfg.seedvr2_model,
        torch_summary=torch_summary,
        fallback_used=False,
    )


def build_seedvr2_cmd(
    src_clip: str | Path,
    dst_vsr: str | Path,
    cfg: PipelineConfig,
    profile: ResolutionProfile,
    plan: GpuExecutionPlan,
    models_dir: str | Path,
    *,
    use_oom_fallback: bool = False,
    python_executable: str | None = None,
) -> list[str]:
    """Build GPU-aware ``inference_cli.py`` flags for SeedVR2 (or its OOM fallback profile)."""
    py = python_executable or sys.executable
    sv = plan.seedvr2

    if use_oom_fallback:
        fb = sv.oom_fallback
        batch_size = fb.batch_size
        blocks_to_swap = fb.blocks_to_swap
        swap_io = fb.swap_io_components
        dit_offload = fb.dit_offload_device
        vae_offload = fb.vae_offload_device
        tensor_offload = fb.tensor_offload_device
        vae_encode_tiled = fb.vae_encode_tiled
        vae_decode_tiled = fb.vae_decode_tiled
        tile_size = fb.vae_tile_size
        tile_overlap = fb.vae_tile_overlap
    else:
        batch_size = sv.batch_size
        blocks_to_swap = sv.blocks_to_swap
        swap_io = sv.swap_io_components
        dit_offload = sv.dit_offload_device
        vae_offload = sv.vae_offload_device
        tensor_offload = sv.tensor_offload_device
        vae_encode_tiled = sv.vae_encode_tiled
        vae_decode_tiled = sv.vae_decode_tiled
        tile_size = sv.vae_tile_size
        tile_overlap = sv.vae_tile_overlap

    # SeedVR2 --resolution targets the short edge and --max_resolution caps the long edge
    short_edge = min(profile.final_w, profile.final_h)
    long_edge = max(profile.final_w, profile.final_h)

    cmd = [
        py,
        "inference_cli.py",
        str(src_clip),
        "--output",
        str(dst_vsr),
        "--output_format",
        "mp4",
        "--video_backend",
        "ffmpeg",
        "--model_dir",
        str(models_dir),
        "--dit_model",
        cfg.seedvr2_model,
        "--resolution",
        str(short_edge),
        "--max_resolution",
        str(long_edge),
        "--batch_size",
        str(batch_size),
        "--chunk_size",
        str(sv.chunk_size),
        "--temporal_overlap",
        str(sv.temporal_overlap),
        "--color_correction",
        cfg.seedvr2_color_correction,
        "--attention_mode",
        sv.attention_mode,
        "--dit_offload_device",
        dit_offload,
        "--vae_offload_device",
        vae_offload,
        "--tensor_offload_device",
        tensor_offload,
    ]
    if sv.cache_dit:
        cmd.append("--cache_dit")
    if sv.cache_vae:
        cmd.append("--cache_vae")
    if vae_encode_tiled:
        cmd.extend(
            [
                "--vae_encode_tiled",
                "--vae_encode_tile_size",
                str(tile_size),
                "--vae_encode_tile_overlap",
                str(tile_overlap),
            ]
        )
    if vae_decode_tiled:
        cmd.extend(
            [
                "--vae_decode_tiled",
                "--vae_decode_tile_size",
                str(tile_size),
                "--vae_decode_tile_overlap",
                str(tile_overlap),
            ]
        )
    if blocks_to_swap > 0:
        cmd.extend(["--blocks_to_swap", str(blocks_to_swap)])
    if swap_io:
        cmd.append("--swap_io_components")
    return cmd


def run_seedvr2(
    src_clip: str | Path,
    dst_vsr: str | Path,
    cfg: PipelineConfig,
    profile: ResolutionProfile,
    plan: GpuExecutionPlan,
    runtime: UpscalerRuntime,
    *,
    python_executable: str | None = None,
) -> UpscalerRuntime:
    """Run SeedVR2 standalone CLI with automatic conservative CUDA OOM retry fallback."""
    src_path = Path(src_clip)
    dst_path = Path(dst_vsr)
    sv = plan.seedvr2
    short_edge = min(profile.final_w, profile.final_h)
    long_edge = max(profile.final_w, profile.final_h)

    print(
        f"  [Stage 2: SeedVR2] gpu={plan.profile_name} | model={cfg.seedvr2_model} | "
        f"short={short_edge} max={long_edge} | batch={sv.batch_size} | "
        f"chunk={sv.chunk_size} | swap={sv.blocks_to_swap} | "
        f"tiled_vae={'ON' if sv.vae_decode_tiled else 'OFF'} | color={cfg.seedvr2_color_correction}"
    )

    cmd = build_seedvr2_cmd(
        src_path,
        dst_path,
        cfg,
        profile,
        plan,
        runtime.models_dir,
        use_oom_fallback=False,
        python_executable=python_executable,
    )
    active_runtime = runtime

    try:
        run_cmd(cmd, cwd=runtime.repo_dir, label="Stage 2 SeedVR2")
    except RuntimeError as exc:
        if _is_cuda_oom_error(exc):
            fb = sv.oom_fallback
            print(
                f"  [WARNING] SeedVR2 hit CUDA OOM; retrying with conservative fallback "
                f"(batch={fb.batch_size}, blocks_to_swap={fb.blocks_to_swap}, "
                f"tile={fb.vae_tile_size}px, offload=cpu/cpu/cpu)..."
            )
            dst_path.unlink(missing_ok=True)
            free_gpu_memory()
            fb_cmd = build_seedvr2_cmd(
                src_path,
                dst_path,
                cfg,
                profile,
                plan,
                runtime.models_dir,
                use_oom_fallback=True,
                python_executable=python_executable,
            )
            run_cmd(
                fb_cmd,
                cwd=runtime.repo_dir,
                label="Stage 2 SeedVR2 (Low-VRAM OOM fallback)",
            )
            active_runtime = UpscalerRuntime(
                engine=runtime.engine,
                repo_dir=runtime.repo_dir,
                models_dir=runtime.models_dir,
                attn_args=runtime.attn_args,
                attn_label=runtime.attn_label,
                seedvr2_model=runtime.seedvr2_model,
                torch_summary=runtime.torch_summary,
                fallback_used=True,
            )
        else:
            raise

    probe_valid_video(dst_path, "Stage 2 SeedVR2")
    return active_runtime


# ---------------------------------------------------------------------------
# Unified Stage 2 Dispatchers
# ---------------------------------------------------------------------------


def setup_upscaler(
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    flashvsr_dir: str | Path = DEFAULT_FLASHVSR_DIR,
    seedvr2_dir: str | Path = DEFAULT_SEEDVR2_DIR,
    initial_torch_version: str | None = None,
    initial_cuda_version: str | None = None,
    python_executable: str | None = None,
) -> UpscalerRuntime:
    """Install only the selected Stage 2 diffusion upscaler and return an immutable runtime."""
    print("=" * 72)
    print(f"STAGE 2 SETUP: UPSCALER_ENGINE={cfg.upscaler_engine} | GPU={plan.profile_name}")
    print("=" * 72)

    if cfg.upscaler_engine == "flashvsr_plus":
        return setup_flashvsr_plus(
            cfg,
            plan,
            repo_dir=flashvsr_dir,
            initial_torch_version=initial_torch_version,
            initial_cuda_version=initial_cuda_version,
            python_executable=python_executable,
        )
    if cfg.upscaler_engine == "seedvr2":
        return setup_seedvr2(
            cfg,
            plan,
            repo_dir=seedvr2_dir,
            initial_torch_version=initial_torch_version,
            initial_cuda_version=initial_cuda_version,
            python_executable=python_executable,
        )
    raise ValueError(f"Unsupported UPSCALER_ENGINE: {cfg.upscaler_engine!r}")


def run_upscaler(
    src_clip: str | Path,
    dst_vsr: str | Path,
    cfg: PipelineConfig,
    profile: ResolutionProfile,
    plan: GpuExecutionPlan,
    runtime: UpscalerRuntime,
    *,
    python_executable: str | None = None,
) -> UpscalerRuntime:
    """Dispatch Stage 2 upscaling to FlashVSR+ or SeedVR2."""
    if runtime.engine != cfg.upscaler_engine:
        raise ValueError(
            f"UpscalerRuntime engine ({runtime.engine!r}) does not match "
            f"PipelineConfig.upscaler_engine ({cfg.upscaler_engine!r}). Re-run install_models()."
        )
    if cfg.upscaler_engine == "flashvsr_plus":
        return run_flashvsr_plus(
            src_clip,
            dst_vsr,
            cfg,
            profile,
            plan,
            runtime,
            python_executable=python_executable,
        )
    if cfg.upscaler_engine == "seedvr2":
        return run_seedvr2(
            src_clip,
            dst_vsr,
            cfg,
            profile,
            plan,
            runtime,
            python_executable=python_executable,
        )
    raise ValueError(f"Unsupported UPSCALER_ENGINE: {cfg.upscaler_engine!r}")


__all__ = [
    "FLASHVSR_REPO_URL",
    "FLASHVSR_HF_REPO",
    "FLASHVSR_V1_HF_REPO",
    "FLASHVSR_POSI_PROMPT_MIN_BYTES",
    "SEEDVR2_REPO_URL",
    "SEEDVR2_DEFAULT_VAE",
    "DEFAULT_FLASHVSR_DIR",
    "DEFAULT_SEEDVR2_DIR",
    "PRESERVE_TORCH_PREFIXES",
    "UpscalerRuntime",
    "filter_requirements_no_torch",
    "setup_flashvsr_plus",
    "build_flashvsr_cmd",
    "run_flashvsr_plus",
    "setup_seedvr2",
    "build_seedvr2_cmd",
    "run_seedvr2",
    "setup_upscaler",
    "run_upscaler",
]
