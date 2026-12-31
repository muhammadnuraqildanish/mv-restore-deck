import 'package:material_ui/material_ui.dart';

import '../theme/aero_theme.dart';

/// Deep recessed smoked-glass Vacuum Fluorescent Display (VFD) well with inner
/// bevel shadows, subtle Impeller-rendered scanline/phosphor texture, and crisp
/// luminous cyan/amber tabular JetBrains Mono readouts.
class VfdSignalWell extends StatelessWidget {
  const VfdSignalWell({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(12),
    this.borderRadius = 10,
    this.accentColor,
    this.showScanlines = true,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final double borderRadius;
  final Color? accentColor;
  final bool showScanlines;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final radius = BorderRadius.circular(borderRadius);
    final rim = accentColor ?? aero.vfdBorder;

    return Container(
      decoration: BoxDecoration(
        borderRadius: radius,
        color: aero.vfdBg,
        border: Border.all(color: rim, width: 1),
        boxShadow: <BoxShadow>[
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.65),
            blurRadius: 8,
            offset: const Offset(0, 2),
          ),
          BoxShadow(
            color: Colors.white.withValues(alpha: aero.isDark ? 0.08 : 0.45),
            blurRadius: 0,
            offset: const Offset(0, 1),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular((borderRadius - 1).clamp(2.0, 32.0)),
        child: Stack(
          children: <Widget>[
            // Subtle inner bevel gradient
            Positioned.fill(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: <Color>[
                      Colors.black.withValues(alpha: 0.45),
                      Colors.transparent,
                      const Color(0xFF0A2438).withValues(alpha: 0.25),
                    ],
                  ),
                ),
              ),
            ),
            if (showScanlines && aero.quality != AeroGlassQuality.lowGpu)
              const Positioned.fill(
                child: IgnorePointer(
                  child: CustomPaint(painter: _VfdScanlinePainter()),
                ),
              ),
            Padding(padding: padding, child: child),
          ],
        ),
      ),
    );
  }
}

class _VfdScanlinePainter extends CustomPainter {
  const _VfdScanlinePainter();

  @override
  void paint(Canvas canvas, Size size) {
    final linePaint = Paint()
      ..color = const Color(0x0D4AF2FF)
      ..strokeWidth = 1;
    for (double y = 2; y < size.height; y += 4) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), linePaint);
    }
  }

  @override
  bool shouldRepaint(_VfdScanlinePainter oldDelegate) => false;
}

/// Compact VFD phosphor metric cell (`LABEL` + glowing tabular `VALUE`).
class VfdMetricCell extends StatelessWidget {
  const VfdMetricCell({
    super.key,
    required this.label,
    required this.value,
    this.subvalue,
    this.valueColor,
  });

  final String label;
  final String value;
  final String? subvalue;
  final Color? valueColor;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final vc = valueColor ?? aero.vfdCyan;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Text(
          label.toUpperCase(),
          style: aeroMonoStyle(
            fontSize: 9.5,
            fontWeight: FontWeight.w600,
            letterSpacing: 0.9,
            color: const Color(0xFF6B8FB0),
          ),
        ),
        const SizedBox(height: 2),
        Text(
          value,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: aeroMonoStyle(
            fontSize: 13.5,
            fontWeight: FontWeight.w700,
            color: vc,
          ).copyWith(
            shadows: <Shadow>[
              Shadow(color: vc.withValues(alpha: 0.45), blurRadius: 8),
            ],
          ),
        ),
        if (subvalue != null)
          Text(
            subvalue!,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: aeroMonoStyle(
              fontSize: 10.2,
              color: const Color(0xFF8AA8C6),
            ),
          ),
      ],
    );
  }
}

/// Segmented VFD LED bar meter (used for GPU VRAM, Host RAM, chunk progress).
class VfdBarMeter extends StatelessWidget {
  const VfdBarMeter({
    super.key,
    required this.label,
    required this.valueText,
    required this.fraction,
    this.warningThreshold = 0.80,
    this.danger = false,
  });

  final String label;
  final String valueText;
  final double fraction;
  final double warningThreshold;
  final bool danger;

  @override
  Widget build(BuildContext context) {
    final clamped = fraction.clamp(0.0, 1.0);
    const totalSegments = 18;
    final lit = (clamped * totalSegments).round();
    final aero = AeroThemeData.of(context);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: <Widget>[
            Text(
              label,
              style: aeroMonoStyle(
                fontSize: 10,
                color: const Color(0xFF7CA0C0),
              ),
            ),
            Text(
              valueText,
              style: aeroMonoStyle(
                fontSize: 10.5,
                fontWeight: FontWeight.w600,
                color: danger ? aero.vfdCrimson : aero.vfdCyan,
              ),
            ),
          ],
        ),
        const SizedBox(height: 4),
        Row(
          children: List<Widget>.generate(totalSegments, (idx) {
            final isLit = idx < lit;
            final ratio = (idx + 1) / totalSegments;
            Color segColor;
            if (danger) {
              segColor = aero.vfdCrimson;
            } else if (ratio > warningThreshold) {
              segColor = aero.vfdAmber;
            } else if (ratio > 0.55) {
              segColor = aero.vfdCyan;
            } else {
              segColor = aero.vfdEmerald;
            }
            return Expanded(
              child: Container(
                height: 7,
                margin: EdgeInsets.only(right: idx == totalSegments - 1 ? 0 : 2),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(2),
                  color: isLit ? segColor : const Color(0xFF122132),
                  boxShadow: isLit
                      ? <BoxShadow>[
                          BoxShadow(
                            color: segColor.withValues(alpha: 0.45),
                            blurRadius: 4,
                          ),
                        ]
                      : null,
                ),
              ),
            );
          }),
        ),
      ],
    );
  }
}
