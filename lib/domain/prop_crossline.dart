import 'dart:math' as math;

import 'odds.dart';
import 'price_history.dart';

/// A saved prop price compared with books on a different line.
///
/// Yards, attempts and completions use a normal curve. Receptions and
/// passing touchdowns use a Poisson curve. A missing ladder stays
/// unavailable. This is a comparison, not a pick.
const crosslineMinBooks = 3;
const crosslineMinEdge = 0.03;
const crosslineMinFair = 0.10;
const crosslineMaxFair = 0.90;

const _even = 1.909091;
const _maxResidual = 0.08;
const _extrapolate = 1.5;
const _normal = {
  'player_pass_yds',
  'player_rush_yds',
  'player_reception_yds',
  'player_pass_attempts',
  'player_pass_completions',
  'player_kicking_points',
  'player_rush_attempts',
  'player_longest_reception',
  'player_longest_rush',
};
const _poisson = {'player_pass_tds', 'player_receptions', 'player_field_goals', 'player_tackles_assists'};
const _sigma = {
  'player_pass_yds': [10.0, 160.0],
  'player_rush_yds': [4.0, 90.0],
  'player_reception_yds': [4.0, 90.0],
  'player_pass_attempts': [1.5, 25.0],
  'player_pass_completions': [1.5, 22.0],
  'player_kicking_points': [0.8, 8.0],
  'player_rush_attempts': [1.5, 30.0],
  'player_longest_reception': [4.0, 90.0],
  'player_longest_rush': [4.0, 90.0],
};
const _lambda = {
  'player_pass_tds': [0.05, 6.0],
  'player_receptions': [0.2, 15.0],
  'player_field_goals': [0.2, 6.0],
  'player_tackles_assists': [0.5, 20.0],
};

double _erf(double value) {
  final sign = value < 0 ? -1.0 : 1.0;
  final x = value.abs();
  final t = 1 / (1 + 0.3275911 * x);
  final y = 1 -
      (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t -
                  0.284496736) *
              t +
          0.254829592) *
          t *
          math.exp(-x * x);
  return sign * y;
}

double normCdf(double z) => 0.5 * (1 + _erf(z / math.sqrt2));

double? normPpf(double p) {
  if (!(p > 0) || !(p < 1)) return null;
  var lo = -12.0, hi = 12.0;
  for (var i = 0; i < 60; i++) {
    final mid = (lo + hi) / 2;
    if (normCdf(mid) < p) {
      lo = mid;
    } else {
      hi = mid;
    }
  }
  return (lo + hi) / 2;
}

double? normalOver(double line, double mu, double sigma) {
  if (!(sigma > 0)) return null;
  return 1 - normCdf((line - mu) / sigma);
}

double? poissonOver(double line, double lam) {
  if (!(lam > 0)) return null;
  final k = line.floor() + 1;
  if (k <= 0) return 1;
  var term = math.exp(-lam);
  var total = term;
  for (var i = 1; i < k; i++) {
    term *= lam / i;
    total += term;
    if (total >= 1) return 0;
  }
  return math.max(0, 1 - math.min(1, total));
}

List<(double, double)> _average(List<(double, double)> points) {
  final buckets = <double, List<double>>{};
  for (final (line, chance) in points) {
    if (!(chance > 0) || !(chance < 1)) continue;
    final key = (line * 10000).round() / 10000;
    buckets.putIfAbsent(key, () => []).add(chance);
  }
  final lines = buckets.keys.toList()..sort();
  return [
    for (final line in lines)
      (line, buckets[line]!.reduce((a, b) => a + b) / buckets[line]!.length),
  ];
}

