import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../theme/aero_theme.dart';

enum AeroButtonVariant { primary, aqua, neutral, amber, danger }

/// Tactile Windows Vista / 7 Aero Gel Button with split-horizon 48% top meniscus
/// gloss, bottom radial hover glow, spring press-in scale, and native haptics.
class AeroGelButton extends StatefulWidget {
  const AeroGelButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.icon,
    this.variant = AeroButtonVariant.neutral,
    this.compact = false,
    this.busy = false,
    this.expand = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final IconData? icon;
  final AeroButtonVariant variant;
  final bool compact;
  final bool busy;
  final bool expand;

  @override
  State<AeroGelButton> createState() => _AeroGelButtonState();
}

class _AeroGelButtonState extends State<AeroGelButton> {
  bool _hovered = false;
  bool _pressed = false;

  (Color top, Color mid, Color bot, Color glow, Color fg) _palette(
    AeroThemeData aero,
  ) {
    switch (widget.variant) {
      case AeroButtonVariant.primary:
        return (
          const Color(0xFF39B5F5),
          const Color(0xFF0A84CE),
          const Color(0xFF065E9B),
          const Color(0xFF5CE1FF),
          Colors.white,
        );
      case AeroButtonVariant.aqua:
        return (
          const Color(0xFF3BDAC9),
          const Color(0xFF0D9488),
          const Color(0xFF0B6862),
          const Color(0xFF5EEAD4),
          Colors.white,
        );
      case AeroButtonVariant.amber:
        return (
          const Color(0xFFFBBF24),
          const Color(0xFFD97706),
          const Color(0xFF9A4D05),
          const Color(0xFFFDE68A),
          const Color(0xFF1A0F00),
        );
      case AeroButtonVariant.danger:
        return (
          const Color(0xFFF87171),
          const Color(0xFFDC2626),
          const Color(0xFF991B1B),
          const Color(0xFFFCA5A5),
          Colors.white,
        );
      case AeroButtonVariant.neutral:
        if (aero.isDark) {
          return (
            const Color(0xFF2B415A),
            const Color(0xFF1C2D42),
            const Color(0xFF132030),
            const Color(0xFF38BDF8),
            const Color(0xFFECF6FF),
          );
        }
        return (
          const Color(0xFFFFFFFF),
          const Color(0xFFE5F0FB),
          const Color(0xFFCCE0F4),
          const Color(0xFF0EA5E9),
          const Color(0xFF0D2842),
        );
    }
  }

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final enabled = widget.onPressed != null && !widget.busy;
    final (top, mid, bot, glow, fg) = _palette(aero);

    final radius = BorderRadius.circular(widget.compact ? 8 : 10);
    final pad = widget.compact
        ? const EdgeInsets.symmetric(horizontal: 11, vertical: 7)
        : const EdgeInsets.symmetric(horizontal: 15, vertical: 10);

