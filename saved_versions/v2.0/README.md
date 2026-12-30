# Video Restoration, Diffusion Upscaling & Frame Interpolation Pipeline (Google Colab)

A modular, user-friendly, resume-safe Google Colab video restoration pipeline designed for **NVIDIA L4**, **A100 (40GB & 80GB)**, and **Google Colab G4 (RTX PRO 6000 Blackwell 96GB)** GPUs.

Upload **only** [`combo_b_video_pipeline.ipynb`](combo_b_video_pipeline.ipynb) to Google Colab — no custom GitHub repository cloning is required. All modular `pipeline/*.py` sources are bundled inside Cell 1 (collapsed behind a clean Colab form UI) and unpacked automatically at runtime into `/content/video_pipeline/pipeline/`.

---

## Highlights

- **Multi-GPU Auto-Tuning:** Detects **L4**, **A100 40GB**, **A100 80GB**, **Colab G4 (SM 12.0 Blackwell 96GB)**, and **T4** automatically, configuring VRAM/RAM offloading, batch sizes, VAE tiling, and safety guardrails (including preventing the L4 53 GiB RAM OOM crash on FlashVSR+ 4K `base`).
- **Dual Stage 2 Diffusion Upscalers:** Switch cleanly between **FlashVSR+** (`turbo`, `base`, `v1` with Triton block-sparse attention & automatic SDPA fallback) and **SeedVR2** (3B / 7B / 7B Sharp in full **FP16** for A100/G4, **FP8 mixed** & **GGUF** for L4/T4, with automatic BlockSwap, tiled/untiled VAE, and OOM fallback).
- **Dual Stage 3 Frame Interpolators:** Choose **GIMM-VFI-R-P** (with all verified CuPy 13+ / CUDA 13 / Python 3.13 / zero-flow NaN patches), **Practical-RIFE v4.25**, or skip interpolation (`INTERP_MULTI = 1`) to keep native cadence.
- **Built-In DVD / 480i / 720x480 Restoration Toolbox (Tool 1):** Diagnoses non-square pixels (`720x480` 4:3 or anamorphic 16:9, PAL `720x576`, broadcast `640x486`), hard 3:2 telecine (`29.97i -> 23.976p` adaptive IVTC) vs true interlacing (`bwdif`), overscan/letterbox bars (`cropdetect`), and SD Rec.601->Rec.709 color — and fixes them in one click.
- **Guided Form UX & Smart Helpers:** One-click quality presets, numbered Drive file browser (pass `"1"`, `"auto_latest_prepped"`, or a filename with `"Did you mean..."` typo suggestions), `auto_4K` / `auto_1080p` aspect-preserving resolution math, custom `TEST_START_TIME` + `TEST_SECONDS` preview trimming, before/after comparison generator with inline preview, lossless video-copy audio converter/swapper, and Drive checkpoint manager.
- **Resume-Safe & Zero Stale State:** Every chunk is written atomically to Google Drive (`WORK_DIR/chunks/<run_id>/`) and local `/content` temp files are wiped immediately after each chunk. Re-running Cell 3 constructs a fresh `PipelineSession` with zero stale global variables.

---

## 3-Step Quick Start (Google Colab)

1. **Upload Notebook & Source Video**
   - Upload `combo_b_video_pipeline.ipynb` to Google Colab and select **Runtime -> Change runtime type -> L4, A100, or G4 GPU**.
   - Upload your source video(s) into Google Drive (default folder: `MyDrive/upscale/`).
2. **Initialize & Optional DVD/480i Pre-Processing (Cells 1 & 2)**
   - Run **Cell 1** to unpack the bundled `pipeline/` package, mount Drive, view your GPU execution plan, and see a numbered list of videos in `WORK_DIR` (`[1]`, `[2]`, ...).
   - If your source is a **DVD (`720x480` / `720x576`), broadcast capture (`640x486`), interlaced, or letterboxed**, run **Cell 2 (Tool 1)** with `ACTION = "inspect_only"` first, then `"auto_fix_all"` to generate a clean square-pixel progressive `<name>_prepped.mp4` on Drive.
