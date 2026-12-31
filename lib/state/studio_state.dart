import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';

import '../core/constants/pipeline_constants.dart';
import '../core/domain/dvd_folder_resolver.dart';
import '../core/domain/gpu_planner.dart';
import '../core/domain/resolution_math.dart';
import '../core/models/colab_models.dart';
import '../core/models/pipeline_config.dart';
import '../core/services/aero_sound_engine.dart';
import '../core/services/auth_service.dart';
import '../core/services/checkpoint_service.dart';
import '../core/services/colab_api_client.dart';
import '../core/services/drive_rest_client.dart';
import '../core/services/http_transport.dart';
import '../core/services/job_orchestrator.dart';
import '../theme/aero_theme.dart';
import '../widgets/aero_icons.dart';
import '../widgets/aero_toast.dart';
import 'native_bridge.dart';

// ---------------------------------------------------------------------------
// Studio Navigation Modules (All 8 Modules — Riverpod 3.5 NotifierProvider)
// ---------------------------------------------------------------------------

enum StudioModule {
  restore(
    'Restore Workbench',
    'Restore',
    'Stages 2-4 · Upscale, VFI & Export',
    AeroGlyph.restorePrism,
    1,
  ),
  jobs(
    'Jobs & Checkpoints',
    'Jobs',
    'Live VFD Console, Re-Attach & Cleaner',
    AeroGlyph.console,
    2,
  ),
  dvd(
    'Tool 0 · DVD Ripper',
    'DVD Rip',
    'Lossless VIDEO_TS / ISO -> MKV',
    AeroGlyph.dvdDisc,
    3,
  ),
  source(
    'Tool 1 · 720×480 Source',
    'Source Fix',
    'Telecine Probe, IVTC, Crop & 601->709',
    AeroGlyph.sourceTune,
    4,
  ),
  mv(
    'Tool 2 · MV Cleanup & QC',
    'MV Clean',
    'VHS / DVD / TV Delogo & Cadence QC',
    AeroGlyph.mvClean,
    5,
  ),
  compare(
    'Tool 3 · Compare',
    'Compare',
    'Side-by-Side, Split-Wipe & Contact Sheet',
    AeroGlyph.compareSplit,
    6,
  ),
  audio(
    'Tool 4 · Audio Studio',
    'Audio',
    'AC-3/DTS->AAC, EBU R128 & FLAC Auto-Sync',
    AeroGlyph.audioWave,
    7,
  ),
  colab(
    'Colab API & Runtimes',
    'Colab',
    'OAuth PKCE, ADC, GPU Specs & Stop All',
    AeroGlyph.cloud,
    8,
  );

  const StudioModule(
    this.title,
    this.shortTitle,
    this.subtitle,
    this.glyph,
    this.shortcutIndex,
  );

  final String title;
  final String shortTitle;
  final String subtitle;
  final AeroGlyph glyph;
  final int shortcutIndex;

  bool get isToolModule =>
      this == StudioModule.dvd ||
      this == StudioModule.source ||
      this == StudioModule.mv ||
      this == StudioModule.compare ||
      this == StudioModule.audio;
}

class ActiveModuleNotifier extends Notifier<StudioModule> {
  @override
  StudioModule build() => StudioModule.restore;

  void select(StudioModule module) => state = module;
}

final activeModuleProvider =
    NotifierProvider<ActiveModuleNotifier, StudioModule>(
  ActiveModuleNotifier.new,
);

class DroppedDvdSourceNotifier extends Notifier<String?> {
  @override
  String? build() => null;

  void setPath(String? path) => state = path;
}

/// Populated when a user drops a `VIDEO_TS` folder or `.iso`/`.img` onto the app.
final droppedDvdSourceProvider =
    NotifierProvider<DroppedDvdSourceNotifier, String?>(
  DroppedDvdSourceNotifier.new,
);

// ---------------------------------------------------------------------------
// Core Service Providers
// ---------------------------------------------------------------------------

final httpTransportProvider = Provider<PackageHttpTransport>((ref) {
  final t = PackageHttpTransport();
  ref.onDispose(t.close);
  return t;
});

final authServiceProvider = Provider<AuthService>((ref) {
  final transport = ref.watch(httpTransportProvider);
  return AuthService(transport: transport.call);
});

final checkpointServiceProvider = Provider<CheckpointService>((ref) {
  return const CheckpointService();
});

final jobOrchestratorProvider = Provider<JobOrchestrator>((ref) {
  return JobOrchestrator();
});

// ---------------------------------------------------------------------------
// Floating Aero Toast Notifications
// ---------------------------------------------------------------------------

class ToastNotifier extends Notifier<List<AeroToastMessage>> {
  var _nextId = 1;

  @override
  List<AeroToastMessage> build() => const <AeroToastMessage>[];

  void show(String text, {AeroToastLevel level = AeroToastLevel.info}) {
    final id = _nextId++;
    state = <AeroToastMessage>[
      ...state.take(3),
      AeroToastMessage(id: id, text: text, level: level),
    ];
    if (level == AeroToastLevel.err || level == AeroToastLevel.warn) {
      AeroSoundEngine.instance.play(AeroSoundCue.warn);
    }
    Timer(const Duration(seconds: 4), () {
      if (ref.mounted) dismiss(id);
    });
  }

  void dismiss(int id) {
    state = state.where((m) => m.id != id).toList();
  }
}

final toastProvider = NotifierProvider<ToastNotifier, List<AeroToastMessage>>(
  ToastNotifier.new,
);

// ---------------------------------------------------------------------------
// Deck Appearance, Optics, Layout & Optional 2000s Aero Sound Settings
// ---------------------------------------------------------------------------

class DeckSettingsState {
  const DeckSettingsState({
    this.themeMode = AeroThemeMode.crystal,
    this.glassQuality = AeroGlassQuality.full,
    this.layoutMode = DeckLayoutMode.auto,
    this.soundEffectsEnabled = false,
  });

  final AeroThemeMode themeMode;
  final AeroGlassQuality glassQuality;
  final DeckLayoutMode layoutMode;
  final bool soundEffectsEnabled;

  DeckSettingsState copyWith({
    AeroThemeMode? themeMode,
    AeroGlassQuality? glassQuality,
    DeckLayoutMode? layoutMode,
    bool? soundEffectsEnabled,
  }) {
    return DeckSettingsState(
      themeMode: themeMode ?? this.themeMode,
      glassQuality: glassQuality ?? this.glassQuality,
      layoutMode: layoutMode ?? this.layoutMode,
      soundEffectsEnabled: soundEffectsEnabled ?? this.soundEffectsEnabled,
    );
  }
}

