import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../core/models/pipeline_config.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_icons.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/drive_file_browser_dialog.dart';

/// Module 1 — Restore & Upscale Workbench (Pure-Widgets Windows 7 Aero Glass).
/// Full Stage 2–4 parity with zero Material widgets and zero truncated labels.
class RestoreWorkbenchScreen extends ConsumerWidget {
  const RestoreWorkbenchScreen({super.key});

  Future<void> _pickLocalInput(WidgetRef ref) async {
    final files = await FilePicker.pickFiles(type: FileType.video);
    if (files.isEmpty) return;
    final paths = files
        .map((f) => f.path)
        .whereType<String>()
        .where((s) => s.isNotEmpty)
        .toList();
    if (paths.isEmpty) return;
    ref.read(restoreFormProvider.notifier).updateForm(
          (s) => s.copyWith(
            storageMode: 'local',
            config: s.config.copyWith(inputVideo: paths.join(', ')),
          ),
        );
  }

  Future<void> _browseDrive(BuildContext context, WidgetRef ref) async {
    final form = ref.read(restoreFormProvider);
    final picked = await showDriveFileBrowserDialog(
      context,
      workDir: form.workDir.trim().isEmpty ? 'MyDrive/upscale' : form.workDir,
      allowMulti: true,
    );
    if (picked != null && picked.isNotEmpty) {
      ref.read(restoreFormProvider.notifier).updateConfig(
            (c) => c.copyWith(inputVideo: picked),
          );
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final aero = AeroThemeData.of(context);
    final form = ref.watch(restoreFormProvider);
    final preview = ref.watch(livePlanPreviewProvider);
    final cfg = form.config;
    final blocked = preview.gpuPlan.blockingErrors.isNotEmpty;
    final notifier = ref.read(restoreFormProvider.notifier);

    return ListView(
      padding: const EdgeInsets.only(bottom: 18),
      children: <Widget>[
        // 1. Mastering Quality Presets (Windows 7 Aero Glass Window)
        AeroGlassPanel(
          title: 'Mastering Quality Presets',
          subtitle: '1-tap Stage 2–4 profiles synced with Colab notebook',
          glyph: AeroGlyph.restorePrism,
          enableHoverSheen: true,
          child: LayoutBuilder(
            builder: (context, box) {
              final narrow = box.maxWidth < 580;
              final cards = qualityPresetOptions.map((key) {
                final preset = qualityPresets[key]!;
                final selected = cfg.qualityPreset == key;
                return _Win7PresetTile(
                  preset: preset,
                  selected: selected,
                  width: narrow ? 214 : null,
                  onTap: () => notifier.applyPreset(key),
                );
              }).toList();

              if (narrow) {
                return SizedBox(
                  height: 94,
                  child: ListView.separated(
                    scrollDirection: Axis.horizontal,
                    physics: const BouncingScrollPhysics(),
                    itemCount: cards.length,
                    separatorBuilder: (_, __) => const SizedBox(width: 7),
                    itemBuilder: (_, i) => cards[i],
                  ),
                );
              }
              return Wrap(
                spacing: 8,
                runSpacing: 8,
                children: cards
                    .map(
                      (c) => SizedBox(
                        width: (box.maxWidth - 16) / 3,
                        child: c,
                      ),
                    )
                    .toList(),
              );
            },
          ),
        ),
        const SizedBox(height: 10),

        // 2. Storage Mode & Source Input
        AeroGlassPanel(
          title: 'Storage Mode & Source Input',
          subtitle: 'Google Drive REST v3 or Local 24 MiB chunk streaming',
          glyph: AeroGlyph.folder,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: form.storageMode,
                segments: const <({String value, String label, AeroGlyph? glyph})>[
                  (
                    value: 'drive',
                    label: 'Google Drive',
                    glyph: AeroGlyph.cloud,
                  ),
                  (
                    value: 'local',
                    label: 'Local Device',
                    glyph: AeroGlyph.storage,
                  ),
                ],
                onChanged: (mode) =>
                    notifier.updateForm((s) => s.copyWith(storageMode: mode)),
              ),
              const SizedBox(height: 10),
              AeroTextField(
                label: 'Input Video / Batch Queue',
                helperTag: '1 · filename · 1,2 · batch_all',
                value: cfg.inputVideo,
                mono: true,
                hintText: form.storageMode == 'drive'
                    ? '1 or video.mkv or batch_all'
                    : '/path/to/video.mkv',
                onChanged: (v) =>
                    notifier.updateConfig((c) => c.copyWith(inputVideo: v)),
                trailing: form.storageMode == 'drive'
                    ? AeroGelButton(
                        label: 'Drive',
                        glyph: AeroGlyph.cloud,
                        variant: AeroButtonVariant.aqua,
                        compact: true,
                        onPressed: () => _browseDrive(context, ref),
                      )
                    : AeroGelButton(
                        label: 'Browse',
                        glyph: AeroGlyph.videoFile,
                        variant: AeroButtonVariant.aqua,
                        compact: true,
                        onPressed: () => _pickLocalInput(ref),
                      ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: <Widget>[
                  _quickChip(aero, '#1 First', () {
                    notifier.updateConfig((c) => c.copyWith(inputVideo: '1'));
                  }),
                  _quickChip(aero, 'batch_all', () {
                    notifier.updateConfig(
                      (c) => c.copyWith(inputVideo: 'batch_all'),
                    );
                  }),
                  _quickChip(aero, 'auto_latest_prepped', () {
                    notifier.updateConfig(
                      (c) => c.copyWith(inputVideo: 'auto_latest_prepped'),
                    );
                  }),
                  if (form.storageMode == 'drive')
                    _quickChip(aero, 'Browse / Upload Drive', () {
                      _browseDrive(context, ref);
                    }),
                ],
              ),
              const SizedBox(height: 10),
              if (form.storageMode == 'drive')
                _ResponsiveTwoCol(
                  left: AeroTextField(
                    label: 'Drive Work Directory',
                    value: form.workDir,
                    mono: true,
                    onChanged: (v) =>
                        notifier.updateForm((s) => s.copyWith(workDir: v)),
                  ),
                  right: AeroTextField(
                    label: 'Optional Local Mirror Dir',
                    value: form.downloadDir,
                    mono: true,
                    hintText: '(blank = Drive only)',
                    onChanged: (v) =>
                        notifier.updateForm((s) => s.copyWith(downloadDir: v)),
                  ),
                )
              else
                AeroTextField(
                  label: 'Local Checkpoint & Output Directory',
                  value: form.localDir,
                  mono: true,
                  onChanged: (v) =>
                      notifier.updateForm((s) => s.copyWith(localDir: v)),
                ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 3. Stage 2 — Diffusion Super-Resolution
        AeroGlassPanel(
          title: 'Stage 2 · Diffusion Super-Resolution',
          subtitle: 'FlashVSR+ streaming (Triton/SDPA) or SeedVR2 (9 models)',
          glyph: AeroGlyph.bolt,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: cfg.upscalerEngine,
                segments: const <({String value, String label, AeroGlyph? glyph})>[
                  (
                    value: 'flashvsr_plus',
                    label: 'FlashVSR+',
                    glyph: AeroGlyph.bolt,
                  ),
                  (
                    value: 'seedvr2',
                    label: 'SeedVR2 (9 Models)',
                    glyph: AeroGlyph.restorePrism,
                  ),
                ],
                onChanged: (eng) => notifier.updateConfig(
                  (c) => c.copyWith(upscalerEngine: eng),
                  switchToCustomIfPreset: true,
                ),
              ),
              const SizedBox(height: 10),
              _ResponsiveTwoCol(
                left: AeroDropdown<String>(
                  label: 'Target Resolution & Aspect',
                  value: cfg.targetRes,
                  items: targetResOptions,
                  itemLabel: (r) => switch (r) {
                    'auto_4K' => 'auto_4K (Auto-Aspect 4K)',
                    'auto_1080p' => 'auto_1080p (Auto-Aspect 1080p)',
                    '4K' => '4K (3840×2160 · 16:9)',
                    '1080p' => '1080p (1920×1080 · 16:9)',
                    '4K_4:3' => '4K_4:3 (2880×2160 · 4:3)',
                    '1080p_4:3' => '1080p_4:3 (1440×1080 · 4:3)',
                    _ => r,
                  },
                  onChanged: (r) => notifier.updateConfig(
                    (c) => c.copyWith(targetRes: r),
                    switchToCustomIfPreset: true,
                  ),
                ),
                right: cfg.upscalerEngine == 'flashvsr_plus'
                    ? AeroDropdown<String>(
                        label: 'FlashVSR+ Mode',
                        value: cfg.vsrMode,
                        items: vsrModeOptions,
                        itemLabel: (m) => switch (m) {
                          'turbo' => 'turbo (Fast · Safe on L4 4K)',
                          'base' => 'base (Full Attention · A100/G4/1080p)',
                          'v1' => 'v1 (Classic Full · A100/G4/1080p)',
                          _ => m,
                        },
                        onChanged: (m) => notifier.updateConfig(
                          (c) => c.copyWith(vsrMode: m),
                          switchToCustomIfPreset: true,
                        ),
                      )
                    : AeroDropdown<String>(
                        label: 'SeedVR2 Color Correction',
                        value: cfg.seedvr2ColorCorrection,
                        items: seedvr2ColorCorrectionOptions,
                        onChanged: (cc) => notifier.updateConfig(
                          (c) => c.copyWith(seedvr2ColorCorrection: cc),
                          switchToCustomIfPreset: true,
                        ),
                      ),
              ),
              const SizedBox(height: 10),
              if (cfg.upscalerEngine == 'flashvsr_plus')
                AeroDropdown<int>(
                  label: 'Temporal Compression (FlashVSR+)',
                  value: cfg.temporalCompression,
                  items: temporalCompressionOptions,
                  itemLabel: (tc) => switch (tc) {
                    4 => '4× (Recommended · Lowest VRAM)',
                    2 => '2× (Higher temporal detail)',
                    1 => '1× (Max temporal fidelity · Heavy VRAM)',
                    _ => '$tc×',
                  },
                  onChanged: (tc) => notifier.updateConfig(
                    (c) => c.copyWith(temporalCompression: tc),
                    switchToCustomIfPreset: true,
                  ),
                )
              else
                AeroDropdown<String>(
                  label: 'SeedVR2 Model Checkpoint (9 Verified)',
                  value: cfg.seedvr2Model,
                  items: seedvr2AllowedModels,
                  itemLabel: _formatSeedvr2Label,
                  onChanged: (m) => notifier.updateConfig(
                    (c) => c.copyWith(seedvr2Model: m),
                    switchToCustomIfPreset: true,
                  ),
                ),
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'Pre-Stage BWDIF Deinterlace',
                subtitle: 'Enable only for un-prepped interlaced video (prefer Tool 1 for DVD telecine)',
                value: cfg.useDeinterlace,
                onChanged: (v) =>
                    notifier.updateConfig((c) => c.copyWith(useDeinterlace: v)),
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 4. Stages 3–4 — Frame Interpolation, Export, Film Grain & Audio
        AeroGlassPanel(
          title: 'Stages 3–4 · VFI, Export, Grain & Audio',
          subtitle: 'GIMM-VFI / RIFE, 10-bit HEVC / ProRes 422 HQ, 35mm Grain & EBU R128',
          glyph: AeroGlyph.videoFile,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              _ResponsiveTwoCol(
                left: AeroDropdown<int>(
                  label: 'Frame Rate Multiplier',
                  value: cfg.interpMulti,
                  items: interpMultiOptions,
                  itemLabel: (m) => switch (m) {
                    1 => '1× Skip (Keep Native Film/TV FPS)',
                    2 => '2× Smooth Motion',
                    4 => '4× High-FPS Fluid Motion',
                    _ => '$m×',
                  },
                  onChanged: (m) => notifier.updateConfig(
                    (c) => c.copyWith(interpMulti: m),
                    switchToCustomIfPreset: true,
                  ),
                ),
                right: AeroDropdown<String>(
                  label: 'Interpolation Engine',
                  value: cfg.interpEngine,
                  items: interpEngineOptions,
                  itemLabel: (e) => e == 'gimm_vfi'
                      ? 'GIMM-VFI-R-P (Best Detail)'
                      : 'Practical-RIFE v4.25 (Fastest)',
                  onChanged: (e) => notifier.updateConfig(
                    (c) => c.copyWith(interpEngine: e),
                    switchToCustomIfPreset: true,
                  ),
                ),
              ),
              const SizedBox(height: 10),
              _ResponsiveTwoCol(
                left: AeroDropdown<String>(
                  label: 'Master Export Codec',
                  value: cfg.exportFormat,
                  items: exportFormatOptions,
                  itemLabel: (f) => switch (f) {
                    'h265_10bit' => 'H.265 10-bit MP4 (hvc1 · Recommended)',
                    'h264_compat' => 'H.264 8-bit MP4 (Universal Compat)',
                    'prores_422_hq' => 'Apple ProRes 422 HQ (.mov Master)',
                    _ => f,
                  },
                  onChanged: (f) => notifier.updateConfig(
                    (c) => c.copyWith(exportFormat: f),
                    switchToCustomIfPreset: true,
                  ),
                ),
                right: AeroDropdown<String>(
                  label: 'Post-Scale 35mm Film Grain',
                  value: cfg.filmGrain,
                  items: filmGrainOptions,
                  itemLabel: (g) => switch (g) {
                    'none' => 'None (Clean Digital)',
                    'subtle_35mm' => 'Subtle 35mm (Organic Texture)',
                    'medium_35mm' => 'Medium 35mm (Classic MV Film)',
                    'heavy_35mm' => 'Heavy 35mm (Gritty Analog)',
                    _ => g,
                  },
                  onChanged: (g) =>
                      notifier.updateConfig((c) => c.copyWith(filmGrain: g)),
                ),
              ),
              const SizedBox(height: 10),
              _ResponsiveTwoCol(
                left: AeroDropdown<String>(
                  label: 'Audio Track Mode',
                  value: cfg.audioMode,
                  items: audioModeOptions,
                  itemLabel: (a) => switch (a) {
                    'copy_original' => 'Copy Original Stream (Lossless)',
                    'aac_256k' => 'AAC 256 kbps Stereo',
                    'aac_320k' => 'AAC 320 kbps High Quality',
                    _ => a,
                  },
                  onChanged: (a) => notifier.updateConfig(
                    (c) => c.copyWith(audioMode: a),
                    switchToCustomIfPreset: true,
                  ),
                ),
                right: AeroDropdown<String>(
                  label: '2-Pass EBU R128 Loudness (LUFS)',
                  value: cfg.normalizeLufs,
                  items: loudnormOptions,
                  itemLabel: (l) => switch (l) {
                    'off' => 'Off (Keep Source Levels)',
                    '-14' => '-14 LUFS (YouTube / Streaming)',
                    '-16' => '-16 LUFS (Apple / Mobile)',
                    '-23' => '-23 LUFS (EBU Broadcast)',
                    _ => '$l LUFS',
                  },
                  onChanged: (l) => notifier
                      .updateConfig((c) => c.copyWith(normalizeLufs: l)),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 5. Chunking, Test Clip & Colab GPU Priority Ladder
        AeroGlassPanel(
          title: 'Chunking, Test Clip & Colab GPU Ladder',
          subtitle: 'Checkpoints save per chunk to MyDrive/upscale/chunks/ or Local dir',
          glyph: AeroGlyph.cloud,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              _ResponsiveThreeCol(
                a: AeroTextField(
                  label: 'Chunk Seconds',
                  value: cfg.chunkSeconds.toString(),
                  mono: true,
                  keyboardType: TextInputType.number,
                  onChanged: (v) {
                    final parsed = int.tryParse(v.trim());
                    if (parsed != null && parsed >= 0) {
                      notifier.updateConfig(
                        (c) => c.copyWith(chunkSeconds: parsed),
                        switchToCustomIfPreset: true,
                      );
                    }
                  },
                ),
                b: AeroTextField(
                  label: 'Test Clip Seconds',
                  helperTag: '0 = full',
                  value: cfg.testSeconds.toString(),
                  mono: true,
                  keyboardType: TextInputType.number,
                  onChanged: (v) {
                    final parsed = int.tryParse(v.trim());
                    if (parsed != null && parsed >= 0) {
                      notifier.updateConfig(
                        (c) => c.copyWith(testSeconds: parsed),
                      );
                    }
                  },
                ),
                c: AeroTextField(
                  label: 'Test Start Time',
                  helperTag: '0 or MM:SS',
                  value: cfg.testStartTime,
                  mono: true,
                  onChanged: (v) {
                    try {
                      notifier.updateConfig(
                        (c) => c.copyWith(testStartTime: v),
                      );
                    } catch (_) {}
                  },
                ),
              ),
              const SizedBox(height: 10),
              _ResponsiveTwoCol(
                left: AeroTextField(
                  label: 'GPU Fallback Ladder',
                  helperTag: 'auto · G4,A100,L4',
                  value: form.gpuLadder,
                  mono: true,
                  onChanged: (v) =>
                      notifier.updateForm((s) => s.copyWith(gpuLadder: v)),
                ),
                right: AeroTextField(
                  label: 'Max Queue Wait (Minutes)',
                  value: form.waitMinutes.round().toString(),
                  mono: true,
                  keyboardType: TextInputType.number,
                  onChanged: (v) {
                    final m = double.tryParse(v.trim());
                    if (m != null && m > 0) {
                      notifier.updateForm((s) => s.copyWith(waitMinutes: m));
                    }
                  },
                ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: <Widget>[
                  for (final presetLadder in const <String>[
                    'auto',
                    'G4,H100,A100,L4',
                    'A100,L4',
                    'L4,T4',
                  ])
                    _quickChip(aero, presetLadder, () {
                      notifier.updateForm(
                        (s) => s.copyWith(gpuLadder: presetLadder),
                      );
                    }),
                ],
              ),
              const SizedBox(height: 10),
              _ResponsiveTwoCol(
                left: AeroTextField(
                  label: 'Attach Existing Runtime (Optional)',
                  value: form.runtimeName,
                  mono: true,
                  hintText: 'runtimes/...',
                  onChanged: (v) =>
                      notifier.updateForm((s) => s.copyWith(runtimeName: v)),
                ),
                right: AeroDropdown<String>(
                  label: 'GPU Tuning Profile Override',
                  value: cfg.gpuProfile,
                  items: gpuProfileOptions,
                  onChanged: (gp) =>
                      notifier.updateConfig((c) => c.copyWith(gpuProfile: gp)),
                ),
              ),
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'Auto-Disconnect GPU After Verified Output',
                subtitle: 'Calls DELETE /v1beta/{runtime} strictly after output persistence check',
                value: !form.keepRuntime,
                onChanged: (autoDisc) => notifier.updateForm(
                  (s) => s.copyWith(keepRuntime: !autoDisc),
                ),
              ),
              AeroDeckSwitch(
                label: 'Reuse Active Matching Runtime',
                subtitle: 'Skip allocation queue if an eligible matching runtime is already running',
                value: !form.noReuse,
                onChanged: (reuse) =>
                    notifier.updateForm((s) => s.copyWith(noReuse: !reuse)),
              ),
              AeroDeckSwitch(
                label: 'Prefer High-RAM Runtime Shape',
                subtitle: 'Recommended for 4K diffusion caches & large clips',
                value: !form.standardMem,
                onChanged: (hi) =>
                    notifier.updateForm((s) => s.copyWith(standardMem: !hi)),
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: blocked
                        ? 'Blocked by GPU Guardrail'
                        : 'Launch Restore Job',
                    glyph: blocked ? AeroGlyph.error : AeroGlyph.bolt,
                    variant: blocked
                        ? AeroButtonVariant.danger
                        : AeroButtonVariant.primary,
                    onPressed: blocked
                        ? null
                        : () =>
                            ref.read(jobsProvider.notifier).startRestoreJob(),
                  ),
                  AeroGelButton(
                    label: 'Copy Synced CLI',
                    glyph: AeroGlyph.copy,
                    variant: AeroButtonVariant.aqua,
                    onPressed: () {
                      Clipboard.setData(ClipboardData(text: preview.cliCommand));
                      ref.read(toastProvider.notifier).show(
                            'Dry-run verified & CLI copied to clipboard.',
                            level: AeroToastLevel.ok,
                          );
                    },
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _quickChip(AeroThemeData aero, String text, VoidCallback onTap) {
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      child: GestureDetector(
        onTap: () {
          HapticFeedback.selectionClick();
          onTap();
        },
        child: AeroBadge(text: text, mono: true),
      ),
    );
  }

  String _formatSeedvr2Label(String model) {
    if (model.contains('7b_sharp_fp8')) {
      return '7B Sharp · FP8 Mixed (Recommended L4/A100)';
    }
    if (model.contains('7b_fp8')) return '7B Base · FP8 Mixed';
    if (model.contains('7b_sharp_fp16')) return '7B Sharp · Full FP16 (A100/H100/G4)';
    if (model.contains('7b_fp16')) return '7B Base · Full FP16 (A100/H100/G4)';
    if (model.contains('3b_fp16')) return '3B · Full FP16';
    if (model.contains('3b_fp8')) return '3B · FP8 (Fast L4)';
    if (model.contains('3b-Q8')) return '3B · GGUF Q8_0 (T4/Budget)';
    if (model.contains('7b_sharp-Q4')) return '7B Sharp · GGUF Q4_K_M';
    if (model.contains('7b-Q4')) return '7B Base · GGUF Q4_K_M';
    return model;
  }
}

/// Windows 7 Explorer-style Glossy Selectable Preset Tile.
class _Win7PresetTile extends StatefulWidget {
  const _Win7PresetTile({
    required this.preset,
    required this.selected,
    required this.onTap,
    this.width,
  });

  final QualityPreset preset;
  final bool selected;
  final VoidCallback onTap;
  final double? width;

  @override
  State<_Win7PresetTile> createState() => _Win7PresetTileState();
}

class _Win7PresetTileState extends State<_Win7PresetTile> {
  bool _hover = false;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final active = widget.selected;
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      onEnter: (_) => setState(() => _hover = true),
      onExit: (_) => setState(() => _hover = false),
      child: GestureDetector(
        onTap: () {
          HapticFeedback.selectionClick();
          widget.onTap();
        },
        child: Container(
          width: widget.width,
          padding: const EdgeInsets.all(9),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(4.5),
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              stops: const <double>[0.0, 0.46, 0.48, 1.0],
              colors: active
                  ? (aero.isDark
                      ? const <Color>[
                          Color(0xAA2F8CE0),
                          Color(0x991962B2),
                          Color(0x99114E91),
                          Color(0xAA1C70C7),
                        ]
                      : const <Color>[
                          Color(0xFFF0FAFF),
                          Color(0xFFD5EEFD),
                          Color(0xFFB7E1FB),
                          Color(0xFFDFF3FE),
                        ])
                  : (aero.isDark
                      ? <Color>[
                          _hover
                              ? const Color(0xCC26486B)
                              : const Color(0xCC1C3550),
                          const Color(0xCC13263C),
                          const Color(0xCC0D1D30),
                          const Color(0xCC142940),
                        ]
                      : <Color>[
                          const Color(0xFAFFFFFF),
                          _hover
                              ? const Color(0xF5EBF7FF)
                              : const Color(0xF2EFF5FA),
                          _hover
                              ? const Color(0xF2D4ECFD)
                              : const Color(0xEDE0EAF4),
                          const Color(0xF5EDF4FA),
                        ]),
            ),
            border: Border.all(
              color: active
                  ? aero.inputFocusBorder
                  : (_hover ? aero.selectionBorder : aero.inputBorder),
              width: active ? 1.2 : 1.0,
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Row(
                children: <Widget>[
                  AeroStatusLed(
                    color: active ? AeroLedColor.cyan : AeroLedColor.off,
                    size: 8,
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      widget.preset.title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: aeroUiStyle(
                        fontSize: 12.2,
                        fontWeight: FontWeight.w700,
                        color: aero.textPrimary,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 3.5),
              Text(
                widget.preset.subtitle,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: aeroMonoStyle(
                  fontSize: 10.3,
                  color: active ? aero.accentAzure : aero.textSecondary,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                'GPUs: ${widget.preset.recommendedGpus.take(3).join(' · ')}',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: aeroMonoStyle(fontSize: 9.6, color: aero.textMuted),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ResponsiveTwoCol extends StatelessWidget {
  const _ResponsiveTwoCol({required this.left, required this.right});
  final Widget left;
  final Widget right;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, box) {
        if (box.maxWidth < 500) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[left, const SizedBox(height: 9), right],
          );
        }
        return Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Expanded(child: left),
            const SizedBox(width: 10),
            Expanded(child: right),
          ],
        );
      },
    );
  }
}

class _ResponsiveThreeCol extends StatelessWidget {
  const _ResponsiveThreeCol({
    required this.a,
    required this.b,
    required this.c,
  });
  final Widget a;
  final Widget b;
  final Widget c;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, box) {
        if (box.maxWidth < 560) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              a,
              const SizedBox(height: 9),
              b,
              const SizedBox(height: 9),
              c,
            ],
          );
        }
        return Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Expanded(child: a),
            const SizedBox(width: 10),
            Expanded(child: b),
            const SizedBox(width: 10),
            Expanded(child: c),
          ],
        );
      },
    );
  }
}
