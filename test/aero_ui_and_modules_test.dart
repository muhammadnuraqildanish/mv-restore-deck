import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mv_restore_deck/core/models/pipeline_config.dart';
import 'package:mv_restore_deck/main.dart';
import 'package:mv_restore_deck/state/studio_state.dart';
import 'package:mv_restore_deck/theme/aero_theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues(<String, Object>{});
  });

  test('Aero Obsidian & Aero Crystal strictly enforce useMaterial3: false', () {
    final dark = buildAeroTheme(AeroThemeMode.obsidian, AeroGlassQuality.full);
    final light = buildAeroTheme(AeroThemeMode.crystal, AeroGlassQuality.balanced);
    expect(dark.useMaterial3, isFalse);
    expect(light.useMaterial3, isFalse);
    expect(dark.extension<AeroThemeData>()!.isDark, isTrue);
    expect(light.extension<AeroThemeData>()!.isDark, isFalse);
  });

  testWidgets('Desktop 1440x900 renders 3-zone Aero workbench & live L4 OOM guardrail', (tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final container = ProviderContainer();
    addTearDown(container.dispose);

    // Avoid background animation infinite pump issues by using Low-GPU static mode in widget test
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

    // Switch theme to Aero Crystal
    container.read(deckSettingsProvider.notifier).toggleTheme();
    await tester.pumpAndSettle();
    expect(container.read(deckSettingsProvider).themeMode, AeroThemeMode.crystal);

    // Navigate through all 8 Studio Modules and verify zero exceptions
    for (final mod in StudioModule.values) {
      container.read(activeModuleProvider.notifier).state = mod;
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('Phone 390x844 renders 2-cell VFD strip, sticky Mini-Bar & 5-tab Glass Dock', (tester) async {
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

  testWidgets('Tablet 820x1180 renders collapsible Modules and VFD buttons cleanly', (tester) async {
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
    expect(tester.takeException(), isNull);
  });
}
