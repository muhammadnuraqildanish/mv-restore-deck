import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/widgets.dart';

import '../theme/aero_theme.dart';

/// Atmospheric Windows 7 Harmony / Frutiger Aero & Vista Ultimate Aurora backdrop.
/// Runs our Impeller GLSL fragment shader (`assets/shaders/aero_aurora.frag`)
/// in Full / Balanced Aero Glass mode and renders a vivid high-craft Frutiger
/// Aero canvas painter fallback in Low-GPU mode (and in headless widget tests)
/// so translucent BackdropFilter Aero frames ALWAYS refract visible color & light!
class AeroAmbientCanvas extends StatefulWidget {
  const AeroAmbientCanvas({
    super.key,
    required this.child,
  });

  final Widget child;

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
      duration: const Duration(seconds: 40),
    );
    _loadShader();
  }

  Future<void> _loadShader() async {
    try {
      final prog =
          await ui.FragmentProgram.fromAsset('assets/shaders/aero_aurora.frag');
      if (mounted) {
        setState(() => _program = prog);
      }
    } catch (_) {
      // Fallback CustomPainter handles rendering gracefully
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final aero = AeroThemeData.of(context);
    if (aero.quality.enableShader) {
      if (!_controller.isAnimating) _controller.repeat();
    } else {
      if (_controller.isAnimating) _controller.stop();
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
    final animate = aero.quality.enableShader;

    return Stack(
      fit: StackFit.expand,
      children: <Widget>[
        Positioned.fill(
          child: RepaintBoundary(
            child: animate
                ? AnimatedBuilder(
                    animation: _controller,
                    builder: (context, _) => CustomPaint(
                      painter: _FrutigerAeroWallpaperPainter(
                        program: _program,
                        timeSeconds: _controller.value * 40.0,
                        isDark: aero.isDark,
                      ),
                    ),
                  )
                : CustomPaint(
                    painter: _FrutigerAeroWallpaperPainter(
                      program: null,
                      timeSeconds: 3.5,
                      isDark: aero.isDark,
                    ),
                  ),
          ),
        ),
        widget.child,
      ],
    );
  }
}

class _FrutigerAeroWallpaperPainter extends CustomPainter {
  const _FrutigerAeroWallpaperPainter({
    required this.program,
    required this.timeSeconds,
    required this.isDark,
  });

  final ui.FragmentProgram? program;
  final double timeSeconds;
  final bool isDark;

  @override
  void paint(Canvas canvas, Size size) {
    if (program != null) {
      final shader = program!.fragmentShader();
      shader.setFloat(0, size.width);
      shader.setFloat(1, size.height);
      shader.setFloat(2, timeSeconds);
      shader.setFloat(3, isDark ? 0.0 : 1.0);
      canvas.drawRect(Offset.zero & size, Paint()..shader = shader);
      return;
    }

    // High-craft vector Frutiger Aero / Windows 7 Harmony fallback
    final rect = Offset.zero & size;
    final bgGradient = LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      stops: const <double>[0.0, 0.44, 0.78, 1.0],
      colors: isDark
          ? const <Color>[
              Color(0xFF041026),
              Color(0xFF072B52),
              Color(0xFF074256),
              Color(0xFF031120),
            ]
          : const <Color>[
              Color(0xFF0A63CE),
              Color(0xFF19A5EC),
              Color(0xFF33D4DB),
              Color(0xFF5AE3A4),
            ],
    );
    canvas.drawRect(rect, Paint()..shader = bgGradient.createShader(rect));

    // Sweeping silky Windows 7 Harmony aurora ribbons
    _drawSilkRibbon(
      canvas,
      size,
      yStart: 0.34,
      yMid: 0.14,
      yEnd: 0.46,
      thickness: size.height * 0.18,
      color: isDark ? const Color(0x661CA8FF) : const Color(0x709AF0FF),
      crestColor: isDark ? const Color(0x888AE6FF) : const Color(0xBBFFFFFF),
    );
    _drawSilkRibbon(
      canvas,
      size,
      yStart: 0.62,
      yMid: 0.44,
      yEnd: 0.72,
      thickness: size.height * 0.16,
      color: isDark ? const Color(0x6612E0A8) : const Color(0x66A8FFE2),
      crestColor: isDark ? const Color(0x777CFFE0) : const Color(0xAAFFFFFF),
    );

    // Floating glossy 3D Frutiger Aero water-glass bubbles / bokeh spheres
    final baseR = math.min(size.width, size.height);
    _drawGlassOrb(canvas, Offset(size.width * 0.16, size.height * 0.22), baseR * 0.14, isDark);
    _drawGlassOrb(canvas, Offset(size.width * 0.84, size.height * 0.30), baseR * 0.11, isDark);
    _drawGlassOrb(canvas, Offset(size.width * 0.72, size.height * 0.78), baseR * 0.18, isDark);
    _drawGlassOrb(canvas, Offset(size.width * 0.28, size.height * 0.72), baseR * 0.09, isDark);
  }

  void _drawSilkRibbon(
    Canvas canvas,
    Size size, {
    required double yStart,
    required double yMid,
    required double yEnd,
    required double thickness,
    required Color color,
    required Color crestColor,
  }) {
    final path = Path()
      ..moveTo(-20, size.height * yStart)
      ..quadraticBezierTo(
        size.width * 0.48,
        size.height * yMid,
        size.width + 20,
        size.height * yEnd,
      );
    canvas.drawPath(
      path,
      Paint()
        ..color = color
        ..style = PaintingStyle.stroke
        ..strokeWidth = thickness
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 28),
    );
    canvas.drawPath(
      path,
      Paint()
        ..color = crestColor
        ..style = PaintingStyle.stroke
        ..strokeWidth = 3.0
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 6),
    );
  }

  void _drawGlassOrb(Canvas canvas, Offset center, double radius, bool dark) {
    final rect = Rect.fromCircle(center: center, radius: radius);
    canvas.drawOval(
      rect,
      Paint()
        ..shader = RadialGradient(
          center: const Alignment(-0.35, -0.35),
          radius: 0.95,
          colors: dark
              ? const <Color>[
                  Color(0x558AE8FF),
                  Color(0x221DA3E8),
                  Color(0x443CE8D0),
                ]
              : const <Color>[
                  Color(0x99FFFFFF),
                  Color(0x3370E4FF),
                  Color(0x66A8FFF0),
                ],
        ).createShader(rect),
    );
    canvas.drawOval(
      rect,
      Paint()
        ..color = dark ? const Color(0x55A8ECFF) : const Color(0xAAFFFFFF)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.4,
    );
    // Crisp top-left meniscus glint
    final glint = Rect.fromCircle(
      center: Offset(center.dx - radius * 0.30, center.dy - radius * 0.32),
      radius: radius * 0.24,
    );
    canvas.drawOval(
      glint,
      Paint()
        ..color = dark ? const Color(0x66E4F8FF) : const Color(0xCCFFFFFF)
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 4),
    );
  }

  @override
  bool shouldRepaint(covariant _FrutigerAeroWallpaperPainter oldDelegate) =>
      oldDelegate.timeSeconds != timeSeconds ||
      oldDelegate.isDark != isDark ||
      oldDelegate.program != program;
}
