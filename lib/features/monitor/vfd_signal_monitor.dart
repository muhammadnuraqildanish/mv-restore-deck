import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../core/models/gpu_plan.dart';
import '../../state/native_bridge.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_icons.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/vfd_signal_well.dart';

/// Real-time VFD Signal Monitor (pure `widgets.dart`, zero Material):
/// Live divisible-by-128 FlashVSR+ canvas math, VRAM/RAM telemetry,
/// L4 53 GiB RAM OOM guardrail, output preview, and synced CLI command.
class VfdSignalMonitor extends ConsumerWidget {
  const VfdSignalMonitor({super.key, this.inSheet = false});

  final bool inSheet;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final aero = AeroThemeData.of(context);
    final preview = ref.watch(livePlanPreviewProvider);
    final form = ref.watch(restoreFormProvider);
    final auth = ref.watch(authProvider);
    final jobs = ref.watch(jobsProvider);

    final plan = preview.gpuPlan;
    final res = preview.resolution;
    final hw = preview.hardware;
    final hasBlocker = plan.blockingErrors.isNotEmpty;
    final hasWarn = plan.warnings.isNotEmpty;

    final statusLed = hasBlocker
        ? AeroLedColor.red
        : hasWarn
            ? AeroLedColor.amber
            : AeroLedColor.green;

