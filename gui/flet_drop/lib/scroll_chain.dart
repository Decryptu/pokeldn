import 'package:flutter/widgets.dart';
import 'package:material_ui/material_ui.dart';

/// A box inside another scrollable stops at its ends instead of bouncing, which reports the rest of
/// the gesture as an [OverscrollNotification] for [ScrollChain].
class ChainedScrollBehavior extends MaterialScrollBehavior {
  const ChainedScrollBehavior();

  @override
  ScrollPhysics getScrollPhysics(BuildContext context) {
    final physics = super.getScrollPhysics(context);
    final widget = context.widget;
    if (widget is! Scrollable || Scrollable.maybeOf(context, axis: widget.axis) == null) return physics;
    return _NestedScrollPhysics(parent: physics);
  }
}

class _NestedScrollPhysics extends ScrollPhysics {
  const _NestedScrollPhysics({super.parent});

  @override
  _NestedScrollPhysics applyTo(ScrollPhysics? ancestor) => _NestedScrollPhysics(parent: buildParent(ancestor));

  @override
  double applyBoundaryConditions(ScrollMetrics position, double value) =>
      const ClampingScrollPhysics().applyBoundaryConditions(position, value);

  @override
  Simulation? createBallisticSimulation(ScrollMetrics position, double velocity) {
    if (position.outOfRange) return super.createBallisticSimulation(position, velocity);
    // Without ends a fling reaches the box's end at full speed, neither stopped nor sprung back.
    final endless = position.copyWith(minScrollExtent: double.negativeInfinity, maxScrollExtent: double.infinity);
    return super.createBallisticSimulation(endless, velocity);
  }
}

/// Hands what an inner box cannot scroll to the nearest scrollable around it that still can.
class ScrollChain extends StatelessWidget {
  final Widget child;

  const ScrollChain({super.key, required this.child});

  bool _onOverscroll(OverscrollNotification notification) {
    final delta = notification.overscroll;
    final direction = notification.metrics.axisDirection;
    final inner = Scrollable.maybeOf(notification.context!, axis: notification.metrics.axis);
    for (var outer = inner; outer != null;) {
      outer = Scrollable.maybeOf(outer.context, axis: notification.metrics.axis);
      final position = outer?.position;
      if (position is! ScrollPositionWithSingleContext || position.axisDirection != direction) continue;
      if ((delta > 0 ? position.extentAfter : position.extentBefore) == 0) continue;
      if (notification.velocity != 0) {
        position.goBallistic(notification.velocity);
      } else {
        position.pointerScroll(delta);
      }
      break;
    }
    return false;
  }

  @override
  Widget build(BuildContext context) =>
      NotificationListener<OverscrollNotification>(onNotification: _onOverscroll, child: child);
}
