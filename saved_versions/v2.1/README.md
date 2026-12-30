# Video Restoration, Diffusion Upscaling & Frame Interpolation Pipeline (v2.1 — Google Colab)

A modular, user-friendly, resume-safe Google Colab studio for **90s/2000s music video & DVD restoration**, diffusion upscaling, and frame interpolation — designed for **NVIDIA L4**, **A100 (40GB & 80GB)**, and **Google Colab G4 (RTX PRO 6000 Blackwell 96GB)** GPUs.

Upload **only** [`combo_b_video_pipeline.ipynb`](combo_b_video_pipeline.ipynb) to Google Colab — no custom GitHub repository cloning is required. All **10** modular `pipeline/*.py` source files are bundled inside Cell 1 (collapsed behind a clean Colab form UI) and unpacked automatically at runtime into `/content/video_pipeline/pipeline/`.

> **Saved v2.0 Release Archive:** The previous verified v2.0 release is preserved untouched at [`combo_b_video_pipeline_v2.0.ipynb`](combo_b_video_pipeline_v2.0.ipynb) and [`saved_versions/v2.0/`](saved_versions/v2.0/).

---

## Highlights

- **Multi-GPU Auto-Tuning:** Detects **L4**, **A100 40GB**, **A100 80GB**, **Colab G4 (SM 12.0 Blackwell 96GB)**, and **T4** automatically, configuring VRAM/RAM offloading, batch sizes, VAE tiling, and safety guardrails (including preventing the L4 53 GiB RAM OOM crash on FlashVSR+ 4K `base`).
- **Dual Stage 2 Diffusion Upscalers:** Switch cleanly between **FlashVSR+** (`turbo`, `base`, `v1` with Triton block-sparse attention & automatic SDPA fallback) and **SeedVR2** (3B / 7B / 7B Sharp in full **FP16** for A100/G4, **FP8 mixed** & **GGUF** for L4/T4, with automatic BlockSwap, tiled/untiled VAE, and OOM fallback).
- **Dual Stage 3 Frame Interpolators:** Choose **GIMM-VFI-R-P** (with all verified CuPy 13+ / CUDA 13 / Python 3.13 / zero-flow NaN patches), **Practical-RIFE v4.25**, or skip interpolation (`INTERP_MULTI = 1`) to keep native cadence.
- **Lossless `VIDEO_TS` / `.iso` -> MKV DVD Toolbox (Tool 0 + Standalone Windows/Linux CLI):** Title-accurate lossless extraction (MakeMKV `makemkvcon64.exe` on Windows, `lsdvd` + `mplayer -dumpstream` + `mkvmerge` / `ogmtools` on Colab Linux, plus pure-Python offline `.IFO` fallback parser), Greatest Hits chapter splitting, and `-fflags +genpts -c copy` timestamp repair.
- **DVD / 480i / 720x480 Inspector & Fixer (Tool 1):** Diagnoses non-square pixels (`720x480` 4:3 or anamorphic 16:9, PAL `720x576`, broadcast `640x486`), hard 3:2 telecine (`29.97i -> 23.976p` adaptive IVTC) vs true interlacing (`bwdif`), overscan/letterbox bars (`cropdetect`), and SD Rec.601->Rec.709 color — and fixes them in one click.
- **90s/2000s Music Video Cleanup & Diagnostics Suite (Tool 2):** 6-frame cadence contact sheet + 4-way comparison clip (`Raw` vs `IVTC` vs `bwdif TFF` vs `bwdif BFF`), TV logo coordinate grid + `delogo`, NTSC 7.5 IRE broadcast levels QC + waveform/vectorscope PNG, black-slate detection/trimming, and analog cleanup presets (`chromashift`, `chromanr` rainbow removal, `deband`, `deblock`, `hqdn3d`, VHS bottom-bar crop).
- **35mm Film Grain Finishing & Multi-Video Batch Queue (Stage 0–2):** Optional authentic **luma-only** monochrome 35mm grain (`noise=c0s=4|7|11:c0f=t+u`) applied strictly *after* final Lanczos scaling, plus `INPUT_VIDEO = "1,2"` or `"batch_all"` sequential batch processing (models installed once; `AUTO_DISCONNECT` runs only after the final video finishes).
- **Audio Studio (Tool 4):** Instant `-c:v copy` AC-3/DTS -> AAC conversion, 2-pass EBU R128 loudness normalization (`-14` / `-16` / `-23` LUFS), and studio FLAC/WAV **FFT cross-correlation auto-sync** with optional **PAL 4.096% speed correction** (`25fps <-> 23.976fps`).