3. **Configure, Install & Run (Cells 3 -> 4 -> 5)**
   - Pick a `QUALITY_PRESET` (or leave `"custom"` to tune every setting) in **Cell 3**.
   - *Tip:* Set `TEST_SECONDS = 10` (and optionally `TEST_START_TIME = "01:15"`) first to preview quality before processing the entire video.
   - Run **Cell 4** (installs *only* the models you selected) and **Cell 5** (runs chunked upscaling, interpolation, final encoding, and optional `AUTO_DISCONNECT`).

---

## Notebook Guide (Cells 1–8)

### Cell 1 — Runtime Bootstrap, Mount Drive & Detect GPU + Drive Video Browser
*Collapsed Colab form cell (`cellView: "form"`) containing the bundled `pipeline/*.py` package.*

| Parameter | Default | Description |
| :--- | :--- | :--- |
| `WORK_DIR` | `"/content/drive/MyDrive/upscale"` | Google Drive folder for inputs, `chunks/`, `comparisons/`, and final outputs. |
| `GPU_PROFILE` | `"auto"` | `"auto"`, `"L4"`, `"A100_40GB"`, `"A100_80GB"`, `"G4"`, or `"T4"`. |
| `MOUNT_DRIVE` | `True` | Mounts `/content/drive` automatically in Colab. |

---

### Cell 2 (Tool 1) — Source Video Inspector & 720x480 / Telecine / Interlace / Crop Fixer
Solves the classic DVD/broadcast restoration problems before feeding video to AI upscalers.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `INPUT_VIDEO` | `"1"` | Filename in `WORK_DIR`, 1-based index (`"1"`), or `"auto_latest_prepped"`. |
| `ACTION` | `"inspect_only"` | `"inspect_only"`, `"auto_fix_all"`, `"ivtc_tff"`, `"ivtc_bff"`, `"deinterlace_tff_2x"`, `"deinterlace_bff_2x"`, `"deinterlace_tff_1x"`, `"deinterlace_bff_1x"`, `"crop_square_only"`. |
| `MANUAL_CROP` | `""` | Optional explicit FFmpeg crop (`"W:H:X:Y"`, e.g. `"704:480:10:0"`). Blank uses multi-point `cropdetect`. |
| `FIX_COLOR_601_TO_709` | `True` | Converts SD Rec.601 color matrix to HD Rec.709 to avoid color/skin-tone shifts when upscaling. |
| `LIGHT_DEBLOCK` | `False` | Optional gentle MPEG-2 deblock + light denoise (`deblock=filter=weak` + `hqdn3d`) that preserves natural film grain. |

Outputs `<name>_prepped.mp4` (or `.mkv` if audio cannot stream-copy into MP4) using visually lossless H.264 (`-crf 14`) with untouched original audio.

---

### Cell 3 (Stage 0) — Pipeline Configuration & Pre-Flight Checks
Creates a fresh `PipelineSession`, applies any selected preset, resolves aspect-preserving canvas dimensions, and validates VRAM/RAM guardrails before spending compute time.

