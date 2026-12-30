"""Stage 3 frame interpolation engines: GIMM-VFI-R-P and Practical-RIFE v4.25.

Preserves every verified upstream patch idempotently (CuPy 13+ RawKernel & ExternalStream
+ CUDA 13 CCCL header path, zero-flow NaN guard, optional GIMMVFI_F import, Python 3.11+/3.13
dataclass field(default_factory=...) fixes, clean streaming FFmpeg runner, and Practical-RIFE
scikit-video/MoviePy 2.x fixes). Returns an immutable ``InterpRuntime`` with zero stale globals.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from pipeline.config import PipelineConfig
from pipeline.gpu import GpuExecutionPlan
from pipeline.media_tools import ffprobe_video, free_gpu_memory, probe_valid_video, run_cmd

# ---------------------------------------------------------------------------
# Verified Upstream Repositories, Weights & Constants
# ---------------------------------------------------------------------------

GIMMVFI_REPO_URL: str = "https://github.com/GSeanCDAT/GIMM-VFI.git"
GIMMVFI_HF_REPO: str = "GSean/GIMM-VFI"
GIMMVFI_WEIGHT_FILES: tuple[str, ...] = (
    "gimmvfi_r_arb_lpips.pt",
    "raft-things.pth",
    "gimm.pt",
)
GIMMVFI_LIGHTWEIGHT_DEPS: tuple[tuple[str, str], ...] = (
    ("omegaconf", "omegaconf"),
    ("easydict", "easydict"),
    ("yacs", "yacs"),
    ("loguru", "loguru"),
    ("yaml", "PyYAML"),
    ("einops", "einops"),
    ("tensorboard", "tensorboard"),
)

RIFE_REPO_URL: str = "https://github.com/Isi-dev/Practical-RIFE.git"
RIFE_HF_REPO: str = "Isi99999/Frame_Interpolation_Models"
RIFE_SKVIDEO_URL: str = "git+https://github.com/rk-exxec/scikit-video.git@numpy_deprecation"
RIFE_425_FILES: tuple[tuple[str, str], ...] = (
    ("4.25/train_log/IFNet_HDv3.py", "IFNet_HDv3.py"),
    ("4.25/train_log/RIFE_HDv3.py", "RIFE_HDv3.py"),
    ("4.25/train_log/refine.py", "refine.py"),
    ("4.25/train_log/flownet.pkl", "flownet.pkl"),
)

DEFAULT_GIMMVFI_DIR: Path = Path("/content/GIMM-VFI")
DEFAULT_RIFE_DIR: Path = Path("/content/Practical-RIFE")

# Clean full-frame streaming GIMM-VFI runner (avoids upstream video_Nx.py montage,
# hardcoded N*2 FPS, and system-RAM frame accumulation; handles static frames & chunk tails).
CLEAN_GIMMVFI_RUNNER: str = r'''import argparse
import os
import subprocess
import sys
from pathlib import Path

# Allow loading official GIMM-VFI / RAFT checkpoints cleanly on PyTorch >= 2.6
os.environ.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import numpy as np
import torch
from PIL import Image
from tqdm import tqdm

from models import create_model
from utils.setup import single_setup
from utils.utils import InputPadder, set_seed


def parse_args():
    parser = argparse.ArgumentParser(description="Clean full-frame streaming GIMM-VFI-R-P runner")
    parser.add_argument("-m", "--model-config", type=str, default="configs/gimmvfi/gimmvfi_r_arb.yaml")
    parser.add_argument("-l", "--load-path", type=str, default="pretrained_ckpt/gimmvfi_r_arb_lpips.pt")
    parser.add_argument("--source-path", type=str, required=True)
    parser.add_argument("--output-video", type=str, required=True)
    parser.add_argument("--fps", type=str, required=True, help="Exact target output FPS (float or rational N/D)")
    parser.add_argument("--N", type=int, default=2, help="Interpolation multiplier (e.g. 2 or 4)")
    parser.add_argument("--ds-factor", type=float, default=0.5, help="Downsampling factor (0.25 for 4K, 0.5 for 1080p)")
    parser.add_argument("--crf", type=int, default=14)
    parser.add_argument("--preset", type=str, default="fast")
    parser.add_argument("--match-chunk-duration", action="store_true")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--eval", action="store_true")
    args, extra_args = parser.parse_known_args()
    args.eval = True
    return args, extra_args


def load_rgb_tensor(img_path: Path) -> tuple[torch.Tensor, np.ndarray]:
    with Image.open(img_path) as img:
        rgb = np.array(img.convert("RGB"), dtype=np.uint8)
    tensor = torch.from_numpy(rgb.copy()).permute(2, 0, 1).float().div_(255.0).unsqueeze(0)
    return tensor, rgb


def tensor_to_rgb_uint8(tensor: torch.Tensor) -> np.ndarray:
    arr = tensor[0].detach().clamp_(0.0, 1.0).mul_(255.0).round_().byte()
    return arr.permute(1, 2, 0).cpu().contiguous().numpy()


def main() -> None:
    args, extra_args = parse_args()
    set_seed(args.seed)
    config = single_setup(args, extra_args)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type != "cuda":
        raise RuntimeError("GIMM-VFI requires a CUDA GPU.")

    source_dir = Path(args.source_path)
    img_paths = sorted(
        p for p in source_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg")
    )
    if not img_paths:
        raise RuntimeError(f"No extracted frames found in {source_dir}")

    first_tensor, first_rgb = load_rgb_tensor(img_paths[0])
    height, width = first_rgb.shape[:2]

    out_video = Path(args.output_video)
    out_video.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(args.fps),
        "-i", "-",
        "-c:v", "libx264",
        "-crf", str(args.crf),
        "-preset", args.preset,
        "-pix_fmt", "yuv420p",
        str(out_video),
    ]

    # Edge case: single-frame input clip
    if len(img_paths) == 1:
        proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None
        repeats = args.N if args.match_chunk_duration else 1
        frame_bytes = first_rgb.tobytes()
        for _ in range(repeats):
            proc.stdin.write(frame_bytes)
        proc.stdin.close()
        _, err = proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg encode failed: {err.decode('utf-8', errors='replace')}")
        return

    # Load GIMM-VFI-R-P model
    model, _ = create_model(config.arch)
    model = model.to(device)
    ckpt = torch.load(args.load_path, map_location="cpu", weights_only=False)
    state_dict = ckpt["state_dict"] if isinstance(ckpt, dict) and "state_dict" in ckpt else ckpt
    model.load_state_dict(state_dict, strict=True)
    model.eval()

    ds_factor = float(args.ds_factor)
    pad_divisor = max(32, int(round(32.0 / ds_factor)))

    padder = InputPadder(first_tensor.shape, pad_divisor)
    sample_padded = padder.pad(first_tensor)
    s_shape = sample_padded.shape[-2:]
    del sample_padded

    with torch.no_grad():
        coord_inputs = [
            (
                model.sample_coord_input(
                    1,
                    s_shape,
                    [i / float(args.N)],
                    device=device,
                    upsample_ratio=ds_factor,
                ),
                None,
            )
            for i in range(1, args.N)
        ]
        timesteps = [
            (i / float(args.N)) * torch.ones(1, device=device, dtype=torch.float32)
            for i in range(1, args.N)
        ]

    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    written_frames = 0

    try:
        prev_tensor, prev_rgb = first_tensor, first_rgb
        total_pairs = len(img_paths) - 1
        for j in tqdm(range(total_pairs), desc=f"GIMM-VFI {args.N}x (ds={ds_factor})", unit="pair"):
            next_tensor, next_rgb = load_rgb_tensor(img_paths[j + 1])

            # Write source frame j directly
            proc.stdin.write(prev_rgb.tobytes())
            written_frames += 1

            # Skip neural inference on identical/static frame pairs (faster + avoids zero-flow NaN)
            if torch.max(torch.abs(prev_tensor - next_tensor)).item() < 1e-4:
                raw_bytes = prev_rgb.tobytes()
                for _ in range(args.N - 1):
                    proc.stdin.write(raw_bytes)
                    written_frames += 1
            else:
                I0, I2 = padder.pad(prev_tensor, next_tensor)
                xs = torch.cat((I0.unsqueeze(2), I2.unsqueeze(2)), dim=2).to(device, non_blocking=True)
                with torch.no_grad():
                    all_outputs = model(xs, coord_inputs, t=timesteps, ds_factor=ds_factor)
                    for pred in all_outputs["imgt_pred"]:
                        out_rgb = tensor_to_rgb_uint8(padder.unpad(pred))
                        proc.stdin.write(out_rgb.tobytes())
                        written_frames += 1
                del xs, all_outputs, I0, I2

            prev_tensor, prev_rgb = next_tensor, next_rgb
            if (j + 1) % 100 == 0:
                torch.cuda.empty_cache()

        # Emit final source frame (and pad N-1 tail frames when chunking to prevent multi-chunk A/V drift)
        tail_repeats = args.N if args.match_chunk_duration else 1
        last_bytes = prev_rgb.tobytes()
        for _ in range(tail_repeats):
            proc.stdin.write(last_bytes)
            written_frames += 1

        proc.stdin.close()
        _, err = proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(
                f"FFmpeg pipe encode failed (exit {proc.returncode}): "
                f"{err.decode('utf-8', errors='replace')}"
            )
    except Exception:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
        proc.kill()
        proc.wait()
        raise

    print(
        f"[GIMM-VFI Done] Input frames: {len(img_paths)} -> "
        f"Output frames: {written_frames} @ {args.fps} fps -> {out_video}"
    )


if __name__ == "__main__":
    main()
'''

_SOFTSPLAT_PATCHED_CUDA_LAUNCH = (
    "@cupy.memoize(for_each_device=True)\n"
    "def cuda_launch(strKey: str):\n"
    '    cuda_path = os.environ.get("CUDA_HOME") or cupy.cuda.get_cuda_path()\n'
    "    if cuda_path:\n"
    '        os.environ["CUDA_HOME"] = cuda_path\n'
    '        opt_list = ["-I " + cuda_path, "-I " + cuda_path + "/include"]\n'
    '        cccl_dir = os.path.join(cuda_path, "include", "cccl")\n'
    "        if os.path.isdir(cccl_dir):\n"
    '            opt_list.append("-I " + cccl_dir)\n'
    "        options = tuple(opt_list)\n"
    "    else:\n"
    "        options = ()\n"
    '    if hasattr(cupy.cuda, "compile_with_cache"):\n'
    "        return cupy.cuda.compile_with_cache(\n"
    '            objCudacache[strKey]["strKernel"], options\n'
    '        ).get_function(objCudacache[strKey]["strFunction"])\n'
    "    kernel = cupy.RawKernel(\n"
    '        objCudacache[strKey]["strKernel"],\n'
    '        objCudacache[strKey]["strFunction"],\n'
    "        options=options,\n"
    "    )\n"
    "    def _launch(grid, block, args, stream=None, **kwargs):\n"
    '        if stream is not None and not isinstance(stream, cupy.cuda.Stream) and hasattr(stream, "ptr"):\n'
    "            stream = cupy.cuda.ExternalStream(stream.ptr)\n"
    "        return kernel(grid, block, args, stream=stream, **kwargs)\n"
    "    return _launch"
)

_SOFTSPLAT_CUDA_LAUNCH_RE = re.compile(
    r'@cupy\.memoize\(for_each_device=True\)\s+def cuda_launch\(strKey: str\):'
    r'[\s\S]*?\.get_function\(objCudacache\[strKey\]\["strFunction"\]\)'
)

_MOVIEPY_IMPORT_RE = re.compile(r"^import moviepy\.editor\r?$", flags=re.MULTILINE)


# ---------------------------------------------------------------------------
# Immutable Setup Runtime
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InterpRuntime:
    """Immutable setup result returned by ``setup_interpolator`` (zero stale globals)."""

    engine: str
    multi: int
    repo_dir: Path | None = None
    runner_script: Path | None = None
    verified_summary: str = ""


# ---------------------------------------------------------------------------
# Idempotent Upstream Patch Helpers
# ---------------------------------------------------------------------------


def patch_gimmvfi_softsplat(softsplat_path: str | Path) -> bool:
    """Patch ``softsplat.py`` for CuPy 13+ (``RawKernel`` + ``ExternalStream`` + CUDA 13 CCCL)."""
    path = Path(softsplat_path)
    src = path.read_text(encoding="utf-8")
    if "cupy.RawKernel" in src and "ExternalStream" in src:
        return False
    new_src, n_sub = _SOFTSPLAT_CUDA_LAUNCH_RE.subn(
        lambda _m: _SOFTSPLAT_PATCHED_CUDA_LAUNCH,
        src,
        count=1,
    )
    if n_sub != 1:
        raise RuntimeError(
            f"Expected to patch cuda_launch in {path}, but pattern matched {n_sub} times."
        )
    path.write_text(new_src, encoding="utf-8")
    return True


def patch_gimmvfi_fi_utils(fi_utils_path: str | Path) -> bool:
    """Guard ``fi_utils.py`` against division-by-zero NaNs on static frames."""
    path = Path(fi_utils_path)
    src = path.read_text(encoding="utf-8")
    if "torch.clamp(flow_scaler" in src:
        return False
    target = "    flows = flows / flow_scaler  # [-1,1]"
    replacement = "    flows = flows / torch.clamp(flow_scaler, min=1e-6)  # [-1,1] (zero-flow NaN guard)"
    if target not in src:
        return False
    path.write_text(src.replace(target, replacement, 1), encoding="utf-8")
    return True


def patch_gimmvfi_inr_init(inr_init_path: str | Path) -> bool:
    """Make unused ``GIMMVFI_F`` (FlowFormer) import optional for GIMM-VFI-R-P stability."""
    path = Path(inr_init_path)
    src = path.read_text(encoding="utf-8")
    if "from .gimmvfi_f import GIMMVFI_F" not in src or "except Exception:" in src:
        return False
    updated = src.replace(
        "from .gimmvfi_f import GIMMVFI_F",
        "try:\n    from .gimmvfi_f import GIMMVFI_F\nexcept Exception:\n    GIMMVFI_F = None",
        1,
    )
    path.write_text(updated, encoding="utf-8")
    return True


def patch_gimmvfi_dataclasses(
    mod_cfg_path: str | Path,
    inr_cfg_path: str | Path,
) -> tuple[bool, bool]:
    """Fix Python 3.11+/3.13 mutable dataclass defaults via ``field(default_factory=...)``."""
    mod_path = Path(mod_cfg_path)
    mod_src = mod_path.read_text(encoding="utf-8")
    mod_changed = False
    if "default_factory=" not in mod_src:
        mod_src = mod_src.replace(
            "from dataclasses import dataclass",
            "from dataclasses import dataclass, field",
            1,
        )
        mod_src = mod_src.replace(
            "activation: HypoNetActivationConfig = HypoNetActivationConfig()",
            "activation: HypoNetActivationConfig = field(default_factory=HypoNetActivationConfig)",
        )
        mod_src = mod_src.replace(
            "initialization: HypoNetInitConfig = HypoNetInitConfig()",
            "initialization: HypoNetInitConfig = field(default_factory=HypoNetInitConfig)",
        )
        mod_path.write_text(mod_src, encoding="utf-8")
        mod_changed = True

    cfg_path = Path(inr_cfg_path)
    cfg_src = cfg_path.read_text(encoding="utf-8")
    cfg_changed = False
    if "default_factory=" not in cfg_src:
        cfg_src = cfg_src.replace(
            "from dataclasses import dataclass",
            "from dataclasses import dataclass, field",
            1,
        )
        cfg_src = cfg_src.replace(
            "hyponet: HypoNetConfig = HypoNetConfig()",
            "hyponet: HypoNetConfig = field(default_factory=HypoNetConfig)",
        )
        cfg_path.write_text(cfg_src, encoding="utf-8")
        cfg_changed = True

    return mod_changed, cfg_changed


def write_clean_gimmvfi_runner(repo_dir: str | Path) -> Path:
    """Write ``src/run_gimmvfi_clean.py`` cleanly into the cloned GIMM-VFI repository."""
    runner_path = Path(repo_dir) / "src" / "run_gimmvfi_clean.py"
    runner_path.parent.mkdir(parents=True, exist_ok=True)
    runner_path.write_text(CLEAN_GIMMVFI_RUNNER.lstrip("\n"), encoding="utf-8")
    return runner_path


def apply_all_gimmvfi_patches(repo_dir: str | Path) -> dict[str, bool]:
    """Apply all 5 verified GIMM-VFI Colab/Python 3.13/CuPy 13+ patches idempotently."""
    repo = Path(repo_dir)
    inr_dir = repo / "src" / "models" / "generalizable_INR"
    mods_dir = inr_dir / "modules"

    softsplat_patched = patch_gimmvfi_softsplat(mods_dir / "softsplat.py")
    if softsplat_patched:
        print("[Patched] softsplat.py updated for CuPy 13+ RawKernel + ExternalStream + CUDA 13 CCCL.")
    else:
        print("[OK] softsplat.py already patched for CuPy 13+.")

    fi_patched = patch_gimmvfi_fi_utils(mods_dir / "fi_utils.py")
    if fi_patched:
        print("[Patched] fi_utils.py guarded against zero-flow NaN on static frames.")

    init_patched = patch_gimmvfi_inr_init(inr_dir / "__init__.py")
    if init_patched:
        print("[Patched] Made unused GIMMVFI_F (FlowFormer) import optional for GIMM-VFI-R-P stability.")

    mod_patched, cfg_patched = patch_gimmvfi_dataclasses(
        mods_dir / "module_config.py",
        inr_dir / "configs.py",
    )
    if mod_patched:
        print("[Patched] module_config.py updated to dataclass field(default_factory=...) for Python 3.11+.")
    if cfg_patched:
        print("[Patched] configs.py updated to dataclass field(default_factory=...) for Python 3.11+.")

    runner_path = write_clean_gimmvfi_runner(repo)
    print(f"[OK] Wrote clean streaming runner: {runner_path}")

    return {
        "softsplat": softsplat_patched,
        "fi_utils": fi_patched,
        "inr_init": init_patched,
        "module_config": mod_patched,
        "configs": cfg_patched,
        "clean_runner": True,
    }


def patch_rife_moviepy(rife_script: str | Path) -> bool:
    """Idempotently comment out unused ``import moviepy.editor`` for MoviePy 2.x compatibility."""
    path = Path(rife_script)
    src = path.read_text(encoding="utf-8")
    patched, n_sub = _MOVIEPY_IMPORT_RE.subn(
        "# import moviepy.editor  # patched: unused import removed for MoviePy 2.x compatibility",
        src,
    )
    if n_sub > 0:
        path.write_text(patched, encoding="utf-8")
        return True
    return False


# ---------------------------------------------------------------------------
# GIMM-VFI Setup, Command Builder & Runner
# ---------------------------------------------------------------------------


def _install_cupy_for_plan(plan: GpuExecutionPlan, *, python_executable: str, force: bool = False) -> None:
    cupy_pkg = plan.gimm_vfi.cupy_package or "cupy-cuda12x"
    if not force and importlib.util.find_spec("cupy") is not None:
        print("[OK] CuPy is already installed in Colab runtime.")
        return

    pip_base = [python_executable, "-m", "pip", "install", "-q", "--no-cache-dir"]
    if force:
        pip_base.append("--force-reinstall")

    try:
        run_cmd([*pip_base, cupy_pkg], label=f"Install {cupy_pkg}")
    except RuntimeError:
        fallback_pkg = "cupy-cuda12x" if cupy_pkg != "cupy-cuda12x" else "cupy-cuda13x"
        run_cmd([*pip_base, fallback_pkg], label=f"Install {fallback_pkg} (fallback)")


def _is_cupy_nvrtc_arch_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "no_binary_for_gpu",
            "nvrtc",
            "cudaerrornokernelimagefordevice",
            "invalid device function",
            "compileerror",
        )
    )


def setup_gimm_vfi(
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    repo_dir: str | Path = DEFAULT_GIMMVFI_DIR,
    python_executable: str | None = None,
) -> InterpRuntime:
    """Idempotently install GIMM-VFI-R-P, apply all 5 patches, download weights & smoke-test CUDA."""
    from huggingface_hub import hf_hub_download  # noqa: PLC0415

    py = python_executable or sys.executable
    repo = Path(repo_dir)

    # 1. Clone GSeanCDAT/GIMM-VFI
    if not (repo / "configs" / "gimmvfi" / "gimmvfi_r_arb.yaml").is_file():
        if repo.exists():
            shutil.rmtree(repo)
        run_cmd(
            ["git", "clone", "--depth", "1", GIMMVFI_REPO_URL, str(repo)],
            label="Clone GIMM-VFI",
        )
    else:
        print(f"[OK] GIMM-VFI already cloned at {repo}")

    # 2. Install ONLY missing lightweight non-PyTorch deps (never run legacy py3.7 requirements.txt!)
    missing_pkgs = [
        pip_name
        for mod_name, pip_name in GIMMVFI_LIGHTWEIGHT_DEPS
        if importlib.util.find_spec(mod_name) is None
    ]
    if missing_pkgs:
        run_cmd(
            [py, "-m", "pip", "install", "-q", "--no-cache-dir", *missing_pkgs],
            label="Install GIMM-VFI lightweight dependencies",
        )
    else:
        print("[OK] All lightweight GIMM-VFI Python packages already installed.")

    if importlib.util.find_spec("timm") is None:
        run_cmd(
            [py, "-m", "pip", "install", "-q", "--no-cache-dir", "--no-deps", "timm"],
            label="Install timm (--no-deps)",
        )

    _install_cupy_for_plan(plan, python_executable=py, force=False)

    # 3. Apply all 5 verified idempotent Colab / CuPy 13+ / Python 3.13 patches
    apply_all_gimmvfi_patches(repo)

    # 4. Download GIMM-VFI-R-P weights from Hugging Face (GSean/GIMM-VFI)
    ckpt_dir = repo / "pretrained_ckpt"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[Weights] Downloading GIMM-VFI-R-P checkpoints from {GIMMVFI_HF_REPO}...")
    for fname in GIMMVFI_WEIGHT_FILES:
        dst = ckpt_dir / fname
        if dst.is_file() and dst.stat().st_size > 0:
            print(f"  [Cached] {fname} ({dst.stat().st_size / 1e6:.1f} MB)")
            continue
        print(f"  [Downloading] {fname} ...")
        hf_hub_download(repo_id=GIMMVFI_HF_REPO, filename=fname, local_dir=str(ckpt_dir))
        if not dst.is_file() or dst.stat().st_size == 0:
            raise RuntimeError(f"Failed to download required GIMM-VFI weight: {dst}")
        print(f"  [OK] {fname} ({dst.stat().st_size / 1e6:.1f} MB)")

    # 5. Live GPU smoke test of full import chain + CuPy softsplat CUDA kernel
    # (with automatic Blackwell sm_120 / CUDA 13 NVRTC CuPy recovery)
    smoke_cmd = [
        py,
        "-c",
        f"import sys; sys.path.insert(0, {str(repo / 'src')!r}); "
        "import torch, cupy, omegaconf, easydict, yacs; "
        "from models import create_model; "
        "from utils.setup import single_setup; "
        "from models.generalizable_INR.modules.softsplat import softsplat; "
        "x = torch.ones(1, 3, 16, 16, device='cuda'); "
        "f = torch.zeros(1, 2, 16, 16, device='cuda'); "
        "m = torch.ones(1, 1, 16, 16, device='cuda'); "
        "y = softsplat(x, f, m, 'linear-zeroeps'); "
        "assert torch.isfinite(y).all(); "
        "print('GIMM-VFI + CuPy SoftSplat CUDA OK | torch', torch.__version__, '| cupy', cupy.__version__)",
    ]

    try:
        summary = run_cmd(
            smoke_cmd,
            cwd=repo,
            env=plan.gimm_vfi.env,
            label="Verify GIMM-VFI & CuPy SoftSplat CUDA kernel",
        )
    except RuntimeError as exc:
        if _is_cupy_nvrtc_arch_error(exc):
            cupy_pkg = plan.gimm_vfi.cupy_package or "cupy-cuda13x"
            print(
                f"[WARNING] CuPy SoftSplat NVRTC/arch test failed on {plan.profile_name}; "
                f"reinstalling {cupy_pkg} for CUDA/Blackwell compatibility..."
            )
            try:
                run_cmd(
                    [py, "-m", "pip", "install", "-q", "--no-cache-dir", "--upgrade", "--force-reinstall", cupy_pkg],
                    label=f"Reinstall {cupy_pkg} for NVRTC compatibility",
                )
                summary = run_cmd(
                    smoke_cmd,
                    cwd=repo,
                    env=plan.gimm_vfi.env,
                    label="Verify GIMM-VFI & CuPy SoftSplat CUDA kernel (retry)",
                )
            except RuntimeError:
                run_cmd(
                    [py, "-m", "pip", "install", "-q", "--no-cache-dir", "--upgrade", f"{cupy_pkg}[ctk]"],
                    label=f"Install {cupy_pkg}[ctk] NVRTC runtime",
                )
                summary = run_cmd(
                    smoke_cmd,
                    cwd=repo,
                    env=plan.gimm_vfi.env,
                    label="Verify GIMM-VFI & CuPy SoftSplat CUDA kernel (ctk retry)",
                )
        else:
            raise

    return InterpRuntime(
        engine="gimm_vfi",
        multi=cfg.interp_multi,
        repo_dir=repo,
        runner_script=repo / "src" / "run_gimmvfi_clean.py",
        verified_summary=summary.strip(),
    )


def build_gimm_vfi_cmd(
    frames_dir: str | Path,
    dst_interp: str | Path,
    target_fps_str: str,
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    is_chunked: bool = False,
    python_executable: str | None = None,
) -> list[str]:
    """Build the clean streaming ``src/run_gimmvfi_clean.py`` CLI command."""
    py = python_executable or sys.executable
    cmd = [
        py,
        "src/run_gimmvfi_clean.py",
        "--source-path",
        str(frames_dir),
        "--output-video",
        str(dst_interp),
        "--fps",
        str(target_fps_str),
        "--ds-factor",
        str(plan.gimm_vfi.ds_factor),
        "--N",
        str(cfg.interp_multi),
        "-m",
        "configs/gimmvfi/gimmvfi_r_arb.yaml",
        "-l",
        "pretrained_ckpt/gimmvfi_r_arb_lpips.pt",
        "--eval",
    ]
    if is_chunked:
        cmd.append("--match-chunk-duration")
    return cmd


def run_gimm_vfi(
    vsr_clip: str | Path,
    dst_interp: str | Path,
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    runtime: InterpRuntime,
    *,
    chunk_idx: int = 0,
    is_chunked: bool = False,
    frames_root: str | Path | None = None,
    expected_w: int | None = None,
    expected_h: int | None = None,
    python_executable: str | None = None,
) -> None:
    """Extract frames to fast local SSD, run streaming GIMM-VFI-R-P, and wipe temp PNGs."""
    if runtime.repo_dir is None:
        raise RuntimeError("GIMM-VFI runtime is missing repo_dir; run setup_interpolator() first.")

    src_path = Path(vsr_clip)
    dst_path = Path(dst_interp)
    clip_info = ffprobe_video(src_path)
    target_fps_frac = clip_info.fps_frac * cfg.interp_multi
    target_fps_str = f"{target_fps_frac.numerator}/{target_fps_frac.denominator}"

    root = Path(frames_root) if frames_root is not None else (cfg.local_tmp_path / "gimm_frames")
    frames_dir = root / f"chunk_{chunk_idx:04d}"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)

    try:
        print(
            f"  [Stage 3: GIMM-VFI-R-P] {cfg.interp_multi}x | ds_factor={plan.gimm_vfi.ds_factor} | "
            f"{float(clip_info.fps_frac):.4f} -> {float(target_fps_frac):.4f} fps ({target_fps_str})"
        )
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(src_path),
                "-start_number",
                "0",
                str(frames_dir / "%08d.png"),
            ],
            label="Stage 3 Extract PNG frames for GIMM-VFI",
        )
        num_pngs = sum(1 for p in frames_dir.iterdir() if p.suffix.lower() == ".png")
        if num_pngs == 0:
            raise RuntimeError(f"FFmpeg extracted 0 PNG frames from {src_path}")
        print(f"  [Extracted] {num_pngs} PNG frames to {frames_dir}")

        gimm_cmd = build_gimm_vfi_cmd(
            frames_dir,
            dst_path,
            target_fps_str,
            cfg,
            plan,
            is_chunked=is_chunked,
            python_executable=python_executable,
        )
        gimm_env = dict(plan.gimm_vfi.env)
        gimm_env.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
        run_cmd(
            gimm_cmd,
            cwd=runtime.repo_dir,
            env=gimm_env,
            label="Stage 3 GIMM-VFI-R-P",
        )
    finally:
        # Always wipe temporary PNGs immediately so Colab's local SSD never fills up
        if frames_dir.exists():
            shutil.rmtree(frames_dir, ignore_errors=True)
            print(f"  [Cleanup] Wiped temporary PNGs: {frames_dir}")

    probe_valid_video(
        dst_path,
        "Stage 3 GIMM-VFI",
        expected_w=expected_w,
        expected_h=expected_h,
    )


# ---------------------------------------------------------------------------
# Practical-RIFE v4.25 Setup, Command Builder & Runner
# ---------------------------------------------------------------------------


def setup_rife(
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    repo_dir: str | Path = DEFAULT_RIFE_DIR,
    python_executable: str | None = None,
) -> InterpRuntime:
    """Idempotently install Practical-RIFE v4.25 without overwriting Colab PyTorch."""
    from huggingface_hub import hf_hub_download  # noqa: PLC0415

    py = python_executable or sys.executable
    repo = Path(repo_dir)

    # 1. Clone Isi-dev/Practical-RIFE
    if not (repo / "inference_video.py").is_file():
        if repo.exists():
            shutil.rmtree(repo)
        run_cmd(
            ["git", "clone", "--depth", "1", RIFE_REPO_URL, str(repo)],
            label="Clone Isi-dev/Practical-RIFE",
        )
    else:
        print(f"[OK] Practical-RIFE already cloned at {repo}")

    # 2. Install NumPy-compatible scikit-video fork without touching PyTorch
    run_cmd(
        [py, "-m", "pip", "install", "-q", "--no-cache-dir", "--no-deps", RIFE_SKVIDEO_URL],
        label="Install NumPy-compatible scikit-video fork",
    )

    # 3. Patch unused `import moviepy.editor` in inference_video.py (breaks on MoviePy 2.x)
    if patch_rife_moviepy(repo / "inference_video.py"):
        print("[Patched] Removed unused 'import moviepy.editor' from inference_video.py")

    # 4. Download RIFE v4.25 weights from Hugging Face (Isi99999/Frame_Interpolation_Models)
    train_log = repo / "train_log"
    train_log.mkdir(parents=True, exist_ok=True)
    print(f"\n[Weights] Downloading RIFE v4.25 files from {RIFE_HF_REPO}...")
    for hf_path, local_name in RIFE_425_FILES:
        dst = train_log / local_name
        if dst.is_file() and dst.stat().st_size > 0:
            print(f"  [Cached] train_log/{local_name} ({dst.stat().st_size / 1e6:.2f} MB)")
            continue
        print(f"  [Downloading] {hf_path} -> train_log/{local_name} ...")
        downloaded = hf_hub_download(repo_id=RIFE_HF_REPO, filename=hf_path)
        shutil.copy2(downloaded, dst)
        if not dst.is_file() or dst.stat().st_size == 0:
            raise RuntimeError(f"Failed to download RIFE v4.25 file: {dst}")
        print(f"  [OK] train_log/{local_name} ({dst.stat().st_size / 1e6:.2f} MB)")

    # 5. Smoke-test imports and confirm PyTorch intact
    summary = run_cmd(
        [
            py,
            "-c",
            f"import sys; sys.path.insert(0, {str(repo)!r}); "
            "import torch, skvideo.io; from train_log.RIFE_HDv3 import Model; "
            "print('Practical-RIFE v4.25 imports OK | torch', torch.__version__)",
        ],
        cwd=repo,
        env=plan.rife.env,
        label="Verify Practical-RIFE v4.25 imports",
    )

    return InterpRuntime(
        engine="rife",
        multi=cfg.interp_multi,
        repo_dir=repo,
        runner_script=repo / "inference_video.py",
        verified_summary=summary.strip(),
    )


def build_rife_cmd(
    vsr_clip: str | Path,
    dst_interp: str | Path,
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    force_fp32: bool = False,
    python_executable: str | None = None,
) -> list[str]:
    """Build GPU/resolution-aware Practical-RIFE v4.25 ``inference_video.py`` flags."""
    py = python_executable or sys.executable
    cmd = [
        py,
        "inference_video.py",
        "--video",
        str(vsr_clip),
        "--output",
        str(dst_interp),
        f"--multi={cfg.interp_multi}",
    ]
    if plan.rife.use_fp16 and not force_fp32:
        cmd.append("--fp16")
    if plan.rife.use_uhd:
        cmd.append("--UHD")
    return cmd


def run_rife(
    vsr_clip: str | Path,
    dst_interp: str | Path,
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    runtime: InterpRuntime,
    *,
    expected_w: int | None = None,
    expected_h: int | None = None,
    python_executable: str | None = None,
) -> None:
    """Run Practical-RIFE v4.25 with automatic FP32 fallback if ``--fp16`` fails."""
    if runtime.repo_dir is None:
        raise RuntimeError("RIFE runtime is missing repo_dir; run setup_interpolator() first.")

    src_path = Path(vsr_clip)
    dst_path = Path(dst_interp)
    clip_info = ffprobe_video(src_path)
    target_fps_frac = clip_info.fps_frac * cfg.interp_multi

    rife_cmd = build_rife_cmd(
        src_path,
        dst_path,
        cfg,
        plan,
        force_fp32=False,
        python_executable=python_executable,
    )
    rife_env = dict(plan.rife.env)
    rife_env.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")

    print(
        f"  [Stage 3: Practical-RIFE v4.25] --multi={cfg.interp_multi} | "
        f"{'UHD (scale=0.5)' if plan.rife.use_uhd else 'scale=1.0'} | "
        f"{'FP16' if plan.rife.use_fp16 else 'FP32'} | "
        f"{float(clip_info.fps_frac):.4f} -> {float(target_fps_frac):.4f} fps"
    )

    try:
        run_cmd(
            rife_cmd,
            cwd=runtime.repo_dir,
            env=rife_env,
            label="Stage 3 Practical-RIFE v4.25",
        )
    except RuntimeError as exc:
        if "--fp16" in rife_cmd:
            print(f"  [WARNING] RIFE --fp16 failed ({exc}); retrying in FP32...")
            dst_path.unlink(missing_ok=True)
            free_gpu_memory()
            rife_cmd_fp32 = build_rife_cmd(
                src_path,
                dst_path,
                cfg,
                plan,
                force_fp32=True,
                python_executable=python_executable,
            )
            run_cmd(
                rife_cmd_fp32,
                cwd=runtime.repo_dir,
                env=rife_env,
                label="Stage 3 Practical-RIFE v4.25 (FP32 fallback)",
            )
        else:
            raise

    probe_valid_video(
        dst_path,
        "Stage 3 Practical-RIFE",
        expected_w=expected_w,
        expected_h=expected_h,
    )


# ---------------------------------------------------------------------------
# Unified Stage 3 Dispatchers
# ---------------------------------------------------------------------------


def setup_interpolator(
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    *,
    gimm_dir: str | Path = DEFAULT_GIMMVFI_DIR,
    rife_dir: str | Path = DEFAULT_RIFE_DIR,
    python_executable: str | None = None,
) -> InterpRuntime:
    """Install only the selected Stage 3 interpolator (or skip cleanly if ``INTERP_MULTI == 1``)."""
    print("=" * 72)
    print(f"STAGE 3 SETUP: INTERP_ENGINE={cfg.interp_engine} | INTERP_MULTI={cfg.interp_multi}x")
    print("=" * 72)

    if cfg.interp_multi == 1:
        print("[SKIP] INTERP_MULTI=1 — frame interpolation is disabled.")
        return InterpRuntime(engine="none", multi=1, verified_summary="skipped")

    if cfg.interp_engine == "gimm_vfi":
        return setup_gimm_vfi(
            cfg,
            plan,
            repo_dir=gimm_dir,
            python_executable=python_executable,
        )
    if cfg.interp_engine == "rife":
        return setup_rife(
            cfg,
            plan,
            repo_dir=rife_dir,
            python_executable=python_executable,
        )
    raise ValueError(f"Unsupported INTERP_ENGINE: {cfg.interp_engine!r}")


def run_interpolator(
    vsr_clip: str | Path,
    dst_interp: str | Path,
    cfg: PipelineConfig,
    plan: GpuExecutionPlan,
    runtime: InterpRuntime,
    *,
    chunk_idx: int = 0,
    is_chunked: bool = False,
    frames_root: str | Path | None = None,
    expected_w: int | None = None,
    expected_h: int | None = None,
    python_executable: str | None = None,
) -> None:
    """Dispatch Stage 3 frame interpolation to GIMM-VFI-R-P or Practical-RIFE v4.25."""
    if cfg.interp_multi == 1 or runtime.engine == "none":
        return
    if runtime.engine != cfg.interp_engine:
        raise ValueError(
            f"InterpRuntime engine ({runtime.engine!r}) does not match "
            f"PipelineConfig.interp_engine ({cfg.interp_engine!r}). Re-run install_models()."
        )
    if cfg.interp_engine == "gimm_vfi":
        run_gimm_vfi(
            vsr_clip,
            dst_interp,
            cfg,
            plan,
            runtime,
            chunk_idx=chunk_idx,
            is_chunked=is_chunked,
            frames_root=frames_root,
            expected_w=expected_w,
            expected_h=expected_h,
            python_executable=python_executable,
        )
        return
    if cfg.interp_engine == "rife":
        run_rife(
            vsr_clip,
            dst_interp,
            cfg,
            plan,
            runtime,
            expected_w=expected_w,
            expected_h=expected_h,
            python_executable=python_executable,
        )
        return
    raise ValueError(f"Unsupported INTERP_ENGINE: {cfg.interp_engine!r}")


__all__ = [
    "GIMMVFI_REPO_URL",
    "GIMMVFI_HF_REPO",
    "GIMMVFI_WEIGHT_FILES",
    "GIMMVFI_LIGHTWEIGHT_DEPS",
    "RIFE_REPO_URL",
    "RIFE_HF_REPO",
    "RIFE_SKVIDEO_URL",
    "RIFE_425_FILES",
    "DEFAULT_GIMMVFI_DIR",
    "DEFAULT_RIFE_DIR",
    "CLEAN_GIMMVFI_RUNNER",
    "InterpRuntime",
    "patch_gimmvfi_softsplat",
    "patch_gimmvfi_fi_utils",
    "patch_gimmvfi_inr_init",
    "patch_gimmvfi_dataclasses",
    "write_clean_gimmvfi_runner",
    "apply_all_gimmvfi_patches",
    "patch_rife_moviepy",
    "setup_gimm_vfi",
    "build_gimm_vfi_cmd",
    "run_gimm_vfi",
    "setup_rife",
    "build_rife_cmd",
    "run_rife",
    "setup_interpolator",
    "run_interpolator",
]