(double, double)? fitNormal(List<(double, double)> points, String market) {
  final unique = _average(points).where((point) => point.$2 > 0.02 && point.$2 < 0.98).toList();
  final band = _sigma[market];
  if (unique.length < 2 || band == null) return null;
  final zs = <(double, double)>[];
  for (final (line, chance) in unique) {
    final z = normPpf(1 - chance);
    if (z == null) return null;
    zs.add((line, z));
  }
  final meanX = zs.map((item) => item.$1).reduce((a, b) => a + b) / zs.length;
  final meanZ = zs.map((item) => item.$2).reduce((a, b) => a + b) / zs.length;
  final varX = zs.map((item) => (item.$1 - meanX) * (item.$1 - meanX)).reduce((a, b) => a + b);
  if (varX < 1e-9) return null;
  final cov = zs.map((item) => (item.$1 - meanX) * (item.$2 - meanZ)).reduce((a, b) => a + b);
  final slope = cov / varX;
  if (!(slope > 1e-6)) return null;
  final sigma = 1 / slope;
  final mu = meanX - meanZ / slope;
  if (sigma < band[0] || sigma > band[1]) return null;
  for (final (line, chance) in unique) {
    final pred = normalOver(line, mu, sigma);
    if (pred == null || (pred - chance).abs() > _maxResidual) return null;
  }
  return (mu, sigma);
}

double? fitPoisson(List<(double, double)> points, String market) {
  final unique = _average(points).where((point) => point.$2 > 0.02 && point.$2 < 0.98).toList();
  final band = _lambda[market];
  if (unique.isEmpty || band == null) return null;
  double? best;
  var bestErr = double.infinity;
  var worst = double.infinity;
  for (var step = 0; step <= 400; step++) {
    final lam = band[0] + (band[1] - band[0]) * step / 400;
    var err = 0.0;
    var gap = 0.0;
    for (final (line, chance) in unique) {
      final diff = ((poissonOver(line, lam) ?? 0) - chance).abs();
      gap = math.max(gap, diff);
      err += diff * diff;
    }
    if (err < bestErr) {
      best = lam;
      bestErr = err;
      worst = gap;
    }
  }
  return worst > _maxResidual ? null : best;
}

class _Side {
  _Side(this.row, this.event, this.line);
  final SavedBookPrice row;
  final String event;
  final double line;
}

class _Point {
  _Point(this.line, this.chance, this.over, this.under);
  final double line, chance;
  final _Side over, under;
}

(String, double)? _fitCurve(String market, List<(double, double)> points, {double? borrow}) {
  if (_poisson.contains(market)) {
    final lam = fitPoisson(points, market);
    return lam == null ? null : ('poisson', lam);
  }
  if (!_normal.contains(market)) return null;
  final fit = fitNormal(points, market);
  if (fit != null) return ('normal:${fit.$1}', fit.$2);
  final unique = _average(points).where((point) => point.$2 > 0.02 && point.$2 < 0.98).toList();
  if (borrow != null && unique.length == 1) {
    final z = normPpf(1 - unique.single.$2);
    if (z == null) return null;
    return ('normal:${unique.single.$1 - z * borrow}', borrow);
  }
  return null;
}

double? _isotonicAt(List<(double, double)> points, double line) {
  final unique = _average(points);
  if (unique.length < 2) return null;
  final blocks = [
    for (final point in unique) [point.$2, 1.0, point.$1, point.$1],
  ];
  var index = 0;
  while (index < blocks.length - 1) {
    if (blocks[index][0] + 1e-12 < blocks[index + 1][0]) {
      final weight = blocks[index][1] + blocks[index + 1][1];
      final value = (blocks[index][0] * blocks[index][1] + blocks[index + 1][0] * blocks[index + 1][1]) / weight;
      final left = blocks[index][2];
      final right = blocks[index + 1][3];
      blocks.replaceRange(index, index + 2, [
        [value, weight, left, right],
      ]);
      if (index > 0) index -= 1;
    } else {
      index += 1;
    }
  }
  final curve = <(double, double)>[];
  for (final block in blocks) {
    for (final point in unique) {
      if (block[2] - 1e-9 <= point.$1 && point.$1 <= block[3] + 1e-9) curve.add((point.$1, block[0]));
    }
  }
  if (curve.length < 2 || line <= curve.first.$1 + 1e-9 || line >= curve.last.$1 - 1e-9) return null;
  for (var i = 0; i < curve.length - 1; i++) {
    final left = curve[i];
    final right = curve[i + 1];
    if (left.$1 <= line && line <= right.$1 && right.$1 > left.$1) {
      return left.$2 + ((line - left.$1) / (right.$1 - left.$1)) * (right.$2 - left.$2);
    }
  }
  return null;
}

