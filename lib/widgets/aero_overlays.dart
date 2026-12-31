import 'package:flutter/widgets.dart';

/// 100% Pure-Widgets Aero Modal Window, Slide-Over Glass Drawer, and Frosted Sheet.
/// Replaces Material `showDialog`, `Drawer`, and `showModalBottomSheet` completely!

Future<T?> showAeroDialog<T>(
  BuildContext context, {
  required WidgetBuilder builder,
  bool barrierDismissible = true,
}) {
  return Navigator.of(context).push<T>(
    PageRouteBuilder<T>(
      opaque: false,
      barrierDismissible: barrierDismissible,
      barrierColor: const Color(0x66041428),
      transitionDuration: const Duration(milliseconds: 180),
      reverseTransitionDuration: const Duration(milliseconds: 140),
      pageBuilder: (ctx, _, __) => Center(
        child: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: builder(ctx),
          ),
        ),
      ),
      transitionsBuilder: (_, anim, __, child) {
        final curved = CurvedAnimation(parent: anim, curve: Curves.easeOutCubic);
        return FadeTransition(
          opacity: curved,
          child: ScaleTransition(
            scale: Tween<double>(begin: 0.94, end: 1.0).animate(curved),
            child: child,
          ),
        );
      },
    ),
  );
}

Future<T?> showAeroBottomSheet<T>(
  BuildContext context, {
  required WidgetBuilder builder,
}) {
  return Navigator.of(context).push<T>(
    PageRouteBuilder<T>(
      opaque: false,
      barrierDismissible: true,
      barrierColor: const Color(0x5E041428),
      transitionDuration: const Duration(milliseconds: 200),
      reverseTransitionDuration: const Duration(milliseconds: 160),
      pageBuilder: (ctx, _, __) => Align(
        alignment: Alignment.bottomCenter,
        child: SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(8, 28, 8, 8),
            child: builder(ctx),
          ),
        ),
      ),
      transitionsBuilder: (_, anim, __, child) {
        final curved = CurvedAnimation(parent: anim, curve: Curves.easeOutCubic);
        return SlideTransition(
          position: Tween<Offset>(
            begin: const Offset(0, 0.28),
            end: Offset.zero,
          ).animate(curved),
          child: FadeTransition(opacity: curved, child: child),
        );
      },
    ),
  );
}

Future<T?> showAeroSideDrawer<T>(
  BuildContext context, {
  required WidgetBuilder builder,
  bool fromRight = false,
  double width = 320,
}) {
  return Navigator.of(context).push<T>(
    PageRouteBuilder<T>(
      opaque: false,
      barrierDismissible: true,
      barrierColor: const Color(0x55041428),
      transitionDuration: const Duration(milliseconds: 200),
      reverseTransitionDuration: const Duration(milliseconds: 160),
      pageBuilder: (ctx, _, __) => Align(
        alignment: fromRight ? Alignment.centerRight : Alignment.centerLeft,
        child: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(8),
            child: SizedBox(width: width, child: builder(ctx)),
          ),
        ),
      ),
      transitionsBuilder: (_, anim, __, child) {
        final curved = CurvedAnimation(parent: anim, curve: Curves.easeOutCubic);
        return SlideTransition(
          position: Tween<Offset>(
            begin: Offset(fromRight ? 0.35 : -0.35, 0),
            end: Offset.zero,
          ).animate(curved),
          child: FadeTransition(opacity: curved, child: child),
        );
      },
    ),
  );
}