| Group | Parameter | Default | Options |
| :--- | :--- | :--- | :--- |
| **1. Preset & Input** | `QUALITY_PRESET` | `"custom"` | `"custom"`, `"dvd_best_quality"`, `"4k_fast_turbo"`, `"1080p_balanced"`, `"a100_g4_max_fidelity"` |
| | `INPUT_VIDEO` | `"1"` | Exact filename, index (`"1"`), or `"auto_latest_prepped"` (typo suggestions included) |
| | `TARGET_RES` | `"auto_4K"` | `"auto_4K"`, `"auto_1080p"`, `"4K"`, `"1080p"`, `"4K_4:3"`, `"1080p_4:3"` |
| | `GPU_PROFILE` | `"auto"` | `"auto"`, `"L4"`, `"A100_40GB"`, `"A100_80GB"`, `"G4"`, `"T4"` |
| | `USE_DEINTERLACE` | `False` | Quick inline `bwdif=mode=send_field` shortcut *(use Cell 2 / Tool 1 for DVDs & telecine)* |
| **2. Stage 2 Upscaler** | `UPSCALER_ENGINE` | `"flashvsr_plus"` | `"flashvsr_plus"`, `"seedvr2"` |
| | `VSR_MODE` | `"turbo"` | `"turbo"`, `"base"`, `"v1"` *(FlashVSR+ only)* |
| | `TEMPORAL_COMPRESSION` | `4` | `4`, `2`, `1` *(FlashVSR+ only)* |
| | `SEEDVR2_MODEL` | `seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors` | 9 verified FP16, FP8 mixed, and GGUF models (see table below) |
| | `SEEDVR2_COLOR_CORRECTION` | `"lab"` | `"lab"`, `"wavelet"`, `"wavelet_adaptive"`, `"hsv"`, `"adain"`, `"none"` |
| **3. Stage 3 Interp** | `INTERP_ENGINE` | `"gimm_vfi"` | `"gimm_vfi"`, `"rife"` |
| | `INTERP_MULTI` | `2` | `1` *(skip / native FPS)*, `2`, `4` |
| **4. Export & Runtime** | `EXPORT_FORMAT` | `"h265_10bit"` | `"h265_10bit"` (`.mp4` HEVC 10-bit `hvc1`), `"h264_compat"` (`.mp4` H.264 8-bit), `"prores_422_hq"` (`.mov` ProRes 422 HQ 10-bit) |
| | `AUDIO_MODE` | `"copy_original"` | `"copy_original"` *(auto `.mkv` fallback if MP4 rejects codec)*, `"aac_256k"`, `"aac_320k"` |
| | `TEST_START_TIME` | `"0"` | Preview start offset: seconds (`"75"`), `MM:SS` (`"01:15"`), or `HH:MM:SS` |
| | `TEST_SECONDS` | `0` | `0` = full video; `> 0` = preview clip length in seconds |
| | `CHUNK_SECONDS` | `30` | `0` = single pass; `> 0` = resume-safe Drive chunk duration in seconds |
| | `AUTO_DISCONNECT` | `False` | Safely calls `runtime.unassign()` **only after** Drive output size & integrity verify |

#### One-Click Quality Presets

| Preset | Target | Upscaler | Interp | Export / Chunks | Recommended GPUs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`custom`** | Manual | Manual | Manual | Manual | All |
| **`dvd_best_quality`** | `auto_4K` | SeedVR2 7B Sharp FP8 mixed (`lab`) | `1x` (native cadence) | `h265_10bit` / `30s` | L4, A100, G4 |
| **`4k_fast_turbo`** | `auto_4K` | FlashVSR+ `turbo` (`tc=4`) | Practical-RIFE v4.25 `2x` | `h265_10bit` / `30s` | L4, A100, G4 |
| **`1080p_balanced`** | `auto_1080p` | FlashVSR+ `base` (`tc=4`) | GIMM-VFI `2x` | `h265_10bit` / `30s` | L4, A100, G4 |
| **`a100_g4_max_fidelity`** | `auto_4K` | SeedVR2 7B Sharp **FP16** (`lab`) | GIMM-VFI `2x` | `h265_10bit` / `60s` | A100 80GB, G4, A100 40GB |

---

