/** A book still on a number a sharp reference has left. A comparison, not a pick. */

export const LINE_MOVE = 0.5;
export const PROB_MOVE = 0.03;
const MIN_CONSENSUS = 3;
const FRESH_HOURS = 3;
const SHARP = new Set(['pinnacle', 'kalshi']);
const NICKNAMES = {
  cardinals: 'ARI', falcons: 'ATL', ravens: 'BAL', bills: 'BUF', panthers: 'CAR',
  bears: 'CHI', bengals: 'CIN', browns: 'CLE', cowboys: 'DAL', broncos: 'DEN',
  lions: 'DET', packers: 'GB', texans: 'HOU', colts: 'IND', jaguars: 'JAX',
  chiefs: 'KC', raiders: 'LV', chargers: 'LAC', rams: 'LAR', dolphins: 'MIA',
  vikings: 'MIN', patriots: 'NE', saints: 'NO', giants: 'NYG', jets: 'NYJ',
  eagles: 'PHI', steelers: 'PIT', '49ers': 'SF', seahawks: 'SEA', buccaneers: 'TB',
  titans: 'TEN', commanders: 'WAS', pats: 'NE', niners: 'SF', bucs: 'TB', jags: 'JAX',
};
const BOOK_NAMES = {
  fanduel: 'FanDuel', bovada: 'Bovada', betrivers: 'BetRivers', draftkings: 'DraftKings',
  betmgm: 'BetMGM', pinnacle: 'Pinnacle', kalshi: 'Kalshi', ballybet: 'Bally Bet',
  hardrockbet: 'Hard Rock', espnbet: 'ESPN Bet', fliff: 'Fliff',
};
const MARKET_LABELS = {
  spreads: 'spread', totals: 'total', h2h: 'moneyline',
  player_pass_yds: 'passing yards', player_rush_yds: 'rushing yards',
  player_reception_yds: 'receiving yards', player_receptions: 'receptions',
};

function bookName(book) {
  return BOOK_NAMES[book] || book;
}
function threshold(market) {
  return market === 'h2h' ? PROB_MOVE : LINE_MOVE;
}
function same(a, b, market) {
  return Math.abs(a - b) < (market === 'h2h' ? 1e-4 : 1e-6);
}
function moved(old, next, market) {
  return Math.abs(next - old) + 1e-12 >= threshold(market);
}
function usable(market) {
  return market === 'spreads' || market === 'totals' || market === 'h2h' || String(market || '').startsWith('player_');
}
function atMs(value) {
  const parsed = Date.parse(value || '');
  return Number.isFinite(parsed) ? parsed : null;
}
function noVig(first, second) {
  if (!(first > 1) || !(second > 1)) return null;
  const a = 1 / first;
  const b = 1 / second;
  return a / (a + b);
}
function sideOf(row) {
  const outcome = String(row.outcome || '').trim();
  const lowered = outcome.toLowerCase();
  if (lowered === 'over' || lowered === 'under') return lowered;
  if (outcome === row.home) return 'home';
  if (outcome === row.away) return 'away';
  return null;
}
function gameOf(row) {
  return [row.away || '', row.home || '', String(row.kickoff || '').slice(0, 16)];
}
function numberOf(market, sides) {
  if (market === 'h2h') {
    if (!sides.home || !sides.away) return null;
    return noVig(sides.home.decimal, sides.away.decimal);
  }
  if (market === 'spreads') {
    if (sides.home && Number.isFinite(sides.home.line)) return Number(sides.home.line);
    if (sides.away && Number.isFinite(sides.away.line)) return -Number(sides.away.line);
    return null;
  }
  for (const side of ['over', 'under']) {
    if (sides[side] && Number.isFinite(sides[side].line)) return Number(sides[side].line);
  }
  return null;
}
function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

export function buildSeries(rows) {
  const buckets = new Map();
  for (const row of rows || []) {
    const side = sideOf(row);
    if (!side || !usable(row.market) || !row.book || !row.at || !(row.decimal > 1)) continue;
    const game = gameOf(row);
    if (!game[0] || !game[1]) continue;
    const key = JSON.stringify([game, row.market, row.player || '', row.book]);
    if (!buckets.has(key)) buckets.set(key, new Map());
    const times = buckets.get(key);
    if (!times.has(row.at)) times.set(row.at, {});
    times.get(row.at)[side] = row;
  }
  const series = new Map();
  for (const [key, times] of buckets) {
    const market = JSON.parse(key)[1];
    const points = [...times.keys()].sort((a, b) => atMs(a) - atMs(b)).flatMap((at) => {
      const number = numberOf(market, times.get(at));
      return number == null ? [] : [{at, number, sides: times.get(at)}];
    });
    if (points.length) series.set(key, points);
  }
  return series;
}

