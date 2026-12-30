"""Multi-GPU hardware detection and optimal execution planning (L4, A100, G4, T4, Generic).

All PyTorch/CUDA imports are strictly lazy inside ``detect_hardware()`` so every
dataclass, detection heuristic, and planner runs cleanly on CPU-only Windows/Linux
systems during unit testing.
"""

from __future__ import annotations

import ctypes
import os
import platform
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from pipeline.config import PipelineConfig, ResolutionProfile

if TYPE_CHECKING:
    pass


# ---------------------------------------------------------------------------
# Hardware Introspection
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HardwareInfo:
    """Detected runtime hardware and CUDA software environment."""

    gpu_name: str
    vram_gb: float
    sm_major: int
    sm_minor: int
    ram_gb: float
    cpu_count: int = 0
    torch_version: str = "unavailable"
    cuda_version: str = "none"
    python_version: str = ""
    cuda_available: bool = True

    @property
    def compute_capability(self) -> str:
        return f"{self.sm_major}.{self.sm_minor}"

    @property
    def sm_tag(self) -> str:
        return f"sm_{self.sm_major}{self.sm_minor}"

    @property
    def is_blackwell(self) -> bool:
        return self.sm_major >= 12 or "blackwell" in self.gpu_name.lower()

    @property
    def supports_native_fp8(self) -> bool:
        return (self.sm_major, self.sm_minor) >= (8, 9)

    @property
    def cuda_major(self) -> int:
        if not self.cuda_version or self.cuda_version in ("none", "unknown"):
            return 13
        head = self.cuda_version.split(".", 1)[0]
        return int(head) if head.isdigit() else 13


def _detect_system_ram_gb() -> float:
    """Detect total host system RAM in GiB using stdlib only (Linux/Windows/macOS)."""
    # 1. Linux /proc/meminfo (accurate on Colab VMs)
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return int(parts[1]) / (1024.0 * 1024.0)
        except OSError:
            pass

    # 2. POSIX sysconf
    if hasattr(os, "sysconf"):
        try:
            page_size = os.sysconf("SC_PAGE_SIZE")
            phys_pages = os.sysconf("SC_PHYS_PAGES")
            if isinstance(page_size, int) and isinstance(phys_pages, int) and page_size > 0 and phys_pages > 0:
                return (page_size * phys_pages) / (1024.0 ** 3)
        except (ValueError, OSError):
            pass

    # 3. Windows GlobalMemoryStatusEx
    if platform.system() == "Windows":
        try:
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return stat.ullTotalPhys / (1024.0 ** 3)
        except Exception:
            pass

    return 0.0


def detect_hardware() -> HardwareInfo:
    """Detect GPU, VRAM, SM compute capability, host RAM, and PyTorch/CUDA versions."""
    ram_gb = round(_detect_system_ram_gb(), 2)
    cpu_count = os.cpu_count() or 0
    py_ver = sys.version.split()[0]

    try:
        import torch  # noqa: PLC0415
    except ImportError:
        return HardwareInfo(
            gpu_name="No PyTorch / CPU-only",
            vram_gb=0.0,
            sm_major=0,
            sm_minor=0,
            ram_gb=ram_gb,
            cpu_count=cpu_count,
            torch_version="not installed",
            cuda_version="none",
            python_version=py_ver,
            cuda_available=False,
        )

    torch_ver = str(getattr(torch, "__version__", "unknown"))
    cuda_ver = str(getattr(torch.version, "cuda", None) or "none")
    if not torch.cuda.is_available():
        return HardwareInfo(
            gpu_name="No CUDA GPU detected",
            vram_gb=0.0,
            sm_major=0,
            sm_minor=0,
            ram_gb=ram_gb,
            cpu_count=cpu_count,
            torch_version=torch_ver,
            cuda_version=cuda_ver,
            python_version=py_ver,
            cuda_available=False,
        )

    props = torch.cuda.get_device_properties(0)
    gpu_name = str(torch.cuda.get_device_name(0))
    vram_gb = round(props.total_memory / (1024.0 ** 3), 2)
    return HardwareInfo(
        gpu_name=gpu_name,
        vram_gb=vram_gb,
        sm_major=int(props.major),
        sm_minor=int(props.minor),
        ram_gb=ram_gb,
        cpu_count=cpu_count,
        torch_version=torch_ver,
        cuda_version=cuda_ver,
        python_version=py_ver,
        cuda_available=True,
    )


