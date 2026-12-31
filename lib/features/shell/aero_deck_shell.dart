import 'dart:io';
import 'dart:ui';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path/path.dart' as p;

import '../../core/constants/pipeline_constants.dart';
import '../../core/domain/dvd_folder_resolver.dart';
import '../../core/services/aero_sound_engine.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_ambient_canvas.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_icons.dart';
import '../../widgets/aero_light_rig.dart';
import '../../widgets/aero_overlays.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/vfd_signal_well.dart';
import '../monitor/vfd_signal_monitor.dart';

/// 100% Pure-Widgets 4-Breakpoint Real-Time Optical Windows 7 Aero Glass Shell
/// (ZERO Material Framework, unified 3D virtual light rig, Z-depth layering,
/// desktop_drop 0.9.2, and optional 2000s Aero crystal glass sound cues).
class AeroDeckShell extends ConsumerStatefulWidget {
  const AeroDeckShell({
    super.key,
    required this.moduleBuilder,
  });

  final Widget Function(BuildContext context, StudioModule module) moduleBuilder;

  @override
  ConsumerState<AeroDeckShell> createState() => _AeroDeckShellState();
}

class _AeroDeckShellState extends ConsumerState<AeroDeckShell> {
  bool _draggingFile = false;

  void _selectModule(StudioModule mod) {
    HapticFeedback.selectionClick();
    AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
    ref.read(activeModuleProvider.notifier).select(mod);
  }

