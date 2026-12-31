import 'package:material_ui/material_ui.dart';

/// Switchable Frutiger Aero / Windows Vista & 7 Aero Glass themes.
enum AeroThemeMode {
  obsidian('Aero Obsidian', 'Dark Smoked Glass'),
  crystal('Aero Crystal', 'Light Sky Glass');

  const AeroThemeMode(this.label, this.subtitle);
  final String label;
  final String subtitle;
}

/// Optical blur & shader fidelity preset for older GPUs or battery saving.
enum AeroGlassQuality {
  full('Full Aero Glass', 18.0, true),
  balanced('Balanced Glass', 8.0, true),
  lowGpu('Low-GPU Solid', 0.0, false);

  const AeroGlassQuality(this.label, this.blurSigma, this.useShader);
  final String label;
  final double blurSigma;
  final bool useShader;
}

/// Responsive layout override (matches 4-breakpoint architecture).
enum DeckLayoutMode {
  auto('Auto (Device Aware)'),
  phone('Phone (<680px)'),
  tablet('Tablet (680-1100px)'),
  desktop('Desktop (1101-1679px)'),
  ultrawide('Ultrawide (≥1680px)');

  const DeckLayoutMode(this.label);
  final String label;
}

/// Resolved responsive device class.
enum DeckDeviceClass { phone, tablet, desktop, ultrawide }

DeckDeviceClass resolveDeviceClass(double width, DeckLayoutMode override) {
  switch (override) {
    case DeckLayoutMode.phone:
      return DeckDeviceClass.phone;
    case DeckLayoutMode.tablet:
      return DeckDeviceClass.tablet;
    case DeckLayoutMode.desktop:
      return DeckDeviceClass.desktop;
    case DeckLayoutMode.ultrawide:
      return DeckDeviceClass.ultrawide;
    case DeckLayoutMode.auto:
      if (width < 680) return DeckDeviceClass.phone;
      if (width <= 1100) return DeckDeviceClass.tablet;
      if (width >= 1680) return DeckDeviceClass.ultrawide;
      return DeckDeviceClass.desktop;
  }
}

/// Tabular JetBrains Mono text style for VFD telemetry, resolutions, and live logs.
TextStyle aeroMonoStyle({
  double fontSize = 12.5,
  FontWeight fontWeight = FontWeight.w500,
  Color? color,
  double? height,
  double letterSpacing = 0.2,
}) {
  return TextStyle(
    fontFamily: 'JetBrainsMono',
    fontSize: fontSize,
    fontWeight: fontWeight,
    color: color,
    height: height,
    letterSpacing: letterSpacing,
    fontFeatures: const <FontFeature>[FontFeature.tabularFigures()],
  );
}

/// Custom ThemeExtension owning every optical glass, rim, sheen, and VFD color.
class AeroThemeData extends ThemeExtension<AeroThemeData> {
  const AeroThemeData({
    required this.mode,
    required this.quality,
    required this.isDark,
    required this.canvasTop,
    required this.canvasMid,
    required this.canvasBottom,
    required this.glassFill,
    required this.glassFillElevated,
    required this.glassHeaderFill,
    required this.innerSpecularRim,
    required this.outerBorder,
    required this.sheenTop,
    required this.sheenBottom,
    required this.ambientShadow,
    required this.accentPrimary,
    required this.accentAqua,
    required this.accentGlow,
    required this.vfdBg,
    required this.vfdBorder,
    required this.vfdCyan,
    required this.vfdAmber,
    required this.vfdEmerald,
    required this.vfdCrimson,
    required this.textPrimary,
    required this.textSecondary,
    required this.textMuted,
    required this.inputFill,
    required this.inputBorder,
    required this.dividerColor,
  });

  final AeroThemeMode mode;
  final AeroGlassQuality quality;
  final bool isDark;
  final Color canvasTop;
  final Color canvasMid;
  final Color canvasBottom;
  final Color glassFill;
  final Color glassFillElevated;
  final Color glassHeaderFill;
  final Color innerSpecularRim;
  final Color outerBorder;
  final Color sheenTop;
  final Color sheenBottom;
  final Color ambientShadow;
  final Color accentPrimary;
  final Color accentAqua;
  final Color accentGlow;
  final Color vfdBg;
  final Color vfdBorder;
  final Color vfdCyan;
  final Color vfdAmber;
  final Color vfdEmerald;
  final Color vfdCrimson;
  final Color textPrimary;
  final Color textSecondary;
  final Color textMuted;
  final Color inputFill;
  final Color inputBorder;
  final Color dividerColor;

  double get blurSigma => quality.blurSigma;