# ---------------------------------------------------------------------------
# Per-Stage GPU Execution Plans
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FlashVSRPlan:
    """GPU-tuned execution settings for FlashVSR+ (``inference.run_stream``)."""

    attn_kernel: str
    fallback_hardware_profile: str
    decode_every: int
    cache_offload_mode: str
    offload_original_cache: bool
    serial_tiny_decoder: bool
    live_kernel_smoke_test: bool
    env: dict[str, str] = field(default_factory=dict)
    ram_oom_risk: bool = False
    ram_oom_message: str = ""

    def __post_init__(self) -> None:
        if self.decode_every <= 0 or self.decode_every % 4 != 0:
            raise ValueError(f"FlashVSR+ decode_every must be a positive multiple of 4, got {self.decode_every}")
        if self.cache_offload_mode not in ("auto", "never", "always"):
            raise ValueError(f"Invalid cache_offload_mode: {self.cache_offload_mode!r}")

    def build_tuning_cli_args(self) -> list[str]:
        """Return GPU-specific CLI flags for ``python -m inference.run_stream``."""
        args = [
            "--decode-every",
            str(self.decode_every),
            "--cache-offload-mode",
            self.cache_offload_mode,
        ]
        if self.offload_original_cache:
            args.append("--offload-original-cache")
        if self.serial_tiny_decoder:
            args.append("--serial-tiny-decoder")
        return args


@dataclass(frozen=True)
class SeedVR2FallbackPlan:
    """Conservative low-VRAM OOM retry profile for SeedVR2."""

    batch_size: int
    blocks_to_swap: int
    swap_io_components: bool
    dit_offload_device: str
    vae_offload_device: str
    tensor_offload_device: str
    vae_encode_tiled: bool
    vae_decode_tiled: bool
    vae_tile_size: int
    vae_tile_overlap: int

    def __post_init__(self) -> None:
        if self.batch_size < 1 or (self.batch_size - 1) % 4 != 0:
            raise ValueError(f"SeedVR2 fallback batch_size must be 4n+1, got {self.batch_size}")
        if self.blocks_to_swap > 0 and self.dit_offload_device != "cpu":
            raise ValueError("SeedVR2 requires dit_offload_device='cpu' whenever blocks_to_swap > 0")


@dataclass(frozen=True)
class SeedVR2Plan:
    """GPU-tuned execution settings for SeedVR2 standalone ``inference_cli.py``."""

    batch_size: int
    chunk_size: int
    temporal_overlap: int
    blocks_to_swap: int
    swap_io_components: bool
    dit_offload_device: str
    vae_offload_device: str
    tensor_offload_device: str
    vae_encode_tiled: bool
    vae_decode_tiled: bool
    vae_tile_size: int
    vae_tile_overlap: int
    attention_mode: str
    cache_dit: bool
    cache_vae: bool
    oom_fallback: SeedVR2FallbackPlan

    def __post_init__(self) -> None:
        if self.batch_size < 1 or (self.batch_size - 1) % 4 != 0:
            raise ValueError(f"SeedVR2 batch_size must satisfy 4n+1, got {self.batch_size}")
        if self.blocks_to_swap < 0:
            raise ValueError(f"SeedVR2 blocks_to_swap must be >= 0, got {self.blocks_to_swap}")
        if self.blocks_to_swap > 0 and self.dit_offload_device != "cpu":
            raise ValueError(
                f"SeedVR2 invariant violated: blocks_to_swap={self.blocks_to_swap} requires "
                f"dit_offload_device='cpu', got {self.dit_offload_device!r}"
            )


@dataclass(frozen=True)
class GimmVfiPlan:
    """GPU-tuned settings for GIMM-VFI-R-P frame interpolation."""

    ds_factor: float
    cupy_package: str
    include_cccl_header: bool
    env: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RifePlan:
    """GPU-tuned settings for Practical-RIFE v4.25 frame interpolation."""

    use_uhd: bool
    use_fp16: bool
    env: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GpuExecutionPlan:
    """Complete hardware-aware execution plan across all pipeline stages."""

    profile_name: str
    profile_source: str
    architecture: str
    recommended_seedvr2_precision: str
    is_4k_tier: bool
    flashvsr: FlashVSRPlan
    seedvr2: SeedVR2Plan
    gimm_vfi: GimmVfiPlan
    rife: RifePlan
    warnings: tuple[str, ...] = ()
    blocking_errors: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# GPU Classification & Plan Resolution
