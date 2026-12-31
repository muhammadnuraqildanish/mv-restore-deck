import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/widgets.dart';

import '../theme/aero_theme.dart';
import 'aero_light_rig.dart';

/// Recessed Windows Media Player 11 / 2000s Broadcast VFD Hardware Display Well.
/// Live-synced with [AeroLightRigScope] so the smoked glass phosphor reflection
/// glides subtly as you scroll, tilt your phone, or sweep the cursor!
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
    final light = AeroLightRigScope.maybeOf(context);
    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(borderRadius + 1),
        border: Border.all(
          color: accentColor ?? aero.vfdBevelOuter,
          width: 1.0,
        ),
        boxShadow: const <BoxShadow>[
          BoxShadow(
            color: Color(0x55FFFFFF),
            blurRadius: 0,
            offset: Offset(0, 1),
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
                      lightX: light?.lightX ?? -0.22,
                      scrollPhase: light?.scrollPhase ?? 0.0,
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
  const _VfdGlassScreenPainter({
    required this.borderColor,
    required this.lightX,
    required this.scrollPhase,
  });

  final Color borderColor;
  final double lightX;
  final double scrollPhase;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    canvas.save();
    canvas.clipRect(rect);

    // 1. Subtle phosphor scanlines
    final linePaint = Paint()
      ..color = const Color(0x144AE2FF)
      ..strokeWidth = 0.55;
    for (double y = 2; y < size.height; y += 3.5) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), linePaint);
    }

    // 2. Crisp WMP11 glossy glass reflection across top 40%
    final topGlint = Rect.fromLTWH(0, 0, size.width, size.height * 0.42);
    canvas.drawRect(
      topGlint,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[Color(0x20FFFFFF), Color(0x00FFFFFF)],
        ).createShader(topGlint),
    );

    // 3. Live light-rig diagonal phosphor glass reflection (scroll/tilt/cursor synced!)
    final shift = lightX * 48.0 + scrollPhase * 18.0;
    final gx = size.width * 0.34 + shift;
    final slant = size.height * 0.55;
    final glarePath = Path()
      ..moveTo(gx, 0)
      ..lineTo(gx + 34, 0)
      ..lineTo(gx + 34 - slant, size.height)
      ..lineTo(gx - slant, size.height)
      ..close();
    canvas.drawPath(
      glarePath,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[Color(0x1B9CE8FF), Color(0x059CE8FF)],
        ).createShader(rect),
    );

    // 4. Recessed dark top inner shadow bevel
    canvas.drawRect(
      Rect.fromLTWH(0, 0, size.width, 6),
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[Color(0xAA000000), Color(0x00000000)],
        ).createShader(Rect.fromLTWH(0, 0, size.width, 6)),
    );

    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _VfdGlassScreenPainter oldDelegate) =>
      oldDelegate.borderColor != borderColor ||
      oldDelegate.lightX != lightX ||
      oldDelegate.scrollPhase != scrollPhase;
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

/// Smoothly animated 20-segment broadcast VFD LED bar meter with glowing
/// peak-hold indicator (automatically snaps cleanly in `lowGpu` mode).
class VfdBarMeter extends StatefulWidget {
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
  State<VfdBarMeter> createState() => _VfdBarMeterState();
}

class _VfdBarMeterState extends State<VfdBarMeter> {
  double _peak = 0.0;
  Timer? _peakDecayTimer;

  @override
  void initState() {
    super.initState();
    _peak = widget.fraction.clamp(0.0, 1.0);
  }

  @override
  void didUpdateWidget(covariant VfdBarMeter oldWidget) {
    super.didUpdateWidget(oldWidget);
    final next = widget.fraction.clamp(0.0, 1.0);
    if (next >= _peak) {
      _peakDecayTimer?.cancel();
      _peak = next;
    } else {
      // Broadcast peak-hold: hold high peak briefly then decay cleanly
      _peakDecayTimer?.cancel();
      _peakDecayTimer = Timer(const Duration(milliseconds: 650), () {
        if (mounted) {
          setState(() => _peak = next);
        }
      });
    }
  }

