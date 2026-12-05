import 'dart:convert';

import '../domain/coach_board.dart';
import '../domain/game_script_simulation.dart';
import '../domain/eastern.dart';
import '../domain/coach_model.dart';
import '../domain/edge_gap.dart';
import '../domain/history.dart';
import '../domain/hit_rate.dart';
import '../domain/matchup.dart';
import '../domain/nfl_teams.dart';
import '../domain/odds.dart';
import '../domain/parlay_value.dart';
import '../domain/player_stats.dart';
import '../domain/injury_report.dart';
import '../data/nfl_assets.dart';
import '../domain/playing_time.dart';
import '../domain/prop_chance.dart';
import '../domain/prop_history.dart';
import '../domain/prop_evidence.dart';
import '../domain/over_rate.dart';
import '../domain/prop_context.dart';
import '../domain/prop_model.dart';
import '../domain/prop_projection.dart';
import '../domain/prop_specialist.dart';
import '../domain/prop_touchdown.dart';
import '../domain/prop_value.dart';
import '../domain/unit_ratings.dart';
import '../domain/value_check.dart';

/// How the one-line matchup reads. Rank 1 allows the least.
enum MatchupTone { favorable, tough, even }

class MatchupNote {
  const MatchupNote(this.text, this.tone);
  final String text;
  final MatchupTone tone;
}

/// One prop, priced and annotated for the feed and the detail screen.
class ShownProp {
  const ShownProp({
    required this.card,
    required this.cards,
    required this.windows,
    required this.value,
    required this.opponent,
    required this.teamSpread,
    required this.total,
    required this.badge,
    required this.note,
    required this.pairedBook,
    this.projection,
    this.usingProjection = false,
    this.dataWarning,
  });

  final PropCardModel card;
  final List<PropCardModel> cards;
  final PropWindows? windows;
  final PropValue value;
  final String? opponent;
  final double? teamSpread;
  final double? total;
  final InjuryBadge? badge;
  final MatchupNote? note;

  /// True when the no-vig chance came from this book's other side,
  /// rather than the average of every book.
  final bool pairedBook;

  /// The usage projection, even when the card still uses the record.
  final PropProjection? projection;

  /// True when [projection] is the chance in [verdict].
  final bool usingProjection;
  final String? dataWarning;

  ValueVerdict get verdict => value.verdict;

  double? get edge => edgePoints(verdict.ourChance, verdict.fairChance);

  String get bookChanceLabel => pairedBook ? "Book's no-vig" : "Books' no-vig";
}

/// One pricing pass only. Share across a board, never across changed inputs.
/// Alternative suggestions repeatedly ask for the same player's projection.
class PropPricingMemo {
  final windows = <String, PropWindows>{};
  final projections = <String, PropProjection?>{};
  RatingBook? ratings;
  PositionSpread? spreads;
  ScriptBook? scripts;

  /// Filled when the app loads the derived share file. Unused while
  /// [shareUsageAdopted] is off. Also used by the playing-time layer
  /// when [playingTimeAdopted] is on.
  static UsageBook? usage;

  /// Pregame Out list from `assets/nfl-outs.json`. Null until it loads.
  static List<List<dynamic>>? outs;

  PlayingTimeBook? playingTime;
}

/// Loads snap and route shares and the Out list when the flag is on.
/// A missing file leaves the card on the current projection.
Future<void> loadPlayingTimeInputs() async {
  if (!playingTimeAdopted) return;
  try {
    PropPricingMemo.usage ??= await loadBundledPropUsage();
  } catch (_) {}
  try {
    PropPricingMemo.outs ??= await loadBundledOuts();
  } catch (_) {}
}

PlayingTimeBook? _playingTimeBook(
  PropPricingMemo cache,
  List<PlayerGame> games, {
  PlayingTimeBook? override,
}) {
  if (override != null) return override;
  final cached = cache.playingTime;
  if (cached != null) return cached;
  final shares = PropPricingMemo.usage;
  final listed = PropPricingMemo.outs;
  if (shares == null || listed == null) return null;
  return cache.playingTime = PlayingTimeBook.build(
    games: games,
    shares: shares,
    outs: listed,
  );
}

