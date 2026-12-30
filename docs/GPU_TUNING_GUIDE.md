# Multi-GPU Auto-Tuning & Hardware Guide (`v2.2.0`)

`pipeline/gpu.py` automatically detects your Colab GPU (or lets you simulate any GPU live inside **MV Restore Deck's Live Signal Monitor**) and tunes kernel selection, VRAM/RAM offloading, batch sizes, VAE tiling, and safety guardrails.

---

## 1. Verified Google Colab GPU Profiles

| GPU Profile | Hardware | Arch / SM | VRAM | Host RAM | FlashVSR+ 4K Tuning | SeedVR2 7B 4K Tuning |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| **`G4`** | NVIDIA RTX PRO 6000 Blackwell Server | Blackwell `sm_120` | ~95.6 GiB | ~176 GiB | Full VRAM (`--cache-offload-mode never`), `base` & `turbo` safe | **Full FP16**, `blocks_to_swap=0`, **untiled VAE**, `batch=21` |
| **`H100`** | NVIDIA H100 80GB HBM3 | Hopper `sm_90` | ~79.2 GiB | ~167–200 GiB | Full VRAM (`--cache-offload-mode never`), `base` & `turbo` safe | **Full FP16**, `blocks_to_swap=0`, **untiled VAE**, `batch=17` (4K) / `29` (1080p) |
| **`A100_80GB`** | NVIDIA A100-SXM4-80GB | Ampere `sm_80` | ~79.2 GiB | ~167 GiB | Full VRAM (no offload/serial), `base` & `turbo` safe | **Full FP16**, `blocks_to_swap=0`, high batch |
| **`A100_40GB`** | NVIDIA A100-SXM4-40GB | Ampere `sm_80` | ~39.6 GiB | ~83.5 GiB | `turbo` without offload (`decode_every=20`); `base` supported w/ offload | **Prefer FP16** (Ampere lacks native FP8), moderate BlockSwap |
| **`L4`** | NVIDIA L4 | Ada `sm_89` | ~22.0 GiB | ~53 GiB | `turbo` safe (`decode_every=16`, `--offload-original-cache --serial-tiny-decoder`). **Blocks 4K `base` (RAM OOM guardrail!)** | **FP8 Mixed Block35**, `blocks_to_swap=32`, tiled VAE `1024`, `batch=5, chunk=45` |
| **`T4`** | Tesla T4 | Turing `sm_75` | ~14.7 GiB | ~12.7 GiB | 1080p `turbo` fallback only | 3B GGUF / 1080p fallback only |

---

## 2. Why the L4 4K `base` Guardrail Exists

On Google Colab's **L4** tier (~22 GiB VRAM, **53 GiB host RAM**), running **FlashVSR+ `base`** at 4K offloads ~44 GiB of KV-cache across 30 global layers into system RAM, triggering an immediate Linux OOM `SIGKILL` (exit code `-9` / `137`).

To prevent wasted compute units:
- Both the **Web GUI Live Signal Monitor** and the **Python pre-flight check** display a red blocking guardrail when `L4` + `flashvsr_plus` + `base` + `4K` is selected.
- **Easy fixes on L4:**
  1. Switch to **`dvd_best_quality`** (SeedVR2 7B Sharp FP8 Mixed — fits comfortably on L4 at 4K!), OR
  2. Switch to **`4k_fast_turbo`** (FlashVSR+ `turbo` at 4K — L4-safe), OR
  3. Switch to **`1080p_balanced`** (FlashVSR+ `base` at 1080p — L4-safe), OR
  4. Use a priority ladder targeting high-VRAM GPUs (`--gpu G4,H100,A100`).

---

## 3. Quality Presets Matrix

| Preset | Resolution | Stage 2 Upscaler | Stage 3 Motion | Chunk | Recommended GPUs |
| :--- | :--- | :--- | :--- | :---: | :--- |
| **`dvd_best_quality`** | `auto_4K` | SeedVR2 7B Sharp FP8 Mixed (`lab`) | `1×` (Native FPS) | 30s | L4, A100, H100, G4 |
| **`a100_g4_max_fidelity`** | `auto_4K` | SeedVR2 7B Sharp **Full FP16** (`lab`) | GIMM-VFI `2×` | 60s | G4, H100, A100-80GB |
| **`4k_fast_turbo`** | `auto_4K` | FlashVSR+ `turbo` | RIFE v4.25 `2×` | 30s | L4, A100, H100, G4 |
| **`1080p_balanced`** | `auto_1080p` | FlashVSR+ `base` | GIMM-VFI `2×` | 30s | L4, A100, G4 |
| **`custom`** | Manual | Any engine & any of all 9 SeedVR2 models | `1×` / `2×` / `4×` | Any | Any |

---

## 4. Recommended GPU Priority Ladders (Colab Public API)

- **Best Available Overall:** `G4,H100,A100,L4`
- **Maximum 4K FP16 Quality Only:** `G4,H100,A100`
- **Budget / Low Compute-Unit Burn:** `L4,A100,G4`
- **CPU Tools Only (DVD Rip / 720×480 Fix / MV Cleanup / Audio Sync / Compare):** `NONE`