    final child = MouseRegion(
      cursor: enabled ? SystemMouseCursors.click : SystemMouseCursors.basic,
      onEnter: (_) => setState(() => _hovered = true),
      onExit: (_) => setState(() {
        _hovered = false;
        _pressed = false;
      }),
      child: GestureDetector(
        onTapDown: enabled
            ? (_) {
                setState(() => _pressed = true);
                if (widget.variant == AeroButtonVariant.danger ||
                    widget.variant == AeroButtonVariant.primary) {
                  HapticFeedback.mediumImpact();
                } else {
                  HapticFeedback.selectionClick();
                }
              }
            : null,
        onTapUp: enabled ? (_) => setState(() => _pressed = false) : null,
        onTapCancel: () => setState(() => _pressed = false),
        onTap: enabled ? widget.onPressed : null,
        child: AnimatedScale(
          duration: const Duration(milliseconds: 110),
          curve: Curves.easeOutCubic,
          scale: _pressed ? 0.975 : 1.0,
          child: AnimatedOpacity(
            duration: const Duration(milliseconds: 140),
            opacity: enabled ? 1.0 : 0.48,
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 150),
              decoration: BoxDecoration(
                borderRadius: radius,
                border: Border.all(
                  color: _hovered
                      ? glow.withValues(alpha: 0.85)
                      : aero.outerBorder,
                  width: 1,
                ),
                boxShadow: <BoxShadow>[
                  BoxShadow(
                    color: _hovered
                        ? glow.withValues(alpha: 0.36)
                        : aero.ambientShadow.withValues(alpha: 0.45),
                    blurRadius: _hovered ? 14 : 6,
                    offset: Offset(0, _pressed ? 1 : 3),
                  ),
                ],
              ),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(widget.compact ? 7 : 9),
                child: Stack(
                  alignment: Alignment.center,
                  children: <Widget>[
                    // Base vertical gel gradient
                    Positioned.fill(
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          gradient: LinearGradient(
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                            stops: const <double>[0.0, 0.49, 0.51, 1.0],
                            colors: <Color>[
                              top,
                              mid,
                              Color.lerp(mid, bot, 0.45)!,
                              bot,
                            ],
                          ),
                        ),
                      ),
                    ),
                    // Crisp split-horizon top 47% meniscus gloss reflection
                    Positioned(
                      left: 1,
                      right: 1,
                      top: 1,
                      height: widget.compact ? 14 : 18,
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.vertical(
                            top: Radius.circular(widget.compact ? 6 : 8),
                          ),
                          gradient: LinearGradient(
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                            colors: <Color>[
                              Colors.white.withValues(
                                alpha: widget.variant == AeroButtonVariant.neutral &&
                                        !aero.isDark
                                    ? 0.82
                                    : 0.44,
                              ),
                              Colors.white.withValues(alpha: 0.08),
                            ],
                          ),
                        ),
                      ),
                    ),
                    // Windows 7 Aero bottom radial glow on hover
                    if (_hovered && enabled)
                      Positioned.fill(
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            gradient: RadialGradient(
                              center: const Alignment(0, 1.15),
                              radius: 1.1,
                              colors: <Color>[
                                glow.withValues(alpha: 0.46),
                                glow.withValues(alpha: 0.0),
                              ],
                            ),
                          ),
                        ),
                      ),
                    // 1px inner specular highlight rim
                    Positioned.fill(
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          borderRadius:
                              BorderRadius.circular(widget.compact ? 7 : 9),
                          border: Border.all(
                            color: Colors.white.withValues(alpha: 0.28),
                            width: 1,
                          ),
                        ),
                      ),
                    ),
                    // Button content
                    Padding(
                      padding: pad,
                      child: Row(
                        mainAxisSize:
                            widget.expand ? MainAxisSize.max : MainAxisSize.min,
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: <Widget>[
                          if (widget.busy) ...<Widget>[
                            SizedBox(
                              width: 13,
                              height: 13,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                valueColor: AlwaysStoppedAnimation<Color>(fg),
                              ),
                            ),
                            const SizedBox(width: 8),
                          ] else if (widget.icon != null) ...<Widget>[
                            Icon(
                              widget.icon,
                              size: widget.compact ? 14 : 16,
                              color: fg,
                            ),
                            const SizedBox(width: 7),
                          ],
                          Flexible(
                            child: Text(
                              widget.label,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontFamily: 'Inter',
                                fontSize: widget.compact ? 12 : 13,
                                fontWeight: FontWeight.w600,
                                letterSpacing: 0.15,
                                color: fg,
                                shadows: widget.variant == AeroButtonVariant.neutral &&
                                        !aero.isDark
                                    ? null
                                    : const <Shadow>[
                                        Shadow(
                                          color: Color(0x66000000),
                                          offset: Offset(0, 1),
                                          blurRadius: 2,
                                        ),
                                      ],
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );

    return widget.expand ? SizedBox(width: double.infinity, child: child) : child;
  }
}

/// Luminous glass-domed 2000s hardware status LED.
enum AeroLedColor { off, green, cyan, amber, red }

class AeroStatusLed extends StatelessWidget {
  const AeroStatusLed({
    super.key,
    required this.color,
    this.size = 10,
    this.label,
  });

  final AeroLedColor color;
  final double size;
  final String? label;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    final (Color core, Color halo) = switch (color) {
      AeroLedColor.green => (const Color(0xFF34D399), const Color(0x8834D399)),
      AeroLedColor.cyan => (const Color(0xFF38BDF8), const Color(0x8838BDF8)),
      AeroLedColor.amber => (const Color(0xFFFBBF24), const Color(0x88F59E0B)),
      AeroLedColor.red => (const Color(0xFFF43F5E), const Color(0x88F43F5E)),
      AeroLedColor.off => (
          aero.isDark ? const Color(0xFF33475E) : const Color(0xFF8AA3BC),
          Colors.transparent,
        ),
    };

    final dot = Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        gradient: RadialGradient(
          center: const Alignment(-0.35, -0.35),
          radius: 0.85,
          colors: <Color>[
            Color.lerp(core, Colors.white, color == AeroLedColor.off ? 0.15 : 0.65)!,
            core,
            Color.lerp(core, Colors.black, 0.45)!,
          ],
        ),
        border: Border.all(
          color: Colors.black.withValues(alpha: 0.55),
          width: 0.8,
        ),
        boxShadow: color == AeroLedColor.off
            ? null
            : <BoxShadow>[
                BoxShadow(color: halo, blurRadius: size * 0.9, spreadRadius: 1),
              ],
      ),
    );

    if (label == null) return dot;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        dot,
        const SizedBox(width: 6),
        Text(
          label!,
          style: TextStyle(
            fontFamily: 'Inter',
            fontSize: 11.5,
            fontWeight: FontWeight.w600,
            color: aero.textSecondary,
          ),
        ),
      ],
    );
  }
}