class DeckSettingsNotifier extends Notifier<DeckSettingsState> {
  static const _kTheme = 'aero_theme_mode_v31';
  static const _kQuality = 'aero_glass_quality_v31';
  static const _kLayout = 'aero_layout_mode_v31';
  static const _kSound = 'aero_sound_fx_v32';

  bool _themeDirty = false;
  bool _qualityDirty = false;
  bool _layoutDirty = false;
  bool _soundDirty = false;

  @override
  DeckSettingsState build() {
    Future<void>.microtask(_load);
    return const DeckSettingsState();
  }

  Future<void> _load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (!ref.mounted) return;
      final tIdx = prefs.getInt(_kTheme);
      final qIdx = prefs.getInt(_kQuality);
      final lIdx = prefs.getInt(_kLayout);
      final sfx = prefs.getBool(_kSound);
      final cur = state;
      final loaded = DeckSettingsState(
        themeMode: _themeDirty
            ? cur.themeMode
            : ((tIdx != null && tIdx < AeroThemeMode.values.length)
                ? AeroThemeMode.values[tIdx]
                : cur.themeMode),
        glassQuality: _qualityDirty
            ? cur.glassQuality
            : ((qIdx != null && qIdx < AeroGlassQuality.values.length)
                ? AeroGlassQuality.values[qIdx]
                : cur.glassQuality),
        layoutMode: _layoutDirty
            ? cur.layoutMode
            : ((lIdx != null && lIdx < DeckLayoutMode.values.length)
                ? DeckLayoutMode.values[lIdx]
                : cur.layoutMode),
        soundEffectsEnabled:
            _soundDirty ? cur.soundEffectsEnabled : (sfx ?? cur.soundEffectsEnabled),
      );
      AeroSoundEngine.instance.enabled = loaded.soundEffectsEnabled;
      state = loaded;
      NativeBridge.instance.syncSystemBars(
        isDark: loaded.themeMode == AeroThemeMode.obsidian,
      );
    } catch (_) {}
  }

  Future<void> setThemeMode(AeroThemeMode mode) async {
    _themeDirty = true;
    state = state.copyWith(themeMode: mode);
    NativeBridge.instance.syncSystemBars(isDark: mode == AeroThemeMode.obsidian);
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setInt(_kTheme, mode.index);
    } catch (_) {}
  }

  void toggleTheme() => setThemeMode(
        state.themeMode == AeroThemeMode.obsidian
            ? AeroThemeMode.crystal
            : AeroThemeMode.obsidian,
      );

  Future<void> setGlassQuality(AeroGlassQuality quality) async {
    _qualityDirty = true;
    state = state.copyWith(glassQuality: quality);
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setInt(_kQuality, quality.index);
    } catch (_) {}
  }

  Future<void> setLayoutMode(DeckLayoutMode mode) async {
    _layoutDirty = true;
    state = state.copyWith(layoutMode: mode);
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setInt(_kLayout, mode.index);
    } catch (_) {}
  }

  Future<void> setSoundEffectsEnabled(bool enabled) async {
    _soundDirty = true;
    AeroSoundEngine.instance.enabled = enabled;
    state = state.copyWith(soundEffectsEnabled: enabled);
    if (enabled) {
      AeroSoundEngine.instance.play(AeroSoundCue.moduleSwitch);
    }
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setBool(_kSound, enabled);
    } catch (_) {}
  }
}

final deckSettingsProvider =
    NotifierProvider<DeckSettingsNotifier, DeckSettingsState>(
  DeckSettingsNotifier.new,
);

// ---------------------------------------------------------------------------
// Colab Auth, Specs & Active Runtimes State
// ---------------------------------------------------------------------------

class AuthState {
  const AuthState({
    this.credentials,
    this.quotaProject = '',
    this.clientId = '',
    this.clientSecret = '',
    this.includeDriveScope = true,
    this.busy = false,
    this.pkceWaiting = false,
    this.statusMessage = '',
    this.error = '',
    this.subscriptionTier = '',
    this.specs = const <RuntimeSpec>[],
    this.runtimes = const <ColabRuntime>[],
    this.hasDesktopAdc = false,
  });

  final OAuthCredentials? credentials;
  final String quotaProject;
  final String clientId;
  final String clientSecret;
  final bool includeDriveScope;
  final bool busy;
  final bool pkceWaiting;
  final String statusMessage;
  final String error;
  final String subscriptionTier;
  final List<RuntimeSpec> specs;
  final List<ColabRuntime> runtimes;
  final bool hasDesktopAdc;

  bool get isAuthenticated => credentials != null;
  bool get hasColabScope => credentials?.hasScope(colabScope) ?? false;
  bool get hasDriveScope => credentials?.hasScope(driveScope) ?? false;
  String get displayIdentity => (credentials?.email.isNotEmpty ?? false)
      ? credentials!.email
      : (credentials?.source.toUpperCase() ?? 'NOT CONNECTED');

  AuthState copyWith({
    OAuthCredentials? credentials,
    bool clearCredentials = false,
    String? quotaProject,
    String? clientId,
    String? clientSecret,
    bool? includeDriveScope,
    bool? busy,
    bool? pkceWaiting,
    String? statusMessage,
    String? error,
    String? subscriptionTier,
    List<RuntimeSpec>? specs,
    List<ColabRuntime>? runtimes,
    bool? hasDesktopAdc,
  }) {
    return AuthState(
      credentials: clearCredentials ? null : (credentials ?? this.credentials),
      quotaProject: quotaProject ?? this.quotaProject,
      clientId: clientId ?? this.clientId,
      clientSecret: clientSecret ?? this.clientSecret,
      includeDriveScope: includeDriveScope ?? this.includeDriveScope,
      busy: busy ?? this.busy,
      pkceWaiting: pkceWaiting ?? this.pkceWaiting,
      statusMessage: statusMessage ?? this.statusMessage,
      error: error ?? this.error,
      subscriptionTier: subscriptionTier ?? this.subscriptionTier,
      specs: specs ?? this.specs,
      runtimes: runtimes ?? this.runtimes,
      hasDesktopAdc: hasDesktopAdc ?? this.hasDesktopAdc,
    );
  }
}

class AuthNotifier extends Notifier<AuthState> {
  AuthService get _auth => ref.read(authServiceProvider);

  @override
  AuthState build() {
    Future<void>.microtask(init);
    return const AuthState();
  }

  ColabApiClient requireClient() {
    final creds = state.credentials;
    if (creds == null) {
      throw ColabAuthException(
        'Not signed in to Google Colab Public API. Open the Colab tab to sign in with PKCE OAuth or Desktop ADC.',
      );
    }
    if (state.quotaProject.trim().isNotEmpty) {
      creds.quotaProject = state.quotaProject.trim();
    }
    return ColabApiClient(creds: creds, authService: _auth);
  }

