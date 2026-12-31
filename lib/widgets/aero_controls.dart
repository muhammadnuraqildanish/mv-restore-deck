import 'dart:math' as math;
import 'dart:ui';

import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';

import '../core/services/aero_sound_engine.dart';
import '../theme/aero_theme.dart';
import 'aero_icons.dart';

enum AeroButtonVariant { standard, primary, aqua, danger, glass }

/// Authentic Windows 7 Aero Glass Push Button — pure `package:flutter/widgets.dart`.
/// Classic 4px crisp corners, 48%/52% split-horizon glass meniscus highlight,
/// crisp metallic-glass outer border, inner 1px specular rim, and subtle Windows 7
/// lower-edge luminous hover bloom (zero tacky heavy drop-shadows!).
class AeroGelButton extends StatefulWidget {
  const AeroGelButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.glyph,
    this.variant = AeroButtonVariant.standard,
    this.compact = false,
    this.expand = false,
    this.busy = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final AeroGlyph? glyph;
  final AeroButtonVariant variant;
  final bool compact;
  final bool expand;
  final bool busy;

  @override
  State<AeroGelButton> createState() => _AeroGelButtonState();
}

class _AeroGelButtonState extends State<AeroGelButton> {
  bool _hovered = false;
  bool _pressed = false;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final enabled = widget.onPressed != null && !widget.busy;
    final palette = _resolvePalette(aero, widget.variant, _hovered, _pressed);