({double factor, String detail}) _playingTimeAdjustment({
  required bool adopted,
  required PlayingTimeBook? book,
  required List<PlayerGame> games,
  required String playerId,
  required String metric,
  required String team,
  required String position,
  required DateTime kickoff,
}) {
  if (!adopted) return (factor: 1, detail: '');
  if (book == null) {
    return (
      factor: 1,
      detail: 'Snap share and route share are unavailable. The projection stays on recent target or carry share.',
    );
  }
  final stamp = playingTimeWeek(games: games, team: team, kickoff: kickoff);
  if (stamp == null) {
    return (
      factor: 1,
      detail:
          'Playing time is unavailable. The projection stays on recent usage.',
    );
  }
  final move = book.move(
    playerId: playerId,
    metric: metric,
    team: team,
    position: position,
    season: stamp.$1,
    week: stamp.$2,
  );
  return (factor: move.factor, detail: move.detail);
}

/// Sentence Coach adds when the flag is on. Null when the flag is off,
/// so the answer stays on the current path. Missing inputs say
/// unavailable and do not invent a number.
String? playingTimeAnswer({
  required bool adopted,
  required PlayerStatsDataset data,
  required String playerId,
  required String metric,
  required String team,
  required String position,
  required String opponent,
  required DateTime kickoff,
  double? line,
  String sideWord = 'over',
  UsageBook? shares,
  List<List<dynamic>>? outs,
  List<HistoricalGame> scores = const [],
}) {
  if (!adopted) return null;
  const supported = {
    'passing_yards',
    'rushing_yards',
    'receiving_yards',
    'receptions',
  };
  if (!supported.contains(metric)) return null;
  if (shares == null || outs == null) {
    return 'The playing-time projection is unavailable. This is a comparison, not a pick.';
  }
  final index = usageIndexFor(data.rows, scores: scores);
  final book = PlayingTimeBook.build(
    games: data.rows,
    shares: shares,
    outs: outs,
  );
  final playing = _playingTimeAdjustment(
    adopted: true,
    book: book,
    games: data.rows,
    playerId: playerId,
    metric: metric,
    team: team,
    position: position,
    kickoff: kickoff,
  );
  final side = sideWord == 'under' ? LineSide.under : LineSide.over;
  final pricedLine = line != null && line > 0 ? line : _standInLine(metric);
  PropProjection? project(double factor, String detail) => projectProp(
    index: index,
    playerId: playerId,
    metric: metric,
    line: pricedLine,
    side: side,
    beforeSeason: 10000,
    beforeWeek: 1,
    beforeDate: kickoff,
    team: team,
    opponent: opponent,
    market: 0.5,
    lognormalYards: metric != 'receptions',
    tune: servedPropTune,
    playingTimeFactor: factor,
    playingTimeDetail: detail,
  );
  final current = project(1, '');
  final adjusted = project(playing.factor, playing.detail);
  final shown = adjusted ?? current;
  if (shown == null) {
    return 'The playing-time projection is unavailable. This is a comparison, not a pick.';
  }
  final unit = shown.unit;
  final adjustedText = _propNumber(shown.mean);
  final buffer = StringBuffer();
  if (current == null || (shown.mean - current.mean).abs() < 0.05) {
    buffer.write('Playing time leaves the projection at $adjustedText $unit.');
  } else {
    buffer.write(
      'Playing time puts the projection at $adjustedText $unit. Recent usage, without that adjustment, is ${_propNumber(current.mean)} $unit.',
    );
  }
  if (line != null && line > 0 && shown.chance != null) {
    final sideName = side == LineSide.under ? 'under' : 'over';
    buffer.write(
      ' At ${line.toStringAsFixed(1)}, the playing-time chance of the $sideName is ${(shown.chance! * 100).toStringAsFixed(1)}%.',
    );
  } else if (line != null && line > 0) {
    buffer.write(' The chance at this line is unavailable.');
  }
  buffer.write(' This is a comparison, not a pick.');
  return buffer.toString();
}

double _standInLine(String metric) => switch (metric) {
  'passing_yards' => 200,
  'rushing_yards' => 40,
  'receiving_yards' => 40,
  _ => 3,
};

String _propNumber(double value) => value.toStringAsFixed(1);

ScriptBook? _scriptsFor(PropPricingMemo cache, List<HistoricalGame> scores) {
  if (!gameScriptMixAdopted &&
      !gameScriptVolumeAdopted &&
      !anytimeScriptAdopted) {
    return null;
  }
  return cache.scripts ??= ScriptBook(scores);
}

