"""Player efficiency from free play-by-play, shrunk and lineup-weighted.

Every rate uses only earlier weeks. A short sample is pulled toward the
league rate from those earlier weeks. There is no typed-in league average.
A player with no earlier plays stays unavailable. An out player is dropped
from the projected lineup and the remaining weights are rescaled.
"""

from __future__ import annotations

from nfl_model_v2 import INJURY_TEAM_CAP, injury_points, names_match, norm_name

# Plays mixed in from the earlier league rate. The quarterback figure matches
# the prior already used by Coach's Line. The others were set with it, not fit
# on 2025 or 2026.
PRIOR_COUNTS = {
    "qb_epa": 200.0,
    "qb_anya": 200.0,
    "qb_success": 200.0,
    "rush_success": 80.0,
    "recv_ypt": 40.0,
}
LEAGUE_MIN = 100.0
WINDOW = 4
RUSH_POSITIONS = {"RB", "HB", "FB"}
RECEIVE_POSITIONS = {"WR", "TE"}


def shrink(total: float, count: float, prior_mean: float, prior_count: float) -> float | None:
    """Pull ``total / count`` toward ``prior_mean``. A non-positive count is unavailable."""
    if count <= 0 or prior_count <= 0:
        return None
    return (float(total) + float(prior_mean) * float(prior_count)) / (float(count) + float(prior_count))