double? _estimate(String market, List<(double, double)> points, double line, (String, double)? curve) {
  for (final (posted, chance) in _average(points)) {
    if ((posted - line).abs() < 1e-6) return chance;
  }
  if (curve != null && curve.$1.startsWith('normal')) {
    final mu = double.parse(curve.$1.split(':')[1]);
    final lines = _average(points).map((point) => point.$1).toList();
    if (lines.isNotEmpty) {
      final pad = _extrapolate * curve.$2;
      final low = lines.reduce((a, b) => a < b ? a : b);
      final high = lines.reduce((a, b) => a > b ? a : b);
      if (low - pad <= line && line <= high + pad) {
        return normalOver(line, mu, curve.$2);
      }
    }
  } else if (curve != null && curve.$1 == 'poisson') {
    final low = -0.5;
    final high = market == 'player_pass_tds' || market == 'player_field_goals' ? 10.0 : 40.0;
    if (line >= low && line <= high) return poissonOver(line, curve.$2);
  }
  return _isotonicAt(points, line);
}

class _Flag {
  _Flag({
    required this.book,
    required this.player,
    required this.market,
    required this.outcome,
    required this.line,
    required this.decimal,
    required this.at,
    required this.fair,
    required this.edge,
    required this.books,
    required this.source,
    required this.eventId,
  });
  final String book, player, market, outcome, at, source, eventId;
  final double line, decimal, fair, edge;
  final int books;
}

String? _eventOf(SavedBookPrice row) {
  final event = row.eventId ?? '';
  if (!event.startsWith('nflverse:')) return null;
  final parts = event.split(':').last.split('_');
  if (parts.length < 4 || parts[2].isEmpty || parts[3].isEmpty) return null;
  return event;
}

List<_Flag> _crosslineFlags(List<SavedBookPrice> prices) {
  final latest = <String, _Side>{};
  for (final row in prices) {
    if (!_normal.contains(row.market) && !_poisson.contains(row.market)) continue;
    if (row.decimal <= 1 || row.decimal > 100 || row.line == null || row.player.isEmpty) continue;
    final side = row.outcome.toLowerCase();
    if (side != 'over' && side != 'under') continue;
    final event = _eventOf(row);
    if (event == null) continue;
    final key = '$event|${row.book}|${row.market}|${row.player}|$side|${row.line}';
    final prev = latest[key];
    if (prev == null || (row.at ?? '').compareTo(prev.row.at ?? '') >= 0) {
      latest[key] = _Side(row, event, row.line!);
    }
  }
  final boards = <String, Map<String, Map<double, Map<String, _Side>>>>{};
  for (final item in latest.values) {
    final board = '${item.event}|${item.row.market}|${item.row.player}';
    boards.putIfAbsent(board, () => {}).putIfAbsent(item.row.book, () => {}).putIfAbsent(item.line, () => {})[item.row.outcome.toLowerCase()] = item;
  }
  final flags = <_Flag>[];
  for (final entry in boards.entries) {
    final parts = entry.key.split('|');
    final event = parts[0];
    final market = parts[1];
    final player = parts.sublist(2).join('|');
    final books = <String, List<_Point>>{};
    for (final book in entry.value.entries) {
      final points = <_Point>[];
      for (final line in book.value.entries) {
        final over = line.value['over'];
        final under = line.value['under'];
        if (over == null || under == null) continue;
        final a = 1 / over.row.decimal;
        final b = 1 / under.row.decimal;
        points.add(_Point(line.key, a / (a + b), over, under));
      }
      if (points.isNotEmpty) books[book.key] = points;
    }
    if (books.isEmpty) continue;
    final curves = <String, (String, double)>{};
    final sigmas = <double>[];
    for (final book in books.entries) {
      final pairs = [for (final point in book.value) (point.line, point.chance)];
      final curve = _fitCurve(market, pairs);
      if (curve != null && curve.$1.startsWith('normal') && _average(pairs).length >= 2) sigmas.add(curve.$2);
      if (curve != null) curves[book.key] = curve;
    }
    double? borrowed;
    if (sigmas.isNotEmpty) {
      sigmas.sort();
      final mid = sigmas.length ~/ 2;
      borrowed = sigmas.length.isOdd ? sigmas[mid] : (sigmas[mid - 1] + sigmas[mid]) / 2;
    }
    for (final book in books.entries) {
      if (curves.containsKey(book.key)) continue;
      final curve = _fitCurve(market, [for (final point in book.value) (point.line, point.chance)], borrow: borrowed);
      if (curve != null) curves[book.key] = curve;
    }
    for (final book in books.entries) {
      for (final point in book.value) {
        final posters = books.values.where((other) => other.any((item) => (item.line - point.line).abs() < 1e-6)).length;
        if (posters >= crosslineMinBooks) continue;
        final estimates = <double>[];
        var usedOther = false;
        for (final other in books.entries) {
          final exact = other.value.any((item) => (item.line - point.line).abs() < 1e-6);
          final chance = _estimate(market, [for (final item in other.value) (item.line, item.chance)], point.line, curves[other.key]);
          if (chance == null) continue;
          estimates.add(chance);
          if (!exact) usedOther = true;
        }
        if (!usedOther || estimates.length < crosslineMinBooks) continue;
        final consensus = estimates.reduce((a, b) => a + b) / estimates.length;
        flags.addAll(_priceFlags(point, consensus, estimates.length, 'cross-line', market, player, event));
      }
      _Point main = book.value.first;
      for (final point in book.value.skip(1)) {
        final score = (point.over.row.decimal - _even).abs();
        final best = (main.over.row.decimal - _even).abs();
        if (score < best || (score == best && point.line < main.line)) main = point;
      }
      final alts = book.value.where((point) => (point.line - main.line).abs() >= 1e-6).toList();
      if (alts.length < (_normal.contains(market) ? 2 : 1)) continue;
      final pairs = [for (final point in alts) (point.line, point.chance)];
      final chance = _estimate(market, pairs, main.line, _fitCurve(market, pairs));
      if (chance == null) continue;
      flags.addAll(_priceFlags(main, chance, alts.length, 'own-ladder', market, player, event));
    }
  }
  flags.sort((a, b) => b.edge.compareTo(a.edge));
  return flags;
}

