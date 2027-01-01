import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:odds_edge/domain/coach_model.dart';
import 'package:odds_edge/domain/odds.dart';
import 'package:odds_edge/domain/injury_report.dart';

double dec(num a) => a > 0 ? 1 + a / 100 : 1 + 100 / -a;

void main() {
  test('week10 v2', () {
    final model = CoachModel.fromJson(jsonDecode(File('assets/nfl-model.json').readAsStringSync()));
    final board = jsonDecode(File('work/board.json').readAsStringSync());
    final injRaw = jsonDecode(File('/workspace/odds-edge-29154bd/backend/data/injuries.json').readAsStringSync());
    final injuries = InjuryReport.fromJson(Map<String, dynamic>.from(injRaw['report']));
    final now = DateTime.utc(2026, 11, 14, 4);
    final out = [];
    for (final g in board['games']) {
      final id = g['id'] as String;
      final home = g['home'] as String, away = g['away'] as String;
      final hs = (g['spread'] as num).toDouble();
      final total = (g['total'] as num).toDouble();
      OddsQuote q(String market, String outcome, double? point, num american) => OddsQuote(
          selection: Selection(eventId: id, market: market, outcome: outcome, point: point),
          bookId: 'draftkings', book: 'DraftKings', provider: 'espn-public', decimal: dec(american),
          sourceAt: now, collectedAt: now);
      final quotes = [
        q('spreads', home, hs, g['homeSpreadOdds']),
        q('spreads', away, -hs, g['awaySpreadOdds']),
        q('totals', 'Over', total, g['overOdds']),
        q('totals', 'Under', total, g['underOdds']),
        q('h2h', home, null, g['homeML']),
        q('h2h', away, null, g['awayML']),
      ];
      final ev = SportEvent(id, away, home, DateTime.parse(g['date'].toString().replaceAll('Z', ':00Z')));
      final line = model.lineFor(ev, quotes, settings: model.settings, injuries: injuries);
      final b = line?.breakdown;
      out.add({
        'game': '$away@$home', 'homeSpread': hs, 'total': total,
        'projMargin': line?.projectedMargin, 'projTotal': line?.projectedTotal,
        'homeCover': line?.homeCoverProbability, 'over': line?.overProbability,
        'nudges': b == null ? null : [for (final n in b.spread) '${n.label}: ${n.points.toStringAsFixed(2)} (${n.detail})'],
        'totalNudges': b == null ? null : [for (final n in b.total) '${n.label}: ${n.points.toStringAsFixed(2)} (${n.detail})'],
      });
    }
    File('work/v2.json').writeAsStringSync(const JsonEncoder.withIndent(' ').convert(out));
  });
}