  static AeroThemeData obsidian(AeroGlassQuality quality) {
    final fillAlpha = switch (quality) {
      AeroGlassQuality.full => 0.72,
      AeroGlassQuality.balanced => 0.84,
      AeroGlassQuality.lowGpu => 0.96,
    };
    final elevatedAlpha = switch (quality) {
      AeroGlassQuality.full => 0.80,
      AeroGlassQuality.balanced => 0.90,
      AeroGlassQuality.lowGpu => 0.98,
    };
    return AeroThemeData(
      mode: AeroThemeMode.obsidian,
      quality: quality,
      isDark: true,
      canvasTop: const Color(0xFF080F1A),
      canvasMid: const Color(0xFF101E30),
      canvasBottom: const Color(0xFF070C14),
      glassFill: const Color(0xFF152436).withValues(alpha: fillAlpha),
      glassFillElevated: const Color(0xFF1B2E46).withValues(alpha: elevatedAlpha),
      glassHeaderFill: const Color(0xFF0E1B2B).withValues(alpha: 0.78),
      innerSpecularRim: const Color(0x33FFFFFF),
      outerBorder: const Color(0xCC04080F),
      sheenTop: const Color(0x22FFFFFF),
      sheenBottom: const Color(0x00FFFFFF),
      ambientShadow: const Color(0x7802060D),
      accentPrimary: const Color(0xFF38BDF8),
      accentAqua: const Color(0xFF5EEAD4),
      accentGlow: const Color(0x5538BDF8),
      vfdBg: const Color(0xFF050A11),
      vfdBorder: const Color(0x4438BDF8),
      vfdCyan: const Color(0xFF4AF2FF),
      vfdAmber: const Color(0xFFF59E0B),
      vfdEmerald: const Color(0xFF34D399),
      vfdCrimson: const Color(0xFFF43F5E),
      textPrimary: const Color(0xFFF1F7FF),
      textSecondary: const Color(0xFFB0C8E0),
      textMuted: const Color(0xFF7693B2),
      inputFill: const Color(0xCC09121E),
      inputBorder: const Color(0x4485B8E6),
      dividerColor: const Color(0x26A8D5FF),
    );
  }

  static AeroThemeData crystal(AeroGlassQuality quality) {
    final fillAlpha = switch (quality) {
      AeroGlassQuality.full => 0.68,
      AeroGlassQuality.balanced => 0.80,
      AeroGlassQuality.lowGpu => 0.94,
    };
    final elevatedAlpha = switch (quality) {
      AeroGlassQuality.full => 0.78,
      AeroGlassQuality.balanced => 0.88,
      AeroGlassQuality.lowGpu => 0.97,
    };
    return AeroThemeData(
      mode: AeroThemeMode.crystal,
      quality: quality,
      isDark: false,
      canvasTop: const Color(0xFFC7E1F8),
      canvasMid: const Color(0xFFE7F3FD),
      canvasBottom: const Color(0xFFD2E6F7),
      glassFill: const Color(0xFFFFFFFF).withValues(alpha: fillAlpha),
      glassFillElevated: const Color(0xFFF5FAFF).withValues(alpha: elevatedAlpha),
      glassHeaderFill: const Color(0xD8E8F4FF),
      innerSpecularRim: const Color(0xE8FFFFFF),
      outerBorder: const Color(0x5523527C),
      sheenTop: const Color(0x70FFFFFF),
      sheenBottom: const Color(0x05FFFFFF),
      ambientShadow: const Color(0x2A0B2B4B),
      accentPrimary: const Color(0xFF0284C7),
      accentAqua: const Color(0xFF06B6D4),
      accentGlow: const Color(0x440EA5E9),
      // Recessed VFD wells stay dark smoked glass even in Crystal mode for crisp telemetry contrast
      vfdBg: const Color(0xFF07101A),
      vfdBorder: const Color(0x880284C7),
      vfdCyan: const Color(0xFF4AF2FF),
      vfdAmber: const Color(0xFFF59E0B),
      vfdEmerald: const Color(0xFF34D399),
      vfdCrimson: const Color(0xFFF43F5E),
      textPrimary: const Color(0xFF0C2238),
      textSecondary: const Color(0xFF284A6A),
      textMuted: const Color(0xFF547493),
      inputFill: const Color(0xEBFFFFFF),
      inputBorder: const Color(0x70266092),
      dividerColor: const Color(0x381D5280),
    );
  }

  static AeroThemeData of(BuildContext context) {
    return Theme.of(context).extension<AeroThemeData>() ??
        AeroThemeData.obsidian(AeroGlassQuality.full);
  }

  @override
  AeroThemeData copyWith({
    AeroThemeMode? mode,
    AeroGlassQuality? quality,
  }) {
    final m = mode ?? this.mode;
    final q = quality ?? this.quality;
    return m == AeroThemeMode.obsidian
        ? AeroThemeData.obsidian(q)
        : AeroThemeData.crystal(q);
  }