---

## 3-Step Quick Start (Google Colab)

1. **Upload Notebook & Source Media**
   - Upload `combo_b_video_pipeline.ipynb` to Google Colab and select **Runtime -> Change runtime type -> L4, A100, or G4 GPU**.
   - Upload your video(s) (or a `VIDEO_TS` folder / `.iso` DVD image) into Google Drive (default folder: `MyDrive/upscale/`).
2. **Initialize & Optional Pre-Processing (Cells 1 -> 2 -> 3 -> 4)**
   - Run **Cell 1** to unpack all 10 bundled `pipeline/*.py` modules, mount Drive, view your GPU execution plan, and see a numbered list of videos in `WORK_DIR` (`[1]`, `[2]`, ...).
   - *(Optional)* **Cell 2 (Tool 0):** Extract lossless `.mkv` files from a `VIDEO_TS` folder / `.iso` or split multi-MV compilations by chapter.
   - *(Optional)* **Cell 3 (Tool 1):** Inspect (`inspect_only`) and fix (`auto_fix_all`) `720x480` / `720x576` / `640x486` non-square pixels, telecine IVTC, interlacing, overscan bars, and Rec.601->Rec.709 color.
   - *(Optional)* **Cell 4 (Tool 2):** Diagnose cadence/field order, remove analog chroma bleed/rainbow/banding/TV bugs, check broadcast 7.5 IRE levels, or trim black slates.
3. **Configure, Install & Run (Cells 5 -> 6 -> 7)**
   - Pick a `QUALITY_PRESET` (or leave `"custom"` to tune every setting) in **Cell 5**. Pass a single video (`"1"`, `"auto_latest_prepped"`, `"auto_latest_cleaned"`) or a batch queue (`"1,2"`, `"batch_all"`).
   - *Tip:* Set `TEST_SECONDS = 10` (and optionally `TEST_START_TIME = "01:15"`) first to preview quality before processing the entire video.
   - Run **Cell 6** (installs *only* selected models once) and **Cell 7** (runs chunked upscaling, interpolation, final encoding, and optional `AUTO_DISCONNECT`).

---

## Notebook Guide (Cells 1–10)

### Cell 1 — Runtime Bootstrap, Mount Drive & Detect GPU + Drive Video Browser
*Collapsed Colab form cell (`cellView: "form"`) containing all 10 bundled `pipeline/*.py` modules.*

| Parameter | Default | Description |
| :--- | :--- | :--- |
| `WORK_DIR` | `"/content/drive/MyDrive/upscale"` | Google Drive folder for inputs, `chunks/`, `comparisons/`, `diagnostics/`, and final outputs. |
| `GPU_PROFILE` | `"auto"` | `"auto"`, `"L4"`, `"A100_40GB"`, `"A100_80GB"`, `"G4"`, or `"T4"`. |
| `MOUNT_DRIVE` | `True` | Mounts `/content/drive` automatically in Colab. |

---