function latest(points, at) {
  const cutoff = atMs(at);
  if (cutoff == null) return null;
  let found = null;
  for (const point of points) {
    const parsed = atMs(point.at);
    if (parsed != null && parsed <= cutoff) found = point;
  }
  return found;
}

function moves(points, market) {
  if (points.length < 2) return [];
  const found = [];
  let base = points[0];
  for (const point of points.slice(1)) {
    if (moved(base.number, point.number, market)) {
      found.push({at: point.at, old: base.number, new: point.number});
      base = point;
    }
  }
  return found;
}

function keyParts(key) {
  return JSON.parse(key);
}

function consensus(series, game, market, player, skip) {
  const books = [...series.keys()].filter((key) => {
    const [g, m, p, book] = keyParts(key);
    return g[0] === game[0] && g[1] === game[1] && g[2] === game[2] && m === market && p === player && !SHARP.has(book) && book !== skip;
  });
  const times = [...new Set(books.flatMap((key) => series.get(key).map((point) => point.at)))].sort((a, b) => atMs(a) - atMs(b));
  const points = [];
  for (const at of times) {
    const numbers = [];
    for (const key of books) {
      const point = latest(series.get(key), at);
      if (point) numbers.push(point.number);
    }
    if (numbers.length >= MIN_CONSENSUS) points.push({at, number: median(numbers), sides: {}});
  }
  return points;
}

function referenceSeries(series, game, market, player, book) {
  const found = [];
  for (const name of SHARP) {
    const points = series.get(JSON.stringify([game, market, player, name]));
    if (points) found.push([name, points]);
  }
  const other = consensus(series, game, market, player, book);
  if (other.length) found.push(['consensus', other]);
  return found;
}

function lagOf(bookPoints, refPoints, market) {
  if (!bookPoints.length || !refPoints.length) return null;
  const current = bookPoints[bookPoints.length - 1].number;
  const newest = refPoints[refPoints.length - 1];
  if (!moved(current, newest.number, market)) return null;
  const agreed = refPoints.filter((point) => same(point.number, current, market));
  if (!agreed.length) return null;
  const after = atMs(agreed[agreed.length - 1].at);
  const later = refPoints.filter((point) => atMs(point.at) > after && moved(current, point.number, market));
  if (!later.length) return null;
  return {at: later[0].at, old: current, new: newest.number};
}

function fresh(bookPoints, newest) {
  const last = atMs(bookPoints[bookPoints.length - 1]?.at);
  const latestAt = atMs(newest);
  if (last == null || latestAt == null) return false;
  return (latestAt - last) / 3600000 <= FRESH_HOURS;
}

function betOf(point, market, direction) {
  const side = market === 'h2h' ? (direction > 0 ? 'home' : 'away') : market === 'spreads' ? (direction < 0 ? 'home' : 'away') : (direction > 0 ? 'over' : 'under');
  const row = point.sides[side];
  if (!row || !(row.decimal > 1)) return null;
  return {market, side, outcome: row.outcome, line: row.line, book: row.book, decimal: row.decimal, priceAt: row.at, player: row.player || ''};
}

