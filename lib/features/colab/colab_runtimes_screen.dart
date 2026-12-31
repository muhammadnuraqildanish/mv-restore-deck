import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/vfd_signal_well.dart';

/// Module 8 — Colab API & Runtimes:
/// 3-step GCP setup guide, client_secret.json picker + PKCE login, Desktop ADC verify,
/// eligible GPU specs table, manual GPU acquirer, active runtimes list, and 1-click Stop All GPUs.
class ColabRuntimesScreen extends ConsumerStatefulWidget {
  const ColabRuntimesScreen({super.key});

  @override
  ConsumerState<ColabRuntimesScreen> createState() =>
      _ColabRuntimesScreenState();
}

class _ColabRuntimesScreenState extends ConsumerState<ColabRuntimesScreen> {
  String _pastedSecrets = '';
  bool _showGuide = false;
  String _acqLadder = 'G4,A100,L4';
  String _acqWait = '15';
  bool _acqStandardMem = false;
  bool _acqNoReuse = false;

  Future<void> _pickClientSecretFile() async {
    final files = await FilePicker.pickFiles(
      type: FileType.custom,
      allowedExtensions: const <String>['json'],
    );
    if (files.isEmpty) return;
    final path = files.first.path;
    if (path == null || path.isEmpty) return;
    final raw = await File(path).readAsString();
    ref.read(authProvider.notifier).loadClientSecretsJson(raw);
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final auth = ref.watch(authProvider);
    final authNotifier = ref.read(authProvider.notifier);
    final isDesktop = !kIsWeb &&
        (Platform.isWindows || Platform.isMacOS || Platform.isLinux);

    return ListView(
      padding: const EdgeInsets.only(bottom: 24),
      children: <Widget>[
        // 1. Live Auth Status + Emergency Stop All GPUs Switch
        AeroGlassPanel(
          title: 'Google Colab Public API Authentication',
          subtitle: 'Pure-Dart OAuth 2.0 PKCE (Desktop loopback / Android Chrome Custom Tabs) & optional Desktop ADC',
          icon: Icons.cloud_done_rounded,
          elevated: true,
          trailing: AeroStatusLed(
            color: auth.isAuthenticated ? AeroLedColor.green : AeroLedColor.amber,
            label: auth.isAuthenticated ? 'CONNECTED' : 'SETUP NEEDED',
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              VfdSignalWell(
                accentColor:
                    auth.isAuthenticated ? aero.vfdEmerald : aero.vfdAmber,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                      children: <Widget>[
                        Expanded(
                          child: VfdMetricCell(
                            label: 'Account',
                            value: auth.isAuthenticated
                                ? auth.displayIdentity
                                : 'NOT SIGNED IN',
                            valueColor: auth.isAuthenticated
                                ? aero.vfdEmerald
                                : aero.vfdAmber,
                          ),
                        ),
                        Expanded(
                          child: VfdMetricCell(
                            label: 'Quota Project',
                            value: auth.quotaProject.isNotEmpty
                                ? auth.quotaProject
                                : '(UNSET)',
                            subvalue:
                                'Colab: ${auth.hasColabScope ? "OK" : "-"} · Drive: ${auth.hasDriveScope ? "OK" : "-"}',
                          ),
                        ),
                      ],
                    ),
                    if (auth.statusMessage.isNotEmpty) ...<Widget>[
                      const SizedBox(height: 6),
                      Text(
                        auth.statusMessage,
                        style: aeroMonoStyle(
                          fontSize: 10.8,
                          color: const Color(0xFFB4D6F5),
                        ),
                      ),
                    ],
                    if (auth.error.isNotEmpty) ...<Widget>[
                      const SizedBox(height: 6),
                      Text(
                        auth.error,
                        style: aeroMonoStyle(
                          fontSize: 10.8,
                          color: aero.vfdCrimson,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(height: 12),

              // 3-Step GCP Setup Guide Toggle
              Row(
                children: <Widget>[
                  AeroGelButton(
                    label: _showGuide
                        ? 'Hide 3-Step GCP Setup Guide'
                        : 'Show 3-Step GCP Setup Guide',
                    icon: Icons.menu_book_rounded,
                    compact: true,
                    onPressed: () => setState(() => _showGuide = !_showGuide),
                  ),
                  const SizedBox(width: 8),
                  if (auth.isAuthenticated)
                    AeroGelButton(
                      label: 'Sign Out',
                      icon: Icons.logout_rounded,
                      variant: AeroButtonVariant.danger,
                      compact: true,
                      onPressed: authNotifier.logout,
                    ),
                ],
              ),
              if (_showGuide) ...<Widget>[
                const SizedBox(height: 10),
                VfdSignalWell(
                  padding: const EdgeInsets.all(10),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      SelectableText(
                        colabSetupGuideText,
                        style: aeroMonoStyle(
                          fontSize: 10.6,
                          height: 1.4,
                          color: const Color(0xFFD0EEFF),
                        ),
                      ),
                      const SizedBox(height: 8),
                      Align(
                        alignment: Alignment.centerRight,
                        child: AeroGelButton(
                          label: 'Copy Setup Guide',
                          icon: Icons.copy_rounded,
                          compact: true,
                          onPressed: () {
                            Clipboard.setData(
                              const ClipboardData(text: colabSetupGuideText),
                            );
                            ref.read(toastProvider.notifier).show(
                                  'Setup guide copied.',
                                  level: AeroToastLevel.ok,
                                );
                          },
                        ),
                      ),
                    ],
                  ),
                ),
              ],
              const SizedBox(height: 12),

              // Option A — PKCE OAuth 2.0
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: <Widget>[
                  AeroGelButton(
                    label: 'Pick client_secret.json',
                    icon: Icons.upload_file_rounded,
                    variant: AeroButtonVariant.aqua,
                    onPressed: _pickClientSecretFile,
                  ),
                  AeroGelButton(
                    label: auth.pkceWaiting
                        ? 'Waiting for Browser...'
                        : 'Sign In with Google (PKCE)',
                    icon: Icons.login_rounded,
                    variant: AeroButtonVariant.primary,
                    busy: auth.pkceWaiting,
                    onPressed: authNotifier.startPkceLogin,
                  ),
                  if (isDesktop)
                    AeroGelButton(
                      label: auth.hasDesktopAdc
                          ? 'Verify gcloud ADC (Detected)'
                          : 'Verify Desktop ADC',
                      icon: Icons.verified_user_rounded,
                      busy: auth.busy && !auth.pkceWaiting,
                      onPressed: authNotifier.verifyDesktopAdc,
                    ),
                ],
              ),
              const SizedBox(height: 12),
              Row(
                children: <Widget>[
                  Expanded(
                    child: AeroTextField(
                      label: 'GCP Quota Project ID (X-Goog-User-Project)',
                      value: auth.quotaProject,
                      mono: true,
                      hintText: 'my-gcp-project-id',
                      onChanged: authNotifier.setQuotaProject,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Desktop OAuth Client ID',
                      value: auth.clientId,
                      mono: true,
                      hintText: '...apps.googleusercontent.com',
                      onChanged: authNotifier.setClientId,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              AeroTextField(
                label: 'Paste client_secret.json (Optional Alternative to File Picker)',
                value: _pastedSecrets,
                mono: true,
                maxLines: 3,
                hintText: '{"installed": {"client_id": "...", "project_id": "...", ...}}',
                onChanged: (v) => setState(() => _pastedSecrets = v),
                trailing: AeroGelButton(
                  label: 'Parse JSON',
                  compact: true,
                  onPressed: _pastedSecrets.trim().isEmpty
                      ? null
                      : () => authNotifier.loadClientSecretsJson(_pastedSecrets),
                ),
              ),
              const SizedBox(height: 8),
              AeroDeckSwitch(
                label: 'Request Google Drive API Scope',
                subtitle: 'Required for Drive Mode (MyDrive/upscale); uncheck for Local-only mode',
                value: auth.includeDriveScope,
                onChanged: authNotifier.setIncludeDriveScope,
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),

        // 2. Active Runtimes + 1-Click STOP ALL GPUs Safety Switch
        AeroGlassPanel(
          title: 'Active Colab Runtimes (${auth.runtimes.length})',
          subtitle: 'Live allocated GPUs/CPUs billing compute units on your account',
          icon: Icons.developer_board_rounded,
          elevated: true,
          trailing: Wrap(
            spacing: 8,
            children: <Widget>[
              AeroGelButton(
                label: 'Refresh',
                icon: Icons.refresh_rounded,
                compact: true,
                onPressed: () => authNotifier.refreshRuntimes(quiet: false),
              ),
              AeroGelButton(
                label: 'STOP ALL GPUs',
                icon: Icons.power_settings_new_rounded,
                variant: AeroButtonVariant.danger,
                compact: true,
                busy: auth.busy,
                onPressed: authNotifier.stopAllRuntimes,
              ),
            ],
          ),
          child: auth.runtimes.isEmpty
              ? Text(
                  'No active Colab runtimes currently assigned to your account.',
                  style: TextStyle(color: aero.textMuted, fontSize: 12.5),
                )
              : Column(
                  children: auth.runtimes.map((rt) {
                    final ttlMin = (rt.connectionInfo.secondsUntilExpiry() / 60)
                        .floor()
                        .clamp(0, 999);
                    return Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: VfdSignalWell(
                        padding: const EdgeInsets.all(10),
                        child: Row(
                          children: <Widget>[
                            const AeroStatusLed(color: AeroLedColor.green, size: 9),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: <Widget>[
                                  Text(
                                    '${rt.runtimeSpec.label}  ·  Proxy TTL ~${ttlMin}m',
                                    style: aeroMonoStyle(
                                      fontSize: 12,
                                      fontWeight: FontWeight.w700,
                                      color: aero.vfdEmerald,
                                    ),
                                  ),
                                  Text(
                                    rt.name,
                                    style: aeroMonoStyle(
                                      fontSize: 10.6,
                                      color: const Color(0xFF91B3D3),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            Wrap(
                              spacing: 6,
                              children: <Widget>[
                                AeroGelButton(
                                  label: 'Use',
                                  compact: true,
                                  variant: AeroButtonVariant.aqua,
                                  onPressed: () {
                                    ref
                                        .read(restoreFormProvider.notifier)
                                        .updateForm(
                                          (s) => s.copyWith(runtimeName: rt.name),
                                        );
                                    ref.read(toastProvider.notifier).show(
                                          'Selected ${rt.name} on Restore Workbench.',
                                          level: AeroToastLevel.ok,
                                        );
                                  },
                                ),
                                AeroGelButton(
                                  label: 'Browser',
                                  compact: true,
                                  onPressed: () => launchUrl(
                                    Uri.parse(rt.browserUrl),
                                    mode: LaunchMode.externalApplication,
                                  ),
                                ),
                                AeroGelButton(
                                  label: 'Stop',
                                  compact: true,
                                  variant: AeroButtonVariant.danger,
                                  onPressed: () =>
                                      authNotifier.stopRuntime(rt.name),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    );
                  }).toList(),
                ),
        ),
        const SizedBox(height: 12),

        // 3. Manual GPU Acquirer + Eligible Specs Table
        AeroGlassPanel(
          title: 'Eligible GPU Specs & Manual GPU Acquirer',
          subtitle: auth.subscriptionTier.isNotEmpty
              ? 'Colab Tier: ${auth.subscriptionTier}'
              : 'Query /v1beta/runtimespecs or pre-allocate a GPU runtime via operations:wait',
          icon: Icons.speed_rounded,
          trailing: AeroGelButton(
            label: 'Fetch Eligible Specs',
            icon: Icons.cloud_sync_rounded,
            variant: AeroButtonVariant.aqua,
            compact: true,
            busy: auth.busy,
            onPressed: authNotifier.refreshSpecs,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Row(
                children: <Widget>[
                  Expanded(
                    flex: 2,
                    child: AeroTextField(
                      label: 'Priority GPU Ladder',
                      value: _acqLadder,
                      mono: true,
                      onChanged: (v) => setState(() => _acqLadder = v),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: AeroTextField(
                      label: 'Max Queue Wait (m)',
                      value: _acqWait,
                      mono: true,
                      keyboardType: TextInputType.number,
                      onChanged: (v) => setState(() => _acqWait = v),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              AeroDeckSwitch(
                label: 'Prefer Standard RAM (instead of High-RAM)',
                value: _acqStandardMem,
                onChanged: (v) => setState(() => _acqStandardMem = v),
              ),
              AeroDeckSwitch(
                label: 'Force Fresh Runtime (Do Not Reuse Active)',
                value: _acqNoReuse,
                onChanged: (v) => setState(() => _acqNoReuse = v),
              ),
              const SizedBox(height: 10),
              Align(
                alignment: Alignment.centerLeft,
                child: AeroGelButton(
                  label: 'Acquire GPU Runtime (Queue + Fallback)',
                  icon: Icons.bolt_rounded,
                  variant: AeroButtonVariant.primary,
                  onPressed: () {
                    ref.read(jobsProvider.notifier).startAcquireGpuJob(
                          gpuLadder: _acqLadder,
                          waitMinutes: double.tryParse(_acqWait.trim()) ?? 15.0,
                          standardMem: _acqStandardMem,
                          noReuse: _acqNoReuse,
                        );
                  },
                ),
              ),
              if (auth.specs.isNotEmpty) ...<Widget>[
                const SizedBox(height: 12),
                VfdSignalWell(
                  padding: const EdgeInsets.all(10),
                  child: Column(
                    children: auth.specs.map((s) {
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 4),
                        child: Row(
                          children: <Widget>[
                            AeroStatusLed(
                              color: s.eligible
                                  ? AeroLedColor.green
                                  : AeroLedColor.off,
                              size: 8,
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                s.key.label,
                                style: aeroMonoStyle(
                                  fontSize: 11.8,
                                  fontWeight: FontWeight.w700,
                                  color: s.eligible
                                      ? const Color(0xFFEBF7FF)
                                      : const Color(0xFF6B849E),
                                ),
                              ),
                            ),
                            Text(
                              s.key.variant.replaceAll('VARIANT_', ''),
                              style: aeroMonoStyle(
                                fontSize: 10.5,
                                color: const Color(0xFF8AA8C6),
                              ),
                            ),
                            const SizedBox(width: 10),
                            AeroBadge(
                              text: s.eligible ? 'ELIGIBLE' : 'LOCKED',
                              color: s.eligible
                                  ? aero.vfdEmerald
                                  : aero.textMuted,
                              mono: true,
                            ),
                          ],
                        ),
                      );
                    }).toList(),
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