ScriptLeg? scriptLegFor(ShownProp shown) {
  final p = shown.projection, w = shown.windows;
  final chance = shown.verdict.ourChance;
  if (p == null ||
      w?.playerId == null ||
      w?.team == null ||
      chance == null ||
      shown.dataWarning != null) {
    return null;
  }
  return ScriptLeg(
    id: shown.card.id,
    eventId: shown.card.side.eventId,
    playerId: w!.playerId!,
    team: w.team!,
    metric: p.metric,
    line: shown.card.line,
    over: shown.card.lineSide == LineSide.over,
    chance: chance,
    mean: p.mean,
    sd: p.sd,
  );
}

ShownProp showProp({
  required PropCardModel card,
  required List<PropCardModel> cards,
  required PlayerDirectory? directory,
  required MatchupContext? context,
  required OddsBoard board,
  required DateTime now,
  InjuryReport? injuries,
  List<HistoricalGame> scores = const [],
  PropPricingMemo? memo,

  /// Overrides [playingTimeAdopted]. Tests use this to show that the
  /// card follows the flag. Null uses the recorded flag.
  bool? playingTime,
  PlayingTimeBook? playingTimeBook,
}) {
  final cache = memo ?? PropPricingMemo();
  PropWindows? windowsFor(PropCardModel item) {
    final players = directory;
    if (players == null) return null;
    return cache.windows.putIfAbsent(
      item.id,
      () => propWindows(players, item, now),
    );
  }

  final windows = windowsFor(card);
  final eventTeams = card.event == null
      ? <String?>{}
      : {canonicalTeam(card.event!.home), canonicalTeam(card.event!.away)};
  final teamMismatch =
      windows?.team != null &&
      eventTeams.isNotEmpty &&
      !eventTeams.contains(canonicalTeam(windows!.team!));
  final opponent = opponentFor(card, windows);
  final spread = teamSpreadFor(card, windows, board);
  final total = card.event == null
      ? null
      : readMarketLine(card.event!, board.quotes).total;
  final quote = card.best;
  final paired = quote == null
      ? null
      : otherDecimalAtBook(card, cards, quote.bookId);
  final rows = directory?.data.rows;
  final index = rows == null
      ? null
      : usageIndexFor(rows, scores: scores, matchup: context);
  final calibrator = propLiveChance == PropLiveChance.calibrated && rows != null
      ? cachedPropComparison(rows, scores: scores, matchup: context).calibrator
      : null;
  final postShrink = rows == null
      ? null
      : servedOverCalibrator(rows, scores: scores, matchup: context);
  final asOf = card.event != null && card.event!.startsAt.isBefore(now)
      ? card.event!.startsAt
      : now;
  final currentInjuries = hasCurrentInjuries(injuries, asOf) ? injuries : null;
  final outs = _teammateOuts(currentInjuries, windows?.team, card.player);
  final usePlayingTime = playingTime ?? playingTimeAdopted;
  PropProjection? project(PropCardModel item, double? market) {
    final key = jsonEncode([item.id, market]);
    if (cache.projections.containsKey(key)) return cache.projections[key];
    final metric = propStatMetrics[item.market];
    final players = directory;
    final usage = index;
    if (metric == null || players == null || usage == null) return null;
    final looked = windowsFor(item);
    final id = looked?.playerId;
    if (id == null) return null;
    final event = item.event;
    final team = canonicalTeam(looked?.team ?? '');
    if (event != null &&
        team != canonicalTeam(event.home) &&
        team != canonicalTeam(event.away)) {
      return null;
    }
    final cutoff = easternWall(
      event != null && event.startsAt.isBefore(now) ? event.startsAt : now,
    );
    final itemSpread = item.id == card.id
        ? spread
        : teamSpreadFor(item, looked, board);
    final itemTotal = item.event == null
        ? null
        : readMarketLine(item.event!, board.quotes).total;
    final itemOpponent = boxScoreTeam(
      item.id == card.id ? (opponent ?? '') : (opponentFor(item, looked) ?? ''),
    );
    MatchupEnvironment? environment;
    if (matchupAdjustmentAdopted) {
      cache.ratings ??= RatingBook.build(players.data.rows);
      environment = matchupEnvironment(
        book: cache.ratings!,
        playerGames: [
          for (final row in players.data.rows)
            if (row.playerId == id) row,
        ],
        metric: metric,
        opponent: itemOpponent,
        beforeSeason: 10000,
        beforeWeek: 1,
        beforeDate: cutoff,
        recencyWeight: matchupRecencyWeight,
      );
    }
    final knownEnvironment = environment != null && environment.known;
    final dropStacked = pricedPathDropsStackedScales && knownEnvironment;
    final tune = servedPropTune;
    if (metric == 'anytime_td') {
      if (!anytimeModelAdopted) return null;
      final anytime = projectAnytime(
        games: players.data.rows,
        playerId: id,
        line: item.line,
        side: item.lineSide,
        beforeSeason: 10000,
        beforeWeek: 1,
        beforeDate: cutoff,
        market: market,
        shares: anytimeRedZoneAdopted ? PropPricingMemo.usage : null,
        scripts: anytimeScriptAdopted ? _scriptsFor(cache, scores) : null,
        closingSpread: anytimeScriptAdopted ? itemSpread : null,
        closingTotal: anytimeScriptAdopted ? itemTotal : null,
      );
      cache.projections[key] = anytime;
      return anytime;
    }
    final playing = _playingTimeAdjustment(
      adopted: usePlayingTime,
      book: _playingTimeBook(
        cache,
        players.data.rows,
        override: playingTimeBook,
      ),
      games: players.data.rows,
      playerId: id,
      metric: metric,
      team: looked?.team ?? '',
      position: looked?.position ?? '',
      kickoff: cutoff,
    );
    final projection = projectProp(
      index: usage,
      playerId: id,
      metric: metric,
      line: item.line,
      side: item.lineSide,
      beforeSeason: 10000,
      beforeWeek: 1,
      beforeDate: cutoff,
      team: looked?.team,
      opponent: item.id == card.id ? opponent : opponentFor(item, looked),
      teamSpread: dropStacked ? null : itemSpread,
      total: dropStacked ? null : itemTotal,
      environment: knownEnvironment ? environment : null,
      market: market,
      teammateOuts: item.id == card.id
          ? outs
          : _teammateOuts(currentInjuries, looked?.team, item.player),
      calibrator: calibrator,
      postShrinkCalibrator: postShrink,
      lognormalYards:
          overRateCalibrationAdopted && servedOverCalibration == 'lognormal',
      tune: tune,
      spreads: tune.positionVariance || tune.zeroInflated
          ? (cache.spreads ??= PositionSpread(players.data.rows))
          : null,
      scripts: tune.scriptMix || tune.scriptVolume
          ? _scriptsFor(cache, scores)
          : null,
      shareBook: tune.shares ? PropPricingMemo.usage : null,
      closingSpread: tune.scriptMix || tune.scriptVolume ? itemSpread : null,
      closingTotal: tune.scriptMix || tune.scriptVolume ? itemTotal : null,
      marketWeight: propModelWeight,
      playingTimeFactor: playing.factor,
      playingTimeDetail: playing.detail,
    );
    cache.projections[key] = projection;
    return projection;
  }

  final shownProjection = project(card, propMarketAnchor(card, cards));
  final anytimeHidden =
      card.market == 'player_anytime_td' && !anytimeModelAdopted;
  final value = priceProp(
    card: card,
    cards: cards,
    rateFor: (item) {
      if (directory == null) {
        return item.id == card.id ? preferredRate(windows) : null;
      }
      return preferredRate(windowsFor(item));
    },
    context: teamMismatch ? null : context,
    rows: directory?.data.rows ?? const [],
    playerTeam: windows?.team,
    position: windows?.position,
    opponent: opponent,
    teamSpread: spread,
    total: total,
    seasonYear: windows?.seasonYear,
    recent: windows?.last5,
    projectedChance: propV2Adopted
        ? (item, rate, market) => project(item, market)?.chance
        : null,
  );
  return ShownProp(
    card: card,
    cards: cards,
    windows: windows,
    value: value,
    opponent: opponent,
    teamSpread: spread,
    total: total,
    badge: badgeForProp(
      injuries,
      market: card.market,
      playerName: card.player,
      playerTeam: windows?.team,
      opponent: opponent,
    ),
    note: matchupNote(
      defense: value.matchup?.defense,
      position: windows?.position,
      side: card.lineSide,
    ),
    pairedBook: paired != null && value.verdict.fairChance != null,
    projection: shownProjection,
    usingProjection: propV2Adopted && shownProjection?.chance != null,
    dataWarning:
        anytimeHidden ||
            shownProjection?.chance == null &&
                card.market == 'player_anytime_td'
        ? 'Anytime touchdown chance is unavailable.'
        : teamMismatch
        ? 'The latest recorded club does not match this matchup. Player history is shown; matchup projection is unavailable.'
        : directory == null
        ? 'Player evidence is still loading.'
        : windows?.playerId == null
        ? 'Player identity could not be matched to the box scores.'
        : null,
  );
}