List<_Flag> _priceFlags(_Point point, double overChance, int count, String source, String market, String player, String event) {
  final found = <_Flag>[];
  for (final side in ['Over', 'Under']) {
    final item = side == 'Over' ? point.over : point.under;
    final chance = side == 'Over' ? overChance : 1 - overChance;
    if (chance < crosslineMinFair || chance > crosslineMaxFair) continue;
    final edge = chance * item.row.decimal - 1;
    if (edge < crosslineMinEdge) continue;
    found.add(_Flag(
      book: item.row.book,
      player: player,
      market: market,
      outcome: side,
      line: point.line,
      decimal: item.row.decimal,
      at: item.row.at ?? '',
      fair: chance,
      edge: edge,
      books: count,
      source: source,
      eventId: event,
    ));
  }
  return found;
}

String _decimal(double value) {
  final text = value.toStringAsFixed(6).replaceFirst(RegExp(r'0+$'), '').replaceFirst(RegExp(r'\.$'), '');
  return text.contains('.') ? text : '$text.0';
}

String _sentence(_Flag flag) {
  final saved = flag.at.isEmpty ? 'unavailable' : flag.at;
  final price = '${bookDisplayName(flag.book)}, ${flag.player} ${flag.outcome} ${flag.line} at ${americanLabel(flag.decimal)} (decimal ${_decimal(flag.decimal)}), ';
  final chance = '${(flag.fair * 100).toStringAsFixed(1)}%';
  if (flag.source == 'own-ladder') return '${price}its other lines say $chance (${flag.books} lines), price saved $saved.';
  return '${price}fair chance $chance from ${flag.books} books at other lines, price saved $saved.';
}

class _View {
  _View(this.event, this.market, this.player, this.books, this.curves);
  final String event, market, player;
  final Map<String, List<_Point>> books;
  final Map<String, (String, double)> curves;
}

