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
    expect(forecastNote([
      {'kind': 'weather', 'eventId': 'g', 'value': {'context': text}},
    ], 'What is the wind?', eventId: 'g'), contains('18 mph'));
    expect(asksForecastContext('What is the temperature?'), isTrue);
    expect(asksForecastContext('Will it rain?'), isTrue);
    expect(asksForecastContext('What is the weather?'), isTrue);
    final events = [
      {'id': 'nflverse:2026_13_TEN_JAX', 'away': 'Tennessee Titans', 'home': 'Jacksonville Jaguars'},
      {'id': 'nflverse:2026_13_NO_CIN', 'away': 'New Orleans Saints', 'home': 'Cincinnati Bengals'},
    ];
    final stored = forecastNote([
      {'kind': 'weather', 'eventId': 'nflverse:2026_13_TEN_JAX', 'value': {'windSpeed': '9 mph', 'temperature': 65}},
      {'kind': 'weather', 'eventId': 'nflverse:2026_13_NO_CIN', 'value': {'windSpeed': '20 mph', 'temperature': 40}},
    ], 'Titans at Jaguars passing yards', events: events);
    expect(stored, contains('9 mph wind'));
    expect(stored, contains('65 F'));
    expect(stored, isNot(contains('20 mph')));
    final wind = forecastNote([
      {'kind': 'weather', 'eventId': 'nflverse:2026_13_TEN_JAX', 'value': {'windSpeed': '9 mph', 'temperature': 65}},
    ], 'What is the wind for the Titans at Jaguars?', events: events);
    expect(wind, contains('9 mph wind'));
    expect(wind, contains('65 F'));
    expect(forecastNote([
      {'kind': 'weather', 'eventId': 'nflverse:2026_13_TEN_JAX', 'value': {'notice': 'none'}},
    ], 'Titans at Jaguars game total', events: events), isNull);
  });
}
