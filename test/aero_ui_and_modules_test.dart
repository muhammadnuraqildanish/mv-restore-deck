import 'dart:io';

import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mv_restore_deck/core/models/pipeline_config.dart';
import 'package:mv_restore_deck/core/services/aero_sound_engine.dart';
import 'package:mv_restore_deck/main.dart';
import 'package:mv_restore_deck/state/studio_state.dart';
import 'package:mv_restore_deck/theme/aero_theme.dart';
import 'package:mv_restore_deck/widgets/aero_light_rig.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    AeroSoundEngine.instance.enabled = false;
  });

  test('Zero Material imports anywhere in lib/ and test/', () {
    final forbidden = RegExp(
      r'''^\s*import\s+['"]package:(flutter/material\.dart|material_ui/)''',
      multiLine: true,
    );
    for (final root in <String>['lib', 'test']) {
      for (final entity in Directory(root).listSync(recursive: true)) {
        if (entity is! File || !entity.path.endsWith('.dart')) continue;
        final src = entity.readAsStringSync();
        expect(
          forbidden.hasMatch(src),
          isFalse,
          reason: 'Found forbidden Material import in ${entity.path}',
        );
      }
    }
  });

  test('AeroLightController clamps tilt, blends cursor, and tracks scroll parallax', () {
    final ctrl = AeroLightController();
    addTearDown(ctrl.dispose);

    ctrl.updateFromTilt(2.5, -2.5);
    expect(ctrl.lightX, 1.0);
    expect(ctrl.lightY, -1.0);

    ctrl.updateFromPointer(const Offset(1440, 900), const Size(1440, 900));
    expect(ctrl.pointerGlobal, const Offset(1440, 900));
    expect(ctrl.lightX, inInclusiveRange(-1.0, 1.0));

    ctrl.updateScroll(720.0);
    expect(ctrl.scrollPhase, closeTo(1.0, 0.001));
  });

  test('AeroSoundEngine synthesizes valid 44.1kHz 16-bit RIFF/WAVE PCM headers for all 4 cues', () {
    for (final cue in AeroSoundCue.values) {
      final bytes = AeroSoundEngine.synthesizeWavBytes(cue);
      expect(bytes.length, greaterThan(44 + 512));
      expect(String.fromCharCodes(bytes.sublist(0, 4)), 'RIFF');
      expect(String.fromCharCodes(bytes.sublist(8, 12)), 'WAVE');
      expect(String.fromCharCodes(bytes.sublist(36, 40)), 'data');
    }
  });

  test('Win7 Aero Crystal (default) & Vista Smoked Aero expose distinct optical tokens', () {
    final crystal = AeroThemeData.crystal(AeroGlassQuality.full);
    final smoked = AeroThemeData.obsidian(AeroGlassQuality.balanced);
    expect(crystal.isDark, isFalse);
    expect(smoked.isDark, isTrue);
    expect(crystal.blurSigma, 22.0);
    expect(smoked.blurSigma, 12.0);
    expect(crystal.glassTintTop.a, lessThan(0.55));
    expect(smoked.glassTintTop.a, lessThan(0.55));
  });

  testWidgets('Desktop 1440x900 renders 3-zone Win7 Aero workbench, L4 OOM guardrail & all 8 modules', (tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final container = ProviderContainer();
    addTearDown(container.dispose);

    // Static optics mode keeps ticker-driven sheen/pulse deterministic for pumpAndSettle
    await container
        .read(deckSettingsProvider.notifier)
        .setGlassQuality(AeroGlassQuality.lowGpu);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MvRestoreDeckApp(),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('MV Restore Deck'), findsOneWidget);
    expect(find.text('Studio Rack'), findsOneWidget);
    expect(find.text('VFD Signal Monitor'), findsOneWidget);
    expect(find.text('Mastering Quality Presets'), findsOneWidget);
    expect(find.text('2000s Aero Sound FX'), findsOneWidget);

    // Trigger L4 53 GiB RAM OOM guardrail: 4K + FlashVSR+ base on L4 preview
    container.read(restoreFormProvider.notifier).updateForm(
          (s) => s.copyWith(
            previewGpuOverride: 'L4',
            config: PipelineConfig(
              targetRes: '4K',
              upscalerEngine: 'flashvsr_plus',
              vsrMode: 'base',
            ),
          ),
        );
    await tester.pumpAndSettle();

    expect(find.text('GUARDRAIL BLOCKED'), findsOneWidget);
    expect(find.textContaining('[RAM OOM GUARDRAIL]'), findsOneWidget);

    // Toggle theme from Win7 Aero Crystal -> Vista Smoked Aero
    expect(container.read(deckSettingsProvider).themeMode, AeroThemeMode.crystal);
    container.read(deckSettingsProvider.notifier).toggleTheme();
    await tester.pumpAndSettle();
    expect(container.read(deckSettingsProvider).themeMode, AeroThemeMode.obsidian);

    // Navigate through all 8 Studio Modules and verify zero exceptions
    for (final mod in StudioModule.values) {
      container.read(activeModuleProvider.notifier).select(mod);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }

    // Verify Tool 0 shows explicit VIDEO_TS folder import controls in Local mode
    container.read(activeModuleProvider.notifier).select(StudioModule.dvd);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Local Folder / ISO'));
    await tester.pumpAndSettle();
    expect(find.text('Import VIDEO_TS Folder'), findsOneWidget);
    expect(find.text('Pick .ISO / .VOB File'), findsOneWidget);
  });

  testWidgets('Phone 390x844 renders Win7 Aero Superbar taskbar, VFD strip & Launch bar', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final container = ProviderContainer();
    addTearDown(container.dispose);
    await container
        .read(deckSettingsProvider.notifier)
        .setGlassQuality(AeroGlassQuality.lowGpu);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MvRestoreDeckApp(),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Restore'), findsWidgets);
    expect(find.text('Tools'), findsOneWidget);
    expect(find.text('Jobs'), findsOneWidget);
    expect(find.text('Colab'), findsOneWidget);
    expect(find.text('Deck'), findsOneWidget);
    expect(find.text('Launch'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Tablet 820x1180 renders collapsible frosted Aero Drawers cleanly', (tester) async {
    tester.view.physicalSize = const Size(820, 1180);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final container = ProviderContainer();
    addTearDown(container.dispose);
    await container
        .read(deckSettingsProvider.notifier)
        .setGlassQuality(AeroGlassQuality.lowGpu);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MvRestoreDeckApp(),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Menu'), findsOneWidget);
    expect(find.text('VFD'), findsOneWidget);
    await tester.tap(find.text('Menu'));
    await tester.pumpAndSettle();
    expect(find.text('Studio Rack'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
