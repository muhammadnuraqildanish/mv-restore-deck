import 'package:flutter/widgets.dart';

/// Switchable authentic 2000s Windows Aero Glass themes — ZERO Material Design.
enum AeroThemeMode {
  /// Default: Classic Windows 7 Harmony / Frutiger Aero Sky Crystal Glass.
  crystal('Win7 Aero Glass'),

  /// Windows Vista Ultimate / Win7 Dark Smoked Aurora Glass.
  obsidian('Vista Smoked Aero');

  const AeroThemeMode(this.label);
  final String label;
}

/// User-selectable Glass Optics / GPU budget toggle.
enum AeroGlassQuality {
  full('Full Aero Glass', 22.0, true),
  balanced('Balanced Glass', 12.0, true),
  lowGpu('Low-GPU Solid', 0.0, false);

  const AeroGlassQuality(this.label, this.blurSigma, this.enableShader);
  final String label;
  final double blurSigma;
  final bool enableShader;
}

/// Manual override or Auto breakpoint detection across 4 responsive device tiers.
enum DeckLayoutMode {
  auto('Auto (Device Aware)'),
  ultrawide('Ultrawide Studio'),
  desktop('Desktop Workbench'),
  tablet('Tablet Deck'),
  phone('Handheld Phone');

  const DeckLayoutMode(this.label);
  final String label;
}

enum DeckDeviceClass { phone, tablet, desktop, ultrawide }

DeckDeviceClass resolveDeviceClass(double width, DeckLayoutMode mode) {
  switch (mode) {
    case DeckLayoutMode.ultrawide:
      return DeckDeviceClass.ultrawide;
    case DeckLayoutMode.desktop:
      return DeckDeviceClass.desktop;
    case DeckLayoutMode.tablet:
      return DeckDeviceClass.tablet;
    case DeckLayoutMode.phone:
      return DeckDeviceClass.phone;
    case DeckLayoutMode.auto:
      if (width >= 1680) return DeckDeviceClass.ultrawide;
      if (width >= 1101) return DeckDeviceClass.desktop;
      if (width >= 680) return DeckDeviceClass.tablet;
      return DeckDeviceClass.phone;
  }
}

/// Complete optical token system for authentic Windows 7 DWM Aero Glass &
/// Windows Vista Smoked Aurora — pure `package:flutter/widgets.dart`.
class AeroThemeData {
  const AeroThemeData({
    required this.mode,
    required this.quality,
    required this.isDark,
    required this.canvasBase,
    // DWM Outer Translucent Aero Glass Frame tokens
    required this.glassTintTop,
    required this.glassTintBottom,
    required this.glassOuterBorder,
    required this.glassInnerRim,
    required this.glassGlareAlpha,
    required this.glassShadow,
    required this.captionText,
    required this.captionGlow,
    // Recessed Inner Client Area tokens
    required this.clientTop,
    required this.clientBottom,
    required this.clientBorder,
    required this.clientOuterHighlight,
    // Explorer Command / Toolbar strip tokens
    required this.toolbarTopA,
    required this.toolbarTopB,
    required this.toolbarBotA,
    required this.toolbarBotB,
    required this.toolbarBorder,
    // Windows 7 Taskbar / Superbar glass tokens
    required this.taskbarTop,
    required this.taskbarBottom,
    required this.taskbarRim,
    // Typography & section headers
    required this.textPrimary,
    required this.textSecondary,
    required this.textMuted,
    required this.sectionTitle,
    required this.dividerColor,
    // Accent & hardware telemetry
    required this.accentAzure,
    required this.accentAqua,
    required this.accentEmerald,
    required this.accentGlow,
    required this.vfdBgTop,
    required this.vfdBgBottom,
    required this.vfdBevelOuter,
    required this.vfdBevelInner,
    required this.vfdCyan,
    required this.vfdAmber,
    required this.vfdEmerald,
    required this.vfdCrimson,
    // Inputs
    required this.inputFill,
    required this.inputBorder,
    required this.inputFocusBorder,
    required this.inputFocusHalo,
    required this.selectionFill,
    required this.selectionBorder,
  });

  final AeroThemeMode mode;
  final AeroGlassQuality quality;
  final bool isDark;
  final Color canvasBase;

  final Color glassTintTop;
  final Color glassTintBottom;
  final Color glassOuterBorder;
  final Color glassInnerRim;
  final double glassGlareAlpha;
  final Color glassShadow;
  final Color captionText;
  final Color captionGlow;

  final Color clientTop;
  final Color clientBottom;
  final Color clientBorder;
  final Color clientOuterHighlight;

  final Color toolbarTopA;
  final Color toolbarTopB;
  final Color toolbarBotA;
  final Color toolbarBotB;
  final Color toolbarBorder;

  final Color taskbarTop;
  final Color taskbarBottom;
  final Color taskbarRim;

