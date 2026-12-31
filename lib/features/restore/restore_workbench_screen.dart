import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../core/models/pipeline_config.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/drive_file_browser_dialog.dart';

/// Module 1 — Restore & Upscale Workbench (Full Stage 2-4 Parity with v2.2.1).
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
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        // 1. Glossy 2000s Quality Preset Deck (Swipe-snap on Phone, wrap grid on Desktop)
        AeroGlassPanel(
          title: 'Mastering Quality Presets',
          subtitle: '1-tap tuned Stage 2–4 configurations (mirrors Colab notebook)',
          icon: Icons.auto_awesome_rounded,
          enableHoverSheen: true,
          child: LayoutBuilder(
            builder: (context, box) {
              final narrow = box.maxWidth < 600;
              final cards = qualityPresetOptions.map((key) {
                final preset = qualityPresets[key]!;
                final selected = cfg.qualityPreset == key;
                return _GlossyPresetPad(
                  preset: preset,
                  selected: selected,
                  width: narrow ? 235 : null,
                  onTap: () => notifier.applyPreset(key),
                );
              }).toList();

              if (narrow) {
                return SizedBox(
                  height: 112,
                  child: ListView.separated(
                    scrollDirection: Axis.horizontal,
                    physics: const BouncingScrollPhysics(),
                    itemCount: cards.length,
                    separatorBuilder: (_, __) => const SizedBox(width: 8),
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
        const SizedBox(height: 12),

        // 2. Storage Mode & Media Source Deck
        AeroGlassPanel(
          title: 'Storage Mode & Source Input',
          subtitle: 'Google Drive REST v3 (datacenter speed) or Local 24 MiB chunk streaming',
          icon: Icons.folder_special_rounded,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: form.storageMode,
                segments: const <({String value, String label, IconData? icon})>[
                  (
                    value: 'drive',
                    label: 'Google Drive (MyDrive/upscale)',
                    icon: Icons.add_to_drive_rounded,
                  ),
                  (
                    value: 'local',
                    label: 'Local Device (24 MB Chunks)',
                    icon: Icons.sd_storage_rounded,
                  ),
                ],
                onChanged: (mode) =>
                    notifier.updateForm((s) => s.copyWith(storageMode: mode)),
              ),
              const SizedBox(height: 12),
              AeroTextField(
                label: 'Input Video / Batch Queue',
                helperTag: 'index · filename · 1,2 · batch_all · auto_latest_prepped',
                value: cfg.inputVideo,
                mono: true,
                hintText: form.storageMode == 'drive'
                    ? '1 or video.mkv or 1,2 or batch_all'
                    : '/path/to/video.mkv',
                onChanged: (v) =>
                    notifier.updateConfig((c) => c.copyWith(inputVideo: v)),
                trailing: form.storageMode == 'drive'
                    ? AeroGelButton(
                        label: 'Drive',
                        icon: Icons.cloud_queue_rounded,
                        variant: AeroButtonVariant.aqua,
                        compact: true,
                        onPressed: () => _browseDrive(context, ref),
                      )
                    : AeroGelButton(
                        label: 'Pick File',
                        icon: Icons.video_library_rounded,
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
                  _quickChip(aero, '#1 First Video', () {
                    notifier.updateConfig((c) => c.copyWith(inputVideo: '1'));
                  }),
                  _quickChip(aero, 'batch_all', () {
                    notifier
                        .updateConfig((c) => c.copyWith(inputVideo: 'batch_all'));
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
              const SizedBox(height: 12),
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
                    label: 'Optional Local Mirror Download Dir',
                    value: form.downloadDir,
                    mono: true,
                    hintText: '(leave blank for Drive only)',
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
        const SizedBox(height: 12),

        // 3. Stage 2 — Diffusion Super-Resolution Upscaler
        AeroGlassPanel(
          title: 'Stage 2 · Diffusion Super-Resolution',
          subtitle: 'FlashVSR+ streaming (Triton/SDPA) or SeedVR2 (9 verified models)',
          icon: Icons.hd_rounded,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: cfg.upscalerEngine,
                segments: const <({String value, String label, IconData? icon})>[
                  (
                    value: 'flashvsr_plus',
                    label: 'FlashVSR+ Streaming',
                    icon: Icons.flash_on_rounded,
                  ),
                  (
                    value: 'seedvr2',
                    label: 'SeedVR2 Diffusion (9 Models)',
                    icon: Icons.blur_on_rounded,
                  ),
                ],
                onChanged: (eng) => notifier.updateConfig(
                  (c) => c.copyWith(upscalerEngine: eng),
                  switchToCustomIfPreset: true,
                ),
              ),
              const SizedBox(height: 12),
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
                subtitle: 'Enable only for un-prepped interlaced sources (prefer Tool 1 for DVD telecine)',
                value: cfg.useDeinterlace,
                onChanged: (v) =>
                    notifier.updateConfig((c) => c.copyWith(useDeinterlace: v)),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),

        // 4. Stage 3 & Stage 4 — Frame Interpolation, Export, Film Grain & Audio
        AeroGlassPanel(
          title: 'Stages 3–4 · Frame Interpolation, Export & Finishing',
          subtitle: 'GIMM-VFI / RIFE, 10-bit HEVC / ProRes 422 HQ, 35mm Luma Grain & EBU R128',
          icon: Icons.movie_filter_rounded,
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
                  label: 'Post-Scale 35mm Film Grain (Luma-Only)',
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
        const SizedBox(height: 12),

        // 5. Chunking, Test Clip & Colab GPU Priority Ladder
        AeroGlassPanel(
          title: 'Chunking, Test Clip & Colab GPU Priority Ladder',
          subtitle: 'Checkpoints save per chunk to MyDrive/upscale/chunks/ or Local dir',
          icon: Icons.memory_rounded,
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
                  helperTag: '0 = full video',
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
              const SizedBox(height: 12),
              _ResponsiveTwoCol(
                left: AeroTextField(
                  label: 'GPU Fallback Ladder',
                  helperTag: 'auto · G4,A100,L4 · L4,T4',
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
                  hintText: 'runtimes/... (leave blank to auto-acquire)',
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
                subtitle: 'Calls DELETE /v1beta/{runtime} strictly after output persistence check (Recommended)',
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
              const SizedBox(height: 14),
              Wrap(
                spacing: 10,
                runSpacing: 10,
                children: <Widget>[
                  AeroGelButton(
                    label: blocked
                        ? 'Blocked by GPU Guardrail'
                        : 'Launch Restore Job on Colab API',
                    icon: Icons.rocket_launch_rounded,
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
                    icon: Icons.copy_rounded,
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
    return GestureDetector(
      onTap: () {
        HapticFeedback.selectionClick();
        onTap();
      },
      child: MouseRegion(
        cursor: SystemMouseCursors.click,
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

class _GlossyPresetPad extends StatelessWidget {
  const _GlossyPresetPad({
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
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      child: GestureDetector(
        onTap: () {
          HapticFeedback.selectionClick();
          onTap();
        },
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 160),
          width: width,
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(10),
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              stops: const <double>[0.0, 0.45, 1.0],
              colors: selected
                  ? <Color>[
                      aero.accentPrimary.withValues(alpha: aero.isDark ? 0.42 : 0.30),
                      aero.accentPrimary.withValues(alpha: aero.isDark ? 0.22 : 0.14),
                      aero.accentAqua.withValues(alpha: aero.isDark ? 0.18 : 0.10),
                    ]
                  : <Color>[
                      aero.isDark
                          ? const Color(0xFF23364C)
                          : const Color(0xF5FFFFFF),
                      aero.isDark
                          ? const Color(0xFF162435)
                          : const Color(0xE8EAF4FD),
                      aero.isDark
                          ? const Color(0xFF101C2A)
                          : const Color(0xE0D9EAF9),
                    ],
            ),
            border: Border.all(
              color: selected ? aero.accentAqua : aero.inputBorder,
              width: selected ? 1.5 : 1,
            ),
            boxShadow: selected
                ? <BoxShadow>[
                    BoxShadow(color: aero.accentGlow, blurRadius: 12),
                  ]
                : null,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Row(
                children: <Widget>[
                  AeroStatusLed(
                    color: selected ? AeroLedColor.cyan : AeroLedColor.off,
                    size: 8,
                  ),
                  const SizedBox(width: 7),
                  Expanded(
                    child: Text(
                      preset.title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontFamily: 'Inter',
                        fontSize: 12.6,
                        fontWeight: FontWeight.w700,
                        color: aero.textPrimary,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                preset.subtitle,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: aeroMonoStyle(
                  fontSize: 10.6,
                  color: selected ? aero.accentPrimary : aero.textSecondary,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                'GPUs: ${preset.recommendedGpus.take(3).join(' · ')}',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: aeroMonoStyle(fontSize: 9.8, color: aero.textMuted),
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
        if (box.maxWidth < 520) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[left, const SizedBox(height: 10), right],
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
        if (box.maxWidth < 580) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              a,
              const SizedBox(height: 10),
              b,
              const SizedBox(height: 10),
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
