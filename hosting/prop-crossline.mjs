/** Compare a saved prop price with books that post a different line.
 *
 * Yards, attempts and completions use a normal curve. Receptions and passing
 * touchdowns use a Poisson curve. A book with one yards price can use the
 * spread measured on another book's ladder for that same player. A missing
 * ladder stays unavailable. Books whose main lines differ by a yard or two are still compared: each book's
 * two-sided price is read on that curve, at the asked line or at the book's own line. Three books on the exact
 * same number are not required. Same-line prices with 3 books stay on prop-consensus. This is a comparison, not a pick.
 */
export const MIN_BOOKS = 3;
export const MIN_EDGE = 0.03;
export const MIN_FAIR = 0.10;
export const MAX_FAIR = 0.90;
const EVEN = 1.909091;
const MAX_RESIDUAL = 0.08;
const EXTRAPOLATE_SIGMAS = 1.5;
const NORMAL = new Set([
  'player_pass_yds', 'player_rush_yds', 'player_reception_yds',
  'player_pass_attempts', 'player_pass_completions', 'player_kicking_points',
  'player_rush_attempts', 'player_longest_reception', 'player_longest_rush',
]);
const POISSON = new Set(['player_pass_tds', 'player_receptions', 'player_field_goals', 'player_tackles_assists']);
const SIGMA = {
  player_pass_yds: [10, 160], player_rush_yds: [4, 90], player_reception_yds: [4, 90],
  player_pass_attempts: [1.5, 25], player_pass_completions: [1.5, 22],
  player_kicking_points: [0.8, 8],
  player_rush_attempts: [1.5, 30], player_longest_reception: [4, 90], player_longest_rush: [4, 90],
};
const LAMBDA = {player_pass_tds: [0.05, 6], player_receptions: [0.2, 15], player_field_goals: [0.2, 6], player_tackles_assists: [0.5, 20]};
const BOOK_NAMES = {
  fanduel: 'FanDuel', bovada: 'Bovada', betrivers: 'BetRivers',
  draftkings: 'DraftKings', betmgm: 'BetMGM', pinnacle: 'Pinnacle',
};