    final content = AnimatedScale(
      scale: _pressed && enabled ? 0.985 : 1.0,
      duration: const Duration(milliseconds: 70),
      child: Container(
        padding: EdgeInsets.symmetric(
          horizontal: widget.compact ? 9 : 13,
          vertical: widget.compact ? 5.5 : 8,
        ),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(4),
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            stops: const <double>[0.0, 0.47, 0.49, 1.0],
            colors: palette.stops,
          ),
          border: Border.all(
            color: enabled
                ? palette.border
                : palette.border.withValues(alpha: 0.40),
            width: 1.0,
          ),
          boxShadow: enabled && _hovered
              ? <BoxShadow>[
                  BoxShadow(
                    color: palette.hoverGlow,
                    blurRadius: 6,
                    spreadRadius: 0.2,
                  ),
                ]
              : const <BoxShadow>[],
        ),
        foregroundDecoration: BoxDecoration(
          borderRadius: BorderRadius.circular(3.2),
          border: Border.all(
            color: Color.fromRGBO(
              255,
              255,
              255,
              _pressed ? 0.22 : (widget.variant == AeroButtonVariant.standard && !aero.isDark ? 0.80 : 0.48),
            ),
            width: 1.0,
          ),
        ),
        child: Row(
          mainAxisSize: widget.expand ? MainAxisSize.max : MainAxisSize.min,
          mainAxisAlignment: MainAxisAlignment.center,
          children: <Widget>[
            if (widget.busy) ...<Widget>[
              AeroSpinner(size: 13, color: palette.foreground),
              const SizedBox(width: 6),
            ] else if (widget.glyph != null) ...<Widget>[
              AeroIcon(
                widget.glyph!,
                size: widget.compact ? 14 : 15,
                color: palette.foreground,
                glossy: widget.variant == AeroButtonVariant.standard ||
                    widget.variant == AeroButtonVariant.glass,
              ),
              const SizedBox(width: 6),
            ],
            Flexible(
              child: Text(
                widget.label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: aeroUiStyle(
                  fontSize: widget.compact ? 11.6 : 12.4,
                  fontWeight: FontWeight.w600,
                  color: enabled
                      ? palette.foreground
                      : palette.foreground.withValues(alpha: 0.50),
                  shadows: palette.textShadows,
                ),
              ),
            ),
          ],
        ),
      ),
    );

    return MouseRegion(
      cursor: enabled ? SystemMouseCursors.click : SystemMouseCursors.basic,
      onEnter: (_) => setState(() => _hovered = true),
      onExit: (_) => setState(() {
        _hovered = false;
        _pressed = false;
      }),
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTapDown: enabled ? (_) => setState(() => _pressed = true) : null,
        onTapUp: enabled ? (_) => setState(() => _pressed = false) : null,
        onTapCancel: () => setState(() => _pressed = false),
        onTap: enabled
            ? () {
                HapticFeedback.selectionClick();
                AeroSoundEngine.instance.play(AeroSoundCue.click);
                widget.onPressed?.call();
              }
            : null,
        child: Opacity(opacity: enabled ? 1.0 : 0.58, child: content),
      ),
    );
  }

  _Win7BtnPalette _resolvePalette(
    AeroThemeData aero,
    AeroButtonVariant v,
    bool hover,
    bool down,
  ) {
    final darkShadow = const <Shadow>[
      Shadow(color: Color(0x8800152E), blurRadius: 2, offset: Offset(0, 1)),
    ];
    switch (v) {
      case AeroButtonVariant.primary:
        return _Win7BtnPalette(
          stops: down
              ? const <Color>[
                  Color(0xFF4CA8E6),
                  Color(0xFF1A7BC9),
                  Color(0xFF0E60AD),
                  Color(0xFF218CE0),
                ]
              : hover
                  ? const <Color>[
                      Color(0xFFB3E6FF),
                      Color(0xFF4EB7F7),
                      Color(0xFF1886DE),
                      Color(0xFF56C9FF),
                    ]
                  : const <Color>[
                      Color(0xFF91D6FC),
                      Color(0xFF339EE8),
                      Color(0xFF0D72C9),
                      Color(0xFF38B0F2),
                    ],
          border: const Color(0xFF12528C),
          foreground: const Color(0xFFFFFFFF),
          hoverGlow: const Color(0x6640BEFF),
          textShadows: darkShadow,
        );
      case AeroButtonVariant.aqua:
        return _Win7BtnPalette(
          stops: down
              ? const <Color>[
                  Color(0xFF44CCA6),
                  Color(0xFF149E7B),
                  Color(0xFF0B7E62),
                  Color(0xFF1EB08B),
                ]
              : hover
                  ? const <Color>[
                      Color(0xFFB8FCE6),
                      Color(0xFF3CE0B5),
                      Color(0xFF12A884),
                      Color(0xFF52EBC2),
                    ]
                  : const <Color>[
                      Color(0xFF97F2D7),
                      Color(0xFF24C49B),
                      Color(0xFF0B8F70),
                      Color(0xFF2FD4A8),
                    ],
          border: const Color(0xFF0A6650),
          foreground: const Color(0xFFFFFFFF),
          hoverGlow: const Color(0x662EE0A8),
          textShadows: darkShadow,
        );
      case AeroButtonVariant.danger:
        return _Win7BtnPalette(
          stops: down
              ? const <Color>[
                  Color(0xFFD9645F),
                  Color(0xFFB32925),
                  Color(0xFF941815),
                  Color(0xFFC4342F),
                ]
              : hover
                  ? const <Color>[
                      Color(0xFFFFC7C4),
                      Color(0xFFF2635E),
                      Color(0xFFCF2926),
                      Color(0xFFF56A64),
                    ]
                  : const <Color>[
                      Color(0xFFFFB2AE),
                      Color(0xFFE34E49),
                      Color(0xFFBA211E),
                      Color(0xFFE35650),
                    ],
          border: const Color(0xFF7D1614),
          foreground: const Color(0xFFFFFFFF),
          hoverGlow: const Color(0x66FF5E5E),
          textShadows: darkShadow,
        );
      case AeroButtonVariant.glass:
        return _Win7BtnPalette(
          stops: hover
              ? const <Color>[
                  Color(0x88FFFFFF),
                  Color(0x44CBEBFF),
                  Color(0x337EC8F8),
                  Color(0x66B0E3FF),
                ]
              : const <Color>[
                  Color(0x66FFFFFF),
                  Color(0x28D4ECFF),
                  Color(0x1E6EB4E8),
                  Color(0x389AD4FA),
                ],
          border: aero.isDark
              ? const Color(0x888BC8F5)
              : const Color(0x99205585),
          foreground: aero.captionText,
          hoverGlow: const Color(0x557AD4FF),
          textShadows: aero.isDark
              ? darkShadow
              : const <Shadow>[
                  Shadow(color: Color(0xEEFFFFFF), blurRadius: 8),
                  Shadow(color: Color(0xCCFFFFFF), blurRadius: 3),
                ],
        );
      case AeroButtonVariant.standard:
        if (!aero.isDark) {
          // Authentic Windows 7 Aero Classic silver-ice beveled push button!
          return _Win7BtnPalette(
            stops: down
                ? const <Color>[
                    Color(0xFFE2F1FC),
                    Color(0xFFC5E1F7),
                    Color(0xFFA7D2F2),
                    Color(0xFFCDE6FA),
                  ]
                : hover
                    ? const <Color>[
                        Color(0xFFEDF8FE),
                        Color(0xFFD6EEFC),
                        Color(0xFFB5DEF9),
                        Color(0xFFD9F0FE),
                      ]
                    : const <Color>[
                        Color(0xFFFCFDFF),
                        Color(0xFFECF1F7),
                        Color(0xFFD7E1EC),
                        Color(0xFFE7EFF7),
                      ],
            border: hover ? const Color(0xFF3C7FB1) : const Color(0xFF7B93AC),
            foreground: const Color(0xFF0E253D),
            hoverGlow: const Color(0x5564C2FF),
            textShadows: const <Shadow>[],
          );
        }
        return _Win7BtnPalette(
          stops: down
              ? const <Color>[
                  Color(0xFF2B4B6C),
                  Color(0xFF1D3956),
                  Color(0xFF132940),
                  Color(0xFF1E3E5E),
                ]
              : hover
                  ? const <Color>[
                      Color(0xFF4374A3),
                      Color(0xFF2B5682),
                      Color(0xFF1C4066),
                      Color(0xFF2E6396),
                    ]
                  : const <Color>[
                      Color(0xFF35597D),
                      Color(0xFF23415F),
                      Color(0xFF172E47),
                      Color(0xFF234466),
                    ],
          border: hover ? const Color(0xFF6CC8FF) : const Color(0xFF48739C),
          foreground: const Color(0xFFEBF6FF),
          hoverGlow: const Color(0x553BB5FF),
          textShadows: darkShadow,
        );
    }
  }
}