/// Tactile glossy 2000s hardware toggle switch with inner bevel & glowing track.
class AeroDeckSwitch extends StatelessWidget {
  const AeroDeckSwitch({
    super.key,
    required this.value,
    required this.onChanged,
    required this.label,
    this.subtitle,
  });

  final bool value;
  final ValueChanged<bool> onChanged;
  final String label;
  final String? subtitle;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return InkWell(
      onTap: () {
        HapticFeedback.selectionClick();
        onChanged(!value);
      },
      borderRadius: BorderRadius.circular(10),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 2),
        child: Row(
          children: <Widget>[
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  Text(
                    label,
                    style: TextStyle(
                      fontFamily: 'Inter',
                      fontSize: 12.8,
                      fontWeight: FontWeight.w600,
                      color: aero.textPrimary,
                    ),
                  ),
                  if (subtitle != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 1),
                      child: Text(
                        subtitle!,
                        style: TextStyle(
                          fontFamily: 'Inter',
                          fontSize: 11.2,
                          color: aero.textMuted,
                        ),
                      ),
                    ),
                ],
              ),
            ),
            const SizedBox(width: 12),
            AnimatedContainer(
              duration: const Duration(milliseconds: 180),
              curve: Curves.easeOutCubic,
              width: 46,
              height: 25,
              padding: const EdgeInsets.all(2.5),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(14),
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: value
                      ? <Color>[
                          const Color(0xFF0A6FB3),
                          aero.accentPrimary,
                        ]
                      : <Color>[
                          aero.isDark
                              ? const Color(0xFF0B1420)
                              : const Color(0xFF9FB8D0),
                          aero.isDark
                              ? const Color(0xFF18283B)
                              : const Color(0xFFC8DCF0),
                        ],
                ),
                border: Border.all(
                  color: value ? aero.accentAqua : aero.outerBorder,
                  width: 1,
                ),
                boxShadow: value
                    ? <BoxShadow>[
                        BoxShadow(
                          color: aero.accentGlow,
                          blurRadius: 10,
                        ),
                      ]
                    : null,
              ),
              child: AnimatedAlign(
                duration: const Duration(milliseconds: 180),
                curve: Curves.easeOutBack,
                alignment:
                    value ? Alignment.centerRight : Alignment.centerLeft,
                child: Container(
                  width: 19,
                  height: 19,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: const LinearGradient(
                      begin: Alignment.topCenter,
                      end: Alignment.bottomCenter,
                      colors: <Color>[
                        Color(0xFFFFFFFF),
                        Color(0xFFDCEBF8),
                        Color(0xFFB5CDE4),
                      ],
                    ),
                    border: Border.all(
                      color: Colors.black.withValues(alpha: 0.35),
                      width: 0.8,
                    ),
                    boxShadow: const <BoxShadow>[
                      BoxShadow(
                        color: Color(0x55000000),
                        blurRadius: 3,
                        offset: Offset(0, 1),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Glossy smoked-glass multi-segment hardware selector bar.
class AeroSegmentedControl<T> extends StatelessWidget {
  const AeroSegmentedControl({
    super.key,
    required this.segments,
    required this.selected,
    required this.onChanged,
  });

  final List<({T value, String label, IconData? icon})> segments;
  final T selected;
  final ValueChanged<T> onChanged;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(10),
        color: aero.inputFill,
        border: Border.all(color: aero.inputBorder, width: 1),
      ),
      child: Row(
        children: segments.map((seg) {
          final active = seg.value == selected;
          return Expanded(
            child: MouseRegion(
              cursor: SystemMouseCursors.click,
              child: GestureDetector(
                onTap: () {
                  if (!active) {
                    HapticFeedback.selectionClick();
                    onChanged(seg.value);
                  }
                },
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 160),
                  curve: Curves.easeOutCubic,
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(7),
                    gradient: active
                        ? LinearGradient(
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                            stops: const <double>[0.0, 0.48, 0.52, 1.0],
                            colors: <Color>[
                              const Color(0xFF42BEFA),
                              const Color(0xFF0E88D3),
                              const Color(0xFF0A6FB3),
                              const Color(0xFF085B94),
                            ],
                          )
                        : null,
                    border: active
                        ? Border.all(
                            color: Colors.white.withValues(alpha: 0.35),
                            width: 1,
                          )
                        : null,
                    boxShadow: active
                        ? <BoxShadow>[
                            BoxShadow(
                              color: aero.accentGlow,
                              blurRadius: 10,
                            ),
                          ]
                        : null,
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: <Widget>[
                      if (seg.icon != null) ...<Widget>[
                        Icon(
                          seg.icon,
                          size: 14,
                          color: active ? Colors.white : aero.textSecondary,
                        ),
                        const SizedBox(width: 6),
                      ],
                      Flexible(
                        child: Text(
                          seg.label,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontFamily: 'Inter',
                            fontSize: 12,
                            fontWeight: active ? FontWeight.w700 : FontWeight.w500,
                            color: active ? Colors.white : aero.textSecondary,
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

/// Recessed high-contrast Aero input field.
class AeroFieldLabel extends StatelessWidget {
  const AeroFieldLabel(this.label, {super.key, this.hint});
  final String label;
  final String? hint;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 5),
      child: Row(
        children: <Widget>[
          Expanded(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontFamily: 'Inter',
                fontSize: 11.5,
                fontWeight: FontWeight.w600,
                letterSpacing: 0.3,
                color: aero.textSecondary,
              ),
            ),
          ),
          if (hint != null) ...<Widget>[
            const SizedBox(width: 8),
            Flexible(
              child: Text(
                hint!,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.right,
                style: aeroMonoStyle(fontSize: 10.5, color: aero.textMuted),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class AeroTextField extends StatelessWidget {
  const AeroTextField({
    super.key,
    required this.label,
    required this.value,
    required this.onChanged,
    this.hintText,
    this.helperTag,
    this.mono = false,
    this.maxLines = 1,
    this.keyboardType,
    this.trailing,
  });

  final String label;
  final String value;
  final ValueChanged<String> onChanged;
  final String? hintText;
  final String? helperTag;
  final bool mono;
  final int maxLines;
  final TextInputType? keyboardType;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        AeroFieldLabel(label, hint: helperTag),
        Row(
          children: <Widget>[
            Expanded(
              child: _SyncedAeroInput(
                value: value,
                onChanged: onChanged,
                hintText: hintText,
                mono: mono,
                maxLines: maxLines,
                keyboardType: keyboardType,
                aero: aero,
              ),
            ),
            if (trailing != null) ...<Widget>[
              const SizedBox(width: 8),
              trailing!,
            ],
          ],
        ),
      ],
    );
  }
}

class _SyncedAeroInput extends StatefulWidget {
  const _SyncedAeroInput({
    required this.value,
    required this.onChanged,
    required this.aero,
    this.hintText,
    this.mono = false,
    this.maxLines = 1,
    this.keyboardType,
  });

  final String value;
  final ValueChanged<String> onChanged;
  final AeroThemeData aero;
  final String? hintText;
  final bool mono;
  final int maxLines;
  final TextInputType? keyboardType;

  @override
  State<_SyncedAeroInput> createState() => _SyncedAeroInputState();
}

class _SyncedAeroInputState extends State<_SyncedAeroInput> {
  late final TextEditingController _ctrl;

  @override
  void initState() {
    super.initState();
    _ctrl = TextEditingController(text: widget.value);
  }

  @override
  void didUpdateWidget(_SyncedAeroInput oldWidget) {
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
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final aero = widget.aero;
    return TextField(
      controller: _ctrl,
      onChanged: widget.onChanged,
      maxLines: widget.maxLines,
      keyboardType: widget.keyboardType,
      style: widget.mono
          ? aeroMonoStyle(fontSize: 12.5, color: aero.textPrimary)
          : TextStyle(
              fontFamily: 'Inter',
              fontSize: 13,
              color: aero.textPrimary,
            ),
      decoration: InputDecoration(
        isDense: true,
        hintText: widget.hintText,
        hintStyle: TextStyle(
          fontFamily: widget.mono ? 'JetBrainsMono' : 'Inter',
          fontSize: 12,
          color: aero.textMuted.withValues(alpha: 0.72),
        ),
        filled: true,
        fillColor: aero.inputFill,
        contentPadding: const EdgeInsets.symmetric(horizontal: 11, vertical: 10),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: BorderSide(color: aero.inputBorder, width: 1),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(8),
          borderSide: BorderSide(color: aero.accentPrimary, width: 1.5),
        ),
      ),
    );
  }
}

/// Recessed high-contrast Aero dropdown selector.
class AeroDropdown<T> extends StatelessWidget {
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
  final String Function(T item)? itemLabel;
  final String? helperTag;

  @override
  Widget build(BuildContext context) {
    final aero = AeroThemeData.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        AeroFieldLabel(label, hint: helperTag),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(8),
            color: aero.inputFill,
            border: Border.all(color: aero.inputBorder, width: 1),
          ),
          child: DropdownButtonHideUnderline(
            child: DropdownButton<T>(
              value: items.contains(value) ? value : items.first,
              isExpanded: true,
              isDense: false,
              dropdownColor: aero.isDark
                  ? const Color(0xFF101D2D)
                  : const Color(0xFFF3F9FF),
              icon: Icon(
                Icons.unfold_more_rounded,
                size: 18,
                color: aero.accentPrimary,
              ),
              style: TextStyle(
                fontFamily: 'Inter',
                fontSize: 12.8,
                fontWeight: FontWeight.w500,
                color: aero.textPrimary,
              ),
              items: items
                  .map(
                    (it) => DropdownMenuItem<T>(
                      value: it,
                      child: Text(
                        itemLabel != null ? itemLabel!(it) : it.toString(),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  )
                  .toList(),
              onChanged: (next) {
                if (next != null) {
                  HapticFeedback.selectionClick();
                  onChanged(next);
                }
              },
            ),
          ),
        ),
      ],
    );
  }
}

/// Glossy 2000s hardware badge chip (for GPU recommendations, status tags, etc.).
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
    final c = color ?? aero.accentPrimary;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(6),
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[
            c.withValues(alpha: aero.isDark ? 0.28 : 0.20),
            c.withValues(alpha: aero.isDark ? 0.14 : 0.10),
          ],
        ),
        border: Border.all(color: c.withValues(alpha: 0.55), width: 1),
      ),
      child: Text(
        text,
        style: mono
            ? aeroMonoStyle(
                fontSize: 10.5,
                fontWeight: FontWeight.w600,
                color: aero.isDark ? Color.lerp(c, Colors.white, 0.35) : c,
              )
            : TextStyle(
                fontFamily: 'Inter',
                fontSize: 10.8,
                fontWeight: FontWeight.w700,
                color: aero.isDark ? Color.lerp(c, Colors.white, 0.35) : c,
              ),
      ),
    );
  }
}
