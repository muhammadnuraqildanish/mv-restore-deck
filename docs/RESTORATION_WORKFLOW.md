# 90s / 2000s Music Video & DVD Restoration Workflow

This handbook walks through the recommended mastering order for restoring classic 1990s/2000s DVDs, VHS captures, DigiBeta masters, and MTV/TV rips to crisp 1080p or 4K masters.

```text
[Tool 0: DVD Rip] ──▶ [Tool 1: 720×480 / IVTC Fix] ──▶ [Tool 2: MV Cleanup & QC]
                                                               │
                                                               ▼
[Tool 3: A/B Compare] ◀── [Tool 4: Studio FLAC Sync] ◀── [Main: 4K Upscale + Interp + Grain]
```

*(Every pre-restore step is optional—if you already have a clean progressive file, jump straight to **Restore & Upscale**!)*

---

## Step 1 — Lossless DVD Extraction (Tool 0: DVD Ripper)
Raw `.VOB` files frequently have broken timestamps, split 1 GB boundaries, and out-of-sync AC-3 audio.
- Use **Tool 0 (`extract_mkv`)** on a `VIDEO_TS` folder or `.iso` image to remux bit-exact MPEG-2 video + AC-3/LPCM audio with zero re-encoding.
- For **Greatest Hits / Anthology DVDs** where every music video is a chapter inside one title, choose **`extract_and_split_chapters`** (or `split_chapters` on an existing `.mkv`) to export each MV as its own cleanly named `.mkv`.
- Use **`remux_fix_timestamps`** if you already have an `.mpg`/`.vob`/`.ts` rip with stuttering or broken PTS timestamps.

---

## Step 2 — Solve the 720×480 Debacle (Tool 1: Source Fix)
2000s NTSC DVDs are stored as `720×480` **non-square pixels** (SAR `8:9` or `10:11` for 4:3; `32:27` for anamorphic 16:9), often with black overscan edges, Rec.601 SD colors, and either **hard 3:2 telecine (`29.97i` film)** or **true video interlacing (`29.97i` 60Hz)**.
1. Run **`inspect_only`** first. The analyzer runs multi-window FFmpeg `idet` + `cropdetect` and reports exact SAR/DAR, interlacing vs telecine ratio, and black bar margins.
2. Run **`auto_fix_all`** (or pick `ivtc_tff` / `deinterlace_tff_2x` explicitly if you already know the cadence).
   - **Hard telecine (24fps film MVs):** Recovers clean `23.976p` progressive frames with zero ghosting (`fieldmatch` + `yadif` comb fallback + `decimate`).
   - **True interlaced video (live performances / 2000s video-shot MVs):** Motion-adaptive `bwdif` (`59.94p` or `29.97p`).
   - **Aspect & Color:** Crops overscan bars, converts SD **Rec.601 → HD Rec.709** (preventing greenish/reddish skin shifts), and bakes exact square pixels (`640×480` / `854×480` / `768×576`) into `*_prepped.mkv`.

---

## Step 3 — Analog, VHS & Broadcast Cleanup (Tool 2: MV Cleanup & QC)
Diffusion upscalers will faithfully sharpen VHS head-switching noise, chroma bleed, rainbowing, and TV bugs unless cleaned beforehand:
- **Unsure of cadence?** Run **`cadence_diagnostic`** to render a 6-frame contact sheet + 4-way split video (`Raw` vs `IVTC` vs `bwdif TFF` vs `bwdif BFF`).
- **TV/MTV station logo?** Run **`logo_grid`** to get a numbered coordinate overlay, read off `x:y:w:h`, then pass it to `delogo_rect` during `apply_cleanup`.
- **Washed-out blacks?** Run **`broadcast_levels_qc`** to check if your capture has lifted **NTSC 7.5 IRE** blacks; fix it with `fix_broadcast_levels = "ntsc_pedestal_7_5_ire"`.
- **1-Click MV Presets:**
  - `dvd_mpeg2_cleanup` — Light MPEG-2 deblock + gradfun deband + light denoise + Rec.601→709.
  - `vhs_analog_tape` — 12px bottom head-switch crop + 8px side overscan + `-2px` chroma shift + NTSC rainbow removal + 7.5 IRE black fix.
  - `digibeta_broadcast` — 8px side overscan + deband + light denoise.
  - `tv_rip_delogo` — Rainbow removal + weak deblock + deband + ready for `delogo_rect`.
  - `low_bitrate_web_vcd` — Strong deblock + medium denoise + deband for heavy 2000s `.mpg`/`.avi` web rips.
- **Black leader slates?** Run `detect_slate` / `trim_slate` to cleanly trim countdown/black slates.

---

## Step 4 — Diffusion Upscaling, Motion & 35mm Grain (Main Workbench)
1. **Always preview first:** Set `TEST_SECONDS = 10` (and `TEST_START_TIME = "00:01:15"` on a chorus or close-up) to compare engines in ~1–2 minutes before running the full video.
2. **Choose your Stage 2 Diffusion Upscaler:**
   - **SeedVR2 (`7B Sharp FP16` or `FP8 Mixed Block35`):** Best single-frame texture realism (hair, fabrics, skin, stage lighting) with `lab` color correction. Ideal for `dvd_best_quality` and `a100_g4_max_fidelity`.
   - **FlashVSR+ v1.1 (`turbo` or `base`):** Streaming temporal diffusion with fast chunk throughput and tight temporal consistency. Ideal for `4k_fast_turbo` and `1080p_balanced`.
3. **Choose Stage 3 Frame Interpolation:**
   - Keep **`1× Skip`** to preserve authentic 23.976p music-video cinema cadence.
   - Use **`GIMM-VFI 2×`** for highest-fidelity smooth motion, or **`RIFE v4.25 2×`** for fast lightweight interpolation.
4. **35mm Film Grain & Master Codec (Stage 4):**
   - Optional **luma-only 35mm monochrome grain** (`subtle_35mm`, `medium_35mm`, `heavy_35mm`) is applied strictly *after* final Lanczos scaling so diffusion smoothing never looks plastic.
   - Export in **`h265_10bit`** (CRF 16 archival master), **`h264_compat`** (maximum legacy device compatibility), or **`prores_422_hq`** (`.mov` for Premiere / DaVinci Resolve / Final Cut).

---

## Step 5 — Audio Mastering & Lossless FLAC Sync (Tool 4: Audio Studio)
- **Keep & upgrade DVD audio:** Convert lossy AC-3 to `aac_320k` with optional 2-pass **EBU R128 loudnorm** (`-14 LUFS` for YouTube/streaming, `-16 LUFS` for Apple/web, `-23 LUFS` for broadcast) using zero video re-encoding (`-c:v copy`).
- **Swap in a lossless CD/streaming FLAC/WAV master:** Select your external FLAC/WAV and enable **FFT Auto-Sync**. The tool computes exact millisecond alignment via FFT cross-correlation and automatically handles **PAL 4.096% speedup correction** (`25fps ↔ 23.976fps`) with optional pitch preservation.

---

## Step 6 — Visual QC (Tool 3: Before / After Compare)
Run **Tool 3** (`side_by_side`, `split_wipe`, or `stacked`) to generate a synchronized comparison MP4 and high-resolution contact sheet PNG comparing your original input against the restored 4K master.