# ---------------------------------------------------------------------------


def classify_gpu_profile(hw: HardwareInfo) -> tuple[str, str]:
    """Identify the Colab GPU profile and architecture name from ``HardwareInfo``."""
    name_up = hw.gpu_name.upper()

    # Google Colab G4: NVIDIA RTX PRO 6000 Blackwell Server Edition (96 GB VRAM, SM 12.0)
    if (
        "RTX PRO 6000" in name_up
        or "BLACKWELL" in name_up
        or (hw.sm_major >= 12 and hw.vram_gb >= 85.0)
    ):
        return "G4", "Blackwell (SM 12.0)"

    # NVIDIA H100 (80 GB HBM3, Hopper SM 9.0)
    if "H100" in name_up:
        return "H100", "Hopper (SM 9.0)"

    # NVIDIA A100 (40 GB vs 80 GB variants)
    if "A100" in name_up:
        if hw.vram_gb >= 70.0 or "80GB" in name_up:
            return "A100_80GB", "Ampere (SM 8.0)"
        return "A100_40GB", "Ampere (SM 8.0)"

    # NVIDIA L4 (24 GB / ~22 GiB usable)
    if "NVIDIA L4" in name_up or name_up.strip() == "L4" or " L4" in name_up:
        return "L4", "Ada Lovelace (SM 8.9)"

    # Tesla T4 (16 GB / ~14.7 GiB usable)
    if "T4" in name_up:
        return "T4", "Turing (SM 7.5)"

    # Generic fallback (unknown/custom GPU or CPU)
    arch_map = {
        12: f"Blackwell ({hw.sm_tag})",
        10: f"Blackwell ({hw.sm_tag})",
        9: f"Hopper ({hw.sm_tag})",
        8: f"Ada Lovelace ({hw.sm_tag})" if hw.sm_minor >= 9 else f"Ampere ({hw.sm_tag})",
        7: f"Turing/Volta ({hw.sm_tag})",
    }
    arch = arch_map.get(hw.sm_major, f"Generic ({hw.sm_tag})" if hw.sm_major > 0 else "Unknown / CPU")
    return "GENERIC", arch


def _effective_tier_for_generic(hw: HardwareInfo) -> str:
    """Map an unrecognized GPU to the safest matching VRAM/RAM tuning tier."""
    if hw.vram_gb >= 85.0 and (hw.ram_gb == 0 or hw.ram_gb >= 120.0):
        return "G4"
    if hw.vram_gb >= 70.0 and (hw.ram_gb == 0 or hw.ram_gb >= 100.0):
        return "A100_80GB"
    if hw.vram_gb >= 36.0 and (hw.ram_gb == 0 or hw.ram_gb >= 64.0):
        return "A100_40GB"
    if hw.vram_gb >= 20.0:
        return "L4"
    return "T4"