  @override
  void dispose() {
    _peakDecayTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final pct = widget.fraction.clamp(0.0, 1.0);
    final animate = aero.quality.enableShader;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: <Widget>[
            Text(
              widget.label,
              style: aeroMonoStyle(
                fontSize: 9.5,
                fontWeight: FontWeight.w600,
                color: const Color(0xFF83A8CC),
              ),
            ),
            Text(
              widget.valueText,
              style: aeroMonoStyle(
                fontSize: 10.2,
                fontWeight: FontWeight.w700,
                color: widget.danger ? aero.vfdCrimson : aero.vfdCyan,
              ),
            ),
          ],
        ),
        const SizedBox(height: 4),
        SizedBox(
          height: 9,
          child: animate
              ? TweenAnimationBuilder<double>(
                  tween: Tween<double>(end: pct),
                  duration: const Duration(milliseconds: 360),
                  curve: Curves.easeOutCubic,
                  builder: (_, animVal, _) => CustomPaint(
                    painter: _VfdMeterPainter(
                      fraction: animVal,
                      peakFraction: math.max(_peak, animVal),
                      fillStart: widget.danger ? aero.vfdCrimson : aero.vfdCyan,
                      fillEnd: widget.danger
                          ? const Color(0xFFFF9800)
                          : aero.vfdEmerald,
                      peakColor:
                          widget.danger ? const Color(0xFFFFD0D6) : aero.vfdAmber,
                    ),
                  ),
                )
              : CustomPaint(
                  painter: _VfdMeterPainter(
                    fraction: pct,
                    peakFraction: math.max(_peak, pct),
                    fillStart: widget.danger ? aero.vfdCrimson : aero.vfdCyan,
                    fillEnd: widget.danger
                        ? const Color(0xFFFF9800)
                        : aero.vfdEmerald,
                    peakColor:
                        widget.danger ? const Color(0xFFFFD0D6) : aero.vfdAmber,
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
    required this.peakFraction,
    required this.fillStart,
    required this.fillEnd,
    required this.peakColor,
  });

  final double fraction;
  final double peakFraction;
  final Color fillStart;
  final Color fillEnd;
  final Color peakColor;

  @override
  void paint(Canvas canvas, Size size) {
    const segments = 20;
    const gap = 2.0;
    final segW = (size.width - gap * (segments - 1)) / segments;
    final lit = (fraction * segments).round().clamp(0, segments);
    final peakIdx = (peakFraction * segments).round().clamp(0, segments) - 1;

    for (var i = 0; i < segments; i++) {
      final x = i * (segW + gap);
      final r = RRect.fromRectAndRadius(
        Rect.fromLTWH(x, 0.5, segW, size.height - 1.0),
        const Radius.circular(1.5),
      );
      if (i < lit) {
        final t = i / (segments - 1);
        final c = Color.lerp(fillStart, fillEnd, t)!;
        canvas.drawRRect(r, Paint()..color = c);
        // Bright phosphor top sheen inside each lit LED cell
        canvas.drawRect(
          Rect.fromLTWH(x + 0.5, 1.0, segW - 1.0, 2.0),
          Paint()..color = const Color(0x55FFFFFF),
        );
      } else if (i == peakIdx && peakIdx >= 0) {
        // Luminous broadcast Peak-Hold LED marker
        canvas.drawRRect(
          r,
          Paint()
            ..color = peakColor
            ..maskFilter = const MaskFilter.blur(BlurStyle.solid, 2.5),
        );
      } else {
        canvas.drawRRect(r, Paint()..color = const Color(0x2A4B76A0));
      }
    }
  }

  @override
  bool shouldRepaint(covariant _VfdMeterPainter oldDelegate) =>
      oldDelegate.fraction != fraction ||
      oldDelegate.peakFraction != peakFraction ||
      oldDelegate.fillStart != fillStart ||
      oldDelegate.peakColor != peakColor;
}
