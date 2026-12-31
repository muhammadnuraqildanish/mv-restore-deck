import 'package:material_ui/material_ui.dart';

import '../theme/aero_theme.dart';
import 'aero_controls.dart';
import 'aero_glass_panel.dart';

enum AeroToastLevel { info, ok, warn, err }

class AeroToastMessage {
  const AeroToastMessage({
    required this.id,
    required this.text,
    required this.level,
  });

  final int id;
  final String text;
  final AeroToastLevel level;
}

/// Floating frosted-glass Aero toast stack (replaces stock Material SnackBars).
class AeroToastOverlay extends StatelessWidget {
  const AeroToastOverlay({
    super.key,
    required this.toasts,
    required this.onDismiss,
  });

  final List<AeroToastMessage> toasts;
  final ValueChanged<int> onDismiss;

  @override
  Widget build(BuildContext context) {
    if (toasts.isEmpty) return const SizedBox.shrink();
    final aero = AeroThemeData.of(context);

    return Positioned(
      right: 16,
      bottom: 18,
      left: 16,
      child: Align(
        alignment: Alignment.bottomRight,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.end,
            children: toasts.map((t) {
              final (AeroLedColor led, Color border) = switch (t.level) {
                AeroToastLevel.ok => (AeroLedColor.green, aero.vfdEmerald),
                AeroToastLevel.warn => (AeroLedColor.amber, aero.vfdAmber),
                AeroToastLevel.err => (AeroLedColor.red, aero.vfdCrimson),
                AeroToastLevel.info => (AeroLedColor.cyan, aero.accentPrimary),
              };
              return Padding(
                padding: const EdgeInsets.only(top: 8),
                child: AeroGlassPanel(
                  elevated: true,
                  borderRadius: 11,
                  accentBorderColor: border.withValues(alpha: 0.65),
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 10,
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      AeroStatusLed(color: led, size: 10),
                      const SizedBox(width: 10),
                      Flexible(
                        child: Text(
                          t.text,
                          style: TextStyle(
                            fontFamily: 'Inter',
                            fontSize: 12.5,
                            fontWeight: FontWeight.w500,
                            color: aero.textPrimary,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      GestureDetector(
                        onTap: () => onDismiss(t.id),
                        child: Icon(
                          Icons.close_rounded,
                          size: 16,
                          color: aero.textMuted,
                        ),
                      ),
                    ],
                  ),
                ),
              );
            }).toList(),
          ),
        ),
      ),
    );
  }
}