### Cell 4 (Stage 1) — Install Selected Models & Smoke Test
Idempotently clones, patches, downloads verified Hugging Face weights, and smoke-tests **only** the Stage 2 upscaler and Stage 3 interpolator chosen in Cell 3 (preserving Colab's preinstalled CUDA PyTorch/Triton).

---

### Cell 5 (Stage 2) — Run Full Pipeline (Upscale -> Interpolate -> Final Export)
Runs Stage 1 preview trim / optional inline deinterlace -> frame-accurate chunked Stage 2 Upscale + Stage 3 Interpolation with per-chunk ETA and immediate local `/content` SSD cleanup -> Stage 4 Lanczos scale + Rec.709 color tagging + export & audio mux -> atomic Google Drive save & verification -> optional `AUTO_DISCONNECT`.

---

### Cell 6 (Tool 2) — Side-by-Side Before/After Comparison (MP4 + Inline Contact Sheet)
Generates synchronized comparison video and a multi-frame PNG contact sheet in `WORK_DIR/comparisons/` and displays the PNG inline in Colab.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `BEFORE_VIDEO` | `""` | Blank auto-uses active `SESSION.input_path`; or pass filename / index (`"1"`). |
| `AFTER_VIDEO` | `"auto_latest_output"` | Auto-uses `PIPELINE_RESULT.final_output_path` or most recent exported output in `WORK_DIR`. |
| `COMPARE_MODE` | `"side_by_side"` | `"side_by_side"`, `"split_wipe"`, `"stacked"`. |
| `START_TIME` | `"0"` | Start offset (`"0"`, `"45"`, `"01:15"`). |
| `SAMPLE_SECONDS` | `10` | Duration of comparison clip in seconds. |
| `LABEL_LEFT` / `LABEL_RIGHT` | `"Original"` / `"Restored"` | Overlay labels drawn on the comparison clip. |

---

### Cell 7 (Tool 3) — Audio Compatibility Converter (AC-3 -> AAC) & External Audio Swapper
Copies the restored video bit-for-bit (`-c:v copy`, instant with zero quality loss) while converting AC-3/DTS audio to browser-friendly AAC or muxing an external audio track with optional millisecond sync offset.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `VIDEO_FILE` | `""` | Blank skips safely during **Run all**. Set to `"auto_latest_output"`, a filename, or index (`"1"`). |
| `AUDIO_MODE` | `"aac_256k"` | `"aac_256k"`, `"aac_320k"`, `"copy_original"`. |
| `EXTERNAL_AUDIO` | `""` | Optional external audio/video file in `WORK_DIR` (or full path) to replace the audio track. |
| `AUDIO_DELAY_MS` | `0.0` | Sync adjustment in milliseconds (positive delays audio; negative advances audio). |
| `OUTPUT_NAME` | `""` | Optional custom output filename in `WORK_DIR` (blank auto-names). |

---

### Cell 8 (Tool 4) — Google Drive Checkpoint & Cache Manager
Inspects chunk progress and disk usage under `WORK_DIR/chunks/`, with dry-run protection before any deletion.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `ACTION` | `"list"` | `"list"`, `"delete_one"`, `"delete_completed"`, `"delete_all"`. |
| `TARGET_RUN_ID` | `""` | Exact `run_id` or 1-based index (`"1"`) when `ACTION = "delete_one"`. |
| `CONFIRM_DELETE` | `False` | Must be set `True` to delete directories (safe read-only dry-run during **Run all**). |

---

## Verified Google Colab GPU Support Matrix

| Profile | Colab GPU Hardware | Arch / SM | Usable VRAM | Host RAM | FlashVSR+ Auto-Tuning | SeedVR2 Auto-Tuning & Best Precision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`L4`** | `NVIDIA L4` | Ada (`sm_89`) | ~22.0 GiB (24 GB) | ~53 GiB | 4K `turbo`: `decode_every=16`, `--offload-original-cache`, `--serial-tiny-decoder`. 1080p `base`/`turbo`: `decode_every=28`. *(4K `base`/`v1` blocked by RAM OOM guardrail)* | **FP8 mixed / GGUF**; 4K 7B `batch=5, chunk=45, swap=32, swap_io=ON`, tiled VAE `1024px` *(7B FP16 warned: `swap=36, tile=512px`)* |
| **`A100_40GB`** | `NVIDIA A100-SXM4-40GB` | Ampere (`sm_80`) | ~39.6 GiB (40 GB) | ~83.5 GiB | 4K `turbo`: `decode_every=20` (no offload/serial). **4K `base` supported** (`decode_every=16`, KV fits in 83.5 GiB RAM). 1080p: `decode_every=32, offload=never`. | **FP16** *(no native FP8 on Ampere)*; 4K 7B FP16 `batch=5, chunk=81, swap=12`, tiled VAE; 1080p untiled VAE `batch=17` (7B) / `25` (3B) |
| **`A100_80GB`** | `NVIDIA A100-SXM4-80GB` | Ampere (`sm_80`) | ~79.2 GiB (80 GB) | ~167 GiB | 4K `base`: `decode_every=24, offload=auto` (fits in VRAM, no serial/orig offload). 4K `turbo`: `decode_every=32, offload=never`. 1080p: `decode_every=40`. | **Full FP16** (`7b_sharp_fp16`); 4K `batch=17` (7B) / `21` (3B), 1080p `batch=29`/`33`, **0 BlockSwap**, untiled VAE |
| **`G4`** | `NVIDIA RTX PRO 6000 Blackwell Server Edition` | Blackwell (`sm_120`) | ~95.6 GiB (96 GB GDDR7) | ~176 GiB | 4K `base`: `decode_every=28, offload=never`. 4K `turbo`: `decode_every=32, offload=never`. 1080p: `decode_every=48, offload=never`. Live Triton kernel smoke test guards `sm_120`. | **Full FP16** (`7b_sharp_fp16`); 4K `batch=21` (7B) / `25` (3B), 1080p `batch=33`, **0 BlockSwap**, untiled VAE |
| **`T4`** *(fallback)* | `Tesla T4` | Turing (`sm_75`) | ~14.7 GiB (16 GB) | ~12.7 GiB | 1080p `turbo` only (`decode_every=16, offload=always`); 4K / `base` auto-guarded. | 1080p + `3b-Q8_0.gguf` only (`batch=5`, heavy BlockSwap + `512px` VAE tiles) |

*Stage 3 note:* Across **all** GPUs (including A100-80GB and G4), **GIMM-VFI** keeps `ds_factor = 0.25` (4K) / `0.5` (1080p) and **RIFE v4.25** keeps `--UHD` at 4K because those parameters match optical-flow receptive field scale, not just VRAM.

---

## Supported Models Reference

### Stage 2 Upscalers
- **FlashVSR+** (`OpenImagingLab/FlashVSR_Plus`, HF: `ruchangyao/FlashVSR_plus` for `turbo`/`base`, `JunhaoZhuang/FlashVSR-v1.1` for `v1`):
  - Uses custom Triton block-sparse attention (`operators/flashvsr_attn`, `--attn-kernel triton_block_sparse`) with clean SDPA fallback (`--hardware-profile generic`).
  - Automatic divisible-by-128 canvas calculation (`auto_4K` / `auto_1080p`) cleanly scaled to exact target dimensions via Lanczos in Stage 4.
- **SeedVR2** (`numz/ComfyUI-SeedVR2_VideoUpscaler` standalone `inference_cli.py`, shared VAE `ema_vae_fp16.safetensors`):
  - **FP16 (Best on A100 40GB/80GB & Colab G4):**
    - `seedvr2_ema_7b_sharp_fp16.safetensors`
    - `seedvr2_ema_7b_fp16.safetensors`
    - `seedvr2_ema_3b_fp16.safetensors`
  - **FP8 Mixed / FP8 (Best on L4):**
    - `seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors`
    - `seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors`
    - `seedvr2_ema_3b_fp8_e4m3fn.safetensors`
  - **GGUF (Low-VRAM L4 / T4):**
    - `seedvr2_ema_3b-Q8_0.gguf`
    - `seedvr2_ema_7b_sharp-Q4_K_M.gguf`
    - `seedvr2_ema_7b-Q4_K_M.gguf`

### Stage 3 Frame Interpolators
- **GIMM-VFI-R-P** (`GSeanCDAT/GIMM-VFI`, HF: `GSean/GIMM-VFI`): Bundled with idempotent patches for CuPy 13+ (`RawKernel` + `ExternalStream` + CUDA 13 `include/cccl`), Python 3.11+/3.13 `@dataclass` `field(default_factory=...)`, `fi_utils.py` zero-flow NaN guard, optional `GIMMVFI_F` import, and a clean full-frame streaming FFmpeg pipe runner (`src/run_gimmvfi_clean.py`).
- **Practical-RIFE v4.25** (`Isi-dev/Practical-RIFE`, HF: `Isi99999/Frame_Interpolation_Models`): NumPy-compatible `scikit-video` fork, MoviePy 2.x unused import patch, `--fp16` with automatic FP32 fallback, and `--UHD` on 4K tiers.

---

## Solving the 720x480 / DVD / Broadcast Workflow

1. Run **Cell 2 (Tool 1)** with `INPUT_VIDEO = "1"` and `ACTION = "inspect_only"`.
   - **NTSC DVD 4:3 (`720x480`, SAR `8:9` or `10:11`) + hard 3:2 telecine (`29.97i` TFF):** Tool 1 detects repeated fields & TFF combing, overscan crop (e.g. `crop=704:480:10:0`), non-square pixels, and Rec.601 color, recommending `ivtc_tff` -> clean `640x480` square-pixel `23.976p`.
   - **Anamorphic 16:9 DVD (`720x480`, SAR `32:27`):** Tool 1 computes `854x480` square pixels and recommends `16:9` (`auto_4K` / `4K`).
   - **PAL DVD (`720x576`) & Broadcast (`640x486`):** Normalized cleanly to `768x576` / `1024x576` or `640x480` square pixels.
2. Re-run **Cell 2** with `ACTION = "auto_fix_all"` (optionally setting `MANUAL_CROP` or `LIGHT_DEBLOCK = True`).
3. In **Cell 3 (Stage 0)**, set `INPUT_VIDEO = "auto_latest_prepped"` and `TARGET_RES = "auto_4K"` (or `"auto_1080p"`). `auto_*` preserves 4:3 (`2880x2160` / `1440x1080`), 16:9, and cinema aspect ratios without center-cropping.

---

## Repository Structure & Developer Workflow

```text
.
├── pipeline/
│   ├── __init__.py        # Public package exports
│   ├── config.py          # Immutable PipelineConfig, presets, auto aspect math, Drive file resolver
│   ├── gpu.py             # HardwareInfo & multi-GPU planner (L4, A100 40G/80G, G4, T4, Generic)
│   ├── media_tools.py     # FFprobe, 720x480/idet/cropdetect inspector, pre-processor, trim & compare
│   ├── upscalers.py       # FlashVSR+ & SeedVR2 setup, weights, CLI builders, OOM recovery
│   ├── interpolators.py   # GIMM-VFI (all 5 Colab/CuPy/Py3.13 patches) & Practical-RIFE v4.25
│   ├── encoding.py        # Chunking, resume manifest, Stage 4 export (H.265/H.264/ProRes), audio tool
│   └── runner.py          # High-level notebook cell entrypoints & PipelineSession orchestration
├── build_notebook.py      # Bundles pipeline/*.py into self-contained combo_b_video_pipeline.ipynb
├── combo_b_video_pipeline.ipynb  # Ready-to-upload Google Colab notebook
├── validate_pipeline.py   # Automated regression, multi-GPU, 720x480 & unpack test suite
└── README.md
```

### Rebuilding & Validating Locally (Windows / Linux — No GPU Required)

After editing any module in `pipeline/*.py` or `build_notebook.py`:

```bash
python build_notebook.py
python validate_pipeline.py
```

`build_notebook.py` re-embeds every `pipeline/*.py` module byte-for-byte into Cell 1 of `combo_b_video_pipeline.ipynb`, checks every cell with `ast.parse()` under strict `SyntaxWarning` checking, and writes valid Jupyter Notebook v4 JSON ready for direct Google Colab upload.