class EfficiencyBook:
    """Running totals. Call the readers first, then ``observe`` for that week."""

    def __init__(self):
        self.sums: dict[str, dict[str, float]] = {}
        self.counts: dict[str, dict[str, float]] = {}
        self.names: dict[str, str] = {}
        self.by_name: dict[tuple[str, str], str] = {}
        self.league_sum = {metric: 0.0 for metric in PRIOR_COUNTS}
        self.league_n = {metric: 0.0 for metric in PRIOR_COUNTS}
        self.recent: dict[str, list] = {}
        self.snap_hist: dict[tuple[str, str], list] = {}
        self.snap_pos: dict[tuple[str, str], str] = {}
        self.team_players: dict[str, list] = {}
        self.team_snaps: dict[str, list] = {}
        self.last_qb: dict[str, str] = {}
        self.primary_sum = 0.0
        self.primary_n = 0.0
        self.share_sum = 0.0
        self.share_n = 0.0

    def shrunk(self, player_id: str, metric: str) -> float | None:
        if self.league_n.get(metric, 0.0) < LEAGUE_MIN:
            return None
        count = self.counts.get(player_id, {}).get(metric, 0.0)
        if count <= 0:
            return None
        prior = self.league_sum[metric] / self.league_n[metric]
        return shrink(self.sums[player_id][metric], count, prior, PRIOR_COUNTS[metric])

    def observe(self, bundle: dict, snaps: list[dict]) -> None:
        """Fold one finished team-game into the book. Do this after the features are read."""
        team = bundle["team"]
        quarterbacks = []
        rushers = []
        receivers = []
        team_targets = 0.0
        for player in bundle.get("players") or []:
            player_id = str(player.get("id") or "")
            if not player_id:
                continue
            name = str(player.get("name") or "")
            if name:
                self.names[player_id] = name
                pair = (team, norm_name(name))
                if pair not in self.by_name:
                    self.team_players.setdefault(team, []).append((pair[1], player_id))
                self.by_name[pair] = player_id
            self._add(player_id, "qb_epa", player.get("qb_epa"), player.get("qb_dropbacks"))
            self._add(player_id, "qb_success", player.get("qb_success"), player.get("qb_dropbacks"))
            self._add(player_id, "qb_anya", player.get("qb_anya_num"), player.get("qb_anya_den"))
            self._add(player_id, "rush_success", player.get("rush_success"), player.get("rush_att"))
            self._add(player_id, "recv_ypt", player.get("rec_yards"), player.get("targets"))
            dropbacks = float(player.get("qb_dropbacks") or 0.0)
            carries = float(player.get("rush_att") or 0.0)
            targets = float(player.get("targets") or 0.0)
            if dropbacks > 0:
                quarterbacks.append((player_id, dropbacks))
            if carries > 0:
                rushers.append((player_id, carries))
            if targets > 0:
                receivers.append((player_id, targets))
                team_targets += targets
        if quarterbacks:
            self.last_qb[team] = max(quarterbacks, key=lambda item: item[1])[0]
        self.recent.setdefault(team, []).append(
            {"qb": quarterbacks, "rush": rushers, "recv": receivers, "team_targets": team_targets}
        )
        for snap in snaps:
            key = norm_name(str(snap.get("name") or ""))
            if not key:
                continue
            share = snap.get("share")
            try:
                share = float(share)
            except (TypeError, ValueError):
                continue
            if share <= 0:
                continue
            snap_key = (key, team)
            if snap_key not in self.snap_hist:
                self.team_snaps.setdefault(team, []).append(key)
            self.snap_hist.setdefault(snap_key, []).append(min(share, 1.0))
            if snap.get("position"):
                self.snap_pos[(key, team)] = str(snap["position"])
        if team_targets > 0 and receivers:
            primary = max(amount for _, amount in receivers)
            self.primary_sum += primary / team_targets
            self.primary_n += 1.0
            for _, amount in receivers:
                self.share_sum += amount / team_targets
                self.share_n += 1.0

    def team_rate(self, team: str, outs: dict | None, kind: str, metric: str, positions: set[str] | None = None) -> float | None:
        weights = None
        if positions:
            weights = self._snap_weights(team, outs, positions)
        if not weights:
            weights = self._usage_weights(team, outs, kind)
        if not weights:
            return None
        parts = []
        for player_id, share in weights:
            value = self.shrunk(player_id, metric)
            if value is None:
                continue
            parts.append((share, value))
        denom = sum(share for share, _ in parts)
        if denom <= 0:
            return None
        return sum(share * value for share, value in parts) / denom

    def primary_target_share(self, team: str, outs: dict | None) -> float | None:
        games = self.recent.get(team, [])[-WINDOW:]
        targets: dict[str, float] = {}
        team_targets = 0.0
        for game in games:
            team_targets += float(game["team_targets"])
            for player_id, amount in game["recv"]:
                if amount <= 0 or self._is_out(player_id, outs):
                    continue
                targets[player_id] = targets.get(player_id, 0.0) + float(amount)
        if team_targets <= 0 or not targets or self.primary_n < LEAGUE_MIN:
            return None
        player_id = max(targets, key=targets.get)
        own = targets[player_id]
        share = own / team_targets
        prior = self.primary_sum / self.primary_n
        return shrink(share * own, own, prior, PRIOR_COUNTS["recv_ypt"])

    def player_target_share(self, team: str, player_id: str) -> float | None:
        games = self.recent.get(team, [])[-WINDOW:]
        own = 0.0
        team_targets = 0.0
        for game in games:
            team_targets += float(game["team_targets"])
            for ident, amount in game["recv"]:
                if ident == player_id:
                    own += float(amount)
        if own <= 0 or team_targets <= 0 or self.share_n < LEAGUE_MIN:
            return None
        share = own / team_targets
        prior = self.share_sum / self.share_n
        return shrink(share * own, own, prior, PRIOR_COUNTS["recv_ypt"])

    def injury_points_for(self, team: str, outs: list | None) -> float | None:
        """None when the injury report itself is missing. An empty report is zero."""
        if outs is None:
            return None
        total = 0.0
        seen: set[str] = set()
        for out in outs:
            if out.get("team") != team:
                continue
            key = norm_name(str(out.get("name") or ""))
            if not key or key in seen:
                continue
            seen.add(key)
            shares = self.snap_hist.get((key, team), [])
            share = sum(shares[-8:]) / len(shares[-8:]) if shares else 0.0
            position = str(out.get("position") or self.snap_pos.get((key, team), ""))
            total += injury_points(position, share)
        return float(min(INJURY_TEAM_CAP, total))

    def quarterback_out(self, team: str, outs: list | None) -> float | None:
        """1 when the prior starter is out, 0 when he is not, None when unknown."""
        if outs is None:
            return None
        player_id = self.last_qb.get(team)
        if not player_id:
            return None
        ident_outs = {str(out.get("id") or "") for out in outs if out.get("team") == team}
        if player_id in ident_outs:
            return 1.0
        name = norm_name(self.names.get(player_id, ""))
        if name and name in {norm_name(str(out.get("name") or "")) for out in outs if out.get("team") == team}:
            return 1.0
        return 0.0

    def _add(self, player_id: str, metric: str, total, count) -> None:
        try:
            total_value = float(total)
            count_value = float(count)
        except (TypeError, ValueError):
            return
        if count_value <= 0:
            return
        self.sums.setdefault(player_id, {})
        self.counts.setdefault(player_id, {})
        self.sums[player_id][metric] = self.sums[player_id].get(metric, 0.0) + total_value
        self.counts[player_id][metric] = self.counts[player_id].get(metric, 0.0) + count_value
        self.league_sum[metric] += total_value
        self.league_n[metric] += count_value

    def _player_id_for_snap(self, team: str, snap_name: str) -> str | None:
        """Snap counts use a full name. Play-by-play uses an initial. Either can match."""
        direct = self.by_name.get((team, snap_name))
        if direct:
            return direct
        for _name, player_id in self.team_players.get(team, ()):
            if names_match(snap_name, self.names.get(player_id, "")):
                return player_id
        return None

    def _is_out(self, player_id: str, outs: dict | None) -> bool:
        if not outs:
            return False
        if player_id in outs.get("ids", ()):
            return True
        name = norm_name(self.names.get(player_id, ""))
        return bool(name) and name in outs.get("names", ())

    def _usage_weights(self, team: str, outs: dict | None, kind: str):
        totals: dict[str, float] = {}
        for game in self.recent.get(team, [])[-WINDOW:]:
            for player_id, amount in game[kind]:
                if amount <= 0 or self._is_out(player_id, outs):
                    continue
                totals[player_id] = totals.get(player_id, 0.0) + float(amount)
        total = sum(totals.values())
        if total <= 0:
            return None
        return [(player_id, amount / total) for player_id, amount in totals.items()]

    def _snap_weights(self, team: str, outs: dict | None, positions: set[str]):
        totals: dict[str, float] = {}
        for name in self.team_snaps.get(team, ()):
            shares = self.snap_hist.get((name, team), [])
            if self.snap_pos.get((name, team), "") not in positions:
                continue
            player_id = self._player_id_for_snap(team, name)
            if not player_id or self._is_out(player_id, outs):
                continue
            recent = shares[-WINDOW:]
            if not recent:
                continue
            totals[player_id] = sum(recent) / len(recent)
        total = sum(totals.values())
        if total <= 0:
            return None
        return [(player_id, amount / total) for player_id, amount in totals.items()]


