import 'dart:convert';
import 'dart:io';

import 'package:odds_edge/domain/history.dart';
import 'package:odds_edge/domain/player_stats.dart';
import 'package:odds_edge/domain/playing_time_eval.dart';
import 'package:odds_edge/domain/prop_context.dart';

import 'playing_time_record.dart';

/// Week-by-week score of the playing-time layer against the current card.
///
/// This file imports the Flutter app, so the command that runs is the
/// Flutter test, not `dart run`:
/// `flutter test test/playing_time_test.dart --name walk-forward`
///
/// The weekly refit records the flag with
/// `WRITE_PLAYING_TIME=1 flutter test test/playing_time_test.dart --name "records the playing-time flag"`.
void main(List<String> args) {
  final report = scorePlayingTime(
    players: _players(),
    scores: _history(),
    shares: UsageBook.fromJson(_json('assets/prop-usage.json')),
    outs: [
      for (final row in (_json('assets/nfl-outs.json')['outs'] as List))
        if (row is List) List<dynamic>.from(row),
    ],
  );
  stdout.writeln(report.text);
  if (args.contains('--write')) {
    writePlayingTimeFlag(report);
    stdout.writeln('playingTimeAdopted set to ${report.beatsCurrent}.');
  }
}

List<PlayerGame> _players() {
  return PlayerStatsDataset.fromJson(_json('assets/nfl-player-stats.json'))
      .rows;
}

List<HistoricalGame> _history() {
  final games = _json('assets/nfl-history.json')['games'];
  if (games is! List) return const [];
  return [
    for (final row in games)
      if (row is Map) HistoricalGame.fromJson(Map<String, dynamic>.from(row)),
  ];
}

Map<String, dynamic> _json(String path) {
  return jsonDecode(File(path).readAsStringSync().replaceFirst('\uFEFF', ''))
      as Map<String, dynamic>;
}