List<_View> _views(List<SavedBookPrice> prices) {
  final latest = <String, _Side>{};
  for (final row in prices) {
    if (!_normal.contains(row.market) && !_poisson.contains(row.market)) continue;
    if (row.decimal <= 1 || row.decimal > 100 || row.line == null || row.player.isEmpty) continue;
    final side = row.outcome.toLowerCase();
    if (side != 'over' && side != 'under') continue;
    final event = _eventOf(row);
    if (event == null) continue;
    final key = '$event|${row.book}|${row.market}|${row.player}|$side|${row.line}';
    final prev = latest[key];
    if (prev == null || (row.at ?? '').compareTo(prev.row.at ?? '') >= 0) latest[key] = _Side(row, event, row.line!);
  }
  final grouped = <String, Map<String, Map<double, Map<String, _Side>>>>{};
  for (final item in latest.values) {
    final board = '${item.event}|${item.row.market}|${item.row.player}';
    grouped.putIfAbsent(board, () => {}).putIfAbsent(item.row.book, () => {}).putIfAbsent(item.line, () => {})[item.row.outcome.toLowerCase()] = item;
  }
  final views = <_View>[];
  for (final entry in grouped.entries) {
    final parts = entry.key.split('|');
    final market = parts[1];
    final books = <String, List<_Point>>{};
    for (final book in entry.value.entries) {
      final points = <_Point>[];
      for (final line in book.value.entries) {
        final over = line.value['over'];
        final under = line.value['under'];
        if (over == null || under == null) continue;
        final a = 1 / over.row.decimal;
        final b = 1 / under.row.decimal;
        points.add(_Point(line.key, a / (a + b), over, under));
      }
      if (points.isNotEmpty) books[book.key] = points;
    }
    if (books.isEmpty) continue;
    final curves = <String, (String, double)>{};
    final sigmas = <double>[];
    for (final book in books.entries) {
      final pairs = [for (final point in book.value) (point.line, point.chance)];
      final curve = _fitCurve(market, pairs);
      if (curve != null && curve.$1.startsWith('normal') && _average(pairs).length >= 2) sigmas.add(curve.$2);
      if (curve != null) curves[book.key] = curve;
    }
    double? borrowed;
    if (sigmas.isNotEmpty) {
      sigmas.sort();
      final mid = sigmas.length ~/ 2;
      borrowed = sigmas.length.isOdd ? sigmas[mid] : (sigmas[mid - 1] + sigmas[mid]) / 2;
    }
    for (final book in books.entries) {
      if (curves.containsKey(book.key)) continue;
      final curve = _fitCurve(market, [for (final point in book.value) (point.line, point.chance)], borrow: borrowed);
      if (curve != null) curves[book.key] = curve;
    }
    views.add(_View(parts[0], market, parts.sublist(2).join('|'), books, curves));
  }
  return views;
}

_Point _mainPoint(List<_Point> points) {
  var main = points.first;
  for (final point in points.skip(1)) {
    final score = (point.over.row.decimal - _even).abs();
    final best = (main.over.row.decimal - _even).abs();
    if (score < best || (score == best && point.line < main.line)) main = point;
  }
  return main;
}

({double consensus, int books})? _quoteAt(_View board, double line) {
  final estimates = <double>[];
  var usedOther = false;
  for (final other in board.books.entries) {
    final exact = other.value.any((item) => (item.line - line).abs() < 1e-6);
    final chance = _estimate(board.market, [for (final item in other.value) (item.line, item.chance)], line, board.curves[other.key]);
    if (chance == null) continue;
    estimates.add(chance);
    if (!exact) usedOther = true;
  }
  if (!usedOther || estimates.length < crosslineMinBooks) return null;
  final consensus = estimates.reduce((a, b) => a + b) / estimates.length;
  if (consensus <= 0 || consensus >= 1) return null;
  return (consensus: consensus, books: estimates.length);
}

String _postedPrices(_View board, double line) {
  final parts = <String>[];
  final books = board.books.keys.toList()..sort();
  for (final book in books) {
    final points = board.books[book]!;
    final chance = _estimate(board.market, [for (final item in points) (item.line, item.chance)], line, board.curves[book]);
    if (chance == null) continue;
    final main = _mainPoint(points);
    final shown = (main.line * 1000).round() / 1000;
    parts.add('${bookDisplayName(book)} Over $shown at ${americanLabel(main.over.row.decimal)} (decimal ${_decimal(main.over.row.decimal)})');
  }
  if (parts.isEmpty) return '';
  return 'Saved prices: ${parts.join('; ')}.';
}