  @override
  AeroThemeData lerp(ThemeExtension<AeroThemeData>? other, double t) {
    if (other is! AeroThemeData) return this;
    return AeroThemeData(
      mode: t < 0.5 ? mode : other.mode,
      quality: t < 0.5 ? quality : other.quality,
      isDark: t < 0.5 ? isDark : other.isDark,
      canvasTop: Color.lerp(canvasTop, other.canvasTop, t)!,
      canvasMid: Color.lerp(canvasMid, other.canvasMid, t)!,
      canvasBottom: Color.lerp(canvasBottom, other.canvasBottom, t)!,
      glassFill: Color.lerp(glassFill, other.glassFill, t)!,
      glassFillElevated:
          Color.lerp(glassFillElevated, other.glassFillElevated, t)!,
      glassHeaderFill: Color.lerp(glassHeaderFill, other.glassHeaderFill, t)!,
      innerSpecularRim:
          Color.lerp(innerSpecularRim, other.innerSpecularRim, t)!,
      outerBorder: Color.lerp(outerBorder, other.outerBorder, t)!,
      sheenTop: Color.lerp(sheenTop, other.sheenTop, t)!,
      sheenBottom: Color.lerp(sheenBottom, other.sheenBottom, t)!,
      ambientShadow: Color.lerp(ambientShadow, other.ambientShadow, t)!,
      accentPrimary: Color.lerp(accentPrimary, other.accentPrimary, t)!,
      accentAqua: Color.lerp(accentAqua, other.accentAqua, t)!,
      accentGlow: Color.lerp(accentGlow, other.accentGlow, t)!,
      vfdBg: Color.lerp(vfdBg, other.vfdBg, t)!,
      vfdBorder: Color.lerp(vfdBorder, other.vfdBorder, t)!,
      vfdCyan: Color.lerp(vfdCyan, other.vfdCyan, t)!,
      vfdAmber: Color.lerp(vfdAmber, other.vfdAmber, t)!,
      vfdEmerald: Color.lerp(vfdEmerald, other.vfdEmerald, t)!,
      vfdCrimson: Color.lerp(vfdCrimson, other.vfdCrimson, t)!,
      textPrimary: Color.lerp(textPrimary, other.textPrimary, t)!,
      textSecondary: Color.lerp(textSecondary, other.textSecondary, t)!,
      textMuted: Color.lerp(textMuted, other.textMuted, t)!,
      inputFill: Color.lerp(inputFill, other.inputFill, t)!,
      inputBorder: Color.lerp(inputBorder, other.inputBorder, t)!,
      dividerColor: Color.lerp(dividerColor, other.dividerColor, t)!,
    );
  }
}

/// Build the root Flutter [ThemeData] with `useMaterial3: false` strictly enforced.
ThemeData buildAeroTheme(AeroThemeMode mode, AeroGlassQuality quality) {
  final aero = mode == AeroThemeMode.obsidian
      ? AeroThemeData.obsidian(quality)
      : AeroThemeData.crystal(quality);
  final brightness = aero.isDark ? Brightness.dark : Brightness.light;

  return ThemeData(
    useMaterial3: false, // NON-NEGOTIABLE: zero Material 3 visual language
    brightness: brightness,
    fontFamily: 'Inter',
    scaffoldBackgroundColor: aero.canvasTop,
    canvasColor: aero.glassFillElevated,
    primaryColor: aero.accentPrimary,
    splashFactory: NoSplash.splashFactory,
    highlightColor: Colors.transparent,
    hoverColor: aero.accentGlow.withValues(alpha: 0.12),
    dividerColor: aero.dividerColor,
    textSelectionTheme: TextSelectionThemeData(
      cursorColor: aero.accentPrimary,
      selectionColor: aero.accentPrimary.withValues(alpha: 0.30),
      selectionHandleColor: aero.accentPrimary,
    ),
    scrollbarTheme: ScrollbarThemeData(
      thickness: WidgetStateProperty.all(6),
      radius: const Radius.circular(6),
      thumbColor: WidgetStateProperty.all(
        aero.accentPrimary.withValues(alpha: 0.38),
      ),
    ),
    textTheme: TextTheme(
      headlineSmall: TextStyle(
        fontFamily: 'Inter',
        fontSize: 18,
        fontWeight: FontWeight.w700,
        letterSpacing: -0.2,
        color: aero.textPrimary,
      ),
      titleMedium: TextStyle(
        fontFamily: 'Inter',
        fontSize: 14.5,
        fontWeight: FontWeight.w600,
        color: aero.textPrimary,
      ),
      bodyMedium: TextStyle(
        fontFamily: 'Inter',
        fontSize: 13,
        fontWeight: FontWeight.w400,
        color: aero.textPrimary,
      ),
      bodySmall: TextStyle(
        fontFamily: 'Inter',
        fontSize: 11.5,
        fontWeight: FontWeight.w400,
        color: aero.textSecondary,
      ),
      labelSmall: TextStyle(
        fontFamily: 'Inter',
        fontSize: 10.5,
        fontWeight: FontWeight.w600,
        letterSpacing: 0.6,
        color: aero.textMuted,
      ),
    ),
    extensions: <ThemeExtension<dynamic>>[aero],
  );
}
