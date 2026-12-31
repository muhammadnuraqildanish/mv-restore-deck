import 'dart:ui';

import 'package:flutter/widgets.dart';

import '../theme/aero_theme.dart';
import 'aero_icons.dart';

/// Authentic Windows 7 DWM Aero Glass Window Frame (`AeroWindowFrame` / `AeroGlassPanel`).
///
/// Reproduces real Windows 7 Aero Glass anatomy from scratch on `flutter/widgets.dart`:
/// 1. Outer translucent frosted DWM Glass bezel (`BackdropFilter` blur + crystal tint).
/// 2. Iconic Windows 7 ~32° diagonal Aero glass reflection glare bands across the glass.
/// 3. Double-stroke glass rim: 1px dark outer glass hairline + 1px pure-white inner highlight.
/// 4. Windows 7 DWM Caption Bar with soft radiant white mist halo behind crisp title text.
/// 5. Recessed inner client pane inset inside a 5px visible glass frame around all sides!
class AeroGlassPanel extends StatefulWidget {
  const AeroGlassPanel({
    super.key,
    required this.child,
    this.title,
    this.subtitle,
    this.glyph,
    this.trailing,
    this.commandBar,
    this.padding = const EdgeInsets.all(12),
    this.borderRadius = 8.0,
    this.elevated = false,
    this.accentBorderColor,
    this.enableHoverSheen = false,
    this.expandChild = false,
    this.pureGlass = false,
  });

  final Widget child;
  final String? title;
  final String? subtitle;
  final AeroGlyph? glyph;
  final Widget? trailing;
  final Widget? commandBar;
  final EdgeInsetsGeometry padding;
  final double borderRadius;
  final bool elevated;
  final Color? accentBorderColor;
  final bool enableHoverSheen;
  final bool expandChild;

  /// When true, renders as a single pure translucent DWM glass bar (used for top
  /// title strips, overlays, and Windows 7 Aero Superbar — without an opaque white client pane).
  final bool pureGlass;

  @override
  State<AeroGlassPanel> createState() => _AeroGlassPanelState();
}

class _AeroGlassPanelState extends State<AeroGlassPanel> {
  Offset? _hoverPos;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final sigma = aero.blurSigma;
    final outerRadius = BorderRadius.circular(widget.borderRadius);
    final innerRadius = BorderRadius.circular(
      (widget.borderRadius - 1.2).clamp(2.0, 12.0),
    );
    final hasTitleBar = widget.title != null || widget.trailing != null;

