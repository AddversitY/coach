import {applyCrossText, crossSentences} from './prop-crossline.mjs';

/** Cross-book prop comparison. A saved price versus the no-vig average of the
 * other books on the same line. A comparison, not a pick.
 *
 * At least 3 books must post both sides of the same line. A different line is
 * not moved onto that chance. A side is listed when its price pays at least
 * 3% more than a fair payout at the consensus chance (fair chance times the
 * decimal, minus 1). The bar is 3%, wider than the 2% Pinnacle rule, because
 * this average is the same soft books and each book sits inside it, so a 2%
 * gap is ordinary vig noise. The PropLine 2% test against Pinnacle still lost
 * to the close. Fair chances outside 10% to 90% are left out.
 */
export const MIN_BOOKS = 3;
export const MIN_EDGE = 0.03;
export const MIN_FAIR = 0.10;
export const MAX_FAIR = 0.90;
const EVEN = 1.909091;
const BATCH_MS = 15 * 60 * 1000;
const TWO_SIDED = new Set([
  'player_pass_yds', 'player_rush_yds', 'player_reception_yds', 'player_receptions',
  'player_pass_attempts', 'player_pass_completions', 'player_pass_tds',
  'player_kicking_points', 'player_field_goals',
  'player_rush_attempts', 'player_longest_reception', 'player_longest_rush', 'player_tackles_assists',
]);
const BOOK_NAMES = {
  fanduel: 'FanDuel', bovada: 'Bovada', betrivers: 'BetRivers',
  draftkings: 'DraftKings', betmgm: 'BetMGM', pinnacle: 'Pinnacle',
};

export function isPropQuestion(question) {
  return /\b(props?|yards|yds|rec|receiving|completions?|receptions?|catches|carries|rush(?:ing)?|pass(?:ing|es)?|touchdowns?|anytime|tds?|kicker|kicking|field goals?|longest|tackles?|attempts?)\b/i.test(String(question || ''));
}

