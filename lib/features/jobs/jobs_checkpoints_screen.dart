import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../state/native_bridge.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_icons.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/vfd_signal_well.dart';

/// Module 2 — Live Streaming VFD Job Console, Detached Re-Attach & Checkpoint Cleaner.
class JobsCheckpointsScreen extends ConsumerStatefulWidget {
  const JobsCheckpointsScreen({super.key});

  @override
  ConsumerState<JobsCheckpointsScreen> createState() =>
      _JobsCheckpointsScreenState();
}

class _JobsCheckpointsScreenState extends ConsumerState<JobsCheckpointsScreen> {
  final ScrollController _logScroll = ScrollController();
  String _cpLocation = 'drive';
  String _cpDir = 'MyDrive/upscale';
  String _cpAction = 'list';
  String _cpTargetRun = '';
  bool _cpConfirmDelete = false;

  @override
  void dispose() {
    _logScroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final jobsState = ref.watch(jobsProvider);
    final form = ref.watch(restoreFormProvider);
    final selected = jobsState.selectedJob;

    return ListView(
      padding: const EdgeInsets.only(bottom: 20),
      children: <Widget>[
        // 1. Live Streaming VFD Console
        AeroGlassPanel(
          title: selected != null
              ? selected.title
              : 'Live VFD Remote Job Console',
          subtitle: selected != null
              ? '${selected.jobId} · ${selected.storageMode.toUpperCase()} storage'
              : 'Launch a restore/tool job or re-attach a detached Colab job',
          glyph: AeroGlyph.console,
          elevated: true,
          trailing: Row(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              AeroStatusLed(
                color: selected == null
                    ? AeroLedColor.off
                    : selected.state == 'succeeded'
                        ? AeroLedColor.green
                        : selected.state == 'failed'
                            ? AeroLedColor.red
                            : AeroLedColor.amber,
                size: 9.5,
                pulse: selected != null && selected.isActive,
              ),
              const SizedBox(width: 7),
              AeroGelButton(
                label: 'Re-Attach',
                glyph: AeroGlyph.link,
                variant: AeroButtonVariant.glass,
                compact: true,
                onPressed: () =>
                    ref.read(jobsProvider.notifier).attachSavedJob('latest'),
              ),
            ],
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              if (selected != null) ...<Widget>[
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: <Widget>[
                    AeroBadge(
                      text: selected.state.toUpperCase(),
                      color: selected.state == 'succeeded'
                          ? aero.vfdEmerald
                          : selected.state == 'failed'
                              ? aero.vfdCrimson
                              : aero.vfdAmber,
                      mono: true,
                    ),
                    if (selected.accelerator.isNotEmpty)
                      AeroBadge(
                        text: 'GPU: ${selected.accelerator}',
                        color: aero.accentAzure,
                        mono: true,
                      ),
                    if (selected.runtimeName.isNotEmpty)
                      AeroBadge(text: selected.runtimeName, mono: true),
                    if (selected.completedChunks > 0)
                      AeroBadge(
                        text: selected.totalChunks > 0
                            ? 'Chunks ${selected.completedChunks}/${selected.totalChunks}'
                            : '${selected.completedChunks} Chunks Saved',
                        color: aero.vfdEmerald,
                        mono: true,
                      ),
                    if (selected.outputsVerified)
                      AeroBadge(
                        text: 'Outputs Verified',
                        color: aero.vfdEmerald,
                      ),
                    if (selected.disconnected)
                      const AeroBadge(text: 'Runtime Disconnected'),
                  ],
                ),
                const SizedBox(height: 9),
                if (selected.totalChunks > 0 || selected.isActive)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 9),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: <Widget>[
                            Text(
                              selected.totalChunks > 0
                                  ? 'Restoration Chunk Progress'
                                  : 'Colab Runtime Active (${selected.state.toUpperCase()})',
                              style: aeroUiStyle(
                                fontSize: 11.4,
                                fontWeight: FontWeight.w600,
                                color: aero.textSecondary,
                              ),
                            ),
                            Text(
                              selected.totalChunks > 0
                                  ? '${selected.completedChunks} / ${selected.totalChunks}'
                                  : 'LIVE',
                              style: aeroMonoStyle(
                                fontSize: 11.4,
                                fontWeight: FontWeight.w700,
                                color: aero.accentAzure,
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 4),
                        AeroProgressBar(
                          value: selected.totalChunks > 0
                              ? selected.completedChunks / selected.totalChunks
                              : 1.0,
                          indeterminate: selected.totalChunks == 0,
                        ),
                      ],
                    ),
                  ),
              ],
              VfdSignalWell(
                padding: const EdgeInsets.all(10),
                child: SizedBox(
                  height: 240,
                  child: SingleChildScrollView(
                    controller: _logScroll,
                    child: AeroSelectableText(
                      (selected?.log.isNotEmpty ?? false)
                          ? selected!.log
                          : 'Waiting for remote Colab kernel output...\n'
                              'Logs stream over HTTPS Range requests while the remote job runs detached inside Python 3.',
                      style: aeroMonoStyle(
                        fontSize: 11.2,
                        height: 1.42,
                        color: const Color(0xFFD2F3FF),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(height: 9),
              Wrap(
                spacing: 7,
                runSpacing: 7,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Copy Log',
                    glyph: AeroGlyph.copy,
                    compact: true,
                    onPressed: selected == null
                        ? null
                        : () {
                            Clipboard.setData(ClipboardData(text: selected.log));
                            ref.read(toastProvider.notifier).show(
                                  'Console log copied.',
                                  level: AeroToastLevel.ok,
                                );
                          },
                  ),
                  if (selected != null && selected.isActive)
                    AeroGelButton(
                      label: 'Detach Monitor',
                      glyph: AeroGlyph.unlink,
                      compact: true,
                      onPressed: () => ref
                          .read(jobsProvider.notifier)
                          .detachJob(selected.jobId),
                    ),
                  if (selected != null &&
                      selected.runtimeName.isNotEmpty &&
                      !selected.disconnected)
                    AeroGelButton(
                      label: 'Stop Runtime',
                      glyph: AeroGlyph.power,
                      variant: AeroButtonVariant.danger,
                      compact: true,
                      onPressed: () => ref
                          .read(authProvider.notifier)
                          .stopRuntime(selected.runtimeName),
                    ),
                  if (selected != null && selected.outputs.isNotEmpty)
                    for (final outPath in selected.outputs.take(2))
                      if (File(outPath).existsSync())
                        AeroGelButton(
                          label: 'Share Output',
                          glyph: AeroGlyph.share,
                          variant: AeroButtonVariant.aqua,
                          compact: true,
                          onPressed: () =>
                              NativeBridge.instance.shareFile(outPath),
                        ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 2. Session Jobs & Saved Detached Records
        LayoutBuilder(
          builder: (context, box) {
            final sessionCard = AeroGlassPanel(
              title: 'Session Jobs (${jobsState.jobs.length})',
              glyph: AeroGlyph.console,
              child: jobsState.jobs.isEmpty
                  ? Text(
                      'No jobs launched in this session yet.',
                      style: aeroUiStyle(color: aero.textMuted, fontSize: 12.2),
                    )
                  : Column(
                      children: jobsState.jobs.map((j) {
                        final isSel = selected?.jobId == j.jobId;
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: GestureDetector(
                            onTap: () => ref
                                .read(jobsProvider.notifier)
                                .selectJob(j.jobId),
                            child: Container(
                              padding: const EdgeInsets.all(9),
                              decoration: BoxDecoration(
                                borderRadius: BorderRadius.circular(4),
                                color: isSel
                                    ? aero.selectionFill
                                    : aero.inputFill,
                                border: Border.all(
                                  color: isSel
                                      ? aero.selectionBorder
                                      : aero.inputBorder,
                                ),
                              ),
                              child: Row(
                                children: <Widget>[
                                  AeroStatusLed(
                                    color: j.state == 'succeeded'
                                        ? AeroLedColor.green
                                        : j.state == 'failed'
                                            ? AeroLedColor.red
                                            : AeroLedColor.amber,
                                    size: 8,
                                  ),
                                  const SizedBox(width: 8),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: <Widget>[
                                        Text(
                                          j.title,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: aeroUiStyle(
                                            fontSize: 12.2,
                                            fontWeight: FontWeight.w600,
                                            color: aero.textPrimary,
                                          ),
                                        ),
                                        Text(
                                          '${j.jobId} · ${j.accelerator.isEmpty ? j.storageMode : j.accelerator}',
                                          style: aeroMonoStyle(
                                            fontSize: 10.2,
                                            color: aero.textMuted,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                  AeroBadge(text: j.state, mono: true),
                                ],
                              ),
                            ),
                          ),
                        );
                      }).toList(),
                    ),
            );

            final savedCard = AeroGlassPanel(
              title: 'Detached Job Records',
              glyph: AeroGlyph.link,
              trailing: AeroGelButton(
                label: 'Refresh',
                glyph: AeroGlyph.refresh,
                variant: AeroButtonVariant.glass,
                compact: true,
                onPressed: () =>
                    ref.read(jobsProvider.notifier).refreshSavedRecords(),
              ),
              child: jobsState.savedRecords.isEmpty
                  ? Text(
                      'No detached job records saved on device yet.',
                      style: aeroUiStyle(color: aero.textMuted, fontSize: 12.2),
                    )
                  : Column(
                      children: jobsState.savedRecords.take(8).map((r) {
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Container(
                            padding: const EdgeInsets.all(8),
                            decoration: BoxDecoration(
                              borderRadius: BorderRadius.circular(4),
                              color: aero.inputFill,
                              border: Border.all(color: aero.inputBorder),
                            ),
                            child: Row(
                              children: <Widget>[
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: <Widget>[
                                      Text(
                                        r.jobId,
                                        style: aeroMonoStyle(
                                          fontSize: 11.4,
                                          fontWeight: FontWeight.w600,
                                          color: aero.textPrimary,
                                        ),
                                      ),
                                      Text(
                                        '${r.specSummary} · ${r.storageMode} · ${r.runtimeName}',
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        style: aeroMonoStyle(
                                          fontSize: 10.0,
                                          color: aero.textMuted,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                                const SizedBox(width: 7),
                                AeroGelButton(
                                  label: 'Attach',
                                  variant: AeroButtonVariant.aqua,
                                  compact: true,
                                  onPressed: () => ref
                                      .read(jobsProvider.notifier)
                                      .attachSavedJob(r.jobId),
                                ),
                              ],
                            ),
                          ),
                        );
                      }).toList(),
                    ),
            );

            if (box.maxWidth < 680) {
              return Column(
                children: <Widget>[
                  sessionCard,
                  const SizedBox(height: 10),
                  savedCard,
                ],
              );
            }
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Expanded(child: sessionCard),
                const SizedBox(width: 10),
                Expanded(child: savedCard),
              ],
            );
          },
        ),
        const SizedBox(height: 10),

        // 3. Dry-Run-First Chunk Checkpoint Cleaner (Drive & Local)
        AeroGlassPanel(
          title: 'Chunk Checkpoint Manager (Dry-Run First)',
          subtitle: 'Inspect or clean MyDrive/upscale/chunks/ (zero GPU) or Local chunks',
          glyph: AeroGlyph.trash,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _cpLocation,
                segments: const <({String value, String label, AeroGlyph? glyph})>[
                  (
                    value: 'drive',
                    label: 'Google Drive',
                    glyph: AeroGlyph.cloud,
                  ),
                  (
                    value: 'local',
                    label: 'Local Device',
                    glyph: AeroGlyph.folder,
                  ),
                ],
                onChanged: (loc) {
                  setState(() {
                    _cpLocation = loc;
                    _cpDir = loc == 'drive'
                        ? (form.workDir.isEmpty
                            ? 'MyDrive/upscale'
                            : form.workDir)
                        : (form.localDir.isEmpty
                            ? './colab_api_output'
                            : form.localDir);
                  });
                },
              ),
              const SizedBox(height: 10),
              LayoutBuilder(
                builder: (context, box) {
                  final dirField = AeroTextField(
                    label: 'Workspace Folder',
                    value: _cpDir,
                    mono: true,
                    onChanged: (v) => setState(() => _cpDir = v),
                  );
                  final actDrop = AeroDropdown<String>(
                    label: 'Action',
                    value: _cpAction,
                    items: checkpointActionOptions,
                    onChanged: (a) => setState(() => _cpAction = a),
                  );
                  if (box.maxWidth < 460) {
                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        dirField,
                        const SizedBox(height: 9),
                        actDrop,
                      ],
                    );
                  }
                  return Row(
                    children: <Widget>[
                      Expanded(flex: 2, child: dirField),
                      const SizedBox(width: 10),
                      Expanded(child: actDrop),
                    ],
                  );
                },
              ),
              if (_cpAction == 'delete_one') ...<Widget>[
                const SizedBox(height: 10),
                AeroTextField(
                  label: 'Target Run ID or Index',
                  value: _cpTargetRun,
                  mono: true,
                  hintText: '1 or exact run_id',
                  onChanged: (v) => setState(() => _cpTargetRun = v),
                ),
              ],
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'Confirm Permanent Deletion',
                subtitle: 'Keep OFF to preview dry-run matches safely before removing folders',
                value: _cpConfirmDelete,
                onChanged: (v) => setState(() => _cpConfirmDelete = v),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: _cpConfirmDelete && _cpAction != 'list'
                        ? 'Execute Permanent Cleanup'
                        : 'Scan / Dry-Run Checkpoints',
                    glyph: _cpConfirmDelete && _cpAction != 'list'
                        ? AeroGlyph.trash
                        : AeroGlyph.search,
                    variant: _cpConfirmDelete && _cpAction != 'list'
                        ? AeroButtonVariant.danger
                        : AeroButtonVariant.primary,
                    busy: jobsState.checkpointBusy,
                    onPressed: () {
                      ref.read(jobsProvider.notifier).runCheckpointAction(
                            location: _cpLocation,
                            directory: _cpDir,
                            action: _cpAction,
                            targetRunId: _cpTargetRun,
                            confirmDelete: _cpConfirmDelete,
                          );
                    },
                  ),
                ],
              ),
              if (jobsState.checkpoints.isNotEmpty) ...<Widget>[
                const SizedBox(height: 10),
                VfdSignalWell(
                  padding: const EdgeInsets.all(9),
                  child: Column(
                    children: jobsState.checkpoints.map((e) {
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 4),
                        child: Row(
                          children: <Widget>[
                            Text(
                              '[${e.index}] ',
                              style: aeroMonoStyle(
                                fontSize: 11.2,
                                color: aero.vfdCyan,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            Expanded(
                              child: Text(
                                e.runId,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: aeroMonoStyle(
                                  fontSize: 11.2,
                                  color: const Color(0xFFEAF6FF),
                                ),
                              ),
                            ),
                            Text(
                              '${e.doneChunks}/${e.expectedChunks > 0 ? e.expectedChunks : "?"} · ${e.sizeHuman}  ',
                              style: aeroMonoStyle(
                                fontSize: 10.6,
                                color: const Color(0xFF90B2D2),
                              ),
                            ),
                            AeroBadge(
                              text: e.hasFinalOutput ? 'READY' : 'ACTIVE',
                              color: e.hasFinalOutput
                                  ? aero.vfdEmerald
                                  : aero.vfdAmber,
                              mono: true,
                            ),
                          ],
                        ),
                      );
                    }).toList(),
                  ),
                ),
              ],
              if (jobsState.checkpointLog.isNotEmpty) ...<Widget>[
                const SizedBox(height: 10),
                VfdSignalWell(
                  padding: const EdgeInsets.all(10),
                  child: AeroSelectableText(
                    jobsState.checkpointLog,
                    style: aeroMonoStyle(
                      fontSize: 10.8,
                      color: const Color(0xFFC5E8FF),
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
