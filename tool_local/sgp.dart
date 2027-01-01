import 'dart:convert';
import 'dart:io';
import 'package:odds_edge/domain/player_stats.dart';
import 'package:odds_edge/domain/matchup.dart';
import 'package:odds_edge/domain/hit_rate.dart';
import 'package:odds_edge/domain/prop_history.dart';
import 'package:odds_edge/domain/prop_projection.dart';

String nv(String t) => const {'LAR': 'LA', 'WSH': 'WAS', 'JAC': 'JAX'}[t] ?? t;

void main() {
  final stats = PlayerStatsDataset.fromJson(
      jsonDecode(File('assets/nfl-player-stats.json').readAsStringSync()));
  final matchup = MatchupContext.fromJson(
      jsonDecode(File('assets/nfl-matchup.json').readAsStringSync()));
  final index = usageIndexFor(stats.rows, matchup: matchup);
  final board = jsonDecode(File('work/board.json').readAsStringSync());
  final inj = jsonDecode(File('/workspace/odds-edge-29154bd/backend/data/injuries.json').readAsStringSync());
  final outs = <String, List<({String name, String position})>>{};
  for (final e in inj['report']['entries']) {
    final s = e['status'];
    if (s == 'Out' || s == 'Doubtful' || s == 'Injured Reserve') {
      (outs[nv(e['team'])] ??= []).add((name: e['player'] as String, position: (e['position'] ?? '') as String));
    }
  }
  final games = {for (final g in board['games']) g['id']: g};
  final out = [];
  for (final p in board['props']) {
    final g = games[p['game']];
    String? id = index.onlyId(p['name']) ?? index.onlyId((p['name'] as String).replaceAll(RegExp(r' (Sr\.|Jr\.|II|III|IV)$'), ''));
    if (id == null) {
      final ids = index.idsByName[normalizePropName((p['name'] as String).replaceAll(RegExp(r' (Sr\.|Jr\.|II|III|IV)$'), ''))];
      if (ids != null) {
        final c = [for (final i in ids) if (index.byPlayer[i]!.last.season == 2026) i];
        if (c.length == 1) id = c.single;
      }
    }
    if (id == null) { stderr.writeln('no id ${p['name']}'); continue; }
    final team = nv(p['espnTeam'] as String);
    final home = nv(g['home']), away = nv(g['away']);
    String? opp;
    double? spr;
    final hs = (g['spread'] as num).toDouble();
    if (team == home) { opp = away; spr = hs; } else if (team == away) { opp = home; spr = -hs; }
    if (opp == null) { stderr.writeln('team mismatch ${p['name']} $team'); continue; }
    for (final side in LineSide.values) {
      final pr = projectProp(index: index, playerId: id, metric: p['metric'], line: (p['line'] as num).toDouble(),
          side: side, beforeSeason: 10000, beforeWeek: 1, team: team, opponent: opp,
          teamSpread: spr, total: (g['total'] as num).toDouble(), market: 0.5,
          teammateOuts: [for (final o in outs[team] ?? const <({String name, String position})>[]) if (o.name != p['name']) o]);
      if (pr == null) continue;
      out.add({...p, 'nflTeam': team, 'opp': opp, 'side': side.name, 'mean': pr.mean, 'sd': pr.sd,
        'raw': pr.rawChance, 'chance': pr.chance, 'capped': pr.capped, 'games': pr.games,
        'factors': [for (final f in pr.factors) '${f.label}: ${f.detail} (${f.delta.toStringAsFixed(1)})']});
    }
  }
  File('work/proj.json').writeAsStringSync(const JsonEncoder.withIndent(' ').convert(out));
  stdout.writeln('rows ${out.length}');
}
