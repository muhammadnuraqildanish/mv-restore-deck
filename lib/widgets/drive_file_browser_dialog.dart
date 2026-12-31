import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/widgets.dart';

import '../core/domain/dvd_folder_resolver.dart';
import '../state/native_bridge.dart';
import '../state/studio_state.dart';
import '../theme/aero_theme.dart';
import 'aero_controls.dart';
import 'aero_glass_panel.dart';
import 'aero_icons.dart';
import 'aero_overlays.dart';
import 'vfd_signal_well.dart';

/// Pure-widgets Windows 7 Aero Glass Google Drive browser + resumable uploader
/// supporting videos, audio, AND `VIDEO_TS` folders / `.iso` DVD sources.
Future<String?> showDriveFileBrowserDialog(
  BuildContext context, {
  required String workDir,
  bool audioOnly = false,
  bool dvdMode = false,
  bool allowMulti = false,
}) {
  return showAeroDialog<String>(
    context,
    builder: (ctx) => _DriveFileBrowserDialog(
      workDir: workDir,
      audioOnly: audioOnly,
      dvdMode: dvdMode,
      allowMulti: allowMulti,
    ),
  );
}

class _DriveFileBrowserDialog extends ConsumerStatefulWidget {
  const _DriveFileBrowserDialog({
    required this.workDir,
    required this.audioOnly,
    required this.dvdMode,
    required this.allowMulti,
  });

  final String workDir;
  final bool audioOnly;
  final bool dvdMode;
  final bool allowMulti;

  @override
  ConsumerState<_DriveFileBrowserDialog> createState() =>
      _DriveFileBrowserDialogState();
}

