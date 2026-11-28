import 'package:odds_edge/domain/wind_context.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('15 mph outdoors is context and a dome is not', () {
    final text = windContext(18, roof: 'outdoors');
    expect(text, contains('18 mph'));
    expect(text, contains('not changed for the wind'));
    expect(windContext(14), isNull);
    expect(windContext(22, roof: 'dome'), isNull);
    expect(windContext('18 mph'), contains('18 mph'));
  });
}