export function analyze(rows, now) {
  const series = buildSeries(rows);
  const nowMs = now instanceof Date ? now.getTime() : atMs(now);
  const newest = new Map();
  for (const [key, points] of series) {
    const [game, market] = keyParts(key);
    const id = JSON.stringify([game, market]);
    if (!newest.has(id) || points[points.length - 1].at > newest.get(id)) newest.set(id, points[points.length - 1].at);
  }
  const hours = new Map();
  const still = new Map();
  const add = (map, key, value) => {
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(value);
  };
  for (const [key, points] of series) {
    const [game, market, player, book] = keyParts(key);
    if (SHARP.has(book)) continue;
    for (const [name, ref] of referenceSeries(series, game, market, player, book)) {
      for (const move of moves(ref, market)) {
        const before = latest(points, move.at);
        if (!before || !same(before.number, move.old, market)) continue;
        let followed = null;
        let left = false;
        const direction = move.new - move.old;
        for (const point of points) {
          if (!(atMs(point.at) > atMs(move.at))) continue;
          if (same(point.number, move.old, market)) continue;
          left = true;
          if ((point.number - move.old) * direction > 0) {
            const start = atMs(move.at);
            const end = atMs(point.at);
            if (start != null && end != null) followed = (end - start) / 3600000;
          }
          break;
        }
        const id = JSON.stringify([book, market, name]);
        if (followed != null) add(hours, id, followed);
        else if (!left) still.set(id, (still.get(id) || 0) + 1);
      }
    }
  }
  const follow = [...new Set([...hours.keys(), ...still.keys()])].sort().map((id) => {
    const [book, market, reference] = JSON.parse(id);
    const samples = hours.get(id) || [];
    const ordered = [...samples].sort((a, b) => a - b);
    const mid = Math.floor(ordered.length / 2);
    return {
      book, market, reference,
      moves: samples.length + (still.get(id) || 0),
      medianHours: ordered.length ? Math.round((ordered.length % 2 ? ordered[mid] : (ordered[mid - 1] + ordered[mid]) / 2) * 100) / 100 : null,
      stillOpen: still.get(id) || 0,
    };
  });
  const current = [];
  for (const [key, points] of series) {
    const [game, market, player, book] = keyParts(key);
    if (SHARP.has(book)) continue;
    const kickoff = atMs(game[2]);
    if (kickoff == null || kickoff <= nowMs || !fresh(points, newest.get(JSON.stringify([game, market])))) continue;
    let chosen = null;
    for (const [name, ref] of referenceSeries(series, game, market, player, book)) {
      const lag = lagOf(points, ref, market);
      if (lag) { chosen = [name, lag]; break; }
    }
    if (!chosen) continue;
    const [name, lag] = chosen;
    const sides = points[points.length - 1].sides;
    const sample = sides[Object.keys(sides)[0]];
    const row = {
      away: game[0], home: game[1], kickoff: sample?.kickoff || game[2],
      market, player, book, reference: name, old: lag.old, new: lag.new, movedAt: lag.at, angle: 'slow-book',
    };
    const bet = betOf(points[points.length - 1], market, lag.new - lag.old);
    if (bet) row.bet = bet;
    current.push(row);
  }
  current.sort((a, b) => String(a.kickoff).localeCompare(String(b.kickoff)) || a.market.localeCompare(b.market) || a.book.localeCompare(b.book));
  const kalshi = [...series.keys()].some((key) => keyParts(key)[3] === 'kalshi') ? 'saved' : 'unavailable';
  return {follow, current, kalshi};
}

function fmt(market, value) {
  return market === 'h2h' ? `${(value * 100).toFixed(1)}%` : Number(value).toFixed(1);
}

export function flagSentence(flag, now) {
  let subject = MARKET_LABELS[flag.market] || flag.market;
  if (flag.player) subject = `${flag.player} ${subject}`;
  const who = flag.reference === 'pinnacle' ? 'Pinnacle' : flag.reference === 'kalshi' ? 'Kalshi' : 'The other books';
  let movedText = `${who} moved to ${fmt(flag.market, flag.new)}`;
  const start = atMs(flag.movedAt);
  const end = now instanceof Date ? now.getTime() : atMs(now);
  if (start != null && end != null && end >= start) movedText += `, ${((end - start) / 3600000).toFixed(1)} hours ago`;
  return `This book hasn't moved yet: ${bookName(flag.book)} is still at ${fmt(flag.market, flag.old)} on the ${subject} (${flag.away} at ${flag.home}). ${movedText}.`;
}

const UPPERCASE_CODES = new Set(['WAS', 'MIN', 'TEN', 'CAR', 'SEA', 'DEN', 'IND', 'ARI', 'PIT']);
const TEAM_CODES = new Set([...Object.values(NICKNAMES), 'LA']);
const teamCode = (code) => code === 'LA' ? 'LAR' : code;

function teamPatterns() {
  return [
    ...Object.entries(NICKNAMES).map(([name, code]) => [name, code, 'i']),
    ...[...TEAM_CODES].map(code => [code, teamCode(code), code.length === 2 || UPPERCASE_CODES.has(code) ? '' : 'i']),
  ];
}