    final body = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        VfdSignalWell(
          accentColor: hasBlocker
              ? aero.vfdCrimson
              : hasWarn
                  ? aero.vfdAmber
                  : aero.vfdBevelOuter,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Row(
                children: <Widget>[
                  AeroStatusLed(
                    color: statusLed,
                    size: 9.5,
                    pulse: jobs.runningCount > 0 || hasBlocker,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      hasBlocker
                          ? 'GUARDRAIL BLOCKED'
                          : hasWarn
                              ? 'ADVISORY ACTIVE'
                              : 'SIGNAL LOCKED · READY',
                      style: aeroMonoStyle(
                        fontSize: 10.5,
                        fontWeight: FontWeight.w700,
                        color: hasBlocker
                            ? aero.vfdCrimson
                            : hasWarn
                                ? aero.vfdAmber
                                : aero.vfdEmerald,
                      ),
                    ),
                  ),
                  Text(
                    'v$appVersion',
                    style: aeroMonoStyle(
                      fontSize: 10,
                      color: const Color(0xFF6B8FB0),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: VfdMetricCell(
                      label: 'Final Output',
                      value: '${res.finalW}×${res.finalH}',
                      subvalue: '${res.aspectLabel} · ${res.safeTag}',
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: VfdMetricCell(
                      label: 'AI Canvas (÷128)',
                      value: '${res.flashW}×${res.flashH}',
                      subvalue:
                          'dist ${res.aspectDistortionPct.toStringAsFixed(2)}%',
                      valueColor: aero.accentAqua,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: VfdMetricCell(
                      label: 'Colab Auth',
                      value: auth.isAuthenticated
                          ? (auth.subscriptionTier.isNotEmpty
                              ? auth.subscriptionTier
                              : 'LINKED')
                          : 'OFFLINE',
                      subvalue: auth.displayIdentity,
                      valueColor: auth.isAuthenticated
                          ? aero.vfdEmerald
                          : aero.vfdAmber,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: VfdMetricCell(
                      label: 'Active GPU / Jobs',
                      value: auth.runtimes.isNotEmpty
                          ? auth.runtimes.first.runtimeSpec.accelerator
                          : 'NONE',
                      subvalue: jobs.runningCount > 0
                          ? '${jobs.runningCount} RUNNING'
                          : '${jobs.jobs.length} IN SESSION',
                      valueColor: auth.runtimes.isNotEmpty
                          ? aero.vfdEmerald
                          : aero.vfdCyan,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        Row(
          children: <Widget>[
            Expanded(
              child: AeroDropdown<String>(
                label: 'Preview GPU',
                value: preview.selectedPreviewGpu,
                items: simulatedGpuHardware.keys.toList(),
                itemLabel: (g) =>
                    '$g (${simulatedGpuHardware[g]!.vramGb.round()}GB)',
                onChanged: (g) {
                  ref.read(restoreFormProvider.notifier).updateForm(
                        (s) => s.copyWith(previewGpuOverride: g),
                      );
                },
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: AeroDropdown<String>(
                label: 'Source Aspect',
                value: '${form.previewSrcW}x${form.previewSrcH}',
                items: const <String>[
                  '640x480',
                  '1920x1080',
                  '2390x1000',
                  '1080x1920',
                ],
                itemLabel: (v) => switch (v) {
                  '640x480' => '4:3 DVD (640×480)',
                  '1920x1080' => '16:9 HD (1920×1080)',
                  '2390x1000' => '2.39:1 Scope',
                  '1080x1920' => '9:16 Portrait',
                  _ => v,
                },
                onChanged: (v) {
                  final parts = v.split('x');
                  ref.read(restoreFormProvider.notifier).setPreviewAspect(
                        int.parse(parts[0]),
                        int.parse(parts[1]),
                      );
                },
              ),
            ),
          ],
        ),
        const SizedBox(height: 10),

        VfdSignalWell(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Text(
                '${hw.gpuName} · ${plan.architecture}',
                style: aeroMonoStyle(
                  fontSize: 10.5,
                  fontWeight: FontWeight.w600,
                  color: const Color(0xFFB5D6F2),
                ),
              ),
              const SizedBox(height: 8),
              VfdBarMeter(
                label: 'VRAM PROFILE',
                valueText: '${hw.vramGb.toStringAsFixed(1)} GiB',
                fraction: (hw.vramGb / 96.0).clamp(0.12, 1.0),
                danger: hasBlocker && preview.selectedPreviewGpu == 'T4',
              ),
              const SizedBox(height: 7),
              VfdBarMeter(
                label: 'HOST SYSTEM RAM',
                valueText: '${hw.ramGb.toStringAsFixed(1)} GiB',
                fraction: plan.flashvsr.ramOomRisk
                    ? 0.98
                    : (hw.ramGb / 180.0).clamp(0.12, 1.0),
                danger: plan.flashvsr.ramOomRisk &&
                    preview.resolvedConfig.upscalerEngine == 'flashvsr_plus',
              ),
              const SizedBox(height: 9),
              if (preview.resolvedConfig.upscalerEngine == 'flashvsr_plus')
                Text(
                  'FlashVSR+ · decode=${plan.flashvsr.decodeEvery} · offload=${plan.flashvsr.cacheOffloadMode}'
                  '${plan.flashvsr.serialTinyDecoder ? " · serial_dec" : ""}',
                  style: aeroMonoStyle(fontSize: 10.5, color: aero.vfdCyan),
                )
              else
                Text(
                  'SeedVR2 · batch=${plan.seedvr2.batchSize} · swap=${plan.seedvr2.blocksToSwap}'
                  ' · vae=${plan.seedvr2.vaeDecodeTiled ? "tiled ${plan.seedvr2.vaeTileSize}px" : "untiled"}',
                  style: aeroMonoStyle(fontSize: 10.5, color: aero.accentAqua),
                ),
              const SizedBox(height: 3),
              Text(
                'VFI: ${preview.resolvedConfig.interpMulti == 1 ? "1× Native FPS" : "${preview.resolvedConfig.interpEngine} ${preview.resolvedConfig.interpMulti}× (ds=${plan.gimmVfi.dsFactor})"}'
                ' · Out: ${preview.resolvedConfig.exportFormat}',
                style: aeroMonoStyle(
                  fontSize: 10.2,
                  color: const Color(0xFF8AA8C6),
                ),
              ),
            ],
          ),
        ),

        if (hasBlocker) ...<Widget>[
          const SizedBox(height: 10),
          for (final err in plan.blockingErrors)
            Container(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.all(9),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(4),
                color: aero.vfdCrimson.withValues(alpha: aero.isDark ? 0.22 : 0.14),
                border: Border.all(color: aero.vfdCrimson.withValues(alpha: 0.80)),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  const AeroIcon(AeroGlyph.error, size: 16),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      err,
                      style: aeroUiStyle(
                        fontSize: 11.4,
                        fontWeight: FontWeight.w500,
                        color: aero.textPrimary,
                      ),
                    ),
                  ),
                ],
              ),
            ),
        ],
        if (hasWarn && !hasBlocker) ...<Widget>[
          const SizedBox(height: 10),
          for (final w in plan.warnings)
            Container(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.all(9),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(4),
                color: aero.vfdAmber.withValues(alpha: aero.isDark ? 0.18 : 0.16),
                border: Border.all(color: aero.vfdAmber.withValues(alpha: 0.72)),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  const AeroIcon(AeroGlyph.warning, size: 16),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      w,
                      style: aeroUiStyle(
                        fontSize: 11.4,
                        color: aero.textPrimary,
                      ),
                    ),
                  ),
                ],
              ),
            ),
        ],

        const SizedBox(height: 10),
        VfdSignalWell(
          padding: const EdgeInsets.all(10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(
                'OUTPUT FILE PREVIEW',
                style: aeroMonoStyle(
                  fontSize: 9.5,
                  fontWeight: FontWeight.w700,
                  color: const Color(0xFF6B8FB0),
                ),
              ),
              const SizedBox(height: 3),
              AeroSelectableText(
                preview.outputFilenamePreview,
                style: aeroMonoStyle(fontSize: 11, color: aero.vfdEmerald),
              ),
              const SizedBox(height: 8),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: <Widget>[
                  Text(
                    'SYNCED CLI COMMAND',
                    style: aeroMonoStyle(
                      fontSize: 9.5,
                      fontWeight: FontWeight.w700,
                      color: const Color(0xFF6B8FB0),
                    ),
                  ),
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      MouseRegion(
                        cursor: SystemMouseCursors.click,
                        child: GestureDetector(
                          onTap: () {
                            Clipboard.setData(
                              ClipboardData(text: preview.cliCommand),
                            );
                            ref.read(toastProvider.notifier).show(
                                  'CLI command copied to clipboard.',
                                  level: AeroToastLevel.ok,
                                );
                          },
                          child: Text(
                            'COPY',
                            style: aeroMonoStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.w700,
                              color: aero.vfdCyan,
                            ),
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      MouseRegion(
                        cursor: SystemMouseCursors.click,
                        child: GestureDetector(
                          onTap: () {
                            NativeBridge.instance.shareText(
                              subject: 'MV Restore Deck CLI Command',
                              text: preview.cliCommand,
                            );
                          },
                          child: Text(
                            'SHARE',
                            style: aeroMonoStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.w700,
                              color: aero.accentAqua,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
              const SizedBox(height: 4),
              AeroSelectableText(
                preview.cliCommand,
                style: aeroMonoStyle(
                  fontSize: 10.4,
                  height: 1.38,
                  color: const Color(0xFFCDE9FF),
                ),
              ),
            ],
          ),
        ),
      ],
    );

    if (inSheet) return body;

    return AeroGlassPanel(
      title: 'VFD Signal Monitor',
      subtitle: 'Live canvas math & GPU guardrails',
      glyph: AeroGlyph.vfd,
      elevated: true,
      child: body,
    );
  }
}