function erf(value) {
  const sign = value < 0 ? -1 : 1;
  const x = Math.abs(value);
  const t = 1 / (1 + 0.3275911 * x);
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return sign * y;
}
export function normCdf(z) {
  return 0.5 * (1 + erf(z / Math.sqrt(2)));
}
export function normPpf(p) {
  if (!(p > 0) || !(p < 1)) return null;
  let lo = -12, hi = 12;
  for (let i = 0; i < 60; i += 1) {
    const mid = (lo + hi) / 2;
    if (normCdf(mid) < p) lo = mid;
    else hi = mid;
  }
  return (lo + hi) / 2;
}
export function normalOver(line, mu, sigma) {
  if (!(sigma > 0)) return null;
  return 1 - normCdf((line - mu) / sigma);
}
export function poissonOver(line, lam) {
  if (!(lam > 0)) return null;
  const k = Math.floor(line) + 1;
  if (k <= 0) return 1;
  let term = Math.exp(-lam);
  let total = term;
  for (let i = 1; i < k; i += 1) {
    term *= lam / i;
    total += term;
    if (total >= 1) return 0;
  }
  return Math.max(0, 1 - Math.min(1, total));
}
function averagePoints(points) {
  const buckets = new Map();
  for (const [line, chance] of points) {
    if (!Number.isFinite(line) || !(chance > 0) || !(chance < 1)) continue;
    const key = Math.round(line * 10000) / 10000;
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(chance);
  }
  return [...buckets.entries()]
    .map(([line, chances]) => [line, chances.reduce((sum, item) => sum + item, 0) / chances.length])
    .sort((a, b) => a[0] - b[0]);
}
export function fitNormal(points, market) {
  const unique = averagePoints(points).filter(([, chance]) => chance > 0.02 && chance < 0.98);
  const band = SIGMA[market];
  if (unique.length < 2 || !band) return null;
  const zs = [];
  for (const [line, chance] of unique) {
    const z = normPpf(1 - chance);
    if (z == null) return null;
    zs.push([line, z]);
  }
  const meanX = zs.reduce((sum, [line]) => sum + line, 0) / zs.length;
  const meanZ = zs.reduce((sum, [, z]) => sum + z, 0) / zs.length;
  const varX = zs.reduce((sum, [line]) => sum + (line - meanX) ** 2, 0);
  if (varX < 1e-9) return null;
  const cov = zs.reduce((sum, [line, z]) => sum + (line - meanX) * (z - meanZ), 0);
  const slope = cov / varX;
  if (!(slope > 1e-6)) return null;
  const sigma = 1 / slope;
  const mu = meanX - meanZ / slope;
  if (sigma < band[0] || sigma > band[1]) return null;
  for (const [line, chance] of unique) {
    const pred = normalOver(line, mu, sigma);
    if (pred == null || Math.abs(pred - chance) > MAX_RESIDUAL) return null;
  }
  return [mu, sigma];
}
export function fitPoisson(points, market) {
  const unique = averagePoints(points).filter(([, chance]) => chance > 0.02 && chance < 0.98);
  const band = LAMBDA[market];
  if (!unique.length || !band) return null;
  let best = null;
  let bestErr = Infinity;
  let worst = Infinity;
  for (let step = 0; step <= 400; step += 1) {
    const lam = band[0] + (band[1] - band[0]) * step / 400;
    let err = 0;
    let gap = 0;
    for (const [line, chance] of unique) {
      const diff = Math.abs(poissonOver(line, lam) - chance);
      gap = Math.max(gap, diff);
      err += diff * diff;
    }
    if (err < bestErr) {
      best = lam;
      bestErr = err;
      worst = gap;
    }
  }
  return worst > MAX_RESIDUAL ? null : best;
}
function pinMu(line, chance, sigma) {
  if (!(sigma > 0) || !(chance > 0.02) || !(chance < 0.98)) return null;
  const z = normPpf(1 - chance);
  return z == null ? null : line - z * sigma;
}
function isotonicCurve(points) {
  const unique = averagePoints(points);
  if (unique.length < 2) return [];
  const blocks = unique.map(([line, chance]) => [chance, 1, line, line]);
  let index = 0;
  while (index < blocks.length - 1) {
    if (blocks[index][0] + 1e-12 < blocks[index + 1][0]) {
      const weight = blocks[index][1] + blocks[index + 1][1];
      const value = (blocks[index][0] * blocks[index][1] + blocks[index + 1][0] * blocks[index + 1][1]) / weight;
      blocks.splice(index, 2, [value, weight, blocks[index][2], blocks[index + 1][3]]);
      if (index) index -= 1;
    } else index += 1;
  }
  const curve = [];
  for (const [value, , left, right] of blocks) {
    for (const [line] of unique) {
      if (left - 1e-9 <= line && line <= right + 1e-9) curve.push([line, value]);
    }
  }
  return curve;
}
export function isotonicAt(points, line) {
  const curve = isotonicCurve(points);
  if (curve.length < 2 || line <= curve[0][0] + 1e-9 || line >= curve[curve.length - 1][0] - 1e-9) return null;
  for (let i = 0; i < curve.length - 1; i += 1) {
    const [left, leftP] = curve[i];
    const [right, rightP] = curve[i + 1];
    if (left <= line && line <= right && right > left) return leftP + ((line - left) / (right - left)) * (rightP - leftP);
  }
  return null;
}
function inWindow(points, line, sigma) {
  const lines = averagePoints(points).map(([posted]) => posted);
  if (!lines.length || !(sigma > 0)) return false;
  const pad = EXTRAPOLATE_SIGMAS * sigma;
  return Math.min(...lines) - pad <= line && line <= Math.max(...lines) + pad;
}
function estimateOver(market, points, line, curve) {
  for (const [posted, chance] of averagePoints(points)) {
    if (Math.abs(posted - line) < 1e-6) return chance;
  }
  if (curve?.[0] === 'normal') {
    const [mu, sigma] = curve[1];
    if (inWindow(points, line, sigma)) return normalOver(line, mu, sigma);
  } else if (curve?.[0] === 'poisson') {
    const [low, high] = market === 'player_pass_tds' || market === 'player_field_goals' ? [-0.5, 10] : [-0.5, 40];
    if (line >= low && line <= high) return poissonOver(line, curve[1]);
  }
  return isotonicAt(points, line);
}
function fitCurve(market, points, borrowSigma = null) {
  if (POISSON.has(market)) {
    const lam = fitPoisson(points, market);
    return lam == null ? null : ['poisson', lam];
  }
  if (!NORMAL.has(market)) return null;
  const fit = fitNormal(points, market);
  if (fit) return ['normal', fit];
  const unique = averagePoints(points).filter(([, chance]) => chance > 0.02 && chance < 0.98);
  if (borrowSigma && unique.length === 1) {
    const mu = pinMu(unique[0][0], unique[0][1], borrowSigma);
    if (mu != null) return ['normal', [mu, borrowSigma]];
  }
  return null;
}
function quoteNewer(next, prev) {
  const a = Date.parse(next || '');
  const b = Date.parse(prev || '');
  if (Number.isFinite(a) && Number.isFinite(b)) return a >= b;
  return String(next || '') >= String(prev || '');
}
function sideOf(outcome) {
  if (/^over$/i.test(String(outcome || ''))) return 'Over';
  if (/^under$/i.test(String(outcome || ''))) return 'Under';
  return '';
}
function identity(row) {
  const event = String(row?.eventId || '');
  let away = row?.away, home = row?.home;
  if (event.startsWith('nflverse:')) {
    const parts = event.split(':')[1]?.split('_') || [];
    if (parts.length >= 4 && parts[2] && parts[3]) {
      away = parts[2];
      home = parts[3];
    }
  }
  if (!away || !home) return null;
  if (away === 'LAR') away = 'LA';
  if (home === 'LAR') home = 'LA';
  return {event: event || `${away}|${home}|${String(row.kickoff || '').slice(0, 16)}`, away, home};
}
function ladders(observations) {
  const latest = new Map();
  for (const row of observations || []) {
    if (!row || (!NORMAL.has(row.market) && !POISSON.has(row.market)) || !(row.decimal > 1) || row.decimal > 100) continue;
    const line = Number(row.line);
    const side = sideOf(row.outcome);
    const who = identity(row);
    if (!Number.isFinite(line) || !side || !who || !row.book || !row.player) continue;
    const key = [who.event, row.book, row.market, row.player, side, Math.round(line * 10000) / 10000].join('|');
    const prev = latest.get(key);
    if (!prev || quoteNewer(row.at, prev.row.at)) latest.set(key, {row, who, side, line});
  }
  const grouped = new Map();
  for (const item of latest.values()) {
    const boardKey = [item.who.event, item.row.market, item.row.player].join('|');
    if (!grouped.has(boardKey)) grouped.set(boardKey, {event: item.who.event, market: item.row.market, player: item.row.player, books: new Map()});
    const board = grouped.get(boardKey);
    if (!board.books.has(item.row.book)) board.books.set(item.row.book, new Map());
    const lines = board.books.get(item.row.book);
    if (!lines.has(item.line)) lines.set(item.line, {});
    lines.get(item.line)[item.side] = item;
  }
  const out = [];
  for (const board of grouped.values()) {
    const books = new Map();
    for (const [book, lines] of board.books) {
      const points = [];
      for (const [line, sides] of lines) {
        if (!sides.Over || !sides.Under) continue;
        const over = 1 / sides.Over.row.decimal;
        const under = 1 / sides.Under.row.decimal;
        points.push({line, chance: over / (over + under), sides, who: sides.Over.who});
      }
      if (points.length) books.set(book, points);
    }
    if (books.size) out.push({...board, books});
  }
  return out;
}
function mainPoint(points) {
  return points.reduce((best, point) => {
    const score = Math.abs(point.sides.Over.row.decimal - EVEN);
    if (!best || score < best.score || (score === best.score && point.line < best.point.line)) return {score, point};
    return best;
  }, null).point;
}
function median(values) {
  const sorted = values.slice().sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}
