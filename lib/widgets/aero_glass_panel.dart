import 'dart:ui';

import 'package:material_ui/material_ui.dart';

import '../theme/aero_theme.dart';

/// Authentic Windows Vista / 7 Aero frosted glass frame with:
/// - Layered `BackdropFilter` blur (respecting [AeroGlassQuality])
/// - Translucent tinted glass fill + diagonal/top optical sheen
/// - 1px crisp inner white specular rim inside a 1px outer dark/chrome hairline
/// - Soft ambient shadow + subtle desktop hover highlight
class AeroGlassPanel extends StatefulWidget {
  const AeroGlassPanel({
    super.key,
    required this.child,
    this.title,
    this.subtitle,
    this.icon,
    this.trailing,
    this.padding = const EdgeInsets.all(14),
    this.borderRadius = 14,
    this.elevated = false,
    this.enableHoverSheen = false,
    this.accentBorderColor,
    this.expandChild = false,
  });

  final Widget child;
  final String? title;
  final String? subtitle;
  final IconData? icon;
  final Widget? trailing;
  final EdgeInsetsGeometry padding;
  final double borderRadius;
  final bool elevated;
  final bool enableHoverSheen;
  final Color? accentBorderColor;
  final bool expandChild;

  @override
  State<AeroGlassPanel> createState() => _AeroGlassPanelState();
}

class _AeroGlassPanelState extends State<AeroGlassPanel> {
  bool _hovered = false;
  Offset _hoverLocal = Offset.zero;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final radius = BorderRadius.circular(widget.borderRadius);
    final innerRadius = BorderRadius.circular(
      (widget.borderRadius - 1).clamp(2.0, 64.0),
    );
    final fill = widget.elevated ? aero.glassFillElevated : aero.glassFill;
    final outerBorder = widget.accentBorderColor ?? aero.outerBorder;
    final sigma = aero.blurSigma;

    final paddedChild = Padding(
      padding: widget.padding,
      child: widget.child,
    );

    Widget surface = Container(
      decoration: BoxDecoration(
        borderRadius: radius,
        border: Border.all(color: outerBorder, width: 1),
        boxShadow: <BoxShadow>[
          BoxShadow(
            color: aero.ambientShadow,
            blurRadius: widget.elevated ? 24 : 16,
            offset: const Offset(0, 8),
            spreadRadius: -3,
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: innerRadius,
        child: Stack(
          children: <Widget>[
            if (sigma > 0)
              Positioned.fill(
                child: BackdropFilter(
                  filter: ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
                  child: const SizedBox.expand(),
                ),
              ),
            // Translucent glass fill + subtle top diagonal sheen + 1px inner white specular rim
            Container(
              decoration: BoxDecoration(
                borderRadius: innerRadius,
                gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  stops: const <double>[0.0, 0.36, 1.0],
                  colors: <Color>[
                    Color.alphaBlend(aero.sheenTop, fill),
                    fill,
                    Color.alphaBlend(aero.sheenBottom, fill),
                  ],
                ),
                border: Border.all(
                  color: _hovered && widget.enableHoverSheen
                      ? aero.accentPrimary.withValues(alpha: 0.48)
                      : aero.innerSpecularRim,
                  width: 1,
                ),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize:
                    widget.expandChild ? MainAxisSize.max : MainAxisSize.min,
                children: <Widget>[
                  if (widget.title != null) _buildHeader(aero),
                  if (widget.expandChild)
                    Expanded(child: paddedChild)
                  else
                    paddedChild,
                ],
              ),
            ),
            // Subtle cursor-tracking specular glass sheen on desktop hover
            if (_hovered && widget.enableHoverSheen)
              Positioned.fill(
                child: IgnorePointer(
                  child: CustomPaint(
                    painter: _HoverSpecularPainter(
                      center: _hoverLocal,
                      color: aero.accentAqua.withValues(
                        alpha: aero.isDark ? 0.10 : 0.16,
                      ),
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );

    if (widget.enableHoverSheen) {
      surface = MouseRegion(
        onEnter: (_) => setState(() => _hovered = true),
        onExit: (_) => setState(() => _hovered = false),
        onHover: (event) => setState(() => _hoverLocal = event.localPosition),
        child: surface,
      );
    }
    return surface;
  }

  Widget _buildHeader(AeroThemeData aero) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[
            Color.alphaBlend(
              Colors.white.withValues(alpha: aero.isDark ? 0.08 : 0.45),
              aero.glassHeaderFill,
            ),
            aero.glassHeaderFill,
          ],
        ),
        border: Border(
          bottom: BorderSide(color: aero.dividerColor, width: 1),
        ),
      ),
      child: Row(
        children: <Widget>[
          if (widget.icon != null) ...<Widget>[
            Container(
              width: 24,
              height: 24,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(6),
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: <Color>[
                    aero.accentPrimary.withValues(alpha: 0.34),
                    aero.accentPrimary.withValues(alpha: 0.12),
                  ],
                ),
                border: Border.all(
                  color: aero.accentPrimary.withValues(alpha: 0.45),
                  width: 1,
                ),
              ),
              child: Icon(widget.icon, size: 14, color: aero.accentPrimary),
            ),
            const SizedBox(width: 10),
          ],
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Text(
                  widget.title!,
                  style: TextStyle(
                    fontFamily: 'Inter',
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.2,
                    color: aero.textPrimary,
                  ),
                ),
                if (widget.subtitle != null)
                  Text(
                    widget.subtitle!,
                    style: TextStyle(
                      fontFamily: 'Inter',
                      fontSize: 11,
                      color: aero.textMuted,
                    ),
                  ),
              ],
            ),
          ),
          if (widget.trailing != null) widget.trailing!,
        ],
      ),
    );
  }
}

class _HoverSpecularPainter extends CustomPainter {
  const _HoverSpecularPainter({required this.center, required this.color});
  final Offset center;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final r = Rect.fromCircle(center: center, radius: 130);
    canvas.drawCircle(
      center,
      130,
      Paint()
        ..shader = RadialGradient(
          colors: <Color>[color, color.withValues(alpha: 0)],
        ).createShader(r),
    );
  }

  @override
  bool shouldRepaint(_HoverSpecularPainter oldDelegate) =>
      oldDelegate.center != center || oldDelegate.color != color;
}
