import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../core/domain/cli_builder.dart';
import '../../core/domain/dvd_folder_resolver.dart';
import '../../state/native_bridge.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_icons.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/drive_file_browser_dialog.dart';
import '../../widgets/vfd_signal_well.dart';

/// Module 3 — Tool 0 · DVD Ripper (Full VIDEO_TS folder import + .iso -> lossless .mkv).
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
  bool _stagingAndroidFolder = false;
  LocalDvdFolderInfo? _detectedFolder;

  @override
  void initState() {
    super.initState();
    Future<void>.microtask(_consumeDroppedDvd);
  }

  void _consumeDroppedDvd() {
    final dropped = ref.read(droppedDvdSourceProvider);
    if (dropped != null && dropped.isNotEmpty) {
      ref.read(droppedDvdSourceProvider.notifier).setPath(null);
      _applyLocalPath(dropped);
    }
  }

  void _applyLocalPath(String path) {
    final info = inspectLocalDvdPath(path);
    setState(() {
      _storage = 'local';
      _sourcePath = info?.resolvedDir.path ?? path;
      _detectedFolder = info;
    });
  }

  Map<String, dynamic> _buildParams() {
    final idxTrim = _audioTrackIndex.trim();
    return <String, dynamic>{
      'source_path': _sourcePath.trim().isEmpty
          ? 'auto_find_dvd'
          : _sourcePath.trim(),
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

  /// Native cross-platform VIDEO_TS folder picker:
  /// - Windows / macOS / Linux: `FilePicker.pickDirectory()` -> `uri.toFilePath()`
  /// - Android 11+ Scoped Storage: `FilePicker.pickDirectory()` -> SAF `content://`
  ///   tree URI staged seamlessly via `NativeBridge.stageAndroidDirectoryUri()`.
  Future<void> _pickVideoTsFolder() async {
    try {
      final uri = await FilePicker.pickDirectory(
        dialogTitle: 'Select VIDEO_TS or DVD Root Folder',
      );
      if (uri == null) return;

      String? localPath;
      if (!kIsWeb && Platform.isAndroid && uri.scheme == 'content') {
        setState(() => _stagingAndroidFolder = true);
        try {
          localPath = await NativeBridge.instance.stageAndroidDirectoryUri(
            uri.toString(),
          );
        } finally {
          if (mounted) setState(() => _stagingAndroidFolder = false);
        }
      } else if (uri.scheme == 'file') {
        localPath = uri.toFilePath();
      } else {
        localPath = uri.toString();
      }

      if (localPath == null || localPath.isEmpty || !mounted) return;
      final info = inspectLocalDvdDirectory(Directory(localPath));
      setState(() {
        _storage = 'local';
        _sourcePath = info?.resolvedDir.path ?? localPath!;
        _detectedFolder = info;
      });
      if (info != null && info.isValidVideoTs) {
        ref.read(toastProvider.notifier).show(
              'Imported ${info.summaryLine}',
              level: AeroToastLevel.ok,
            );
      } else {
        ref.read(toastProvider.notifier).show(
              'Folder selected, but no .IFO/.VOB files were detected inside. Verify you picked VIDEO_TS or its parent DVD folder.',
              level: AeroToastLevel.warn,
            );
      }
    } catch (e) {
      if (mounted) setState(() => _stagingAndroidFolder = false);
      ref.read(toastProvider.notifier).show(
            'Could not import VIDEO_TS folder: $e',
            level: AeroToastLevel.err,
          );
    }
  }

  Future<void> _pickIsoOrVobFile() async {
    final files = await FilePicker.pickFiles();
    if (files.isEmpty) return;
    final path = files.first.path;
    if (path != null && path.isNotEmpty && mounted) {
      _applyLocalPath(path);
    }
  }

  @override
  Widget build(BuildContext context) {
    final form = ref.watch(restoreFormProvider);
    final aero = AeroThemeData.of(context);
    ref.listen<String?>(droppedDvdSourceProvider, (_, next) {
      if (next != null && next.isNotEmpty) {
        _consumeDroppedDvd();
      }
    });

    final folderInfo =
        _storage == 'local' ? (_detectedFolder ?? inspectLocalDvdPath(_sourcePath)) : null;

    return ListView(
      padding: const EdgeInsets.only(bottom: 20),
      children: <Widget>[
        AeroGlassPanel(
          title: 'Tool 0 · DVD Ripper & Chapter Splitter',
          subtitle: 'Lossless VIDEO_TS folder / .iso -> .mkv remux & chapter split',
          glyph: AeroGlyph.dvdDisc,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _storage,
                segments: const <({String value, String label, AeroGlyph? glyph})>[
                  (
                    value: 'drive',
                    label: 'Google Drive',
                    glyph: AeroGlyph.cloud,
                  ),
                  (
                    value: 'local',
                    label: 'Local Folder / ISO',
                    glyph: AeroGlyph.folderVideoTs,
                  ),
                ],
                onChanged: (v) => setState(() => _storage = v),
              ),
              const SizedBox(height: 10),
              AeroTextField(
                label: 'DVD Source (VIDEO_TS folder, .iso, or auto_find_dvd)',
                value: _sourcePath,
                mono: true,
                onChanged: (v) {
                  setState(() {
                    _sourcePath = v;
                    _detectedFolder =
                        _storage == 'local' ? inspectLocalDvdPath(v) : null;
                  });
                },
              ),
              const SizedBox(height: 8),
              // Dedicated clear action strip: VIDEO_TS Folder Import + ISO/File + Drive Browser!
              Wrap(
                spacing: 7,
                runSpacing: 7,
                children: <Widget>[
                  if (_storage == 'drive') ...<Widget>[
                    AeroGelButton(
                      label: 'Browse Drive VIDEO_TS / ISO',
                      glyph: AeroGlyph.folderVideoTs,
                      variant: AeroButtonVariant.aqua,
                      compact: true,
                      onPressed: () async {
                        final picked = await showDriveFileBrowserDialog(
                          context,
                          workDir: form.workDir,
                          dvdMode: true,
                        );
                        if (picked != null && mounted) {
                          setState(() => _sourcePath = picked);
                        }
                      },
                    ),
                    AeroGelButton(
                      label: 'Use auto_find_dvd',
                      compact: true,
                      onPressed: () => setState(() => _sourcePath = 'auto_find_dvd'),
                    ),
                  ] else ...<Widget>[
                    AeroGelButton(
                      label: _stagingAndroidFolder
                          ? 'Staging VIDEO_TS...'
                          : 'Import VIDEO_TS Folder',
                      glyph: AeroGlyph.folderVideoTs,
                      variant: AeroButtonVariant.aqua,
                      compact: true,
                      busy: _stagingAndroidFolder,
                      onPressed: _pickVideoTsFolder,
                    ),
                    AeroGelButton(
                      label: 'Pick .ISO / .VOB File',
                      glyph: AeroGlyph.dvdDisc,
                      compact: true,
                      onPressed: _pickIsoOrVobFile,
                    ),
                  ],
                ],
              ),
              if (_stagingAndroidFolder) ...<Widget>[
                const SizedBox(height: 9),
                VfdSignalWell(
                  padding: const EdgeInsets.all(8),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      Text(
                        'STAGING VIDEO_TS FOLDER FROM ANDROID STORAGE...',
                        style: aeroMonoStyle(
                          fontSize: 10.2,
                          fontWeight: FontWeight.w600,
                          color: aero.vfdCyan,
                        ),
                      ),
                      const SizedBox(height: 5),
                      const AeroProgressBar(value: 1.0, indeterminate: true),
                    ],
                  ),
                ),
              ],
              if (folderInfo != null) ...<Widget>[
                const SizedBox(height: 9),
                VfdSignalWell(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                  accentColor: folderInfo.isValidVideoTs
                      ? aero.vfdEmerald
                      : aero.vfdAmber,
                  child: Row(
                    children: <Widget>[
                      AeroStatusLed(
                        color: folderInfo.isValidVideoTs
                            ? AeroLedColor.green
                            : AeroLedColor.amber,
                        size: 8.5,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          folderInfo.summaryLine,
                          style: aeroMonoStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: folderInfo.isValidVideoTs
                                ? aero.vfdEmerald
                                : aero.vfdAmber,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
              const SizedBox(height: 10),
              _TwoCol(
                left: AeroDropdown<String>(
                  label: 'DVD Action',
                  value: _action,
                  items: dvdActionOptions,
                  onChanged: (v) => setState(() => _action = v),
                ),
                right: AeroDropdown<String>(
                  label: 'Extraction Backend',
                  value: _backend,
                  items: dvdBackendOptions,
                  onChanged: (v) => setState(() => _backend = v),
                ),
              ),
              const SizedBox(height: 10),
              _TwoCol(
                left: AeroTextField(
                  label: 'Titles',
                  helperTag: 'all · longest · 1,3',
                  value: _titles,
                  mono: true,
                  onChanged: (v) => setState(() => _titles = v),
                ),
                right: AeroDropdown<String>(
                  label: 'Output Container',
                  value: _container,
                  items: dvdContainerOptions,
                  onChanged: (v) => setState(() => _container = v),
                ),
              ),
              const SizedBox(height: 10),
              _ThreeCol(
                a: AeroTextField(
                  label: 'Min Title Sec',
                  value: _minDuration,
                  mono: true,
                  keyboardType: TextInputType.number,
                  onChanged: (v) => setState(() => _minDuration = v),
                ),
                b: AeroTextField(
                  label: 'Min Chapter Sec',
                  value: _minChapter,
                  mono: true,
                  keyboardType: TextInputType.number,
                  onChanged: (v) => setState(() => _minChapter = v),
                ),
                c: AeroTextField(
                  label: 'Audio Track Idx',
                  helperTag: 'blank = all',
                  value: _audioTrackIndex,
                  mono: true,
                  keyboardType: TextInputType.number,
                  onChanged: (v) => setState(() => _audioTrackIndex = v),
                ),
              ),
              const SizedBox(height: 10),
              _TwoCol(
                left: AeroTextField(
                  label: 'Output Subfolder (Optional)',
                  value: _outputSubdir,
                  mono: true,
                  onChanged: (v) => setState(() => _outputSubdir = v),
                ),
                right: AeroTextField(
                  label: 'Colab Accelerator',
                  helperTag: 'NONE = CPU High-RAM',
                  value: _gpu,
                  mono: true,
                  onChanged: (v) => setState(() => _gpu = v),
                ),
              ),
              const SizedBox(height: 13),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Run Tool 0 (DVD Ripper)',
                    glyph: AeroGlyph.play,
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
                    glyph: AeroGlyph.copy,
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
                  child: AeroSelectableText(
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

/// Module 4 — Tool 1 · 720×480 & Source Fix.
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
      padding: const EdgeInsets.only(bottom: 20),
      children: <Widget>[
        AeroGlassPanel(
          title: 'Tool 1 · 720×480 & Source Pre-Processor',
          subtitle: 'Telecine probe, IVTC (29.97i->23.976p), bwdif, overscan crop & 601->709',
          glyph: AeroGlyph.sourceTune,
          enableHoverSheen: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _storage,
                segments: const <({String value, String label, AeroGlyph? glyph})>[
                  (value: 'drive', label: 'Google Drive', glyph: AeroGlyph.cloud),
                  (value: 'local', label: 'Local Video', glyph: AeroGlyph.storage),
                ],
                onChanged: (v) => setState(() => _storage = v),
              ),
              const SizedBox(height: 10),
              AeroTextField(
                label: 'Input Video',
                value: _inputVideo,
                mono: true,
                onChanged: (v) => setState(() => _inputVideo = v),
                trailing: _storage == 'drive'
                    ? AeroGelButton(
                        label: 'Drive',
                        glyph: AeroGlyph.cloud,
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
                        label: 'Browse',
                        glyph: AeroGlyph.videoFile,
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
              _TwoCol(
                left: AeroTextField(
                  label: 'Manual Crop Override (w:h:x:y)',
                  helperTag: 'blank = auto',
                  value: _manualCrop,
                  mono: true,
                  hintText: 'e.g. 704:464:8:8',
                  onChanged: (v) => setState(() => _manualCrop = v),
                ),
                right: AeroTextField(
                  label: 'Colab Accelerator',
                  helperTag: 'NONE = CPU High-RAM',
                  value: _gpu,
                  mono: true,
                  onChanged: (v) => setState(() => _gpu = v),
                ),
              ),
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'Fix SD Rec.601 -> HD Rec.709 Color Matrix',
                subtitle: 'Prevents green/red skin-tone shift when upscaling SD DVD/VHS',
                value: _fixColor601To709,
                onChanged: (v) => setState(() => _fixColor601To709 = v),
              ),
              AeroDeckSwitch(
                label: 'Light MPEG-2 Pre-Deblock',
                subtitle: 'Gentle 8×8 block smoothing before diffusion upscaling',
                value: _lightDeblock,
                onChanged: (v) => setState(() => _lightDeblock = v),
              ),
              const SizedBox(height: 13),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Run Tool 1 (Source Fix)',
                    glyph: AeroGlyph.play,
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
                    glyph: AeroGlyph.copy,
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
                  child: AeroSelectableText(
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

class _TwoCol extends StatelessWidget {
  const _TwoCol({required this.left, required this.right});
  final Widget left;
  final Widget right;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, box) {
        if (box.maxWidth < 460) {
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

class _ThreeCol extends StatelessWidget {
  const _ThreeCol({required this.a, required this.b, required this.c});
  final Widget a;
  final Widget b;
  final Widget c;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, box) {
        if (box.maxWidth < 520) {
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
