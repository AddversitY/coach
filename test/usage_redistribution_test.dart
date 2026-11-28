import 'package:odds_edge/domain/usage_redistribution.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('an injury gets context and a prop question does not', () {
    final report = {
      'affectsServedNumber': false,
      'context': 'Context from past games. This does not change the chance. A comparison, not a pick.',
    };
    expect(usageContextText(report, 'Is the receiver out?'), contains('does not change the chance'));
    expect(usageContextText(report, 'Receiving yards over 60.5'), isNull);
    expect(usageContextText({...report, 'affectsServedNumber': true}, 'injury'), isNull);
  });
}