  DriveRestClient requireDriveClient() {
    final api = requireClient();
    if (!api.creds.hasScope(driveScope)) {
      throw ColabAuthException(
        'Google Drive scope was not granted. Re-authenticate with Drive scope enabled or switch to Local storage mode.',
      );
    }
    return DriveRestClient(
      tokenProvider: api.ensureAccessToken,
      transport: api.transport,
      quotaProject: api.creds.quotaProject,
    );
  }

  Future<void> init() async {
    final hasAdc = _auth.findAdcFile() != null;
    try {
      final creds = await _auth.loadCredentials(autoRefresh: false);
      if (!ref.mounted) return;
      state = state.copyWith(
        credentials: creds,
        quotaProject: creds?.quotaProject ?? '',
        hasDesktopAdc: hasAdc,
        statusMessage: creds != null
            ? 'Loaded ${creds.source} credentials'
            : 'Load client_secret.json or verify Desktop ADC to connect.',
      );
      if (creds != null) {
        unawaited(refreshRuntimes(quiet: true));
      }
    } catch (e) {
      if (!ref.mounted) return;
      state = state.copyWith(
        hasDesktopAdc: hasAdc,
        error: maskSecrets(e.toString()),
      );
    }
  }

  void setQuotaProject(String value) {
    state = state.copyWith(quotaProject: value);
    _auth.updateQuotaProject(value);
  }

  void setClientId(String value) => state = state.copyWith(clientId: value);
  void setClientSecret(String value) =>
      state = state.copyWith(clientSecret: value);
  void setIncludeDriveScope(bool value) =>
      state = state.copyWith(includeDriveScope: value);

  void loadClientSecretsJson(String rawJson) {
    try {
      final parsed = AuthService.parseClientSecretsJson(rawJson);
      state = state.copyWith(
        clientId: parsed.clientId,
        clientSecret: parsed.clientSecret,
        quotaProject:
            state.quotaProject.isEmpty ? parsed.projectId : state.quotaProject,
        error: '',
        statusMessage:
            'Loaded Desktop OAuth client_secret.json (project: ${parsed.projectId.isEmpty ? "set manually" : parsed.projectId}).',
      );
      ref.read(toastProvider.notifier).show(
            'Parsed client_secret.json successfully.',
            level: AeroToastLevel.ok,
          );
    } catch (e) {
      state = state.copyWith(error: maskSecrets(e.toString()));
      ref.read(toastProvider.notifier).show(
            'Invalid client_secret.json: $e',
            level: AeroToastLevel.err,
          );
    }
  }

  Future<void> startPkceLogin() async {
    final cid = state.clientId.trim();
    if (cid.isEmpty) {
      ref.read(toastProvider.notifier).show(
            'Pick or paste client_secret.json (or enter Client ID) first.',
            level: AeroToastLevel.warn,
          );
      return;
    }
    state = state.copyWith(
      busy: true,
      pkceWaiting: true,
      error: '',
      statusMessage: 'Waiting for Google browser authorization...',
    );
    try {
      final creds = await _auth.runPkceLogin(
        clientId: cid,
        clientSecret: state.clientSecret.trim(),
        quotaProject: state.quotaProject.trim(),
        includeDriveScope: state.includeDriveScope,
      );
      if (!ref.mounted) return;
      state = state.copyWith(
        credentials: creds,
        quotaProject: creds.quotaProject,
        busy: false,
        pkceWaiting: false,
        statusMessage:
            'Connected as ${creds.email.isEmpty ? "Google account" : creds.email}',
      );
      AeroSoundEngine.instance.play(AeroSoundCue.complete);
      ref.read(toastProvider.notifier).show(
            'Signed in as ${creds.email.isEmpty ? "Google user" : creds.email}!',
            level: AeroToastLevel.ok,
          );
      unawaited(refreshSpecs());
      unawaited(refreshRuntimes(quiet: true));
    } catch (e) {
      if (!ref.mounted) return;
      final msg = maskSecrets(e.toString());
      state = state.copyWith(
        busy: false,
        pkceWaiting: false,
        error: msg,
        statusMessage: 'PKCE login failed',
      );
      ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
    }
  }

  Future<void> verifyDesktopAdc() async {
    state = state.copyWith(busy: true, error: '');
    try {
      final creds = await _auth.loadCredentials(
        authMode: 'adc',
        quotaProjectOverride: state.quotaProject.trim(),
        autoRefresh: true,
      );
      if (!ref.mounted) return;
      if (creds == null) {
        throw ColabAuthException('No gcloud ADC credentials detected.');
      }
      state = state.copyWith(
        credentials: creds,
        quotaProject: creds.quotaProject,
        busy: false,
        statusMessage: 'Verified gcloud ADC credentials.',
      );
      AeroSoundEngine.instance.play(AeroSoundCue.complete);
      ref.read(toastProvider.notifier).show(
            'Verified gcloud ADC (quota project: ${creds.quotaProject.isEmpty ? "unset" : creds.quotaProject}).',
            level: AeroToastLevel.ok,
          );
      unawaited(refreshSpecs());
      unawaited(refreshRuntimes(quiet: true));
    } catch (e) {
      if (!ref.mounted) return;
      final msg = maskSecrets(e.toString());
      state = state.copyWith(busy: false, error: msg);
      ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
    }
  }

  Future<void> logout() async {
    await _auth.logout();
    if (!ref.mounted) return;
    state = state.copyWith(
      clearCredentials: true,
      subscriptionTier: '',
      specs: const <RuntimeSpec>[],
      runtimes: const <ColabRuntime>[],
      statusMessage: 'Signed out. Stored OAuth token cleared.',
      error: '',
    );
    ref.read(toastProvider.notifier).show(
          'Signed out and cleared stored token.',
          level: AeroToastLevel.info,
        );
  }

  Future<void> refreshSpecs() async {
    state = state.copyWith(busy: true, error: '');
    try {
      final api = requireClient();
      final sub = await api.getSubscription();
      final specs = await api.listRuntimeSpecs();
      if (!ref.mounted) return;
      final tier = (sub['subscriptionTier'] ??
              sub['tier'] ??
              sub['subscriptionState'] ??
              'ACTIVE')
          .toString();
      state = state.copyWith(
        busy: false,
        subscriptionTier: tier,
        specs: specs,
      );
    } catch (e) {
      if (!ref.mounted) return;
      final msg = maskSecrets(e.toString());
      state = state.copyWith(busy: false, error: msg);
      ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
    }
  }

