import 'dart:math' as math;

import 'package:flutter/widgets.dart';

/// Custom-painted glossy 2000s Windows 7 / Frutiger Aero vector icons.
/// Zero Material Icons — every glyph is drawn natively via Flutter Impeller canvas
/// with crystal gradients, top glass meniscus highlights, and crisp vector strokes.
enum AeroGlyph {
  orbLogo,
  restorePrism,
  dvdDisc,
  folder,
  folderVideoTs,
  sourceTune,
  mvClean,
  compareSplit,
  audioWave,
  console,
  cloud,
  cloudUpload,
  power,
  settings,
  sun,
  moon,
  play,
  copy,
  refresh,
  check,
  warning,
  error,
  close,
  menu,
  vfd,
  link,
  unlink,
  trash,
  search,
  chevronDown,
  chevronRight,
  share,
  bolt,
  videoFile,
  tools,
  guide,
  login,
  logout,
  shield,
  storage,
}

class AeroIcon extends StatelessWidget {
  const AeroIcon(
    this.glyph, {
    super.key,
    this.size = 18,
    this.color,
    this.glossy = true,
  });

  final AeroGlyph glyph;
  final double size;
  final Color? color;
  final bool glossy;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: size,
      height: size,
      child: CustomPaint(
        painter: _AeroIconPainter(
          glyph: glyph,
          tint: color,
          glossy: glossy,
        ),
      ),
    );
  }
}

class _AeroIconPainter extends CustomPainter {
  const _AeroIconPainter({
    required this.glyph,
    required this.tint,
    required this.glossy,
  });

  final AeroGlyph glyph;
  final Color? tint;
  final bool glossy;

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final h = size.height;
    final cx = w / 2;
    final cy = h / 2;
    final r = math.min(w, h) / 2;
    final strokeColor = tint ?? const Color(0xFF0E3E6E);

    switch (glyph) {
      case AeroGlyph.orbLogo:
        _paintOrb(
          canvas,
          size,
          const <Color>[
            Color(0xFFC8FFF0),
            Color(0xFF39C8FF),
            Color(0xFF0B72D4),
            Color(0xFF042D66),
          ],
        );
        // Inner luminous crystal diamond prism
        final p = Path()
          ..moveTo(cx, h * 0.24)
          ..lineTo(w * 0.74, cy)
          ..lineTo(cx, h * 0.76)
          ..lineTo(w * 0.26, cy)
          ..close();
        canvas.drawPath(
          p,
          Paint()
            ..color = const Color(0xE6FFFFFF)
            ..style = PaintingStyle.stroke
            ..strokeWidth = math.max(1.2, w * 0.08),
        );
        canvas.drawCircle(
          Offset(cx, cy),
          w * 0.11,
          Paint()..color = const Color(0xF2FFFFFF),
        );

      case AeroGlyph.dvdDisc:
        if (!glossy) {
          final p = Paint()
            ..color = strokeColor
            ..style = PaintingStyle.stroke
            ..strokeWidth = math.max(1.3, w * 0.10);
          canvas.drawCircle(Offset(cx, cy), r * 0.82, p);
          canvas.drawCircle(Offset(cx, cy), r * 0.26, p);
          break;
        }
        // Classic iridescent glossy Windows 7 optical DVD disc
        final discRect = Rect.fromCircle(center: Offset(cx, cy), radius: r * 0.90);
        canvas.drawOval(
          discRect,
          Paint()
            ..shader = const SweepGradient(
              colors: <Color>[
                Color(0xFFEAF7FF),
                Color(0xFF7DD8FF),
                Color(0xFFB4F8DC),
                Color(0xFFE8D0FF),
                Color(0xFF8CCBFF),
                Color(0xFFEAF7FF),
              ],
            ).createShader(discRect),
        );
        canvas.drawCircle(
          Offset(cx, cy),
          r * 0.90,
          Paint()
            ..color = const Color(0xAA255E94)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.1,
        );
        // Center hub ring + spindle hole
        canvas.drawCircle(
          Offset(cx, cy),
          r * 0.34,
          Paint()..color = const Color(0xCCB8DCF6),
        );
        canvas.drawCircle(
          Offset(cx, cy),
          r * 0.18,
          Paint()..color = const Color(0xCC12385E),
        );
        _paintGlossCap(canvas, discRect);

      case AeroGlyph.folder:
      case AeroGlyph.folderVideoTs:
        // Authentic Windows 7 translucent Vista/7 glass folder!
        final back = RRect.fromLTRBR(
          w * 0.08,
          h * 0.22,
          w * 0.92,
          h * 0.86,
          Radius.circular(w * 0.09),
        );
        final tab = RRect.fromLTRBR(
          w * 0.08,
          h * 0.14,
          w * 0.46,
          h * 0.32,
          Radius.circular(w * 0.07),
        );
        final backPaint = Paint()
          ..shader = const LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: <Color>[Color(0xFFFFE58A), Color(0xFFEBB636)],
          ).createShader(back.outerRect);
        canvas.drawRRect(tab, backPaint);
        canvas.drawRRect(back, backPaint);

