import 'dart:async';

import 'package:app_links/app_links.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'core/constants/pipeline_constants.dart';
import 'features/colab/colab_runtimes_screen.dart';
import 'features/jobs/jobs_checkpoints_screen.dart';
import 'features/restore/restore_workbench_screen.dart';
import 'features/shell/aero_deck_shell.dart';
import 'features/tools/tool_dvd_source_screens.dart';
import 'features/tools/tool_mv_compare_audio_screens.dart';
import 'state/native_bridge.dart';
import 'state/studio_state.dart';
import 'theme/aero_theme.dart';
import 'widgets/aero_toast.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // Default v3.1.0 theme is Win7 Aero Crystal Glass (light sky-glass chrome)
  NativeBridge.instance.syncSystemBars(isDark: false);
  runApp(const ProviderScope(child: MvRestoreDeckApp()));
}

class MvRestoreDeckApp extends ConsumerStatefulWidget {
  const MvRestoreDeckApp({super.key});

  @override
  ConsumerState<MvRestoreDeckApp> createState() => _MvRestoreDeckAppState();
}

class _MvRestoreDeckAppState extends ConsumerState<MvRestoreDeckApp> {
  StreamSubscription<Uri>? _deepLinkSub;

  @override
  void initState() {
    super.initState();
    _initDeepLinks();
    _initNativeShortcuts();
  }

  void _initDeepLinks() {
    if (kIsWeb) return;
    try {
      final appLinks = AppLinks();
      _deepLinkSub = appLinks.uriLinkStream.listen(
        (Uri uri) {
          if (uri.scheme == 'mvrestoredeck' && uri.host == 'oauth-done') {
            ref.read(toastProvider.notifier).show(
                  'Returned from Google OAuth — syncing Colab credentials...',
                  level: AeroToastLevel.ok,
                );
            ref.read(authProvider.notifier).init();
          }
        },
        onError: (_) {},
      );
    } catch (_) {}
  }

  void _initNativeShortcuts() {
    NativeBridge.instance.initShortcutListener((String action) {
      switch (action) {
        case 'quick_restore':
          ref.read(activeModuleProvider.notifier).state = StudioModule.restore;
        case 'active_jobs':
          ref.read(activeModuleProvider.notifier).state = StudioModule.jobs;
        case 'stop_all_gpus':
          ref.read(activeModuleProvider.notifier).state = StudioModule.colab;
          ref.read(authProvider.notifier).stopAllRuntimes();
      }
    });
  }

  @override
  void dispose() {
    _deepLinkSub?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final settings = ref.watch(deckSettingsProvider);
    final aero = AeroThemeData.forSettings(
      settings.themeMode,
      settings.glassQuality,
    );

    // 100% Pure `WidgetsApp` — ZERO MaterialApp / ZERO Material Design Framework!
    return AeroThemeScope(
      data: aero,
      child: WidgetsApp(
        title: '$appDisplayName v$appVersion',
        color: aero.accentAzure,
        debugShowCheckedModeBanner: false,
        textStyle: aeroUiStyle(fontSize: 13, color: aero.textPrimary),
        localizationsDelegates: const <LocalizationsDelegate<dynamic>>[
          DefaultWidgetsLocalizations.delegate,
        ],
        supportedLocales: const <Locale>[Locale('en', 'US')],
        pageRouteBuilder: <T>(
          RouteSettings routeSettings,
          WidgetBuilder builder,
        ) {
          return PageRouteBuilder<T>(
            settings: routeSettings,
            pageBuilder: (ctx, _, __) => builder(ctx),
          );
        },
        builder: (context, child) {
          return AeroThemeScope(
            data: aero,
            child: DefaultTextStyle(
              style: aeroUiStyle(fontSize: 13, color: aero.textPrimary),
              child: child ?? const SizedBox.shrink(),
            ),
          );
        },
        home: AeroDeckShell(
          moduleBuilder: (context, module) => switch (module) {
            StudioModule.restore => const RestoreWorkbenchScreen(),
            StudioModule.jobs => const JobsCheckpointsScreen(),
            StudioModule.dvd => const ToolDvdScreen(),
            StudioModule.source => const ToolSourceScreen(),
            StudioModule.mv => const ToolMvCleanupScreen(),
            StudioModule.compare => const ToolCompareScreen(),
            StudioModule.audio => const ToolAudioStudioScreen(),
            StudioModule.colab => const ColabRuntimesScreen(),
          },
        ),
      ),
    );
  }
}