  Future<void> refreshRuntimes({bool quiet = false}) async {
    if (!state.isAuthenticated) return;
    try {
      final api = requireClient();
      final list = await api.listRuntimes();
      if (!ref.mounted) return;
      state = state.copyWith(runtimes: list);
    } catch (e) {
      if (!ref.mounted) return;
      if (!quiet) {
        final msg = maskSecrets(e.toString());
        state = state.copyWith(error: msg);
        ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
      }
    }
  }

  Future<void> stopRuntime(String runtimeName) async {
    state = state.copyWith(busy: true);
    try {
      final api = requireClient();
      await api.deleteRuntime(runtimeName);
      if (!ref.mounted) return;
      ref.read(toastProvider.notifier).show(
            'Disconnected runtime $runtimeName.',
            level: AeroToastLevel.ok,
          );
      await refreshRuntimes(quiet: true);
    } catch (e) {
      if (ref.mounted) {
        ref.read(toastProvider.notifier).show(
              maskSecrets(e.toString()),
              level: AeroToastLevel.err,
            );
      }
    } finally {
      if (ref.mounted) state = state.copyWith(busy: false);
    }
  }

  Future<void> stopAllRuntimes() async {
    state = state.copyWith(busy: true);
    try {
      final api = requireClient();
      final active = await api.listRuntimes();
      if (!ref.mounted) return;
      if (active.isEmpty) {
        ref.read(toastProvider.notifier).show(
              'No active Colab runtimes running.',
              level: AeroToastLevel.info,
            );
      } else {
        for (final rt in active) {
          await api.deleteRuntime(rt.name);
        }
        if (!ref.mounted) return;
        ref.read(toastProvider.notifier).show(
              'Stopped ${active.length} active Colab runtime(s). Billing halted.',
              level: AeroToastLevel.ok,
            );
      }
      await refreshRuntimes(quiet: true);
    } catch (e) {
      if (ref.mounted) {
        ref.read(toastProvider.notifier).show(
              maskSecrets(e.toString()),
              level: AeroToastLevel.err,
            );
      }
    } finally {
      if (ref.mounted) state = state.copyWith(busy: false);
    }
  }
}

final authProvider = NotifierProvider<AuthNotifier, AuthState>(
  AuthNotifier.new,
);

// ---------------------------------------------------------------------------
// Restore & Upscale Workbench State + Live VFD Signal Monitor Preview
// ---------------------------------------------------------------------------

class RestoreFormState {
  RestoreFormState({
    PipelineConfig? config,
    this.storageMode = 'drive',
    this.workDir = 'MyDrive/upscale',
    this.localDir = './colab_api_output',
    this.downloadDir = '',
    this.gpuLadder = 'auto',
    this.waitMinutes = 20.0,
    this.runtimeName = '',
    this.noReuse = false,
    this.standardMem = false,
    this.keepRuntime = false,
    this.previewSrcW = 640,
    this.previewSrcH = 480,
    this.previewGpuOverride = '',
  }) : config = config ?? PipelineConfig();

  final PipelineConfig config;
  final String storageMode;
  final String workDir;
  final String localDir;
  final String downloadDir;
  final String gpuLadder;
  final double waitMinutes;
  final String runtimeName;
  final bool noReuse;
  final bool standardMem;
  final bool keepRuntime;
  final int previewSrcW;
  final int previewSrcH;
  final String previewGpuOverride;

  RestoreFormState copyWith({
    PipelineConfig? config,
    String? storageMode,
    String? workDir,
    String? localDir,
    String? downloadDir,
    String? gpuLadder,
    double? waitMinutes,
    String? runtimeName,
    bool? noReuse,
    bool? standardMem,
    bool? keepRuntime,
    int? previewSrcW,
    int? previewSrcH,
    String? previewGpuOverride,
  }) {
    return RestoreFormState(
      config: config ?? this.config,
      storageMode: storageMode ?? this.storageMode,
      workDir: workDir ?? this.workDir,
      localDir: localDir ?? this.localDir,
      downloadDir: downloadDir ?? this.downloadDir,
      gpuLadder: gpuLadder ?? this.gpuLadder,
      waitMinutes: waitMinutes ?? this.waitMinutes,
      runtimeName: runtimeName ?? this.runtimeName,
      noReuse: noReuse ?? this.noReuse,
      standardMem: standardMem ?? this.standardMem,
      keepRuntime: keepRuntime ?? this.keepRuntime,
      previewSrcW: previewSrcW ?? this.previewSrcW,
      previewSrcH: previewSrcH ?? this.previewSrcH,
      previewGpuOverride: previewGpuOverride ?? this.previewGpuOverride,
    );
  }
}

class RestoreFormNotifier extends Notifier<RestoreFormState> {
  @override
  RestoreFormState build() {
    Future<void>.microtask(_initDefaultLocalDir);
    return RestoreFormState();
  }

  Future<void> _initDefaultLocalDir() async {
    if (!kIsWeb && Platform.isAndroid) {
      try {
        final dir = await getExternalStorageDirectory() ??
            await getApplicationDocumentsDirectory();
        if (!ref.mounted) return;
        state = state.copyWith(localDir: p.join(dir.path, 'MV_Restore_Deck'));
      } catch (_) {}
    }
  }

  void applyPreset(String presetName) {
    final nextCfg = state.config
        .copyWith(qualityPreset: presetName)
        .withPresetApplied()
        .copyWith(qualityPreset: presetName);
    state = state.copyWith(config: nextCfg);
  }

  void updateConfig(
    PipelineConfig Function(PipelineConfig current) updater, {
    bool switchToCustomIfPreset = false,
  }) {
    var updated = updater(state.config);
    if (switchToCustomIfPreset && updated.qualityPreset != 'custom') {
      updated = updated.copyWith(qualityPreset: 'custom');
    }
    state = state.copyWith(config: updated);
  }

  void updateForm(RestoreFormState Function(RestoreFormState current) updater) {
    state = updater(state);
  }

  void setPreviewAspect(int w, int h) {
    state = state.copyWith(previewSrcW: w, previewSrcH: h);
  }
}

final restoreFormProvider =
    NotifierProvider<RestoreFormNotifier, RestoreFormState>(
  RestoreFormNotifier.new,
);

