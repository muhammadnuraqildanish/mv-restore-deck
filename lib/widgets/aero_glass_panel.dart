import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/widgets.dart';

import '../theme/aero_theme.dart';
import 'aero_icons.dart';
import 'aero_light_rig.dart';

/// Physical Z-depth optical plane controlling blur depth, optical edge
/// refraction strength, parallax glare velocity, and ambient occlusion shadow.
enum AeroGlassDepth {
  base(1.0, 1.0, 14.0, 4.0),
  elevated(1.25, 1.25, 22.0, 7.0),
  floating(1.55, 1.50, 30.0, 11.0);

  const AeroGlassDepth(
    this.blurMultiplier,
    this.refractElevation,
    this.shadowBlur,
    this.shadowOffsetY,
  );

  final double blurMultiplier;
  final double refractElevation;
  final double shadowBlur;
  final double shadowOffsetY;
}

/// Authentic Real-Time Optical Windows 7 DWM Aero Glass Window Frame (`v3.2.0`).
///
/// Combines:
/// 1. True live-pixel backdrop refraction via Impeller `ImageFilter.shader`
///    (`aero_glass_refract.frag`: SDF edge refraction + RGB chromatic dispersion
///    + etched frosted crystal micro-grain), composed cleanly over `ImageFilter.blur`.
/// 2. Unified 3D virtual light source (Android gyroscope/tilt + Desktop cursor
///    + vertical scroll parallax) driving every glass panel in physical unison.
/// 3. Directional Anisotropic Bevel Normals: light-facing glass rims catch a
///    sharp crystal specular glint while opposite edges fall into smoked shadow.
/// 4. Z-depth optical layering (`base` / `elevated` / `floating`) & local touch
///    / cursor caustic bloom across the frosted DWM chrome.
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
    this.depth,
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
  final AeroGlassDepth? depth;
  final Color? accentBorderColor;
  final bool enableHoverSheen;
  final bool expandChild;
  final bool pureGlass;

  @override
  State<AeroGlassPanel> createState() => _AeroGlassPanelState();
}

class _AeroGlassPanelState extends State<AeroGlassPanel> {
  Offset? _localCaustic;

  AeroGlassDepth get _effectiveDepth =>
      widget.depth ??
      (widget.elevated ? AeroGlassDepth.elevated : AeroGlassDepth.base);