List<({String name, String position})> _teammateOuts(
  InjuryReport? injuries,
  String? team,
  String player,
) {
  if (injuries == null || team == null || team.isEmpty) return const [];
  final club = boxScoreTeam(team);
  final self = normalizePropName(player);
  return [
    for (final entry in injuries.entries)
      if (entry.outLike &&
          boxScoreTeam(entry.team) == club &&
          normalizePropName(entry.player) != self)
        (name: entry.player, position: entry.position),
  ];
}

List<ShownProp> showProps({
  required List<PropCardModel> cards,
  required PlayerDirectory? directory,
  required MatchupContext? context,
  required OddsBoard board,
  required DateTime now,
  InjuryReport? injuries,
  List<HistoricalGame> scores = const [],
}) {
  final memo = PropPricingMemo();
  return [
    for (final card in cards)
      showProp(
        card: card,
        cards: cards,
        directory: directory,
        context: context,
        board: board,
        now: now,
        injuries: injuries,
        scores: scores,
        memo: memo,
      ),
  ];
}

/// One card per player, market, and line. The side with the larger gap
/// between our chance and the book's no-vig is the one on the card.
/// A tie, or two missing chances, keeps the over. The other side stays
/// on [ShownProp.cards] so the detail can switch to it.
List<ShownProp> preferredPropSides(List<ShownProp> shown) {
  final best = <String, ShownProp>{};
  final order = <String>[];
  for (final prop in shown) {
    final key = _sideGroup(prop.card);
    final current = best[key];
    if (current == null) {
      best[key] = prop;
      order.add(key);
    } else {
      best[key] = _betterSide(current, prop);
    }
  }
  return [for (final key in order) best[key]!];
}