  final Color textPrimary;
  final Color textSecondary;
  final Color textMuted;
  final Color sectionTitle;
  final Color dividerColor;

  final Color accentAzure;
  final Color accentAqua;
  final Color accentEmerald;
  final Color accentGlow;

  final Color vfdBgTop;
  final Color vfdBgBottom;
  final Color vfdBevelOuter;
  final Color vfdBevelInner;
  final Color vfdCyan;
  final Color vfdAmber;
  final Color vfdEmerald;
  final Color vfdCrimson;

  final Color inputFill;
  final Color inputBorder;
  final Color inputFocusBorder;
  final Color inputFocusHalo;
  final Color selectionFill;
  final Color selectionBorder;

  double get blurSigma => quality.blurSigma;

  /// Authentic Windows 7 Harmony / Frutiger Aero Sky Crystal Glass (Default).
  factory AeroThemeData.crystal(AeroGlassQuality quality) {
    final solid = quality == AeroGlassQuality.lowGpu;
    return AeroThemeData(
      mode: AeroThemeMode.crystal,
      quality: quality,
      isDark: false,
      canvasBase: const Color(0xFF158AE3),
      // Genuinely translucent crystal sky glass (0.36 -> 0.24) so wallpaper refracts!
      glassTintTop: Color.fromRGBO(186, 229, 255, solid ? 0.88 : 0.42),
      glassTintBottom: Color.fromRGBO(116, 192, 245, solid ? 0.82 : 0.26),
      glassOuterBorder: const Color(0xA60E355E),
      glassInnerRim: const Color(0xD9FFFFFF),
      glassGlareAlpha: 0.34,
      glassShadow: const Color(0x52051D38),
      captionText: const Color(0xFF071A30),
      captionGlow: const Color(0xF0FFFFFF),
      // Crisp frosted pearl-white Windows 7 client interior (lightly translucent so sky glows softly through)
      clientTop: Color.fromRGBO(248, 253, 255, solid ? 0.98 : 0.85),
      clientBottom: Color.fromRGBO(235, 246, 254, solid ? 0.96 : 0.80),
      clientBorder: const Color(0x8A2A5F8F),
      clientOuterHighlight: const Color(0x99FFFFFF),
      // Classic Windows 7 Explorer glossy command bar
      toolbarTopA: const Color(0xF2F7FBFF),
      toolbarTopB: const Color(0xE8DFEEF9),
      toolbarBotA: const Color(0xE8CBE2F5),
      toolbarBotB: const Color(0xE8E2F0FB),
      toolbarBorder: const Color(0xFF9BBAD6),
      // Iconic Windows 7 dark-tinted translucent glass Superbar
      taskbarTop: Color.fromRGBO(28, 72, 118, solid ? 0.94 : 0.56),
      taskbarBottom: Color.fromRGBO(11, 36, 66, solid ? 0.96 : 0.68),
      taskbarRim: const Color(0xB8FFFFFF),
      textPrimary: const Color(0xFF0B1F35),
      textSecondary: const Color(0xFF284664),
      textMuted: const Color(0xFF4F6F8F),
      sectionTitle: const Color(0xFF003399), // Authentic Win7 Explorer Blue header
      dividerColor: const Color(0xFFC2D7EA),
      accentAzure: const Color(0xFF0B74D4),
      accentAqua: const Color(0xFF0AA8C7),
      accentEmerald: const Color(0xFF0FA968),
      accentGlow: const Color(0x6640BEFF),
      vfdBgTop: const Color(0xFF07111C),
      vfdBgBottom: const Color(0xFF0D1D2E),
      vfdBevelOuter: const Color(0xFF8AA8C4),
      vfdBevelInner: const Color(0xFF1D4468),
      vfdCyan: const Color(0xFF48DAFF),
      vfdAmber: const Color(0xFFFFBC3B),
      vfdEmerald: const Color(0xFF3CE89E),
      vfdCrimson: const Color(0xFFFF5C6C),
      inputFill: const Color(0xFAFFFFFF),
      inputBorder: const Color(0xFF99AFC4),
      inputFocusBorder: const Color(0xFF2C89E0),
      inputFocusHalo: const Color(0x4D47AEFF),
      selectionFill: const Color(0xCCBEE4FC),
      selectionBorder: const Color(0xFF5FA5DC),
    );
  }