String _fairSentence(_View board, double line, double consensus, int books, bool lead) {
  final shown = (line * 1000).round() / 1000;
  final chance = 'Consensus fair chance on the over at $shown is ${(consensus * 100).toStringAsFixed(1)}% from $books books at other lines.';
  if (!lead) return chance;
  final prices = _postedPrices(board, line);
  return 'no book currently pays meaningfully above the fair price. $chance${prices.isEmpty ? '' : ' $prices'}';
}

List<String> crossSentences(
  List<SavedBookPrice> prices, {
  String? player,
  String? market,
  double? line,
  String? eventId,
}) {
  bool playerOk(String name) {
    if (player == null || player.isEmpty) return true;
    final wanted = player.toLowerCase();
    final text = name.toLowerCase();
    return text.contains(wanted) || wanted.contains(text);
  }

  var views = _views(prices).where((board) => playerOk(board.player) && (market == null || market.isEmpty || board.market == market)).toList();
  if (eventId != null && eventId.isNotEmpty) {
    final scoped = views.where((board) => board.event == eventId).toList();
    if (scoped.isNotEmpty) views = scoped;
  }
  var flags = _crosslineFlags(prices).where((flag) {
    if (!playerOk(flag.player)) return false;
    if (market != null && market.isNotEmpty && flag.market != market) return false;
    if (line != null && (flag.line - line).abs() > 1e-6) {
      final ownMain = views.any((board) => board.event == flag.eventId && board.player == flag.player && board.market == flag.market && board.books[flag.book] != null && (_mainPoint(board.books[flag.book]!).line - flag.line).abs() < 1e-6);
      if (!ownMain) return false;
    }
    return true;
  }).toList();
  if (eventId != null && eventId.isNotEmpty) {
    final scoped = flags.where((flag) => flag.eventId == eventId).toList();
    if (scoped.isNotEmpty) flags = scoped;
  }
  final sentences = <String>[];
  final seen = <String>{};
  var named = flags.isNotEmpty;
  for (final board in views) {
    final targets = line != null
        ? [line]
        : (flags.isEmpty ? [for (final points in board.books.values) _mainPoint(points).line] : const <double>[]);
    for (final target in targets) {
      final key = '${board.event}|${board.player}|${board.market}|${(target * 10000).round()}';
      if (!seen.add(key)) continue;
      if (flags.any((flag) => flag.eventId == board.event && flag.player == board.player && (flag.line - target).abs() < 1e-6)) continue;
      final quote = _quoteAt(board, target);
      if (quote == null) continue;
      sentences.add(_fairSentence(board, target, quote.consensus, quote.books, !named));
      named = true;
    }
  }
  sentences.addAll(flags.map(_sentence));
  return sentences;
}

String crossRecordSentence({
  int? scored,
  double? mean,
  double? low,
  double? high,
  bool passes = false,
}) {
  if (scored == null) return 'Prop-crossline closing-line record: unavailable.';
  const gate = '200 scored bets, with the low end of the range above zero, are needed before this is a signal.';
  if (scored <= 0 || mean == null) return 'Prop-crossline closing-line record: $scored scored bets. $gate';
  String pct(double value) {
    final text = (value * 100).toStringAsFixed(1);
    return value >= 0 ? '+$text%' : '$text%';
  }

  final range = low != null && high != null ? ' (90% range ${pct(low)} to ${pct(high)})' : '';
  final cleared = passes ? ' The closing-line record has cleared the 200-bet bar.' : ' $gate';
  return 'Prop-crossline closing-line record: $scored scored bets, average closing-line value ${pct(mean)}$range.$cleared';
}

String applyCrossText(String base, List<String> lines, {String? recordText}) {
  if (lines.isEmpty) return base;
  const framing = 'This is a comparison, not a pick.';
  if (!base.contains(framing)) return base;
  final shown = lines.take(4).join(' ');
  final extra = lines.length > 4 ? ' ${lines.length - 4} more are not listed.' : '';
  final split = base.split(framing);
  final head = split.first;
  final tail = split.sublist(1).join(framing);
  const prefix = 'Best price vs other books: ';
  final nextHead = head.startsWith('${prefix}unavailable.') ? prefix : '${head.trimRight()} ';
  final text = '$nextHead$shown$extra $framing$tail';
  return recordText == null ? text : '$text $recordText';
}