### Cell 2 (Tool 0 — Optional) — Lossless DVD (`VIDEO_TS` / `.iso`) -> MKV Extractor & Chapter Splitter
Extracts lossless title-accurate `.mkv` files without raw VOB corruption, splits compilation DVDs by chapter, or fixes broken MPEG-2/broadcast timestamps. Leave `SOURCE_PATH` blank to skip safely during **Run all**.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `SOURCE_PATH` | `""` | Blank skips during Run all. Pass `"auto_find_dvd"`, a `VIDEO_TS` folder / `.iso` path, or index (`"1"`) for `split_chapters` / `remux_fix_timestamps`. |
| `ACTION` | `"inspect_only"` | `"inspect_only"`, `"extract_mkv"`, `"extract_and_split_chapters"`, `"split_chapters"`, `"remux_fix_timestamps"`. |
| `TITLES` | `"all"` | `"all"` or comma-separated title IDs (e.g. `"1"`, `"1,2"`). |
| `MIN_DURATION_SEC` | `60` | Minimum title length (seconds) to extract when `TITLES = "all"`. |
| `MIN_CHAPTER_SEC` | `30` | Minimum chapter length (seconds) kept during chapter splitting. |
| `DVD_BACKEND` | `"auto"` | `"auto"`, `"makemkv"`, `"mplayer_mkvmerge"`, `"ffmpeg_dvdvideo"`. |
| `AUDIO_TRACK_INDEX` | `-1` | `-1` keeps all audio streams; `0`, `1`, ... picks one stream during `remux_fix_timestamps`. |
| `OUTPUT_SUBDIR` | `""` | Optional subfolder inside `WORK_DIR` for extracted MKVs (blank saves directly in `WORK_DIR`). |

---

### Cell 3 (Tool 1 — Optional) — Source Video Inspector & 720x480 / Telecine / Interlace / Crop Fixer
Solves classic DVD/broadcast geometry and cadence problems before feeding video to AI upscalers.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `INPUT_VIDEO` | `"1"` | Filename in `WORK_DIR`, 1-based index (`"1"`), or `"auto_latest_prepped"`. |
| `ACTION` | `"inspect_only"` | `"inspect_only"`, `"auto_fix_all"`, `"ivtc_tff"`, `"ivtc_bff"`, `"deinterlace_tff_2x"`, `"deinterlace_bff_2x"`, `"deinterlace_tff_1x"`, `"deinterlace_bff_1x"`, `"crop_square_only"`. |
| `MANUAL_CROP` | `""` | Optional explicit FFmpeg crop (`"W:H:X:Y"`, e.g. `"704:480:10:0"`). Blank uses multi-point `cropdetect`. |
| `FIX_COLOR_601_TO_709` | `True` | Converts SD Rec.601 color matrix to HD Rec.709 to avoid color/skin-tone shifts when upscaling. |
| `LIGHT_DEBLOCK` | `False` | Optional gentle MPEG-2 deblock + light denoise (`deblock=filter=weak` + `hqdn3d`) that preserves natural grain. |

Outputs `<name>_prepped.mp4` (or `.mkv` if audio cannot stream-copy into MP4) using visually lossless H.264 (`-crf 14`) with untouched original audio.

---

### Cell 4 (Tool 2 — Optional) — 90s/2000s Music Video Cleanup, Cadence Diagnostic, Logo Grid & Broadcast QC
Specialized analog & broadcast restoration toolbox. Leave `INPUT_VIDEO` blank to skip safely during **Run all**. Diagnostic PNGs are saved under `WORK_DIR/diagnostics/` and displayed inline in Colab.

