import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart';
import 'package:path/path.dart' as p;

/// Platform MethodChannel & EventChannel bridge connecting pure Dart to native
/// Android APIs (Foreground Service notifications, Launcher App Shortcuts,
/// SAF VIDEO_TS directory staging, Gravity/Tilt light-rig stream, synthesized
/// Aero AudioTrack cues, native Sharesheet, and edge-to-edge chrome sync).
class NativeBridge {
  NativeBridge._();
  static final NativeBridge instance = NativeBridge._();

  static const MethodChannel _channel =
      MethodChannel('io.mvrestore.mv_restore_deck/native');
  static const EventChannel _tiltChannel =
      EventChannel('io.mvrestore.mv_restore_deck/tilt');

  void Function(String action)? _onShortcutAction;

  /// Stream of normalized `(nx, ny)` device tilt vectors in `-1..1` on Android.
  Stream<(double, double)> get tiltStream {
    if (kIsWeb || !Platform.isAndroid) {
      return const Stream<(double, double)>.empty();
    }
    return _tiltChannel.receiveBroadcastStream().map((dynamic raw) {
      if (raw is List && raw.length >= 2) {
        final x = (raw[0] as num).toDouble().clamp(-1.0, 1.0);
        final y = (raw[1] as num).toDouble().clamp(-1.0, 1.0);
        return (x, y);
      }
      return (0.0, 0.0);
    });
  }

  /// Play a synthesized 2000s crystal glass audio cue on Android (`click`, `switch`, `complete`, `warn`).
  Future<void> playAeroSound(String kind) async {
    if (kIsWeb || !Platform.isAndroid) return;
    try {
      await _channel.invokeMethod<void>(
        'playAeroSound',
        <String, dynamic>{'kind': kind},
      );
    } catch (_) {}
  }

  /// Register callback for Android Launcher App Shortcuts (`quick_restore`,
  /// `active_jobs`, `stop_all_gpus`).
  void initShortcutListener(void Function(String action) onShortcut) {
    _onShortcutAction = onShortcut;
    if (kIsWeb || !Platform.isAndroid) return;
    _channel.setMethodCallHandler((MethodCall call) async {
      if (call.method == 'onAppShortcut') {
        final action = call.arguments?.toString() ?? '';
        if (action.isNotEmpty) {
          _onShortcutAction?.call(action);
        }
      }
    });
    _channel.invokeMethod<String>('consumeInitialShortcut').then((action) {
      if (action != null && action.isNotEmpty) {
        _onShortcutAction?.call(action);
      }
    }).catchError((_) {});
  }

  /// Start or update the Android Foreground Service persistent job notification.
  Future<void> updateJobNotification({
    required String title,
    required String detail,
    required bool ongoing,
    int completedChunks = 0,
    int totalChunks = 0,
    String accelerator = '',
  }) async {
    if (kIsWeb || !Platform.isAndroid) return;
    try {
      await _channel.invokeMethod<void>(
        'updateJobNotification',
        <String, dynamic>{
          'title': title,
          'detail': detail,
          'ongoing': ongoing,
          'completedChunks': completedChunks,
          'totalChunks': totalChunks,
          'accelerator': accelerator,
        },
      );
    } catch (_) {}
  }

  Future<void> clearJobNotification() async {
    if (kIsWeb || !Platform.isAndroid) return;
    try {
      await _channel.invokeMethod<void>('clearJobNotification');
    } catch (_) {}
  }

  void syncSystemBars({required bool isDark}) {
    SystemChrome.setSystemUIOverlayStyle(
      SystemUiOverlayStyle(
        statusBarColor: const Color(0x00000000),
        systemNavigationBarColor: const Color(0x00000000),
        statusBarIconBrightness: isDark ? Brightness.light : Brightness.dark,
        statusBarBrightness: isDark ? Brightness.dark : Brightness.light,
        systemNavigationBarIconBrightness:
            isDark ? Brightness.light : Brightness.dark,
      ),
    );
  }

  Future<void> shareText({required String subject, required String text}) async {
    if (!kIsWeb && Platform.isAndroid) {
      try {
        await _channel.invokeMethod<void>(
          'shareText',
          <String, dynamic>{'subject': subject, 'text': text},
        );
        return;
      } catch (_) {}
    }
    await Clipboard.setData(ClipboardData(text: text));
  }

  Future<void> shareFile(String filePath, {String? text}) async {
    if (kIsWeb) return;
    if (Platform.isAndroid) {
      try {
        await _channel.invokeMethod<void>(
          'shareFile',
          <String, dynamic>{'path': filePath, 'text': text ?? ''},
        );
        return;
      } catch (_) {}
    }
    try {
      if (Platform.isMacOS) {
        await Process.start('open', <String>['-R', filePath]);
      } else if (Platform.isWindows) {
        await Process.start(
          'explorer',
          <String>['/select,${filePath.replaceAll('/', '\\')}'],
        );
      } else if (Platform.isLinux) {
        await Process.start('xdg-open', <String>[p.dirname(filePath)]);
      }
    } catch (_) {
      await Clipboard.setData(ClipboardData(text: filePath));
    }
  }

  /// Resolve an Android SAF `content://` tree URI into a readable local directory.
  Future<String?> stageAndroidDirectoryUri(String treeUri) async {
    if (kIsWeb || !Platform.isAndroid) return null;
    return _channel.invokeMethod<String>(
      'stageAndroidDirectoryUri',
      <String, dynamic>{'uri': treeUri},
    );
  }
}
