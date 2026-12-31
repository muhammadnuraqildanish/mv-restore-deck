/* ==========================================================================
   MV RESTORE DECK · v2.2.0 Frontend Controller (Pure Vanilla JS)
   Zero frameworks, zero build step — talks directly to pipeline/web_gui.py
   ========================================================================== */

(() => {
  "use strict";

  const state = {
    schema: null,
    auth: null,
    preset: "dvd_best_quality",
    storageMode: "drive",
    upscalerEngine: "flashvsr_plus",
    interpMulti: 2,
    cpLocation: "local",
    activeView: "restore",
    selectedJobId: null,
    jobLogOffset: 0,
    jobPollTimer: null,
    pkcePollTimer: null,
    planDebounceTimer: null,
    lastPlan: null,
    modalTargetId: null,
    modalStorageSelectId: null,
    modalKind: "video",
    modalSource: "drive",
    modalParentDir: "",
  };

  // Friendly labels while keeping exact backend enum values
  const LABELS = {
    target_res: {
      auto_4K: "auto_4K (4:3 → 2880p · 16:9 → 3840p)",
      auto_1080p: "auto_1080p (4:3 → 1440p · 16:9 → 1920p)",
      "4K": "4K · Explicit 16:9 (3840×2160)",
      "1080p": "1080p · Explicit 16:9 (1920×1080)",
      "4K_4:3": "4K_4:3 · Explicit 4:3 DVD (2880×2160)",
      "1080p_4:3": "1080p_4:3 · Explicit 4:3 HD (1440×1080)",
    },
    vsr_mode: {
      turbo: "turbo — Fast & L4-Safe at 4K",
      base: "base — Best Detail (A100 / H100 / G4 at 4K)",
      v1: "v1 — Original FlashVSR v1 Mode",
    },
    temporal_compression: {
      "4": "4 — Recommended (Balanced RAM)",
      "2": "2 — Higher Temporal Density",
      "1": "1 — Uncompressed (Max Memory)",
    },
    seedvr2_color_correction: {
      lab: "lab — Perceptual LAB Match (Rec.)",
      wavelet: "wavelet — Wavelet Color Transfer",
      wavelet_adaptive: "wavelet_adaptive — Adaptive Wavelet",
      hsv: "hsv — Hue/Sat/Val Match",
      adain: "adain — AdaIN Statistical Match",
      none: "none — Raw Model Output",
    },
    interp_engine: {
      gimm_vfi: "gimm_vfi — GIMM-VFI (Best Motion)",
      rife: "rife — RIFE v4.25 (Fast)",
    },
    export_format: {
      h265_10bit: "h265_10bit — H.265 10-bit (CRF 16 Master)",
      h264_compat: "h264_compat — H.264 8-bit (Compat)",
      prores_422_hq: "prores_422_hq — ProRes 422 HQ (.mov)",
    },
    film_grain: {
      none: "none — Clean Digital Output",
      subtle_35mm: "subtle_35mm — Light 35mm (c0s=4)",
      medium_35mm: "medium_35mm — Classic 35mm (c0s=7)",
      heavy_35mm: "heavy_35mm — Archival 35mm (c0s=11)",
    },
    audio_mode: {
      copy_original: "copy_original — Lossless Stream Copy",
      aac_256k: "aac_256k — Stereo AAC 256 kbps",
      aac_320k: "aac_320k — Stereo AAC 320 kbps",
    },
    loudnorm: {
      off: "off — Keep Original Loudness",
      "-14": "-14 LUFS — YouTube / Streaming",
      "-16": "-16 LUFS — Apple / Web Broadcast",
      "-23": "-23 LUFS — EBU R128 Broadcast",
    },
    gpu_profile: {
      auto: "auto — Detect Assigned Colab GPU",
      G4: "G4 — RTX PRO 6000 Blackwell (96 GB)",
      H100: "H100 — Hopper HBM3 (80 GB)",
      A100_80GB: "A100_80GB — Ampere (80 GB)",
      A100_40GB: "A100_40GB — Ampere (40 GB)",
      L4: "L4 — Ada Lovelace (24 GB)",
      T4: "T4 — Turing (16 GB)",
    },
    dvd_backend: {
      auto: "auto — MakeMKV → mplayer → FFmpeg",
      makemkv: "makemkv — MakeMKV CLI (CSS Discs)",
      mplayer_mkvmerge: "mplayer_mkvmerge — mplayer + mkvmerge",
      ffmpeg_dvdvideo: "ffmpeg_dvdvideo — FFmpeg dvdvideo",
    },
    dvd_action: {
      inspect_only: "inspect_only — List Titles & Chapters",
      extract_mkv: "extract_mkv — Lossless VIDEO_TS/ISO → MKV",
      extract_and_split_chapters: "extract_and_split_chapters — Rip + Split MVs",
      split_chapters: "split_chapters — Split MKV by Chapters",
      remux_fix_timestamps: "remux_fix_timestamps — Repair Timestamps",
    },
    source_action: {
      inspect_only: "inspect_only — Probe Interlacing & Telecine",
      auto_fix_all: "auto_fix_all — Auto IVTC/Deint + Crop + Square",
      ivtc_tff: "ivtc_tff — IVTC 29.97i → 23.976p (TFF)",
      ivtc_bff: "ivtc_bff — IVTC 29.97i → 23.976p (BFF)",
      deinterlace_tff_2x: "deinterlace_tff_2x — 59.94p / 50p (TFF)",
      deinterlace_bff_2x: "deinterlace_bff_2x — 59.94p / 50p (BFF)",
      deinterlace_tff_1x: "deinterlace_tff_1x — 29.97p / 25p (TFF)",
      deinterlace_bff_1x: "deinterlace_bff_1x — 29.97p / 25p (BFF)",
      crop_square_only: "crop_square_only — Crop & Square Pixels Only",
    },
    mv_action: {
      apply_cleanup: "apply_cleanup — Apply MV Cleanup Filters",
      cadence_diagnostic: "cadence_diagnostic — 4-Way Cadence Proof",
      logo_grid: "logo_grid — Render Logo Coordinate Grid",
      broadcast_levels_qc: "broadcast_levels_qc — Inspect 7.5 IRE Levels",
      detect_slate: "detect_slate — Detect Black Slates",
      trim_slate: "trim_slate — Auto-Trim Black Slates",
    },
    mv_preset: {
      dvd_mpeg2_cleanup: "dvd_mpeg2_cleanup — 2000s DVD MPEG-2 Cleanup",
      vhs_analog_tape: "vhs_analog_tape — VHS Crop + Chroma + 7.5 IRE",
      digibeta_broadcast: "digibeta_broadcast — DigiBeta Overscan Clean",
      tv_rip_delogo: "tv_rip_delogo — Analog TV / MTV Rainbow + Delogo",
      low_bitrate_web_vcd: "low_bitrate_web_vcd — Heavy Block/VCD Rescue",
      custom: "custom — Manual Filter Parameters",
    },
    broadcast_levels: {
      none: "none — Leave Untouched",
      ntsc_pedestal_7_5_ire: "7.5 IRE — Fix Lifted NTSC Blacks",
      full_to_tv: "full_to_tv — 0-255 → 16-235 TV",
      tv_to_full: "tv_to_full — 16-235 → 0-255 Full",
    },
    compare_mode: {
      side_by_side: "side_by_side — Left / Right",
      split_wipe: "split_wipe — Animated Wipe Bar",
      stacked: "stacked — Top / Bottom",
    },
    checkpoint_action: {
      list: "list — Inspect Progress & Size",
      delete_completed: "delete_completed — Clean Finished Runs",
      delete_one: "delete_one — Delete Target Run ID",
      delete_all: "delete_all — Delete All Checkpoints",
    },
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);
  const qs = (sel, root = document) => root.querySelector(sel);
  const qsa = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function androidHaptic(kind = "tap") {
    if (window.AndroidDeck && typeof window.AndroidDeck.haptic === "function") {
      try {
        window.AndroidDeck.haptic(kind);
      } catch (_) {}
    }
  }

  function toast(message, kind = "info") {
    if (window.AndroidDeck && typeof window.AndroidDeck.showSnackbar === "function") {
      try {
        if (kind === "ok") androidHaptic("confirm");
        else if (kind === "err") androidHaptic("reject");
        else if (kind === "warn") androidHaptic("tick");
        window.AndroidDeck.showSnackbar(String(message ?? ""), String(kind || "info"));
        return;
      } catch (_) {}
    }
    const tray = $("toast-tray");
    if (!tray) return;
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    tray.appendChild(el);
    window.setTimeout(() => {
      el.remove();
    }, 4400);
  }

  async function apiGet(path) {
    const res = await fetch(path, { cache: "no-store" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  async function apiPost(path, body = {}) {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function fillSelect(selectEl, values, labelMap = {}, selectedValue = null) {
    if (!selectEl) return;
    selectEl.innerHTML = "";
    for (const val of values) {
      const opt = document.createElement("option");
      opt.value = String(val);
      opt.textContent = labelMap[String(val)] || String(val);
      if (selectedValue !== null && String(val) === String(selectedValue)) {
        opt.selected = true;
      }
      selectEl.appendChild(opt);
    }
  }

  function fillSeedVr2Models(selectEl, fp16List, fp8List) {
    if (!selectEl) return;
    selectEl.innerHTML = "";
    const g1 = document.createElement("optgroup");
    g1.label = "FP16 Full Precision (A100-80GB / H100 / G4)";
    for (const m of fp16List) {
      const opt = document.createElement("option");
      opt.value = m;
      opt.textContent = m.replace(".safetensors", "");
      g1.appendChild(opt);
    }
    const g2 = document.createElement("optgroup");
    g2.label = "FP8 / GGUF Quantized (L4 / A100-40GB)";
    for (const m of fp8List) {
      const opt = document.createElement("option");
      opt.value = m;
      opt.textContent = m.replace(".safetensors", "").replace(".gguf", " [GGUF]");
      g2.appendChild(opt);
    }
    selectEl.appendChild(g1);
    selectEl.appendChild(g2);
  }

  // =========================================================================
  // Theme Switcher (Studio Titanium <-> 2000s Silver Deck)
  // =========================================================================

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "titanium";
    const next = cur === "titanium" ? "silver" : "titanium";
    applyTheme(next);
    try {
      localStorage.setItem("mv_restore_theme", next);
    } catch (_) {}
  }

  function initTheme() {
    let saved = "titanium";
    try {
      saved = localStorage.getItem("mv_restore_theme") || "titanium";
    } catch (_) {
      saved = "titanium";
    }
    applyTheme(saved);
    $("btn-theme-toggle").addEventListener("click", toggleTheme);
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    const btn = $("btn-theme-toggle");
    if (btn) {
      btn.textContent = theme === "titanium" ? "Silver Deck" : "Titanium Deck";
    }
    const deckBtn = $("btn-deck-theme");
    if (deckBtn) {
      deckBtn.textContent = theme === "titanium" ? "Switch to Silver Deck" : "Switch to Titanium";
    }
    const meta = $("meta-theme-color");
    if (meta) {
      meta.setAttribute("content", theme === "titanium" ? "#252b33" : "#d9dfe7");
    }
    if (window.AndroidDeck && typeof window.AndroidDeck.setTheme === "function") {
      try {
        window.AndroidDeck.setTheme(theme);
      } catch (_) {}
    }
  }

  // =========================================================================
  // Device Awareness (Phone / Tablet / Desktop / Ultrawide, Touch, OS & PWA)
  // =========================================================================

  const deviceState = {
    layoutOverride: "auto",
    deviceClass: "desktop",
    inputMode: "mouse",
    clientOs: "linux",
    standalone: false,
    hostDevice: null,
    deferredInstallPrompt: null,
  };

  function detectClientOs() {
    const ua = (navigator.userAgent || "").toLowerCase();
    const plat = (navigator.userAgentData?.platform || navigator.platform || "").toLowerCase();
    if (ua.includes("android")) return "android";
    if (ua.includes("iphone") || ua.includes("ipad") || ua.includes("ipod") || (plat.includes("mac") && navigator.maxTouchPoints > 1)) {
      return "ios";
    }
    if (plat.includes("win") || ua.includes("windows")) return "windows";
    if (plat.includes("mac") || ua.includes("macintosh")) return "macos";
    return "linux";
  }

  function computeAutoDeviceClass() {
    const w = window.innerWidth || 1280;
    if (w < 680) return "phone";
    if (w <= 1100) return "tablet";
    if (w >= 1680) return "ultrawide";
    return "desktop";
  }

  function applyDeviceContext() {
    const coarse = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
    const hasTouch = coarse || (navigator.maxTouchPoints || 0) > 0;
    const isAndroidApk = Boolean(window.AndroidDeck) || deviceState.hostDevice?.packaging_mode === "android_apk";
    const standalone =
      isAndroidApk ||
      (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
      Boolean(window.navigator.standalone);

    deviceState.clientOs = isAndroidApk ? "android" : detectClientOs();
    deviceState.inputMode = coarse || (hasTouch && (window.innerWidth || 1280) <= 1100) ? "touch" : "mouse";
    deviceState.standalone = standalone;
    deviceState.deviceClass =
      deviceState.layoutOverride === "auto" ? computeAutoDeviceClass() : deviceState.layoutOverride;

    const root = document.documentElement;
    root.dataset.device = deviceState.deviceClass;
    root.dataset.input = deviceState.inputMode;
    root.dataset.clientOs = deviceState.clientOs;
    root.dataset.standalone = standalone ? "true" : "false";
    root.dataset.androidApk = isAndroidApk ? "true" : "false";

    if (window.AndroidDeck) {
      if (typeof window.AndroidDeck.openNativeControls === "function") {
        $("btn-deck-android-controls")?.classList.remove("hidden");
      }
      if (typeof window.AndroidDeck.shareText === "function") {
        $("btn-share-cli")?.classList.remove("hidden");
      }
    }

    renderDeviceReadouts();
    syncMobileChrome();
  }

  function renderDeviceReadouts() {
    const host = deviceState.hostDevice;
    const cls = deviceState.deviceClass.toUpperCase();
    const inp = deviceState.inputMode.toUpperCase();
    const clientOs = deviceState.clientOs.toUpperCase();
    const isAndroidApk = Boolean(window.AndroidDeck) || host?.packaging_mode === "android_apk";
    const pkg = isAndroidApk
      ? "APK"
      : host?.packaging_mode === "native_executable"
      ? "EXE"
      : host?.packaging_mode === "universal_pyz"
      ? "PYZ"
      : "SRC";

    const chip = $("hdr-device-chip");
    if (chip) {
      chip.textContent = isAndroidApk
        ? `${cls} · APK`
        : deviceState.standalone
        ? `${cls} · APP`
        : `${clientOs} · ${cls}`;
    }

    const readout = $("device-readout");
    if (readout) {
      const hostTag = host ? `${host.os_label} [${pkg}]` : clientOs;
      readout.textContent = `${hostTag} · ${cls} (${inp})`;
    }

    const deckInfo = $("deck-device-info");
    if (deckInfo) {
      const hostTag = host ? `${host.os_label} [${pkg}]` : clientOs;
      const modeSuffix = isAndroidApk ? " · NATIVE APK" : deviceState.standalone ? " · PWA" : "";
      deckInfo.textContent = `${hostTag} · ${cls} · ${inp}${modeSuffix}`;
    }

    const hint = $("rail-shortcut-hint");
    if (hint) {
      if (deviceState.inputMode === "touch") {
        hint.textContent = "Touch ergonomics active · Drive mode saves mobile upload bandwidth.";
      } else {
        const mod = deviceState.clientOs === "macos" ? "⌘" : "Ctrl";
        hint.textContent = `Shortcuts: Alt+1..8 views · ${mod}+Enter Dry-Run · Esc close.`;
      }
    }

    if (host?.lan_urls && host.lan_urls.length > 0) {
      const urlsText = host.lan_urls.join("\n");
      $("rail-lan-box")?.classList.remove("hidden");
      if ($("rail-lan-urls")) $("rail-lan-urls").textContent = urlsText;
      const deckLan = $("deck-lan-info");
      if (deckLan) {
        deckLan.classList.remove("hidden");
        deckLan.innerHTML = `<strong>WI-FI / ANDROID:</strong> ${esc(host.lan_urls.join(" · "))}`;
      }
    }
  }

  function setLayoutOverride(mode) {
    deviceState.layoutOverride = mode || "auto";
    try {
      localStorage.setItem("mv_restore_layout", deviceState.layoutOverride);
    } catch (_) {}
    if ($("layout-mode-select")) $("layout-mode-select").value = deviceState.layoutOverride;
    if ($("deck-layout-select")) $("deck-layout-select").value = deviceState.layoutOverride;
    applyDeviceContext();
  }

  function syncMobileChrome() {
    const mini = $("mobile-mini-monitor");
    if (mini) {
      mini.classList.toggle("hidden-view", state.activeView !== "restore");
    }
    const toolViews = new Set(["dvd", "source", "mv", "audio", "compare"]);
    qsa(".dock-btn", $("mobile-dock")).forEach((btn) => {
      const tab = btn.dataset.mobTab;
      const active =
        tab === state.activeView || (tab === "tools" && toolViews.has(state.activeView));
      btn.classList.toggle("active", active);
    });
  }

  function closeAllSheets() {
    $("tools-sheet")?.classList.remove("open");
    $("deck-sheet")?.classList.remove("open");
  }

  window.AndroidDeckHandleBack = function () {
    const openModal = document.querySelector(".modal-backdrop.open");
    if (openModal) {
      openModal.classList.remove("open");
      return true;
    }
    const openSheet = document.querySelector(".mobile-sheet.open");
    if (openSheet) {
      closeAllSheets();
      return true;
    }
    if (state.activeView !== "restore") {
      switchView("restore");
      return true;
    }
    return false;
  };

  window.AndroidDeckNavigate = function (viewName) {
    const allowed = new Set(["restore", "jobs", "dvd", "source", "mv", "audio", "compare", "colab"]);
    if (allowed.has(viewName)) {
      closeAllSheets();
      switchView(viewName);
      androidHaptic("tick");
    }
  };

  function initAndroidNativeWiring() {
    if (!window.AndroidDeck) return;
    $("btn-deck-android-controls")?.addEventListener("click", () => {
      closeAllSheets();
      window.AndroidDeck.openNativeControls?.();
    });
    // Delegated crisp native Android haptics on tactile deck controls
    document.addEventListener("click", (e) => {
      const target = e.target?.closest?.(".btn, .preset-pad, .seg-btn, .dock-btn, .nav-btn, .job-item");
      if (!target) return;
      if (target.classList.contains("btn-rec") || target.classList.contains("btn-danger")) {
        androidHaptic("heavy");
      } else if (target.classList.contains("dock-btn") || target.classList.contains("seg-btn")) {
        androidHaptic("tick");
      } else {
        androidHaptic("tap");
      }
    });
    document.addEventListener("change", (e) => {
      const el = e.target;
      if (el && (el.type === "checkbox" || el.tagName === "SELECT")) {
        androidHaptic("tick");
      }
    });
  }

  function initDeviceAwareness() {
    try {
      const saved = localStorage.getItem("mv_restore_layout");
      if (saved && ["auto", "phone", "tablet", "desktop", "ultrawide"].includes(saved)) {
        deviceState.layoutOverride = saved;
      }
    } catch (_) {}

    if ($("layout-mode-select")) {
      $("layout-mode-select").value = deviceState.layoutOverride;
      $("layout-mode-select").addEventListener("change", (e) => setLayoutOverride(e.target.value));
    }
    if ($("deck-layout-select")) {
      $("deck-layout-select").value = deviceState.layoutOverride;
      $("deck-layout-select").addEventListener("change", (e) => setLayoutOverride(e.target.value));
    }

    let resizeTimer = null;
    const onViewportChange = () => {
      if (resizeTimer) clearTimeout(resizeTimer);
      resizeTimer = setTimeout(applyDeviceContext, 80);
    };
    window.addEventListener("resize", onViewportChange);
    window.addEventListener("orientationchange", onViewportChange);
    if (window.matchMedia) {
      try {
        window.matchMedia("(pointer: coarse)").addEventListener("change", applyDeviceContext);
      } catch (_) {}
    }

    // Handheld Mobile Dock & Bottom Sheets
    $("mob-tab-restore")?.addEventListener("click", () => {
      closeAllSheets();
      switchView("restore");
    });
    $("mob-tab-jobs")?.addEventListener("click", () => {
      closeAllSheets();
      switchView("jobs");
    });
    $("mob-tab-colab")?.addEventListener("click", () => {
      closeAllSheets();
      switchView("colab");
    });
    $("mob-tab-tools")?.addEventListener("click", () => {
      $("deck-sheet")?.classList.remove("open");
      $("tools-sheet")?.classList.toggle("open");
    });
    $("mob-tab-deck")?.addEventListener("click", () => {
      $("tools-sheet")?.classList.remove("open");
      $("deck-sheet")?.classList.toggle("open");
    });

    $("btn-tools-sheet-close")?.addEventListener("click", closeAllSheets);
    $("btn-deck-sheet-close")?.addEventListener("click", closeAllSheets);
    $("tools-sheet")?.addEventListener("click", (e) => {
      if (e.target === $("tools-sheet")) closeAllSheets();
    });
    $("deck-sheet")?.addEventListener("click", (e) => {
      if (e.target === $("deck-sheet")) closeAllSheets();
    });
    qsa("[data-sheet-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        closeAllSheets();
        switchView(btn.dataset.sheetView);
      });
    });

    // Mini VFD bar shortcuts
    $("btn-mob-jump-monitor")?.addEventListener("click", () => {
      $("vfd-monitor")?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    $("btn-mob-run")?.addEventListener("click", () => {
      $("btn-run-pipeline")?.click();
    });

    // Deck sheet controls
    $("btn-deck-theme")?.addEventListener("click", toggleTheme);
    $("btn-deck-acquire")?.addEventListener("click", () => {
      closeAllSheets();
      $("btn-hdr-acquire")?.click();
    });
    $("btn-deck-stop-all")?.addEventListener("click", () => {
      closeAllSheets();
      $("btn-hdr-stop-all")?.click();
    });

    // Desktop keyboard shortcuts (Alt+1..8 view jump, Ctrl/Cmd+Enter Dry-Run)
    const viewKeys = ["restore", "jobs", "dvd", "source", "mv", "audio", "compare", "colab"];
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeAllSheets();
        closeFileModal();
        return;
      }
      if (e.altKey && !e.ctrlKey && !e.metaKey && e.key >= "1" && e.key <= "8") {
        const target = viewKeys[Number(e.key) - 1];
        if (target) {
          e.preventDefault();
          switchView(target);
        }
      } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && state.activeView === "restore") {
        e.preventDefault();
        $("btn-dryrun-pipeline")?.click();
      }
    });

    applyDeviceContext();
    initAndroidNativeWiring();
    initPwa();
  }

  function initPwa() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    const triggerInstall = async () => {
      const promptEvt = deviceState.deferredInstallPrompt;
      if (!promptEvt) return;
      promptEvt.prompt();
      try {
        await promptEvt.userChoice;
      } catch (_) {}
      deviceState.deferredInstallPrompt = null;
      $("btn-install-pwa")?.classList.add("hidden");
      $("btn-deck-install-pwa")?.classList.add("hidden");
    };
    $("btn-install-pwa")?.addEventListener("click", triggerInstall);
    $("btn-deck-install-pwa")?.addEventListener("click", triggerInstall);
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      deviceState.deferredInstallPrompt = e;
      $("btn-install-pwa")?.classList.remove("hidden");
      $("btn-deck-install-pwa")?.classList.remove("hidden");
    });
  }

  // =========================================================================
  // Navigation
  // =========================================================================

  function switchView(viewName) {
    state.activeView = viewName;
    qsa(".view-panel").forEach((el) => {
      el.classList.toggle("active", el.id === `view-${viewName}`);
    });
    qsa(".nav-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    $("rack-rail").classList.remove("open");
    closeAllSheets();
    syncMobileChrome();
    if (deviceState.deviceClass === "phone") {
      window.scrollTo({ top: 0, behavior: "instant" });
    }

    if (viewName === "jobs") {
      refreshJobsList();
    } else if (viewName === "colab") {
      refreshAuthStatus();
    }
  }

  function bindNavigation() {
    qsa(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });
    $("btn-mobile-nav").addEventListener("click", () => {
      $("rack-rail").classList.toggle("open");
    });
    $("btn-restore-goto-colab").addEventListener("click", () => switchView("colab"));
    $("btn-restore-refresh-files").addEventListener("click", () => {
      openFileModal("r-input-video", null, state.storageMode, "video");
    });
  }

  // =========================================================================
  // Restore & Upscale Workbench State & Live Plan Preview
  // =========================================================================

  function setSegmentedActive(containerId, attr, value) {
    const container = $(containerId);
    if (!container) return;
    qsa(".seg-btn", container).forEach((btn) => {
      btn.classList.toggle("active", String(btn.dataset[attr]) === String(value));
    });
  }

  function setStorageMode(mode) {
    state.storageMode = mode === "local" ? "local" : "drive";
    setSegmentedActive("r-storage-seg", "storage", state.storageMode);
    $("r-drive-fields").classList.toggle("hidden", state.storageMode !== "drive");
    $("r-local-fields").classList.toggle("hidden", state.storageMode !== "local");
    $("r-storage-badge").textContent =
      state.storageMode === "drive" ? "Drive REST Mode" : "Local PC Upload/Download";
    schedulePlanPreview();
  }

  function setUpscalerEngine(engine, { userEdit = false } = {}) {
    state.upscalerEngine = engine === "seedvr2" ? "seedvr2" : "flashvsr_plus";
    setSegmentedActive("r-upscaler-seg", "upscaler", state.upscalerEngine);
    $("r-flashvsr-fields").classList.toggle("hidden", state.upscalerEngine !== "flashvsr_plus");
    $("r-seedvr2-fields").classList.toggle("hidden", state.upscalerEngine !== "seedvr2");
    $("r-stage2-badge").textContent =
      state.upscalerEngine === "flashvsr_plus" ? "FlashVSR+ v1.1" : "SeedVR2 7B / 3B";
    if (userEdit) markPresetCustomIfNeeded();
    schedulePlanPreview();
  }

  function setInterpMulti(multi, { userEdit = false } = {}) {
    state.interpMulti = Number(multi) || 1;
    setSegmentedActive("r-interp-multi-seg", "multi", String(state.interpMulti));
    const wrap = $("r-interp-engine-wrap");
    if (wrap) {
      wrap.style.opacity = state.interpMulti <= 1 ? "0.45" : "1";
      $("r-interp-engine").disabled = state.interpMulti <= 1;
    }
    if (userEdit) markPresetCustomIfNeeded();
    schedulePlanPreview();
  }

  function markPresetCustomIfNeeded() {
    if (state.preset !== "custom") {
      state.preset = "custom";
      updatePresetPadsUI("custom (manual tweak)");
    }
  }

  function updatePresetPadsUI(statusLabel = null) {
    qsa(".preset-pad", $("r-preset-grid")).forEach((pad) => {
      pad.classList.toggle("active", pad.dataset.preset === state.preset);
    });
    $("r-preset-status").textContent = `Active: ${statusLabel || state.preset}`;
  }

  function applyQualityPreset(presetName) {
    state.preset = presetName;
    updatePresetPadsUI();
    const p = state.schema?.presets?.[presetName];
    if (p && presetName !== "custom") {
      if (p.target_res) $("r-target-res").value = p.target_res;
      if (p.upscaler_engine) setUpscalerEngine(p.upscaler_engine, { userEdit: false });
      if (p.vsr_mode) $("r-vsr-mode").value = p.vsr_mode;
      if (p.temporal_compression != null) $("r-temporal-compression").value = String(p.temporal_compression);
      if (p.seedvr2_model) $("r-seedvr2-model").value = p.seedvr2_model;
      if (p.seedvr2_color_correction) $("r-seedvr2-color").value = p.seedvr2_color_correction;
      if (p.interp_multi != null) setInterpMulti(p.interp_multi, { userEdit: false });
      if (p.interp_engine) $("r-interp-engine").value = p.interp_engine;
      if (p.export_format) $("r-export-format").value = p.export_format;
      if (p.audio_mode) $("r-audio-mode").value = p.audio_mode;
      if (p.chunk_seconds != null) $("r-chunk-seconds").value = String(p.chunk_seconds);
    }
    schedulePlanPreview();
  }

  function collectRestorePayload() {
    const aspectParts = ($("r-preview-aspect").value || "640x480").split("x");
    return {
      quality_preset: state.preset,
      storage_mode: state.storageMode,
      input_video: $("r-input-video").value.trim() || "1",
      work_dir: $("r-work-dir").value.trim() || "MyDrive/upscale",
      download_dir: $("r-download-dir").value.trim(),
      local_dir: $("r-local-dir").value.trim() || "./colab_api_output",
      target_res: $("r-target-res").value,
      upscaler_engine: state.upscalerEngine,
      vsr_mode: $("r-vsr-mode").value,
      temporal_compression: Number($("r-temporal-compression").value || 4),
      seedvr2_model: $("r-seedvr2-model").value,
      seedvr2_color_correction: $("r-seedvr2-color").value,
      interp_multi: state.interpMulti,
      interp_engine: $("r-interp-engine").value,
      export_format: $("r-export-format").value,
      film_grain: $("r-film-grain").value,
      audio_mode: $("r-audio-mode").value,
      normalize_lufs: $("r-normalize-lufs").value,
      gpu_ladder: $("r-gpu-ladder").value.trim() || "auto",
      wait_minutes: Number($("r-wait-minutes").value || 20),
      runtime_name: $("r-runtime-name").value.trim(),
      no_reuse: !$("r-reuse-existing").checked,
      keep_runtime: !$("r-auto-disconnect").checked,
      standard_mem: $("r-standard-mem").checked,
      test_seconds: Number($("r-test-seconds").value || 0),
      test_start_time: $("r-test-start-time").value.trim() || "0",
      chunk_seconds: Number($("r-chunk-seconds").value ?? 30),
      use_deinterlace: $("r-use-deinterlace").checked,
      gpu_profile: $("r-gpu-profile").value || "auto",
      preview_src_w: Number(aspectParts[0] || 640),
      preview_src_h: Number(aspectParts[1] || 480),
      preview_gpu: $("r-preview-gpu").value || "",
    };
  }

  function schedulePlanPreview() {
    if (state.planDebounceTimer) clearTimeout(state.planDebounceTimer);
    state.planDebounceTimer = setTimeout(refreshPlanPreview, 130);
  }

  async function refreshPlanPreview() {
    try {
      const payload = collectRestorePayload();
      const plan = await apiPost("/api/plan-preview", payload);
      state.lastPlan = plan;
      renderPlanPreview(plan);
    } catch (err) {
      $("r-guardrails").innerHTML = `
        <div class="alert-box err">
          <strong>Configuration Error</strong>
          ${esc(err.message)}
        </div>`;
      $("led-monitor-state").className = "led on-red";
    }
  }

  function renderPlanPreview(plan) {
    const res = plan.resolution;
    const gpu = plan.gpu_preview;
    const cfg = plan.resolved_config;

    $("vfd-res-out").textContent = `${res.final_w}×${res.final_h}`;
    $("vfd-aspect").textContent = `${res.aspect_label} · ${res.is_4k_tier ? "4K TIER" : "HD TIER"}`;
    $("vfd-flash-canvas").textContent = `${res.flash_w}×${res.flash_h}`;
    $("vfd-gpu-model").textContent = `${gpu.selected_gpu} (${gpu.vram_gb} GB VRAM)`;
    $("vfd-profile-tag").textContent = gpu.profile_name;

    if (cfg.upscaler_engine === "flashvsr_plus") {
      const fv = gpu.flashvsr;
      $("vfd-stage2-tune").textContent = `${cfg.vsr_mode} · ${fv.attn_kernel} · off:${fv.cache_offload_mode}`;
    } else {
      const sv = gpu.seedvr2;
      const tileTag = sv.vae_decode_tiled ? `tiled ${sv.vae_tile_size}` : "untiled";
      $("vfd-stage2-tune").textContent = `b=${sv.batch_size} · swap=${sv.blocks_to_swap} · ${tileTag}`;
    }

    if (cfg.interp_multi <= 1) {
      $("vfd-stage3-tune").textContent = "SKIPPED (1× Native FPS)";
    } else if (cfg.interp_engine === "gimm_vfi") {
      $("vfd-stage3-tune").textContent = `GIMM ${cfg.interp_multi}× (ds=${gpu.gimm_vfi.ds_factor})`;
    } else {
      $("vfd-stage3-tune").textContent = `RIFE ${cfg.interp_multi}× (${gpu.rife.use_uhd ? "UHD" : "STD"}/${gpu.rife.use_fp16 ? "FP16" : "FP32"})`;
    }

    $("vfd-seedvr2-rec").textContent = gpu.recommended_seedvr2_precision;
    $("vfd-run-id").textContent = plan.run_id_preview;
    $("vfd-filename").textContent = plan.output_filename_preview;
    $("r-cli-preview").textContent = plan.cli_command;

    // Render live pre-flight guardrails (deduplicating warnings already shown as blocking errors)
    const box = $("r-guardrails");
    const blocks = [];
    const blockingSet = new Set(gpu.blocking_errors || []);
    for (const e of gpu.blocking_errors || []) {
      blocks.push(`
        <div class="alert-box err">
          <strong>Blocking Guardrail (${esc(gpu.selected_gpu)})</strong>
          ${esc(e)}
        </div>`);
    }
    for (const w of gpu.warnings || []) {
      if (blockingSet.has(w)) continue;
      blocks.push(`
        <div class="alert-box warn">
          <strong>Pre-Flight Notice</strong>
          ${esc(w)}
        </div>`);
    }
    if (blocks.length === 0) {
      blocks.push(`
        <div class="alert-box ok">
          <strong>Pre-Flight Verified · ${esc(gpu.selected_gpu)}</strong>
          Configuration passes all VRAM &amp; RAM safety checks. Auto-resumable checkpoints enabled (${cfg.chunk_seconds > 0 ? cfg.chunk_seconds + "s chunks" : "full-pass"}).
        </div>`);
    }
    box.innerHTML = blocks.join("");

    const led = $("led-monitor-state");
    const ledClass =
      (gpu.blocking_errors || []).length > 0
        ? "led on-red"
        : (gpu.warnings || []).length > 0
        ? "led on-amber"
        : "led on-green";
    led.className = ledClass;

    if ($("mob-mini-res")) $("mob-mini-res").textContent = `${res.final_w}×${res.final_h}`;
    if ($("mob-mini-gpu")) {
      const errTag = (gpu.blocking_errors || []).length > 0 ? " · BLOCKED" : "";
      $("mob-mini-gpu").textContent = `${gpu.selected_gpu} · ${cfg.upscaler_engine === "seedvr2" ? "SeedVR2" : "FlashVSR+"}${errTag}`;
    }
    if ($("mob-mini-led")) $("mob-mini-led").className = ledClass;
  }

  function bindRestoreControls() {
    // Preset pads
    qsa(".preset-pad", $("r-preset-grid")).forEach((pad) => {
      pad.addEventListener("click", () => applyQualityPreset(pad.dataset.preset));
    });

    // Storage segmented toggle
    qsa(".seg-btn", $("r-storage-seg")).forEach((btn) => {
      btn.addEventListener("click", () => setStorageMode(btn.dataset.storage));
    });

    // Quick input chips
    qsa("[data-set-input]").forEach((chip) => {
      chip.addEventListener("click", () => {
        $("r-input-video").value = chip.dataset.setInput;
        schedulePlanPreview();
      });
    });

    // Quick GPU ladder chips
    qsa("[data-ladder]").forEach((chip) => {
      chip.addEventListener("click", () => {
        $("r-gpu-ladder").value = chip.dataset.ladder;
        schedulePlanPreview();
      });
    });

    // Browse button for Restore input
    $("btn-browse-restore-input").addEventListener("click", () => {
      openFileModal("r-input-video", null, state.storageMode, "video");
    });

    // Upscaler segmented toggle
    qsa(".seg-btn", $("r-upscaler-seg")).forEach((btn) => {
      btn.addEventListener("click", () => setUpscalerEngine(btn.dataset.upscaler, { userEdit: true }));
    });

    // Interpolation multiplier segmented toggle
    qsa(".seg-btn", $("r-interp-multi-seg")).forEach((btn) => {
      btn.addEventListener("click", () => setInterpMulti(btn.dataset.multi, { userEdit: true }));
    });

    // Controls that override a quality preset if edited manually
    const presetOverriddenIds = [
      "r-target-res",
      "r-vsr-mode",
      "r-temporal-compression",
      "r-seedvr2-model",
      "r-seedvr2-color",
      "r-interp-engine",
      "r-export-format",
      "r-audio-mode",
      "r-chunk-seconds",
    ];
    for (const id of presetOverriddenIds) {
      $(id).addEventListener("change", () => {
        markPresetCustomIfNeeded();
        schedulePlanPreview();
      });
    }

    // Controls that preserve the active preset
    const generalIds = [
      "r-input-video",
      "r-work-dir",
      "r-download-dir",
      "r-local-dir",
      "r-film-grain",
      "r-normalize-lufs",
      "r-gpu-ladder",
      "r-wait-minutes",
      "r-runtime-name",
      "r-reuse-existing",
      "r-auto-disconnect",
      "r-test-seconds",
      "r-test-start-time",
      "r-use-deinterlace",
      "r-gpu-profile",
      "r-standard-mem",
      "r-preview-aspect",
      "r-preview-gpu",
    ];
    for (const id of generalIds) {
      const el = $(id);
      el.addEventListener("change", schedulePlanPreview);
      if (el.tagName === "INPUT" && (el.type === "text" || el.type === "number")) {
        el.addEventListener("input", schedulePlanPreview);
      }
    }

    // Local Drag & Drop + File Picker Upload
    const zone = $("r-upload-zone");
    const fileInput = $("r-upload-file");
    $("btn-trigger-upload").addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", async () => {
      if (fileInput.files && fileInput.files[0]) {
        await uploadLocalFileToTarget(fileInput.files[0], "r-input-video");
        fileInput.value = "";
      }
    });
    zone.addEventListener("dragover", (e) => {
      e.preventDefault();
      zone.classList.add("dragover");
    });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", async (e) => {
      e.preventDefault();
      zone.classList.remove("dragover");
      const file = e.dataTransfer?.files?.[0];
      if (file) {
        await uploadLocalFileToTarget(file, "r-input-video");
      }
    });

    // Transport buttons
    $("btn-run-pipeline").addEventListener("click", async () => {
      try {
        const payload = collectRestorePayload();
        const job = await apiPost("/api/jobs/run", payload);
        toast(`Launched job: ${job.title}`, "ok");
        openAndStreamJob(job);
      } catch (err) {
        toast(`Launch failed: ${err.message}`, "err");
      }
    });

    $("btn-dryrun-pipeline").addEventListener("click", async () => {
      try {
        const payload = { ...collectRestorePayload(), dry_run: true };
        const res = await apiPost("/api/jobs/run", payload);
        if (res.preview) {
          renderPlanPreview(res.preview);
          toast(`Dry-Run OK: ${res.preview.output_filename_preview}`, "ok");
        }
      } catch (err) {
        toast(`Dry-Run Error: ${err.message}`, "err");
      }
    });

    $("btn-copy-cli").addEventListener("click", async () => {
      const cmd = $("r-cli-preview").textContent;
      try {
        await navigator.clipboard.writeText(cmd);
        toast("CLI command copied to clipboard.", "ok");
      } catch (_) {
        toast("Could not access clipboard — copy directly from the CLI box.", "warn");
      }
    });

    $("btn-share-cli")?.addEventListener("click", () => {
      const cmd = $("r-cli-preview")?.textContent || "";
      if (cmd && window.AndroidDeck?.shareText) {
        window.AndroidDeck.shareText("MV Restore Deck CLI Command", cmd);
      }
    });
  }

  // =========================================================================
  // MV Cleanup Preset Auto-Fill + All 5 Tool Runners (Tools 0-4)
  // =========================================================================

  function applyMvPreset(presetName) {
    const mp = state.schema?.mv_presets?.[presetName];
    if (!mp) return;
    $("mv-vhs-bottom").value = mp.vhs_bottom_crop_px;
    $("mv-side-crop").value = mp.side_overscan_crop_px;
    $("mv-chroma-x").value = mp.chroma_shift_x;
    $("mv-chroma-y").value = mp.chroma_shift_y;
    $("mv-fix-rainbow").checked = Boolean(mp.fix_rainbow);
    $("mv-deband").checked = Boolean(mp.deband);
    $("mv-deblock").value = String(mp.deblock || "none");
    $("mv-denoise").value = String(mp.denoise_strength || "none");
    $("mv-broadcast-levels").value = String(mp.fix_broadcast_levels || "none");
    $("mv-fix-601").checked = Boolean(mp.fix_color_601_to_709);
  }

  async function runTool(toolName, storageSelectId, gpuInputId, cliBoxId, toolParams, { dryRun = false } = {}) {
    try {
      const storageMode = $(storageSelectId).value || "drive";
      const gpuLadder = $(gpuInputId).value.trim() || "NONE";
      const payload = {
        tool_name: toolName,
        storage_mode: storageMode,
        work_dir: $("r-work-dir").value.trim() || "MyDrive/upscale",
        local_dir: $("r-local-dir").value.trim() || "./colab_api_output",
        gpu_ladder: gpuLadder,
        tool_params: toolParams,
        dry_run: dryRun,
      };
      const res = await apiPost("/api/jobs/tool", payload);
      if (dryRun) {
        const box = $(cliBoxId);
        if (box) {
          box.textContent = res.cli_command || JSON.stringify(res, null, 2);
          box.classList.remove("hidden");
        }
        toast(`Dry-Run validated for tool '${toolName}'.`, "ok");
      } else {
        toast(`Launched remote tool: ${res.title}`, "ok");
        openAndStreamJob(res);
      }
    } catch (err) {
      toast(`Tool error: ${err.message}`, "err");
    }
  }

  function bindToolControls() {
    // Generic browse buttons on tool views
    qsa("[data-browse-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.dataset.browseTarget;
        const storageSelectId = btn.dataset.browseStorage;
        const kind = btn.dataset.browseKind || "video";
        const src = storageSelectId ? $(storageSelectId).value : "drive";
        openFileModal(targetId, storageSelectId, src, kind);
      });
    });

    // Tool 0 · DVD Ripper
    const dvdParams = () => {
      const rawIdx = $("dvd-audio-idx").value.trim();
      return {
        source_path: $("dvd-source").value.trim() || "auto_find_dvd",
        action: $("dvd-action").value,
        titles: $("dvd-titles").value.trim() || "all",
        min_duration_sec: Number($("dvd-min-dur").value || 60),
        min_chapter_sec: Number($("dvd-min-chap").value || 30),
        backend: $("dvd-backend").value,
        container: $("dvd-container").value,
        audio_track_index: rawIdx === "" ? null : Number(rawIdx),
        output_subdir: $("dvd-subdir").value.trim(),
      };
    };
    $("btn-run-dvd").addEventListener("click", () =>
      runTool("dvd", "dvd-storage", "dvd-gpu", "dvd-cli-box", dvdParams())
    );
    $("btn-dryrun-dvd").addEventListener("click", () =>
      runTool("dvd", "dvd-storage", "dvd-gpu", "dvd-cli-box", dvdParams(), { dryRun: true })
    );

    // Tool 1 · 720x480 & Source Fix
    const srcParams = () => ({
      input_video: $("src-input").value.trim() || "1",
      action: $("src-action").value,
      manual_crop: $("src-manual-crop").value.trim(),
      fix_color_601_to_709: $("src-fix-color").checked,
      light_deblock: $("src-light-deblock").checked,
    });
    $("btn-run-source").addEventListener("click", () =>
      runTool("source", "src-storage", "src-gpu", "src-cli-box", srcParams())
    );
    $("btn-dryrun-source").addEventListener("click", () =>
      runTool("source", "src-storage", "src-gpu", "src-cli-box", srcParams(), { dryRun: true })
    );

    // Tool 2 · MV Cleanup & QC
    $("mv-preset").addEventListener("change", () => applyMvPreset($("mv-preset").value));
    const mvManualIds = [
      "mv-vhs-bottom",
      "mv-side-crop",
      "mv-chroma-x",
      "mv-chroma-y",
      "mv-fix-rainbow",
      "mv-deband",
      "mv-deblock",
      "mv-denoise",
      "mv-broadcast-levels",
      "mv-fix-601",
    ];
    for (const id of mvManualIds) {
      $(id).addEventListener("change", () => {
        if ($("mv-preset").value !== "custom") {
          $("mv-preset").value = "custom";
        }
      });
    }
    const mvParams = () => ({
      input_video: $("mv-input").value.trim() || "1",
      action: $("mv-action").value,
      preset: $("mv-preset").value,
      vhs_bottom_crop_px: Number($("mv-vhs-bottom").value || 0),
      side_overscan_crop_px: Number($("mv-side-crop").value || 0),
      chroma_shift_x: Number($("mv-chroma-x").value || 0),
      chroma_shift_y: Number($("mv-chroma-y").value || 0),
      fix_rainbow: $("mv-fix-rainbow").checked,
      deband: $("mv-deband").checked,
      deblock: $("mv-deblock").value,
      denoise_strength: $("mv-denoise").value,
      delogo_rect: $("mv-delogo").value.trim(),
      fix_broadcast_levels: $("mv-broadcast-levels").value,
      fix_color_601_to_709: $("mv-fix-601").checked,
      diagnostic_timestamp: $("mv-diag-ts").value.trim() || "00:00:25",
      create_4way_clip: $("mv-4way").checked,
      grid_step: Number($("mv-grid-step").value || 64),
      min_black_sec: Number($("mv-min-black").value || 0.5),
      lossless_trim: $("mv-lossless-trim").checked,
    });
    $("btn-run-mv").addEventListener("click", () =>
      runTool("mv", "mv-storage", "mv-gpu", "mv-cli-box", mvParams())
    );
    $("btn-dryrun-mv").addEventListener("click", () =>
      runTool("mv", "mv-storage", "mv-gpu", "mv-cli-box", mvParams(), { dryRun: true })
    );

    // Tool 4 · Audio Studio
    const audParams = () => {
      const lufs = $("aud-lufs").value;
      return {
        input_video: $("aud-input").value.trim() || "1",
        audio_mode: $("aud-mode").value,
        external_audio: $("aud-ext").value.trim(),
        audio_delay_ms: Number($("aud-delay").value || 0),
        output_name: $("aud-out-name").value.trim(),
        auto_sync: $("aud-auto-sync").checked,
        fix_pal_speedup: $("aud-pal-fix").checked,
        normalize_lufs: lufs === "off" ? null : lufs,
        pitch_preserving: $("aud-pitch").checked,
      };
    };
    $("btn-run-audio").addEventListener("click", () =>
      runTool("audio", "aud-storage", "aud-gpu", "aud-cli-box", audParams())
    );
    $("btn-dryrun-audio").addEventListener("click", () =>
      runTool("audio", "aud-storage", "aud-gpu", "aud-cli-box", audParams(), { dryRun: true })
    );

    // Tool 3 · Before / After Compare
    const cmpParams = () => ({
      before_video: $("cmp-before").value.trim() || "1",
      after_video: $("cmp-after").value.trim() || "auto_latest_output",
      mode: $("cmp-mode").value,
      start_time: $("cmp-start").value.trim() || "0",
      sample_seconds: Number($("cmp-seconds").value || 10),
      label_left: $("cmp-lbl-left").value.trim() || "Original",
      label_right: $("cmp-lbl-right").value.trim() || "Restored",
      output_name: $("cmp-out-name").value.trim(),
    });
    $("btn-run-compare").addEventListener("click", () =>
      runTool("compare", "cmp-storage", "cmp-gpu", "cmp-cli-box", cmpParams())
    );
    $("btn-dryrun-compare").addEventListener("click", () =>
      runTool("compare", "cmp-storage", "cmp-gpu", "cmp-cli-box", cmpParams(), { dryRun: true })
    );
  }

  // =========================================================================
  // Jobs, Real-Time VFD Console & Checkpoint Manager
  // =========================================================================

  function openAndStreamJob(job) {
    switchView("jobs");
    selectJob(job.job_id);
    refreshJobsList();
  }

  function selectJob(jobId) {
    state.selectedJobId = jobId;
    state.jobLogOffset = 0;
    $("jobs-console").textContent = "Connecting to job stream...\n";
    if (state.jobPollTimer) clearInterval(state.jobPollTimer);
    pollSelectedJob();
    state.jobPollTimer = setInterval(pollSelectedJob, 1200);
  }

  async function pollSelectedJob() {
    if (!state.selectedJobId) return;
    try {
      const data = await apiGet(`/api/jobs/${encodeURIComponent(state.selectedJobId)}?since=${state.jobLogOffset}`);
      if (state.jobLogOffset === 0) {
        $("jobs-console").textContent = data.log_chunk || "(Waiting for output...)\n";
      } else if (data.log_chunk) {
        const pre = $("jobs-console");
        const nearBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 64;
        pre.textContent += data.log_chunk;
        if (nearBottom) pre.scrollTop = pre.scrollHeight;
      }
      state.jobLogOffset = data.log_offset || state.jobLogOffset;

      $("console-job-title").textContent = data.title || data.job_id;
      const stateBadgeClass =
        data.state === "succeeded" ? "ok" : data.state === "failed" ? "err" : "teal";
      const meta = [
        `<span class="badge ${stateBadgeClass}">${esc(data.state.toUpperCase())}</span>`,
        data.accelerator ? `<span class="badge warn">GPU: ${esc(data.accelerator)}</span>` : "",
        data.runtime_name ? `<span class="badge mono">${esc(data.runtime_name)}</span>` : "",
        data.completed_chunks > 0 ? `<span class="badge ok">${data.completed_chunks} chunks</span>` : "",
        data.outputs_verified ? `<span class="badge ok">Outputs Verified</span>` : "",
        data.disconnected ? `<span class="badge">Runtime Disconnected</span>` : "",
      ].filter(Boolean);
      $("console-job-meta").innerHTML = meta.join("");

      const stopBtn = $("btn-console-stop-rt");
      if (data.runtime_name && !data.disconnected) {
        stopBtn.classList.remove("hidden");
        stopBtn.dataset.runtime = data.runtime_name;
      } else {
        stopBtn.classList.add("hidden");
      }

      const led = $("led-console-state");
      led.className =
        data.state === "succeeded"
          ? "led on-green"
          : data.state === "failed"
          ? "led on-red"
          : "led on-amber";

      const isDone = data.state === "succeeded" || data.state === "failed" || data.state === "cancelled";
      if (window.AndroidDeck && typeof window.AndroidDeck.updateJobNotification === "function") {
        try {
          const gpuTag = data.accelerator ? `GPU: ${data.accelerator}` : "Colab API";
          const chunks = Number(data.completed_chunks || 0);
          const detail = isDone
            ? `${data.state.toUpperCase()} · ${gpuTag}${chunks > 0 ? ` · ${chunks} chunks` : ""}`
            : `${data.state.toUpperCase()} · ${gpuTag}${chunks > 0 ? ` · ${chunks} chunks verified` : ""}`;
          window.AndroidDeck.updateJobNotification(
            String(data.title || "MV Restore Deck"),
            detail,
            !isDone,
            chunks,
          );
        } catch (_) {}
      }

      if (isDone) {
        if (data.state === "succeeded") androidHaptic("confirm");
        else if (data.state === "failed") androidHaptic("reject");
        clearInterval(state.jobPollTimer);
        state.jobPollTimer = null;
        refreshJobsList();
        refreshRuntimesQuiet();
      }
    } catch (_) {
      // Stop polling if job disappeared
    }
  }

  async function refreshJobsList() {
    try {
      const data = await apiGet("/api/jobs");
      const jobs = data.jobs || [];
      const saved = data.saved_records || [];
      const runningCount = jobs.filter((j) => ["starting", "acquiring_gpu", "running"].includes(j.state)).length;

      $("jobs-active-count").textContent = String(jobs.length);
      $("nav-jobs-count").textContent = String(runningCount > 0 ? runningCount : jobs.length);
      $("vfd-jobs").textContent = runningCount > 0 ? `${runningCount} RUNNING` : `${jobs.length} TOTAL`;
      $("vfd-jobs").className = runningCount > 0 ? "vfd-value amber" : "vfd-value";
      $("led-nav-jobs").className = runningCount > 0 ? "led on-amber" : "led";
      if ($("mob-tab-jobs-badge")) $("mob-tab-jobs-badge").textContent = String(runningCount > 0 ? runningCount : jobs.length);
      if ($("led-mob-jobs")) $("led-mob-jobs").className = runningCount > 0 ? "led on-amber" : "led";

      const listEl = $("jobs-active-list");
      if (jobs.length === 0) {
        listEl.innerHTML = `<div class="muted">No jobs launched yet in this session.</div>`;
      } else {
        listEl.innerHTML = jobs
          .map((j) => {
            const cls = j.state === "succeeded" ? "ok" : j.state === "failed" ? "err" : "teal";
            const active = j.job_id === state.selectedJobId ? "active" : "";
            return `
              <button type="button" class="job-item ${active}" data-job-id="${esc(j.job_id)}">
                <div class="job-item-title">
                  <span>${esc(j.title)}</span>
                  <span class="badge ${cls}">${esc(j.state)}</span>
                </div>
                <div class="job-item-meta">${esc(j.job_id)} · ${esc(j.accelerator || j.storage_mode)}</div>
              </button>`;
          })
          .join("");
        qsa("[data-job-id]", listEl).forEach((btn) => {
          btn.addEventListener("click", () => {
            selectJob(btn.dataset.jobId);
            refreshJobsList();
          });
        });
      }

      const savedEl = $("jobs-saved-list");
      if (saved.length === 0) {
        savedEl.innerHTML = `<div class="muted">No saved detached job records yet.</div>`;
      } else {
        savedEl.innerHTML = saved
          .map(
            (r) => `
            <div class="job-item">
              <div class="job-item-title">
                <span class="mono">${esc(r.job_id)}</span>
                <button type="button" class="btn btn-sm btn-teal" data-attach-id="${esc(r.job_id)}">Attach</button>
              </div>
              <div class="job-item-meta">${esc(r.spec_summary || r.accelerator || "")} · ${esc(r.storage_mode || "")}</div>
            </div>`
          )
          .join("");
        qsa("[data-attach-id]", savedEl).forEach((btn) => {
          btn.addEventListener("click", () => attachRemoteJob(btn.dataset.attachId));
        });
      }
    } catch (_) {}
  }

  async function attachRemoteJob(jobId = "latest") {
    try {
      const job = await apiPost("/api/jobs/attach", { job_id: jobId });
      toast(`Re-attached to job ${job.remote_job_id}`, "ok");
      openAndStreamJob(job);
    } catch (err) {
      toast(`Attach failed: ${err.message}`, "err");
    }
  }

  async function runCheckpointAction() {
    const dir = $("cp-dir").value.trim() || (state.cpLocation === "drive" ? "MyDrive/upscale" : "./colab_api_output");
    const action = $("cp-action").value;
    const targetRunId = $("cp-target-run").value.trim();
    const confirmDelete = $("cp-confirm-delete").checked;

    if (state.cpLocation === "drive") {
      try {
        const res = await apiPost("/api/jobs/tool", {
          tool_name: "checkpoints",
          storage_mode: "drive",
          work_dir: dir,
          gpu_ladder: "NONE",
          tool_params: {
            action,
            target_run_id: targetRunId,
            confirm_delete: confirmDelete,
          },
        });
        toast("Launched remote Drive checkpoint scan via Colab API.", "ok");
        openAndStreamJob(res);
      } catch (err) {
        toast(`Drive checkpoint action failed: ${err.message}`, "err");
      }
      return;
    }

    try {
      const res = await apiPost("/api/checkpoints/local/clean", {
        dir,
        action,
        target_run_id: targetRunId,
        confirm_delete: confirmDelete,
      });
      renderCheckpointRows(res.entries || []);
      if (res.log) {
        $("jobs-console").textContent = res.log;
        $("console-job-title").textContent = `Local Checkpoints (${dir})`;
      }
      toast(`Local checkpoint '${action}' complete (${(res.entries || []).length} found).`, "ok");
    } catch (err) {
      toast(`Checkpoint error: ${err.message}`, "err");
    }
  }

  function renderCheckpointRows(entries) {
    const tbody = $("cp-table-body");
    if (!entries.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="muted">No chunk checkpoints found in this directory.</td></tr>`;
      return;
    }
    tbody.innerHTML = entries
      .map(
        (e) => `
        <tr>
          <td class="mono">${esc(e.index)}</td>
          <td class="mono">${esc(e.run_id)}</td>
          <td class="mono">${esc(e.done_chunks)} / ${esc(e.expected_chunks || "?")}</td>
          <td class="mono">${esc(e.size_human)}</td>
          <td>${esc(e.engine || "-")} · ${esc(e.target_res || "-")}</td>
          <td>${e.has_final_output ? '<span class="badge ok">Ready</span>' : '<span class="badge warn">In Progress</span>'}</td>
        </tr>`
      )
      .join("");
  }

  function bindJobsAndCheckpoints() {
    $("btn-jobs-refresh").addEventListener("click", refreshJobsList);
    $("btn-attach-latest").addEventListener("click", () => attachRemoteJob("latest"));
    $("btn-console-copy").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText($("jobs-console").textContent);
        toast("Console log copied.", "ok");
      } catch (_) {
        toast("Clipboard unavailable.", "warn");
      }
    });
    $("btn-console-stop-rt").addEventListener("click", async (e) => {
      const rt = e.currentTarget.dataset.runtime;
      if (!rt) return;
      if (!window.confirm(`Disconnect runtime ${rt} immediately?`)) return;
      await stopRuntimes({ runtime_name: rt });
    });

    qsa(".seg-btn", $("cp-loc-seg")).forEach((btn) => {
      btn.addEventListener("click", () => {
        state.cpLocation = btn.dataset.loc;
        setSegmentedActive("cp-loc-seg", "loc", state.cpLocation);
        $("cp-dir").value =
          state.cpLocation === "drive"
            ? $("r-work-dir").value.trim() || "MyDrive/upscale"
            : $("r-local-dir").value.trim() || "./colab_api_output";
      });
    });

    $("btn-cp-run").addEventListener("click", runCheckpointAction);
  }

  // =========================================================================
  // Colab Public API Auth, Specs & Runtime Management
  // =========================================================================

  async function refreshAuthStatus() {
    try {
      const auth = await apiGet("/api/auth/status");
      state.auth = auth;

      if (auth.setup_guide) {
        $("c-setup-guide").textContent = auth.setup_guide;
      }
      if (auth.quota_project && !$("c-quota-project").value.trim()) {
        $("c-quota-project").value = auth.quota_project;
      }

      const vfdAuth = $("vfd-auth");
      const badge = $("colab-auth-badge");
      const box = $("colab-auth-status-box");
      const navLed = $("led-nav-colab");

      if (auth.authenticated) {
        const who = auth.email || auth.source || "SIGNED IN";
        vfdAuth.textContent = who;
        vfdAuth.className = "vfd-value ok";
        badge.textContent = `Connected (${auth.source})`;
        navLed.className = "led on-green";
        if ($("led-mob-colab")) $("led-mob-colab").className = "led on-green";
        box.innerHTML = `
          <div class="alert-box ok">
            <strong>Colab Public API Authenticated</strong>
            Account: <code>${esc(auth.email || auth.source)}</code> · Quota Project: <code>${esc(auth.quota_project || "(not set)")}</code> · Drive Scope: <code>${auth.has_drive_scope ? "Enabled" : "Not Granted"}</code>
          </div>`;
        refreshRuntimesQuiet();
      } else {
        vfdAuth.textContent = "SETUP NEEDED";
        vfdAuth.className = "vfd-value amber";
        badge.textContent = "Not Connected";
        navLed.className = "led on-amber";
        if ($("led-mob-colab")) $("led-mob-colab").className = "led on-amber";
        box.innerHTML = `
          <div class="alert-box warn">
            <strong>Not Signed In Yet</strong>
            ${esc(auth.message || "Load your Desktop OAuth client_secret.json below or verify gcloud ADC to connect.")}
          </div>`;
      }

      if (auth.pkce) {
        const p = auth.pkce;
        $("c-pkce-state").textContent =
          `PKCE Status: ${p.status}${p.email ? ` (${p.email})` : ""}${p.error ? ` — ${p.error}` : ""}`;
        if (p.status === "succeeded" || p.status === "failed") {
          if (state.pkcePollTimer) {
            clearInterval(state.pkcePollTimer);
            state.pkcePollTimer = null;
          }
          if (p.status === "succeeded") toast(`Signed in as ${p.email || "Google user"}!`, "ok");
          if (p.status === "failed") toast(`OAuth failed: ${p.error}`, "err");
        }
      }
    } catch (err) {
      $("vfd-auth").textContent = "OFFLINE";
      $("vfd-auth").className = "vfd-value err";
    }
  }

  async function refreshRuntimesQuiet() {
    if (!state.auth?.authenticated) return;
    try {
      const data = await apiGet("/api/colab/runtimes");
      renderRuntimesTable(data.runtimes || []);
    } catch (_) {}
  }

  function renderRuntimesTable(runtimes) {
    const tbody = $("colab-runtimes-body");
    const vfdGpu = $("vfd-gpu");

    if (!runtimes.length) {
      vfdGpu.textContent = "NONE ATTACHED";
      vfdGpu.className = "vfd-value";
      tbody.innerHTML = `<tr><td colspan="3" class="muted">No active Colab runtimes running right now.</td></tr>`;
      return;
    }

    const first = runtimes[0];
    vfdGpu.textContent = `${first.accelerator || first.label} (${first.ttl_minutes}m TTL)`;
    vfdGpu.className = "vfd-value ok";

    tbody.innerHTML = runtimes
      .map(
        (rt) => `
        <tr>
          <td>
            <strong>${esc(rt.label)}</strong><br />
            <span class="mono muted" style="font-size: 11px;">${esc(rt.name)}</span>
          </td>
          <td class="mono">${esc(rt.ttl_minutes)}m</td>
          <td>
            <div class="chip-row">
              <button type="button" class="btn btn-sm" data-use-rt="${esc(rt.name)}">Use</button>
              <a class="btn btn-sm" href="${esc(rt.browser_url)}" target="_blank" rel="noopener">Open Colab</a>
              <button type="button" class="btn btn-sm btn-danger" data-stop-rt="${esc(rt.name)}">Stop</button>
            </div>
          </td>
        </tr>`
      )
      .join("");

    qsa("[data-use-rt]", tbody).forEach((btn) => {
      btn.addEventListener("click", () => {
        $("r-runtime-name").value = btn.dataset.useRt;
        schedulePlanPreview();
        toast(`Selected runtime ${btn.dataset.useRt} on Restore Workbench.`, "ok");
      });
    });
    qsa("[data-stop-rt]", tbody).forEach((btn) => {
      btn.addEventListener("click", async () => {
        const name = btn.dataset.stopRt;
        if (!window.confirm(`Stop and disconnect runtime ${name}?`)) return;
        await stopRuntimes({ runtime_name: name });
      });
    });
  }

  async function refreshSpecs() {
    try {
      const data = await apiGet("/api/colab/specs");
      $("vfd-tier").textContent = data.tier || "ACTIVE";
      $("vfd-tier").className = "vfd-value ok";
      const specs = data.specs || [];
      const tbody = $("colab-specs-body");
      if (!specs.length) {
        tbody.innerHTML = `<tr><td colspan="5" class="muted">No runtime specs returned.</td></tr>`;
        return;
      }
      tbody.innerHTML = specs
        .map(
          (s) => `
          <tr>
            <td><strong>${esc(s.label)}</strong></td>
            <td class="mono">${esc(s.variant)}</td>
            <td class="mono">${esc(s.accelerator)}</td>
            <td class="mono">${esc(s.shape)}</td>
            <td>${s.eligible ? '<span class="badge ok">Eligible</span>' : '<span class="badge">Locked</span>'}</td>
          </tr>`
        )
        .join("");
      toast(`Loaded ${specs.length} runtime specs (Tier: ${data.tier}).`, "ok");
    } catch (err) {
      toast(`Specs query failed: ${err.message}`, "err");
    }
  }

  async function stopRuntimes(body) {
    try {
      const res = await apiPost("/api/colab/stop", body);
      const count = (res.stopped || []).length;
      toast(count > 0 ? `Stopped ${count} runtime(s).` : "No active runtimes to stop.", "ok");
      refreshRuntimesQuiet();
    } catch (err) {
      toast(`Stop failed: ${err.message}`, "err");
    }
  }

  async function startGpuAcquire(ladder, waitMinutes, { noReuse = false, standardMem = false } = {}) {
    try {
      const job = await apiPost("/api/colab/acquire", {
        gpu_ladder: ladder,
        wait_minutes: waitMinutes,
        no_reuse: noReuse,
        standard_mem: standardMem,
      });
      toast(`Started GPU acquisition (${ladder})`, "ok");
      openAndStreamJob(job);
    } catch (err) {
      toast(`GPU acquire failed: ${err.message}`, "err");
    }
  }

  function bindColabControls() {
    // Load client_secret.json right in browser via FileReader
    $("c-secrets-file").addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const text = String(reader.result || "");
        $("c-secrets-json").value = text;
        try {
          const parsed = JSON.parse(text);
          const blk = parsed.installed || parsed.web || parsed;
          if (blk.project_id && !$("c-quota-project").value.trim()) {
            $("c-quota-project").value = blk.project_id;
          }
          toast(`Loaded ${file.name} locally.`, "ok");
        } catch (_) {
          toast("Loaded file, but it does not look like valid JSON.", "warn");
        }
      };
      reader.readAsText(file);
    });

    $("btn-pkce-login").addEventListener("click", async () => {
      try {
        await apiPost("/api/auth/pkce-start", {
          client_secrets_json: $("c-secrets-json").value.trim(),
          client_id: $("c-client-id").value.trim(),
          client_secret: $("c-client-secret").value.trim(),
          quota_project: $("c-quota-project").value.trim(),
          include_drive_scope: $("c-drive-scope").checked,
        });
        toast("Opened Google OAuth browser sign-in flow...", "ok");
        $("c-pkce-state").textContent = "PKCE Status: waiting_for_browser (complete login in browser tab)";
        if (state.pkcePollTimer) clearInterval(state.pkcePollTimer);
        state.pkcePollTimer = setInterval(refreshAuthStatus, 1800);
      } catch (err) {
        toast(`OAuth start failed: ${err.message}`, "err");
      }
    });

    $("btn-save-quota").addEventListener("click", async () => {
      try {
        await apiPost("/api/auth/save-quota-project", {
          quota_project: $("c-quota-project").value.trim(),
        });
        toast("Quota project saved.", "ok");
        refreshAuthStatus();
      } catch (err) {
        toast(`Save failed: ${err.message}`, "err");
      }
    });

    $("btn-verify-adc").addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/auth/verify-adc", {
          quota_project: $("c-quota-project").value.trim(),
        });
        toast(`gcloud ADC verified (${res.quota_project || res.source}).`, "ok");
        refreshAuthStatus();
      } catch (err) {
        toast(`ADC check failed: ${err.message}`, "err");
      }
    });

    $("btn-auth-logout").addEventListener("click", async () => {
      if (!window.confirm("Remove stored OAuth token from this PC?")) return;
      try {
        await apiPost("/api/auth/logout", {});
        toast("Signed out and deleted local token.", "ok");
        refreshAuthStatus();
      } catch (err) {
        toast(`Logout error: ${err.message}`, "err");
      }
    });

    $("btn-colab-acquire").addEventListener("click", () => {
      startGpuAcquire(
        $("c-acq-ladder").value.trim() || "auto",
        Number($("c-acq-wait").value || 15),
        {
          noReuse: $("c-acq-no-reuse").checked,
          standardMem: $("c-acq-std-mem").checked,
        }
      );
    });

    $("btn-refresh-runtimes").addEventListener("click", async () => {
      try {
        const data = await apiGet("/api/colab/runtimes");
        renderRuntimesTable(data.runtimes || []);
        toast(`Active runtimes: ${(data.runtimes || []).length}`, "ok");
      } catch (err) {
        toast(`Runtimes query failed: ${err.message}`, "err");
      }
    });

    $("btn-refresh-specs").addEventListener("click", refreshSpecs);
    $("btn-colab-refresh-all").addEventListener("click", async () => {
      await refreshAuthStatus();
      if (state.auth?.authenticated) {
        await refreshSpecs();
        await refreshRuntimesQuiet();
      }
    });

    // Header quick actions
    $("btn-hdr-acquire").addEventListener("click", () => {
      startGpuAcquire(
        $("r-gpu-ladder").value.trim() || "auto",
        Number($("r-wait-minutes").value || 20)
      );
    });

    $("btn-hdr-stop-all").addEventListener("click", async () => {
      if (!window.confirm("Stop and disconnect ALL active Google Colab API runtimes right now?")) return;
      await stopRuntimes({ stop_all: true });
    });
  }

  // =========================================================================
  // File Browser Modal & Streaming Local Upload
  // =========================================================================

  async function uploadLocalFileToTarget(file, targetInputId, targetDir = "") {
    try {
      toast(`Staging ${file.name}...`, "info");
      const qsParams = new URLSearchParams({ name: file.name });
      if (targetDir) qsParams.set("dir", targetDir);
      const res = await fetch(`/api/files/upload?${qsParams.toString()}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      if (targetInputId && $(targetInputId)) {
        $(targetInputId).value = data.path;
        $(targetInputId).dispatchEvent(new Event("change"));
      }
      toast(`Staged ${data.name} (${data.size_human})`, "ok");
      return data;
    } catch (err) {
      toast(`Upload failed: ${err.message}`, "err");
      return null;
    }
  }

  function openFileModal(targetInputId, storageSelectId, initialSource = "drive", kind = "video") {
    state.modalTargetId = targetInputId;
    state.modalStorageSelectId = storageSelectId;
    state.modalKind = kind;
    setModalSource(initialSource === "local" ? "local" : "drive");
    $("file-modal").classList.add("open");
    loadModalFiles();
  }

  function closeFileModal() {
    $("file-modal").classList.remove("open");
  }

  function setModalSource(src) {
    state.modalSource = src;
    setSegmentedActive("modal-source-seg", "msrc", src);
    $("modal-upload-zone").classList.toggle("hidden", src !== "local");
    $("btn-modal-up").classList.toggle("hidden", src !== "local");
    $("modal-quick-dirs")?.classList.toggle("hidden", src !== "local");
    $("modal-path-input").value =
      src === "drive" ? $("r-work-dir").value.trim() || "MyDrive/upscale" : "";
  }

  function renderModalQuickDirs(quickDirs) {
    const bar = $("modal-quick-dirs");
    if (!bar) return;
    if (!quickDirs || !quickDirs.length) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      return;
    }
    bar.classList.remove("hidden");
    bar.innerHTML = quickDirs
      .map((q) => `<button type="button" class="chip" data-quick-dir="${esc(q.path)}">${esc(q.label)}</button>`)
      .join("");
    qsa("[data-quick-dir]", bar).forEach((btn) => {
      btn.addEventListener("click", () => {
        $("modal-path-input").value = btn.dataset.quickDir;
        loadModalFiles();
      });
    });
  }

  async function loadModalFiles() {
    const list = $("modal-file-list");
    list.innerHTML = `<div class="muted" style="padding: 12px;">Loading files...</div>`;
    try {
      if (state.modalSource === "drive") {
        $("modal-quick-dirs")?.classList.add("hidden");
        const wd = $("modal-path-input").value.trim() || "MyDrive/upscale";
        const data = await apiGet(`/api/files/drive?work_dir=${encodeURIComponent(wd)}`);
        const files = data.files || [];
        if (!files.length) {
          list.innerHTML = `<div class="muted" style="padding: 12px;">No media files found in ${esc(wd)}.</div>`;
          return;
        }
        list.innerHTML = files
          .map(
            (f) => `
            <button type="button" class="file-row" data-pick-val="${esc(f.index)}" data-pick-mode="drive">
              <span class="file-row-name">[${esc(f.index)}] ${esc(f.name)} ${f.is_prepped ? '<span class="badge ok">prepped</span>' : ""}</span>
              <span class="file-row-meta">${esc(f.size_human)}</span>
            </button>`
          )
          .join("");
      } else {
        const d = $("modal-path-input").value.trim();
        const data = await apiGet(`/api/files/local?dir=${encodeURIComponent(d)}`);
        $("modal-path-input").value = data.dir || "";
        state.modalParentDir = data.parent || "";
        renderModalQuickDirs(data.quick_dirs || deviceState.hostDevice?.quick_dirs || []);
        const rows = [];
        for (const sub of data.subdirs || []) {
          rows.push(`
            <button type="button" class="file-row" data-open-dir="${esc(sub.path)}">
              <span class="file-row-name">[DIR] ${esc(sub.name)}/</span>
              <span class="file-row-meta">folder</span>
            </button>`);
        }
        const items = state.modalKind === "audio" ? data.audios || [] : [...(data.videos || []), ...(data.audios || [])];
        for (const f of items) {
          rows.push(`
            <button type="button" class="file-row" data-pick-val="${esc(f.path)}" data-pick-mode="local">
              <span class="file-row-name">${esc(f.name)}</span>
              <span class="file-row-meta">${esc(f.size_human)}</span>
            </button>`);
        }
        list.innerHTML = rows.length
          ? rows.join("")
          : `<div class="muted" style="padding: 12px;">No media files in this directory. Drag &amp; drop a file below or navigate folders.</div>`;
      }

      qsa("[data-open-dir]", list).forEach((btn) => {
        btn.addEventListener("click", () => {
          $("modal-path-input").value = btn.dataset.openDir;
          loadModalFiles();
        });
      });

      qsa("[data-pick-val]", list).forEach((btn) => {
        btn.addEventListener("click", () => {
          const val = btn.dataset.pickVal;
          const mode = btn.dataset.pickMode;
          if (state.modalTargetId && $(state.modalTargetId)) {
            $(state.modalTargetId).value = val;
            $(state.modalTargetId).dispatchEvent(new Event("change"));
          }
          if (state.modalTargetId === "r-input-video") {
            setStorageMode(mode);
          } else if (state.modalStorageSelectId && $(state.modalStorageSelectId)) {
            $(state.modalStorageSelectId).value = mode;
          }
          closeFileModal();
          toast(`Selected: ${val}`, "ok");
        });
      });
    } catch (err) {
      list.innerHTML = `<div class="alert-box err"><strong>Browse Error</strong>${esc(err.message)}</div>`;
    }
  }

  function bindModal() {
    $("btn-modal-close").addEventListener("click", closeFileModal);
    $("file-modal").addEventListener("click", (e) => {
      if (e.target === $("file-modal")) closeFileModal();
    });
    qsa(".seg-btn", $("modal-source-seg")).forEach((btn) => {
      btn.addEventListener("click", () => {
        setModalSource(btn.dataset.msrc);
        loadModalFiles();
      });
    });
    $("btn-modal-go").addEventListener("click", loadModalFiles);
    $("btn-modal-up").addEventListener("click", () => {
      if (state.modalParentDir) {
        $("modal-path-input").value = state.modalParentDir;
        loadModalFiles();
      }
    });

    const mZone = $("modal-upload-zone");
    const mInput = $("modal-upload-input");
    $("btn-modal-upload").addEventListener("click", () => mInput.click());
    mInput.addEventListener("change", async () => {
      if (mInput.files?.[0]) {
        const res = await uploadLocalFileToTarget(mInput.files[0], state.modalTargetId, $("modal-path-input").value.trim());
        mInput.value = "";
        if (res) closeFileModal();
      }
    });
    mZone.addEventListener("dragover", (e) => {
      e.preventDefault();
      mZone.classList.add("dragover");
    });
    mZone.addEventListener("dragleave", () => mZone.classList.remove("dragover"));
    mZone.addEventListener("drop", async (e) => {
      e.preventDefault();
      mZone.classList.remove("dragover");
      const file = e.dataTransfer?.files?.[0];
      if (file) {
        const res = await uploadLocalFileToTarget(file, state.modalTargetId, $("modal-path-input").value.trim());
        if (res) closeFileModal();
      }
    });
  }

  // =========================================================================
  // Boot & Schema Hydration
  // =========================================================================

  async function boot() {
    initTheme();
    initDeviceAwareness();
    bindNavigation();
    bindRestoreControls();
    bindToolControls();
    bindJobsAndCheckpoints();
    bindColabControls();
    bindModal();

    try {
      const schema = await apiGet("/api/schema");
      state.schema = schema;
      const opt = schema.options;
      $("hdr-version").textContent = `v${schema.version}`;

      if (schema.device) {
        deviceState.hostDevice = schema.device;
        if (schema.device.is_android && schema.device.default_local_dir) {
          if ($("r-local-dir").value === "./colab_api_output") {
            $("r-local-dir").value = schema.device.default_local_dir;
          }
          if ($("cp-dir").value === "./colab_api_output") {
            $("cp-dir").value = schema.device.default_local_dir;
          }
        }
        renderDeviceReadouts();
      }

      // Hydrate Restore Workbench dropdowns
      fillSelect($("r-target-res"), opt.target_res, LABELS.target_res, "auto_4K");
      fillSelect($("r-vsr-mode"), opt.vsr_modes, LABELS.vsr_mode, "turbo");
      fillSelect($("r-temporal-compression"), opt.temporal_compressions, LABELS.temporal_compression, "4");
      fillSeedVr2Models($("r-seedvr2-model"), opt.seedvr2_fp16_models, opt.seedvr2_fp8_gguf_models);
      fillSelect($("r-seedvr2-color"), opt.seedvr2_color_corrections, LABELS.seedvr2_color_correction, "lab");
      fillSelect($("r-interp-engine"), opt.interp_engines, LABELS.interp_engine, "gimm_vfi");
      fillSelect($("r-export-format"), opt.export_formats, LABELS.export_format, "h265_10bit");
      fillSelect($("r-film-grain"), opt.film_grains, LABELS.film_grain, "none");
      fillSelect($("r-audio-mode"), opt.audio_modes, LABELS.audio_mode, "copy_original");
      fillSelect($("r-normalize-lufs"), opt.loudnorm_targets, LABELS.loudnorm, "off");
      fillSelect($("r-gpu-profile"), opt.gpu_profiles, LABELS.gpu_profile, "auto");

      // Hydrate Tool dropdowns
      fillSelect($("dvd-action"), opt.dvd_actions, LABELS.dvd_action, "inspect_only");
      fillSelect($("dvd-backend"), opt.dvd_backends, LABELS.dvd_backend, "auto");
      fillSelect($("src-action"), opt.source_actions, LABELS.source_action, "inspect_only");
      fillSelect($("mv-action"), opt.mv_actions, LABELS.mv_action, "apply_cleanup");
      fillSelect($("mv-preset"), opt.mv_presets, LABELS.mv_preset, "dvd_mpeg2_cleanup");
      fillSelect($("mv-broadcast-levels"), opt.broadcast_levels, LABELS.broadcast_levels, "none");
      fillSelect($("mv-deblock"), opt.deblock_options, {}, "none");
      fillSelect($("mv-denoise"), opt.denoise_options, {}, "none");
      fillSelect($("aud-mode"), opt.audio_modes, LABELS.audio_mode, "aac_256k");
      fillSelect($("aud-lufs"), opt.loudnorm_targets, LABELS.loudnorm, "off");
      fillSelect($("cmp-mode"), opt.compare_modes, LABELS.compare_mode, "side_by_side");
      fillSelect($("cp-action"), opt.checkpoint_actions, LABELS.checkpoint_action, "list");

      // Apply initial presets cleanly
      applyMvPreset("dvd_mpeg2_cleanup");
      applyQualityPreset("dvd_best_quality");
    } catch (err) {
      toast(`Failed to load schema: ${err.message}`, "err");
    }

    await refreshAuthStatus();
    await refreshJobsList();
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