class _Win7BtnPalette {
  const _Win7BtnPalette({
    required this.stops,
    required this.border,
    required this.foreground,
    required this.hoverGlow,
    required this.textShadows,
  });

  final List<Color> stops;
  final Color border;
  final Color foreground;
  final Color hoverGlow;
  final List<Shadow> textShadows;
}

/// Pure-widgets Windows 7 Aero spinning crystal ring indicator.
class AeroSpinner extends StatefulWidget {
  const AeroSpinner({super.key, this.size = 18, this.color});
  final double size;
  final Color? color;

  @override
  State<AeroSpinner> createState() => _AeroSpinnerState();
}

class _AeroSpinnerState extends State<AeroSpinner>
    with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 950),
    )..repeat();
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.color ?? AeroThemeData.of(context).accentAzure;
    return SizedBox(
      width: widget.size,
      height: widget.size,
      child: AnimatedBuilder(
        animation: _ctrl,
        builder: (_, _) => CustomPaint(
          painter: _AeroSpinnerPainter(_ctrl.value * math.pi * 2, c),
        ),
      ),
    );
  }
}

class _AeroSpinnerPainter extends CustomPainter {
  const _AeroSpinnerPainter(this.angle, this.color);
  final double angle;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final stroke = math.max(1.8, size.width * 0.14);
    canvas.drawArc(
      rect.deflate(stroke / 2),
      0,
      math.pi * 2,
      false,
      Paint()
        ..color = color.withValues(alpha: 0.22)
        ..style = PaintingStyle.stroke
        ..strokeWidth = stroke,
    );
    canvas.drawArc(
      rect.deflate(stroke / 2),
      angle,
      math.pi * 1.35,
      false,
      Paint()
        ..color = color
        ..style = PaintingStyle.stroke
        ..strokeWidth = stroke
        ..strokeCap = StrokeCap.round,
    );
  }

  @override
  bool shouldRepaint(covariant _AeroSpinnerPainter oldDelegate) =>
      oldDelegate.angle != angle || oldDelegate.color != color;
}

/// Iconic Windows 7 Glossy Emerald Glass Progress Bar with continuous animated
/// white-emerald specular sheen gliding smoothly across the progress fill!
class AeroProgressBar extends StatefulWidget {
  const AeroProgressBar({
    super.key,
    required this.value,
    this.height = 14,
    this.danger = false,
    this.indeterminate = false,
  });

  final double value;
  final double height;
  final bool danger;
  final bool indeterminate;

  @override
  State<AeroProgressBar> createState() => _AeroProgressBarState();
}