    Widget content;
    if (widget.pureGlass) {
      content = Padding(
        padding: widget.padding,
        child: widget.child,
      );
    } else {
      final clientArea = Container(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(3.5),
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: <Color>[aero.clientTop, aero.clientBottom],
          ),
          border: Border.all(color: aero.clientBorder, width: 1.0),
          boxShadow: <BoxShadow>[
            BoxShadow(
              color: aero.clientOuterHighlight,
              blurRadius: 0,
              spreadRadius: 0.7,
            ),
          ],
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(2.6),
          child: Column(
            mainAxisSize: widget.expandChild ? MainAxisSize.max : MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              if (widget.commandBar != null)
                AeroExplorerCommandBar(child: widget.commandBar!),
              if (widget.expandChild)
                Expanded(
                  child: Padding(padding: widget.padding, child: widget.child),
                )
              else
                Padding(padding: widget.padding, child: widget.child),
            ],
          ),
        ),
      );

      content = Column(
        mainAxisSize: widget.expandChild ? MainAxisSize.max : MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          if (hasTitleBar) _buildAeroCaptionBar(aero),
          if (widget.expandChild)
            Expanded(
              child: Padding(
                padding: EdgeInsets.fromLTRB(5, hasTitleBar ? 0 : 5, 5, 5),
                child: clientArea,
              ),
            )
          else
            Padding(
              padding: EdgeInsets.fromLTRB(5, hasTitleBar ? 0 : 5, 5, 5),
              child: clientArea,
            ),
        ],
      );
    }

    Widget glassShell = ClipRRect(
      borderRadius: outerRadius,
      child: Stack(
        fit: widget.expandChild ? StackFit.expand : StackFit.passthrough,
        children: <Widget>[
          if (sigma > 0)
            Positioned.fill(
              child: BackdropFilter(
                filter: ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
                child: const SizedBox.expand(),
              ),
            ),
          // Translucent crystal tint + iconic Windows 7 diagonal Aero glass glare streaks
          Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(
                borderRadius: outerRadius,
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: <Color>[aero.glassTintTop, aero.glassTintBottom],
                ),
              ),
              child: CustomPaint(
                painter: _AeroGlassOpticsPainter(
                  isDark: aero.isDark,
                  glareAlpha: aero.glassGlareAlpha,
                  hoverPos: _hoverPos,
                  accentGlow: aero.accentGlow,
                ),
              ),
            ),
          ),
          // Inner crisp 1px bright white specular glass rim inside outer dark hairline
          Container(
            decoration: BoxDecoration(
              borderRadius: innerRadius,
              border: Border.all(
                color: aero.glassInnerRim,
                width: 1.0,
              ),
            ),
            child: content,
          ),
        ],
      ),
    );

    glassShell = Container(
      decoration: BoxDecoration(
        borderRadius: outerRadius,
        border: Border.all(
          color: widget.accentBorderColor ?? aero.glassOuterBorder,
          width: 1.0,
        ),
        boxShadow: <BoxShadow>[
          BoxShadow(
            color: aero.glassShadow,
            blurRadius: widget.elevated ? 24 : 14,
            offset: Offset(0, widget.elevated ? 8 : 4),
          ),
        ],
      ),
      child: glassShell,
    );

    if (widget.enableHoverSheen) {
      return MouseRegion(
        onHover: (event) => setState(() => _hoverPos = event.localPosition),
        onExit: (_) => setState(() => _hoverPos = null),
        child: glassShell,
      );
    }
    return glassShell;
  }

  Widget _buildAeroCaptionBar(AeroThemeData aero) {
    final haloShadows = aero.isDark
        ? <Shadow>[
            Shadow(color: aero.captionGlow, blurRadius: 6, offset: const Offset(0, 1)),
          ]
        : <Shadow>[
            // Authentic Windows 7 DWM radiant white glow halo behind dark title text!
            Shadow(color: aero.captionGlow, blurRadius: 10),
            Shadow(color: aero.captionGlow, blurRadius: 4),
            Shadow(color: aero.captionGlow, blurRadius: 2),
          ];

    return Padding(
      padding: const EdgeInsets.fromLTRB(9, 6, 7, 5),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: <Widget>[
          if (widget.glyph != null) ...<Widget>[
            AeroIcon(widget.glyph!, size: 17),
            const SizedBox(width: 7),
          ],
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                if (widget.title != null)
                  Text(
                    widget.title!,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: aeroUiStyle(
                      fontSize: 12.6,
                      fontWeight: FontWeight.w700,
                      letterSpacing: -0.1,
                      color: aero.captionText,
                      shadows: haloShadows,
                    ),
                  ),
                if (widget.subtitle != null)
                  Text(
                    widget.subtitle!,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: aeroUiStyle(
                      fontSize: 10.6,
                      fontWeight: FontWeight.w500,
                      color: aero.captionText.withValues(alpha: aero.isDark ? 0.78 : 0.80),
                      shadows: haloShadows,
                    ),
                  ),
              ],
            ),
          ),
          if (widget.trailing != null) ...<Widget>[
            const SizedBox(width: 6),
            widget.trailing!,
          ],
        ],
      ),
    );
  }
}

/// Classic Windows 7 Explorer glossy 2-tone split-horizon command toolbar strip.
class AeroExplorerCommandBar extends StatelessWidget {
  const AeroExplorerCommandBar({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
  });