def _resolve_flashvsr_plan(
    tier: str,
    cfg: PipelineConfig,
    hw: HardwareInfo,
    is_4k: bool,
) -> tuple[FlashVSRPlan, list[str], list[str]]:
    warnings: list[str] = []
    blocking: list[str] = []

    is_base_like = cfg.vsr_mode in ("base", "v1")
    vsr_env = {"PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True"}
    # Live tensor smoke test during setup guards Blackwell sm_120 & CUDA 13 Triton JIT
    live_smoke = hw.is_blackwell or hw.cuda_major >= 13 or tier == "G4"

    ram_oom_risk = False
    ram_oom_message = ""

    if tier == "G4":
        if is_4k:
            decode_every = 28 if is_base_like else 32
        else:
            decode_every = 48
        cache_offload_mode = "never"
        offload_original_cache = False
        serial_tiny_decoder = False

    elif tier == "H100":
        if is_4k:
            decode_every = 28 if is_base_like else 32
        else:
            decode_every = 44
        cache_offload_mode = "never"
        offload_original_cache = False
        serial_tiny_decoder = False

    elif tier == "A100_80GB":
        if is_4k:
            decode_every = 24 if is_base_like else 32
            cache_offload_mode = "auto" if is_base_like else "never"
        else:
            decode_every = 40
            cache_offload_mode = "never"
        offload_original_cache = False
        serial_tiny_decoder = False

    elif tier == "A100_40GB":
        if is_4k:
            if is_base_like:
                decode_every = 16
                cache_offload_mode = "auto"
                offload_original_cache = True
                serial_tiny_decoder = True
                if 0 < hw.ram_gb < 64.0:
                    ram_oom_risk = True
                    ram_oom_message = (
                        f"FlashVSR+ 4K '{cfg.vsr_mode}' offloads ~44 GiB of KV cache to host RAM, "
                        f"but only {hw.ram_gb:.1f} GiB RAM was detected. Enable High-RAM or switch to VSR_MODE='turbo'."
                    )
            else:
                decode_every = 20
                cache_offload_mode = "auto"
                offload_original_cache = False
                serial_tiny_decoder = False
        else:
            decode_every = 32
            cache_offload_mode = "never"
            offload_original_cache = False
            serial_tiny_decoder = False

    elif tier == "L4":
        if is_4k:
            decode_every = 16
            cache_offload_mode = "auto"
            offload_original_cache = True
            serial_tiny_decoder = True
            if is_base_like and (hw.ram_gb == 0 or hw.ram_gb < 64.0):
                ram_oom_risk = True
                ram_desc = f"{hw.ram_gb:.1f} GiB" if hw.ram_gb > 0 else "~53 GiB"
                ram_oom_message = (
                    f"[RAM OOM GUARDRAIL] FlashVSR+ 4K with VSR_MODE='{cfg.vsr_mode}' requires ~44 GiB "
                    f"KV-cache offload (30 global layers), which exhausts Colab L4's {ram_desc} host RAM "
                    "and triggers Linux SIGKILL (exit code -9 / 137). "
                    "Switch to VSR_MODE='turbo' for 4K on L4, use TARGET_RES='1080p'/'auto_1080p' for "
                    "base mode, or upgrade runtime to A100-40GB/80GB or G4."
                )
        else:
            decode_every = 28
            cache_offload_mode = "auto"
            offload_original_cache = False
            serial_tiny_decoder = False

    else:
        # T4 / low-VRAM fallback (< 20 GiB)
        decode_every = 16
        cache_offload_mode = "always"
        offload_original_cache = True
        serial_tiny_decoder = True
        if is_4k or is_base_like:
            ram_oom_risk = True
            ram_oom_message = (
                f"[LOW VRAM/RAM GUARDRAIL] Detected low-VRAM tier ({hw.gpu_name}, {hw.vram_gb:.1f} GiB VRAM, "
                f"{hw.ram_gb:.1f} GiB RAM). FlashVSR+ 4K or '{cfg.vsr_mode}' mode is likely to OOM; "
                "use TARGET_RES='1080p' + VSR_MODE='turbo' on T4, or switch to L4/A100/G4."
            )

    if ram_oom_risk and cfg.upscaler_engine == "flashvsr_plus":
        warnings.append(ram_oom_message)
        blocking.append(ram_oom_message)

    plan = FlashVSRPlan(
        attn_kernel="triton_block_sparse",
        fallback_hardware_profile="generic",
        decode_every=decode_every,
        cache_offload_mode=cache_offload_mode,
        offload_original_cache=offload_original_cache,
        serial_tiny_decoder=serial_tiny_decoder,
        live_kernel_smoke_test=live_smoke,
        env=vsr_env,
        ram_oom_risk=ram_oom_risk,
        ram_oom_message=ram_oom_message,
    )
    return plan, warnings, blocking


