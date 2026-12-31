import 'dart:io';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/constants/pipeline_constants.dart';
import '../../state/studio_state.dart';
import '../../theme/aero_theme.dart';
import '../../widgets/aero_ambient_canvas.dart';
import '../../widgets/aero_controls.dart';
import '../../widgets/aero_glass_panel.dart';
import '../../widgets/aero_toast.dart';
import '../../widgets/vfd_signal_well.dart';
import '../monitor/vfd_signal_monitor.dart';

/// 4-Breakpoint Frutiger Aero / Windows Aero Glass Responsive Mastering Shell:
/// - Ultrawide (>=1680px) & Desktop (1101..1679px): 3-zone Left Rack Rail + Center Module + Sticky Right VFD Monitor
/// - Tablet (680..1100px): Collapsible frosted Rack Drawer + Slide-Over VFD Monitor
/// - Handheld Phone (<680px): Compact Aero header, 2-cell VFD strip, sticky VFD Mini-Bar,
///   5-tab Bottom Glass Hardware Dock (`Restore`, `Tools`, `Jobs`, `Colab`, `Deck`), and frosted modal sheets.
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
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  bool _draggingFile = false;

  void _selectModule(StudioModule mod) {
    HapticFeedback.selectionClick();
    ref.read(activeModuleProvider.notifier).state = mod;
  }

  void _handleDroppedPaths(List<String> paths) {
    if (paths.isEmpty) return;
    final joined = paths.join(', ');
    ref.read(restoreFormProvider.notifier).updateForm(
          (s) => s.copyWith(
            storageMode: 'local',
            config: s.config.copyWith(inputVideo: joined),
          ),
        );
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

    return LayoutBuilder(
      builder: (context, constraints) {
        final deviceClass =
            resolveDeviceClass(constraints.maxWidth, settings.layoutMode);
        final isDesktopOrUltra = deviceClass == DeckDeviceClass.desktop ||
            deviceClass == DeckDeviceClass.ultrawide;
        final isPhone = deviceClass == DeckDeviceClass.phone;
        final isTablet = deviceClass == DeckDeviceClass.tablet;

        Widget scaffold = Scaffold(
          key: _scaffoldKey,
          backgroundColor: Colors.transparent,
          drawer: isTablet
              ? Drawer(
                  width: 280,
                  backgroundColor: Colors.transparent,
                  elevation: 0,
                  child: SafeArea(
                    child: Padding(
                      padding: const EdgeInsets.all(10),
                      child: _RackNavRail(
                        active: activeModule,
                        onSelect: (m) {
                          Navigator.of(context).pop();
                          _selectModule(m);
                        },
                      ),
                    ),
                  ),
                )
              : null,
          endDrawer: isTablet
              ? Drawer(
                  width: 360,
                  backgroundColor: Colors.transparent,
                  elevation: 0,
                  child: SafeArea(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.all(10),
                      child: const VfdSignalMonitor(),
                    ),
                  ),
                )
              : null,
          body: AeroAmbientCanvas(
            child: SafeArea(
              child: Stack(
                children: <Widget>[
                  Column(
                    children: <Widget>[
                      _AeroTopHeader(
                        deviceClass: deviceClass,
                        onOpenDrawer: isTablet
                            ? () => _scaffoldKey.currentState?.openDrawer()
                            : null,
                        onOpenVfd: isTablet
                            ? () => _scaffoldKey.currentState?.openEndDrawer()
                            : isPhone
                                ? () => _showVfdBottomSheet(context)
                                : null,
                      ),
                      if (isPhone) _PhoneVfdTelemetryStrip(onTap: () => _showVfdBottomSheet(context)),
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
                                  isPhone ? 10 : 14,
                                  8,
                                  isPhone ? 10 : 14,
                                  0,
                                ),
                                child: AnimatedSwitcher(
                                  duration: const Duration(milliseconds: 220),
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
                        _PhoneBottomGlassDock(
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
                          color: aero.accentPrimary.withValues(alpha: 0.16),
                          alignment: Alignment.center,
                          child: AeroGlassPanel(
                            elevated: true,
                            accentBorderColor: aero.accentAqua,
                            padding: const EdgeInsets.symmetric(
                              horizontal: 28,
                              vertical: 20,
                            ),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: <Widget>[
                                Icon(
                                  Icons.video_file_rounded,
                                  size: 28,
                                  color: aero.accentAqua,
                                ),
                                const SizedBox(width: 12),
                                Text(
                                  'Drop video, ISO, or folder to load into Restore Workbench',
                                  style: TextStyle(
                                    fontFamily: 'Inter',
                                    fontSize: 15,
                                    fontWeight: FontWeight.w700,
                                    color: aero.textPrimary,
                                  ),
                                ),
                              ],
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
          ),
        );

        // Desktop Keyboard Shortcuts (Alt+1..8 for modules) + Drag & Drop
        final isDesktopOs = !kIsWeb &&
            (Platform.isWindows || Platform.isMacOS || Platform.isLinux);
        if (isDesktopOs) {
          scaffold = DropTarget(
            onDragEntered: (_) => setState(() => _draggingFile = true),
            onDragExited: (_) => setState(() => _draggingFile = false),
            onDragDone: (details) {
              setState(() => _draggingFile = false);
              _handleDroppedPaths(details.files.map((f) => f.path).toList());
            },
            child: CallbackShortcuts(
              bindings: <ShortcutActivator, VoidCallback>{
                for (final mod in StudioModule.values)
                  SingleActivator(
                    LogicalKeyboardKey(
                      LogicalKeyboardKey.digit1.keyId + (mod.shortcutIndex - 1),
                    ),
                    alt: true,
                  ): () => _selectModule(mod),
              },
              child: Focus(autofocus: true, child: scaffold),
            ),
          );
        }

        // Android Predictive Back: return from sub-modules to Restore before exiting
        return PopScope(
          canPop: activeModule == StudioModule.restore,
          onPopInvokedWithResult: (didPop, _) {
            if (!didPop && activeModule != StudioModule.restore) {
              _selectModule(StudioModule.restore);
            }
          },
          child: scaffold,
        );
      },
    );
  }

  Widget _buildDesktopThreeZone(
    BuildContext context,
    StudioModule activeModule, {
    required bool ultrawide,
  }) {
    final railWidth = ultrawide ? 268.0 : 244.0;
    final monitorWidth = ultrawide ? 388.0 : 340.0;
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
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
          const SizedBox(width: 12),
          Expanded(
            child: AnimatedSwitcher(
              duration: const Duration(milliseconds: 200),
              child: KeyedSubtree(
                key: ValueKey<StudioModule>(activeModule),
                child: widget.moduleBuilder(context, activeModule),
              ),
            ),
          ),
          const SizedBox(width: 12),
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

  void _showVfdBottomSheet(BuildContext context) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => DraggableScrollableSheet(
        initialChildSize: 0.82,
        minChildSize: 0.45,
        maxChildSize: 0.94,
        builder: (ctx, scrollCtrl) => Padding(
          padding: const EdgeInsets.fromLTRB(8, 16, 8, 8),
          child: AeroGlassPanel(
            title: 'VFD Signal Monitor',
            subtitle: 'Live canvas math, VRAM/RAM & CLI',
            icon: Icons.monitor_heart_rounded,
            elevated: true,
            trailing: IconButton(
              icon: const Icon(Icons.close_rounded, size: 20),
              onPressed: () => Navigator.of(ctx).pop(),
            ),
            child: SizedBox(
              height: MediaQuery.of(ctx).size.height * 0.68,
              child: SingleChildScrollView(
                controller: scrollCtrl,
                child: const VfdSignalMonitor(inSheet: true),
              ),
            ),
          ),
        ),
      ),
    );
  }

  void _showToolsSheet(BuildContext context) {
    final tools = StudioModule.values.where((m) => m.isToolModule).toList();
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Colors.transparent,
      builder: (ctx) => Padding(
        padding: const EdgeInsets.all(10),
        child: AeroGlassPanel(
          title: 'Studio Tools (0–4)',
          subtitle: 'DVD, Source Fix, MV Cleanup, Compare & Audio',
          icon: Icons.handyman_rounded,
          elevated: true,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: tools.map((m) {
              return Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: AeroGelButton(
                  label: '${m.title} — ${m.subtitle}',
                  icon: m.icon,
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
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Colors.transparent,
      isScrollControlled: true,
      builder: (ctx) => Padding(
        padding: const EdgeInsets.all(10),
        child: Consumer(
          builder: (ctx, ref, _) {
            final settings = ref.watch(deckSettingsProvider);
            final auth = ref.watch(authProvider);
            return AeroGlassPanel(
              title: 'Aero Deck Settings',
              subtitle: 'Theme, Glass Optics, Layout & Safety Switch',
              icon: Icons.tune_rounded,
              elevated: true,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  AeroSegmentedControl<AeroThemeMode>(
                    selected: settings.themeMode,
                    segments: const <({AeroThemeMode value, String label, IconData? icon})>[
                      (
                        value: AeroThemeMode.obsidian,
                        label: 'Aero Obsidian',
                        icon: Icons.dark_mode_rounded,
                      ),
                      (
                        value: AeroThemeMode.crystal,
                        label: 'Aero Crystal',
                        icon: Icons.light_mode_rounded,
                      ),
                    ],
                    onChanged: (m) =>
                        ref.read(deckSettingsProvider.notifier).setThemeMode(m),
                  ),
                  const SizedBox(height: 12),
                  AeroDropdown<AeroGlassQuality>(
                    label: 'Aero Glass Quality',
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
                  const SizedBox(height: 14),
                  AeroGelButton(
                    label: auth.runtimes.isEmpty
                        ? 'Stop All GPUs (0 Active)'
                        : 'STOP ALL GPUs (${auth.runtimes.length} ACTIVE)',
                    icon: Icons.power_settings_new_rounded,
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
    final isPhone = deviceClass == DeckDeviceClass.phone;
    final isTablet = deviceClass == DeckDeviceClass.tablet;

    return Padding(
      padding: EdgeInsets.fromLTRB(isPhone ? 8 : 12, 8, isPhone ? 8 : 12, 0),
      child: AeroGlassPanel(
        borderRadius: 12,
        elevated: true,
        padding: EdgeInsets.symmetric(
          horizontal: isPhone ? 10 : 12,
          vertical: isPhone ? 7 : 9,
        ),
        child: Row(
          children: <Widget>[
            if (onOpenDrawer != null) ...<Widget>[
              AeroGelButton(
                label: 'Menu',
                icon: Icons.menu_rounded,
                compact: true,
                onPressed: onOpenDrawer,
              ),
              const SizedBox(width: 8),
            ],
            // Luminous Aero Orb Emblem
            Container(
              width: isPhone ? 28 : 30,
              height: isPhone ? 28 : 30,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                gradient: const RadialGradient(
                  center: Alignment(-0.3, -0.35),
                  radius: 0.9,
                  colors: <Color>[
                    Color(0xFFA7F3D0),
                    Color(0xFF38BDF8),
                    Color(0xFF0369A1),
                    Color(0xFF082F49),
                  ],
                ),
                border: Border.all(
                  color: Colors.white.withValues(alpha: 0.55),
                  width: 1.2,
                ),
                boxShadow: <BoxShadow>[
                  BoxShadow(color: aero.accentGlow, blurRadius: 10),
                ],
              ),
              child: const Icon(
                Icons.hd_rounded,
                size: 17,
                color: Colors.white,
              ),
            ),
            const SizedBox(width: 9),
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
                          style: TextStyle(
                            fontFamily: 'Inter',
                            fontSize: isPhone || isTablet ? 14 : 15.5,
                            fontWeight: FontWeight.w800,
                            letterSpacing: -0.2,
                            color: aero.textPrimary,
                          ),
                        ),
                      ),
                      const SizedBox(width: 6),
                      AeroBadge(text: 'v$appVersion', mono: true),
                    ],
                  ),
                  if (!isPhone && !isTablet)
                    Text(
                      'Native Impeller Mastering Deck · Colab API v1beta · 100% Notebook Compatible',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontFamily: 'Inter',
                        fontSize: 11,
                        color: aero.textMuted,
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
                label: isTablet
                    ? null
                    : (auth.isAuthenticated ? 'API LINKED' : 'AUTH NEEDED'),
              ),
              SizedBox(width: isTablet ? 8 : 12),
              AeroGelButton(
                label: isTablet
                    ? (settings.themeMode == AeroThemeMode.obsidian
                        ? 'Crystal'
                        : 'Obsidian')
                    : (settings.themeMode == AeroThemeMode.obsidian
                        ? 'Aero Crystal'
                        : 'Aero Obsidian'),
                icon: settings.themeMode == AeroThemeMode.obsidian
                    ? Icons.light_mode_rounded
                    : Icons.dark_mode_rounded,
                compact: true,
                onPressed: () =>
                    ref.read(deckSettingsProvider.notifier).toggleTheme(),
              ),
              const SizedBox(width: 6),
              AeroGelButton(
                label: isTablet
                    ? 'Stop All'
                    : (auth.runtimes.isEmpty
                        ? 'Stop All GPUs'
                        : 'Stop All (${auth.runtimes.length})'),
                icon: Icons.power_settings_new_rounded,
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
                label: 'VFD',
                icon: Icons.monitor_heart_rounded,
                variant: AeroButtonVariant.aqua,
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
  const _RackNavRail({required this.active, required this.onSelect});

  final StudioModule active;
  final ValueChanged<StudioModule> onSelect;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final aero = AeroThemeData.of(context);
    final jobs = ref.watch(jobsProvider);
    final auth = ref.watch(authProvider);
    final settings = ref.watch(deckSettingsProvider);

    return AeroGlassPanel(
      title: 'Studio Rack',
      subtitle: '8 Mastering Modules',
      icon: Icons.view_sidebar_rounded,
      elevated: true,
      expandChild: true,
      padding: const EdgeInsets.all(10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Expanded(
            child: ListView.separated(
              itemCount: StudioModule.values.length,
              separatorBuilder: (_, __) => const SizedBox(height: 5),
              itemBuilder: (context, idx) {
                final mod = StudioModule.values[idx];
                final selected = mod == active;
                AeroLedColor led = AeroLedColor.off;
                if (mod == StudioModule.jobs && jobs.runningCount > 0) {
                  led = AeroLedColor.amber;
                } else if (mod == StudioModule.colab) {
                  led = auth.isAuthenticated
                      ? AeroLedColor.green
                      : AeroLedColor.amber;
                } else if (selected) {
                  led = AeroLedColor.cyan;
                }

                return MouseRegion(
                  cursor: SystemMouseCursors.click,
                  child: GestureDetector(
                    onTap: () => onSelect(mod),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 150),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 9,
                      ),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(9),
                        gradient: selected
                            ? LinearGradient(
                                begin: Alignment.topCenter,
                                end: Alignment.bottomCenter,
                                stops: const <double>[0.0, 0.48, 1.0],
                                colors: <Color>[
                                  aero.accentPrimary.withValues(alpha: 0.40),
                                  aero.accentPrimary.withValues(alpha: 0.22),
                                  aero.accentPrimary.withValues(alpha: 0.14),
                                ],
                              )
                            : null,
                        border: Border.all(
                          color: selected
                              ? aero.accentAqua.withValues(alpha: 0.72)
                              : Colors.transparent,
                          width: 1,
                        ),
                      ),
                      child: Row(
                        children: <Widget>[
                          Icon(
                            mod.icon,
                            size: 17,
                            color: selected
                                ? aero.accentAqua
                                : aero.textSecondary,
                          ),
                          const SizedBox(width: 9),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              mainAxisSize: MainAxisSize.min,
                              children: <Widget>[
                                Text(
                                  mod.title,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(
                                    fontFamily: 'Inter',
                                    fontSize: 12.5,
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
                                  style: TextStyle(
                                    fontFamily: 'Inter',
                                    fontSize: 10.3,
                                    color: aero.textMuted,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(width: 6),
                          if (mod == StudioModule.jobs && jobs.jobs.isNotEmpty)
                            Padding(
                              padding: const EdgeInsets.only(right: 6),
                              child: AeroBadge(
                                text: '${jobs.runningCount > 0 ? jobs.runningCount : jobs.jobs.length}',
                                mono: true,
                                color: jobs.runningCount > 0
                                    ? aero.vfdAmber
                                    : aero.accentPrimary,
                              ),
                            ),
                          AeroStatusLed(color: led, size: 8),
                        ],
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
          Divider(color: aero.dividerColor, height: 18),
          AeroDropdown<AeroGlassQuality>(
            label: 'Glass Quality',
            value: settings.glassQuality,
            items: AeroGlassQuality.values,
            itemLabel: (q) => q.label,
            onChanged: (q) =>
                ref.read(deckSettingsProvider.notifier).setGlassQuality(q),
          ),
          const SizedBox(height: 8),
          AeroDropdown<DeckLayoutMode>(
            label: 'Layout Mode',
            value: settings.layoutMode,
            items: DeckLayoutMode.values,
            itemLabel: (l) => l.label,
            onChanged: (l) =>
                ref.read(deckSettingsProvider.notifier).setLayoutMode(l),
          ),
          const SizedBox(height: 8),
          Text(
            'Alt+1..8 switch · Drag & drop media anywhere',
            style: aeroMonoStyle(fontSize: 9.8, color: aero.textMuted),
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
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
          accentColor: hasBlock ? aero.vfdCrimson : aero.vfdBorder,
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
              Container(width: 1, height: 28, color: aero.vfdBorder),
              const SizedBox(width: 10),
              Expanded(
                child: VfdMetricCell(
                  label: 'Guardrail (${preview.selectedPreviewGpu})',
                  value: hasBlock
                      ? 'BLOCKED'
                      : preview.gpuPlan.warnings.isNotEmpty
                          ? 'ADVISORY'
                          : 'SAFE · READY',
                  subvalue: preview.resolvedConfig.upscalerEngine == 'seedvr2'
                      ? 'SeedVR2 swap=${preview.gpuPlan.seedvr2.blocksToSwap}'
                      : 'FlashVSR+ ${preview.resolvedConfig.vsrMode}',
                  valueColor: hasBlock
                      ? aero.vfdCrimson
                      : preview.gpuPlan.warnings.isNotEmpty
                          ? aero.vfdAmber
                          : aero.vfdEmerald,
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
    final preview = ref.watch(livePlanPreviewProvider);
    final aero = AeroThemeData.of(context);
    final blocked = preview.gpuPlan.blockingErrors.isNotEmpty;

    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 4, 8, 4),
      child: AeroGlassPanel(
        borderRadius: 10,
        elevated: true,
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
        child: Row(
          children: <Widget>[
            AeroStatusLed(
              color: blocked ? AeroLedColor.red : AeroLedColor.green,
              size: 9,
            ),
            const SizedBox(width: 8),
            Expanded(
              child: GestureDetector(
                onTap: onInspect,
                child: Text(
                  preview.outputFilenamePreview,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: aeroMonoStyle(fontSize: 10.8, color: aero.textPrimary),
                ),
              ),
            ),
            const SizedBox(width: 8),
            AeroGelButton(
              label: 'Launch',
              icon: Icons.rocket_launch_rounded,
              variant: AeroButtonVariant.primary,
              compact: true,
              onPressed: blocked
                  ? null
                  : () => ref.read(jobsProvider.notifier).startRestoreJob(),
            ),
          ],
        ),
      ),
    );
  }
}

class _PhoneBottomGlassDock extends ConsumerWidget {
  const _PhoneBottomGlassDock({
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
    final jobs = ref.watch(jobsProvider);
    final auth = ref.watch(authProvider);

    Widget tab({
      required String label,
      required IconData icon,
      required bool selected,
      required VoidCallback onTap,
      AeroLedColor led = AeroLedColor.off,
    }) {
      return Expanded(
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: () {
            HapticFeedback.selectionClick();
            onTap();
          },
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 160),
            padding: const EdgeInsets.symmetric(vertical: 7),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(9),
              gradient: selected
                  ? LinearGradient(
                      begin: Alignment.topCenter,
                      end: Alignment.bottomCenter,
                      colors: <Color>[
                        aero.accentPrimary.withValues(alpha: 0.38),
                        aero.accentPrimary.withValues(alpha: 0.12),
                      ],
                    )
                  : null,
              border: selected
                  ? Border.all(
                      color: aero.accentAqua.withValues(alpha: 0.65),
                      width: 1,
                    )
                  : null,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Stack(
                  clipBehavior: Clip.none,
                  children: <Widget>[
                    Icon(
                      icon,
                      size: 19,
                      color: selected ? aero.accentAqua : aero.textSecondary,
                    ),
                    if (led != AeroLedColor.off)
                      Positioned(
                        right: -5,
                        top: -3,
                        child: AeroStatusLed(color: led, size: 7),
                      ),
                  ],
                ),
                const SizedBox(height: 3),
                Text(
                  label,
                  style: TextStyle(
                    fontFamily: 'Inter',
                    fontSize: 10.5,
                    fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
                    color: selected ? aero.textPrimary : aero.textMuted,
                  ),
                ),
              ],
            ),
          ),
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 2, 8, 8),
      child: AeroGlassPanel(
        borderRadius: 14,
        elevated: true,
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 5),
        child: Row(
          children: <Widget>[
            tab(
              label: 'Restore',
              icon: Icons.auto_fix_high_rounded,
              selected: active == StudioModule.restore,
              onTap: () => onSelectModule(StudioModule.restore),
            ),
            tab(
              label: 'Tools',
              icon: Icons.handyman_rounded,
              selected: active.isToolModule,
              onTap: onOpenTools,
            ),
            tab(
              label: 'Jobs',
              icon: Icons.terminal_rounded,
              selected: active == StudioModule.jobs,
              led: jobs.runningCount > 0 ? AeroLedColor.amber : AeroLedColor.off,
              onTap: () => onSelectModule(StudioModule.jobs),
            ),
            tab(
              label: 'Colab',
              icon: Icons.cloud_done_rounded,
              selected: active == StudioModule.colab,
              led: auth.isAuthenticated
                  ? AeroLedColor.green
                  : AeroLedColor.amber,
              onTap: () => onSelectModule(StudioModule.colab),
            ),
            tab(
              label: 'Deck',
              icon: Icons.tune_rounded,
              selected: false,
              onTap: onOpenDeck,
            ),
          ],
        ),
      ),
    );
  }
}
