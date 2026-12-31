import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:material_ui/material_ui.dart';

import '../theme/aero_theme.dart';

/// Atmospheric Frutiger Aero / Windows Vista & 7 aurora & light-caustic canvas.
///
/// Uses the custom Impeller GLSL fragment shader (`assets/shaders/aero_aurora.frag`)
/// when [AeroGlassQuality.useShader] is enabled, with an immediate seamless
/// `CustomPainter` optical aurora fallback in Low-GPU mode or widget tests.
class AeroAmbientCanvas extends StatefulWidget {
  const AeroAmbientCanvas({
    super.key,
    required this.child,
    this.animate = true,
  });

  final Widget child;
  final bool animate;

  @override
  State<AeroAmbientCanvas> createState() => _AeroAmbientCanvasState();
}

class _AeroAmbientCanvasState extends State<AeroAmbientCanvas>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  ui.FragmentProgram? _program;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 36),
    );
    _loadShader();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final aero = AeroThemeData.of(context);
    final shouldAnimate =
        widget.animate && aero.quality != AeroGlassQuality.lowGpu;
    if (shouldAnimate && !_controller.isAnimating) {
      _controller.repeat();
    } else if (!shouldAnimate && _controller.isAnimating) {
      _controller.stop();
    }
  }

  Future<void> _loadShader() async {
    try {
      final prog =
          await ui.FragmentProgram.fromAsset('assets/shaders/aero_aurora.frag');
      if (mounted) {
        setState(() => _program = prog);
      }
    } catch (_) {
      // Fallback CustomPainter renders seamlessly if shader is unavailable
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final shouldAnimate =
        widget.animate && aero.quality != AeroGlassQuality.lowGpu;
    final useShader = aero.quality.useShader && _program != null;

    return Stack(
      fit: StackFit.expand,
      children: <Widget>[
        RepaintBoundary(
          child: !shouldAnimate
              ? CustomPaint(
                  painter: _AeroAuroraFallbackPainter(aero: aero, phase: 0.25),
                )
              : AnimatedBuilder(
                  animation: _controller,
                  builder: (context, _) {
                    final t = _controller.value * math.pi * 2;
                    if (useShader) {
                      return CustomPaint(
                        painter: _AeroShaderPainter(
                          program: _program!,
                          time: _controller.value * 36.0,
                          lightMode: aero.isDark ? 0.0 : 1.0,
                        ),
                      );
                    }
                    return CustomPaint(
                      painter: _AeroAuroraFallbackPainter(aero: aero, phase: t),
                    );
                  },
                ),
        ),
        widget.child,
      ],
    );
  }
}

class _AeroShaderPainter extends CustomPainter {
  const _AeroShaderPainter({
    required this.program,
    required this.time,
    required this.lightMode,
  });

  final ui.FragmentProgram program;
  final double time;
  final double lightMode;

  @override
  void paint(Canvas canvas, Size size) {
    final shader = program.fragmentShader()
      ..setFloat(0, size.width)
      ..setFloat(1, size.height)
      ..setFloat(2, time)
      ..setFloat(3, lightMode);
    canvas.drawRect(
      Offset.zero & size,
      Paint()..shader = shader,
    );
  }

  @override
  bool shouldRepaint(_AeroShaderPainter oldDelegate) =>
      oldDelegate.time != time || oldDelegate.lightMode != lightMode;
}

class _AeroAuroraFallbackPainter extends CustomPainter {
  const _AeroAuroraFallbackPainter({
    required this.aero,
    required this.phase,
  });

  final AeroThemeData aero;
  final double phase;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final bg = LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      colors: <Color>[aero.canvasTop, aero.canvasMid, aero.canvasBottom],
    );
    canvas.drawRect(rect, Paint()..shader = bg.createShader(rect));

    // Soft Frutiger Aero aurora blooms & caustic arcs
    final dx = math.sin(phase) * size.width * 0.04;
    final dy = math.cos(phase * 0.8) * size.height * 0.03;

    void paintOrb(Offset center, double radius, Color color) {
      final r = Rect.fromCircle(center: center, radius: radius);
      final paint = Paint()
        ..shader = RadialGradient(
          colors: <Color>[color, color.withValues(alpha: 0)],
        ).createShader(r);
      canvas.drawCircle(center, radius, paint);
    }

    if (aero.isDark) {
      paintOrb(
        Offset(size.width * 0.16 + dx, size.height * 0.14),
        size.longestSide * 0.42,
        const Color(0x361489C8),
      );
      paintOrb(
        Offset(size.width * 0.86, size.height * 0.28 + dy),
        size.longestSide * 0.38,
        const Color(0x281EE3CF),
      );
      paintOrb(
        Offset(size.width * 0.54 - dx, size.height * 0.90),
        size.longestSide * 0.44,
        const Color(0x2A1A599E),
      );
    } else {
      paintOrb(
        Offset(size.width * 0.18 + dx, size.height * 0.12),
        size.longestSide * 0.45,
        const Color(0x5248C2F8),
      );
      paintOrb(
        Offset(size.width * 0.84, size.height * 0.26 + dy),
        size.longestSide * 0.40,
        const Color(0x4545E3D8),
      );
      paintOrb(
        Offset(size.width * 0.50, size.height * 0.85),
        size.longestSide * 0.46,
        const Color(0x66FFFFFF),
      );
    }

    // Subtle crisp Aero glass horizon ribbon
    final ribbonPath = Path()
      ..moveTo(0, size.height * 0.34)
      ..quadraticBezierTo(
        size.width * 0.36,
        size.height * (0.20 + 0.03 * math.sin(phase)),
        size.width * 0.70,
        size.height * 0.32,
      )
      ..quadraticBezierTo(
        size.width * 0.88,
        size.height * 0.39,
        size.width,
        size.height * 0.26,
      )
      ..lineTo(size.width, size.height * 0.44)
      ..quadraticBezierTo(
        size.width * 0.55,
        size.height * 0.52,
        0,
        size.height * 0.42,
      )
      ..close();
    canvas.drawPath(
      ribbonPath,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[
            aero.isDark ? const Color(0x165EEAD4) : const Color(0x40FFFFFF),
            Colors.transparent,
          ],
        ).createShader(rect),
    );
  }

  @override
  bool shouldRepaint(_AeroAuroraFallbackPainter oldDelegate) =>
      oldDelegate.aero.mode != aero.mode ||
      oldDelegate.aero.quality != aero.quality ||
      oldDelegate.phase != phase;
}
