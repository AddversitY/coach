import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {answerPropConsensus, marketFromQuestion, propScope, savedPriceRows} from './prop-consensus.mjs';
import worker, {answerWithBestPrice, resetSourceCacheForTests} from './worker.mjs';

// Saved logged-out prices from /v1/book-prices on Dec 6 2026: four books post
// Jordan Love passing yards, split across 261.5 and 262.5, so no line has 3 books.
const saved = JSON.parse(readFileSync(new URL('./fixtures/love-book-prices.json', import.meta.url)));
const rows = saved.observations;
const now = Date.parse('2026-12-06T05:06:00Z');
// The closing-line record sentence is separate from the prices; no record is loaded here.
const withoutRecord = text => text.replace('Prop-consensus closing-line record: unavailable.', '');
const loveYards = [
  /BetMGM Over 261\.5 at -115 \(decimal 1\.87\), Under 261\.5 at -115 \(decimal 1\.87\)/,
  /BetRivers Over 262\.5 at -125 \(decimal 1\.8\), Under 262\.5 at -115 \(decimal 1\.87\)/,
  /Bovada Over 261\.5 at -115 \(decimal 1\.87\), Under 261\.5 at -115 \(decimal 1\.87\)/,
  /FanDuel Over 262\.5 at -113 \(decimal 1\.884956\), Under 262\.5 at -113 \(decimal 1\.884956\)/,
];

test('Jordan Love passing yards cites every saved book line and price, not unavailable', () => {
  const text = answerPropConsensus(rows, 'What are the prices for Jordan Love passing yards?', [{name: 'Jordan Love'}], null, null, now);
  for (const pattern of loveYards) assert.match(text, pattern);
  assert.match(text, /No no-vig consensus yet: fewer than 3 books post both sides of the same line \(4 books across 2 lines\)/);
  assert.match(text, /This is a comparison, not a pick\./);
  assert.doesNotMatch(text, /unavailable\. Fewer than 3|No saved price/);
  // A game that already kicked off is not this week's price.
  assert.doesNotMatch(text, /DraftKings|240\.5/);
});

test('the asked line keeps only that line, and a market with 3 books gives the consensus and each price', () => {
  const line = answerPropConsensus(rows, 'Jordan Love pass yards over 262.5', [], null, null, now);
  assert.match(line, /BetRivers Over 262\.5/);
  assert.match(line, /FanDuel Over 262\.5/);
  assert.doesNotMatch(line, /261\.5/);
  const tds = answerPropConsensus(rows, 'Jordan Love passing touchdowns', [], null, null, now);
  assert.match(tds, /Consensus fair chance on the over at 1\.5 is \d+\.\d% from 4 books/);
  assert.match(tds, /FanDuel Over 1\.5 at -164 \(decimal 1\.609756\), Under 1\.5 at \+125 \(decimal 2\.25\)/);
});

test('one-sided anytime prices are listed, and a player without the market stays unavailable', () => {
  const anytime = answerPropConsensus(rows, 'Jordan Love anytime touchdown odds', [], null, null, now);
  assert.match(anytime, /Anytime touchdown is one-sided/);
  assert.match(anytime, /FanDuel Yes at \+900 \(decimal 10\.0\)/);
  const none = answerPropConsensus(rows, 'Alvin Kamara rushing yards', [], null, null, now);
  assert.match(none, /Best price vs other books: unavailable\. No saved price for this prop\./);
  assert.doesNotMatch(none, /Saved prices:/);
});

test('punctuation in a name and books on four different lines still list the prices', () => {
  const text = answerPropConsensus(rows, 'Amon-Ra St Brown receiving yards', [], null, null, now);
  for (const pattern of [/BetMGM Over 76\.5/, /BetRivers Over 74\.5/, /Bovada Over 77\.5/, /FanDuel Over 75\.5/]) assert.match(text, pattern);
  assert.equal(propScope(rows, 'amon-ra st. brown catches', [], now).market, 'player_receptions');
});

