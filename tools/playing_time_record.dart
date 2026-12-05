import 'dart:convert';
import 'dart:io';

import 'package:odds_edge/domain/playing_time_eval.dart';

/// Writes [playingTimeAdopted] and `assets/playing-time.json` from a
/// finished walk-forward. The weekly refit calls this before the app
/// tests. A pull request does not.
void writePlayingTimeFlag(PlayingTimeReport report) {
  const flag = 'lib/domain/playing_time.dart';
  final source = File(flag);
  final text = source.readAsStringSync();
  final next = text.replaceFirst(
    RegExp(r'const playingTimeAdopted = (true|false);'),
    'const playingTimeAdopted = ${report.beatsCurrent};',
  );
  if (!next.contains('const playingTimeAdopted = ${report.beatsCurrent};')) {
    throw StateError('playingTimeAdopted was not found in $flag.');
  }
  if (next != text) source.writeAsStringSync(next);
  final seasons = <String, Object?>{};
  for (final season in [2024, 2025, 2026]) {
    seasons['$season'] = {
      'current': _score(report.current[season]),
      'playingTime': _score(report.playingTime[season]),
    };
  }
  final document = {
    'playingTimeAdopted': report.beatsCurrent,
    'rule': 'Closer on Brier, log loss, and projection error in both 2025 and 2026. 2024 is context. This is a comparison, not a pick.',
    'seasons': seasons,
  };
  File('assets/playing-time.json').writeAsStringSync(
    '${const JsonEncoder.withIndent('  ').convert(document)}\n',
  );
}

Map<String, Object?> _score(PlayingTimeSeasonScore? score) {
  if (score == null || score.n == 0) return {'status': 'unavailable'};
  return {
    'games': score.n,
    'brier': _round(score.brier),
    'logLoss': _round(score.logLoss),
    'projectionError': _round(score.scaledError),
  };
}

double _round(double value) => double.parse(value.toStringAsFixed(6));