def _resolve_seedvr2_plan(
    tier: str,
    cfg: PipelineConfig,
    hw: HardwareInfo,
    is_4k: bool,
) -> tuple[SeedVR2Plan, list[str], list[str]]:
    warnings: list[str] = []
    blocking: list[str] = []

    is_7b = cfg.seedvr2_is_7b
    is_fp16 = cfg.seedvr2_is_fp16
    is_fp8 = "fp8" in cfg.seedvr2_model.lower()
    is_gguf = cfg.seedvr2_model.lower().endswith(".gguf")

    fallback = SeedVR2FallbackPlan(
        batch_size=5,
        blocks_to_swap=36 if is_7b else 32,
        swap_io_components=True,
        dit_offload_device="cpu",
        vae_offload_device="cpu",
        tensor_offload_device="cpu",
        vae_encode_tiled=True,
        vae_decode_tiled=True,
        vae_tile_size=512,
        vae_tile_overlap=128,
    )

    if tier == "G4":
        if is_4k:
            batch_size = 21 if is_7b else 25
            chunk_size = 189 if is_7b else 225
            tensor_offload = "cpu"
        else:
            batch_size = 33
            chunk_size = 297
            tensor_offload = "none"
        blocks_to_swap = 0
        swap_io = False
        dit_offload = "none"
        vae_offload = "none"
        vae_tiled = False
        tile_size = 1024

    elif tier in ("H100", "A100_80GB"):
        if is_4k:
            batch_size = 17 if is_7b else 21
            chunk_size = 153 if is_7b else 189
            tensor_offload = "cpu"
        else:
            batch_size = 29 if is_7b else 33
            chunk_size = 261 if is_7b else 297
            tensor_offload = "none"
        blocks_to_swap = 0
        swap_io = False
        dit_offload = "none"
        vae_offload = "none"
        vae_tiled = False
        tile_size = 1024

    elif tier == "A100_40GB":
        if is_4k:
            if is_7b:
                batch_size = 5 if is_fp16 else 9
                chunk_size = 81
                blocks_to_swap = 12 if is_fp16 else 0
            else:
                batch_size = 13
                chunk_size = 117
                blocks_to_swap = 0
            swap_io = False
            dit_offload = "cpu" if blocks_to_swap > 0 else "none"
            vae_offload = "cpu"
            tensor_offload = "cpu"
            vae_tiled = True
            tile_size = 1024
        else:
            if is_7b:
                batch_size = 17 if is_fp16 else 21
                chunk_size = 153
                tensor_offload = "cpu"
            else:
                batch_size = 25
                chunk_size = 225
                tensor_offload = "none"
            blocks_to_swap = 0
            swap_io = False
            dit_offload = "none"
            vae_offload = "none"
            vae_tiled = False
            tile_size = 1024

    elif tier == "L4":
        if is_4k:
            if is_7b:
                batch_size = 5
                chunk_size = 45
                blocks_to_swap = 36 if is_fp16 else 32
                swap_io = True
                tile_size = 512 if is_fp16 else 1024
            else:
                batch_size = 9
                chunk_size = 63
                blocks_to_swap = 24 if is_fp16 else 20
                swap_io = True
                tile_size = 1024
            dit_offload = "cpu"
            vae_offload = "cpu"
            tensor_offload = "cpu"
            vae_tiled = True
        else:
            if is_7b:
                batch_size = 13
                chunk_size = 117
                blocks_to_swap = 32 if is_fp16 else 24
                swap_io = True
                dit_offload = "cpu"
            else:
                batch_size = 21
                chunk_size = 165
                blocks_to_swap = 12 if is_fp16 else 0
                swap_io = False
                dit_offload = "cpu" if blocks_to_swap > 0 else "none"
            vae_offload = "cpu"
            tensor_offload = "cpu"
            vae_tiled = True
            tile_size = 1024

    else:
        # T4 / low-VRAM (< 20 GiB)
        batch_size = 5
        chunk_size = 45
        blocks_to_swap = 36 if is_7b else (24 if (not is_4k and not is_fp16) else 32)
        swap_io = True
        dit_offload = "cpu"
        vae_offload = "cpu"
        tensor_offload = "cpu"
        vae_tiled = True
        tile_size = 512

    # Precision suitability advisories (only when SeedVR2 is active)
    if cfg.upscaler_engine == "seedvr2":
        if tier == "L4" and is_fp16 and is_7b:
            warnings.append(
                f"SeedVR2 7B FP16 ({cfg.seedvr2_model}, ~16.5 GB weights) is heavy for Colab L4 (22 GiB VRAM); "
                "using maximum BlockSwap + 512px VAE tiles. For faster L4 runs, prefer "
                "'seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors'."
            )
        elif tier in ("A100_40GB", "A100_80GB") and is_fp8:
            warnings.append(
                f"A100 (Ampere sm_80) has no native FP8 tensor cores; full FP16 "
                f"('seedvr2_ema_7b_sharp_fp16.safetensors') gives higher fidelity and native speed on {tier}."
            )
        elif tier == "H100" and is_gguf:
            warnings.append(
                "Colab H100 (80 GB HBM3 VRAM) easily fits full FP16 SeedVR2 with zero BlockSwap — "
                "consider 'seedvr2_ema_7b_sharp_fp16.safetensors' for maximum quality."
            )
        elif tier == "G4" and (is_fp8 or is_gguf):
            warnings.append(
                f"Colab G4 (96 GB VRAM) easily fits full FP16 SeedVR2 with zero BlockSwap — "
                "consider 'seedvr2_ema_7b_sharp_fp16.safetensors' for maximum quality."
            )
        elif tier == "T4" and (is_4k or is_7b or is_fp16):
            warnings.append(
                f"Low-VRAM GPU ({hw.gpu_name}, {hw.vram_gb:.1f} GiB) with SeedVR2 {cfg.seedvr2_model} "
                f"{'4K' if is_4k else '1080p'} is very tight; prefer 1080p + 'seedvr2_ema_3b-Q8_0.gguf' "
                "or upgrade runtime to L4/A100/H100/G4."
            )

    plan = SeedVR2Plan(
        batch_size=batch_size,
        chunk_size=chunk_size,
        temporal_overlap=3,
        blocks_to_swap=blocks_to_swap,
        swap_io_components=swap_io,
        dit_offload_device=dit_offload,
        vae_offload_device=vae_offload,
        tensor_offload_device=tensor_offload,
        vae_encode_tiled=vae_tiled,
        vae_decode_tiled=vae_tiled,
        vae_tile_size=tile_size,
        vae_tile_overlap=128,
        attention_mode="sdpa",
        cache_dit=True,
        cache_vae=True,
        oom_fallback=fallback,
    )
    return plan, warnings, blocking


