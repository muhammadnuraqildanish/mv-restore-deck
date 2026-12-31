import 'package:flutter/widgets.dart';

import '../theme/aero_theme.dart';

/// Recessed Windows Media Player 11 / 2000s Broadcast VFD Hardware Display Well.
/// Pure `package:flutter/widgets.dart` — metallic chrome-glass outer bevel,
/// deep recessed smoked obsidian well, subtle diagonal glass reflection sheen,
/// and razor-sharp tabular `JetBrainsMono` telemetry.
class VfdSignalWell extends StatelessWidget {
  const VfdSignalWell({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(10),
    this.borderRadius = 5.0,
    this.accentColor,
    this.scanlines = true,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final double borderRadius;
  final Color? accentColor;
  final bool scanlines;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(borderRadius + 1),
        border: Border.all(
          color: accentColor ?? aero.vfdBevelOuter,
          width: 1.0,
        ),
        boxShadow: <BoxShadow>[
          BoxShadow(
            color: const Color(0x55FFFFFF),
            blurRadius: 0,
            offset: const Offset(0, 1),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(borderRadius),
        child: Stack(
          children: <Widget>[
            Positioned.fill(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: <Color>[aero.vfdBgTop, aero.vfdBgBottom],
                  ),
                ),
              ),
            ),
            if (scanlines)
              Positioned.fill(
                child: IgnorePointer(
                  child: CustomPaint(
                    painter: _VfdGlassScreenPainter(
                      borderColor: aero.vfdBevelInner,
                    ),
                  ),
                ),
              ),
            Padding(padding: padding, child: child),
          ],
        ),
      ),
    );
  }
}

class _VfdGlassScreenPainter extends CustomPainter {
  const _VfdGlassScreenPainter({required this.borderColor});
  final Color borderColor;

  @override
  void paint(Canvas canvas, Size size) {
    // 1. Subtle phosphor scanlines
    final linePaint = Paint()
      ..color = const Color(0x144AE2FF)
      ..strokeWidth = 0.55;
    for (double y = 2; y < size.height; y += 3.5) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), linePaint);
    }

    // 2. Crisp WMP11 glossy glass reflection across top 38% of screen
    final topGlint = Rect.fromLTWH(0, 0, size.width, size.height * 0.42);
    canvas.drawRect(
      topGlint,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[Color(0x1EFFFFFF), Color(0x00FFFFFF)],
        ).createShader(topGlint),
    );

    // 3. Recessed dark top inner shadow bevel
    canvas.drawRect(
      Rect.fromLTWH(0, 0, size.width, 6),
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[Color(0xAA000000), Color(0x00000000)],
        ).createShader(Rect.fromLTWH(0, 0, size.width, 6)),
    );
  }

  @override
  bool shouldRepaint(covariant _VfdGlassScreenPainter oldDelegate) =>
      oldDelegate.borderColor != borderColor;
}

class VfdMetricCell extends StatelessWidget {
  const VfdMetricCell({
    super.key,
    required this.label,
    required this.value,
    this.valueColor,
    this.subvalue,
  });

  final String label;
  final String value;
  final Color? valueColor;
  final String? subvalue;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Text(
          label.toUpperCase(),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: aeroMonoStyle(
            fontSize: 9.2,
            fontWeight: FontWeight.w600,
            color: const Color(0xFF7EA4C8),
          ),
        ),
        const SizedBox(height: 1.5),
        Text(
          value,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: aeroMonoStyle(
            fontSize: 13.0,
            fontWeight: FontWeight.w700,
            color: valueColor ?? aero.vfdCyan,
          ),
        ),
        if (subvalue != null)
          Text(
            subvalue!,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: aeroMonoStyle(
              fontSize: 9.6,
              color: const Color(0xFF9AC0E0),
            ),
          ),
      ],
    );
  }
}

class VfdBarMeter extends StatelessWidget {
  const VfdBarMeter({
    super.key,
    required this.label,
    required this.valueText,
    required this.fraction,
    this.danger = false,
  });

  final String label;
  final String valueText;
  final double fraction;
  final bool danger;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final pct = fraction.clamp(0.0, 1.0);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: <Widget>[
            Text(
              label,
              style: aeroMonoStyle(
                fontSize: 9.5,
                fontWeight: FontWeight.w600,
                color: const Color(0xFF83A8CC),
              ),
            ),
            Text(
              valueText,
              style: aeroMonoStyle(
                fontSize: 10.2,
                fontWeight: FontWeight.w700,
                color: danger ? aero.vfdCrimson : aero.vfdCyan,
              ),
            ),
          ],
        ),
        const SizedBox(height: 4),
        SizedBox(
          height: 8,
          child: CustomPaint(
            painter: _VfdMeterPainter(
              fraction: pct,
              fillStart: danger ? aero.vfdCrimson : aero.vfdCyan,
              fillEnd: danger ? const Color(0xFFFF9800) : aero.vfdEmerald,
            ),
          ),
        ),
      ],
    );
  }
}

class _VfdMeterPainter extends CustomPainter {
  const _VfdMeterPainter({
    required this.fraction,
    required this.fillStart,
    required this.fillEnd,
  });

  final double fraction;
  final Color fillStart;
  final Color fillEnd;

  @override
  void paint(Canvas canvas, Size size) {
    const segments = 20;
    const gap = 2.0;
    final segW = (size.width - gap * (segments - 1)) / segments;
    final lit = (fraction * segments).round().clamp(0, segments);
    for (var i = 0; i < segments; i++) {
      final x = i * (segW + gap);
      final r = RRect.fromRectAndRadius(
        Rect.fromLTWH(x, 0, segW, size.height),
        const Radius.circular(1.5),
      );
      if (i < lit) {
        final t = i / (segments - 1);
        final c = Color.lerp(fillStart, fillEnd, t)!;
        canvas.drawRRect(r, Paint()..color = c);
      } else {
        canvas.drawRRect(r, Paint()..color = const Color(0x2A4B76A0));
      }
    }
  }

  @override
  bool shouldRepaint(covariant _VfdMeterPainter oldDelegate) =>
      oldDelegate.fraction != fraction || oldDelegate.fillStart != fillStart;
}
