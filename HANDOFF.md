# Remote Agent Handoff — Video Restoration & Upscaling Pipeline (`v2.2.0`)

> **Read this file FIRST, then ONLY the specific `pipeline/*.py` file(s) your task touches.**
> Do **not** read the large generated/archived files below unless explicitly asked — doing so wastes quota/tokens with zero extra information:
> - `combo_b_video_pipeline.ipynb` (~1.05 MB, generated from `pipeline/*.py` by `build_notebook.py`)
> - `combo_b_video_pipeline_v2.1.ipynb` (769 KB, frozen archive)
> - `combo_b_video_pipeline_v2.0.ipynb` (500 KB, frozen archive)
> - `saved_versions/v2.0/` & `saved_versions/v2.1/` (frozen archives; leave untouched!)
> - `validate_pipeline.py` (~151 KB; run it, don't read it whole — grep specific tests if needed)

---

## 1. Quick Status & Commands
- **Current release:** `v2.2.0` — **49/49 tests PASS** (`0` warnings, `0` failures).
- **Frozen baselines:**
  - `v2.1` archived at `combo_b_video_pipeline_v2.1.ipynb` and `saved_versions/v2.1/` (10 modules).
  - `v2.0` archived at `combo_b_video_pipeline_v2.0.ipynb` and `saved_versions/v2.0/` (**27/27 tests PASS**).
  - Both are verified by `validate_pipeline.py` Suite 6 — **never delete or edit**.
- **Deployment models (100% interchangeable checkpoints in `MyDrive/upscale/chunks/`):**
  1. **Cross-Platform Executables & Device-Aware Studio Web GUI (`v2.2.0`):** Run `dist/mv_restore_deck.pyz` (or OS double-click launchers in `dist/`: Windows `.bat`, macOS `.app`/`.command`, Linux `mv-restore-deck`/`.desktop`, Android Termux `.sh`; rebuild via `python build_executables.py`, or compile zero-Python native binaries with `python build_executables.py --native` / `.github/workflows/build-executables.yml`). Serves the zero-dependency, installable-PWA, device-aware **MV Restore Deck** (`Desktop` / `Ultrawide` / `Tablet` / `Handheld Phone` with bottom hardware dock, live VFD mini-bar, `--lan` Android companion mode, and Studio Titanium + 2000s Silver Deck themes).
  2. **Headless Google Colab Public API CLI (`v2.2.0`):** Run `python -m pipeline.colab_api` (or `python colab_api_run.py`, or `mv_restore_deck.pyz cli ...`) directly on **Windows, macOS, Linux, or Android** with **Python stdlib only**.
  3. **Colab Browser Notebook:** Users upload **only** `combo_b_video_pipeline.ipynb` to Google Colab. Cell 1 (`cellView: "form"`) embeds all 12 `pipeline/*.py` modules verbatim via `PIPELINE_SOURCES` and unpacks them to `/content/video_pipeline/pipeline/`.
- **Workflow when editing code:**
  1. Edit only the target file(s) in `pipeline/*.py` or `web_gui/*` (and `build_notebook.py` / `build_executables.py` / `README.md` if UX or packaging changes).
  2. Run `python -W error build_notebook.py` and `python -W error build_executables.py`.
  3. Run `python -W error validate_pipeline.py` (must pass 49/49 with 0 warnings; runs cleanly with no GPU, no PyTorch, no NumPy, no third-party HTTP/WS libs, no Colab).

---

## 2. File Map
| Path | Role |
| :--- | :--- |
| `pipeline/__init__.py` | Public re-exports (`__version__ = "2.2.0"`, PEP 562 lazy import for `dvd_tools`/`mv_tools`/`colab_api`/`web_gui`). |
| `pipeline/config.py` | Frozen dataclasses (`PipelineConfig`, `ResolutionProfile`, `QualityPreset`), presets, `auto_4K`/`auto_1080p` div-128 canvas math, Drive resolver (`resolve_input_video`, `resolve_batch_inputs`), `GPU_PROFILE_OPTIONS` incl. `H100`. |
| `pipeline/gpu.py` | `detect_hardware()` + `resolve_gpu_plan()` for `L4`, `A100_40GB`, `A100_80GB`, `H100`, `G4`, `T4`, `GENERIC`. |
| `pipeline/media_tools.py` | `run_cmd`, `ffprobe_video`, `atomic_copy_to_drive`, multi-window `idet`+`cropdetect` `inspect_source_video` (720×480 debacle analyzer), `preprocess_source_video`, `trim_preview_clip`, `create_comparison`. |
| `pipeline/dvd_tools.py` | Standalone CLI (`python -m pipeline.dvd_tools {inspect,extract,split-chapters,remux}`) + API: `VIDEO_TS`/`.iso` → lossless `.mkv`, offline pure-Python `.IFO` fallback parser, chapter splitter, timestamp remuxer. |
| `pipeline/mv_tools.py` | 90s/2000s MV suite: 6-frame/4-way cadence diagnostic, analog/broadcast cleanup presets, `delogo`+coordinate grid, `signalstats` 7.5 IRE QC + scope PNG, `blackdetect` slate trimmer, luma-only 35mm grain, 2-pass EBU R128 `loudnorm`, FFT studio audio auto-sync (with PAL 4.096% check). |
| `pipeline/colab_api.py` | Pure-stdlib Google Colab Public API (`colaboratory.googleapis.com/v1beta`) client, PKCE OAuth2 + ADC auth, cross-OS/Android browser opener, zipapp/PyInstaller-safe `build_pipeline_tarball()`, GPU queue/fallback acquirer, RFC 6455 TLS WebSocket + Jupyter runtime proxy, Drive REST API v3 sync, detached multi-hour remote driver + `attach`, safe `DELETE /v1beta/{runtime}` teardown, and 10-subcommand CLI. |
| `pipeline/web_gui.py` | Pure-stdlib local `ThreadingHTTPServer` (`127.0.0.1:7860` / `--lan` `0.0.0.0`) with zipapp/PyInstaller asset loading, host device/OS/Android detection (`/api/device`), OS quick folders, REST API (`/api/schema`, `/api/plan-preview`, auth, runtimes, Drive/Local browse & streaming upload, background job streaming, checkpoints). |
| `pipeline/upscalers.py` | **FlashVSR+** (`turbo`, `base`, `v1`) & **SeedVR2** (9 verified 3B/7B FP16/FP8/GGUF models) setup + GPU-aware execution + OOM guards. |
| `pipeline/interpolators.py` | **GIMM-VFI** (`gimmvfi_r_arb_lpips.pt` + all 5 runtime patches) & **Practical-RIFE v4.25** setup + execution. |
| `pipeline/encoding.py` | `compute_segment_times`, frame-accurate chunking, Stage 4 finalizer (Lanczos + post-scale 35mm grain + `h265_10bit`/`h264_compat`/`prores_422_hq` + audio modes/loudnorm/swap + `.mkv` fallback). |
| `pipeline/runner.py` | Stateless high-level cell entrypoints (`PipelineSession`, single & batch queue, optional `on_chunk_saved`/`on_output_saved` persistence hooks, safe `AUTO_DISCONNECT`). |
| `web_gui/` | Zero-dependency device-aware Vanilla HTML/CSS/JS + PWA frontend (`index.html`, `styles.css`, `app.js`, `manifest.webmanifest`, `sw.js`, `icon.svg`) for **MV Restore Deck**. |
| `build_executables.py` | Pure-stdlib builder producing `dist/mv_restore_deck.pyz`, Windows `.bat`, macOS `.app`/`.command`, Linux launcher/desktop, Android Termux `.sh`, portable ZIP, and optional `--native` PyInstaller build. |
| `.github/workflows/build-executables.yml` | GitHub Actions matrix workflow compiling zero-Python Windows `.exe`, macOS ARM64/x64, Linux ELF, and Universal/Android `.pyz` artifacts. |
| `colab_api_gui.py` | Convenience top-level launcher forwarding directly to `pipeline.web_gui.main()`. |
| `colab_api_run.py` | Convenience top-level launcher forwarding directly to `pipeline.colab_api.main()`. |
| `build_notebook.py` | Embeds all 12 `pipeline/*.py` modules into 21-cell `combo_b_video_pipeline.ipynb` (11 markdown, 10 Run-all-safe code cells). |
| `validate_pipeline.py` | 49-test offline validation suite (schema, unpack parity, isolated no-third-party import, multi-GPU incl. H100, 720×480, DVD, MV tools, Colab Public API + real loopback WebSocket, live HTTP Web GUI + PWA + device awareness + isolated `.pyz` executable test, upstream patches, v2.0 & v2.1 archives, README CLI parser sync). |
| `README.md` | Full user documentation (Executables, Web GUI, Android/Desktop/Tablet modes, Colab Public API, Cells 1–10, GPU table, presets, CLI examples). |

### Notebook Cell Map (`combo_b_video_pipeline.ipynb`, v2.2)
1. **Cell 1** (`cell1_bootstrap`, collapsed form): Unpack `pipeline/` (12 modules), mount Drive, GPU dashboard, numbered Drive browser.
2. **Cell 2** (Tool 0, optional): `VIDEO_TS`/`.iso` → lossless `.mkv`, chapter split, timestamp remux (`run_dvd_tool`).
3. **Cell 3** (Tool 1, optional): Source Inspector & 720×480 / IVTC / Deinterlace / Crop / Rec.601→709 Fixer (`run_source_toolbox`).
4. **Cell 4** (Tool 2, optional): 90s/2000s MV Cleanup, Cadence Diagnostic, Logo Grid, 7.5 IRE QC, Black Slate Trimmer (`run_mv_cleanup_tool`).
5. **Cell 5** (Stage 0): Config (20 `#@param` inputs incl. `QUALITY_PRESET`, `FILM_GRAIN`, `NORMALIZE_LUFS`, `H100` in `GPU_PROFILE`, batch `INPUT_VIDEO="1,2"` or `"batch_all"`).
6. **Cell 6** (Stage 1): Install selected models only + smoke tests (`install_models`).
7. **Cell 7** (Stage 2): Run single/batch pipeline + safe `AUTO_DISCONNECT` (`run_pipeline`).
8. **Cell 8** (Tool 3): Side-by-side / split-wipe / stacked comparison MP4 + inline PNG (`run_comparison_tool`).
9. **Cell 9** (Tool 4): Audio Studio — AC-3→AAC, 2-pass `loudnorm`, external FLAC/WAV FFT auto-sync + PAL speedup fix (`run_audio_tool`).
10. **Cell 10** (Tool 5): Drive checkpoint & cache manager (`CONFIRM_DELETE=False` default).

---

## 3. Verified Colab GPU Matrix (Colab Runtime: CUDA 13.0, PyTorch `+cu130`, Python 3.13)
| Profile | Hardware | Arch/SM | VRAM | Host RAM | Key Auto-Tuning |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `L4` | NVIDIA L4 | Ada `sm_89` | ~22.0 GiB | ~53 GiB | FlashVSR+ 4K `turbo`: `--decode-every 16 --offload-original-cache --serial-tiny-decoder` + `expandable_segments:True`. **Blocks/warns on 4K `base`** (~44 GB KV offload SIGKILLs 53 GB RAM). SeedVR2 7B 4K: FP8 mixed + `blocks_to_swap=32` + tiled VAE + `batch=5, chunk=45`. |
| `A100_40GB` | A100-SXM4-40GB | Ampere `sm_80` | ~39.6 GiB | ~83.5 GiB | No native FP8 → prefer **FP16** SeedVR2. FlashVSR+ 4K `base` supported w/ offload; 4K `turbo` runs w/o offload (`decode_every=20`). |
| `A100_80GB` | A100-SXM4-80GB | Ampere `sm_80` | ~79.2 GiB | ~167 GiB | FlashVSR+ 4K `base` & `turbo` fit in VRAM (no offload/serial). SeedVR2 7B FP16: `blocks_to_swap=0`, higher batch. |
| `H100` | NVIDIA H100 80GB HBM3 | Hopper `sm_90` | ~79.2 GiB | ~167–200 GiB | FlashVSR+ 4K `base` & `turbo` fully in VRAM (`--cache-offload-mode never`). SeedVR2 7B FP16: `blocks_to_swap=0`, untiled VAE, `batch=17` (4K) / `29` (1080p). |
| `G4` | RTX PRO 6000 Blackwell Server | Blackwell `sm_120` | ~95.6 GiB | ~176 GiB | Full VRAM (`--cache-offload-mode never`), SeedVR2 7B FP16 `blocks_to_swap=0`, untiled VAE, `batch=21`. Live Triton kernel smoke test + `cupy-cuda13x` + `include/cccl`. |
| `T4` | Tesla T4 | Turing `sm_75` | ~14.7 GiB | ~12.7 GiB | Fallback: 1080p `turbo` / 3B GGUF only. |

---

## 4. Verified Options & Upstream Assets
- **Presets:** `custom`, `dvd_best_quality`, `4k_fast_turbo`, `1080p_balanced`, `a100_g4_max_fidelity`
- **Target res:** `auto_4K`, `auto_1080p`, `4K` (`3840x2176→3840x2160`), `1080p` (`1920x1024→1920x1080`), `4K_4:3` (`2944x2176→2880x2160`), `1080p_4:3` (`1536x1152→1440x1080`)
- **Export / Audio / Grain:** `h265_10bit`, `h264_compat`, `prores_422_hq` (`.mov`); `copy_original` (auto `.mkv` fallback), `aac_256k`, `aac_320k`; `none`, `subtle_35mm`, `medium_35mm`, `heavy_35mm`
- **FlashVSR+:** `OpenImagingLab/FlashVSR_Plus` (`operators/flashvsr_attn` Triton, NOT external `block_sparse_attn`); weights `ruchangyao/FlashVSR_plus` (`base/`, `turbo/`, `TCDecoder.ckpt`, `config.json`) + `JunhaoZhuang/FlashVSR-v1.1` for `v1`; keep `prompt_tensor/posi_prompt.pth`.
- **SeedVR2:** `numz/ComfyUI-SeedVR2_VideoUpscaler` (`inference_cli.py`, SHA256-verified via `download_weight`); shared VAE `ema_vae_fp16.safetensors` (`numz/SeedVR2_comfyUI`).
  - FP16 (`A100`/`H100`/`G4`): `seedvr2_ema_{7b_sharp,7b,3b}_fp16.safetensors`
  - FP8/GGUF (`L4`/`T4`): `seedvr2_ema_3b_fp8_e4m3fn.safetensors`, `seedvr2_ema_3b-Q8_0.gguf`, `seedvr2_ema_{7b,7b_sharp}_fp8_e4m3fn_mixed_block35_fp16.safetensors`, `seedvr2_ema_{7b,7b_sharp}-Q4_K_M.gguf`
  - Invariants: `--batch_size` must be `4n+1`; if `blocks_to_swap > 0`, `--dit_offload_device` must be `cpu`; `--attention_mode sdpa`.
- **GIMM-VFI:** `GSeanCDAT/GIMM-VFI` + `GSean/GIMM-VFI` (`gimmvfi_r_arb_lpips.pt`, `raft-things.pth`, `gimm.pt`). 5 idempotent patches required: `softsplat.py` (CuPy 13+ `RawKernel` + `ExternalStream` + CUDA 13 `include/cccl`), `fi_utils.py` (zero-flow `clamp(min=1e-6)` NaN guard), `generalizable_INR/__init__.py` (optional `GIMMVFI_F`), `module_config.py` & `configs.py` (`field(default_factory=...)` for Python 3.11+/3.13), `run_gimmvfi_clean.py` (streaming FFmpeg pipe, static-frame skip, `--match-chunk-duration`).
- **Practical-RIFE v4.25:** `Isi-dev/Practical-RIFE` + `Isi99999/Frame_Interpolation_Models` (`4.25/train_log/{IFNet_HDv3.py,RIFE_HDv3.py,refine.py,flownet.pkl}`) + `scikit-video@numpy_deprecation` + comment out `import moviepy.editor`.
- **Colab Public API:** `https://colaboratory.googleapis.com/v1beta` (`subscription`, `runtimespecs`, `runtimes`, `operations:wait`), OAuth scopes `colaboratory` + `drive` + `userinfo.email`, `x-goog-user-project` quota header, Jupyter proxy auth header `X-Colab-Runtime-Proxy-Token` (auto-refreshed via `runtimes.get` before ~1 hr expiry), legacy JSON WebSocket frames (not `v1.kernel.websocket.jupyter.org`), chunked uploads `<50 MB` (`24 MB` raw pieces, `chunk=1..,-1`).
- **DVD backends:** Windows/Linux `makemkvcon64.exe`/`makemkvcon` (`file:`/`iso:`), Colab Linux `apt install lsdvd mplayer mkvtoolnix ogmtools` (Ubuntu 22.04 FFmpeg 4.4 / 24.04 FFmpeg 6.1 lack `-f dvdvideo`; probe it optionally), pure-Python offline `.IFO` fallback.
- **MV cleanup presets:** `custom`, `dvd_mpeg2_cleanup`, `vhs_analog_tape`, `digibeta_broadcast`, `tv_rip_delogo`, `low_bitrate_web_vcd`.

---

## 5. Already-Solved Pitfalls (Do Not Re-Hit)
- **Never overwrite Colab PyTorch/Triton** when pip-installing repo requirements (`filter_requirements_no_torch`).
- **Linux OOM (`-9`/`137`) or CUDA OOM on 4K FlashVSR+** must **never** flip/poison Triton backend to SDPA (SDPA mask allocation crashes at 4K).
- **Use `noise=c0s=N:c0f=t+u`** (luma-only 35mm grain), NOT `alls`/`allf` (injects colored chroma noise). Apply **after** final Lanczos scale.
- **2-pass `loudnorm` must pass `-ar 48000`** (internal upsample is 192 kHz) and guard `"-inf"` on silent clips. `convert_or_swap_audio` already preserves `loudnorm` when combined with `audio_delay_ms`.
- **Never pass `band` or `t` to FFmpeg `delogo`** (removed); always clamp `x>=1, y>=1, x+w<=W-1, y+h<=H-1`.
- **Colab Public API security & reliability invariants:**
  - Keep `pipeline/colab_api.py` 100% pure Python stdlib (no `requests`, `websocket`, `google`, `keyring`, or `fcntl`) so it works natively on Windows/macOS/Linux and passes isolated unpack tests.
  - Never send OAuth `refresh_token` or `client_secret` to the remote Colab VM — push ONLY the short-lived access token to `/content/.drive_access_token` (mode `0600`, refreshed every ~40 min, wiped on exit).
  - Never send `SHAPE_HIGHMEM` for single-shape GPUs (`L4`, `G4`, `H100`) — always resolve shapes against `runtimespecs.list`.
  - Repeat the **exact same UUID4 `requestId`** when retrying `POST /v1beta/runtimes` after `DEADLINE_EXCEEDED`/504.
  - Run long jobs inside a **busy** Jupyter kernel cell (never idle `nohup` background processes) so Colab's ~90 min idle reaper doesn't kill the runtime; tail `/content/video_pipeline_job.log` via HTTP `Range` while refreshing `connectionInfo.token` before 1 hr expiry.
  - `DELETE /v1beta/{runtime}` ONLY after verifying Drive or local final output byte size.
- **All `pipeline/*.py` must stay lazy-imported** for `torch`, `numpy`, `PIL`, `google.colab` so `validate_pipeline.py` runs cleanly anywhere.
- **Sanitize `:` → `x`** in Windows/Drive filenames (e.g. `4K_4x3`).

---

## 6. Copy-Paste Starter Prompt for New Remote Conversation
```text
Read HANDOFF.md only (do NOT read combo_b_video_pipeline.ipynb, saved_versions/, or full validate_pipeline.py unless needed). We are continuing work on this v2.2.0 Colab + Colab Public API video restoration pipeline (46/46 tests passing). Wait for my next task.
```