def resolve_gpu_plan(
    cfg: PipelineConfig,
    hw: HardwareInfo,
    *,
    resolution_profile: ResolutionProfile | None = None,
) -> GpuExecutionPlan:
    """Compute a deterministic, hardware-tuned ``GpuExecutionPlan`` for ``(cfg, hw)``."""
    is_4k = (
        resolution_profile.is_4k_tier
        if resolution_profile is not None
        else ("4k" in cfg.target_res.lower())
    )

    detected_profile, arch = classify_gpu_profile(hw)
    warnings: list[str] = []
    blocking: list[str] = []

    if cfg.gpu_profile == "auto":
        profile_name = detected_profile
        profile_source = "auto"
    else:
        profile_name = cfg.gpu_profile
        profile_source = "override"
        if detected_profile != "GENERIC" and detected_profile != profile_name:
            warnings.append(
                f"GPU_PROFILE is manually overridden to '{profile_name}', while detected GPU is "
                f"'{hw.gpu_name}' ({detected_profile}, {hw.vram_gb:.1f} GiB VRAM)."
            )

    if profile_name == "GENERIC":
        tuning_tier = _effective_tier_for_generic(hw)
        warnings.append(
            f"Unrecognized GPU '{hw.gpu_name}' ({hw.vram_gb:.1f} GiB VRAM, {hw.sm_tag}); "
            f"applying safe '{tuning_tier}'-equivalent memory profile."
        )
    else:
        tuning_tier = profile_name

    # Recommended SeedVR2 precision per tier
    rec_precision_map = {
        "G4": "fp16",
        "H100": "fp16",
        "A100_80GB": "fp16",
        "A100_40GB": "fp16",
        "L4": "fp8_mixed",
        "T4": "gguf_3b",
    }
    recommended_precision = rec_precision_map.get(tuning_tier, "fp8_mixed")

    flash_plan, flash_warns, flash_blocks = _resolve_flashvsr_plan(tuning_tier, cfg, hw, is_4k)
    seed_plan, seed_warns, seed_blocks = _resolve_seedvr2_plan(tuning_tier, cfg, hw, is_4k)
    warnings.extend(flash_warns)
    warnings.extend(seed_warns)
    blocking.extend(flash_blocks)
    blocking.extend(seed_blocks)

    # GIMM-VFI: ds_factor scales RAFT optical-flow receptive field (~960x540), so 0.25@4K / 0.5@1080p on ALL GPUs
    ds_factor = (
        resolution_profile.ds_scale
        if resolution_profile is not None
        else (0.25 if is_4k else 0.5)
    )
    cuda_major = hw.cuda_major
    cupy_pkg = f"cupy-cuda{cuda_major}x" if cuda_major in (11, 12, 13) else "cupy-cuda12x"
    gimm_plan = GimmVfiPlan(
        ds_factor=ds_factor,
        cupy_package=cupy_pkg,
        include_cccl_header=(cuda_major >= 13 or hw.is_blackwell),
        env={"TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD": "1"},
    )

    # Practical-RIFE v4.25: pure PyTorch ops, native on L4/A100/G4; --UHD on 4K tier for receptive field
    rife_plan = RifePlan(
        use_uhd=is_4k,
        use_fp16=True,
        env={"TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD": "1"},
    )

    return GpuExecutionPlan(
        profile_name=profile_name,
        profile_source=profile_source,
        architecture=arch,
        recommended_seedvr2_precision=recommended_precision,
        is_4k_tier=is_4k,
        flashvsr=flash_plan,
        seedvr2=seed_plan,
        gimm_vfi=gimm_plan,
        rife=rife_plan,
        warnings=tuple(warnings),
        blocking_errors=tuple(blocking),
    )