/// Live reactive pre-flight plan feeding the VFD Signal Monitor at 60/120fps.
final livePlanPreviewProvider = Provider<LivePlanPreview>((ref) {
  final f = ref.watch(restoreFormProvider);
  return computeLivePlanPreview(
    rawConfig: f.config,
    storageMode: f.storageMode,
    workDir: f.workDir,
    localDir: f.localDir,
    downloadDir: f.downloadDir,
    gpuLadder: f.gpuLadder,
    waitMinutes: f.waitMinutes,
    runtimeName: f.runtimeName,
    noReuse: f.noReuse,
    standardMem: f.standardMem,
    keepRuntime: f.keepRuntime,
    previewSrcW: f.previewSrcW,
    previewSrcH: f.previewSrcH,
    previewGpuOverride: f.previewGpuOverride,
  );
});

// ---------------------------------------------------------------------------
// Google Drive File Browser & Upload State
// ---------------------------------------------------------------------------

class DriveBrowserState {
  const DriveBrowserState({
    this.files = const <DriveFileEntry>[],
    this.loading = false,
    this.uploading = false,
    this.uploadProgress = 0.0,
    this.uploadFilename = '',
    this.error = '',
  });

  final List<DriveFileEntry> files;
  final bool loading;
  final bool uploading;
  final double uploadProgress;
  final String uploadFilename;
  final String error;

  DriveBrowserState copyWith({
    List<DriveFileEntry>? files,
    bool? loading,
    bool? uploading,
    double? uploadProgress,
    String? uploadFilename,
    String? error,
  }) {
    return DriveBrowserState(
      files: files ?? this.files,
      loading: loading ?? this.loading,
      uploading: uploading ?? this.uploading,
      uploadProgress: uploadProgress ?? this.uploadProgress,
      uploadFilename: uploadFilename ?? this.uploadFilename,
      error: error ?? this.error,
    );
  }
}

class DriveBrowserNotifier extends Notifier<DriveBrowserState> {
  @override
  DriveBrowserState build() => const DriveBrowserState();

  Future<void> refresh(
    String workDir, {
    bool audioOnly = false,
    bool dvdMode = false,
  }) async {
    state = state.copyWith(loading: true, error: '');
    try {
      final drive = ref.read(authProvider.notifier).requireDriveClient();
      final files = dvdMode
          ? await drive.listDvdSources(workDir)
          : await drive.listMediaFiles(workDir, audioOnly: audioOnly);
      if (!ref.mounted) return;
      state = state.copyWith(loading: false, files: files);
    } catch (e) {
      if (!ref.mounted) return;
      final msg = maskSecrets(e.toString());
      state = state.copyWith(loading: false, error: msg);
      ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
    }
  }

  Future<void> uploadLocalFile(
    File file,
    String workDir, {
    bool dvdMode = false,
  }) async {
    final fname = p.basename(file.path);
    state = state.copyWith(
      uploading: true,
      uploadProgress: 0.0,
      uploadFilename: fname,
      error: '',
    );
    try {
      final drive = ref.read(authProvider.notifier).requireDriveClient();
      final folderId = await drive.ensureFolderPath(workDir, create: true);
      await drive.uploadFileResumable(
        file,
        folderId,
        fname,
        onProgress: (sent, total) {
          if (total > 0 && ref.mounted) {
            state = state.copyWith(uploadProgress: sent / total);
          }
        },
      );
      if (!ref.mounted) return;
      state = state.copyWith(uploading: false, uploadProgress: 1.0);
      AeroSoundEngine.instance.play(AeroSoundCue.complete);
      ref.read(toastProvider.notifier).show(
            'Uploaded "$fname" to $workDir',
            level: AeroToastLevel.ok,
          );
      await refresh(workDir, dvdMode: dvdMode);
    } catch (e) {
      if (!ref.mounted) return;
      final msg = maskSecrets(e.toString());
      state = state.copyWith(uploading: false, error: msg);
      ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
    }
  }

  Future<void> uploadLocalDirectory(Directory dir, String workDir) async {
    final info = inspectLocalDvdDirectory(dir);
    if (info == null || info.files.isEmpty) {
      ref.read(toastProvider.notifier).show(
            'Selected folder contains no readable files.',
            level: AeroToastLevel.warn,
          );
      return;
    }
    final targetDir = info.resolvedDir;
    final folderName = p.basename(targetDir.path);
    state = state.copyWith(
      uploading: true,
      uploadProgress: 0.0,
      uploadFilename: '$folderName/ (0/${info.files.length})',
      error: '',
    );
    try {
      final drive = ref.read(authProvider.notifier).requireDriveClient();
      final uploadedName = await drive.uploadDirectoryResumable(
        targetDir,
        workDir,
        remoteFolderName: folderName.toUpperCase() == 'VIDEO_TS'
            ? 'VIDEO_TS'
            : folderName,
        onProgress: (fileIdx, totalFiles, fileName, sent, total) {
          if (!ref.mounted) return;
          final fileFrac = total > 0 ? sent / total : 1.0;
          final overall = ((fileIdx - 1) + fileFrac) / totalFiles;
          state = state.copyWith(
            uploadProgress: overall.clamp(0.0, 1.0),
            uploadFilename: '$folderName ($fileIdx/$totalFiles): $fileName',
          );
        },
      );
      if (!ref.mounted) return;
      state = state.copyWith(uploading: false, uploadProgress: 1.0);
      AeroSoundEngine.instance.play(AeroSoundCue.complete);
      ref.read(toastProvider.notifier).show(
            'Uploaded folder "$uploadedName/" (${info.files.length} files) to $workDir',
            level: AeroToastLevel.ok,
          );
      await refresh(workDir, dvdMode: true);
    } catch (e) {
      if (!ref.mounted) return;
      final msg = maskSecrets(e.toString());
      state = state.copyWith(uploading: false, error: msg);
      ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
    }
  }
}

final driveBrowserProvider =
    NotifierProvider<DriveBrowserNotifier, DriveBrowserState>(
  DriveBrowserNotifier.new,
);

// ---------------------------------------------------------------------------
// Jobs, Live VFD Console, Detached Re-Attach & Checkpoint Manager State
// ---------------------------------------------------------------------------

class JobsState {
  const JobsState({
    this.jobs = const <ManagedJob>[],
    this.selectedJobId,
    this.savedRecords = const <RemoteJobRecord>[],
    this.checkpoints = const <LocalCheckpointEntry>[],
    this.checkpointLog = '',
    this.checkpointBusy = false,
  });

  final List<ManagedJob> jobs;
  final String? selectedJobId;
  final List<RemoteJobRecord> savedRecords;
  final List<LocalCheckpointEntry> checkpoints;
  final String checkpointLog;
  final bool checkpointBusy;

  int get runningCount => jobs.where((j) => j.isActive).length;

  ManagedJob? get selectedJob {
    if (selectedJobId == null) return jobs.isNotEmpty ? jobs.first : null;
    for (final j in jobs) {
      if (j.jobId == selectedJobId) return j;
    }
    return jobs.isNotEmpty ? jobs.first : null;
  }