class _AeroProgressBarState extends State<AeroProgressBar>
    with SingleTickerProviderStateMixin {
  late final AnimationController _sheenCtrl;

  @override
  void initState() {
    super.initState();
    _sheenCtrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1650),
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final animate = AeroThemeData.of(context).quality.enableShader;
    if (animate) {
      if (!_sheenCtrl.isAnimating) _sheenCtrl.repeat();
    } else {
      if (_sheenCtrl.isAnimating) _sheenCtrl.stop();
    }
  }

  @override
  void dispose() {
    _sheenCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final pct = widget.indeterminate ? 1.0 : widget.value.clamp(0.0, 1.0);
    final animate = aero.quality.enableShader;

    return Container(
      height: widget.height,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(3.5),
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: aero.isDark
              ? const <Color>[Color(0xFF0A1726), Color(0xFF142940)]
              : const <Color>[Color(0xFFC4D5E5), Color(0xFFEAF2FA)],
        ),
        border: Border.all(
          color: aero.isDark ? const Color(0xFF3E678E) : const Color(0xFF8AA4BE),
        ),
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(2.5),
        child: Align(
          alignment: Alignment.centerLeft,
          child: FractionallySizedBox(
            widthFactor: pct,
            heightFactor: 1.0,
            child: Stack(
              fit: StackFit.expand,
              children: <Widget>[
                DecoratedBox(
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topCenter,
                      end: Alignment.bottomCenter,
                      stops: const <double>[0.0, 0.48, 0.50, 1.0],
                      colors: widget.danger
                          ? const <Color>[
                              Color(0xFFFFB8B5),
                              Color(0xFFE84F4A),
                              Color(0xFFC41E1B),
                              Color(0xFFEB5752),
                            ]
                          : const <Color>[
                              Color(0xFFC6FFE5),
                              Color(0xFF3CEB92),
                              Color(0xFF06B056),
                              Color(0xFF34E58B),
                            ],
                    ),
                  ),
                ),
                // Classic Windows 7 gliding luminous white-emerald light sweep!
                if (animate && pct > 0.02)
                  AnimatedBuilder(
                    animation: _sheenCtrl,
                    builder: (_, _) => CustomPaint(
                      painter: _Win7ProgressSheenPainter(
                        phase: _sheenCtrl.value,
                        danger: widget.danger,
                      ),
                    ),
                  ),
                // Crisp inner 1px specular top edge highlight
                Align(
                  alignment: Alignment.topCenter,
                  child: Container(
                    height: 1.2,
                    color: const Color(0x99FFFFFF),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Win7ProgressSheenPainter extends CustomPainter {
  const _Win7ProgressSheenPainter({
    required this.phase,
    required this.danger,
  });

  final double phase;
  final bool danger;

  @override
  void paint(Canvas canvas, Size size) {
    final bandW = math.max(44.0, size.width * 0.36);
    final x = -bandW + (size.width + bandW * 2.0) * phase;
    final rect = Rect.fromLTWH(x, 0, bandW, size.height);
    canvas.drawRect(
      rect,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.centerLeft,
          end: Alignment.centerRight,
          stops: const <double>[0.0, 0.38, 0.52, 0.68, 1.0],
          colors: <Color>[
            const Color(0x00FFFFFF),
            danger ? const Color(0x44FFD4D0) : const Color(0x55B8FFE0),
            const Color(0xC8FFFFFF),
            danger ? const Color(0x44FFD4D0) : const Color(0x55B8FFE0),
            const Color(0x00FFFFFF),
          ],
        ).createShader(rect),
    );
  }

  @override
  bool shouldRepaint(covariant _Win7ProgressSheenPainter oldDelegate) =>
      oldDelegate.phase != phase || oldDelegate.danger != danger;
}

/// Luminous 3D Glass-Domed Hardware LED Indicator with optional live pulsing
/// breath glow when a Colab GPU job or WebSocket stream is active.
enum AeroLedColor { green, cyan, amber, red, off }

class AeroStatusLed extends StatefulWidget {
  const AeroStatusLed({
    super.key,
    required this.color,
    this.size = 9.0,
    this.label,
    this.pulse = false,
  });

  final AeroLedColor color;
  final double size;
  final String? label;
  final bool pulse;

  @override
  State<AeroStatusLed> createState() => _AeroStatusLedState();
}

class _AeroStatusLedState extends State<AeroStatusLed>
    with SingleTickerProviderStateMixin {
  AnimationController? _pulseCtrl;

  void _syncPulse(bool shouldPulse) {
    if (shouldPulse) {
      _pulseCtrl ??= AnimationController(
        vsync: this,
        duration: const Duration(milliseconds: 1200),
      );
      if (!_pulseCtrl!.isAnimating) {
        _pulseCtrl!.repeat(reverse: true);
      }
    } else {
      _pulseCtrl?.stop();
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final allowAnim = AeroThemeData.of(context).quality.enableShader;
    _syncPulse(widget.pulse && allowAnim && widget.color != AeroLedColor.off);
  }

  @override
  void didUpdateWidget(covariant AeroStatusLed oldWidget) {
    super.didUpdateWidget(oldWidget);
    final allowAnim = AeroThemeData.of(context).quality.enableShader;
    _syncPulse(widget.pulse && allowAnim && widget.color != AeroLedColor.off);
  }

  @override
  void dispose() {
    _pulseCtrl?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final (Color core, Color rim, Color glow) = switch (widget.color) {
      AeroLedColor.green => (
          const Color(0xFFA7F3D0),
          const Color(0xFF10B981),
          const Color(0x8810B981),
        ),
      AeroLedColor.cyan => (
          const Color(0xFFBAE6FD),
          const Color(0xFF0EA5E9),
          const Color(0x8838BDF8),
        ),
      AeroLedColor.amber => (
          const Color(0xFFFDE68A),
          const Color(0xFFF59E0B),
          const Color(0x88F59E0B),
        ),
      AeroLedColor.red => (
          const Color(0xFFFECACA),
          const Color(0xFFEF4444),
          const Color(0x88EF4444),
        ),
      AeroLedColor.off => (
          const Color(0xFF8EA4BC),
          const Color(0xFF475C72),
          const Color(0x00000000),
        ),
    };

    Widget buildDot(double pulseT) {
      final glowBlur = 5.5 + pulseT * 6.5;
      final glowSpread = 0.3 + pulseT * 1.4;
      return Container(
        width: widget.size,
        height: widget.size,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          gradient: RadialGradient(
            center: const Alignment(-0.32, -0.35),
            radius: 0.9,
            colors: <Color>[core, rim, rim.withValues(alpha: 0.85)],
          ),
          border: Border.all(
            color: const Color(0xAAFFFFFF),
            width: 0.8,
          ),
          boxShadow: widget.color == AeroLedColor.off
              ? const <BoxShadow>[]
              : <BoxShadow>[
                  BoxShadow(
                    color: glow.withValues(
                      alpha: (0.45 + pulseT * 0.45).clamp(0.0, 1.0),
                    ),
                    blurRadius: glowBlur,
                    spreadRadius: glowSpread,
                  ),
                ],
        ),
      );
    }

    final Widget led = (_pulseCtrl != null && _pulseCtrl!.isAnimating)
        ? AnimatedBuilder(
            animation: _pulseCtrl!,
            builder: (_, _) => buildDot(_pulseCtrl!.value),
          )
        : buildDot(0.2);

    if (widget.label == null) return led;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        led,
        const SizedBox(width: 5),
        Text(
          widget.label!,
          style: aeroMonoStyle(
            fontSize: 10.2,
            fontWeight: FontWeight.w700,
            color: aero.textSecondary,
          ),
        ),
      ],
    );
  }
}

/// Crisp 2000s Windows 7 Aero Glass Checkbox / Toggle Row (Zero Material Switch!).
class AeroDeckSwitch extends StatelessWidget {
  const AeroDeckSwitch({
    super.key,
    required this.label,
    required this.value,
    required this.onChanged,
    this.subtitle,
  });

  final String label;
  final String? subtitle;
  final bool value;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: () {
          HapticFeedback.selectionClick();
          AeroSoundEngine.instance.play(AeroSoundCue.click);
          onChanged(!value);
        },
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 5),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: <Widget>[
              // Authentic Windows 7 Aero Beveled Glossy Checkbox
              Container(
                width: 18,
                height: 18,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(3),
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    stops: const <double>[0.0, 0.48, 0.50, 1.0],
                    colors: value
                        ? const <Color>[
                            Color(0xFFA0DEFF),
                            Color(0xFF39A4EC),
                            Color(0xFF0E76CC),
                            Color(0xFF35AFF2),
                          ]
                        : aero.isDark
                            ? const <Color>[
                                Color(0xFF1A314A),
                                Color(0xFF112338),
                                Color(0xFF0B1A2B),
                                Color(0xFF12263D),
                              ]
                            : const <Color>[
                                Color(0xFFFFFFFF),
                                Color(0xFFF0F5FA),
                                Color(0xFFE0EAF4),
                                Color(0xFFF4F8FC),
                              ],
                  ),
                  border: Border.all(
                    color: value
                        ? const Color(0xFF165A99)
                        : aero.inputBorder,
                    width: 1.0,
                  ),
                ),
                alignment: Alignment.center,
                child: value
                    ? const AeroIcon(
                        AeroGlyph.check,
                        size: 12,
                        color: Color(0xFFFFFFFF),
                        glossy: false,
                      )
                    : null,
              ),
              const SizedBox(width: 9),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    Text(
                      label,
                      style: aeroUiStyle(
                        fontSize: 12.5,
                        fontWeight: FontWeight.w600,
                        color: aero.textPrimary,
                      ),
                    ),
                    if (subtitle != null)
                      Text(
                        subtitle!,
                        style: aeroUiStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w400,
                          color: aero.textMuted,
                        ),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// 100% Custom Pure-Widgets Windows 7 Recessed Text Input (`EditableText`).
/// Zero Material `TextField` — crisp 3px Windows 7 recessed bevel with glowing
/// Aero sky-blue focus ring!
class AeroTextField extends StatefulWidget {
  const AeroTextField({
    super.key,
    required this.label,
    required this.value,
    required this.onChanged,
    this.hintText,
    this.helperTag,
    this.mono = false,
    this.keyboardType,
    this.maxLines = 1,
    this.trailing,
  });

  final String label;
  final String value;
  final ValueChanged<String> onChanged;
  final String? hintText;
  final String? helperTag;
  final bool mono;
  final TextInputType? keyboardType;
  final int maxLines;
  final Widget? trailing;

  @override
  State<AeroTextField> createState() => _AeroTextFieldState();
}

class _AeroTextFieldState extends State<AeroTextField> {
  late final TextEditingController _ctrl;
  late final FocusNode _focusNode;
  bool _focused = false;

  @override
  void initState() {
    super.initState();
    _ctrl = TextEditingController(text: widget.value);
    _focusNode = FocusNode()..addListener(_onFocusChange);
  }

  void _onFocusChange() {
    if (mounted) setState(() => _focused = _focusNode.hasFocus);
  }

  @override
  void didUpdateWidget(covariant AeroTextField oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.value != _ctrl.text) {
      _ctrl.value = TextEditingValue(
        text: widget.value,
        selection: TextSelection.collapsed(offset: widget.value.length),
      );
    }
  }

  @override
  void dispose() {
    _focusNode.removeListener(_onFocusChange);
    _focusNode.dispose();
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final textStyle = widget.mono
        ? aeroMonoStyle(fontSize: 12.2, color: aero.textPrimary)
        : aeroUiStyle(fontSize: 12.6, color: aero.textPrimary);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Wrap(
          spacing: 6,
          runSpacing: 2,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: <Widget>[
            Text(
              widget.label,
              style: aeroUiStyle(
                fontSize: 11.4,
                fontWeight: FontWeight.w600,
                color: aero.textSecondary,
              ),
            ),
            if (widget.helperTag != null)
              Text(
                widget.helperTag!,
                style: aeroMonoStyle(
                  fontSize: 10.0,
                  color: aero.textMuted,
                ),
              ),
          ],
        ),
        const SizedBox(height: 4),
        Row(
          crossAxisAlignment: CrossAxisAlignment.center,
          children: <Widget>[
            Expanded(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () => _focusNode.requestFocus(),
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 9,
                    vertical: 7.5,
                  ),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(3.5),
                    color: aero.inputFill,
                    border: Border.all(
                      color: _focused
                          ? aero.inputFocusBorder
                          : aero.inputBorder,
                      width: 1.0,
                    ),
                    boxShadow: _focused
                        ? <BoxShadow>[
                            BoxShadow(
                              color: aero.inputFocusHalo,
                              blurRadius: 5,
                              spreadRadius: 0.6,
                            ),
                          ]
                        : const <BoxShadow>[],
                  ),
                  child: Stack(
                    alignment: Alignment.centerLeft,
                    children: <Widget>[
                      if (_ctrl.text.isEmpty && widget.hintText != null)
                        IgnorePointer(
                          child: Text(
                            widget.hintText!,
                            maxLines: widget.maxLines,
                            overflow: TextOverflow.ellipsis,
                            style: textStyle.copyWith(
                              color: aero.textMuted.withValues(alpha: 0.72),
                            ),
                          ),
                        ),
                      EditableText(
                        controller: _ctrl,
                        focusNode: _focusNode,
                        style: textStyle,
                        cursorColor: aero.accentAzure,
                        backgroundCursorColor: aero.dividerColor,
                        selectionColor: aero.selectionFill,
                        keyboardType: widget.keyboardType,
                        maxLines: widget.maxLines,
                        onChanged: (v) {
                          setState(() {});
                          widget.onChanged(v);
                        },
                      ),
                    ],
                  ),
                ),
              ),
            ),
            if (widget.trailing != null) ...<Widget>[
              const SizedBox(width: 6),
              widget.trailing!,
            ],
          ],
        ),
      ],
    );
  }
}