  ui.ImageFilter? _buildBackdropFilter(
    AeroThemeData aero,
    AeroLightController? light,
    double dpr,
  ) {
    final baseSigma = aero.blurSigma;
    if (baseSigma <= 0) return null;

    final depth = _effectiveDepth;
    final sigma = (baseSigma * depth.blurMultiplier).clamp(6.0, 34.0);
    final blur = ui.ImageFilter.blur(sigmaX: sigma, sigmaY: sigma);

    // True live-pixel GPU optical refraction shader on Impeller (Full Glass mode)
    final prog = light?.refractProgram;
    if (aero.quality == AeroGlassQuality.full &&
        prog != null &&
        ui.ImageFilter.isShaderFilterSupported) {
      try {
        final shader = prog.fragmentShader();
        // Indices 0..1 are reserved for Impeller's auto-injected `uSize` vec2
        shader.setFloat(2, light?.lightX ?? -0.22);
        shader.setFloat(3, light?.lightY ?? -0.36);
        shader.setFloat(4, light?.scrollPhase ?? 0.0);
        shader.setFloat(5, depth.refractElevation);
        shader.setFloat(6, aero.isDark ? 1.0 : 0.0);
        shader.setFloat(7, widget.borderRadius * dpr);
        shader.setFloat(8, 1.0);
        return ui.ImageFilter.compose(
          outer: ui.ImageFilter.shader(shader),
          inner: blur,
        );
      } catch (_) {
        return blur;
      }
    }
    return blur;
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final light = AeroLightRigScope.maybeOf(context);
    final dpr = MediaQuery.devicePixelRatioOf(context);
    final depth = _effectiveDepth;
    final outerRadius = BorderRadius.circular(widget.borderRadius);
    final hasTitleBar = widget.title != null || widget.trailing != null;
    final lightX = light?.lightX ?? -0.22;
    final lightY = light?.lightY ?? -0.36;
    final scrollPhase = light?.scrollPhase ?? 0.0;
    final filter = _buildBackdropFilter(aero, light, dpr);
    final usingShaderRefract = aero.quality == AeroGlassQuality.full &&
        light?.refractProgram != null &&
        ui.ImageFilter.isShaderFilterSupported;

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
            mainAxisSize:
                widget.expandChild ? MainAxisSize.max : MainAxisSize.min,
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
          if (filter != null)
            Positioned.fill(
              child: BackdropFilter(
                filter: filter,
                child: const SizedBox.expand(),
              ),
            ),
          // Translucent crystal tint + directional anisotropic bevel + parallax Aero glare
          Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(
                borderRadius: outerRadius,
                gradient: LinearGradient(
                  begin: Alignment(lightX * 0.45, -1.0),
                  end: Alignment(-lightX * 0.45, 1.0),
                  colors: <Color>[aero.glassTintTop, aero.glassTintBottom],
                ),
              ),
              child: CustomPaint(
                painter: _AeroOpticalChromePainter(
                  isDark: aero.isDark,
                  glareAlpha: usingShaderRefract
                      ? aero.glassGlareAlpha * 0.55
                      : aero.glassGlareAlpha,
                  lightX: lightX,
                  lightY: lightY,
                  scrollPhase: scrollPhase,
                  elevation: depth.refractElevation,
                  borderRadius: widget.borderRadius,
                  causticPos: _localCaustic,
                  accentGlow: aero.accentGlow,
                  enableFrostGrain:
                      aero.quality == AeroGlassQuality.full && !usingShaderRefract,
                ),
              ),
            ),
          ),
          content,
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
            blurRadius: depth.shadowBlur,
            offset: Offset(0, depth.shadowOffsetY),
          ),
          if (depth == AeroGlassDepth.floating)
            BoxShadow(
              color: aero.glassShadow.withValues(alpha: 0.22),
              blurRadius: 8,
              offset: const Offset(0, 2),
            ),
        ],
      ),
      child: glassShell,
    );

    if (widget.enableHoverSheen || aero.quality == AeroGlassQuality.full) {
      return Listener(
        behavior: HitTestBehavior.translucent,
        onPointerHover: (e) {
          if (mounted) setState(() => _localCaustic = e.localPosition);
        },
        onPointerDown: (e) {
          if (mounted) setState(() => _localCaustic = e.localPosition);
        },
        onPointerMove: (e) {
          if (mounted) setState(() => _localCaustic = e.localPosition);
        },
        onPointerUp: (_) {
          if (_localCaustic != null && mounted) {
            setState(() => _localCaustic = null);
          }
        },
        onPointerCancel: (_) {
          if (_localCaustic != null && mounted) {
            setState(() => _localCaustic = null);
          }
        },
        child: MouseRegion(
          onExit: (_) {
            if (_localCaustic != null && mounted) {
              setState(() => _localCaustic = null);
            }
          },
          child: glassShell,
        ),
      );
    }
    return glassShell;
  }

  Widget _buildAeroCaptionBar(AeroThemeData aero) {
    final haloShadows = aero.isDark
        ? <Shadow>[
            Shadow(
              color: aero.captionGlow,
              blurRadius: 6,
              offset: const Offset(0, 1),
            ),
          ]
        : <Shadow>[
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
                      color: aero.captionText
                          .withValues(alpha: aero.isDark ? 0.78 : 0.80),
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

/// Paints real-time parallax Windows 7 Aero glare streaks, anisotropic
/// directional crystal bevel normals (synced to the global 3D virtual light
/// source), subtle RGB rim dispersion edge tint, etched frost grain fallback,
/// and interactive local touch/cursor caustic bloom!
class _AeroOpticalChromePainter extends CustomPainter {
  const _AeroOpticalChromePainter({
    required this.isDark,
    required this.glareAlpha,
    required this.lightX,
    required this.lightY,
    required this.scrollPhase,
    required this.elevation,
    required this.borderRadius,
    required this.causticPos,
    required this.accentGlow,
    required this.enableFrostGrain,
  });

  final bool isDark;
  final double glareAlpha;
  final double lightX;
  final double lightY;
  final double scrollPhase;
  final double elevation;
  final double borderRadius;
  final Offset? causticPos;
  final Color accentGlow;
  final bool enableFrostGrain;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final innerRRect = RRect.fromRectAndRadius(
      rect.deflate(0.8),
      Radius.circular((borderRadius - 1.0).clamp(2.0, 12.0)),
    );

    canvas.save();
    canvas.clipRect(rect);

    // 1. Crisp top-edge specular meniscus sheen shifted gently by vertical light
    final topH = size.height.clamp(0.0, 36.0);
    final topBand = Rect.fromLTWH(0, 0, size.width, topH);
    canvas.drawRect(
      topBand,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment(lightX * 0.5, -1.0),
          end: Alignment(-lightX * 0.5, 1.0),
          colors: <Color>[
            Color.fromRGBO(255, 255, 255, isDark ? 0.24 : 0.56),
            const Color(0x00FFFFFF),
          ],
        ).createShader(topBand),
    );

    // 2. Parallax Windows 7 diagonal Aero glare streaks driven live by tilt/cursor & scroll!
    final shiftPx =
        (lightX * 52.0 * elevation) + (scrollPhase * 28.0 * elevation);

    void drawStreak(double baseFrac, double width, double alphaScale) {
      final startX = size.width * baseFrac + shiftPx;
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

    drawStreak(0.16, 44, 0.72);
    drawStreak(0.26, 15, 0.46);
    drawStreak(0.62, 74, 0.52);
    drawStreak(0.75, 20, 0.82);

    // 3. Subtle chromatic crystal dispersion micro-edge on outer top-left / bottom-right
    final dispRect = rect.deflate(1.6);
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        dispRect,
        Radius.circular((borderRadius - 1.6).clamp(1.5, 12.0)),
      ),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.1
        ..shader = LinearGradient(
          begin: Alignment(lightX.clamp(-1.0, 1.0), lightY.clamp(-1.0, 1.0)),
          end: Alignment(-lightX.clamp(-1.0, 1.0), -lightY.clamp(-1.0, 1.0)),
          colors: <Color>[
            Color.fromRGBO(150, 235, 255, isDark ? 0.26 : 0.36),
            const Color(0x00FFFFFF),
            Color.fromRGBO(255, 196, 235, isDark ? 0.14 : 0.18),
          ],
        ).createShader(rect),
    );

    // 4. Anisotropic Directional Bevel Normal Rim (bright on light-facing sides, smoked opposite!)
    final lx = lightX.clamp(-1.0, 1.0);
    final ly = (lightY - 0.35).clamp(-1.0, 1.0);
    final angle = math.atan2(ly, lx);
    final dirBegin = Alignment(math.cos(angle), math.sin(angle));
    final dirEnd = Alignment(-math.cos(angle), -math.sin(angle));

    canvas.drawRRect(
      innerRRect,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.15
        ..shader = LinearGradient(
          begin: dirBegin,
          end: dirEnd,
          stops: const <double>[0.0, 0.45, 0.82, 1.0],
          colors: isDark
              ? const <Color>[
                  Color(0xD8E2F4FF),
                  Color(0x669ED6FA),
                  Color(0x284C82B0),
                  Color(0x44030B18),
                ]
              : const <Color>[
                  Color(0xF8FFFFFF),
                  Color(0xB8FFFFFF),
                  Color(0x44D2EAFA),
                  Color(0x380E365E),
                ],
        ).createShader(rect),
    );

    // 5. Subtle etched frosted crystal micro-grain (when running on Skia fallback)
    if (enableFrostGrain) {
      final grainPaint = Paint()
        ..color = Color.fromRGBO(255, 255, 255, isDark ? 0.025 : 0.045)
        ..strokeWidth = 0.8;
      for (double y = 4; y < size.height; y += 9) {
        final offset = ((y * 13) % 7);
        for (double x = offset; x < size.width; x += 17) {
          canvas.drawPoints(
            ui.PointMode.points,
            <Offset>[Offset(x, y)],
            grainPaint,
          );
        }
      }
    }

    // 6. Interactive local touch / cursor glass caustic bloom
    if (causticPos != null) {
      final glowRect = Rect.fromCircle(
        center: causticPos!,
        radius: 120 * elevation.clamp(1.0, 1.4),
      );
      canvas.drawRect(
        rect,
        Paint()
          ..shader = RadialGradient(
            colors: <Color>[
              const Color(0x30FFFFFF),
              accentGlow.withValues(alpha: isDark ? 0.16 : 0.14),
              const Color(0x00000000),
            ],
            stops: const <double>[0.0, 0.35, 1.0],
          ).createShader(glowRect),
      );
    }

    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _AeroOpticalChromePainter oldDelegate) =>
      oldDelegate.isDark != isDark ||
      oldDelegate.glareAlpha != glareAlpha ||
      oldDelegate.lightX != lightX ||
      oldDelegate.lightY != lightY ||
      oldDelegate.scrollPhase != scrollPhase ||
      oldDelegate.elevation != elevation ||
      oldDelegate.causticPos != causticPos ||
      oldDelegate.enableFrostGrain != enableFrostGrain;
}
