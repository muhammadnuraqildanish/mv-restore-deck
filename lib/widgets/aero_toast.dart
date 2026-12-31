import 'package:flutter/widgets.dart';

import '../theme/aero_theme.dart';
import 'aero_controls.dart';
import 'aero_glass_panel.dart';
import 'aero_icons.dart';

enum AeroToastLevel { info, ok, warn, err }

class AeroToastMessage {
  const AeroToastMessage({
    required this.id,
    required this.text,
    this.level = AeroToastLevel.info,
  });

  final int id;
  final String text;
  final AeroToastLevel level;
}

/// Floating Windows 7 Aero Glass notification balloons — pure `widgets.dart`.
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
      right: 12,
      bottom: 68,
      left: MediaQuery.sizeOf(context).width < 600 ? 12 : null,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 400),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: toasts.map((t) {
            final (AeroLedColor led, Color border) = switch (t.level) {
              AeroToastLevel.ok => (AeroLedColor.green, aero.vfdEmerald),
              AeroToastLevel.warn => (AeroLedColor.amber, aero.vfdAmber),
              AeroToastLevel.err => (AeroLedColor.red, aero.vfdCrimson),
              AeroToastLevel.info => (AeroLedColor.cyan, aero.accentAzure),
            };
            return Padding(
              padding: const EdgeInsets.only(top: 6),
              child: GestureDetector(
                onTap: () => onDismiss(t.id),
                child: AeroGlassPanel(
                  elevated: true,
                  borderRadius: 7,
                  accentBorderColor: border.withValues(alpha: 0.85),
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 8,
                  ),
                  child: Row(
                    children: <Widget>[
                      AeroStatusLed(color: led, size: 9),
                      const SizedBox(width: 9),
                      Expanded(
                        child: Text(
                          t.text,
                          style: aeroUiStyle(
                            fontSize: 12.2,
                            fontWeight: FontWeight.w500,
                            color: aero.textPrimary,
                          ),
                        ),
                      ),
                      const SizedBox(width: 6),
                      AeroIcon(
                        AeroGlyph.close,
                        size: 13,
                        color: aero.textMuted,
                        glossy: false,
                      ),
                    ],
                  ),
                ),
              ),
            );
          }).toList(),
        ),
      ),
    );
  }
}
