import 'dart:io';

import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mv_restore_deck/core/models/pipeline_config.dart';
import 'package:mv_restore_deck/main.dart';
import 'package:mv_restore_deck/state/studio_state.dart';
import 'package:mv_restore_deck/theme/aero_theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues(<String, Object>{});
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

  test('Win7 Aero Crystal (default) & Vista Smoked Aero expose distinct optical tokens', () {
    final crystal = AeroThemeData.crystal(AeroGlassQuality.full);
    final smoked = AeroThemeData.obsidian(AeroGlassQuality.balanced);
    expect(crystal.isDark, isFalse);
    expect(smoked.isDark, isTrue);
    expect(crystal.blurSigma, 22.0);
    expect(smoked.blurSigma, 12.0);
    // Ensure translucent outer glass frame is genuinely see-through (<55% opacity)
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

    // Use static wallpaper in widget test so pumpAndSettle finishes cleanly
    await container.read(deckSettingsProvider.notifier).setGlassQuality(AeroGlassQuality.lowGpu);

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
      container.read(activeModuleProvider.notifier).state = mod;
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }

    // Verify Tool 0 shows explicit VIDEO_TS folder import controls in Local mode
    container.read(activeModuleProvider.notifier).state = StudioModule.dvd;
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
    await container.read(deckSettingsProvider.notifier).setGlassQuality(AeroGlassQuality.lowGpu);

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
    await container.read(deckSettingsProvider.notifier).setGlassQuality(AeroGlassQuality.lowGpu);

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