  final Widget child;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Container(
      padding: padding,
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          stops: const <double>[0.0, 0.48, 0.50, 1.0],
          colors: <Color>[
            aero.toolbarTopA,
            aero.toolbarTopB,
            aero.toolbarBotA,
            aero.toolbarBotB,
          ],
        ),
        border: Border(
          bottom: BorderSide(color: aero.toolbarBorder, width: 1.0),
        ),
      ),
      child: child,
    );
  }
}

/// Authentic Windows 7 section divider header (blue Explorer heading + horizontal rule).
class AeroSectionHeading extends StatelessWidget {
  const AeroSectionHeading({
    super.key,
    required this.title,
    this.trailing,
  });

  final String title;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        children: <Widget>[
          Text(
            title,
            style: aeroUiStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: aero.sectionTitle,
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Container(
              height: 1,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  colors: <Color>[
                    aero.dividerColor,
                    aero.dividerColor.withValues(alpha: 0.15),
                  ],
                ),
              ),
            ),
          ),
          if (trailing != null) ...<Widget>[
            const SizedBox(width: 8),
            trailing!,
          ],
        ],
      ),
    );
  }
}

/// Paints the iconic Windows Vista / Windows 7 Aero Glass diagonal glare bands,
/// top specular highlight, and optional subtle desktop cursor sheen.
class _AeroGlassOpticsPainter extends CustomPainter {
  const _AeroGlassOpticsPainter({
    required this.isDark,
    required this.glareAlpha,
    required this.hoverPos,
    required this.accentGlow,
  });

  final bool isDark;
  final double glareAlpha;
  final Offset? hoverPos;
  final Color accentGlow;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;

    // 1. Crisp top-edge horizontal glass sheen
    final topBand = Rect.fromLTWH(0, 0, size.width, size.height.clamp(0, 34));
    canvas.drawRect(
      topBand,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[
            Color.fromRGBO(255, 255, 255, isDark ? 0.24 : 0.56),
            const Color(0x00FFFFFF),
          ],
        ).createShader(topBand),
    );

    // 2. Signature Windows 7 Aero diagonal parallel reflection streaks (~32° slant)
    canvas.save();
    canvas.clipRect(rect);
    final streakPaint1 = Paint()
      ..shader = LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: <Color>[
          Color.fromRGBO(255, 255, 255, glareAlpha),
          Color.fromRGBO(255, 255, 255, glareAlpha * 0.18),
        ],
      ).createShader(rect);

    void drawStreak(double startX, double width, double alphaScale) {
      final slant = size.height * 0.58;
      final p = Path()
        ..moveTo(startX, 0)
        ..lineTo(startX + width, 0)
        ..lineTo(startX + width - slant, size.height)
        ..lineTo(startX - slant, size.height)
        ..close();
      canvas.drawPath(
        p,
        Paint()
          ..color = Color.fromRGBO(255, 255, 255, glareAlpha * alphaScale),
      );
    }

    drawStreak(size.width * 0.16, 44, 0.72);
    drawStreak(size.width * 0.26, 16, 0.48);
    drawStreak(size.width * 0.62, 74, 0.55);
    drawStreak(size.width * 0.74, 22, 0.85);
    // Soft vertical top-half sheen band for extra crystal glass clarity
    canvas.drawRect(
      Rect.fromLTWH(0, 0, size.width, 1.5),
      streakPaint1,
    );

    // 3. Subtle cursor-tracking specular glass bloom on desktop hover
    if (hoverPos != null) {
      final glowRect = Rect.fromCircle(center: hoverPos!, radius: 130);
      canvas.drawRect(
        rect,
        Paint()
          ..shader = RadialGradient(
            colors: <Color>[
              accentGlow.withValues(alpha: isDark ? 0.14 : 0.12),
              const Color(0x00000000),
            ],
          ).createShader(glowRect),
      );
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _AeroGlassOpticsPainter oldDelegate) =>
      oldDelegate.hoverPos != hoverPos ||
      oldDelegate.isDark != isDark ||
      oldDelegate.glareAlpha != glareAlpha;
}