| Group | Parameter | Default | Options / Notes |
| :--- | :--- | :--- | :--- |
| **1. Action & Preset** | `INPUT_VIDEO` | `""` | Blank skips safely during Run all. Pass filename, index (`"1"`), or `"auto_latest_prepped"`. |
| | `ACTION` | `"cadence_diagnostic"` | `"apply_cleanup"`, `"cadence_diagnostic"`, `"logo_grid"`, `"broadcast_levels_qc"`, `"detect_slate"`, `"trim_slate"`. |
| | `MV_PRESET` | `"dvd_mpeg2_cleanup"` | `"custom"`, `"dvd_mpeg2_cleanup"`, `"vhs_analog_tape"`, `"digibeta_broadcast"`, `"tv_rip_delogo"`, `"low_bitrate_web_vcd"`. |
| **2. Cleanup Controls** | `VHS_BOTTOM_CROP_PX` | `0` | Bottom head-switching noise crop (`0`–`24` px). |
| | `SIDE_OVERSCAN_CROP_PX` | `0` | Left/right analog overscan crop (px per side). |
| | `CHROMA_SHIFT_X` / `CHROMA_SHIFT_Y` | `0.0` / `0.0` | Horizontal/vertical analog color-bleed shift (`chromashift`). |
| | `FIX_RAINBOW` | `False` | Chroma rainbow/dot-crawl reduction (`chromanr`, leaves luma untouched). |
| | `DEBAND` | `False` | Removes 8-bit MPEG-2 sky/fade banding (`deband`). |
| | `DEBLOCK` | `"none"` | `"none"`, `"weak"`, `"strong"` (`deblock`). |
| | `DENOISE_STRENGTH` | `"none"` | `"none"`, `"light"`, `"medium"` (`hqdn3d`). |
| | `DELOGO_RECT` | `""` | TV bug/logo box `"x:y:w:h"` (use `ACTION = "logo_grid"` first to read coordinates!). |
| | `FIX_BROADCAST_LEVELS` | `"none"` | `"none"`, `"ntsc_pedestal_7_5_ire"`, `"full_to_tv"`, `"tv_to_full"`. |
| | `FIX_COLOR_601_TO_709` | `False` | Rec.601 -> Rec.709 color matrix fix during cleanup pass. |
| **3. Diagnostics & Slate** | `DIAGNOSTIC_TIMESTAMP` | `"00:00:25"` | Timestamp for cadence sheet, logo grid, and broadcast scopes. |
| | `CREATE_4WAY_CLIP` | `True` | Also renders a 5s 4-way clip (`Raw` vs `IVTC` vs `bwdif TFF` vs `bwdif BFF`). |
| | `GRID_STEP` | `64` | Grid spacing in pixels for `logo_grid` (`drawgrid`). |
| | `MIN_BLACK_SEC` | `0.5` | Minimum dead-black slate duration (`blackdetect`). |
| | `LOSSLESS_TRIM` | `False` | Uses keyframe `-c copy` when trimming slates (`False` = frame-accurate CRF 14). |

---

### Cell 5 (Stage 0) — Pipeline Configuration, 35mm Film Grain, Batch Queue & Pre-Flight Checks
Creates a fresh `PipelineSession`, applies any selected preset, resolves aspect-preserving canvas dimensions, queues single or batch videos, and validates VRAM/RAM guardrails before spending compute time.

| Group | Parameter | Default | Options |
| :--- | :--- | :--- | :--- |
| **1. Preset & Input** | `QUALITY_PRESET` | `"custom"` | `"custom"`, `"dvd_best_quality"`, `"4k_fast_turbo"`, `"1080p_balanced"`, `"a100_g4_max_fidelity"` |
| | `INPUT_VIDEO` | `"1"` | Single (`"1"`, `"video.mkv"`, `"auto_latest_prepped"`, `"auto_latest_cleaned"`) **or batch** (`"1,2"`, `"song1.mkv, song2.mkv"`, `"batch_all"`) |
| | `TARGET_RES` | `"auto_4K"` | `"auto_4K"`, `"auto_1080p"`, `"4K"`, `"1080p"`, `"4K_4:3"`, `"1080p_4:3"` |
| | `GPU_PROFILE` | `"auto"` | `"auto"`, `"L4"`, `"A100_40GB"`, `"A100_80GB"`, `"G4"`, `"T4"` |
| | `USE_DEINTERLACE` | `False` | Quick inline `bwdif=mode=send_field` shortcut *(use Cell 3 / Tool 1 for DVDs & telecine)* |
| **2. Stage 2 Upscaler** | `UPSCALER_ENGINE` | `"flashvsr_plus"` | `"flashvsr_plus"`, `"seedvr2"` |
| | `VSR_MODE` | `"turbo"` | `"turbo"`, `"base"`, `"v1"` *(FlashVSR+ only)* |
| | `TEMPORAL_COMPRESSION` | `4` | `4`, `2`, `1` *(FlashVSR+ only)* |
| | `SEEDVR2_MODEL` | `seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors` | 9 verified FP16, FP8 mixed, and GGUF models (see table below) |
| | `SEEDVR2_COLOR_CORRECTION` | `"lab"` | `"lab"`, `"wavelet"`, `"wavelet_adaptive"`, `"hsv"`, `"adain"`, `"none"` |
| **3. Stage 3 Interp** | `INTERP_ENGINE` | `"gimm_vfi"` | `"gimm_vfi"`, `"rife"` |
| | `INTERP_MULTI` | `2` | `1` *(skip / native FPS)*, `2`, `4` |
| **4. Export & Runtime** | `EXPORT_FORMAT` | `"h265_10bit"` | `"h265_10bit"` (`.mp4` HEVC 10-bit `hvc1`), `"h264_compat"` (`.mp4` H.264 8-bit), `"prores_422_hq"` (`.mov` ProRes 422 HQ 10-bit) |
| | `FILM_GRAIN` | `"none"` | `"none"`, `"subtle_35mm"` (`c0s=4`), `"medium_35mm"` (`c0s=7`), `"heavy_35mm"` (`c0s=11`) — luma-only grain applied *after* Lanczos scaling |
| | `AUDIO_MODE` | `"copy_original"` | `"copy_original"` *(auto `.mkv` fallback if MP4 rejects codec)*, `"aac_256k"`, `"aac_320k"` |
| | `NORMALIZE_LUFS` | `"off"` | `"off"`, `"-14"`, `"-16"`, `"-23"` *(2-pass EBU R128 `loudnorm` during Stage 4)* |
| | `TEST_START_TIME` | `"0"` | Preview start offset: seconds (`"75"`), `MM:SS` (`"01:15"`), or `HH:MM:SS` |
| | `TEST_SECONDS` | `0` | `0` = full video; `> 0` = preview clip length in seconds |
| | `CHUNK_SECONDS` | `30` | `0` = single pass; `> 0` = resume-safe Drive chunk duration in seconds |
| | `AUTO_DISCONNECT` | `False` | Safely calls `runtime.unassign()` **only after** Drive output(s) verify (deferred until end of batch) |

