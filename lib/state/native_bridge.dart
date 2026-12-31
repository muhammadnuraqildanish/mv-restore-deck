import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart';
import 'package:share_plus/share_plus.dart';

/// Platform MethodChannel bridge connecting pure Dart to native Android APIs
/// (Foreground Service persistent job notifications, Launcher App Shortcuts,
/// edge-to-edge system chrome sync) and native Sharesheet across platforms.
class NativeBridge {
  NativeBridge._();
  static final NativeBridge instance = NativeBridge._();

  static const MethodChannel _channel =
      MethodChannel('io.mvrestore.mv_restore_deck/native');

  void Function(String action)? _onShortcutAction;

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
    // Query any launch shortcut passed on cold start
    _channel.invokeMethod<String>('consumeInitialShortcut').then((action) {
      if (action != null && action.isNotEmpty) {
        _onShortcutAction?.call(action);
      }
    }).catchError((_) {});
  }

  /// Start or update the Android Foreground Service persistent job notification
  /// so multi-hour Colab GPU runs & local chunk sync survive backgrounding.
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
    } catch (_) {
      // Safe no-op in tests or if channel unavailable
    }
  }

  /// Stop the Android Foreground Service notification cleanly.
  Future<void> clearJobNotification() async {
    if (kIsWeb || !Platform.isAndroid) return;
    try {
      await _channel.invokeMethod<void>('clearJobNotification');
    } catch (_) {}
  }

  /// Sync Android Edge-to-Edge system bar icon contrast with Aero Obsidian / Crystal.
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

  /// Share finished MP4/comparison PNG or CLI command via native OS Sharesheet.
  Future<void> shareText({required String subject, required String text}) async {
    await SharePlus.instance.share(ShareParams(text: text, subject: subject));
  }

  Future<void> shareFile(String filePath, {String? text}) async {
    await SharePlus.instance.share(
      ShareParams(files: <XFile>[XFile(filePath)], text: text),
    );
  }

  /// Resolve an Android SAF `content://` tree URI (from `FilePicker.pickDirectory`)
  /// into an app-readable local directory containing the staged `VIDEO_TS` files.
  Future<String?> stageAndroidDirectoryUri(String treeUri) async {
    if (kIsWeb || !Platform.isAndroid) return null;
    return _channel.invokeMethod<String>(
      'stageAndroidDirectoryUri',
      <String, dynamic>{'uri': treeUri},
    );
  }
}