test('everyday market words map to the saved market and unsaved markets are not substituted', () => {
  assert.equal(marketFromQuestion('Jordan Love passing yards'), 'player_pass_yds');
  assert.equal(marketFromQuestion('Josh Jacobs carries'), 'player_rush_attempts');
  assert.equal(marketFromQuestion('St. Brown catches'), 'player_receptions');
  assert.equal(marketFromQuestion('St. Brown reception yards'), 'player_reception_yds');
  assert.equal(marketFromQuestion('Josh Jacobs rushing touchdowns'), 'player_rush_tds');
  assert.equal(marketFromQuestion('Tucker Kraft receiving touchdowns'), 'player_reception_tds');
  assert.equal(marketFromQuestion('Jordan Love passing touchdowns'), 'player_pass_tds');
  assert.deepEqual(savedPriceRows(rows, {player: 'Jordan Love', market: 'player_rush_tds', now}), []);
});

test('a model sentence calling saved prices missing is dropped and the saved prices lead', () => {
  const note = answerPropConsensus(rows, 'Jordan Love passing yards', [], null, null, now);
  const live = 'The prices for Jordan Love passing yards are unavailable. The savedPrices section is empty, and there is no other information about prop prices in the provided data. Coach does not have current prices for this prop.\n\nHis recent recorded games were 198, 220 and 372 yards.';
  const fixed = answerWithBestPrice(live, note);
  assert.ok(fixed.startsWith('Best price vs other books: No no-vig consensus yet'));
  assert.doesNotMatch(withoutRecord(fixed), /unavailable|does not have current prices|savedPrices/);
  assert.match(fixed, /198, 220 and 372/);
});

test('Coach chat gives the model each saved book price and the answer cites them', async t => {
  t.mock.method(Date, 'now', () => now);
  const event = {id: 'nflverse:2026_13_GB_NO', home: 'New Orleans Saints', away: 'Green Bay Packers', homeCode: 'NO', awayCode: 'GB', startsAt: '2026-12-06T18:00:00Z'};
  const index = {schemaVersion: 1, cutoff: '2026-12-05', retrievedAt: '2026-12-06T01:00:00Z', clubs: {GB: 'Green Bay Packers', NO: 'New Orleans Saints'}, events: [event],
    players: [{id: '00-0036264', name: 'Jordan Love', team: 'GB', position: 'QB', events: [event.id], games: []}]};
  resetSourceCacheForTests();
  t.after(resetSourceCacheForTests);
  t.mock.method(globalThis, 'fetch', async url => {
    const path = new URL(url).pathname;
    if (path.endsWith('/coach-index.json')) return Response.json(index);
    if (path.endsWith('/snapshot.json')) return Response.json({schemaVersion: 1, props: {quotes: []}});
    return new Response(null, {status: 404});
  });
  let inputs;
  const env = {
    STATE: {idFromName: name => name, get: () => ({fetch: async request => Response.json(new URL(request.url).pathname === '/book-prices' ? saved : {observations: []})})},
    AI: {run: async (_, request) => {
      inputs = JSON.parse(request.messages[1].content).providedInputs;
      return {response: {answer: 'The prices for Jordan Love passing yards are unavailable. Coach does not have current prices for this prop.', cited: ['team_evidence']}};
    }},
  };
  const response = await worker.fetch(new Request('https://coach.test/v1/coach', {
    method: 'POST', headers: {Origin: 'https://addversity.github.io', 'Content-Type': 'application/json'},
    body: JSON.stringify({question: 'What are the prices for Jordan Love passing yards?'}),
  }), env);
  const result = await response.json();
  assert.equal(result.available, true, JSON.stringify(result));
  const books = inputs.bestPriceVsOtherBooks.savedBookPrices;
  assert.deepEqual(books.map(row => [row.book, row.line, row.overDecimal, row.underDecimal]), [
    ['betmgm', 261.5, 1.87, 1.87], ['betrivers', 262.5, 1.8, 1.87], ['bovada', 261.5, 1.87, 1.87], ['fanduel', 262.5, 1.884956, 1.884956],
  ]);
  assert.ok(books.every(row => row.eventId === event.id && row.player === 'Jordan Love'));
  for (const pattern of loveYards) assert.match(result.answer, pattern);
  assert.doesNotMatch(withoutRecord(result.answer), /unavailable|does not have current prices/);
  assert.match(result.answer, /This is a comparison, not a pick\./);
});

