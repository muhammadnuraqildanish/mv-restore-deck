import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../state/native_bridge.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/vfd_signal_well.dart';

/// Module 2 — Live Streaming VFD Job Console, Detached Re-Attach & Dry-Run-First Checkpoint Cleaner.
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
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        // 1. Live Streaming VFD Console
        AeroGlassPanel(
          title: selected != null
              ? selected.title
              : 'Live VFD Remote Job Console',
          subtitle: selected != null
              ? '${selected.jobId} · ${selected.storageMode.toUpperCase()} storage'
              : 'Launch a restore/tool job or re-attach a detached Colab job below',
          icon: Icons.terminal_rounded,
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
                size: 10,
              ),
              const SizedBox(width: 8),
              AeroGelButton(
                label: 'Re-Attach Latest',
                icon: Icons.link_rounded,
                variant: AeroButtonVariant.aqua,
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
                        color: aero.accentPrimary,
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
                const SizedBox(height: 10),
                if (selected.totalChunks > 0)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: VfdSignalWell(
                      padding: const EdgeInsets.all(8),
                      child: VfdBarMeter(
                        label: 'RESTORATION CHUNK PROGRESS',
                        valueText:
                            '${selected.completedChunks} / ${selected.totalChunks}',
                        fraction: selected.completedChunks / selected.totalChunks,
                      ),
                    ),
                  ),
              ],
              VfdSignalWell(
                padding: const EdgeInsets.all(12),
                child: SizedBox(
                  height: 260,
                  child: SingleChildScrollView(
                    controller: _logScroll,
                    child: SelectableText(
                      (selected?.log.isNotEmpty ?? false)
                          ? selected!.log
                          : 'Waiting for remote Colab kernel output...\n'
                              'Logs stream over HTTPS Range requests while the remote job runs detached inside Python 3.',
                      style: aeroMonoStyle(
                        fontSize: 11.3,
                        height: 1.42,
                        color: const Color(0xFFD2F3FF),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Copy Log',
                    icon: Icons.copy_rounded,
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
                      icon: Icons.link_off_rounded,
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
                      icon: Icons.stop_circle_rounded,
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
                          icon: Icons.share_rounded,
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
        const SizedBox(height: 12),

        // 2. Session Jobs & Saved Detached Records
        LayoutBuilder(
          builder: (context, box) {
            final sessionCard = AeroGlassPanel(
              title: 'Active Session Jobs (${jobsState.jobs.length})',
              icon: Icons.list_alt_rounded,
              child: jobsState.jobs.isEmpty
                  ? Text(
                      'No jobs launched in this session yet.',
                      style: TextStyle(color: aero.textMuted, fontSize: 12.5),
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
                              padding: const EdgeInsets.all(10),
                              decoration: BoxDecoration(
                                borderRadius: BorderRadius.circular(8),
                                color: isSel
                                    ? aero.accentPrimary.withValues(alpha: 0.22)
                                    : aero.inputFill,
                                border: Border.all(
                                  color: isSel
                                      ? aero.accentAqua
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
                                          style: TextStyle(
                                            fontSize: 12.5,
                                            fontWeight: FontWeight.w600,
                                            color: aero.textPrimary,
                                          ),
                                        ),
                                        Text(
                                          '${j.jobId} · ${j.accelerator.isEmpty ? j.storageMode : j.accelerator}',
                                          style: aeroMonoStyle(
                                            fontSize: 10.5,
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
              title: 'Detached Job Records (Re-Attach)',
              icon: Icons.history_rounded,
              trailing: AeroGelButton(
                label: 'Refresh',
                icon: Icons.refresh_rounded,
                compact: true,
                onPressed: () =>
                    ref.read(jobsProvider.notifier).refreshSavedRecords(),
              ),
              child: jobsState.savedRecords.isEmpty
                  ? Text(
                      'No detached job records saved on device yet.',
                      style: TextStyle(color: aero.textMuted, fontSize: 12.5),
                    )
                  : Column(
                      children: jobsState.savedRecords.take(8).map((r) {
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Container(
                            padding: const EdgeInsets.all(9),
                            decoration: BoxDecoration(
                              borderRadius: BorderRadius.circular(8),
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
                                          fontSize: 11.8,
                                          fontWeight: FontWeight.w600,
                                          color: aero.textPrimary,
                                        ),
                                      ),
                                      Text(
                                        '${r.specSummary} · ${r.storageMode} · ${r.runtimeName}',
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        style: aeroMonoStyle(
                                          fontSize: 10.2,
                                          color: aero.textMuted,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                                const SizedBox(width: 8),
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
                  const SizedBox(height: 12),
                  savedCard,
                ],
              );
            }
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Expanded(child: sessionCard),
                const SizedBox(width: 12),
                Expanded(child: savedCard),
              ],
            );
          },
        ),
        const SizedBox(height: 12),

        // 3. Dry-Run-First Chunk Checkpoint Cleaner (Drive & Local)
        AeroGlassPanel(
          title: 'Chunk Checkpoint Manager (Dry-Run First)',
          subtitle: 'Inspect or clean MyDrive/upscale/chunks/ (zero GPU) or Local checkpoints',
          icon: Icons.cleaning_services_rounded,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              AeroSegmentedControl<String>(
                selected: _cpLocation,
                segments: const <({String value, String label, IconData? icon})>[
                  (
                    value: 'drive',
                    label: 'Google Drive Checkpoints',
                    icon: Icons.add_to_drive_rounded,
                  ),
                  (
                    value: 'local',
                    label: 'Local Device Checkpoints',
                    icon: Icons.folder_rounded,
                  ),
                ],
                onChanged: (loc) {
                  setState(() {
                    _cpLocation = loc;
                    _cpDir = loc == 'drive'
                        ? (form.workDir.isEmpty ? 'MyDrive/upscale' : form.workDir)
                        : (form.localDir.isEmpty
                            ? './colab_api_output'
                            : form.localDir);
                  });
                },
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    flex: 2,
                    child: AeroTextField(
                      label: 'Workspace Folder',
                      value: _cpDir,
                      mono: true,
                      onChanged: (v) => setState(() => _cpDir = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroDropdown<String>(
                      label: 'Action',
                      value: _cpAction,
                      items: checkpointActionOptions,
                      onChanged: (a) => setState(() => _cpAction = a),
                    ),
                  ),
                ],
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
                subtitle: 'Keep OFF to preview dry-run matches safely before removing chunk folders',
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
                    icon: _cpConfirmDelete && _cpAction != 'list'
                        ? Icons.delete_forever_rounded
                        : Icons.search_rounded,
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
                const SizedBox(height: 12),
                VfdSignalWell(
                  padding: const EdgeInsets.all(10),
                  child: Column(
                    children: jobsState.checkpoints.map((e) {
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 4),
                        child: Row(
                          children: <Widget>[
                            Text(
                              '[${e.index}] ',
                              style: aeroMonoStyle(
                                fontSize: 11.5,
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
                                  fontSize: 11.5,
                                  color: const Color(0xFFEAF6FF),
                                ),
                              ),
                            ),
                            Text(
                              '${e.doneChunks}/${e.expectedChunks > 0 ? e.expectedChunks : "?"} · ${e.sizeHuman}  ',
                              style: aeroMonoStyle(
                                fontSize: 11,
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
                  child: SelectableText(
                    jobsState.checkpointLog,
                    style: aeroMonoStyle(
                      fontSize: 11,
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
