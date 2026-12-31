import 'dart:async';
import 'dart:ui' as ui;

import 'package:flutter/widgets.dart';

import '../state/native_bridge.dart';
import '../theme/aero_theme.dart';

/// Unified 3D virtual light source & optical glass refraction shader host.
///
/// Drives every Aero Glass window bezel, anisotropic bevel glint, parallax glare
/// streak, touch caustic bloom, and VFD screen reflection from ONE coherent
/// light rig controlled by:
/// - Android hardware gravity/tilt sensor (`NativeBridge.instance.tiltStream`)
/// - Desktop mouse cursor & touch pointer movement
/// - Live vertical scroll position across all 8 studio modules
class AeroLightController extends ChangeNotifier {
  AeroLightController();

  double _lightX = -0.22;
  double _lightY = -0.36;
  double _scrollPhase = 0.0;
  Offset? _pointerGlobal;
  ui.FragmentProgram? _refractProgram;

  double get lightX => _lightX;
  double get lightY => _lightY;
  double get scrollPhase => _scrollPhase;
  Offset? get pointerGlobal => _pointerGlobal;
  ui.FragmentProgram? get refractProgram => _refractProgram;

  Future<void> loadGlassRefractShader() async {
    if (_refractProgram != null) return;
    try {
      _refractProgram = await ui.FragmentProgram.fromAsset(
        'assets/shaders/aero_glass_refract.frag',
      );
      notifyListeners();
    } catch (_) {
      // Gracefully fall back to blur + directional bevel painter on unsupported runtimes
    }
  }

  void updateFromTilt(double nx, double ny) {
    final targetX = nx.clamp(-1.0, 1.0);
    final targetY = ny.clamp(-1.0, 1.0);
    if ((targetX - _lightX).abs() < 0.004 && (targetY - _lightY).abs() < 0.004) {
      return;
    }
    _lightX = targetX;
    _lightY = targetY;
    notifyListeners();
  }

  void updateFromPointer(Offset globalPos, Size viewport) {
    if (viewport.width <= 0 || viewport.height <= 0) return;
    final nx = ((globalPos.dx / viewport.width) * 2.0 - 1.0).clamp(-1.0, 1.0);
    final ny = ((globalPos.dy / viewport.height) * 2.0 - 1.0).clamp(-1.0, 1.0);
    _pointerGlobal = globalPos;
    // Smoothly blend cursor position into virtual 3D light vector
    _lightX = _lightX + (nx * 0.72 - _lightX) * 0.25;
    _lightY = _lightY + (ny * 0.72 - _lightY) * 0.25;
    notifyListeners();
  }

  void clearPointer() {
    if (_pointerGlobal == null) return;
    _pointerGlobal = null;
    notifyListeners();
  }

  void updateScroll(double pixels) {
    final next = (pixels / 720.0).clamp(-3.0, 6.0);
    if ((next - _scrollPhase).abs() < 0.003) return;
    _scrollPhase = next;
    notifyListeners();
  }
}

class AeroLightRigScope extends InheritedNotifier<AeroLightController> {
  const AeroLightRigScope({
    super.key,
    required AeroLightController controller,
    required super.child,
  }) : super(notifier: controller);

  static AeroLightController? maybeOf(BuildContext context) {
    return context
        .dependOnInheritedWidgetOfExactType<AeroLightRigScope>()
        ?.notifier;
  }
}

/// Top-level wrapper installed inside `AeroDeckShell` that automatically feeds
/// mouse/touch movement, scroll parallax, and Android gyroscope tilt into the
/// shared [AeroLightController] without blocking gestures or hurting `lowGpu`.
class AeroLightRigHost extends StatefulWidget {
  const AeroLightRigHost({
    super.key,
    required this.child,
  });

  final Widget child;

  @override
  State<AeroLightRigHost> createState() => _AeroLightRigHostState();
}

class _AeroLightRigHostState extends State<AeroLightRigHost> {
  final AeroLightController _controller = AeroLightController();
  StreamSubscription<(double, double)>? _tiltSub;
  bool _shaderLoadRequested = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final aero = AeroThemeData.of(context);
    if (aero.quality.enableShader) {
      if (!_shaderLoadRequested) {
        _shaderLoadRequested = true;
        _controller.loadGlassRefractShader();
      }
      _tiltSub ??= NativeBridge.instance.tiltStream.listen(
        (pair) => _controller.updateFromTilt(pair.$1, pair.$2),
        onError: (_) {},
      );
    } else {
      _tiltSub?.cancel();
      _tiltSub = null;
    }
  }

  @override
  void dispose() {
    _tiltSub?.cancel();
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final active = aero.quality.enableShader;

    Widget content = widget.child;
    if (active) {
      content = NotificationListener<ScrollUpdateNotification>(
        onNotification: (notification) {
          if (notification.metrics.axis == Axis.vertical) {
            _controller.updateScroll(notification.metrics.pixels);
          }
          return false;
        },
        child: Listener(
          behavior: HitTestBehavior.translucent,
          onPointerHover: (e) => _controller.updateFromPointer(
            e.position,
            MediaQuery.sizeOf(context),
          ),
          onPointerMove: (e) => _controller.updateFromPointer(
            e.position,
            MediaQuery.sizeOf(context),
          ),
          onPointerDown: (e) => _controller.updateFromPointer(
            e.position,
            MediaQuery.sizeOf(context),
          ),
          onPointerUp: (_) => _controller.clearPointer(),
          onPointerCancel: (_) => _controller.clearPointer(),
          child: content,
        ),
      );
    }

    return AeroLightRigScope(
      controller: _controller,
      child: content,
    );
  }
}