String _sideGroup(PropCardModel card) {
  final event = card.event?.id ?? card.side.eventId;
  return '$event|${card.player}|${card.market}|${card.line}';
}

ShownProp _betterSide(ShownProp a, ShownProp b) {
  final left = a.edge;
  final right = b.edge;
  if (left == null && right == null) return _overOrFirst(a, b);
  if (left == null) return b;
  if (right == null) return a;
  if ((left - right).abs() < 1e-6) return _overOrFirst(a, b);
  return left > right ? a : b;
}

ShownProp _overOrFirst(ShownProp a, ShownProp b) {
  if (a.card.lineSide == LineSide.over) return a;
  if (b.card.lineSide == LineSide.over) return b;
  return a;
}

/// A slip leg judged with the same chance the prop card used.
TicketLegInput ticketLegFor(ShownProp shown) {
  final card = shown.card;
  final quote = card.best;
  if (quote == null) {
    throw ArgumentError('${card.player} has no open price to add.');
  }
  final rate = preferredRate(shown.windows);
  return TicketLegInput(
    label: '${card.player} ${card.lineLabel}',
    eventId: card.event?.id ?? card.side.eventId,
    market: card.market,
    outcome: card.side.outcome,
    player: card.player,
    team: shown.windows?.team ?? '',
    point: card.line,
    decimal: quote.decimal,
    ourChance: shown.verdict.ourChance,
    otherDecimal: otherDecimalAtBook(card, shown.cards, quote.bookId),
    consensusFair: card.fairProbability,
    source: shown.usingProjection
        ? propProjectionSource
        : rate == null
        ? 'the recorded games'
        : shown.verdict.fairChance == null
        ? propEvenSource
        : propChanceSource,
    hits: rate?.hits,
    observed: rate?.observed,
  );
}

double? otherDecimalAtBook(
  PropCardModel card,
  List<PropCardModel> cards,
  String bookId,
) {
  final otherKey = card.otherSide?.key;
  if (otherKey == null) return null;
  for (final item in cards) {
    if (item.side.key != otherKey) continue;
    for (final row in item.bookRows) {
      if (row.quote.bookId == bookId) return row.quote.decimal;
    }
  }
  return null;
}

