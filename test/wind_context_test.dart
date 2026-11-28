import 'package:flutter_test/flutter_test.dart';
import 'package:odds_edge/domain/wind_context.dart';

void main() {
  test('an outdoor forecast names wind, temperature and rain', () {
    final text = forecastContext(wind: 18, temp: 48, rain: 1.2, roof: 'outdoors');
    expect(text, contains('18 mph wind'));
    expect(text, contains('48 F'));
    expect(text, contains('1.2 mm rain'));
    expect(text, contains('The chance is not changed'));
    expect(text, contains('game total'));
    expect(forecastContext(wind: 12, temp: 70, rain: 0), contains('0 mm rain'));
    expect(forecastContext(wind: 22, temp: 30, rain: 4, roof: 'dome'), isNull);
    expect(windContext('18 mph', roof: 'closed'), isNull);
    expect(forecastNote([
      {'kind': 'weather', 'eventId': 'g', 'value': {'context': text}},
    ], 'passing yards', eventId: 'g'), contains('18 mph'));
    expect(forecastNote([
      {'kind': 'weather', 'eventId': 'g', 'value': {'context': text}},
    ], 'Who covers the spread?', eventId: 'g'), isNull);
  });
}