  JobsState copyWith({
    List<ManagedJob>? jobs,
    String? selectedJobId,
    List<RemoteJobRecord>? savedRecords,
    List<LocalCheckpointEntry>? checkpoints,
    String? checkpointLog,
    bool? checkpointBusy,
  }) {
    return JobsState(
      jobs: jobs ?? this.jobs,
      selectedJobId: selectedJobId ?? this.selectedJobId,
      savedRecords: savedRecords ?? this.savedRecords,
      checkpoints: checkpoints ?? this.checkpoints,
      checkpointLog: checkpointLog ?? this.checkpointLog,
      checkpointBusy: checkpointBusy ?? this.checkpointBusy,
    );
  }
}

class JobsNotifier extends Notifier<JobsState> {
  final Uuid _uuid = const Uuid();
  final Set<String> _detachedIds = <String>{};

  JobOrchestrator get _orchestrator => ref.read(jobOrchestratorProvider);

  @override
  JobsState build() {
    Future<void>.microtask(refreshSavedRecords);
    return const JobsState();
  }

  Future<void> refreshSavedRecords() async {
    try {
      final saved = await _orchestrator.listSavedJobRecords();
      if (!ref.mounted) return;
      state = state.copyWith(savedRecords: saved);
    } catch (_) {}
  }

  void selectJob(String jobId) {
    state = state.copyWith(selectedJobId: jobId);
  }

  void detachJob(String jobId) {
    _detachedIds.add(jobId);
    ref.read(toastProvider.notifier).show(
          'Detached local log monitor — Colab GPU continues running in the cloud.',
          level: AeroToastLevel.info,
        );
  }

  ManagedJob _registerJob(
    String kind,
    String title, {
    String storageMode = 'drive',
  }) {
    final now = DateTime.now().toUtc();
    final jid =
        'job_${now.hour.toString().padLeft(2, '0')}${now.minute.toString().padLeft(2, '0')}${now.second.toString().padLeft(2, '0')}_${_uuid.v4().substring(0, 6)}';
    final job = ManagedJob(
      jobId: jid,
      kind: kind,
      title: title,
      state: 'acquiring_gpu',
      createdAtUtc: now.toIso8601String(),
      updatedAtUtc: now.toIso8601String(),
      storageMode: storageMode,
    );
    state = state.copyWith(
      jobs: <ManagedJob>[job, ...state.jobs],
      selectedJobId: jid,
    );
    return job;
  }

  void _updateJob(String jobId, ManagedJob Function(ManagedJob j) updater) {
    if (!ref.mounted) return;
    state = state.copyWith(
      jobs: state.jobs.map((j) => j.jobId == jobId ? updater(j) : j).toList(),
    );
    final updated = state.jobs.firstWhere(
      (j) => j.jobId == jobId,
      orElse: () => state.jobs.first,
    );
    unawaited(
      NativeBridge.instance.updateJobNotification(
        title: updated.title,
        detail:
            '${updated.state.toUpperCase()} · ${updated.accelerator.isEmpty ? "Colab API" : updated.accelerator}'
            '${updated.completedChunks > 0 ? " · ${updated.completedChunks}${updated.totalChunks > 0 ? '/${updated.totalChunks}' : ''} chunks" : ""}',
        ongoing: updated.isActive,
        completedChunks: updated.completedChunks,
        totalChunks: updated.totalChunks,
        accelerator: updated.accelerator,
      ),
    );
  }

  void _appendLog(String jobId, String chunk) {
    if (chunk.isEmpty) return;
    final safe = maskSecrets(chunk);
    _updateJob(jobId, (j) => j.copyWith(log: j.log + safe));
  }

  Future<void> startRestoreJob() async {
    final form = ref.read(restoreFormProvider);
    final preview = ref.read(livePlanPreviewProvider);
    final cfg = preview.resolvedConfig;

    if (preview.gpuPlan.blockingErrors.isNotEmpty) {
      ref.read(toastProvider.notifier).show(
            'Blocked by GPU guardrail: ${preview.gpuPlan.blockingErrors.first}',
            level: AeroToastLevel.err,
          );
      return;
    }

    final localFiles = <File>[];
    var remoteInputSpec = form.config.inputVideo.trim();
    if (remoteInputSpec.isEmpty) remoteInputSpec = '1';

    if (form.storageMode == 'local') {
      final parts = remoteInputSpec
          .split(',')
          .map((s) => s.trim())
          .where((s) => s.isNotEmpty)
          .toList();
      for (final part in parts) {
        final f = File(part);
        if (!f.existsSync()) {
          ref.read(toastProvider.notifier).show(
                'Local input file not found: $part',
                level: AeroToastLevel.err,
              );
          return;
        }
        localFiles.add(f);
      }
      remoteInputSpec = localFiles.map((f) => p.basename(f.path)).join(',');
    }

    final title =
        'Restore ${p.basename(remoteInputSpec.split(',').first)} (${cfg.upscalerEngine} · ${cfg.targetRes})';
    final job = _registerJob('pipeline', title, storageMode: form.storageMode);
    ref.read(activeModuleProvider.notifier).select(StudioModule.jobs);

    unawaited(() async {
      try {
        final api = ref.read(authProvider.notifier).requireClient();
        if (form.storageMode == 'drive' && !api.creds.hasScope(driveScope)) {
          throw ColabAuthException(
            'Drive storage mode requires Google Drive OAuth scope. Re-sign in or switch to Local mode.',
          );
        }

        final ColabRuntime rt;
        if (form.runtimeName.trim().isNotEmpty) {
          _appendLog(
            job.jobId,
            '[Attach] Connecting to runtime ${form.runtimeName.trim()}...\n',
          );
          rt = await api.getRuntime(form.runtimeName.trim());
        } else {
          final ladder = parseGpuLadder(form.gpuLadder);
          final policy = GpuAcquisitionPolicy(
            gpuLadder: ladder,
            highMem: !form.standardMem,
            waitTimeoutSec: (form.waitMinutes * 60.0).clamp(10.0, 7200.0),
            reuseExisting: !form.noReuse,
          );
          rt = await api.acquireRuntime(
            policy,
            budgetOrder: cfg.qualityPreset == '1080p_balanced',
            onEvent: (msg) => _appendLog(job.jobId, '$msg\n'),
          );
        }

        _updateJob(
          job.jobId,
          (j) => j.copyWith(
            runtimeName: rt.name,
            accelerator: rt.runtimeSpec.accelerator,
            state: 'running',
          ),
        );

        final remotePayload = <String, dynamic>{
          'kind': 'pipeline',
          'storage_mode': form.storageMode,
          'drive_work_dir': form.workDir.trim().isEmpty
              ? 'MyDrive/upscale'
              : form.workDir.trim(),
          'quota_project': api.creds.quotaProject,
          'gpu_profile': cfg.gpuProfile,
          'pipeline_params': cfg.toRemotePipelineParams(remoteInputSpec),
        };

        final localDir = form.storageMode == 'local'
            ? Directory(form.localDir.trim().isEmpty
                ? './colab_api_output'
                : form.localDir.trim())
            : null;
        final dlDir = form.downloadDir.trim().isNotEmpty
            ? Directory(form.downloadDir.trim())
            : null;

        final (record, proxy) = await _orchestrator.launchRemoteJob(
          api: api,
          runtime: rt,
          jobPayload: remotePayload,
          storageMode: form.storageMode,
          localInputFiles: localFiles,
          localDir: localDir,
          downloadDir: dlDir,
          autoDisconnect: !form.keepRuntime,
          onLog: (line) => _appendLog(job.jobId, line),
        );
        _updateJob(job.jobId, (j) => j.copyWith(remoteJobId: record.jobId));
        await refreshSavedRecords();

        final res = await _orchestrator.monitorRemoteJob(
          api: api,
          record: record,
          proxy: proxy,
          onLog: (chunk) => _appendLog(job.jobId, chunk),
          onProgress: (done, total, _) {
            _updateJob(
              job.jobId,
              (j) => j.copyWith(completedChunks: done, totalChunks: total),
            );
          },
          isDetached: () => _detachedIds.contains(job.jobId),
        );

        _finishJobFromMonitor(job.jobId, res);
      } catch (e) {
        final msg = maskSecrets(e.toString());
        AeroSoundEngine.instance.play(AeroSoundCue.warn);
        _updateJob(
          job.jobId,
          (j) => j.copyWith(
            state: 'failed',
            error: msg,
            log: '${j.log}\n[ERROR] $msg\n',
          ),
        );
      } finally {
        _detachedIds.remove(job.jobId);
        if (ref.mounted) {
          unawaited(ref.read(authProvider.notifier).refreshRuntimes(quiet: true));
        }
      }
    }());
  }