  /// Authentic Windows Vista Ultimate / Win7 Smoked Aurora Glass (Dark).
  factory AeroThemeData.obsidian(AeroGlassQuality quality) {
    final solid = quality == AeroGlassQuality.lowGpu;
    return AeroThemeData(
      mode: AeroThemeMode.obsidian,
      quality: quality,
      isDark: true,
      canvasBase: const Color(0xFF051429),
      // Genuinely translucent smoked sapphire glass so bright Vista emerald/blue aurora glows through!
      glassTintTop: Color.fromRGBO(38, 92, 146, solid ? 0.90 : 0.44),
      glassTintBottom: Color.fromRGBO(12, 34, 62, solid ? 0.90 : 0.34),
      glassOuterBorder: const Color(0xCC020A14),
      glassInnerRim: const Color(0x88BCE4FF),
      glassGlareAlpha: 0.24,
      glassShadow: const Color(0x8C000712),
      captionText: const Color(0xFFF3FAFF),
      captionGlow: const Color(0x99021020),
      // Recessed smoked-glass interior with high-contrast legibility
      clientTop: Color.fromRGBO(13, 27, 44, solid ? 0.96 : 0.80),
      clientBottom: Color.fromRGBO(9, 20, 34, solid ? 0.96 : 0.76),
      clientBorder: const Color(0x88427EB0),
      clientOuterHighlight: const Color(0x44BCE4FF),
      // Smoked WMP11 / Vista glass toolbar
      toolbarTopA: const Color(0xCC234263),
      toolbarTopB: const Color(0xCC18324F),
      toolbarBotA: const Color(0xCC10243B),
      toolbarBotB: const Color(0xCC17314D),
      toolbarBorder: const Color(0xFF335C82),
      taskbarTop: Color.fromRGBO(22, 54, 88, solid ? 0.95 : 0.56),
      taskbarBottom: Color.fromRGBO(7, 20, 38, solid ? 0.96 : 0.72),
      taskbarRim: const Color(0x88A9DDFF),
      textPrimary: const Color(0xFFECF6FF),
      textSecondary: const Color(0xFFB4D2EC),
      textMuted: const Color(0xFF7FA2C4),
      sectionTitle: const Color(0xFF6DD5FF),
      dividerColor: const Color(0x554275A2),
      accentAzure: const Color(0xFF33B1FF),
      accentAqua: const Color(0xFF3CE8D0),
      accentEmerald: const Color(0xFF2EE095),
      accentGlow: const Color(0x6627B5FF),
      vfdBgTop: const Color(0xFF040B14),
      vfdBgBottom: const Color(0xFF091726),
      vfdBevelOuter: const Color(0xFF3D6B94),
      vfdBevelInner: const Color(0xFF193C5C),
      vfdCyan: const Color(0xFF4BE0FF),
      vfdAmber: const Color(0xFFFFC145),
      vfdEmerald: const Color(0xFF3AF0A4),
      vfdCrimson: const Color(0xFFFF6677),
      inputFill: const Color(0xD9081524),
      inputBorder: const Color(0xFF386085),
      inputFocusBorder: const Color(0xFF56C3FF),
      inputFocusHalo: const Color(0x4D3AB6FF),
      selectionFill: const Color(0x662898E8),
      selectionBorder: const Color(0xFF58C7FF),
    );
  }

  static AeroThemeData forSettings(AeroThemeMode mode, AeroGlassQuality quality) {
    return mode == AeroThemeMode.crystal
        ? AeroThemeData.crystal(quality)
        : AeroThemeData.obsidian(quality);
  }

  static AeroThemeData of(BuildContext context) {
    final scope = context.dependOnInheritedWidgetOfExactType<AeroThemeScope>();
    return scope?.data ?? AeroThemeData.crystal(AeroGlassQuality.full);
  }
}

/// Pure `InheritedWidget` carrying [AeroThemeData] down the widget tree —
/// zero dependency on Material `Theme` or `ThemeExtension`.
class AeroThemeScope extends InheritedWidget {
  const AeroThemeScope({
    super.key,
    required this.data,
    required super.child,
  });

  final AeroThemeData data;

  @override
  bool updateShouldNotify(AeroThemeScope oldWidget) =>
      oldWidget.data.mode != data.mode || oldWidget.data.quality != data.quality;
}

TextStyle aeroUiStyle({
  double fontSize = 13,
  FontWeight fontWeight = FontWeight.w500,
  Color? color,
  double? height,
  double? letterSpacing,
  List<Shadow>? shadows,
}) {
  return TextStyle(
    fontFamily: 'Inter',
    fontSize: fontSize,
    fontWeight: fontWeight,
    color: color,
    height: height,
    letterSpacing: letterSpacing,
    shadows: shadows,
    decoration: TextDecoration.none,
  );
}

TextStyle aeroMonoStyle({
  double fontSize = 12,
  FontWeight fontWeight = FontWeight.w500,
  Color? color,
  double? height,
}) {
  return TextStyle(
    fontFamily: 'JetBrainsMono',
    fontSize: fontSize,
    fontWeight: fontWeight,
    color: color,
    height: height,
    decoration: TextDecoration.none,
    fontFeatures: const <FontFeature>[FontFeature.tabularFigures()],
  );
}