  void _handleDroppedPaths(List<String> paths) {
    if (paths.isEmpty) return;
    final first = paths.first;
    final isDir = Directory(first).existsSync();
    final lower = first.toLowerCase();
    final isDvdDisc = isDir ||
        lower.endsWith('.iso') ||
        lower.endsWith('.img') ||
        p.basename(lower) == 'video_ts.ifo';

    if (isDvdDisc) {
      final info = inspectLocalDvdPath(first);
      final targetPath = info?.resolvedDir.path ?? first;
      ref.read(droppedDvdSourceProvider.notifier).setPath(targetPath);
      ref.read(activeModuleProvider.notifier).select(StudioModule.dvd);
      AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
      ref.read(toastProvider.notifier).show(
            info != null
                ? 'Imported ${info.summaryLine} into Tool 0 (DVD Ripper).'
                : 'Loaded DVD source "${p.basename(first)}" into Tool 0 (DVD Ripper).',
            level: AeroToastLevel.ok,
          );
      return;
    }

    final joined = paths.join(', ');
    ref.read(restoreFormProvider.notifier).updateForm(
          (s) => s.copyWith(
            storageMode: 'local',
            config: s.config.copyWith(inputVideo: joined),
          ),
        );
    AeroSoundEngine.instance.play(AeroSoundCue.click);
    ref.read(toastProvider.notifier).show(
          'Loaded ${paths.length} dropped file(s) in Local mode.',
          level: AeroToastLevel.ok,
        );
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final settings = ref.watch(deckSettingsProvider);
    final activeModule = ref.watch(activeModuleProvider);
    final toasts = ref.watch(toastProvider);

    return AeroLightRigHost(
      child: LayoutBuilder(
        builder: (context, constraints) {
          final deviceClass =
              resolveDeviceClass(constraints.maxWidth, settings.layoutMode);
          final isDesktopOrUltra = deviceClass == DeckDeviceClass.desktop ||
              deviceClass == DeckDeviceClass.ultrawide;
          final isPhone = deviceClass == DeckDeviceClass.phone;
          final isTablet = deviceClass == DeckDeviceClass.tablet;

          Widget shell = AeroAmbientCanvas(
            child: SafeArea(
              bottom: false,
              child: Stack(
                children: <Widget>[
                  Column(
                    children: <Widget>[
                      _AeroTopHeader(
                        deviceClass: deviceClass,
                        onOpenDrawer: isTablet
                            ? () => _showTabletNavDrawer(context, activeModule)
                            : null,
                        onOpenVfd: isTablet
                            ? () => _showTabletVfdDrawer(context)
                            : isPhone
                                ? () => _showVfdBottomSheet(context)
                                : null,
                      ),
                      if (isPhone)
                        _PhoneVfdTelemetryStrip(
                          onTap: () => _showVfdBottomSheet(context),
                        ),
                      Expanded(
                        child: isDesktopOrUltra
                            ? _buildDesktopThreeZone(
                                context,
                                activeModule,
                                ultrawide:
                                    deviceClass == DeckDeviceClass.ultrawide,
                              )
                            : Padding(
                                padding: EdgeInsets.fromLTRB(
                                  isPhone ? 8 : 12,
                                  7,
                                  isPhone ? 8 : 12,
                                  0,
                                ),
                                child: AnimatedSwitcher(
                                  duration: const Duration(milliseconds: 180),
                                  switchInCurve: Curves.easeOutCubic,
                                  child: KeyedSubtree(
                                    key: ValueKey<StudioModule>(activeModule),
                                    child: widget.moduleBuilder(
                                      context,
                                      activeModule,
                                    ),
                                  ),
                                ),
                              ),
                      ),
                      if (isPhone && activeModule == StudioModule.restore)
                        _PhoneStickyVfdMiniBar(
                          onInspect: () => _showVfdBottomSheet(context),
                        ),
                      if (isPhone)
                        _Windows7AeroTaskbar(
                          active: activeModule,
                          onSelectModule: _selectModule,
                          onOpenTools: () => _showToolsSheet(context),
                          onOpenDeck: () => _showDeckSettingsSheet(context),
                        ),
                    ],
                  ),
                  if (_draggingFile)
                    Positioned.fill(
                      child: IgnorePointer(
                        child: Container(
                          color: aero.accentAzure.withValues(alpha: 0.22),
                          alignment: Alignment.center,
                          child: AeroGlassPanel(
                            depth: AeroGlassDepth.floating,
                            title: 'Drop Media or VIDEO_TS Folder',
                            glyph: AeroGlyph.folderVideoTs,
                            padding: const EdgeInsets.symmetric(
                              horizontal: 24,
                              vertical: 16,
                            ),
                            child: Text(
                              'Drop video files into Restore Workbench, or drop a VIDEO_TS folder / .ISO straight into Tool 0.',
                              style: aeroUiStyle(
                                fontSize: 13.5,
                                fontWeight: FontWeight.w600,
                                color: aero.textPrimary,
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  AeroToastOverlay(
                    toasts: toasts,
                    onDismiss: (id) =>
                        ref.read(toastProvider.notifier).dismiss(id),
                  ),
                ],
              ),
            ),
          );

          final isDesktopOs = !kIsWeb &&
              (Platform.isWindows || Platform.isMacOS || Platform.isLinux);
          if (isDesktopOs) {
            shell = DropTarget(
              onDragEntered: (_) => setState(() => _draggingFile = true),
              onDragExited: (_) => setState(() => _draggingFile = false),
              onDragDone: (DropDoneDetails details) {
                setState(() => _draggingFile = false);
                _handleDroppedPaths(
                  details.files
                      .map((f) => f.path)
                      .where((pth) => pth.isNotEmpty)
                      .toList(),
                );
              },
              child: CallbackShortcuts(
                bindings: <ShortcutActivator, VoidCallback>{
                  for (final mod in StudioModule.values)
                    SingleActivator(
                      LogicalKeyboardKey(
                        LogicalKeyboardKey.digit1.keyId +
                            (mod.shortcutIndex - 1),
                      ),
                      alt: true,
                    ): () => _selectModule(mod),
                },
                child: Focus(autofocus: true, child: shell),
              ),
            );
          }

          return PopScope(
            canPop: activeModule == StudioModule.restore,
            onPopInvokedWithResult: (didPop, _) {
              if (!didPop && activeModule != StudioModule.restore) {
                _selectModule(StudioModule.restore);
              }
            },
            child: shell,
          );
        },
      ),
    );
  }

  Widget _buildDesktopThreeZone(
    BuildContext context,
    StudioModule activeModule, {
    required bool ultrawide,
  }) {
    final railWidth = ultrawide ? 272.0 : 248.0;
    final monitorWidth = ultrawide ? 388.0 : 344.0;
    return Padding(
      padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          SizedBox(
            width: railWidth,
            child: _RackNavRail(
              active: activeModule,
              onSelect: _selectModule,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: AnimatedSwitcher(
              duration: const Duration(milliseconds: 180),
              child: KeyedSubtree(
                key: ValueKey<StudioModule>(activeModule),
                child: widget.moduleBuilder(context, activeModule),
              ),
            ),
          ),
          const SizedBox(width: 10),
          SizedBox(
            width: monitorWidth,
            child: const SingleChildScrollView(
              child: VfdSignalMonitor(),
            ),
          ),
        ],
      ),
    );
  }

  void _showTabletNavDrawer(BuildContext context, StudioModule active) {
    AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
    showAeroSideDrawer<void>(
      context,
      fromRight: false,
      width: 286,
      builder: (ctx) => _RackNavRail(
        active: active,
        floating: true,
        onSelect: (m) {
          Navigator.of(ctx).pop();
          _selectModule(m);
        },
      ),
    );
  }

  void _showTabletVfdDrawer(BuildContext context) {
    AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
    showAeroSideDrawer<void>(
      context,
      fromRight: true,
      width: 360,
      builder: (ctx) => const SingleChildScrollView(child: VfdSignalMonitor()),
    );
  }

  void _showVfdBottomSheet(BuildContext context) {
    AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
    final maxH = MediaQuery.sizeOf(context).height * 0.80;
    showAeroBottomSheet<void>(
      context,
      builder: (ctx) => ConstrainedBox(
        constraints: BoxConstraints(maxHeight: maxH, maxWidth: 600),
        child: AeroGlassPanel(
          title: 'VFD Signal Monitor',
          subtitle: 'Live canvas math, VRAM/RAM & CLI',
          glyph: AeroGlyph.vfd,
          depth: AeroGlassDepth.floating,
          expandChild: true,
          trailing: AeroGelButton(
            label: 'Close',
            glyph: AeroGlyph.close,
            variant: AeroButtonVariant.glass,
            compact: true,
            onPressed: () => Navigator.of(ctx).pop(),
          ),
          child: const SingleChildScrollView(
            child: VfdSignalMonitor(inSheet: true),
          ),
        ),
      ),
    );
  }

  void _showToolsSheet(BuildContext context) {
    AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
    final tools = StudioModule.values.where((m) => m.isToolModule).toList();
    showAeroBottomSheet<void>(
      context,
      builder: (ctx) => ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 540),
        child: AeroGlassPanel(
          title: 'Studio Tools (0–4)',
          subtitle: 'DVD Ripper, Source Fix, MV Cleanup, Compare & Audio Studio',
          glyph: AeroGlyph.tools,
          depth: AeroGlassDepth.floating,
          trailing: AeroGelButton(
            label: 'Close',
            glyph: AeroGlyph.close,
            variant: AeroButtonVariant.glass,
            compact: true,
            onPressed: () => Navigator.of(ctx).pop(),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: tools.map((m) {
              return Padding(
                padding: const EdgeInsets.only(bottom: 7),
                child: AeroGelButton(
                  label: '${m.title} — ${m.subtitle}',
                  glyph: m.glyph,
                  expand: true,
                  onPressed: () {
                    Navigator.of(ctx).pop();
                    _selectModule(m);
                  },
                ),
              );
            }).toList(),
          ),
        ),
      ),
    );
  }

  void _showDeckSettingsSheet(BuildContext context) {
    AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
    showAeroBottomSheet<void>(
      context,
      builder: (ctx) => ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 520),
        child: Consumer(
          builder: (ctx, ref, _) {
            final settings = ref.watch(deckSettingsProvider);
            final auth = ref.watch(authProvider);
            return AeroGlassPanel(
              title: 'Aero Deck Appearance & Optics',
              subtitle: 'Real-Time GPU Glass, 2000s Aero Audio & GPU Safety',
              glyph: AeroGlyph.orbLogo,
              depth: AeroGlassDepth.floating,
              trailing: AeroGelButton(
                label: 'Close',
                glyph: AeroGlyph.close,
                variant: AeroButtonVariant.glass,
                compact: true,
                onPressed: () => Navigator.of(ctx).pop(),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  AeroSegmentedControl<AeroThemeMode>(
                    selected: settings.themeMode,
                    segments: const <({
                      AeroThemeMode value,
                      String label,
                      AeroGlyph? glyph,
                    })>[
                      (
                        value: AeroThemeMode.crystal,
                        label: 'Win7 Aero Glass',
                        glyph: AeroGlyph.sun,
                      ),
                      (
                        value: AeroThemeMode.obsidian,
                        label: 'Vista Smoked',
                        glyph: AeroGlyph.moon,
                      ),
                    ],
                    onChanged: (m) =>
                        ref.read(deckSettingsProvider.notifier).setThemeMode(m),
                  ),
                  const SizedBox(height: 11),
                  AeroDropdown<AeroGlassQuality>(
                    label: 'Aero DWM Glass Optics',
                    value: settings.glassQuality,
                    items: AeroGlassQuality.values,
                    itemLabel: (q) => q.label,
                    onChanged: (q) => ref
                        .read(deckSettingsProvider.notifier)
                        .setGlassQuality(q),
                  ),
                  const SizedBox(height: 10),
                  AeroDropdown<DeckLayoutMode>(
                    label: 'Responsive Layout Mode',
                    value: settings.layoutMode,
                    items: DeckLayoutMode.values,
                    itemLabel: (l) => l.label,
                    onChanged: (l) =>
                        ref.read(deckSettingsProvider.notifier).setLayoutMode(l),
                  ),
                  const SizedBox(height: 8),
                  AeroDeckSwitch(
                    label: '2000s Aero Glass Sound Effects',
                    subtitle: 'Crisp crystal click, switch & completion chime cues',
                    value: settings.soundEffectsEnabled,
                    onChanged: (v) => ref
                        .read(deckSettingsProvider.notifier)
                        .setSoundEffectsEnabled(v),
                  ),
                  const SizedBox(height: 11),
                  AeroGelButton(
                    label: auth.runtimes.isEmpty
                        ? 'Stop All GPUs (0 Active)'
                        : 'STOP ALL GPUs (${auth.runtimes.length} ACTIVE)',
                    glyph: AeroGlyph.power,
                    variant: AeroButtonVariant.danger,
                    expand: true,
                    busy: auth.busy,
                    onPressed: () {
                      Navigator.of(ctx).pop();
                      ref.read(authProvider.notifier).stopAllRuntimes();
                    },
                  ),
                ],
              ),
            );
          },
        ),
      ),
    );
  }
}

