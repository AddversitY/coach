import 'price_history.dart';

/// A saved price that has not followed Pinnacle, Kalshi, or the other books.
///
/// The phone reads the flags the price-history job already measured. It does
/// not invent a move. This is a comparison, not a pick.
const _nicknames = {
  'cardinals': 'ARI', 'falcons': 'ATL', 'ravens': 'BAL', 'bills': 'BUF', 'panthers': 'CAR',
  'bears': 'CHI', 'bengals': 'CIN', 'browns': 'CLE', 'cowboys': 'DAL', 'broncos': 'DEN',
  'lions': 'DET', 'packers': 'GB', 'texans': 'HOU', 'colts': 'IND', 'jaguars': 'JAX',
  'chiefs': 'KC', 'raiders': 'LV', 'chargers': 'LAC', 'rams': 'LAR', 'dolphins': 'MIA',
  'vikings': 'MIN', 'patriots': 'NE', 'saints': 'NO', 'giants': 'NYG', 'jets': 'NYJ',
  'eagles': 'PHI', 'steelers': 'PIT', '49ers': 'SF', 'seahawks': 'SEA', 'buccaneers': 'TB',
  'titans': 'TEN', 'commanders': 'WAS',
};

const _markets = {
  'spreads': 'spread', 'totals': 'total', 'h2h': 'moneyline',
  'player_pass_yds': 'passing yards', 'player_rush_yds': 'rushing yards',
  'player_reception_yds': 'receiving yards', 'player_receptions': 'receptions',
};

class SlowFlag {
  const SlowFlag({
    required this.book,
    required this.market,
    required this.reference,
    required this.away,
    required this.home,
    required this.oldNumber,
    required this.newNumber,
    this.player = '',
    this.movedAt = '',
  });

  final String book, market, reference, away, home, player, movedAt;
  final double oldNumber, newNumber;

  factory SlowFlag.fromJson(Map<String, dynamic> json) {
    return SlowFlag(
      book: '${json['book'] ?? ''}',
      market: '${json['market'] ?? ''}',
      reference: '${json['reference'] ?? ''}',
      away: '${json['away'] ?? ''}',
      home: '${json['home'] ?? ''}',
      player: '${json['player'] ?? ''}',
      movedAt: '${json['movedAt'] ?? ''}',
      oldNumber: json['old'] is num ? (json['old'] as num).toDouble() : 0,
      newNumber: json['new'] is num ? (json['new'] as num).toDouble() : 0,
    );
  }
}

class SlowBookReport {
  const SlowBookReport({
    required this.current,
    required this.kalshi,
    this.scored,
    this.mean,
    this.low,
    this.high,
    this.passes = false,
  });

  final List<SlowFlag> current;
  final String kalshi;
  final int? scored;
  final double? mean, low, high;
  final bool passes;

  static const unavailable = SlowBookReport(current: [], kalshi: 'unavailable');

  factory SlowBookReport.fromJson(Map<String, dynamic> json) {
    final clv = json['summary'] is Map ? (json['summary'] as Map)['clv'] : null;
    final current = <SlowFlag>[];
    if (json['current'] is List) {
      for (final row in json['current'] as List) {
        if (row is Map) current.add(SlowFlag.fromJson(Map<String, dynamic>.from(row)));
      }
    }
    return SlowBookReport(
      current: current,
      kalshi: '${json['kalshi'] ?? 'unavailable'}',
      scored: clv is Map && clv['n'] is num ? (clv['n'] as num).toInt() : null,
      mean: clv is Map && clv['mean'] is num ? (clv['mean'] as num).toDouble() : null,
      low: clv is Map && clv['low'] is num ? (clv['low'] as num).toDouble() : null,
      high: clv is Map && clv['high'] is num ? (clv['high'] as num).toDouble() : null,
      passes: json['summary'] is Map && (json['summary'] as Map)['passes'] == true,
    );
  }
}

String _fmt(String market, double value) => market == 'h2h' ? '${(value * 100).toStringAsFixed(1)}%' : value.toStringAsFixed(1);