function curvesFor(market, books) {
  const own = new Map();
  const sigmas = [];
  for (const [book, points] of books) {
    const pairs = points.map(point => [point.line, point.chance]);
    const curve = fitCurve(market, pairs);
    if (curve?.[0] === 'normal' && averagePoints(pairs).length >= 2) sigmas.push(curve[1][1]);
    if (curve) own.set(book, curve);
  }
  const borrowed = sigmas.length ? median(sigmas) : null;
  const curves = new Map(own);
  for (const [book, points] of books) {
    if (curves.has(book)) continue;
    const curve = fitCurve(market, points.map(point => [point.line, point.chance]), borrowed);
    if (curve) curves.set(book, curve);
  }
  return curves;
}
function priceFlags(point, overChance, count, source, market, player, event) {
  const flags = [];
  for (const side of ['Over', 'Under']) {
    const item = point.sides[side];
    if (!item) continue;
    const chance = side === 'Over' ? overChance : 1 - overChance;
    if (!(chance >= MIN_FAIR) || !(chance <= MAX_FAIR)) continue;
    const edge = chance * item.row.decimal - 1;
    if (!(edge >= MIN_EDGE)) continue;
    flags.push({
      book: item.row.book, player, market, outcome: side, line: point.line, decimal: item.row.decimal,
      at: item.row.at || '', fairChance: chance, edge, books: count, source,
      away: point.who.away, home: point.who.home, kickoff: item.row.kickoff || '', eventId: event,
    });
  }
  return flags;
}
export function crosslineFlags(observations) {
  const flags = [];
  for (const board of ladders(observations)) {
    const curves = curvesFor(board.market, board.books);
    for (const [, points] of board.books) {
      for (const point of points) {
        const posters = [...board.books.values()].filter(other => other.some(item => Math.abs(item.line - point.line) < 1e-6)).length;
        if (posters >= MIN_BOOKS) continue;
        const estimates = [];
        let usedOtherLine = false;
        for (const [other, otherPoints] of board.books) {
          const exact = otherPoints.some(item => Math.abs(item.line - point.line) < 1e-6);
          const chance = estimateOver(board.market, otherPoints.map(item => [item.line, item.chance]), point.line, curves.get(other));
          if (chance == null) continue;
          estimates.push(chance);
          if (!exact) usedOtherLine = true;
        }
        if (!usedOtherLine || estimates.length < MIN_BOOKS) continue;
        const consensus = estimates.reduce((sum, chance) => sum + chance, 0) / estimates.length;
        flags.push(...priceFlags(point, consensus, estimates.length, 'cross-line', board.market, board.player, board.event));
      }
      const main = mainPoint(points);
      const alts = points.filter(point => Math.abs(point.line - main.line) >= 1e-6);
      if (alts.length < (NORMAL.has(board.market) ? 2 : 1)) continue;
      const pairs = alts.map(point => [point.line, point.chance]);
      const chance = estimateOver(board.market, pairs, main.line, fitCurve(board.market, pairs));
      if (chance == null) continue;
      flags.push(...priceFlags(main, chance, alts.length, 'own-ladder', board.market, board.player, board.event));
    }
  }
  flags.sort((a, b) => b.edge - a.edge || String(a.book).localeCompare(String(b.book)) || String(a.source).localeCompare(String(b.source)));
  return flags;
}
function bookLabel(book) {
  return BOOK_NAMES[String(book || '').toLowerCase()] || book || 'unavailable';
}
function decimalLabel(value) {
  const text = Number(value).toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
  return text.includes('.') ? text : `${text}.0`;
}
function americanLabel(decimal) {
  if (!(decimal > 1)) return 'unavailable';
  const value = decimal >= 2 ? (decimal - 1) * 100 : -100 / (decimal - 1);
  const rounded = Math.round(value);
  return `${rounded >= 0 ? '+' : ''}${rounded}`;
}
function percentLabel(chance) {
  return `${(chance * 100).toFixed(1)}%`;
}
export function flagSentence(flag) {
  const price = `${bookLabel(flag.book)}, ${flag.player} ${flag.outcome} ${flag.line} at ${americanLabel(flag.decimal)} (decimal ${decimalLabel(flag.decimal)}), `;
  const saved = flag.at || 'unavailable';
  if (flag.source === 'own-ladder') return `${price}its other lines say ${percentLabel(flag.fairChance)} (${flag.books} lines), price saved ${saved}.`;
  return `${price}fair chance ${percentLabel(flag.fairChance)} from ${flag.books} books at other lines, price saved ${saved}.`;
}
function wanted(flag, {player = '', market = '', line = null, eventId = ''} = {}) {
  if (player) {
    const name = String(flag.player).toLowerCase();
    const text = player.toLowerCase();
    if (!name.includes(text) && !text.includes(name)) return false;
  }
  if (market && flag.market !== market) return false;
  if (line != null && Math.abs(flag.line - line) > 1e-6) return false;
  if (eventId && flag.eventId !== eventId) return false;
  return true;
}
function lineText(line) {
  return String(Math.round(Number(line) * 1000) / 1000);
}
function boardMatches(board, {player = '', market = ''} = {}) {
  if (player) {
    const name = String(board.player).toLowerCase();
    const text = String(player).toLowerCase();
    if (!name.includes(text) && !text.includes(name)) return false;
  }
  if (market && board.market !== market) return false;
  return true;
}
function preparedBoards(observations, filter) {
  return ladders(observations)
    .filter(board => boardMatches(board, filter))
    .map(board => ({...board, curves: curvesFor(board.market, board.books)}));
}
function quoteAt(board, line) {
  const estimates = [];
  let usedOtherLine = false;
  for (const [book, otherPoints] of board.books) {
    const pairs = otherPoints.map(item => [item.line, item.chance]);
    const exact = otherPoints.some(item => Math.abs(item.line - line) < 1e-6);
    const chance = estimateOver(board.market, pairs, line, board.curves.get(book));
    if (chance == null) continue;
    estimates.push(chance);
    if (!exact) usedOtherLine = true;
  }
  if (!usedOtherLine || estimates.length < MIN_BOOKS) return null;
  const consensus = estimates.reduce((sum, chance) => sum + chance, 0) / estimates.length;
  if (!(consensus > 0) || !(consensus < 1)) return null;
  return {line, consensus, books: estimates.length};
}
function isMainLine(board, book, line) {
  const points = board.books.get(book);
  if (!points?.length) return false;
  return Math.abs(mainPoint(points).line - line) < 1e-6;
}
function postedPrices(board, line) {
  const parts = [];
  for (const book of [...board.books.keys()].sort()) {
    const points = board.books.get(book);
    const pairs = points.map(item => [item.line, item.chance]);
    if (estimateOver(board.market, pairs, line, board.curves.get(book)) == null) continue;
    const main = mainPoint(points);
    const decimal = main.sides.Over.row.decimal;
    const under = main.sides.Under?.row.decimal;
    const underText = under > 1 ? `, Under ${lineText(main.line)} at ${americanLabel(under)} (decimal ${decimalLabel(under)})` : '';
    parts.push(`${bookLabel(book)} Over ${lineText(main.line)} at ${americanLabel(decimal)} (decimal ${decimalLabel(decimal)})${underText}`);
  }
  return parts.length ? `Saved prices: ${parts.join('; ')}.` : '';
}
function fairLineSentence(board, quote, lead) {
  const chance = `Consensus fair chance on the over at ${lineText(quote.line)} is ${percentLabel(quote.consensus)} from ${quote.books} books at other lines.`;
  if (!lead) return chance;
  const prices = postedPrices(board, quote.line);
  return `no book currently pays meaningfully above the fair price. ${chance}${prices ? ` ${prices}` : ''}`;
}
export function crossSentences(observations, filter = {}) {
  let boards = preparedBoards(observations, filter);
  if (filter.eventId) {
    const scoped = boards.filter(board => board.event === filter.eventId);
    if (scoped.length) boards = scoped;
  }
  let flags = crosslineFlags(observations).filter(flag => wanted(flag, {player: filter.player, market: filter.market}));
  if (filter.line != null) {
    flags = flags.filter(flag => Math.abs(flag.line - filter.line) < 1e-6 || boards.some(board =>
      board.event === flag.eventId && board.player === flag.player && board.market === flag.market && isMainLine(board, flag.book, flag.line)));
  }
  if (filter.eventId) {
    const scoped = flags.filter(flag => flag.eventId === filter.eventId);
    if (scoped.length) flags = scoped;
  }
  const sentences = [];
  const seen = new Set();
  let named = flags.length > 0;
  for (const board of boards) {
    const targets = filter.line != null
      ? [filter.line]
      : (flags.length ? [] : [...board.books.values()].map(points => mainPoint(points).line));
    for (const line of targets) {
      const key = `${board.event}|${board.player}|${board.market}|${Math.round(line * 10000)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      if (flags.some(flag => flag.eventId === board.event && flag.player === board.player && Math.abs(flag.line - line) < 1e-6)) continue;
      const quote = quoteAt(board, line);
      if (!quote) continue;
      sentences.push(fairLineSentence(board, quote, !named));
      named = true;
    }
  }
  sentences.push(...flags.map(flagSentence));
  return sentences;
}
export function crossRecordSentence(record) {
  if (!record || !Number.isFinite(record.scored)) return 'Prop-crossline closing-line record: unavailable.';
  const n = record.scored;
  const gate = '200 scored bets, with the low end of the range above zero, are needed before this is a signal.';
  if (!(n > 0) || !Number.isFinite(record.mean)) return `Prop-crossline closing-line record: ${n} scored bets. ${gate}`;
  const pct = value => `${value >= 0 ? '+' : ''}${(value * 100).toFixed(1)}%`;
  const range = Number.isFinite(record.low) && Number.isFinite(record.high) ? ` (90% range ${pct(record.low)} to ${pct(record.high)})` : '';
  const cleared = record.passes ? ' The closing-line record has cleared the 200-bet bar.' : ` ${gate}`;
  return `Prop-crossline closing-line record: ${n} scored bets, average closing-line value ${pct(record.mean)}${range}.${cleared}`;
}
export function applyCrossText(base, lines, record = null) {
  if (!lines?.length) return base;
  const framing = 'This is a comparison, not a pick.';
  if (!base.includes(framing)) return base;
  const shown = lines.slice(0, 4).join(' ');
  const extra = lines.length > 4 ? ` ${lines.length - 4} more are not listed.` : '';
  const [head, tail] = base.split(framing);
  const prefix = 'Best price vs other books: ';
  const nextHead = head.startsWith(`${prefix}unavailable.`) ? prefix : `${head.trimEnd()} `;
  let text = `${nextHead}${shown}${extra} ${framing}${tail}`;
  if (record) text += ` ${crossRecordSentence(record)}`;
  return text;
}