/// Authentic Pure Translucent Windows 7 DWM Glass Top Chrome Strip.
class _AeroTopHeader extends ConsumerWidget {
  const _AeroTopHeader({
    required this.deviceClass,
    this.onOpenDrawer,
    this.onOpenVfd,
  });

  final DeckDeviceClass deviceClass;
  final VoidCallback? onOpenDrawer;
  final VoidCallback? onOpenVfd;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final aero = AeroThemeData.of(context);
    final settings = ref.watch(deckSettingsProvider);
    final auth = ref.watch(authProvider);
    final jobs = ref.watch(jobsProvider);
    final isPhone = deviceClass == DeckDeviceClass.phone;
    final isTablet = deviceClass == DeckDeviceClass.tablet;

    final captionHalo = aero.isDark
        ? <Shadow>[
            Shadow(
              color: aero.captionGlow,
              blurRadius: 6,
              offset: const Offset(0, 1),
            ),
          ]
        : <Shadow>[
            Shadow(color: aero.captionGlow, blurRadius: 11),
            Shadow(color: aero.captionGlow, blurRadius: 4),
          ];

    return Padding(
      padding: EdgeInsets.fromLTRB(isPhone ? 8 : 10, 6, isPhone ? 8 : 10, 0),
      child: AeroGlassPanel(
        pureGlass: true,
        borderRadius: 8,
        depth: AeroGlassDepth.elevated,
        padding: EdgeInsets.symmetric(
          horizontal: isPhone ? 9 : 11,
          vertical: isPhone ? 6 : 7,
        ),
        child: Row(
          children: <Widget>[
            if (onOpenDrawer != null) ...<Widget>[
              AeroGelButton(
                label: 'Menu',
                glyph: AeroGlyph.menu,
                variant: AeroButtonVariant.glass,
                compact: true,
                onPressed: onOpenDrawer,
              ),
              const SizedBox(width: 7),
            ],
            AeroIcon(AeroGlyph.orbLogo, size: isPhone ? 24 : 26),
            const SizedBox(width: 8),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  Row(
                    children: <Widget>[
                      Flexible(
                        child: Text(
                          appDisplayName,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: aeroUiStyle(
                            fontSize: isPhone || isTablet ? 13.5 : 14.5,
                            fontWeight: FontWeight.w800,
                            letterSpacing: -0.2,
                            color: aero.captionText,
                            shadows: captionHalo,
                          ),
                        ),
                      ),
                      const SizedBox(width: 6),
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 1.5,
                        ),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(3.5),
                          color: aero.isDark
                              ? const Color(0x55081B30)
                              : const Color(0x88FFFFFF),
                          border: Border.all(
                            color: aero.isDark
                                ? const Color(0x7776C6F7)
                                : const Color(0x99266299),
                            width: 0.9,
                          ),
                        ),
                        child: Text(
                          'v$appVersion',
                          style: aeroMonoStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.w700,
                            color: aero.captionText,
                          ),
                        ),
                      ),
                    ],
                  ),
                  if (!isPhone && !isTablet)
                    Text(
                      'Optical Windows 7 Aero Glass Deck · Live Impeller Refraction · Colab API v1beta',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: aeroUiStyle(
                        fontSize: 10.6,
                        fontWeight: FontWeight.w500,
                        color: aero.captionText.withValues(alpha: 0.84),
                        shadows: captionHalo,
                      ),
                    ),
                ],
              ),
            ),
            if (!isPhone) ...<Widget>[
              AeroStatusLed(
                color: auth.isAuthenticated
                    ? AeroLedColor.green
                    : AeroLedColor.amber,
                pulse: jobs.runningCount > 0 || auth.runtimes.isNotEmpty,
                label: isTablet
                    ? null
                    : (auth.isAuthenticated ? 'API LINKED' : 'AUTH NEEDED'),
              ),
              SizedBox(width: isTablet ? 8 : 10),
              AeroGelButton(
                key: const ValueKey<String>('btn_theme_toggle'),
                label: settings.themeMode == AeroThemeMode.crystal
                    ? (isTablet ? 'Smoked' : 'Vista Smoked')
                    : (isTablet ? 'Win7 Glass' : 'Win7 Aero Glass'),
                glyph: settings.themeMode == AeroThemeMode.crystal
                    ? AeroGlyph.moon
                    : AeroGlyph.sun,
                variant: AeroButtonVariant.glass,
                compact: true,
                onPressed: () =>
                    ref.read(deckSettingsProvider.notifier).toggleTheme(),
              ),
              const SizedBox(width: 6),
              AeroGelButton(
                key: const ValueKey<String>('btn_stop_all'),
                label: isTablet
                    ? 'Stop All'
                    : (auth.runtimes.isEmpty
                        ? 'Stop All GPUs'
                        : 'Stop All (${auth.runtimes.length})'),
                glyph: AeroGlyph.power,
                variant: AeroButtonVariant.danger,
                compact: true,
                busy: auth.busy,
                onPressed: () =>
                    ref.read(authProvider.notifier).stopAllRuntimes(),
              ),
            ],
            if (onOpenVfd != null) ...<Widget>[
              const SizedBox(width: 6),
              AeroGelButton(
                key: const ValueKey<String>('btn_vfd'),
                label: 'VFD',
                glyph: AeroGlyph.vfd,
                variant: AeroButtonVariant.glass,
                compact: true,
                onPressed: onOpenVfd,
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _RackNavRail extends ConsumerWidget {
  const _RackNavRail({
    required this.active,
    required this.onSelect,
    this.floating = false,
  });

  final StudioModule active;
  final ValueChanged<StudioModule> onSelect;
  final bool floating;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final aero = AeroThemeData.of(context);
    final jobs = ref.watch(jobsProvider);
    final auth = ref.watch(authProvider);
    final settings = ref.watch(deckSettingsProvider);

    return AeroGlassPanel(
      title: 'Studio Rack',
      subtitle: '8 Mastering Modules',
      glyph: AeroGlyph.orbLogo,
      depth: floating ? AeroGlassDepth.floating : AeroGlassDepth.elevated,
      expandChild: true,
      padding: const EdgeInsets.all(8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Expanded(
            child: ListView.separated(
              padding: EdgeInsets.zero,
              itemCount: StudioModule.values.length,
              separatorBuilder: (_, _) => const SizedBox(height: 3),
              itemBuilder: (context, idx) {
                final mod = StudioModule.values[idx];
                final selected = mod == active;
                AeroLedColor led = AeroLedColor.off;
                var pulseLed = false;
                if (mod == StudioModule.jobs && jobs.runningCount > 0) {
                  led = AeroLedColor.amber;
                  pulseLed = true;
                } else if (mod == StudioModule.colab) {
                  led = auth.isAuthenticated
                      ? AeroLedColor.green
                      : AeroLedColor.amber;
                  pulseLed = auth.runtimes.isNotEmpty;
                } else if (selected) {
                  led = AeroLedColor.cyan;
                }

                return MouseRegion(
                  cursor: SystemMouseCursors.click,
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () => onSelect(mod),
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 8,
                        vertical: 7.5,
                      ),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(4),
                        gradient: selected
                            ? LinearGradient(
                                begin: Alignment.topCenter,
                                end: Alignment.bottomCenter,
                                stops: const <double>[0.0, 0.48, 0.50, 1.0],
                                colors: aero.isDark
                                    ? const <Color>[
                                        Color(0x993598E6),
                                        Color(0x881B6FBF),
                                        Color(0x8811579E),
                                        Color(0x991E79CF),
                                      ]
                                    : const <Color>[
                                        Color(0xFFEAF6FE),
                                        Color(0xFFD0EAFC),
                                        Color(0xFFB7DFFA),
                                        Color(0xFFD7EEFE),
                                      ],
                              )
                            : null,
                        border: Border.all(
                          color: selected
                              ? aero.selectionBorder
                              : const Color(0x00000000),
                          width: 1.0,
                        ),
                      ),
                      child: Row(
                        children: <Widget>[
                          AeroIcon(mod.glyph, size: 17),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              mainAxisSize: MainAxisSize.min,
                              children: <Widget>[
                                Text(
                                  mod.title,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: aeroUiStyle(
                                    fontSize: 12.2,
                                    fontWeight: selected
                                        ? FontWeight.w700
                                        : FontWeight.w600,
                                    color: aero.textPrimary,
                                  ),
                                ),
                                Text(
                                  mod.subtitle,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: aeroUiStyle(
                                    fontSize: 10.0,
                                    fontWeight: FontWeight.w400,
                                    color: aero.textMuted,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(width: 5),
                          if (mod == StudioModule.jobs && jobs.jobs.isNotEmpty)
                            Padding(
                              padding: const EdgeInsets.only(right: 5),
                              child: AeroBadge(
                                text:
                                    '${jobs.runningCount > 0 ? jobs.runningCount : jobs.jobs.length}',
                                mono: true,
                                color: jobs.runningCount > 0
                                    ? aero.vfdAmber
                                    : aero.accentAzure,
                              ),
                            ),
                          AeroStatusLed(color: led, size: 8, pulse: pulseLed),
                        ],
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
          const AeroDivider(height: 12),
          AeroDropdown<AeroGlassQuality>(
            label: 'Glass Optics',
            value: settings.glassQuality,
            items: AeroGlassQuality.values,
            itemLabel: (q) => q.label,
            onChanged: (q) =>
                ref.read(deckSettingsProvider.notifier).setGlassQuality(q),
          ),
          const SizedBox(height: 6),
          AeroDropdown<DeckLayoutMode>(
            label: 'Layout Mode',
            value: settings.layoutMode,
            items: DeckLayoutMode.values,
            itemLabel: (l) => l.label,
            onChanged: (l) =>
                ref.read(deckSettingsProvider.notifier).setLayoutMode(l),
          ),
          const SizedBox(height: 4),
          AeroDeckSwitch(
            label: '2000s Aero Sound FX',
            value: settings.soundEffectsEnabled,
            onChanged: (v) => ref
                .read(deckSettingsProvider.notifier)
                .setSoundEffectsEnabled(v),
          ),
          const SizedBox(height: 4),
          Text(
            'Alt+1..8 · Drop video or VIDEO_TS folder',
            style: aeroMonoStyle(fontSize: 9.6, color: aero.textMuted),
          ),
        ],
      ),
    );
  }
}

class _PhoneVfdTelemetryStrip extends ConsumerWidget {
  const _PhoneVfdTelemetryStrip({required this.onTap});
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final preview = ref.watch(livePlanPreviewProvider);
    final aero = AeroThemeData.of(context);
    final hasBlock = preview.gpuPlan.blockingErrors.isNotEmpty;

    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 6, 8, 0),
      child: GestureDetector(
        onTap: onTap,
        child: VfdSignalWell(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6.5),
          accentColor: hasBlock ? aero.vfdCrimson : aero.vfdBevelOuter,
          child: Row(
            children: <Widget>[
              Expanded(
                child: VfdMetricCell(
                  label: 'Target -> Canvas',
                  value:
                      '${preview.resolution.finalW}×${preview.resolution.finalH}',
                  subvalue:
                      'AI ${preview.resolution.flashW}×${preview.resolution.flashH}',
                ),
              ),
              Container(
                width: 1,
                height: 30,
                margin: const EdgeInsets.symmetric(horizontal: 8),
                color: aero.vfdBevelInner,
              ),
              Expanded(
                child: VfdMetricCell(
                  label: 'Guardrail (${preview.selectedPreviewGpu})',
                  value: hasBlock ? 'BLOCKED' : 'SAFE · READY',
                  valueColor: hasBlock ? aero.vfdCrimson : aero.vfdEmerald,
                  subvalue:
                      preview.resolvedConfig.upscalerEngine == 'flashvsr_plus'
                          ? 'FlashVSR+ ${preview.resolvedConfig.vsrMode}'
                          : 'SeedVR2',
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _PhoneStickyVfdMiniBar extends ConsumerWidget {
  const _PhoneStickyVfdMiniBar({required this.onInspect});
  final VoidCallback onInspect;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final aero = AeroThemeData.of(context);
    final preview = ref.watch(livePlanPreviewProvider);
    final blocked = preview.gpuPlan.blockingErrors.isNotEmpty;

    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 4, 8, 5),
      child: AeroGlassPanel(
        pureGlass: true,
        depth: AeroGlassDepth.elevated,
        borderRadius: 6,
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5.5),
        child: Row(
          children: <Widget>[
            AeroStatusLed(
              color: blocked ? AeroLedColor.red : AeroLedColor.green,
              size: 8.5,
              pulse: blocked,
            ),
            const SizedBox(width: 7),
            Expanded(
              child: GestureDetector(
                onTap: onInspect,
                child: Text(
                  preview.outputFilenamePreview,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: aeroMonoStyle(
                    fontSize: 10.6,
                    fontWeight: FontWeight.w600,
                    color: aero.captionText,
                  ),
                ),
              ),
            ),
            const SizedBox(width: 7),
            AeroGelButton(
              label: blocked ? 'Blocked' : 'Launch',
              glyph: blocked ? AeroGlyph.error : AeroGlyph.bolt,
              variant:
                  blocked ? AeroButtonVariant.danger : AeroButtonVariant.primary,
              compact: true,
              onPressed: blocked
                  ? onInspect
                  : () => ref.read(jobsProvider.notifier).startRestoreJob(),
            ),
          ],
        ),
      ),
    );
  }
}

/// Iconic Windows 7 Aero Glass Superbar (Floating Z-Depth Glass Layer) for Phone:
/// Synced live with [AeroLightRigScope] so tilting your phone shifts the glass
/// specular glare across the taskbar & Frutiger Aero Start Orb!
class _Windows7AeroTaskbar extends ConsumerWidget {
  const _Windows7AeroTaskbar({
    required this.active,
    required this.onSelectModule,
    required this.onOpenTools,
    required this.onOpenDeck,
  });

  final StudioModule active;
  final ValueChanged<StudioModule> onSelectModule;
  final VoidCallback onOpenTools;
  final VoidCallback onOpenDeck;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final aero = AeroThemeData.of(context);
    final light = AeroLightRigScope.maybeOf(context);
    final jobs = ref.watch(jobsProvider);
    final auth = ref.watch(authProvider);
    final bottomInset = MediaQuery.paddingOf(context).bottom;
    final sigma = (aero.blurSigma * AeroGlassDepth.floating.blurMultiplier)
        .clamp(0.0, 34.0);
    final lightX = light?.lightX ?? -0.22;

    return ClipRect(
      child: Stack(
        children: <Widget>[
          if (sigma > 0)
            Positioned.fill(
              child: BackdropFilter(
                filter: ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
                child: const SizedBox.expand(),
              ),
            ),
          Container(
            padding: EdgeInsets.fromLTRB(6, 5, 6, 5 + bottomInset),
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment(lightX * 0.4, -1.0),
                end: Alignment(-lightX * 0.4, 1.0),
                stops: const <double>[0.0, 0.44, 0.46, 1.0],
                colors: <Color>[
                  aero.taskbarTop,
                  aero.taskbarTop
                      .withValues(alpha: (aero.taskbarTop.a * 0.90).clamp(0.0, 1.0)),
                  aero.taskbarBottom,
                  aero.taskbarBottom,
                ],
              ),
              border: Border(
                top: BorderSide(color: aero.taskbarRim, width: 1.0),
              ),
              boxShadow: const <BoxShadow>[
                BoxShadow(
                  color: Color(0x70020E1E),
                  blurRadius: 22,
                  offset: Offset(0, -6),
                ),
              ],
            ),
            child: Row(
              children: <Widget>[
                _taskbarTile(
                  label: 'Restore',
                  glyph: AeroGlyph.restorePrism,
                  selected: active == StudioModule.restore,
                  onTap: () => onSelectModule(StudioModule.restore),
                ),
                const SizedBox(width: 4),
                _taskbarTile(
                  label: 'Tools',
                  glyph: AeroGlyph.tools,
                  selected: active.isToolModule,
                  onTap: onOpenTools,
                ),
                const SizedBox(width: 4),
                _taskbarTile(
                  label: 'Jobs',
                  glyph: AeroGlyph.console,
                  selected: active == StudioModule.jobs,
                  badgeLed: jobs.runningCount > 0 ? AeroLedColor.amber : null,
                  pulseBadge: jobs.runningCount > 0,
                  onTap: () => onSelectModule(StudioModule.jobs),
                ),
                const SizedBox(width: 4),
                _taskbarTile(
                  label: 'Colab',
                  glyph: AeroGlyph.cloud,
                  selected: active == StudioModule.colab,
                  badgeLed: auth.isAuthenticated
                      ? AeroLedColor.green
                      : AeroLedColor.amber,
                  pulseBadge: auth.runtimes.isNotEmpty,
                  onTap: () => onSelectModule(StudioModule.colab),
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () {
                      HapticFeedback.selectionClick();
                      onOpenDeck();
                    },
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        Container(
                          width: 30,
                          height: 30,
                          decoration: const BoxDecoration(
                            shape: BoxShape.circle,
                            boxShadow: <BoxShadow>[
                              BoxShadow(
                                color: Color(0x9938C8FF),
                                blurRadius: 9,
                                spreadRadius: 0.6,
                              ),
                            ],
                          ),
                          child: const AeroIcon(AeroGlyph.orbLogo, size: 30),
                        ),
                        const SizedBox(height: 1),
                        Text(
                          'Deck',
                          style: aeroUiStyle(
                            fontSize: 10.2,
                            fontWeight: FontWeight.w700,
                            color: const Color(0xFFF2FAFF),
                            shadows: const <Shadow>[
                              Shadow(color: Color(0xCC000E1F), blurRadius: 4),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _taskbarTile({
    required String label,
    required AeroGlyph glyph,
    required bool selected,
    required VoidCallback onTap,
    AeroLedColor? badgeLed,
    bool pulseBadge = false,
  }) {
    return Expanded(
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: () {
          HapticFeedback.selectionClick();
          onTap();
        },
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 4.5, horizontal: 2),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(4),
            gradient: selected
                ? const LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    stops: <double>[0.0, 0.48, 0.50, 1.0],
                    colors: <Color>[
                      Color(0x99BEE8FF),
                      Color(0x5564C4FA),
                      Color(0x442292E6),
                      Color(0x8842D6FF),
                    ],
                  )
                : const LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: <Color>[Color(0x18FFFFFF), Color(0x06FFFFFF)],
                  ),
            border: Border.all(
              color: selected
                  ? const Color(0xD8FFFFFF)
                  : const Color(0x33FFFFFF),
              width: 1.0,
            ),
            boxShadow: selected
                ? const <BoxShadow>[
                    BoxShadow(
                      color: Color(0x6640D4FF),
                      blurRadius: 8,
                    ),
                  ]
                : const <BoxShadow>[],
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Stack(
                clipBehavior: Clip.none,
                children: <Widget>[
                  AeroIcon(glyph, size: 19, color: const Color(0xFFEAF7FF)),
                  if (badgeLed != null)
                    Positioned(
                      right: -5,
                      top: -2,
                      child: AeroStatusLed(
                        color: badgeLed,
                        size: 7,
                        pulse: pulseBadge,
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 2.5),
              Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: aeroUiStyle(
                  fontSize: 10.2,
                  fontWeight: selected ? FontWeight.w700 : FontWeight.w600,
                  color: const Color(0xFFF2FAFF),
                  shadows: const <Shadow>[
                    Shadow(color: Color(0xCC000E1F), blurRadius: 4),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