/** Lowercase words only, so "St. Brown" and "St Brown" or "D.J." and "DJ" match. */
function plainName(text) {
  return String(text || '').toLowerCase().replace(/[.'\u2019]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
}

function samePlayer(rowPlayer, wanted) {
  const a = plainName(rowPlayer), b = plainName(wanted);
  if (!a || !b) return false;
  return ` ${a} `.includes(` ${b} `) || ` ${b} `.includes(` ${a} `);
}

function namesInQuestion(question, names) {
  const q = ` ${plainName(question)} `;
  let best = '';
  for (const name of names || []) {
    const text = String(name || '').trim();
    const plain = plainName(text);
    if (plain.length >= 3 && q.includes(` ${plain} `) && text.length > best.length) best = text;
  }
  return best;
}

/** A prop question that is asking about a price, not a grade of Coach. */
export function asksPropComparison(question, names) {
  if (!isPropQuestion(question)) return false;
  if (namesInQuestion(question, names)) return true;
  return /\b(price|prices|odds|line|lines|over|under|book|books|shop|compare)\b/i.test(String(question || ''));
}

function quoteNewer(next, prev) {
  const a = Date.parse(next || '');
  const b = Date.parse(prev || '');
  if (Number.isFinite(a) && Number.isFinite(b)) return a >= b;
  return String(next || '') >= String(prev || '');
}

function noVig(over, under) {
  if (!(over > 1) || !(under > 1)) return null;
  const a = 1 / over, b = 1 / under;
  return a / (a + b);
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

function sideOf(outcome) {
  const text = String(outcome || '');
  if (/^over$/i.test(text)) return 'Over';
  if (/^under$/i.test(text)) return 'Under';
  return '';
}

/** Newest two-sided quote per book, then the consensus on each exact line. */
export function consensusGroups(observations) {
  const latest = new Map();
  for (const row of observations || []) {
    if (!row || !TWO_SIDED.has(row.market) || !(row.decimal > 1) || row.decimal > 100) continue;
    const line = Number(row.line);
    if (!Number.isFinite(line)) continue;
    const side = sideOf(row.outcome);
    const who = identity(row);
    if (!side || !who || !row.book || !row.player) continue;
    const key = [who.event, row.book, row.market, plainName(row.player), side, line].join('|');
    const prev = latest.get(key);
    if (!prev || quoteNewer(row.at, prev.row.at)) latest.set(key, {row, who, side, line});
  }
  const buckets = new Map();
  for (const item of latest.values()) {
    const key = [item.who.event, item.row.market, plainName(item.row.player), item.line].join('|');
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(item);
  }
  const groups = [];
  for (const items of buckets.values()) {
    const byBook = new Map();
    for (const item of items) {
      if (!byBook.has(item.row.book)) byBook.set(item.row.book, {});
      byBook.get(item.row.book)[item.side] = item;
    }
    const fairs = [];
    for (const [book, sides] of byBook) {
      if (!sides.Over || !sides.Under) continue;
      const chance = noVig(sides.Over.row.decimal, sides.Under.row.decimal);
      if (chance == null) continue;
      fairs.push({book, chance, sides});
    }
    if (fairs.length < MIN_BOOKS) continue;
    const consensus = fairs.reduce((sum, item) => sum + item.chance, 0) / fairs.length;
    const flags = [];
    for (const sides of byBook.values()) {
      for (const side of ['Over', 'Under']) {
        const item = sides[side];
        if (!item) continue;
        const chance = side === 'Over' ? consensus : 1 - consensus;
        if (chance < MIN_FAIR || chance > MAX_FAIR) continue;
        const edge = chance * item.row.decimal - 1;
        if (edge < MIN_EDGE) continue;
        flags.push({
          book: item.row.book,
          player: item.row.player,
          market: item.row.market,
          outcome: side,
          line: item.line,
          decimal: item.row.decimal,
          at: item.row.at || '',
          fairChance: chance,
          edge,
          books: fairs.length,
          away: item.who.away,
          home: item.who.home,
          kickoff: item.row.kickoff || '',
          eventId: item.who.event,
        });
      }
    }
    flags.sort((a, b) => b.edge - a.edge || String(a.book).localeCompare(String(b.book)));
    const quotes = fairs.map(item => ({
      book: item.book,
      line: item.sides.Over.line,
      decimal: item.sides.Over.row.decimal,
      under: item.sides.Under.row.decimal,
    })).sort((a, b) => String(a.book).localeCompare(String(b.book)));
    groups.push({
      player: items[0].row.player,
      market: items[0].row.market,
      line: items[0].line,
      eventId: items[0].who.event,
      away: items[0].who.away,
      home: items[0].who.home,
      consensus,
      books: fairs.length,
      flags,
      quotes,
    });
  }
  return groups;
}

export function bookLabel(book) {
  return BOOK_NAMES[String(book || '').toLowerCase()] || book || 'unavailable';
}

export function decimalLabel(value) {
  const text = Number(value).toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
  return text.includes('.') ? text : `${text}.0`;
}

export function americanLabel(decimal) {
  if (!(decimal > 1)) return 'unavailable';
  const value = decimal >= 2 ? (decimal - 1) * 100 : -100 / (decimal - 1);
  const rounded = Math.round(value);
  return `${rounded >= 0 ? '+' : ''}${rounded}`;
}

export function percentLabel(chance) {
  return `${(chance * 100).toFixed(1)}%`;
}

export function lineLabel(line) {
  return String(line);
}

export function savedPriceSentence(quotes) {
  const parts = (quotes || []).map(item => `${bookLabel(item.book)} Over ${lineLabel(item.line)} at ${americanLabel(item.decimal)} (decimal ${decimalLabel(item.decimal)})${item.under > 1 ? `, Under ${lineLabel(item.line)} at ${americanLabel(item.under)} (decimal ${decimalLabel(item.under)})` : ''}`);
  return parts.length ? `Saved prices: ${parts.join('; ')}.` : '';
}

export function recordSentence(record) {
  if (!record || !Number.isFinite(record.scored)) return 'Prop-consensus closing-line record: unavailable.';
  const n = record.scored;
  const gate = '200 scored bets, with the low end of the range above zero, are needed before this is a signal.';
  if (!(n > 0) || !Number.isFinite(record.mean)) {
    return `Prop-consensus closing-line record: ${n} scored bets. ${gate}`;
  }
  const pct = value => `${value >= 0 ? '+' : ''}${(value * 100).toFixed(1)}%`;
  const range = Number.isFinite(record.low) && Number.isFinite(record.high)
    ? ` (90% range ${pct(record.low)} to ${pct(record.high)})` : '';
  const cleared = record.passes ? ' The closing-line record has cleared the 200-bet bar.' : ` ${gate}`;
  return `Prop-consensus closing-line record: ${n} scored bets, average closing-line value ${pct(record.mean)}${range}.${cleared}`;
}

function flagSentence(flag) {
  return `${bookLabel(flag.book)}, ${flag.player} ${flag.outcome} ${lineLabel(flag.line)} at ${americanLabel(flag.decimal)} (decimal ${decimalLabel(flag.decimal)}), consensus fair chance ${percentLabel(flag.fairChance)} from ${flag.books} books, price saved ${flag.at || 'unavailable'}.`;
}

export function marketFromQuestion(question) {
  const text = String(question || '').toLowerCase();
  if (text.includes('kicking point') || text.includes('kicker point')) return 'player_kicking_points';
  if (text.includes('field goal')) return 'player_field_goals';
  if (text.includes('longest') && (text.includes('reception') || /\bcatch/.test(text))) return 'player_longest_reception';
  if (text.includes('longest') && text.includes('rush')) return 'player_longest_rush';
  if (text.includes('tackle') && text.includes('assist')) return 'player_tackles_assists';
  // Rushing and receiving touchdowns are not saved markets. They are not
  // replaced with rushing yards, receiving yards or passing touchdowns.
  if ((text.includes('touchdown') || /\btds?\b/.test(text)) && /\b(rush|rushing|receiving|reception)\b/.test(text)) {
    return /\brush/.test(text) ? 'player_rush_tds' : 'player_reception_tds';
  }
  if (/\b(rec|reception|receiving) (yards|yds)\b/.test(text)) return 'player_reception_yds';
  if ((text.includes('reception') || /\bcatch(es)?\b/.test(text)) && !text.includes('yard')) return 'player_receptions';
  if (text.includes('receiving')) return 'player_reception_yds';
  if ((text.includes('rush') && text.includes('attempt')) || /\bcarr(y|ies)\b/.test(text)) return 'player_rush_attempts';
  if (text.includes('rush')) return 'player_rush_yds';
  if (text.includes('anytime') || /\bto score a (td|touchdown)\b/.test(text)) return 'player_anytime_td';
  if (text.includes('attempt')) return 'player_pass_attempts';
  if (text.includes('completion')) return 'player_pass_completions';
  if (text.includes('touchdown') || /\btds?\b/.test(text)) return 'player_pass_tds';
  if (text.includes('pass')) return 'player_pass_yds';
  return '';
}

function lineFromQuestion(question) {
  const match = String(question || '').match(/\b(?:over|under|line)\s+(-?\d+(?:\.\d+)?)\b/i);
  if (!match) return null;
  const line = Number(match[1]);
  return Number.isFinite(line) ? line : null;
}

export function formatConsensus(observations, {player = '', market = '', line = null, eventId = '', record = null, crossRecord = null} = {}) {
  const text = formatSameLine(observations, {player, market, line, eventId, record});
  const crossed = applyCrossText(text, crossSentences(observations, {player, market, line, eventId}), crossRecord);
  return withSavedPrices(crossed, savedPriceRows(observations, {player, market, line, eventId}));
}

/** Newest saved price per book, line and side for one player and market. Rows
 * are scoped to one game: the asked event, else the earliest game that has not
 * started at `now` (when given), else the newest saved game. */
export function savedPriceRows(observations, {player = '', market = '', line = null, eventId = '', now = null} = {}) {
  if (!player || !market) return [];
  const clock = Number.isFinite(now) ? now : null;
  const latest = new Map();
  for (const row of observations || []) {
    if (!row || row.market !== market || !samePlayer(row.player, player) || !row.book) continue;
    if (!(row.decimal > 1) || row.decimal > 100) continue;
    const kick = Date.parse(row.kickoff || '');
    if (clock != null && !(kick > clock)) continue;
    const rowLine = row.line == null ? null : Number(row.line);
    if (rowLine != null && !Number.isFinite(rowLine)) continue;
    if (line != null && rowLine !== line) continue;
    const side = sideOf(row.outcome) || (/^yes$/i.test(String(row.outcome || '')) ? 'Yes' : '');
    if (!side) continue;
    const key = [row.eventId, row.book, rowLine, side].join('|');
    const prev = latest.get(key);
    if (!prev || quoteNewer(row.at, prev.at)) latest.set(key, row);
  }
  let rows = [...latest.values()];
  if (!rows.length) return [];
  const events = [...new Set(rows.map(row => row.eventId))];
  let event = eventId && events.includes(eventId) ? eventId : '';
  if (!event) {
    const kickOf = id => Math.min(...rows.filter(row => row.eventId === id).map(row => {
      const kick = Date.parse(row.kickoff || '');
      return Number.isFinite(kick) ? kick : Infinity;
    }));
    const newest = id => Math.max(...rows.filter(row => row.eventId === id).map(row => Date.parse(row.at || '') || 0));
    event = events.sort((a, b) => (clock != null ? kickOf(a) - kickOf(b) : 0) || newest(b) - newest(a))[0];
  }
  rows = rows.filter(row => row.eventId === event);
  const byQuote = new Map();
  for (const row of rows) {
    const rowLine = row.line == null ? null : Number(row.line);
    const key = `${row.book}|${rowLine}`;
    if (!byQuote.has(key)) {
      byQuote.set(key, {book: row.book, player: row.player, market, line: rowLine, eventId: row.eventId, kickoff: row.kickoff || '', at: row.at || ''});
    }
    const quote = byQuote.get(key);
    quote[sideOf(row.outcome) ? sideOf(row.outcome).toLowerCase() : 'yes'] = row.decimal;
    if (quoteNewer(row.at, quote.at)) quote.at = row.at || quote.at;
  }
  let quotes = [...byQuote.values()];
  // A book's older rows on a line it has since moved off stay in the store.
  // Only that book's newest batch counts as its current price.
  const newestAt = new Map();
  for (const quote of quotes) {
    const time = Date.parse(quote.at || '') || 0;
    if (time > (newestAt.get(quote.book) ?? -Infinity)) newestAt.set(quote.book, time);
  }
  quotes = quotes.filter(quote => (newestAt.get(quote.book) || 0) - (Date.parse(quote.at || '') || 0) <= BATCH_MS);
  // Without an asked line, each book shows its main line: two-sided and
  // closest to even money. Alternate ladder lines are left out.
  if (line == null) {
    const main = new Map();
    const score = quote => (quote.over > 1 && quote.under > 1 ? 0 : 1000) + Math.abs((quote.over || quote.yes || EVEN) - EVEN);
    for (const quote of quotes) {
      const best = main.get(quote.book);
      if (!best || score(quote) < score(best) || (score(quote) === score(best) && (quote.line ?? 0) < (best.line ?? 0))) main.set(quote.book, quote);
    }
    quotes = [...main.values()];
  }
  return quotes.sort((a, b) => String(a.book).localeCompare(String(b.book)) || (a.line ?? 0) - (b.line ?? 0));
}

function sidePrice(label, line, decimal) {
  return `${label}${line == null ? '' : ` ${lineLabel(line)}`} at ${americanLabel(decimal)} (decimal ${decimalLabel(decimal)})`;
}

/** Every saved book line and price for the asked prop, in plain words. */
export function bookPriceSentence(rows) {
  const parts = (rows || []).map(row => {
    const sides = [];
    if (row.over > 1) sides.push(sidePrice('Over', row.line, row.over));
    if (row.under > 1) sides.push(sidePrice('Under', row.line, row.under));
    if (row.yes > 1) sides.push(sidePrice('Yes', null, row.yes));
    return sides.length ? `${bookLabel(row.book)} ${sides.join(', ')}` : '';
  }).filter(Boolean);
  return parts.length ? `Saved prices: ${parts.join('; ')}.` : '';
}

/** A missing consensus is not a missing price. When saved prices exist, they
 * are listed in place of "unavailable". */
function withSavedPrices(text, rows) {
  const prices = bookPriceSentence(rows);
  if (!prices) return text;
  const unavailable = 'Best price vs other books: unavailable. ';
  if (!text.startsWith(unavailable)) return text;
  const twoSided = rows.filter(row => row.over > 1 && row.under > 1);
  const lines = new Set(twoSided.map(row => row.line));
  const books = new Set(twoSided.map(row => row.book));
  const reason = rows.every(row => row.yes > 1 && !(row.over > 1))
    ? 'Anytime touchdown is one-sided, so there is no no-vig consensus to compare.'
    : `No no-vig consensus yet: fewer than ${MIN_BOOKS} books post both sides of the same line (${books.size} book${books.size === 1 ? '' : 's'} across ${lines.size} line${lines.size === 1 ? '' : 's'}). A different line is not treated as the same chance.`;
  const rest = text.slice(unavailable.length);
  const framing = 'This is a comparison, not a pick.';
  const tail = rest.includes(framing) ? rest.slice(rest.indexOf(framing)) : `${framing} ${rest}`;
  return `Best price vs other books: ${reason} ${prices} ${tail}`;
}

function formatSameLine(observations, {player = '', market = '', line = null, eventId = '', record = null} = {}) {
  let groups = consensusGroups(observations);
  if (player) {
    groups = groups.filter(group => samePlayer(group.player, player));
  }
  if (market) groups = groups.filter(group => group.market === market);
  if (eventId) {
    const scoped = groups.filter(group => group.eventId === eventId);
    if (scoped.length) groups = scoped;
  }
  if (line != null) groups = groups.filter(group => group.line === line);
  const framing = 'This is a comparison, not a pick.';
  const recordText = recordSentence(record);
  if (market === 'player_anytime_td') {
    return `Best price vs other books: unavailable. Anytime touchdown is one-sided, so there is no two-sided consensus to compare. ${framing} ${recordText}`;
  }
  const matched = (observations || []).filter(row => {
    if (player && !samePlayer(row?.player, player)) return false;
    if (market && row?.market !== market) return false;
    return true;
  });
  if (!groups.length) {
    const reason = matched.length
      ? 'Fewer than 3 books have a two-sided price on the same line. A different line is not treated as the same chance.'
      : 'No saved price for this prop.';
    return `Best price vs other books: unavailable. ${reason} ${framing} ${recordText}`;
  }
  const flags = groups.flatMap(group => group.flags).sort((a, b) => b.edge - a.edge || String(a.book).localeCompare(String(b.book)));
  if (!flags.length) {
    const lead = 'no book currently pays meaningfully above the fair price.';
    const listed = groups.slice(0, 3).map(group => {
      const prices = savedPriceSentence(group.quotes);
      return `Consensus fair chance on the over at ${lineLabel(group.line)} is ${percentLabel(group.consensus)} from ${group.books} books.${prices ? ` ${prices}` : ''}`;
    }).join(' ');
    return `Best price vs other books: ${lead} ${listed} ${framing} ${recordText}`;
  }
  const shown = flags.slice(0, 4).map(flagSentence).join(' ');
  const extra = flags.length > 4 ? ` ${flags.length - 4} more are not listed.` : '';
  return `Best price vs other books: ${shown}${extra} ${framing} ${recordText}`;
}

function upcoming(observations, now) {
  if (!Number.isFinite(now)) return observations || [];
  return (observations || []).filter(row => {
    const kick = Date.parse(row?.kickoff || '');
    return kick > now;
  });
}

/** The asked player, market and line, and the one game their saved prices are for. */
export function propScope(observations, question, players, now = null) {
  const names = [
    ...(players || []).map(player => player?.name),
    ...(observations || []).map(row => row?.player),
  ];
  const player = namesInQuestion(question, names);
  const market = marketFromQuestion(question);
  const line = lineFromQuestion(question);
  const rows = savedPriceRows(observations, {player, market, line, now});
  return {player, market, line, eventId: rows[0]?.eventId || '', rows};
}

/** A book's rows on a line it has since moved off stay in the store. Only the
 * newest batch per book, player, market and game is its current board. */
export function currentBatches(observations) {
  const key = row => [row?.eventId, row?.book, row?.market, row?.player].join('|');
  const newest = new Map();
  for (const row of observations || []) {
    const time = Date.parse(row?.at || '') || 0;
    if (time > (newest.get(key(row)) ?? -Infinity)) newest.set(key(row), time);
  }
  return (observations || []).filter(row => (newest.get(key(row)) || 0) - (Date.parse(row?.at || '') || 0) <= BATCH_MS);
}

/** The answer text and the saved rows it lists, from one scope. */
export function propConsensusAnswer(observations, question, players, record, crossRecord = null, now = null) {
  const live = currentBatches(upcoming(observations, now));
  const scope = propScope(live, question, players, now);
  const {player, market, line, eventId} = scope;
  // The listed prices are for one game, so another game's consensus is not mixed in.
  const scoped = eventId ? live.filter(row => row.eventId === eventId || row.market !== market || !samePlayer(row.player, player)) : live;
  return {text: formatConsensus(scoped, {player, market, line, eventId, record, crossRecord}), rows: scope.rows};
}

export function answerPropConsensus(observations, question, players, record, crossRecord = null, now = null) {
  return propConsensusAnswer(observations, question, players, record, crossRecord, now).text;
}