PropWindows propWindows(
  PlayerDirectory directory,
  PropCardModel card,
  DateTime now,
) {
  final event = card.event;
  // NFL box scores use game dates. A Sunday night kickoff can be Monday
  // in UTC; use the Eastern calendar and exclude the entire research day.
  final asOf = easternWall(
    event != null && event.startsAt.isBefore(now) ? event.startsAt : now,
  );
  final historyThrough = DateTime.utc(
    asOf.year,
    asOf.month,
    asOf.day,
  ).subtract(const Duration(days: 1));
  String? opponent;
  if (event != null) {
    final away = canonicalTeam(event.away);
    final home = canonicalTeam(event.home);
    final looked = directory.lookup(
      playerName: card.player,
      market: card.market,
      line: card.line,
      side: card.lineSide,
      through: historyThrough,
    );
    final team = looked.team;
    if (team != null && boxScoreTeam(team) == boxScoreTeam(away ?? '')) {
      opponent = home;
    } else if (team != null && boxScoreTeam(team) == boxScoreTeam(home ?? '')) {
      opponent = away;
    }
  }
  return directory.lookup(
    playerName: card.player,
    market: card.market,
    line: card.line,
    side: card.lineSide,
    opponent: opponent,
    through: historyThrough,
  );
}

String? opponentFor(PropCardModel card, PropWindows? windows) {
  final event = card.event;
  final team = windows?.team;
  if (event == null || team == null) return null;
  final away = canonicalTeam(event.away);
  final home = canonicalTeam(event.home);
  final club = boxScoreTeam(team);
  if (club == boxScoreTeam(away ?? '')) return home;
  if (club == boxScoreTeam(home ?? '')) return away;
  return null;
}

double? teamSpreadFor(
  PropCardModel card,
  PropWindows? windows,
  OddsBoard board,
) {
  final event = card.event;
  final team = windows?.team;
  if (event == null || team == null) return null;
  final home = readMarketLine(event, board.quotes).homeSpread;
  if (home == null) return null;
  final club = boxScoreTeam(team);
  if (club == boxScoreTeam(canonicalTeam(event.home) ?? '')) return home;
  if (club == boxScoreTeam(canonicalTeam(event.away) ?? '')) return -home;
  return null;
}

MatchupNote? matchupNote({
  required DefenseAllow? defense,
  required String? position,
  required LineSide side,
}) {
  if (defense == null || defense.teams < 2) return null;
  final pos = (position == null || position.trim().isEmpty)
      ? defense.statLabel
      : position.trim();
  final band = defenseBand(defense.rank, defense.teams);
  final tone = matchupTone(band, side);
  final phrase = matchupPhrase(band, side);
  return MatchupNote(
    '${clubNickname(defense.team)} ${ordinal(defense.rank)} vs $pos · $phrase',
    tone,
  );
}

/// Rank 1 allows the least. On a 32-team board, 1–10 is a tough front,
/// 11–22 is even, and 23–32 is a soft front.
enum DefenseBand { tough, even, soft }

DefenseBand defenseBand(int rank, int teams) {
  final size = teams < 2 ? 2 : teams;
  final toughMax = (size * 10 / 32).round().clamp(1, size);
  final softMin = (size * 23 / 32).round().clamp(1, size);
  if (rank <= toughMax) return DefenseBand.tough;
  if (rank >= softMin) return DefenseBand.soft;
  return DefenseBand.even;
}

/// The rank describes the defense. The side of the bet flips it:
/// an under against a soft front is a hard matchup for that bet.
MatchupTone matchupTone(DefenseBand band, LineSide side) {
  if (band == DefenseBand.even) return MatchupTone.even;
  final helpsOver = band == DefenseBand.soft;
  final helpsSide = side == LineSide.over ? helpsOver : !helpsOver;
  return helpsSide ? MatchupTone.favorable : MatchupTone.tough;
}

String matchupPhrase(DefenseBand band, LineSide side) {
  return switch ((band, side)) {
    (DefenseBand.even, _) => 'an even matchup',
    (DefenseBand.tough, LineSide.over) => 'a tough front for the over',
    (DefenseBand.tough, LineSide.under) =>
      'a tough front, which helps the under',
    (DefenseBand.soft, LineSide.over) => 'a soft front for the over',
    (DefenseBand.soft, LineSide.under) =>
      'a soft front, which works against the under',
  };
}

String ordinal(int number) {
  final mod100 = number.abs() % 100;
  if (mod100 >= 11 && mod100 <= 13) return '${number}th';
  return switch (number.abs() % 10) {
    1 => '${number}st',
    2 => '${number}nd',
    3 => '${number}rd',
    _ => '${number}th',
  };
}