const TEAM_PATTERNS = teamPatterns();

function codesIn(question) {
  return new Set(TEAM_PATTERNS
    .filter(([name, , mode]) => new RegExp(`\\b${name}\\b`, mode).test(question))
    .map(([, code]) => code));
}

export function asksSlow(question) {
  return /\b(slow|lag|lags|hasn't moved|has not moved|moved yet)\b/i.test(String(question || ''));
}

function sameGame(flag, home, away, kickoff) {
  if (teamCode(flag.home) !== teamCode(home) || teamCode(flag.away) !== teamCode(away)) return false;
  if (!flag.kickoff || !kickoff) return true;
  const flagTime = atMs(flag.kickoff), gameTime = atMs(kickoff);
  return flagTime != null && gameTime != null && Math.floor(flagTime / 60000) === Math.floor(gameTime / 60000);
}

function marketIn(question) {
  if (/\b(?:ml|money\s*line)\b/i.test(question)) return 'h2h';
  if (/\bspreads?\b/i.test(question)) return 'spreads';
  if (/\b(?:totals?|over|under)\b/i.test(question)) return 'totals';
  const handicap = '[+-]\\d+(?:\\.\\d+)?';
  if (TEAM_PATTERNS.some(([name, , mode]) =>
    new RegExp(`(?:\\b${name}\\s*${handicap}\\b|${handicap}\\s+${name}\\b)`, mode).test(question))) return 'spreads';
  return null;
}

const personWords = (name) => String(name || '').toLowerCase().replace(/['’]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();

function playersIn(question, names) {
  const words = ` ${personWords(question)} `;
  const known = [...new Set(names.map(personWords).filter(Boolean))];
  const full = known.filter(name => words.includes(` ${name} `));
  return new Set(known.filter(name => {
    if (full.includes(name)) return true;
    const surname = name.split(' ').at(-1);
    return surname.length >= 4 && !codesIn(surname).size &&
      words.includes(` ${surname} `) && !full.some(fullName => fullName.split(' ').includes(surname)) &&
      known.filter(other => other.split(' ').at(-1) === surname).length === 1;
  }));
}

export function recordSentence(summary) {
  const clv = summary?.clv || {};
  if (!Number.isFinite(clv.n)) return 'Slow-book closing-line record: unavailable.';
  const gate = '200 scored bets, with the low end of the range above zero, are needed before this is a signal.';
  if (clv.n <= 0 || typeof clv.mean !== 'number') return `Slow-book closing-line record: ${clv.n} scored bets. ${gate}`;
  const pct = (value) => `${value >= 0 ? '+' : ''}${(value * 100).toFixed(1)}%`;
  const span = typeof clv.low === 'number' && typeof clv.high === 'number' ? ` (90% range ${pct(clv.low)} to ${pct(clv.high)})` : '';
  const cleared = summary?.passes === true ? ' The closing-line record has cleared the 200-bet bar.' : ` ${gate}`;
  return `Slow-book closing-line record: ${clv.n} scored bets, average closing-line value ${pct(clv.mean)}${span}.${cleared}`;
}

export function slowBookText(flags, question, summary, now, home = null, away = null, kickoff = null, playerNames = []) {
  flags = flags || [];
  question = String(question || '');
  const explicit = asksSlow(question);
  const codes = codesIn(question);
  const players = playersIn(question, [...playerNames, ...flags.map(flag => flag.player)]);
  const market = players.size ? null : marketIn(question);
  const matched = flags.filter(flag => {
    const player = players.has(personWords(flag.player));
    if (players.size && !player || market && flag.market !== market) return false;
    if (home && away) return sameGame(flag, home, away, kickoff);
    return player || codes.has(teamCode(flag.home)) || codes.has(teamCode(flag.away)) ||
      (explicit && !codes.size && !players.size);
  });
  if (!matched.length) {
    if (!explicit) return null;
    return `This book hasn't moved yet: unavailable. This is a comparison, not a pick. ${recordSentence(summary)}`;
  }
  const shown = matched.slice(0, 4);
  const extra = matched.length > 4 ? ` ${matched.length - 4} more are not listed.` : '';
  return `${shown.map((flag) => flagSentence(flag, now)).join(' ')}${extra} This is a comparison, not a pick. ${recordSentence(summary)}`;
}