class _DriveFileBrowserDialogState
    extends ConsumerState<_DriveFileBrowserDialog> {
  final Set<String> _selected = <String>{};
  bool _stagingFolder = false;

  @override
  void initState() {
    super.initState();
    Future<void>.microtask(
      () => ref.read(driveBrowserProvider.notifier).refresh(
            widget.workDir,
            audioOnly: widget.audioOnly,
            dvdMode: widget.dvdMode,
          ),
    );
  }

  Future<void> _uploadLocalToDrive() async {
    final files = await FilePicker.pickFiles();
    if (files.isEmpty) return;
    final path = files.first.path;
    if (path == null || path.isEmpty) return;
    await ref.read(driveBrowserProvider.notifier).uploadLocalFile(
          File(path),
          widget.workDir,
          dvdMode: widget.dvdMode,
        );
  }

  Future<void> _uploadVideoTsFolderToDrive() async {
    final uri = await FilePicker.pickDirectory(
      dialogTitle: 'Select VIDEO_TS or DVD Folder to Upload to Google Drive',
    );
    if (uri == null) return;
    String? dirPath;
    if (!kIsWeb && Platform.isAndroid && uri.scheme == 'content') {
      setState(() => _stagingFolder = true);
      try {
        dirPath = await NativeBridge.instance.stageAndroidDirectoryUri(
          uri.toString(),
        );
      } finally {
        if (mounted) setState(() => _stagingFolder = false);
      }
    } else if (uri.scheme == 'file') {
      dirPath = uri.toFilePath();
    } else {
      dirPath = uri.toString();
    }
    if (dirPath == null || dirPath.isEmpty) return;
    final info = inspectLocalDvdDirectory(Directory(dirPath));
    if (info == null || info.files.isEmpty) return;
    await ref.read(driveBrowserProvider.notifier).uploadLocalDirectory(
          info.resolvedDir,
          widget.workDir,
        );
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final state = ref.watch(driveBrowserProvider);
    final screenH = MediaQuery.sizeOf(context).height;

    final title = widget.dvdMode
        ? 'Google Drive DVD / VIDEO_TS Browser'
        : widget.audioOnly
            ? 'Google Drive Audio Browser'
            : 'Google Drive Video Browser';

    return ConstrainedBox(
      constraints: BoxConstraints(
        maxWidth: 640,
        maxHeight: (screenH * 0.84).clamp(360.0, 580.0),
      ),
      child: AeroGlassPanel(
        title: title,
        subtitle: widget.workDir,
        glyph: widget.dvdMode ? AeroGlyph.folderVideoTs : AeroGlyph.cloud,
        depth: AeroGlassDepth.floating,
        expandChild: true,
        trailing: AeroGelButton(
          label: 'Close',
          glyph: AeroGlyph.close,
          variant: AeroButtonVariant.glass,
          compact: true,
          onPressed: () => Navigator.of(context).pop(),
        ),
        commandBar: Wrap(
          spacing: 6,
          runSpacing: 6,
          children: <Widget>[
            AeroGelButton(
              label: 'Refresh',
              glyph: AeroGlyph.refresh,
              compact: true,
              busy: state.loading,
              onPressed: () => ref.read(driveBrowserProvider.notifier).refresh(
                    widget.workDir,
                    audioOnly: widget.audioOnly,
                    dvdMode: widget.dvdMode,
                  ),
            ),
            if (widget.dvdMode)
              AeroGelButton(
                label: 'Upload VIDEO_TS Folder',
                glyph: AeroGlyph.folderVideoTs,
                variant: AeroButtonVariant.aqua,
                compact: true,
                busy: state.uploading || _stagingFolder,
                onPressed: _uploadVideoTsFolderToDrive,
              ),
            AeroGelButton(
              label: widget.dvdMode ? 'Upload .ISO / File' : 'Upload File',
              glyph: AeroGlyph.cloudUpload,
              variant: widget.dvdMode
                  ? AeroButtonVariant.standard
                  : AeroButtonVariant.aqua,
              compact: true,
              busy: state.uploading,
              onPressed: _uploadLocalToDrive,
            ),
            if (widget.allowMulti)
              AeroGelButton(
                label: 'Use batch_all',
                compact: true,
                onPressed: () => Navigator.of(context).pop('batch_all'),
              ),
          ],
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            if (state.uploading || _stagingFolder) ...<Widget>[
              VfdSignalWell(
                padding: const EdgeInsets.all(8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: <Widget>[
                        Expanded(
                          child: Text(
                            _stagingFolder
                                ? 'STAGING VIDEO_TS FOLDER...'
                                : 'UPLOADING ${state.uploadFilename}',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: aeroMonoStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.w600,
                              color: const Color(0xFFA8D4F5),
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Text(
                          _stagingFolder
                              ? 'READING'
                              : '${(state.uploadProgress * 100).round()}%',
                          style: aeroMonoStyle(
                            fontSize: 10.4,
                            fontWeight: FontWeight.w700,
                            color: aero.vfdEmerald,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 6),
                    AeroProgressBar(
                      value: _stagingFolder ? 1.0 : state.uploadProgress,
                      indeterminate: _stagingFolder,
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
            ],
            if (state.error.isNotEmpty) ...<Widget>[
              Text(
                state.error,
                style: aeroUiStyle(fontSize: 12, color: aero.vfdCrimson),
              ),
              const SizedBox(height: 8),
            ],
            Expanded(
              child: VfdSignalWell(
                padding: const EdgeInsets.all(6),
                child: state.loading
                    ? const Center(child: AeroSpinner(size: 24))
                    : state.files.isEmpty
                        ? Center(
                            child: Text(
                              widget.dvdMode
                                  ? 'No VIDEO_TS folders or .iso/.vob files found in ${widget.workDir}.\nUpload a VIDEO_TS folder or .iso above.'
                                  : 'No media files found in ${widget.workDir}.\nUpload a file or verify Drive API scope.',
                              textAlign: TextAlign.center,
                              style: aeroMonoStyle(
                                fontSize: 11.5,
                                color: const Color(0xFF8AA8C6),
                              ),
                            ),
                          )
                        : ListView.separated(
                            padding: EdgeInsets.zero,
                            itemCount: state.files.length,
                            separatorBuilder: (_, _) => Container(
                              height: 1,
                              color: aero.vfdBevelInner.withValues(alpha: 0.45),
                            ),
                            itemBuilder: (context, idx) {
                              final f = state.files[idx];
                              final isSel = _selected.contains(f.name);
                              final isFolder = f.isFolder;
                              return MouseRegion(
                                cursor: SystemMouseCursors.click,
                                child: GestureDetector(
                                  behavior: HitTestBehavior.opaque,
                                  onTap: () {
                                    if (!widget.allowMulti) {
                                      Navigator.of(context).pop(f.name);
                                    } else {
                                      setState(() {
                                        if (!isSel) {
                                          _selected.add(f.name);
                                        } else {
                                          _selected.remove(f.name);
                                        }
                                      });
                                    }
                                  },
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 8,
                                      vertical: 7,
                                    ),
                                    color: isSel
                                        ? aero.accentAzure.withValues(alpha: 0.25)
                                        : const Color(0x00000000),
                                    child: Row(
                                      children: <Widget>[
                                        if (isFolder)
                                          const Padding(
                                            padding: EdgeInsets.only(right: 8),
                                            child: AeroIcon(
                                              AeroGlyph.folderVideoTs,
                                              size: 18,
                                            ),
                                          )
                                        else
                                          Padding(
                                            padding: const EdgeInsets.only(right: 8),
                                            child: Text(
                                              '[${f.index}]',
                                              style: aeroMonoStyle(
                                                fontSize: 11.5,
                                                fontWeight: FontWeight.w700,
                                                color: aero.vfdCyan,
                                              ),
                                            ),
                                          ),
                                        Expanded(
                                          child: Column(
                                            crossAxisAlignment:
                                                CrossAxisAlignment.start,
                                            mainAxisSize: MainAxisSize.min,
                                            children: <Widget>[
                                              Text(
                                                f.name,
                                                maxLines: 1,
                                                overflow: TextOverflow.ellipsis,
                                                style: aeroMonoStyle(
                                                  fontSize: 12,
                                                  fontWeight: isFolder
                                                      ? FontWeight.w700
                                                      : FontWeight.w500,
                                                  color: isFolder
                                                      ? aero.vfdEmerald
                                                      : const Color(0xFFEAF6FF),
                                                ),
                                              ),
                                              Text(
                                                isFolder
                                                    ? 'FOLDER · Select directly as VIDEO_TS / DVD root'
                                                    : '${f.sizeHuman}${f.isPrepped ? " · PREPPED" : ""}',
                                                style: aeroMonoStyle(
                                                  fontSize: 10.2,
                                                  color: const Color(0xFF88A9C8),
                                                ),
                                              ),
                                            ],
                                          ),
                                        ),
                                        const SizedBox(width: 8),
                                        if (widget.allowMulti)
                                          AeroBadge(
                                            text: isSel ? 'SELECTED' : 'ADD',
                                            color: isSel
                                                ? aero.vfdEmerald
                                                : aero.vfdCyan,
                                            mono: true,
                                          )
                                        else
                                          AeroGelButton(
                                            label: isFolder ? 'Select Folder' : 'Pick',
                                            compact: true,
                                            variant: AeroButtonVariant.primary,
                                            onPressed: () =>
                                                Navigator.of(context).pop(f.name),
                                          ),
                                      ],
                                    ),
                                  ),
                                ),
                              );
                            },
                          ),
              ),
            ),
            if (widget.allowMulti) ...<Widget>[
              const SizedBox(height: 8),
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Cancel',
                    compact: true,
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                  const SizedBox(width: 8),
                  AeroGelButton(
                    label: _selected.isEmpty
                        ? 'Select File(s)'
                        : 'Use ${_selected.length} Selected',
                    glyph: AeroGlyph.check,
                    variant: AeroButtonVariant.primary,
                    compact: true,
                    onPressed: _selected.isEmpty
                        ? null
                        : () =>
                            Navigator.of(context).pop(_selected.join(', ')),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}