def out_index(outs: list | None) -> dict | None:
    """None means the report is missing. An empty list is a real empty report."""
    if outs is None:
        return None
    return {
        "ids": {str(out.get("id") or "") for out in outs if out.get("id")},
        "names": {norm_name(str(out.get("name") or "")) for out in outs if out.get("name")},
    }


def side_rates(book: EfficiencyBook, team: str, outs: list | None) -> dict:
    """A missing injury report makes the lineup unknown, so the rates stay unavailable."""
    injury = book.injury_points_for(team, outs)
    quarterback = book.quarterback_out(team, outs)
    if outs is None:
        return {
            "qb_epa": None,
            "qb_anya": None,
            "qb_success": None,
            "rush_success": None,
            "recv_ypt": None,
            "recv_target_share": None,
            "injury": injury,
            "qb_out": quarterback,
        }
    indexed = out_index(outs)
    return {
        "qb_epa": book.team_rate(team, indexed, "qb", "qb_epa"),
        "qb_anya": book.team_rate(team, indexed, "qb", "qb_anya"),
        "qb_success": book.team_rate(team, indexed, "qb", "qb_success"),
        "rush_success": book.team_rate(team, indexed, "rush", "rush_success", RUSH_POSITIONS),
        "recv_ypt": book.team_rate(team, indexed, "recv", "recv_ypt", RECEIVE_POSITIONS),
        "recv_target_share": book.primary_target_share(team, indexed),
        "injury": injury,
        "qb_out": quarterback,
    }


def difference(home, away):
    if home is None or away is None:
        return None
    return float(home) - float(away)