String slowFlagSentence(SlowFlag flag, DateTime now) {
  var subject = _markets[flag.market] ?? flag.market;
  if (flag.player.isNotEmpty) subject = '${flag.player} $subject';
  final who = flag.reference == 'pinnacle' ? 'Pinnacle' : flag.reference == 'kalshi' ? 'Kalshi' : 'The other books';
  var moved = '$who moved to ${_fmt(flag.market, flag.newNumber)}';
  final start = DateTime.tryParse(flag.movedAt);
  if (start != null && !now.isBefore(start)) {
    final hours = now.difference(start).inMinutes / 60;
    moved = '$moved, ${hours.toStringAsFixed(1)} hours ago';
  }
  return "This book hasn't moved yet: ${bookDisplayName(flag.book)} is still at ${_fmt(flag.market, flag.oldNumber)} on the $subject (${flag.away} at ${flag.home}). $moved.";
}

Set<String> _codes(String question) {
  final found = <String>{};
  final lower = question.toLowerCase();
  for (final entry in _nicknames.entries) {
    if (RegExp('\\b${RegExp.escape(entry.key)}\\b', caseSensitive: false).hasMatch(lower)) found.add(entry.value);
  }
  for (final code in {..._nicknames.values, 'LA'}) {
    if (RegExp('\\b$code\\b', caseSensitive: false).hasMatch(question)) found.add(code);
  }
  if (found.contains('LAR') || (found.contains('LA') && lower.contains('rams'))) found.addAll(['LA', 'LAR']);
  if (RegExp(r'\bLA\b', caseSensitive: false).hasMatch(question) || RegExp(r'\bLAR\b', caseSensitive: false).hasMatch(question)) {
    found.addAll(['LA', 'LAR']);
  }
  return found;
}

Set<String> _flagCodes(String away, String home) {
  final codes = <String>{away, home};
  if (codes.contains('LA') || codes.contains('LAR')) codes.addAll(['LA', 'LAR']);
  return codes;
}

bool asksSlowBook(String question) => RegExp(r"\b(slow|lag|lags|hasn't moved|has not moved|moved yet)\b", caseSensitive: false).hasMatch(question);

bool _matches(SlowFlag flag, String question, {String? home, String? away}) {
  final codes = _flagCodes(flag.away, flag.home);
  if (home != null && away != null && _flagCodes(away, home).containsAll(codes) && codes.containsAll(_flagCodes(away, home))) return true;
  if (flag.player.length >= 3 && question.toLowerCase().contains(flag.player.toLowerCase())) return true;
  return _codes(question).intersection(codes).isNotEmpty;
}

String slowRecordSentence(SlowBookReport? report) {
  if (report?.scored == null) return 'Slow-book closing-line record: unavailable.';
  const gate = '200 scored bets, with the low end of the range above zero, are needed before this is a signal.';
  final scored = report!.scored!;
  if (scored <= 0 || report.mean == null) return 'Slow-book closing-line record: $scored scored bets. $gate';
  String pct(double value) {
    final text = (value * 100).toStringAsFixed(1);
    return value >= 0 ? '+$text%' : '$text%';
  }

  final span = report.low != null && report.high != null ? ' (90% range ${pct(report.low!)} to ${pct(report.high!)})' : '';
  final cleared = report.passes ? ' The closing-line record has cleared the 200-bet bar.' : ' $gate';
  return 'Slow-book closing-line record: $scored scored bets, average closing-line value ${pct(report.mean!)}$span.$cleared';
}

String? slowBookText(SlowBookReport? report, String question, DateTime now, {String? home, String? away}) {
  final flags = report?.current ?? const <SlowFlag>[];
  var matched = [for (final flag in flags) if (_matches(flag, question, home: home, away: away)) flag];
  if (asksSlowBook(question) && _codes(question).isEmpty && home == null) matched = [...flags];
  if (matched.isEmpty) {
    if (!asksSlowBook(question)) return null;
    return "This book hasn't moved yet: unavailable. This is a comparison, not a pick. ${slowRecordSentence(report)}";
  }
  final shown = matched.take(4).map((flag) => slowFlagSentence(flag, now)).join(' ');
  final extra = matched.length > 4 ? ' ${matched.length - 4} more are not listed.' : '';
  return "$shown$extra This is a comparison, not a pick. ${slowRecordSentence(report)}";
}
