import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../core/domain/cli_builder.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/drive_file_browser_dialog.dart';
import '../../widgets/vfd_signal_well.dart';

/// Module 3 — Tool 0 · DVD Ripper (VIDEO_TS / .iso -> lossless .mkv + chapter split).
class ToolDvdScreen extends ConsumerStatefulWidget {
  const ToolDvdScreen({super.key});

  @override
  ConsumerState<ToolDvdScreen> createState() => _ToolDvdScreenState();
}

class _ToolDvdScreenState extends ConsumerState<ToolDvdScreen> {
  String _storage = 'drive';
  String _gpu = 'NONE';
  String _sourcePath = 'auto_find_dvd';
  String _action = 'inspect_only';
  String _titles = 'all';
  String _minDuration = '60';
  String _minChapter = '30';
  String _backend = 'auto';
  String _container = 'mkv';
  String _audioTrackIndex = '';
  String _outputSubdir = '';
  String _dryRunCli = '';

  Map<String, dynamic> _buildParams() {
    final idxTrim = _audioTrackIndex.trim();
    return <String, dynamic>{
      'source_path': _sourcePath.trim().isEmpty ? 'auto_find_dvd' : _sourcePath.trim(),
      'action': _action,
      'titles': _titles.trim().isEmpty ? 'all' : _titles.trim(),
      'min_duration_sec': int.tryParse(_minDuration.trim()) ?? 60,
      'min_chapter_sec': int.tryParse(_minChapter.trim()) ?? 30,
      'backend': _backend,
      'container': _container,
      'audio_track_index': idxTrim.isEmpty ? null : int.tryParse(idxTrim),
      'output_subdir': _outputSubdir.trim(),
    };
  }

