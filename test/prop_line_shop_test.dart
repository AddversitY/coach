import 'package:odds_edge/domain/price_history.dart';
import 'package:odds_edge/domain/prop_crossline.dart';
import 'package:odds_edge/domain/prop_line_shop.dart';
import 'package:flutter_test/flutter_test.dart';

SavedBookPrice row(
  String book,
  String outcome,
  double decimal, {
  double line = 241.5,
}) {
  return SavedBookPrice(
    book: book,
    market: 'player_pass_yds',
    outcome: outcome,
    player: 'Brock Purdy',
    decimal: decimal,
    line: line,
    eventId: 'nflverse:2026_13_SF_SEA',
    at: '2026-11-28T18:00:00Z',
  );
}

const record = PropConsensusRecord(scored: 0);

const flagged =
    'Best price vs other books: DraftKings, Brock Purdy Over 241.5 at +120 (decimal 2.2), consensus fair chance 48.1% from 3 books, price saved 2026-11-28T18:00:00Z. This is a comparison, not a pick. Prop-consensus closing-line record: 0 scored bets. 200 scored bets, with the low end of the range above zero, are needed before this is a signal.';

void main() {
  final prices = [
    row('fanduel', 'Over', 1.91),
    row('fanduel', 'Under', 1.91),
    row('bovada', 'Over', 1.91),
    row('bovada', 'Under', 1.91),
    row('draftkings', 'Over', 2.2),
    row('draftkings', 'Under', 1.74),
  ];

  test('a price that pays 3% more than the consensus is named', () {
    expect(
      bestPriceVsOtherBooksSentence(
        prices: prices,
        question: 'Brock Purdy passing yards over 241.5',
        record: record,
        knownNames: const ['Brock Purdy'],
      ),
      flagged,
    );
  });

  test('fewer than 3 books on one line stays unavailable', () {
    final text = bestPriceVsOtherBooksSentence(
      prices: prices.where((row) => row.book != 'draftkings').toList(),
      question: 'Brock Purdy passing yards',
      record: record,
      knownNames: const ['Brock Purdy'],
    );
    expect(text, contains('Fewer than 3 books'));
    expect(text, contains('A different line is not treated as the same chance'));
    expect(text, contains('a comparison, not a pick'));
  });

  test('an even market and a missing price stay a comparison', () {
    final even = [
      row('fanduel', 'Over', 1.91),
      row('fanduel', 'Under', 1.91),
      row('bovada', 'Over', 1.91),
      row('bovada', 'Under', 1.91),
      row('betrivers', 'Over', 1.91),
      row('betrivers', 'Under', 1.91),
    ];
    expect(
      bestPriceVsOtherBooksSentence(prices: even, question: 'Brock Purdy passing yards', record: record, knownNames: const ['Brock Purdy']),
      contains('50.0% from 3 books'),
    );
    expect(
      bestPriceVsOtherBooksSentence(prices: const [], question: 'Brock Purdy passing yards', record: record),
      contains('No saved price for this prop'),
    );
    expect(asksPropComparison('How good is Coach at receiving yards props?'), isFalse);
    expect(asksPropComparison('best prop prices'), isTrue);
  });

  test('a different line is named when a ladder exists, and a missing ladder stays unavailable', () {
    final ladder = <SavedBookPrice>[];
    for (final line in [200.5, 240.5, 280.5]) {
      final chance = normalOver(line, 240, 40)!;
      final over = 1 / (chance * 1.045);
      final under = 1 / ((1 - chance) * 1.045);
      ladder.add(row('fanduel', 'Over', over, line: line));
      ladder.add(row('fanduel', 'Under', under, line: line));
    }
    final bovadaChance = normalOver(230.5, 242, 40)!;
    ladder.add(row('bovada', 'Over', 1 / (bovadaChance * 1.045), line: 230.5));
    ladder.add(row('bovada', 'Under', 1 / ((1 - bovadaChance) * 1.045), line: 230.5));
    ladder.add(row('draftkings', 'Over', 1.7, line: 250.5));
    ladder.add(row('draftkings', 'Under', 2.3, line: 250.5));
    final text = bestPriceVsOtherBooksSentence(
      prices: ladder,
      question: 'Brock Purdy passing yards',
      record: record,
      knownNames: const ['Brock Purdy'],
    );
    expect(text, contains('DraftKings, Brock Purdy Under 250.5'));
    expect(text, contains('at other lines'));
    expect(text, contains('a comparison, not a pick'));
    final moved = [
      row('fanduel', 'Over', 1.91),
      row('fanduel', 'Under', 1.91),
      row('bovada', 'Over', 1.91, line: 250.5),
      row('bovada', 'Under', 1.91, line: 250.5),
    ];
    expect(
      bestPriceVsOtherBooksSentence(prices: moved, question: 'Brock Purdy passing yards', record: record, knownNames: const ['Brock Purdy']),
      contains('Fewer than 3 books'),
    );
  });

  test('staggered main lines compare through one ladder', () {
    final prices = <SavedBookPrice>[];
    void add(String book, double line, double chance) {
      prices.add(row(book, 'Over', 1 / (chance * 1.045), line: line));
      prices.add(row(book, 'Under', 1 / ((1 - chance) * 1.045), line: line));
    }

    for (final line in [252.5, 262.5, 272.5, 282.5, 292.5, 302.5, 312.5]) {
      add('bovada', line, normalOver(line, 283, 55)!);
    }
    add('fanduel', 281.5, 0.5);
    add('draftkings', 283.5, 0.5);
    add('betmgm', 286.5, 0.5);
    add('betrivers', 287.5, 0.5);
    final burrow = [
      for (final price in prices)
        SavedBookPrice(
          book: price.book,
          market: price.market,
          outcome: price.outcome,
          player: 'Joe Burrow',
          decimal: price.decimal,
          line: price.line,
          eventId: 'nflverse:2026_13_NO_CIN',
          at: price.at,
        ),
    ];
    final text = bestPriceVsOtherBooksSentence(
      prices: burrow,
      question: 'Which books have the best price on Joe Burrow over 282.5 passing yards?',
      record: record,
      knownNames: const ['Joe Burrow'],
    );
    expect(text, contains('no book currently pays meaningfully above the fair price'));
    expect(text, contains('282.5'));
    expect(text, contains('from 5 books at other lines'));
    expect(text, contains('Saved prices:'));
    expect(text, contains('FanDuel Over 281.5'));
    expect(text, contains('DraftKings Over 283.5'));
    expect(text, contains('a comparison, not a pick'));
    expect(text, isNot(contains('A different line is not treated as the same chance')));
    expect(text, isNot(contains('unavailable')));
  });

  test('the empty log is a real zero, and a missing log stays unavailable', () {
    expect(recordSentence(record), contains('0 scored bets'));
    expect(recordSentence(null), contains('unavailable'));
    expect(
      PropConsensusRecord.fromJson({
        'summary': {
          'passes': false,
          'clv': {'n': 0, 'mean': null, 'low': null, 'high': null},
        },
      }).scored,
      0,
    );
  });
}