/// 100% Custom Pure-Widgets Windows 7 Glossy ComboBox (`OverlayEntry` popup).
/// Zero Material `DropdownButton` — opens a frosted Aero glass menu with
/// authentic Windows 7 sky-blue glass highlight bars!
class AeroDropdown<T> extends StatefulWidget {
  const AeroDropdown({
    super.key,
    required this.label,
    required this.value,
    required this.items,
    required this.onChanged,
    this.itemLabel,
    this.helperTag,
  });

  final String label;
  final T value;
  final List<T> items;
  final ValueChanged<T> onChanged;
  final String Function(T value)? itemLabel;
  final String? helperTag;

  @override
  State<AeroDropdown<T>> createState() => _AeroDropdownState<T>();
}

class _AeroDropdownState<T> extends State<AeroDropdown<T>> {
  final LayerLink _layerLink = LayerLink();
  OverlayEntry? _entry;
  bool _hovered = false;
  bool _open = false;

  @override
  void dispose() {
    _removeOverlay();
    super.dispose();
  }

  void _removeOverlay() {
    _entry?.remove();
    _entry = null;
    if (mounted && _open) setState(() => _open = false);
  }

  void _toggleMenu() {
    if (_entry != null) {
      _removeOverlay();
      return;
    }
    final renderBox = context.findRenderObject() as RenderBox?;
    if (renderBox == null) return;
    final size = renderBox.size;
    final offset = renderBox.localToGlobal(Offset.zero);
    final screen = MediaQuery.sizeOf(context);
    final aero = AeroThemeData.of(context);

    final estimatedHeight = (widget.items.length * 34.0 + 12.0).clamp(60.0, 260.0);
    final spaceBelow = screen.height - (offset.dy + size.height) - 16;
    final openUpward = spaceBelow < estimatedHeight && offset.dy > spaceBelow;

    setState(() => _open = true);
    _entry = OverlayEntry(
      builder: (overlayCtx) {
        return Stack(
          children: <Widget>[
            Positioned.fill(
              child: GestureDetector(
                behavior: HitTestBehavior.translucent,
                onTap: _removeOverlay,
                child: const SizedBox.expand(),
              ),
            ),
            CompositedTransformFollower(
              link: _layerLink,
              showWhenUnlinked: false,
              offset: Offset(
                0,
                openUpward ? -(estimatedHeight + 4) : size.height + 3,
              ),
              child: SizedBox(
                width: size.width,
                child: AeroThemeScope(
                  data: aero,
                  child: _AeroComboPopup<T>(
                    items: widget.items,
                    selected: widget.value,
                    maxHeight: estimatedHeight,
                    itemLabel: (v) => widget.itemLabel?.call(v) ?? v.toString(),
                    onSelect: (val) {
                      _removeOverlay();
                      HapticFeedback.selectionClick();
                      AeroSoundEngine.instance.play(AeroSoundCue.click);
                      widget.onChanged(val);
                    },
                  ),
                ),
              ),
            ),
          ],
        );
      },
    );
    Overlay.of(context).insert(_entry!);
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final effectiveVal =
        widget.items.contains(widget.value) ? widget.value : widget.items.first;
    final displayText =
        widget.itemLabel?.call(effectiveVal) ?? effectiveVal.toString();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Wrap(
          spacing: 6,
          children: <Widget>[
            Text(
              widget.label,
              style: aeroUiStyle(
                fontSize: 11.4,
                fontWeight: FontWeight.w600,
                color: aero.textSecondary,
              ),
            ),
            if (widget.helperTag != null)
              Text(
                widget.helperTag!,
                style: aeroMonoStyle(fontSize: 10, color: aero.textMuted),
              ),
          ],
        ),
        const SizedBox(height: 4),
        CompositedTransformTarget(
          link: _layerLink,
          child: MouseRegion(
            cursor: SystemMouseCursors.click,
            onEnter: (_) => setState(() => _hovered = true),
            onExit: (_) => setState(() => _hovered = false),
            child: GestureDetector(
              onTap: _toggleMenu,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 7),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(3.5),
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    stops: const <double>[0.0, 0.48, 0.50, 1.0],
                    colors: aero.isDark
                        ? (_open || _hovered
                            ? const <Color>[
                                Color(0xFF2E547A),
                                Color(0xFF1F3F61),
                                Color(0xFF142D47),
                                Color(0xFF1D3E5E),
                              ]
                            : const <Color>[
                                Color(0xFF223C59),
                                Color(0xFF162C44),
                                Color(0xFF0E2034),
                                Color(0xFF152C44),
                              ])
                        : (_open || _hovered
                            ? const <Color>[
                                Color(0xFFF2FAFF),
                                Color(0xFFDCEEFB),
                                Color(0xFFC2E2F8),
                                Color(0xFFDCF0FD),
                              ]
                            : const <Color>[
                                Color(0xFFFFFFFF),
                                Color(0xFFF0F4F8),
                                Color(0xFFDEE7F0),
                                Color(0xFFECF2F8),
                              ]),
                  ),
                  border: Border.all(
                    color: _open || _hovered
                        ? aero.inputFocusBorder
                        : aero.inputBorder,
                    width: 1.0,
                  ),
                ),
                child: Row(
                  children: <Widget>[
                    Expanded(
                      child: Text(
                        displayText,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: aeroUiStyle(
                          fontSize: 12.2,
                          fontWeight: FontWeight.w500,
                          color: aero.textPrimary,
                        ),
                      ),
                    ),
                    const SizedBox(width: 6),
                    AeroIcon(
                      AeroGlyph.chevronDown,
                      size: 13,
                      color: aero.textSecondary,
                      glossy: false,
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class _AeroComboPopup<T> extends StatefulWidget {
  const _AeroComboPopup({
    required this.items,
    required this.selected,
    required this.maxHeight,
    required this.itemLabel,
    required this.onSelect,
  });

  final List<T> items;
  final T selected;
  final double maxHeight;
  final String Function(T) itemLabel;
  final ValueChanged<T> onSelect;

  @override
  State<_AeroComboPopup<T>> createState() => _AeroComboPopupState<T>();
}

class _AeroComboPopupState<T> extends State<_AeroComboPopup<T>> {
  int? _hoverIdx;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final sigma = aero.blurSigma;

    return Container(
      constraints: BoxConstraints(maxHeight: widget.maxHeight),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(5),
        border: Border.all(color: aero.glassOuterBorder),
        boxShadow: <BoxShadow>[
          BoxShadow(
            color: aero.glassShadow,
            blurRadius: 16,
            offset: const Offset(0, 6),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(4.2),
        child: Stack(
          children: <Widget>[
            if (sigma > 0)
              Positioned.fill(
                child: BackdropFilter(
                  filter: ImageFilter.blur(sigmaX: sigma, sigmaY: sigma),
                  child: const SizedBox.expand(),
                ),
              ),
            Container(
              color: aero.isDark
                  ? const Color(0xEC0E2034)
                  : const Color(0xF5F7FBFF),
              padding: const EdgeInsets.all(3),
              child: ListView.builder(
                padding: EdgeInsets.zero,
                shrinkWrap: true,
                itemCount: widget.items.length,
                itemBuilder: (ctx, idx) {
                  final item = widget.items[idx];
                  final isSel = item == widget.selected;
                  final isHov = _hoverIdx == idx;
                  return MouseRegion(
                    cursor: SystemMouseCursors.click,
                    onEnter: (_) => setState(() => _hoverIdx = idx),
                    onExit: (_) => setState(() => _hoverIdx = null),
                    child: GestureDetector(
                      onTap: () => widget.onSelect(item),
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 9,
                          vertical: 7,
                        ),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(3),
                          gradient: (isSel || isHov)
                              ? LinearGradient(
                                  begin: Alignment.topCenter,
                                  end: Alignment.bottomCenter,
                                  colors: aero.isDark
                                      ? const <Color>[
                                          Color(0x992D8FE0),
                                          Color(0x991664B3),
                                        ]
                                      : const <Color>[
                                          Color(0xFFE6F4FE),
                                          Color(0xFFBBE1FB),
                                        ],
                                )
                              : null,
                          border: Border.all(
                            color: (isSel || isHov)
                                ? aero.selectionBorder
                                : const Color(0x00000000),
                            width: 0.9,
                          ),
                        ),
                        child: Text(
                          widget.itemLabel(item),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: aeroUiStyle(
                            fontSize: 12.2,
                            fontWeight: isSel ? FontWeight.w700 : FontWeight.w500,
                            color: aero.textPrimary,
                          ),
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Authentic Windows 7 Glossy Segmented Control Bar (crisp, never truncated!).
class AeroSegmentedControl<T> extends StatelessWidget {
  const AeroSegmentedControl({
    super.key,
    required this.selected,
    required this.segments,
    required this.onChanged,
  });

  final T selected;
  final List<({T value, String label, AeroGlyph? glyph})> segments;
  final ValueChanged<T> onChanged;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Container(
      padding: const EdgeInsets.all(2.5),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(4.5),
        color: aero.isDark ? const Color(0xAA081524) : const Color(0xFFD6E4F0),
        border: Border.all(color: aero.inputBorder, width: 1.0),
      ),
      child: Row(
        children: segments.map((seg) {
          final active = seg.value == selected;
          return Expanded(
            child: MouseRegion(
              cursor: SystemMouseCursors.click,
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () {
                  HapticFeedback.selectionClick();
                  AeroSoundEngine.instance.play(AeroSoundCue.click);
                  onChanged(seg.value);
                },
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    vertical: 6.5,
                    horizontal: 6,
                  ),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(3),
                    gradient: active
                        ? const LinearGradient(
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                            stops: <double>[0.0, 0.48, 0.50, 1.0],
                            colors: <Color>[
                              Color(0xFF96DAFF),
                              Color(0xFF339FE8),
                              Color(0xFF0E74CB),
                              Color(0xFF37B1F2),
                            ],
                          )
                        : null,
                    border: active
                        ? Border.all(color: const Color(0xFF145692), width: 0.9)
                        : null,
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: <Widget>[
                      if (seg.glyph != null) ...<Widget>[
                        AeroIcon(
                          seg.glyph!,
                          size: 13.5,
                          color: active ? const Color(0xFFFFFFFF) : aero.textSecondary,
                          glossy: !active,
                        ),
                        const SizedBox(width: 5),
                      ],
                      Flexible(
                        child: Text(
                          seg.label,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: aeroUiStyle(
                            fontSize: 11.8,
                            fontWeight: active ? FontWeight.w700 : FontWeight.w600,
                            color: active
                                ? const Color(0xFFFFFFFF)
                                : aero.textSecondary,
                            shadows: active
                                ? const <Shadow>[
                                    Shadow(
                                      color: Color(0x77001B3B),
                                      blurRadius: 2,
                                      offset: Offset(0, 1),
                                    ),
                                  ]
                                : null,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          );
        }).toList(),
      ),
    );
  }
}

/// Compact Windows 7 Aero Glass Pill / Micro-Badge.
class AeroBadge extends StatelessWidget {
  const AeroBadge({
    super.key,
    required this.text,
    this.color,
    this.mono = false,
  });

  final String text;
  final Color? color;
  final bool mono;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final c = color ?? aero.accentAzure;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6.5, vertical: 2.5),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(3.5),
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[
            c.withValues(alpha: aero.isDark ? 0.28 : 0.16),
            c.withValues(alpha: aero.isDark ? 0.16 : 0.08),
          ],
        ),
        border: Border.all(
          color: c.withValues(alpha: aero.isDark ? 0.62 : 0.48),
          width: 0.9,
        ),
      ),
      child: Text(
        text,
        style: mono
            ? aeroMonoStyle(
                fontSize: 10.2,
                fontWeight: FontWeight.w700,
                color: aero.isDark ? c : Color.lerp(c, const Color(0xFF071B30), 0.35),
              )
            : aeroUiStyle(
                fontSize: 10.4,
                fontWeight: FontWeight.w700,
                color: aero.isDark ? c : Color.lerp(c, const Color(0xFF071B30), 0.35),
              ),
      ),
    );
  }
}

/// Pure-widgets selectable read-only text block (zero Material `SelectableText`).
class AeroSelectableText extends StatefulWidget {
  const AeroSelectableText(
    this.text, {
    super.key,
    required this.style,
  });

  final String text;
  final TextStyle style;

  @override
  State<AeroSelectableText> createState() => _AeroSelectableTextState();
}

class _AeroSelectableTextState extends State<AeroSelectableText> {
  late final TextEditingController _ctrl;
  late final FocusNode _focus;

  @override
  void initState() {
    super.initState();
    _ctrl = TextEditingController(text: widget.text);
    _focus = FocusNode();
  }

  @override
  void didUpdateWidget(covariant AeroSelectableText oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.text != _ctrl.text) {
      _ctrl.text = widget.text;
    }
  }

  @override
  void dispose() {
    _focus.dispose();
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return EditableText(
      controller: _ctrl,
      focusNode: _focus,
      style: widget.style,
      cursorColor: aero.vfdCyan,
      backgroundCursorColor: aero.vfdBevelInner,
      selectionColor: aero.selectionFill,
      readOnly: true,
      showCursor: false,
      maxLines: null,
    );
  }
}

/// Sleek horizontal hairline divider (zero Material `Divider`).
class AeroDivider extends StatelessWidget {
  const AeroDivider({super.key, this.height = 14, this.color});
  final double height;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final c = color ?? AeroThemeData.of(context).dividerColor;
    return SizedBox(
      height: height,
      child: Center(
        child: Container(height: 1, color: c),
      ),
    );
  }
}