test('a line a book moved off and its alternate ladder are not listed as current prices', () => {
  const base = rows.filter(row => row.player === 'Jordan Love' && row.market === 'player_pass_yds' && row.eventId === 'nflverse:2026_13_GB_NO');
  const fanduel = base.find(row => row.book === 'fanduel');
  const moved = {...fanduel, at: '2026-12-05T22:00:00Z', line: 255.5};
  const ladder = [240.5, 250.5, 270.5, 280.5, 290.5, 300.5, 310.5].flatMap((line, i) => [
    {...fanduel, line, outcome: 'Over', decimal: 1.4 + i * 0.2},
    {...fanduel, line, outcome: 'Under', decimal: 3.2 - i * 0.2},
  ]);
  const stale = answerPropConsensus([...base, {...moved, outcome: 'Over'}, {...moved, outcome: 'Under'}], 'Jordan Love passing yards', [], null, null, now);
  assert.match(stale, /FanDuel Over 262\.5 at -113/);
  assert.doesNotMatch(stale, /255\.5/);
  assert.match(stale, /\(4 books across 2 lines\)/);
  const rowsOnly = savedPriceRows([...base, ...ladder], {player: 'Jordan Love', market: 'player_pass_yds', now});
  assert.deepEqual(rowsOnly.map(row => [row.book, row.line]), [['betmgm', 261.5], ['betrivers', 262.5], ['bovada', 261.5], ['fanduel', 262.5]]);
  const text = answerPropConsensus([...base, ...ladder], 'Jordan Love passing yards', [], null, null, now);
  assert.ok(text.length < 1500, text.length);
  // The asked alternate line is still answered.
  assert.deepEqual(savedPriceRows([...base, ...ladder], {player: 'Jordan Love', market: 'player_pass_yds', line: 300.5, now}).map(row => [row.book, row.line]), [['fanduel', 300.5]]);
});

test('rows without a kickoff are not called current once the clock is known', () => {
  const undated = rows.filter(row => row.player === 'Jordan Love' && row.market === 'player_pass_yds').map(({kickoff, ...row}) => row);
  assert.deepEqual(savedPriceRows(undated, {player: 'Jordan Love', market: 'player_pass_yds', now}), []);
  assert.match(answerPropConsensus(undated, 'Jordan Love passing yards', [], null, null, now), /No saved price for this prop/);
});

test('longest catch and a single carry map to their own markets', () => {
  assert.equal(marketFromQuestion('Tucker Kraft longest catch'), 'player_longest_reception');
  assert.equal(marketFromQuestion('Josh Jacobs over 15.5 carry line'), 'player_rush_attempts');
});

test('only a claim that the prop has no prices is dropped from the model answer', () => {
  const note = answerPropConsensus(rows, 'Jordan Love passing yards', [], null, null, now);
  const correct = `${note}\n\nHis status report is unavailable.`;
  assert.equal(answerWithBestPrice(correct, note), correct);
  const mixed = answerWithBestPrice('Coach has no current prices for this prop. BetMGM does not show a 262.5 line. Weather data is unavailable. Prop-consensus closing-line record: unavailable.', note);
  assert.ok(mixed.startsWith('Best price vs other books: No no-vig consensus yet'));
  assert.match(mixed, /BetMGM does not show a 262\.5 line\./);
  assert.match(mixed, /Weather data is unavailable\./);
  assert.doesNotMatch(mixed, /no current prices/);
  const named = answerWithBestPrice('Amon-Ra St. Brown has no current prices in Coach. He had 90 yards last week.', note);
  assert.doesNotMatch(named, /Amon-Ra St\.|no current prices/);
  assert.match(named, /He had 90 yards last week\./);
});

test('saved prices for this game are not mixed with a later game for the same player', () => {
  const later = rows.filter(row => row.player === 'Jordan Love' && row.market === 'player_pass_yds' && row.eventId === 'nflverse:2026_13_GB_NO')
    .map(row => ({...row, eventId: 'nflverse:2026_14_CHI_GB', kickoff: '2026-12-13T18:00:00Z', line: 250.5, book: row.book}));
  const extra = ['draftkings', 'pinnacle'].flatMap(book => ['Over', 'Under'].map(outcome => ({...later[0], book, outcome, decimal: 1.91})));
  const text = answerPropConsensus([...rows, ...later, ...extra], 'Jordan Love passing yards', [], null, null, now);
  assert.match(text, /FanDuel Over 262\.5/);
  assert.doesNotMatch(text, /250\.5|Consensus fair chance/);
});