  Future<void> startToolJob({
    required String toolName,
    required String storageMode,
    required String gpuLadder,
    required Map<String, dynamic> toolParams,
    bool keepRuntime = false,
  }) async {
    final form = ref.read(restoreFormProvider);
    final params = Map<String, dynamic>.from(toolParams);
    if (toolName == 'mv' || toolName == 'compare') {
      params.putIfAbsent('display_inline', () => false);
    }

    final localFiles = <File>[];
    final localRelativeFiles = <String, File>{};
    if (storageMode == 'local') {
      for (final key in const <String>[
        'input_video',
        'source_path',
        'before_video',
        'after_video',
        'external_audio',
      ]) {
        final raw = (params[key] ?? '').toString().trim();
        if (raw.isEmpty) continue;

        final dvdFolder = key == 'source_path' ? inspectLocalDvdPath(raw) : null;
        if (dvdFolder != null) {
          if (dvdFolder.files.isEmpty) {
            ref.read(toastProvider.notifier).show(
                  'Selected VIDEO_TS folder contains no readable files: $raw',
                  level: AeroToastLevel.err,
                );
            return;
          }
          for (final child in dvdFolder.files) {
            localRelativeFiles['VIDEO_TS/${p.basename(child.path)}'] = child;
          }
          params[key] = '$remoteWorkRoot/VIDEO_TS';
          continue;
        }

        final f = File(raw);
        if (f.existsSync()) {
          if (!localFiles.any((e) => e.path == f.path)) localFiles.add(f);
          params[key] = p.basename(f.path);
        }
      }
    }

    final actionLbl = (params['action'] ?? params['mode'] ?? 'run').toString();
    final job = _registerJob(
      'tool',
      'Tool · $toolName ($actionLbl)',
      storageMode: storageMode,
    );
    ref.read(activeModuleProvider.notifier).select(StudioModule.jobs);

    unawaited(() async {
      try {
        final api = ref.read(authProvider.notifier).requireClient();
        final ladder = parseGpuLadder(gpuLadder.isEmpty ? 'NONE' : gpuLadder);
        final policy = GpuAcquisitionPolicy(
          gpuLadder: ladder,
          highMem: true,
          waitTimeoutSec: 600.0,
          reuseExisting: true,
        );
        final rt = await api.acquireRuntime(
          policy,
          onEvent: (msg) => _appendLog(job.jobId, '$msg\n'),
        );
        _updateJob(
          job.jobId,
          (j) => j.copyWith(
            runtimeName: rt.name,
            accelerator: rt.runtimeSpec.accelerator,
            state: 'running',
          ),
        );

        final remotePayload = <String, dynamic>{
          'kind': 'tool',
          'tool_name': toolName,
          'tool_params': params,
          'storage_mode': storageMode,
          'drive_work_dir': form.workDir.trim().isEmpty
              ? 'MyDrive/upscale'
              : form.workDir.trim(),
          'quota_project': api.creds.quotaProject,
        };

        final localDir = storageMode == 'local'
            ? Directory(form.localDir.trim().isEmpty
                ? './colab_api_output'
                : form.localDir.trim())
            : null;
        final dlDir = form.downloadDir.trim().isNotEmpty
            ? Directory(form.downloadDir.trim())
            : null;

        final (record, proxy) = await _orchestrator.launchRemoteJob(
          api: api,
          runtime: rt,
          jobPayload: remotePayload,
          storageMode: storageMode,
          localInputFiles: localFiles,
          localRelativeFiles: localRelativeFiles,
          localDir: localDir,
          downloadDir: dlDir,
          autoDisconnect: !keepRuntime,
          onLog: (line) => _appendLog(job.jobId, line),
        );
        _updateJob(job.jobId, (j) => j.copyWith(remoteJobId: record.jobId));
        await refreshSavedRecords();

        final res = await _orchestrator.monitorRemoteJob(
          api: api,
          record: record,
          proxy: proxy,
          onLog: (chunk) => _appendLog(job.jobId, chunk),
          isDetached: () => _detachedIds.contains(job.jobId),
        );
        _finishJobFromMonitor(job.jobId, res);
      } catch (e) {
        final msg = maskSecrets(e.toString());
        AeroSoundEngine.instance.play(AeroSoundCue.warn);
        _updateJob(
          job.jobId,
          (j) => j.copyWith(
            state: 'failed',
            error: msg,
            log: '${j.log}\n[ERROR] $msg\n',
          ),
        );
      } finally {
        _detachedIds.remove(job.jobId);
        if (ref.mounted) {
          unawaited(ref.read(authProvider.notifier).refreshRuntimes(quiet: true));
        }
      }
    }());
  }

