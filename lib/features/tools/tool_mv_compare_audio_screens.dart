import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../core/domain/cli_builder.dart';
import '../../core/models/pipeline_config.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/drive_file_browser_dialog.dart';
import '../../widgets/vfd_signal_well.dart';

/// Module 5 — Tool 2 · MV Cleanup & QC (All 6 presets + VHS/TV/delogo/7.5 IRE/cadence/slate controls).
class ToolMvCleanupScreen extends ConsumerStatefulWidget {
  const ToolMvCleanupScreen({super.key});

  @override
  ConsumerState<ToolMvCleanupScreen> createState() =>
      _ToolMvCleanupScreenState();
}

class _ToolMvCleanupScreenState extends ConsumerState<ToolMvCleanupScreen> {
  String _storage = 'drive';
  String _gpu = 'NONE';
  String _inputVideo = '1';
  String _action = 'apply_cleanup';
  String _preset = 'dvd_mpeg2_cleanup';
  String _vhsBottom = '0';
  String _sideCrop = '0';
  String _chromaX = '0';
  String _chromaY = '0';
  bool _fixRainbow = false;
  bool _deband = true;
  String _deblock = 'weak';
  String _denoise = 'light';
  String _delogoRect = '';
  String _broadcastLevels = 'none';
  bool _fix601 = true;
  String _diagTs = '00:00:25';
  bool _create4Way = true;
  String _gridStep = '64';
  String _minBlackSec = '0.5';
  bool _losslessTrim = true;
  String _dryRunCli = '';

  void _applyMvPreset(String name) {
    final mp = mvCleanupPresets[name];
    if (mp == null) return;
    setState(() {
      _preset = name;
      if (name != 'custom') {
        _vhsBottom = mp.vhsBottomCropPx.toString();
        _sideCrop = mp.sideOverscanCropPx.toString();
        _chromaX = mp.chromaShiftX.toString();
        _chromaY = mp.chromaShiftY.toString();
        _fixRainbow = mp.fixRainbow;
        _deband = mp.deband;
        _deblock = mp.deblock;
        _denoise = mp.denoiseStrength;
        _broadcastLevels = mp.fixBroadcastLevels;
        _fix601 = mp.fixColor601To709;
      }
    });
  }

  void _markCustom() {
    if (_preset != 'custom') _preset = 'custom';
  }

  Map<String, dynamic> _buildParams() => <String, dynamic>{
        'input_video': _inputVideo.trim().isEmpty ? '1' : _inputVideo.trim(),
        'action': _action,
        'preset': _preset,
        'vhs_bottom_crop_px': int.tryParse(_vhsBottom.trim()) ?? 0,
        'side_overscan_crop_px': int.tryParse(_sideCrop.trim()) ?? 0,
        'chroma_shift_x': double.tryParse(_chromaX.trim()) ?? 0.0,
        'chroma_shift_y': double.tryParse(_chromaY.trim()) ?? 0.0,
        'fix_rainbow': _fixRainbow,
        'deband': _deband,
        'deblock': _deblock,
        'denoise_strength': _denoise,
        'delogo_rect': _delogoRect.trim(),
        'fix_broadcast_levels': _broadcastLevels,
        'fix_color_601_to_709': _fix601,
        'diagnostic_timestamp': _diagTs.trim().isEmpty ? '00:00:25' : _diagTs.trim(),
        'create_4way_clip': _create4Way,
        'grid_step': int.tryParse(_gridStep.trim()) ?? 64,
        'min_black_sec': double.tryParse(_minBlackSec.trim()) ?? 0.5,
        'lossless_trim': _losslessTrim,
      };

