import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../state/studio_state.dart';
import '../theme/aero_theme.dart';
import 'aero_controls.dart';
import 'aero_glass_panel.dart';
import 'vfd_signal_well.dart';

/// Frosted-glass Google Drive media browser + direct resumable uploader.
Future<String?> showDriveFileBrowserDialog(
  BuildContext context, {
  required String workDir,
  bool audioOnly = false,
  bool allowMulti = false,
}) {
  return showDialog<String>(
    context: context,
    barrierColor: Colors.black.withValues(alpha: 0.58),
    builder: (ctx) => _DriveFileBrowserDialog(
      workDir: workDir,
      audioOnly: audioOnly,
      allowMulti: allowMulti,
    ),
  );
}

class _DriveFileBrowserDialog extends ConsumerStatefulWidget {
  const _DriveFileBrowserDialog({
    required this.workDir,
    required this.audioOnly,
    required this.allowMulti,
  });

  final String workDir;
  final bool audioOnly;
  final bool allowMulti;

  @override
  ConsumerState<_DriveFileBrowserDialog> createState() =>
      _DriveFileBrowserDialogState();
}

class _DriveFileBrowserDialogState
    extends ConsumerState<_DriveFileBrowserDialog> {
  final Set<String> _selected = <String>{};

  @override
  void initState() {
    super.initState();
    Future<void>.microtask(
      () => ref
          .read(driveBrowserProvider.notifier)
          .refresh(widget.workDir, audioOnly: widget.audioOnly),
    );
  }

  Future<void> _uploadLocalToDrive() async {
    final files = await FilePicker.pickFiles();
    if (files.isEmpty) return;
    final path = files.first.path;
    if (path == null || path.isEmpty) return;
    await ref
        .read(driveBrowserProvider.notifier)
        .uploadLocalFile(File(path), widget.workDir);
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final state = ref.watch(driveBrowserProvider);

    return Dialog(
      backgroundColor: Colors.transparent,
      insetPadding: const EdgeInsets.all(16),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 640, maxHeight: 560),
        child: AeroGlassPanel(
          title: widget.audioOnly
              ? 'Google Drive Audio Browser'
              : 'Google Drive Video Browser',
          subtitle: widget.workDir,
          icon: Icons.cloud_queue_rounded,
          elevated: true,
          trailing: IconButton(
            icon: Icon(Icons.close_rounded, color: aero.textSecondary),
            onPressed: () => Navigator.of(context).pop(),
          ),
          child: SizedBox(
            height: 430,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: <Widget>[
                    AeroGelButton(
                      label: 'Refresh Folder',
                      icon: Icons.refresh_rounded,
                      compact: true,
                      busy: state.loading,
                      onPressed: () => ref
                          .read(driveBrowserProvider.notifier)
                          .refresh(widget.workDir, audioOnly: widget.audioOnly),
                    ),
                    AeroGelButton(
                      label: 'Upload File to Drive',
                      icon: Icons.cloud_upload_rounded,
                      variant: AeroButtonVariant.aqua,
                      compact: true,
                      busy: state.uploading,
                      onPressed: _uploadLocalToDrive,
                    ),
                    if (widget.allowMulti)
                      AeroGelButton(
                        label: 'Use batch_all',
                        icon: Icons.playlist_play_rounded,
                        compact: true,
                        onPressed: () => Navigator.of(context).pop('batch_all'),
                      ),
                  ],
                ),
                if (state.uploading) ...<Widget>[
                  const SizedBox(height: 10),
                  VfdSignalWell(
                    padding: const EdgeInsets.all(8),
                    child: VfdBarMeter(
                      label: 'UPLOADING ${state.uploadFilename}',
                      valueText: '${(state.uploadProgress * 100).round()}%',
                      fraction: state.uploadProgress,
                    ),
                  ),
                ],
                if (state.error.isNotEmpty) ...<Widget>[
                  const SizedBox(height: 10),
                  Text(
                    state.error,
                    style: TextStyle(
                      fontFamily: 'Inter',
                      fontSize: 12,
                      color: aero.vfdCrimson,
                    ),
                  ),
                ],
                const SizedBox(height: 10),
                Expanded(
                  child: VfdSignalWell(
                    padding: const EdgeInsets.all(8),
                    child: state.loading
                        ? const Center(child: CircularProgressIndicator())
                        : state.files.isEmpty
                            ? Center(
                                child: Text(
                                  'No media files found in ${widget.workDir}.\nUpload a video or check Colab API Drive scope.',
                                  textAlign: TextAlign.center,
                                  style: aeroMonoStyle(
                                    fontSize: 12,
                                    color: const Color(0xFF8AA8C6),
                                  ),
                                ),
                              )
                            : ListView.separated(
                                itemCount: state.files.length,
                                separatorBuilder: (_, __) => Divider(
                                  color: aero.vfdBorder.withValues(alpha: 0.35),
                                  height: 1,
                                ),
                                itemBuilder: (context, idx) {
                                  final f = state.files[idx];
                                  final isSel = _selected.contains(f.name);
                                  return ListTile(
                                    dense: true,
                                    selected: isSel,
                                    selectedTileColor:
                                        aero.accentPrimary.withValues(alpha: 0.22),
                                    leading: Text(
                                      '[${f.index}]',
                                      style: aeroMonoStyle(
                                        fontSize: 12,
                                        fontWeight: FontWeight.w700,
                                        color: aero.vfdCyan,
                                      ),
                                    ),
                                    title: Text(
                                      f.name,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: aeroMonoStyle(
                                        fontSize: 12,
                                        color: const Color(0xFFEAF6FF),
                                      ),
                                    ),
                                    subtitle: Text(
                                      '${f.sizeHuman}${f.isPrepped ? " · PREPPED" : ""}',
                                      style: aeroMonoStyle(
                                        fontSize: 10.5,
                                        color: const Color(0xFF88A9C8),
                                      ),
                                    ),
                                    trailing: widget.allowMulti
                                        ? Icon(
                                            isSel
                                                ? Icons.check_box_rounded
                                                : Icons.check_box_outline_blank_rounded,
                                            color: aero.vfdCyan,
                                            size: 18,
                                          )
                                        : AeroGelButton(
                                            label: 'Pick',
                                            compact: true,
                                            variant: AeroButtonVariant.primary,
                                            onPressed: () =>
                                                Navigator.of(context).pop(f.name),
                                          ),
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
                                  );
                                },
                              ),
                  ),
                ),
                if (widget.allowMulti) ...<Widget>[
                  const SizedBox(height: 10),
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
                        icon: Icons.check_rounded,
                        variant: AeroButtonVariant.primary,
                        compact: true,
                        onPressed: _selected.isEmpty
                            ? null
                            : () => Navigator.of(context)
                                .pop(_selected.join(', ')),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
