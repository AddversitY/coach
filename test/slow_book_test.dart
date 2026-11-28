import 'package:flutter_test/flutter_test.dart';
import 'package:odds_edge/domain/slow_book.dart';

void main() {
  const flag = SlowFlag(
    book: 'fanduel',
    market: 'totals',
    reference: 'pinnacle',
    away: 'ARI',
    home: 'KC',
    oldNumber: 47.5,
    newNumber: 45.5,
    movedAt: '2026-11-28T16:00:00Z',
  );
  final now = DateTime.utc(2026, 11, 28, 18);
  const report = SlowBookReport(current: [flag], kalshi: 'unavailable', scored: 0);

  test('a Chiefs total still at the old number is named, and a Bills question is not', () {
    final text = slowBookText(report, 'Chiefs total', now);
    expect(text, contains("This book hasn't moved yet: FanDuel is still at 47.5"));
    expect(text, contains('Pinnacle moved to 45.5, 2.0 hours ago'));
    expect(text, contains('a comparison, not a pick'));
    expect(text, contains('0 scored bets'));
    expect(slowBookText(report, 'Bills total', now), isNull);
  });

  test('asking which book has not moved with no saved flag stays unavailable', () {
    expect(
      slowBookText(const SlowBookReport(current: [], kalshi: 'unavailable', scored: 0), 'which book has not moved', now),
      contains('unavailable'),
    );
  });
}