  Future<void> _pickLocalSource() async {
    final files = await FilePicker.pickFiles();
    if (files.isEmpty) return;
    final path = files.first.path;
    if (path != null && path.isNotEmpty) {
      setState(() {
        _storage = 'local';
        _sourcePath = path;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final form = ref.watch(restoreFormProvider);
    return ListView(
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        AeroGlassPanel(
          title: 'Tool 0 · DVD Ripper & Chapter Splitter',
          subtitle: 'Lossless VIDEO_TS / .iso -> .mkv remux, chapter split & timestamp repair (runs on cheap CPU High-RAM)',
          icon: Icons.album_rounded,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _storage,
                segments: const <({String value, String label, IconData? icon})>[
                  (value: 'drive', label: 'Google Drive', icon: Icons.add_to_drive_rounded),
                  (value: 'local', label: 'Local File / ISO', icon: Icons.sd_storage_rounded),
                ],
                onChanged: (v) => setState(() => _storage = v),
              ),
              const SizedBox(height: 12),
              AeroTextField(
                label: 'DVD Source (VIDEO_TS folder, .iso, or auto_find_dvd)',
                value: _sourcePath,
                mono: true,
                onChanged: (v) => setState(() => _sourcePath = v),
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
                            setState(() => _sourcePath = p);
                          }
                        },
                      )
                    : AeroGelButton(
                        label: 'Pick ISO',
                        icon: Icons.folder_open_rounded,
                        variant: AeroButtonVariant.aqua,
                        compact: true,
                        onPressed: _pickLocalSource,
                      ),
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'DVD Action',
                      value: _action,
                      items: dvdActionOptions,
                      onChanged: (v) => setState(() => _action = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Extraction Backend',
                      value: _backend,
                      items: dvdBackendOptions,
                      onChanged: (v) => setState(() => _backend = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Titles',
                      helperTag: 'all · longest · 1,3',
                      value: _titles,
                      mono: true,
                      onChanged: (v) => setState(() => _titles = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Output Container',
                      value: _container,
                      items: dvdContainerOptions,
                      onChanged: (v) => setState(() => _container = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Min Title Sec',
                      value: _minDuration,
                      mono: true,
                      keyboardType: TextInputType.number,
                      onChanged: (v) => setState(() => _minDuration = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Min Chapter Sec',
                      value: _minChapter,
                      mono: true,
                      keyboardType: TextInputType.number,
                      onChanged: (v) => setState(() => _minChapter = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Audio Track Idx',
                      helperTag: 'blank = all',
                      value: _audioTrackIndex,
                      mono: true,
                      keyboardType: TextInputType.number,
                      onChanged: (v) => setState(() => _audioTrackIndex = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Output Subfolder (Optional)',
                      value: _outputSubdir,
                      mono: true,
                      onChanged: (v) => setState(() => _outputSubdir = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Colab Accelerator',
                      helperTag: 'NONE = CPU High-RAM',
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
                    label: 'Run Tool 0 (DVD Ripper)',
                    icon: Icons.play_arrow_rounded,
                    variant: AeroButtonVariant.primary,
                    onPressed: () {
                      ref.read(jobsProvider.notifier).startToolJob(
                            toolName: 'dvd',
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
                        toolName: 'dvd',
                        storageMode: _storage,
                        gpuLadder: _gpu,
                        toolParams: _buildParams(),
                      );
                      setState(() => _dryRunCli = cli);
                      Clipboard.setData(ClipboardData(text: cli));
                      ref.read(toastProvider.notifier).show(
                            'Tool 0 Dry-Run CLI copied.',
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

/// Module 4 — Tool 1 · 720×480 & Source Fix (Telecine/Interlace Probe, IVTC, bwdif, overscan crop, Rec.601->709, square-pixel bake).
class ToolSourceScreen extends ConsumerStatefulWidget {
  const ToolSourceScreen({super.key});

  @override
  ConsumerState<ToolSourceScreen> createState() => _ToolSourceScreenState();
}

class _ToolSourceScreenState extends ConsumerState<ToolSourceScreen> {
  String _storage = 'drive';
  String _gpu = 'NONE';
  String _inputVideo = '1';
  String _action = 'auto_fix_all';
  String _manualCrop = '';
  bool _fixColor601To709 = true;
  bool _lightDeblock = false;
  String _dryRunCli = '';

  Map<String, dynamic> _buildParams() => <String, dynamic>{
        'input_video': _inputVideo.trim().isEmpty ? '1' : _inputVideo.trim(),
        'action': _action,
        'manual_crop': _manualCrop.trim(),
        'fix_color_601_to_709': _fixColor601To709,
        'light_deblock': _lightDeblock,
      };

  @override
  Widget build(BuildContext context) {
    final form = ref.watch(restoreFormProvider);
    return ListView(
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        AeroGlassPanel(
          title: 'Tool 1 · 720×480 & Source Inspector / Pre-Processor',
          subtitle: 'Telecine/interlace probe, adaptive IVTC (29.97i->23.976p), bwdif deinterlace, overscan crop, Rec.601->709 & square-pixel bake',
          icon: Icons.tune_rounded,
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
              AeroDropdown<String>(
                label: 'Source Fix Action',
                value: _action,
                items: sourceActionOptions,
                itemLabel: (a) => switch (a) {
                  'inspect_only' => 'inspect_only (FFmpeg idet + cropdetect probe)',
                  'auto_fix_all' => 'auto_fix_all (Auto IVTC/Deinterlace + Crop + Square Pixel)',
                  'ivtc_tff' => 'ivtc_tff (29.97i Top-Field First -> 23.976p Film)',
                  'ivtc_bff' => 'ivtc_bff (29.97i Bottom-Field First -> 23.976p Film)',
                  'deinterlace_tff_2x' => 'deinterlace_tff_2x (bwdif TFF 59.94p Double-Rate)',
                  'deinterlace_bff_2x' => 'deinterlace_bff_2x (bwdif BFF 59.94p Double-Rate)',
                  'deinterlace_tff_1x' => 'deinterlace_tff_1x (bwdif TFF 29.97p Frame-Rate)',
                  'deinterlace_bff_1x' => 'deinterlace_bff_1x (bwdif BFF 29.97p Frame-Rate)',
                  'crop_square_only' => 'crop_square_only (Overscan Crop + Square-Pixel Bake)',
                  _ => a,
                },
                onChanged: (v) => setState(() => _action = v),
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'Manual Crop Override (w:h:x:y)',
                      helperTag: 'blank = auto cropdetect',
                      value: _manualCrop,
                      mono: true,
                      hintText: 'e.g. 704:464:8:8',
                      onChanged: (v) => setState(() => _manualCrop = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Colab Accelerator',
                      helperTag: 'NONE = CPU High-RAM',
                      value: _gpu,
                      mono: true,
                      onChanged: (v) => setState(() => _gpu = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'Fix SD Rec.601 -> HD Rec.709 Color Matrix',
                subtitle: 'Prevents green/red skin-tone shift when upscaling SD DVD/VHS to 1080p/4K',
                value: _fixColor601To709,
                onChanged: (v) => setState(() => _fixColor601To709 = v),
              ),
              AeroDeckSwitch(
                label: 'Light MPEG-2 Pre-Deblock',
                subtitle: 'Gentle 8x8 block smoothing before diffusion upscaling',
                value: _lightDeblock,
                onChanged: (v) => setState(() => _lightDeblock = v),
              ),
              const SizedBox(height: 14),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Run Tool 1 (Source Fix)',
                    icon: Icons.play_arrow_rounded,
                    variant: AeroButtonVariant.primary,
                    onPressed: () {
                      ref.read(jobsProvider.notifier).startToolJob(
                            toolName: 'source',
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
                        toolName: 'source',
                        storageMode: _storage,
                        gpuLadder: _gpu,
                        toolParams: _buildParams(),
                      );
                      setState(() => _dryRunCli = cli);
                      Clipboard.setData(ClipboardData(text: cli));
                      ref.read(toastProvider.notifier).show(
                            'Tool 1 Dry-Run CLI copied.',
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