def format_hardware_report(
    hw: HardwareInfo,
    plan: GpuExecutionPlan,
    cfg: PipelineConfig | None = None,
) -> str:
    """Format a user-friendly hardware & GPU execution plan dashboard."""
    tier_label = "4K" if plan.is_4k_tier else "1080p"
    ram_str = f"{hw.ram_gb:.1f} GiB" if hw.ram_gb > 0 else "unknown"
    fv = plan.flashvsr
    sv = plan.seedvr2

    lines = [
        "=" * 72,
        f"HARDWARE & GPU EXECUTION PLAN  [{plan.profile_name} ({plan.profile_source})]",
        "=" * 72,
        f"GPU Device        : {hw.gpu_name} ({hw.vram_gb:.1f} GiB VRAM | {plan.architecture})",
        f"Host System RAM   : {ram_str} | CPUs: {hw.cpu_count or '?'}",
        f"Software Stack    : PyTorch {hw.torch_version} | CUDA {hw.cuda_version} | Python {hw.python_version or '?'}",
        f"Resolution Tier   : {tier_label} | Rec. SeedVR2 Precision: {plan.recommended_seedvr2_precision}",
        "-" * 72,
        "FlashVSR+ Tuning  : "
        f"attn={fv.attn_kernel} | decode_every={fv.decode_every} | "
        f"offload={fv.cache_offload_mode} | orig_cache_offload={'ON' if fv.offload_original_cache else 'OFF'} | "
        f"serial_dec={'ON' if fv.serial_tiny_decoder else 'OFF'}",
        "SeedVR2 Tuning    : "
        f"batch={sv.batch_size} | chunk={sv.chunk_size} | swap={sv.blocks_to_swap} | "
        f"swap_io={'ON' if sv.swap_io_components else 'OFF'} | "
        f"offload={sv.dit_offload_device}/{sv.vae_offload_device}/{sv.tensor_offload_device} | "
        f"vae_tiled={'ON (' + str(sv.vae_tile_size) + 'px)' if sv.vae_decode_tiled else 'OFF'}",
        "Interpolators     : "
        f"GIMM-VFI ds={plan.gimm_vfi.ds_factor} ({plan.gimm_vfi.cupy_package}) | "
        f"RIFE v4.25 fp16={'ON' if plan.rife.use_fp16 else 'OFF'} uhd={'ON' if plan.rife.use_uhd else 'OFF'}",
    ]
    if cfg is not None:
        lines.append(
            f"Active Engines    : Upscaler={cfg.upscaler_engine} | "
            f"Interp={'NONE' if cfg.interp_multi == 1 else f'{cfg.interp_engine} ({cfg.interp_multi}x)'}"
        )
    if plan.blocking_errors:
        lines.append("-" * 72)
        for err in plan.blocking_errors:
            lines.append(f"  [BLOCKED / GUARDRAIL] {err}")
    non_blocking_warns = [w for w in plan.warnings if w not in plan.blocking_errors]
    if non_blocking_warns:
        lines.append("-" * 72)
        for warn in non_blocking_warns:
            lines.append(f"  [WARNING] {warn}")
    lines.append("=" * 72)
    return "\n".join(lines)


__all__ = [
    "HardwareInfo",
    "FlashVSRPlan",
    "SeedVR2FallbackPlan",
    "SeedVR2Plan",
    "GimmVfiPlan",
    "RifePlan",
    "GpuExecutionPlan",
    "detect_hardware",
    "classify_gpu_profile",
    "resolve_gpu_plan",
    "format_hardware_report",
]