  @override
  Widget build(BuildContext context) {
    final form = ref.watch(restoreFormProvider);
    final aero = AeroThemeData.of(context);
    final presetInfo = mvCleanupPresets[_preset];

    return ListView(
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        AeroGlassPanel(
          title: 'Tool 2 · 90s/2000s MV Cleanup & Broadcast QC',
          subtitle: '6 tuned cleanup presets, VHS head-switching crop, chroma shift, delogo grid, 7.5 IRE QC, 4-way cadence proof & black slate trim',
          icon: Icons.cleaning_services_rounded,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _storage,
                segments: const <({String value, String label, IconData? icon})>[
                  (value: 'drive', label: 'Google Drive', icon: Icons.add_to_drive_rounded),
                  (value: 'local', label: 'Local Video', icon: Icons.sd_storage_rounded),
                ],
                onChanged: (v) => setState(() => _storage = v),
              ),
              const SizedBox(height: 12),
              AeroTextField(
                label: 'Input Video',
                value: _inputVideo,
                mono: true,
                onChanged: (v) => setState(() => _inputVideo = v),
                trailing: _storage == 'drive'
                    ? AeroGelButton(
                        label: 'Drive',
                        icon: Icons.cloud_queue_rounded,
                        variant: AeroButtonVariant.aqua,
                        compact: true,
                        onPressed: () async {
                          final p = await showDriveFileBrowserDialog(
                            context,
                            workDir: form.workDir,
                          );
                          if (p != null && mounted) {
                            setState(() => _inputVideo = p);
                          }
                        },
                      )
                    : AeroGelButton(
                        label: 'Pick',
                        icon: Icons.video_library_rounded,
                        variant: AeroButtonVariant.aqua,
                        compact: true,
                        onPressed: () async {
                          final files = await FilePicker.pickFiles(
                            type: FileType.video,
                          );
                          final p = files.isNotEmpty ? files.first.path : null;
                          if (p != null && mounted) {
                            setState(() {
                              _storage = 'local';
                              _inputVideo = p;
                            });
                          }
                        },
                      ),
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Tool 2 Action',
                      value: _action,
                      items: mvActionOptions,
                      onChanged: (v) => setState(() => _action = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'MV Cleanup Preset (6 Presets)',
                      value: _preset,
                      items: mvPresetOptions,
                      onChanged: _applyMvPreset,
                    ),
                  ),
                ],
              ),
              if (presetInfo != null && presetInfo.description.isNotEmpty) ...<Widget>[
                const SizedBox(height: 8),
                Text(
                  presetInfo.description,
                  style: TextStyle(fontSize: 11.5, color: aero.textSecondary),
                ),
              ],
              const SizedBox(height: 12),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'VHS Bottom Crop (px)',
                      value: _vhsBottom,
                      mono: true,
                      keyboardType: TextInputType.number,
                      onChanged: (v) => setState(() {
                        _vhsBottom = v;
                        _markCustom();
                      }),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: AeroTextField(
                      label: 'Side Overscan Crop (px)',
                      value: _sideCrop,
                      mono: true,
                      keyboardType: TextInputType.number,
                      onChanged: (v) => setState(() {
                        _sideCrop = v;
                        _markCustom();
                      }),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: AeroTextField(
                      label: 'Chroma Shift X',
                      value: _chromaX,
                      mono: true,
                      onChanged: (v) => setState(() {
                        _chromaX = v;
                        _markCustom();
                      }),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: AeroTextField(
                      label: 'Chroma Shift Y',
                      value: _chromaY,
                      mono: true,
                      onChanged: (v) => setState(() {
                        _chromaY = v;
                        _markCustom();
                      }),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Deblock',
                      value: _deblock,
                      items: deblockOptions,
                      onChanged: (v) => setState(() {
                        _deblock = v;
                        _markCustom();
                      }),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Denoise',
                      value: _denoise,
                      items: denoiseStrengthOptions,
                      onChanged: (v) => setState(() {
                        _denoise = v;
                        _markCustom();
                      }),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Broadcast Levels (7.5 IRE)',
                      value: _broadcastLevels,
                      items: broadcastLevelOptions,
                      onChanged: (v) => setState(() {
                        _broadcastLevels = v;
                        _markCustom();
                      }),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'TV Bug Delogo Rect (x:y:w:h)',
                      helperTag: 'find via logo_grid',
                      value: _delogoRect,
                      mono: true,
                      hintText: 'e.g. 580:32:96:44',
                      onChanged: (v) => setState(() => _delogoRect = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Diagnostic Timestamp',
                      value: _diagTs,
                      mono: true,
                      onChanged: (v) => setState(() => _diagTs = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Logo Grid Step (px)',
                      value: _gridStep,
                      mono: true,
                      onChanged: (v) => setState(() => _gridStep = v),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: AeroTextField(
                      label: 'Min Black Slate (s)',
                      value: _minBlackSec,
                      mono: true,
                      onChanged: (v) => setState(() => _minBlackSec = v),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: AeroTextField(
                      label: 'Accelerator',
                      value: _gpu,
                      mono: true,
                      onChanged: (v) => setState(() => _gpu = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'Fix Analog Rainbow / Dot-Crawl',
                value: _fixRainbow,
                onChanged: (v) => setState(() {
                  _fixRainbow = v;
                  _markCustom();
                }),
              ),
              AeroDeckSwitch(
                label: '8-Bit Fade Deband (gradfun)',
                value: _deband,
                onChanged: (v) => setState(() {
                  _deband = v;
                  _markCustom();
                }),
              ),
              AeroDeckSwitch(
                label: 'Rec.601 -> Rec.709 Color Fix',
                value: _fix601,
                onChanged: (v) => setState(() {
                  _fix601 = v;
                  _markCustom();
                }),
              ),
              AeroDeckSwitch(
                label: 'Create 4-Way Cadence Proof Clip (for cadence_diagnostic)',
                value: _create4Way,
                onChanged: (v) => setState(() => _create4Way = v),
              ),
              AeroDeckSwitch(
                label: 'Lossless Stream-Copy Slate Trim',
                value: _losslessTrim,
                onChanged: (v) => setState(() => _losslessTrim = v),
              ),
              const SizedBox(height: 14),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Run Tool 2 (MV Cleanup & QC)',
                    icon: Icons.play_arrow_rounded,
                    variant: AeroButtonVariant.primary,
                    onPressed: () {
                      ref.read(jobsProvider.notifier).startToolJob(
                            toolName: 'mv',
                            storageMode: _storage,
                            gpuLadder: _gpu,
                            toolParams: _buildParams(),
                          );
                    },
                  ),
                  AeroGelButton(
                    label: 'Dry-Run CLI',
                    icon: Icons.code_rounded,
                    variant: AeroButtonVariant.aqua,
                    onPressed: () {
                      final cli = buildToolCliCommand(
                        toolName: 'mv',
                        storageMode: _storage,
                        gpuLadder: _gpu,
                        toolParams: _buildParams(),
                      );
                      setState(() => _dryRunCli = cli);
                      Clipboard.setData(ClipboardData(text: cli));
                      ref.read(toastProvider.notifier).show(
                            'Tool 2 Dry-Run CLI copied.',
                            level: AeroToastLevel.ok,
                          );
                    },
                  ),
                ],
              ),
              if (_dryRunCli.isNotEmpty) ...<Widget>[
                const SizedBox(height: 10),
                VfdSignalWell(
                  padding: const EdgeInsets.all(10),
                  child: SelectableText(
                    _dryRunCli,
                    style: aeroMonoStyle(
                      fontSize: 11,
                      color: const Color(0xFFCDE9FF),
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }
}

/// Module 6 — Tool 3 · Before / After Compare (Side-by-side, split-wipe, stacked MP4 + contact sheet PNG).
class ToolCompareScreen extends ConsumerStatefulWidget {
  const ToolCompareScreen({super.key});

  @override
  ConsumerState<ToolCompareScreen> createState() => _ToolCompareScreenState();
}

class _ToolCompareScreenState extends ConsumerState<ToolCompareScreen> {
  String _storage = 'drive';
  String _gpu = 'NONE';
  String _before = '1';
  String _after = 'auto_latest_output';
  String _mode = 'side_by_side';
  String _startTime = '0';
  String _sampleSeconds = '10';
  String _labelLeft = 'Original';
  String _labelRight = 'Restored';
  String _outputName = '';
  String _dryRunCli = '';

  Map<String, dynamic> _buildParams() => <String, dynamic>{
        'before_video': _before.trim().isEmpty ? '1' : _before.trim(),
        'after_video': _after.trim().isEmpty ? 'auto_latest_output' : _after.trim(),
        'mode': _mode,
        'start_time': _startTime.trim().isEmpty ? '0' : _startTime.trim(),
        'sample_seconds': int.tryParse(_sampleSeconds.trim()) ?? 10,
        'label_left': _labelLeft.trim().isEmpty ? 'Original' : _labelLeft.trim(),
        'label_right': _labelRight.trim().isEmpty ? 'Restored' : _labelRight.trim(),
        'output_name': _outputName.trim(),
      };

  @override
  Widget build(BuildContext context) {
    final form = ref.watch(restoreFormProvider);
    return ListView(
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        AeroGlassPanel(
          title: 'Tool 3 · Before / After Visual Comparison',
          subtitle: 'Generate side-by-side, animated split-wipe, or stacked MP4 plus 4-frame contact sheet PNG',
          icon: Icons.compare_rounded,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _storage,
                segments: const <({String value, String label, IconData? icon})>[
                  (value: 'drive', label: 'Google Drive', icon: Icons.add_to_drive_rounded),
                  (value: 'local', label: 'Local Videos', icon: Icons.sd_storage_rounded),
                ],
                onChanged: (v) => setState(() => _storage = v),
              ),
              const SizedBox(height: 12),
              AeroTextField(
                label: 'Before (Original Source)',
                value: _before,
                mono: true,
                onChanged: (v) => setState(() => _before = v),
                trailing: AeroGelButton(
                  label: _storage == 'drive' ? 'Drive' : 'Pick',
                  variant: AeroButtonVariant.aqua,
                  compact: true,
                  onPressed: () async {
                    if (_storage == 'drive') {
                      final p = await showDriveFileBrowserDialog(
                        context,
                        workDir: form.workDir,
                      );
                      if (p != null && mounted) setState(() => _before = p);
                    } else {
                      final files = await FilePicker.pickFiles(
                        type: FileType.video,
                      );
                      final p = files.isNotEmpty ? files.first.path : null;
                      if (p != null && mounted) setState(() => _before = p);
                    }
                  },
                ),
              ),
              const SizedBox(height: 10),
              AeroTextField(
                label: 'After (Restored Output)',
                helperTag: 'default: auto_latest_output',
                value: _after,
                mono: true,
                onChanged: (v) => setState(() => _after = v),
                trailing: AeroGelButton(
                  label: _storage == 'drive' ? 'Drive' : 'Pick',
                  variant: AeroButtonVariant.aqua,
                  compact: true,
                  onPressed: () async {
                    if (_storage == 'drive') {
                      final p = await showDriveFileBrowserDialog(
                        context,
                        workDir: form.workDir,
                      );
                      if (p != null && mounted) setState(() => _after = p);
                    } else {
                      final files = await FilePicker.pickFiles(
                        type: FileType.video,
                      );
                      final p = files.isNotEmpty ? files.first.path : null;
                      if (p != null && mounted) setState(() => _after = p);
                    }
                  },
                ),
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Comparison Layout Mode',
                      value: _mode,
                      items: compareModeOptions,
                      onChanged: (v) => setState(() => _mode = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Start Timestamp',
                      value: _startTime,
                      mono: true,
                      onChanged: (v) => setState(() => _startTime = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Sample Seconds',
                      value: _sampleSeconds,
                      mono: true,
                      keyboardType: TextInputType.number,
                      onChanged: (v) => setState(() => _sampleSeconds = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Left / Top Label',
                      value: _labelLeft,
                      onChanged: (v) => setState(() => _labelLeft = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Right / Bottom Label',
                      value: _labelRight,
                      onChanged: (v) => setState(() => _labelRight = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Custom Output Name (Optional)',
                      value: _outputName,
                      mono: true,
                      onChanged: (v) => setState(() => _outputName = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Accelerator',
                      value: _gpu,
                      mono: true,
                      onChanged: (v) => setState(() => _gpu = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 14),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Run Tool 3 (Generate Compare)',
                    icon: Icons.play_arrow_rounded,
                    variant: AeroButtonVariant.primary,
                    onPressed: () {
                      ref.read(jobsProvider.notifier).startToolJob(
                            toolName: 'compare',
                            storageMode: _storage,
                            gpuLadder: _gpu,
                            toolParams: _buildParams(),
                          );
                    },
                  ),
                  AeroGelButton(
                    label: 'Dry-Run CLI',
                    icon: Icons.code_rounded,
                    variant: AeroButtonVariant.aqua,
                    onPressed: () {
                      final cli = buildToolCliCommand(
                        toolName: 'compare',
                        storageMode: _storage,
                        gpuLadder: _gpu,
                        toolParams: _buildParams(),
                      );
                      setState(() => _dryRunCli = cli);
                      Clipboard.setData(ClipboardData(text: cli));
                      ref.read(toastProvider.notifier).show(
                            'Tool 3 Dry-Run CLI copied.',
                            level: AeroToastLevel.ok,
                          );
                    },
                  ),
                ],
              ),
              if (_dryRunCli.isNotEmpty) ...<Widget>[
                const SizedBox(height: 10),
                VfdSignalWell(
                  padding: const EdgeInsets.all(10),
                  child: SelectableText(
                    _dryRunCli,
                    style: aeroMonoStyle(
                      fontSize: 11,
                      color: const Color(0xFFCDE9FF),
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }
}

/// Module 7 — Tool 4 · Audio Studio (AC-3/DTS->AAC copy-video, EBU R128 loudnorm, FFT FLAC/WAV auto-sync & PAL 4.096% speed fix).
class ToolAudioStudioScreen extends ConsumerStatefulWidget {
  const ToolAudioStudioScreen({super.key});

  @override
  ConsumerState<ToolAudioStudioScreen> createState() =>
      _ToolAudioStudioScreenState();
}

class _ToolAudioStudioScreenState extends ConsumerState<ToolAudioStudioScreen> {
  String _storage = 'drive';
  String _gpu = 'NONE';
  String _inputVideo = '1';
  String _audioMode = 'aac_320k';
  String _externalAudio = '';
  String _delayMs = '0';
  String _outputName = '';
  String _normalizeLufs = 'off';
  bool _autoSync = true;
  bool _fixPalSpeedup = false;
  bool _pitchPreserving = false;
  String _dryRunCli = '';

  Map<String, dynamic> _buildParams() => <String, dynamic>{
        'input_video': _inputVideo.trim().isEmpty ? '1' : _inputVideo.trim(),
        'audio_mode': _audioMode,
        'external_audio': _externalAudio.trim(),
        'audio_delay_ms': double.tryParse(_delayMs.trim()) ?? 0.0,
        'output_name': _outputName.trim(),
        'auto_sync': _autoSync,
        'fix_pal_speedup': _fixPalSpeedup,
        'normalize_lufs': _normalizeLufs == 'off' ? null : _normalizeLufs,
        'pitch_preserving': _pitchPreserving,
      };

  @override
  Widget build(BuildContext context) {
    final form = ref.watch(restoreFormProvider);
    return ListView(
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        AeroGlassPanel(
          title: 'Tool 4 · Audio Studio & Studio FLAC/WAV Auto-Sync',
          subtitle: 'AC-3/DTS -> AAC copy-video, 2-pass EBU R128 loudnorm, FFT cross-correlation auto-sync & PAL 4.096% speed fix',
          icon: Icons.graphic_eq_rounded,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _storage,
                segments: const <({String value, String label, IconData? icon})>[
                  (value: 'drive', label: 'Google Drive', icon: Icons.add_to_drive_rounded),
                  (value: 'local', label: 'Local Media', icon: Icons.sd_storage_rounded),
                ],
                onChanged: (v) => setState(() => _storage = v),
              ),
              const SizedBox(height: 12),
              AeroTextField(
                label: 'Target Video File',
                value: _inputVideo,
                mono: true,
                onChanged: (v) => setState(() => _inputVideo = v),
                trailing: AeroGelButton(
                  label: _storage == 'drive' ? 'Drive' : 'Pick',
                  variant: AeroButtonVariant.aqua,
                  compact: true,
                  onPressed: () async {
                    if (_storage == 'drive') {
                      final p = await showDriveFileBrowserDialog(
                        context,
                        workDir: form.workDir,
                      );
                      if (p != null && mounted) setState(() => _inputVideo = p);
                    } else {
                      final files = await FilePicker.pickFiles(
                        type: FileType.video,
                      );
                      final p = files.isNotEmpty ? files.first.path : null;
                      if (p != null && mounted) setState(() => _inputVideo = p);
                    }
                  },
                ),
              ),
              const SizedBox(height: 10),
              AeroTextField(
                label: 'External Studio Audio (FLAC / WAV / M4A — Optional)',
                helperTag: 'replaces DVD audio with studio master',
                value: _externalAudio,
                mono: true,
                onChanged: (v) => setState(() => _externalAudio = v),
                trailing: AeroGelButton(
                  label: _storage == 'drive' ? 'Drive Audio' : 'Pick Audio',
                  variant: AeroButtonVariant.aqua,
                  compact: true,
                  onPressed: () async {
                    if (_storage == 'drive') {
                      final p = await showDriveFileBrowserDialog(
                        context,
                        workDir: form.workDir,
                        audioOnly: true,
                      );
                      if (p != null && mounted) {
                        setState(() => _externalAudio = p);
                      }
                    } else {
                      final files = await FilePicker.pickFiles(
                        type: FileType.audio,
                      );
                      final p = files.isNotEmpty ? files.first.path : null;
                      if (p != null && mounted) {
                        setState(() => _externalAudio = p);
                      }
                    }
                  },
                ),
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Audio Codec Mode',
                      value: _audioMode,
                      items: audioModeOptions,
                      onChanged: (v) => setState(() => _audioMode = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroDropdown<String>(
                      label: '2-Pass EBU R128 Loudnorm',
                      value: _normalizeLufs,
                      items: loudnormOptions,
                      itemLabel: (l) => l == 'off' ? 'Off' : '$l LUFS',
                      onChanged: (v) => setState(() => _normalizeLufs = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Manual Audio Delay (ms)',
                      value: _delayMs,
                      mono: true,
                      onChanged: (v) => setState(() => _delayMs = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Output Filename (Optional)',
                      value: _outputName,
                      mono: true,
                      onChanged: (v) => setState(() => _outputName = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Accelerator',
                      value: _gpu,
                      mono: true,
                      onChanged: (v) => setState(() => _gpu = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'FFT Cross-Correlation Auto-Sync (External Audio)',
                subtitle: 'Sub-millisecond alignment between video track and studio FLAC/WAV master',
                value: _autoSync,
                onChanged: (v) => setState(() => _autoSync = v),
              ),
              AeroDeckSwitch(
                label: 'Fix PAL 4.096% Speedup (25fps -> 23.976fps)',
                subtitle: 'Corrects European PAL music video pitch & tempo speedup',
                value: _fixPalSpeedup,
                onChanged: (v) => setState(() => _fixPalSpeedup = v),
              ),
              AeroDeckSwitch(
                label: 'Pitch-Preserving Tempo Shift (atempo)',
                subtitle: 'Keep original musical pitch when compensating PAL speedup',
                value: _pitchPreserving,
                onChanged: (v) => setState(() => _pitchPreserving = v),
              ),
              const SizedBox(height: 14),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Run Tool 4 (Audio Studio)',
                    icon: Icons.play_arrow_rounded,
                    variant: AeroButtonVariant.primary,
                    onPressed: () {
                      ref.read(jobsProvider.notifier).startToolJob(
                            toolName: 'audio',
                            storageMode: _storage,
                            gpuLadder: _gpu,
                            toolParams: _buildParams(),
                          );
                    },
                  ),
                  AeroGelButton(
                    label: 'Dry-Run CLI',
                    icon: Icons.code_rounded,
                    variant: AeroButtonVariant.aqua,
                    onPressed: () {
                      final cli = buildToolCliCommand(
                        toolName: 'audio',
                        storageMode: _storage,
                        gpuLadder: _gpu,
                        toolParams: _buildParams(),
                      );
                      setState(() => _dryRunCli = cli);
                      Clipboard.setData(ClipboardData(text: cli));
                      ref.read(toastProvider.notifier).show(
                            'Tool 4 Dry-Run CLI copied.',
                            level: AeroToastLevel.ok,
                          );
                    },
                  ),
                ],
              ),
              if (_dryRunCli.isNotEmpty) ...<Widget>[
                const SizedBox(height: 10),
                VfdSignalWell(
                  padding: const EdgeInsets.all(10),
                  child: SelectableText(
                    _dryRunCli,
                    style: aeroMonoStyle(
                      fontSize: 11,
                      color: const Color(0xFFCDE9FF),
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }
}