String shortPropLine(PropCardModel card) {
  final side = card.lineSide == LineSide.over ? 'Over' : 'Under';
  final number = card.line.toStringAsFixed(1);
  final stat = switch (card.market) {
    'player_pass_yds' => 'pass yards',
    'player_pass_tds' => 'pass TD',
    'player_rush_yds' => 'rush yards',
    'player_rush_tds' => 'rush TD',
    'player_receptions' => 'receptions',
    'player_reception_yds' => 'rec. yards',
    'player_reception_tds' => 'rec. TD',
    _ => card.marketLabel.toLowerCase(),
  };
  return '$side $number $stat';
}

String priceBlurb(PropCardModel card) {
  final best = card.best;
  if (best == null || card.bookRows.isEmpty) return 'No open price';
  final count = card.bookRows.length;
  if (count == 1) return best.book;
  final tied = card.bookRows
      .where((row) => (row.quote.decimal - best.decimal).abs() < 0.0001)
      .length;
  if (tied > 1) return '${best.book} · tied best';
  return '${best.book} · best of $count';
}

String playerInitials(String name) {
  final parts = name
      .split(RegExp(r'\s+'))
      .where((part) => part.isNotEmpty)
      .toList();
  if (parts.isEmpty) return '?';
  String letter(String word) {
    final runes = word.runes;
    if (runes.isEmpty) return '';
    return String.fromCharCode(runes.first).toUpperCase();
  }

  if (parts.length == 1) return letter(parts.first);
  return '${letter(parts.first)}${letter(parts.last)}';
}

/// "BUF at KC · Sun Nov 15 · 1:00 PM". Missing pieces are left out.
String propMeta(ShownProp shown) {
  final windows = shown.windows;
  final event = shown.card.event;
  final bits = <String>[];
  final position = windows?.position ?? '';
  if (position.isNotEmpty) bits.add(position);
  if (event != null) {
    final away = canonicalTeam(event.away) ?? event.away;
    final home = canonicalTeam(event.home) ?? event.home;
    final team = windows?.team;
    if (team != null && team.isNotEmpty) {
      final club = boxScoreTeam(team);
      if (club == boxScoreTeam(away)) {
        bits.add('$away at $home');
      } else if (club == boxScoreTeam(home)) {
        bits.add('$home vs $away');
      } else {
        bits.add('$away at $home');
      }
    } else {
      bits.add('$away at $home');
    }
    bits.add(kickoffLabel(event.startsAt));
  }
  return bits.join(' · ');
}

String kickoffLabel(DateTime instant) => formatEastern(instant);

String slateTitle(Iterable<DateTime> kickoffs) {
  DateTime? earliest;
  for (final kick in kickoffs) {
    if (earliest == null || kick.isBefore(earliest)) earliest = kick;
  }
  if (earliest == null) return "Today's best prices";
  const days = [
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday',
    'Sunday',
  ];
  return "${days[easternWall(earliest).weekday - 1]}'s best prices";
}

String slateDate(Iterable<DateTime> kickoffs) {
  DateTime? earliest;
  for (final kick in kickoffs) {
    if (earliest == null || kick.isBefore(earliest)) earliest = kick;
  }
  if (earliest == null) return 'NFL';
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec',
  ];
  final wall = easternWall(earliest);
  return '${months[wall.month - 1]} ${wall.day} · NFL';
}

int compareByEdge(ShownProp a, ShownProp b) {
  final left = a.edge;
  final right = b.edge;
  if (left == null && right != null) return 1;
  if (left != null && right == null) return -1;
  if (left != null && right != null && left != right) {
    return right.compareTo(left);
  }
  final player = a.card.player.compareTo(b.card.player);
  if (player != 0) return player;
  return a.card.lineLabel.compareTo(b.card.lineLabel);
}

int compareByRecent(ShownProp a, ShownProp b) {
  double? rate(ShownProp prop) =>
      prop.windows?.last5?.clearRate ?? prop.windows?.last10?.clearRate;
  final left = rate(a);
  final right = rate(b);
  if (left == null && right != null) return 1;
  if (left != null && right == null) return -1;
  if (left != null && right != null && left != right) {
    return right.compareTo(left);
  }
  return compareByEdge(a, b);
}

String hitCount(HitRate? rate) {
  if (rate == null || rate.observed == 0) return '—';
  return '${rate.hits}/${rate.observed}';
}