        if (glyph == AeroGlyph.folderVideoTs) {
          // Mini iridescent DVD peeking out of folder!
          final miniDisc = Rect.fromCircle(
            center: Offset(w * 0.62, h * 0.36),
            radius: w * 0.22,
          );
          canvas.drawOval(
            miniDisc,
            Paint()
              ..shader = const LinearGradient(
                colors: <Color>[Color(0xFF9CE8FF), Color(0xFF39A9F0), Color(0xFFA7F8DA)],
              ).createShader(miniDisc),
          );
        }

        // Translucent front Aero flap
        final front = RRect.fromLTRBR(
          w * 0.08,
          h * 0.38,
          w * 0.92,
          h * 0.86,
          Radius.circular(w * 0.09),
        );
        canvas.drawRRect(
          front,
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: <Color>[
                Color(0xF5FFF1A8),
                Color(0xF0F6C846),
                Color(0xF5D9991A),
              ],
            ).createShader(front.outerRect),
        );
        canvas.drawRRect(
          front,
          Paint()
            ..color = const Color(0xAA8C5D0A)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 0.9,
        );
        // Top gloss rim on folder flap
        canvas.drawLine(
          Offset(w * 0.14, h * 0.42),
          Offset(w * 0.86, h * 0.42),
          Paint()
            ..color = const Color(0xCCFFFFFF)
            ..strokeWidth = 1.0,
        );

      case AeroGlyph.restorePrism:
        if (!glossy) {
          final star = Path()
            ..moveTo(cx, h * 0.12)
            ..quadraticBezierTo(cx, cy, w * 0.88, cy)
            ..quadraticBezierTo(cx, cy, cx, h * 0.88)
            ..quadraticBezierTo(cx, cy, w * 0.12, cy)
            ..quadraticBezierTo(cx, cy, cx, h * 0.12)
            ..close();
          canvas.drawPath(star, Paint()..color = strokeColor);
          break;
        }
        // Luminous crystal 4-point Aero star + azure orb aura
        _paintOrb(
          canvas,
          size,
          const <Color>[
            Color(0xFFE0F9FF),
            Color(0xFF47C5FF),
            Color(0xFF0A6EC7),
          ],
        );
        final star = Path()
          ..moveTo(cx, h * 0.18)
          ..quadraticBezierTo(cx, cy, w * 0.82, cy)
          ..quadraticBezierTo(cx, cy, cx, h * 0.82)
          ..quadraticBezierTo(cx, cy, w * 0.18, cy)
          ..quadraticBezierTo(cx, cy, cx, h * 0.18)
          ..close();
        canvas.drawPath(star, Paint()..color = const Color(0xF5FFFFFF));

      case AeroGlyph.console:
        final rect = RRect.fromLTRBR(
          w * 0.08,
          h * 0.14,
          w * 0.92,
          h * 0.86,
          Radius.circular(w * 0.12),
        );
        canvas.drawRRect(
          rect,
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: <Color>[Color(0xFF1F3B57), Color(0xFF07131F)],
            ).createShader(rect.outerRect),
        );
        canvas.drawRRect(
          rect,
          Paint()
            ..color = const Color(0xCC6FB7E8)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.1,
        );
        final prompt = Path()
          ..moveTo(w * 0.24, h * 0.38)
          ..lineTo(w * 0.42, h * 0.50)
          ..lineTo(w * 0.24, h * 0.62);
        canvas.drawPath(
          prompt,
          Paint()
            ..color = const Color(0xFF4CE6FF)
            ..style = PaintingStyle.stroke
            ..strokeWidth = math.max(1.4, w * 0.09)
            ..strokeCap = StrokeCap.round
            ..strokeJoin = StrokeJoin.round,
        );
        canvas.drawLine(
          Offset(w * 0.50, h * 0.62),
          Offset(w * 0.74, h * 0.62),
          Paint()
            ..color = const Color(0xFF46F0A8)
            ..strokeWidth = math.max(1.4, w * 0.09)
            ..strokeCap = StrokeCap.round,
        );

      case AeroGlyph.cloud:
      case AeroGlyph.cloudUpload:
        final cloudPath = Path()
          ..addOval(Rect.fromCircle(center: Offset(w * 0.34, h * 0.56), radius: w * 0.22))
          ..addOval(Rect.fromCircle(center: Offset(w * 0.56, h * 0.44), radius: w * 0.26))
          ..addOval(Rect.fromCircle(center: Offset(w * 0.72, h * 0.58), radius: w * 0.19))
          ..addRRect(RRect.fromLTRBR(w * 0.28, h * 0.54, w * 0.76, h * 0.78, Radius.circular(w * 0.1)));
        if (!glossy) {
          canvas.drawPath(
            cloudPath,
            Paint()..color = strokeColor.withValues(alpha: 0.94),
          );
          if (glyph == AeroGlyph.cloudUpload) {
            final arrow = Paint()
              ..color = const Color(0xFF0A4D7A)
              ..style = PaintingStyle.stroke
              ..strokeWidth = math.max(1.4, w * 0.10)
              ..strokeCap = StrokeCap.round;
            canvas.drawLine(Offset(cx, h * 0.72), Offset(cx, h * 0.44), arrow);
            canvas.drawLine(Offset(cx - w * 0.11, h * 0.54), Offset(cx, h * 0.44), arrow);
            canvas.drawLine(Offset(cx + w * 0.11, h * 0.54), Offset(cx, h * 0.44), arrow);
          }
          break;
        }
        canvas.drawPath(
          cloudPath,
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: <Color>[Color(0xFFF0FAFF), Color(0xFF5DC4F7), Color(0xFF147FD1)],
            ).createShader(Offset.zero & size),
        );
        canvas.drawPath(
          cloudPath,
          Paint()
            ..color = const Color(0x990D4B82)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 0.9,
        );
        if (glyph == AeroGlyph.cloudUpload) {
          final arrow = Paint()
            ..color = const Color(0xFFFFFFFF)
            ..style = PaintingStyle.stroke
            ..strokeWidth = math.max(1.5, w * 0.1)
            ..strokeCap = StrokeCap.round;
          canvas.drawLine(Offset(cx, h * 0.72), Offset(cx, h * 0.42), arrow);
          canvas.drawLine(Offset(cx - w * 0.12, h * 0.53), Offset(cx, h * 0.42), arrow);
          canvas.drawLine(Offset(cx + w * 0.12, h * 0.53), Offset(cx, h * 0.42), arrow);
        }

      case AeroGlyph.power:
        if (glossy) {
          _paintOrb(
            canvas,
            size,
            const <Color>[Color(0xFFFFC5C2), Color(0xFFE84C46), Color(0xFF9E1614)],
          );
        }
        final fg = glossy ? const Color(0xFFFFFFFF) : strokeColor;
        final p = Paint()
          ..color = fg
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.5, w * 0.11)
          ..strokeCap = StrokeCap.round;
        canvas.drawArc(
          Rect.fromCircle(center: Offset(cx, cy + h * 0.03), radius: r * 0.46),
          -math.pi * 0.22,
          math.pi * 1.44,
          false,
          p,
        );
        canvas.drawLine(Offset(cx, h * 0.20), Offset(cx, h * 0.50), p);

      case AeroGlyph.audioWave:
        _paintOrb(
          canvas,
          size,
          const <Color>[Color(0xFFC0FFE8), Color(0xFF22CFA0), Color(0xFF0A7D62)],
        );
        final barPaint = Paint()
          ..color = const Color(0xF5FFFFFF)
          ..strokeWidth = math.max(1.5, w * 0.10)
          ..strokeCap = StrokeCap.round;
        final heights = <double>[0.22, 0.48, 0.34, 0.54, 0.24];
        for (var i = 0; i < heights.length; i++) {
          final bx = w * (0.26 + i * 0.12);
          final half = h * heights[i] * 0.48;
          canvas.drawLine(Offset(bx, cy - half), Offset(bx, cy + half), barPaint);
        }

      case AeroGlyph.compareSplit:
        final rect = RRect.fromLTRBR(
          w * 0.10,
          h * 0.18,
          w * 0.90,
          h * 0.82,
          Radius.circular(w * 0.10),
        );
        final leftRect = RRect.fromLTRBR(
          w * 0.10,
          h * 0.18,
          cx,
          h * 0.82,
          Radius.circular(w * 0.10),
        );
        canvas.drawRRect(
          rect,
          Paint()
            ..shader = const LinearGradient(
              colors: <Color>[Color(0xFF47C5FF), Color(0xFF1CC998)],
            ).createShader(rect.outerRect),
        );
        canvas.drawRRect(leftRect, Paint()..color = const Color(0xCC21415E));
        canvas.drawLine(
          Offset(cx, h * 0.12),
          Offset(cx, h * 0.88),
          Paint()
            ..color = const Color(0xFFFFFFFF)
            ..strokeWidth = math.max(1.5, w * 0.09),
        );
        canvas.drawRRect(
          rect,
          Paint()
            ..color = const Color(0xAA0F3D68)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.0,
        );

      case AeroGlyph.sourceTune:
      case AeroGlyph.tools:
        final lineP = Paint()
          ..color = strokeColor
          ..strokeWidth = math.max(1.4, w * 0.09)
          ..strokeCap = StrokeCap.round;
        for (final row in <({double y, double knobX})>[
          (y: 0.28, knobX: 0.36),
          (y: 0.50, knobX: 0.68),
          (y: 0.72, knobX: 0.44),
        ]) {
          canvas.drawLine(Offset(w * 0.14, h * row.y), Offset(w * 0.86, h * row.y), lineP);
          final knob = Rect.fromCircle(
            center: Offset(w * row.knobX, h * row.y),
            radius: w * 0.12,
          );
          canvas.drawOval(
            knob,
            Paint()
              ..shader = const LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: <Color>[Color(0xFFE0F6FF), Color(0xFF1590E8)],
              ).createShader(knob),
          );
          canvas.drawOval(
            knob,
            Paint()
              ..color = const Color(0xAA0C4980)
              ..style = PaintingStyle.stroke
              ..strokeWidth = 0.9,
          );
        }

      case AeroGlyph.mvClean:
        _paintOrb(
          canvas,
          size,
          const <Color>[Color(0xFFD8FFF4), Color(0xFF39D9C4), Color(0xFF0A859C)],
        );
        final wand = Paint()
          ..color = const Color(0xFFFFFFFF)
          ..strokeWidth = math.max(1.5, w * 0.10)
          ..strokeCap = StrokeCap.round;
        canvas.drawLine(Offset(w * 0.28, h * 0.72), Offset(w * 0.68, h * 0.32), wand);
        canvas.drawCircle(Offset(w * 0.70, h * 0.30), w * 0.09, Paint()..color = const Color(0xFFFFFFFF));

      case AeroGlyph.vfd:
        final rect = RRect.fromLTRBR(
          w * 0.08,
          h * 0.20,
          w * 0.92,
          h * 0.80,
          Radius.circular(w * 0.12),
        );
        canvas.drawRRect(rect, Paint()..color = const Color(0xFF081624));
        canvas.drawRRect(
          rect,
          Paint()
            ..color = const Color(0xCC70C6F5)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.1,
        );
        final wave = Path()
          ..moveTo(w * 0.16, cy)
          ..lineTo(w * 0.32, cy)
          ..lineTo(w * 0.42, h * 0.30)
          ..lineTo(w * 0.54, h * 0.70)
          ..lineTo(w * 0.66, cy)
          ..lineTo(w * 0.84, cy);
        canvas.drawPath(
          wave,
          Paint()
            ..color = const Color(0xFF45E8FF)
            ..style = PaintingStyle.stroke
            ..strokeWidth = math.max(1.4, w * 0.09)
            ..strokeCap = StrokeCap.round
            ..strokeJoin = StrokeJoin.round,
        );

      case AeroGlyph.sun:
        canvas.drawCircle(
          Offset(cx, cy),
          r * 0.42,
          Paint()
            ..shader = const RadialGradient(
              colors: <Color>[Color(0xFFFFF8B8), Color(0xFFFFB82E)],
            ).createShader(Offset.zero & size),
        );
        final rayP = Paint()
          ..color = const Color(0xFFF59E0B)
          ..strokeWidth = math.max(1.3, w * 0.08)
          ..strokeCap = StrokeCap.round;
        for (var i = 0; i < 8; i++) {
          final a = i * math.pi / 4;
          canvas.drawLine(
            Offset(cx + math.cos(a) * r * 0.56, cy + math.sin(a) * r * 0.56),
            Offset(cx + math.cos(a) * r * 0.82, cy + math.sin(a) * r * 0.82),
            rayP,
          );
        }

      case AeroGlyph.moon:
        final path = Path()
          ..addOval(Rect.fromCircle(center: Offset(cx, cy), radius: r * 0.72));
        final cut = Path()
          ..addOval(Rect.fromCircle(center: Offset(cx + r * 0.34, cy - r * 0.24), radius: r * 0.62));
        canvas.drawPath(
          Path.combine(PathOperation.difference, path, cut),
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: <Color>[Color(0xFFE0F4FF), Color(0xFF56B7FA)],
            ).createShader(Offset.zero & size),
        );

      case AeroGlyph.play:
        final tri = Path()
          ..moveTo(w * 0.28, h * 0.18)
          ..lineTo(w * 0.82, cy)
          ..lineTo(w * 0.28, h * 0.82)
          ..close();
        canvas.drawPath(tri, Paint()..color = strokeColor);

      case AeroGlyph.copy:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.3, w * 0.09);
        canvas.drawRRect(
          RRect.fromLTRBR(w * 0.32, h * 0.28, w * 0.84, h * 0.86, Radius.circular(w * 0.08)),
          p,
        );
        canvas.drawRRect(
          RRect.fromLTRBR(w * 0.16, h * 0.14, w * 0.68, h * 0.72, Radius.circular(w * 0.08)),
          p,
        );

      case AeroGlyph.refresh:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.4, w * 0.10)
          ..strokeCap = StrokeCap.round;
        canvas.drawArc(
          Rect.fromCircle(center: Offset(cx, cy), radius: r * 0.64),
          -math.pi * 0.35,
          math.pi * 1.55,
          false,
          p,
        );
        final head = Path()
          ..moveTo(w * 0.64, h * 0.16)
          ..lineTo(w * 0.82, h * 0.28)
          ..lineTo(w * 0.62, h * 0.38);
        canvas.drawPath(head, p);

      case AeroGlyph.check:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.6, w * 0.12)
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round;
        final path = Path()
          ..moveTo(w * 0.20, h * 0.52)
          ..lineTo(w * 0.42, h * 0.74)
          ..lineTo(w * 0.82, h * 0.26);
        canvas.drawPath(path, p);

      case AeroGlyph.warning:
        final tri = Path()
          ..moveTo(cx, h * 0.14)
          ..lineTo(w * 0.90, h * 0.86)
          ..lineTo(w * 0.10, h * 0.86)
          ..close();
        canvas.drawPath(
          tri,
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: <Color>[Color(0xFFFFEA78), Color(0xFFF59E0B)],
            ).createShader(Offset.zero & size),
        );
        canvas.drawPath(
          tri,
          Paint()
            ..color = const Color(0xFF8C5300)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.0,
        );
        canvas.drawLine(
          Offset(cx, h * 0.38),
          Offset(cx, h * 0.64),
          Paint()
            ..color = const Color(0xFF2B1900)
            ..strokeWidth = math.max(1.5, w * 0.10)
            ..strokeCap = StrokeCap.round,
        );
        canvas.drawCircle(
          Offset(cx, h * 0.75),
          math.max(1.1, w * 0.06),
          Paint()..color = const Color(0xFF2B1900),
        );

      case AeroGlyph.error:
        _paintOrb(
          canvas,
          size,
          const <Color>[Color(0xFFFFC5C5), Color(0xFFE63946), Color(0xFF94111C)],
        );
        final xPaint = Paint()
          ..color = const Color(0xFFFFFFFF)
          ..strokeWidth = math.max(1.5, w * 0.10)
          ..strokeCap = StrokeCap.round;
        canvas.drawLine(Offset(w * 0.32, h * 0.32), Offset(w * 0.68, h * 0.68), xPaint);
        canvas.drawLine(Offset(w * 0.68, h * 0.32), Offset(w * 0.32, h * 0.68), xPaint);

      case AeroGlyph.close:
        final p = Paint()
          ..color = strokeColor
          ..strokeWidth = math.max(1.5, w * 0.11)
          ..strokeCap = StrokeCap.round;
        canvas.drawLine(Offset(w * 0.24, h * 0.24), Offset(w * 0.76, h * 0.76), p);
        canvas.drawLine(Offset(w * 0.76, h * 0.24), Offset(w * 0.24, h * 0.76), p);

      case AeroGlyph.menu:
        final p = Paint()
          ..color = strokeColor
          ..strokeWidth = math.max(1.5, w * 0.10)
          ..strokeCap = StrokeCap.round;
        canvas.drawLine(Offset(w * 0.18, h * 0.28), Offset(w * 0.82, h * 0.28), p);
        canvas.drawLine(Offset(w * 0.18, cy), Offset(w * 0.82, cy), p);
        canvas.drawLine(Offset(w * 0.18, h * 0.72), Offset(w * 0.82, h * 0.72), p);

      case AeroGlyph.chevronDown:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.5, w * 0.11)
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round;
        canvas.drawPath(
          Path()
            ..moveTo(w * 0.22, h * 0.36)
            ..lineTo(cx, h * 0.66)
            ..lineTo(w * 0.78, h * 0.36),
          p,
        );

      case AeroGlyph.chevronRight:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.5, w * 0.11)
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round;
        canvas.drawPath(
          Path()
            ..moveTo(w * 0.36, h * 0.22)
            ..lineTo(w * 0.66, cy)
            ..lineTo(w * 0.36, h * 0.78),
          p,
        );

      case AeroGlyph.link:
      case AeroGlyph.unlink:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.4, w * 0.10)
          ..strokeCap = StrokeCap.round;
        canvas.drawRRect(
          RRect.fromLTRBR(w * 0.12, h * 0.34, w * 0.54, h * 0.66, Radius.circular(h * 0.16)),
          p,
        );
        canvas.drawRRect(
          RRect.fromLTRBR(w * 0.46, h * 0.34, w * 0.88, h * 0.66, Radius.circular(h * 0.16)),
          p,
        );
        if (glyph == AeroGlyph.unlink) {
          canvas.drawLine(Offset(w * 0.24, h * 0.18), Offset(w * 0.76, h * 0.82), p);
        }

      case AeroGlyph.trash:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.3, w * 0.09)
          ..strokeCap = StrokeCap.round;
        canvas.drawLine(Offset(w * 0.18, h * 0.26), Offset(w * 0.82, h * 0.26), p);
        canvas.drawLine(Offset(w * 0.36, h * 0.16), Offset(w * 0.64, h * 0.16), p);
        canvas.drawRRect(
          RRect.fromLTRBR(w * 0.26, h * 0.26, w * 0.74, h * 0.84, Radius.circular(w * 0.07)),
          p,
        );

      case AeroGlyph.search:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.5, w * 0.10)
          ..strokeCap = StrokeCap.round;
        canvas.drawCircle(Offset(w * 0.44, h * 0.44), r * 0.52, p);
        canvas.drawLine(Offset(w * 0.64, h * 0.64), Offset(w * 0.86, h * 0.86), p);

      case AeroGlyph.share:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.4, w * 0.09)
          ..strokeCap = StrokeCap.round;
        canvas.drawLine(Offset(w * 0.30, cy), Offset(w * 0.72, h * 0.26), p);
        canvas.drawLine(Offset(w * 0.30, cy), Offset(w * 0.72, h * 0.74), p);
        final dot = Paint()..color = strokeColor;
        canvas.drawCircle(Offset(w * 0.26, cy), w * 0.11, dot);
        canvas.drawCircle(Offset(w * 0.74, h * 0.24), w * 0.11, dot);
        canvas.drawCircle(Offset(w * 0.74, h * 0.76), w * 0.11, dot);

      case AeroGlyph.bolt:
        final path = Path()
          ..moveTo(w * 0.56, h * 0.10)
          ..lineTo(w * 0.22, h * 0.56)
          ..lineTo(w * 0.50, h * 0.56)
          ..lineTo(w * 0.42, h * 0.90)
          ..lineTo(w * 0.78, h * 0.44)
          ..lineTo(w * 0.50, h * 0.44)
          ..close();
        canvas.drawPath(path, Paint()..color = strokeColor);

      case AeroGlyph.videoFile:
        final rect = RRect.fromLTRBR(
          w * 0.14,
          h * 0.18,
          w * 0.86,
          h * 0.82,
          Radius.circular(w * 0.10),
        );
        canvas.drawRRect(
          rect,
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: <Color>[Color(0xFF7CD4FF), Color(0xFF147BD1)],
            ).createShader(rect.outerRect),
        );
        final tri = Path()
          ..moveTo(w * 0.40, h * 0.34)
          ..lineTo(w * 0.68, cy)
          ..lineTo(w * 0.40, h * 0.66)
          ..close();
        canvas.drawPath(tri, Paint()..color = const Color(0xFFFFFFFF));

      case AeroGlyph.settings:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.5, w * 0.11);
        canvas.drawCircle(Offset(cx, cy), r * 0.48, p);
        for (var i = 0; i < 6; i++) {
          final a = i * math.pi / 3;
          canvas.drawLine(
            Offset(cx + math.cos(a) * r * 0.56, cy + math.sin(a) * r * 0.56),
            Offset(cx + math.cos(a) * r * 0.84, cy + math.sin(a) * r * 0.84),
            p..strokeCap = StrokeCap.round,
          );
        }

      case AeroGlyph.guide:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.3, w * 0.09);
        canvas.drawRRect(
          RRect.fromLTRBR(w * 0.16, h * 0.14, w * 0.84, h * 0.86, Radius.circular(w * 0.08)),
          p,
        );
        canvas.drawLine(Offset(w * 0.30, h * 0.36), Offset(w * 0.70, h * 0.36), p);
        canvas.drawLine(Offset(w * 0.30, h * 0.54), Offset(w * 0.70, h * 0.54), p);
        canvas.drawLine(Offset(w * 0.30, h * 0.70), Offset(w * 0.56, h * 0.70), p);

      case AeroGlyph.login:
      case AeroGlyph.logout:
        final p = Paint()
          ..color = strokeColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = math.max(1.4, w * 0.10)
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round;
        canvas.drawPath(
          Path()
            ..moveTo(w * 0.48, h * 0.18)
            ..lineTo(w * 0.82, h * 0.18)
            ..lineTo(w * 0.82, h * 0.82)
            ..lineTo(w * 0.48, h * 0.82),
          p,
        );
        final arrowX = glyph == AeroGlyph.login ? w * 0.64 : w * 0.20;
        final tailX = glyph == AeroGlyph.login ? w * 0.18 : w * 0.62;
        canvas.drawLine(Offset(tailX, cy), Offset(arrowX, cy), p);
        final dir = glyph == AeroGlyph.login ? -1.0 : 1.0;
        canvas.drawLine(Offset(arrowX + dir * w * 0.14, cy - h * 0.14), Offset(arrowX, cy), p);
        canvas.drawLine(Offset(arrowX + dir * w * 0.14, cy + h * 0.14), Offset(arrowX, cy), p);

      case AeroGlyph.shield:
        final s = Path()
          ..moveTo(cx, h * 0.12)
          ..lineTo(w * 0.84, h * 0.26)
          ..lineTo(w * 0.80, h * 0.60)
          ..quadraticBezierTo(cx, h * 0.90, cx, h * 0.90)
          ..quadraticBezierTo(cx, h * 0.90, w * 0.20, h * 0.60)
          ..lineTo(w * 0.16, h * 0.26)
          ..close();
        canvas.drawPath(
          s,
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: <Color>[Color(0xFF9DF7D4), Color(0xFF14B881)],
            ).createShader(Offset.zero & size),
        );
        canvas.drawPath(
          s,
          Paint()
            ..color = const Color(0xAA0A6949)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.0,
        );

      case AeroGlyph.storage:
        final box = RRect.fromLTRBR(
          w * 0.12,
          h * 0.24,
          w * 0.88,
          h * 0.78,
          Radius.circular(w * 0.10),
        );
        canvas.drawRRect(
          box,
          Paint()
            ..shader = const LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: <Color>[Color(0xFFEAF4FC), Color(0xFF8FB4D4)],
            ).createShader(box.outerRect),
        );
        canvas.drawRRect(
          box,
          Paint()
            ..color = const Color(0xAA265480)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.0,
        );
        canvas.drawCircle(
          Offset(w * 0.72, h * 0.60),
          w * 0.08,
          Paint()..color = const Color(0xFF28E08B),
        );
    }
  }

  void _paintOrb(Canvas canvas, Size size, List<Color> colors) {
    final rect = Rect.fromCircle(
      center: Offset(size.width / 2, size.height / 2),
      radius: math.min(size.width, size.height) * 0.46,
    );
    canvas.drawOval(
      rect,
      Paint()
        ..shader = RadialGradient(
          center: const Alignment(-0.28, -0.32),
          radius: 0.95,
          colors: colors,
        ).createShader(rect),
    );
    canvas.drawOval(
      rect,
      Paint()
        ..color = const Color(0x99FFFFFF)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 0.9,
    );
    _paintGlossCap(canvas, rect);
  }

  void _paintGlossCap(Canvas canvas, Rect rect) {
    final cap = Rect.fromLTWH(
      rect.left + rect.width * 0.14,
      rect.top + rect.height * 0.07,
      rect.width * 0.72,
      rect.height * 0.40,
    );
    canvas.drawOval(
      cap,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[Color(0xB8FFFFFF), Color(0x05FFFFFF)],
        ).createShader(cap),
    );
  }

  @override
  bool shouldRepaint(covariant _AeroIconPainter oldDelegate) =>
      oldDelegate.glyph != glyph ||
      oldDelegate.tint != tint ||
      oldDelegate.glossy != glossy;
}