  Future<void> startAcquireGpuJob({
    required String gpuLadder,
    required double waitMinutes,
    bool standardMem = false,
    bool noReuse = false,
  }) async {
    final ladder = parseGpuLadder(gpuLadder);
    final job = _registerJob('acquire', 'Acquire GPU (${ladder.join(', ')})');
    ref.read(activeModuleProvider.notifier).select(StudioModule.jobs);

    unawaited(() async {
      try {
        final api = ref.read(authProvider.notifier).requireClient();
        final policy = GpuAcquisitionPolicy(
          gpuLadder: ladder,
          highMem: !standardMem,
          waitTimeoutSec: (waitMinutes * 60.0).clamp(10.0, 7200.0),
          reuseExisting: !noReuse,
        );
        final rt = await api.acquireRuntime(
          policy,
          onEvent: (msg) => _appendLog(job.jobId, '$msg\n'),
        );
        _appendLog(
          job.jobId,
          '\n[OK] Runtime Ready: ${rt.name} (${rt.runtimeSpec.label})\n'
          '     Browser URL  : ${rt.browserUrl}\n',
        );
        AeroSoundEngine.instance.play(AeroSoundCue.complete);
        _updateJob(
          job.jobId,
          (j) => j.copyWith(
            runtimeName: rt.name,
            accelerator: rt.runtimeSpec.accelerator,
            state: 'succeeded',
          ),
        );
        if (ref.mounted) {
          await ref.read(authProvider.notifier).refreshRuntimes(quiet: true);
        }
      } catch (e) {
        final msg = maskSecrets(e.toString());
        AeroSoundEngine.instance.play(AeroSoundCue.warn);
        _updateJob(
          job.jobId,
          (j) => j.copyWith(
            state: 'failed',
            error: msg,
            log: '${j.log}\n[ERROR] $msg\n',
          ),
        );
      }
    }());
  }

  Future<void> attachSavedJob(String remoteJobId) async {
    try {
      final rec = await _orchestrator.loadJobRecord(remoteJobId);
      final job = _registerJob(
        'attach',
        'Attach · ${rec.jobId} (${rec.specSummary})',
        storageMode: rec.storageMode,
      );
      _updateJob(
        job.jobId,
        (j) => j.copyWith(
          runtimeName: rec.runtimeName,
          accelerator: rec.accelerator,
          remoteJobId: rec.jobId,
          state: 'running',
        ),
      );
      ref.read(activeModuleProvider.notifier).select(StudioModule.jobs);

      unawaited(() async {
        try {
          final api = ref.read(authProvider.notifier).requireClient();
          final res = await _orchestrator.monitorRemoteJob(
            api: api,
            record: rec,
            onLog: (chunk) => _appendLog(job.jobId, chunk),
            onProgress: (done, total, _) {
              _updateJob(
                job.jobId,
                (j) => j.copyWith(completedChunks: done, totalChunks: total),
              );
            },
            isDetached: () => _detachedIds.contains(job.jobId),
          );
          _finishJobFromMonitor(job.jobId, res);
        } catch (e) {
          final msg = maskSecrets(e.toString());
          AeroSoundEngine.instance.play(AeroSoundCue.warn);
          _updateJob(
            job.jobId,
            (j) => j.copyWith(
              state: 'failed',
              error: msg,
              log: '${j.log}\n[ERROR] $msg\n',
            ),
          );
        } finally {
          _detachedIds.remove(job.jobId);
          if (ref.mounted) {
            unawaited(
              ref.read(authProvider.notifier).refreshRuntimes(quiet: true),
            );
          }
        }
      }());
    } catch (e) {
      ref.read(toastProvider.notifier).show(
            'Attach failed: ${maskSecrets(e.toString())}',
            level: AeroToastLevel.err,
          );
    }
  }

  Future<void> runCheckpointAction({
    required String location,
    required String directory,
    required String action,
    required String targetRunId,
    required bool confirmDelete,
  }) async {
    state = state.copyWith(checkpointBusy: true);
    try {
      final svc = ref.read(checkpointServiceProvider);
      final CheckpointOperationResult res;
      if (location == 'drive') {
        final drive = ref.read(authProvider.notifier).requireDriveClient();
        res = await svc.manageDriveCheckpoints(
          drive: drive,
          workDir: directory,
          action: action,
          targetRunId: targetRunId,
          confirmDelete: confirmDelete,
        );
      } else {
        res = await svc.manageLocalCheckpoints(
          workDir: directory,
          action: action,
          targetRunId: targetRunId,
          confirmDelete: confirmDelete,
        );
      }
      if (!ref.mounted) return;
      state = state.copyWith(
        checkpointBusy: false,
        checkpoints: res.entries,
        checkpointLog: res.log,
      );
      ref.read(toastProvider.notifier).show(
            res.deletedCount > 0
                ? 'Deleted ${res.deletedCount} checkpoint folder(s).'
                : 'Checkpoint scan complete (${res.entries.length} found).',
            level: AeroToastLevel.ok,
          );
    } catch (e) {
      if (!ref.mounted) return;
      final msg = maskSecrets(e.toString());
      state = state.copyWith(checkpointBusy: false, checkpointLog: '[ERROR] $msg');
      ref.read(toastProvider.notifier).show(msg, level: AeroToastLevel.err);
    }
  }

  void _finishJobFromMonitor(String jobId, JobMonitorResult res) {
    final outputs = res.downloadedOutputs.isNotEmpty
        ? res.downloadedOutputs
        : ((res.status['outputs'] as List?) ?? const <dynamic>[])
            .whereType<Map>()
            .map((o) => (o['filename'] ?? '').toString())
            .where((s) => s.isNotEmpty)
            .toList();

    if (res.state == 'succeeded') {
      AeroSoundEngine.instance.play(AeroSoundCue.complete);
    } else if (res.state == 'failed') {
      AeroSoundEngine.instance.play(AeroSoundCue.warn);
    }

    _updateJob(
      jobId,
      (j) => j.copyWith(
        state: res.state,
        outputs: outputs,
        outputsVerified: res.outputsVerified,
        disconnected: res.disconnected,
        completedChunks: res.completedChunks,
        totalChunks: res.totalChunks,
        error: res.state == 'failed'
            ? (res.status['error'] ?? 'Remote job failed.').toString()
            : '',
      ),
    );
  }
}

final jobsProvider = NotifierProvider<JobsNotifier, JobsState>(
  JobsNotifier.new,
);