#### One-Click Quality Presets

| Preset | Target | Upscaler | Interp | Export / Chunks | Recommended GPUs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`custom`** | Manual | Manual | Manual | Manual | All |
| **`dvd_best_quality`** | `auto_4K` | SeedVR2 7B Sharp FP8 mixed (`lab`) | `1x` (native cadence) | `h265_10bit` / `30s` | L4, A100, G4 |
| **`4k_fast_turbo`** | `auto_4K` | FlashVSR+ `turbo` (`tc=4`) | Practical-RIFE v4.25 `2x` | `h265_10bit` / `30s` | L4, A100, G4 |
| **`1080p_balanced`** | `auto_1080p` | FlashVSR+ `base` (`tc=4`) | GIMM-VFI `2x` | `h265_10bit` / `30s` | L4, A100, G4 |
| **`a100_g4_max_fidelity`** | `auto_4K` | SeedVR2 7B Sharp **FP16** (`lab`) | GIMM-VFI `2x` | `h265_10bit` / `60s` | A100 80GB, G4, A100 40GB |

---

### Cell 6 (Stage 1) — Install Selected Models & Smoke Test
Idempotently clones, patches, downloads verified Hugging Face weights, and smoke-tests **only** the Stage 2 upscaler and Stage 3 interpolator chosen in Cell 5 (preserving Colab's preinstalled CUDA PyTorch/Triton). Shared across all videos in a batch queue.

---

### Cell 7 (Stage 2) — Run Full Pipeline (Single Video or Batch Queue -> Final Export)
Runs Stage 1 preview trim / optional inline deinterlace -> frame-accurate chunked Stage 2 Upscale + Stage 3 Interpolation with per-chunk ETA and immediate local `/content` SSD cleanup -> Stage 4 Lanczos scale + optional 35mm film grain + Rec.709 color tagging + export & audio mux -> atomic Google Drive save & verification -> optional `AUTO_DISCONNECT`.

---

### Cell 8 (Tool 3) — Before/After Visual Comparison (MP4 + Inline Contact Sheet)
Generates synchronized comparison video and a multi-frame PNG contact sheet in `WORK_DIR/comparisons/` and displays the PNG inline in Colab.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `BEFORE_VIDEO` | `""` | Blank auto-uses active `SESSION` input; or pass filename / index (`"1"`). |
| `AFTER_VIDEO` | `"auto_latest_output"` | Auto-uses `PIPELINE_RESULT` output or most recent exported output in `WORK_DIR`. |
| `COMPARE_MODE` | `"side_by_side"` | `"side_by_side"`, `"split_wipe"`, `"stacked"`. |
| `START_TIME` | `"0"` | Start offset (`"0"`, `"45"`, `"01:15"`). |
| `SAMPLE_SECONDS` | `10` | Duration of comparison clip in seconds. |
| `LABEL_LEFT` / `LABEL_RIGHT` | `"Original"` / `"Restored"` | Overlay labels drawn on the comparison clip. |

---

### Cell 9 (Tool 4) — Audio Studio: AC-3 -> AAC, 2-Pass Loudnorm & Studio FLAC/WAV Auto-Sync
Copies the restored video bit-for-bit (`-c:v copy`, instant with zero quality loss) while converting AC-3/DTS to AAC, running 2-pass EBU R128 loudness normalization, or auto-syncing an external studio FLAC/WAV master. Leave `VIDEO_FILE` blank to skip safely during **Run all**.

| Parameter | Default | Options / Notes |
| :--- | :--- | :--- |
| `VIDEO_FILE` | `""` | Blank skips safely during Run all. Set to `"auto_latest_output"`, a filename, or index (`"1"`). |
| `AUDIO_MODE` | `"aac_320k"` | `"copy_original"`, `"aac_256k"`, `"aac_320k"`. |
| `NORMALIZE_LUFS` | `"off"` | `"off"`, `"-14"`, `"-16"`, `"-23"` *(2-pass EBU R128 `loudnorm` with `-ar 48000`)*. |
| `EXTERNAL_AUDIO` | `""` | Optional external studio FLAC/WAV/M4A file in `WORK_DIR` (or full path). |
| `AUTO_SYNC` | `False` | Uses FFT cross-correlation to automatically find the exact millisecond offset against the video's guide track. |
| `FIX_PAL_SPEEDUP` | `False` | Corrects PAL 4.096% (`25fps <-> 23.976fps`) speed drift between European DVD video & NTSC studio audio. |
| `PITCH_PRESERVING` | `True` | `True` uses `atempo` (preserves musical pitch); `False` uses `asetrate+aresample` (analog pitch+tempo). |
| `AUDIO_DELAY_MS` | `0.0` | Manual sync offset in milliseconds (overrides `AUTO_SYNC` if non-zero). |
| `OUTPUT_NAME` | `""` | Optional custom output filename in `WORK_DIR` (blank auto-names). |

---

### Cell 10 (Tool 5) — Google Drive Checkpoint & Cache Manager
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

## Standalone Local CLI: Lossless `VIDEO_TS` / `.iso` -> MKV (Windows & Linux)

You can also run the lossless DVD extractor directly on your own Windows PC (using MakeMKV `makemkvcon64.exe` when installed, or offline `.IFO` inspection + FFmpeg/MKVToolNix) before uploading clean MKVs to Google Drive:

```bash
# Inspect titles, chapters & audio tracks in a VIDEO_TS folder or .iso
python -m pipeline.dvd_tools inspect "D:\DVDs\MyMusicVideoDVD\VIDEO_TS"

# Extract all titles >= 60s losslessly to MKV
python -m pipeline.dvd_tools extract "D:\DVDs\MyMusicVideoDVD\VIDEO_TS" "D:\Rips" --min-duration 60

# Split a multi-video Greatest Hits MKV into individual lossless per-chapter MKVs
python -m pipeline.dvd_tools split-chapters "D:\Rips\title00.mkv" "D:\Rips\songs" --min-chapter 30

# Losslessly remux a raw .vob / .ts / .mpg and regenerate broken timestamps
python -m pipeline.dvd_tools remux "D:\Rips\clip.vob" --output "D:\Rips\clip_fixed.mkv"
```

---

## Solving the 720x480 / 90s–2000s Music Video Restoration Workflow

1. **(If starting from DVD `VIDEO_TS` / `.iso`):** Run **Cell 2 (Tool 0)** (`extract_mkv` or `extract_and_split_chapters`) so you start with clean, lossless, timestamp-accurate MKVs.
2. **Inspect Geometry & Cadence:** Run **Cell 3 (Tool 1)** with `ACTION = "inspect_only"` (and optionally **Cell 4 / Tool 2** with `ACTION = "cadence_diagnostic"` for a visual 6-frame sheet + 4-way clip).
   - **NTSC DVD 4:3 (`720x480`, SAR `8:9` or `10:11`) + hard 3:2 telecine (`29.97i` TFF):** Auto-fixes via `ivtc_tff` -> clean `640x480` square-pixel `23.976p` with overscan cropped and Rec.601->Rec.709 color.
   - **Anamorphic 16:9 DVD (`720x480`, SAR `32:27`), PAL DVD (`720x576`), Broadcast (`640x486`):** Automatically normalized to square pixels (`854x480`, `768x576`/`1024x576`, or `640x480`).
3. **(Optional Analog/TV Cleanup):** Run **Cell 4 (Tool 2)** to fix VHS bottom head-switching bars, chroma bleed, rainbowing, 8-bit banding, MTV/VH1 watermarks (`logo_grid` -> `DELOGO_RECT`), 7.5 IRE broadcast black levels, or dead-black slates.
4. **Upscale, Grain & Audio Master:** In **Cell 5 (Stage 0)**, set `INPUT_VIDEO = "auto_latest_prepped"` (or `"auto_latest_cleaned"` or `"batch_all"`), `TARGET_RES = "auto_4K"`, and optionally `FILM_GRAIN = "subtle_35mm"`. After **Cell 7** finishes, inspect with **Cell 8 (Tool 3)** and optionally swap in a studio FLAC/WAV master with **Cell 9 (Tool 4)**.

---

## Repository Structure & Developer Workflow

```text
.
├── pipeline/
│   ├── __init__.py          # Public package exports (v2.1.0, lazy PEP 562 dvd_tools/mv_tools)
│   ├── config.py            # Immutable PipelineConfig, presets, film grain, auto aspect math, batch resolver
│   ├── gpu.py               # HardwareInfo & multi-GPU planner (L4, A100 40G/80G, G4, T4, Generic)
│   ├── media_tools.py       # FFprobe, 720x480/idet/cropdetect inspector, pre-processor, trim & compare
│   ├── dvd_tools.py         # Lossless VIDEO_TS/.iso -> MKV extractor, chapter splitter, remuxer & CLI
│   ├── mv_tools.py          # 90s/2000s MV cleanup, cadence 4-way, logo grid, broadcast QC, 35mm grain & FFT audio sync
│   ├── upscalers.py         # FlashVSR+ & SeedVR2 setup, weights, CLI builders, OOM recovery
│   ├── interpolators.py     # GIMM-VFI (all 5 Colab/CuPy/Py3.13 patches) & Practical-RIFE v4.25
│   ├── encoding.py          # Chunking, resume manifest, Stage 4 export (+ 35mm grain & loudnorm), audio tool
│   └── runner.py            # High-level notebook cell entrypoints, batch queue & PipelineSession orchestration
├── build_notebook.py        # Bundles all 10 pipeline/*.py modules into self-contained combo_b_video_pipeline.ipynb
├── combo_b_video_pipeline.ipynb       # Latest v2.1 ready-to-upload Google Colab notebook
├── combo_b_video_pipeline_v2.0.ipynb  # Frozen v2.0 archive copy
├── saved_versions/v2.0/     # Complete frozen v2.0 snapshot
├── validate_pipeline.py     # Automated regression, multi-GPU, 720x480, DVD, MV & unpack test suite
└── README.md
```

### Rebuilding & Validating Locally (Windows / Linux — No GPU Required)

After editing any module in `pipeline/*.py` or `build_notebook.py`:

```bash
python build_notebook.py
python validate_pipeline.py
```

`build_notebook.py` re-embeds all 10 `pipeline/*.py` modules byte-for-byte into Cell 1 of `combo_b_video_pipeline.ipynb`, checks every cell with `ast.parse()` under strict `SyntaxWarning` checking, and writes valid Jupyter Notebook v4 JSON ready for direct Google Colab upload.
