import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {analyze, slowBookText} from './slow-book.mjs';

const NOW = new Date('2026-11-28T18:00:00Z');
const KICK = '2026-11-29T18:00:00Z';

function row(book, at, line, market = 'totals', outcome = 'Over', decimal = 1.91) {
  const first = {book, at, line, market, outcome, decimal, home: 'KC', away: 'ARI', player: '', kickoff: KICK};
  const other = outcome === 'Over' ? 'Under' : outcome === 'Under' ? 'Over' : null;
  return other ? [first, {...first, outcome: other, decimal: 1.91}] : [first];
}

test('a book still on Pinnacle\'s old total is named', () => {
  const rows = [
    ...row('pinnacle', '2026-11-28T14:00:00Z', 47.5),
    ...row('pinnacle', '2026-11-28T16:00:00Z', 45.5),
    ...row('fanduel', '2026-11-28T14:00:00Z', 47.5),
    ...row('fanduel', '2026-11-28T17:30:00Z', 47.5),
  ];
  const result = analyze(rows, NOW);
  assert.equal(result.kalshi, 'unavailable');
  assert.equal(result.current.length, 1);
  assert.equal(result.current[0].book, 'fanduel');
  assert.equal(result.current[0].reference, 'pinnacle');
  assert.equal(result.current[0].old, 47.5);
  assert.equal(result.current[0].new, 45.5);
  const text = slowBookText(result.current, 'Chiefs total', {clv: {n: 0}}, NOW);
  assert.match(text, /This book hasn't moved yet: FanDuel is still at 47\.5/);
  assert.match(text, /Pinnacle moved to 45\.5, 2\.0 hours ago/);
  assert.match(text, /a comparison, not a pick/);
  assert.match(text, /0 scored bets/);
  assert.equal(slowBookText(result.current, 'Bills total', {clv: {n: 0}}, NOW), null);
});

test('a book that followed is not named and the hours are measured', () => {
  const rows = [
    ...row('pinnacle', '2026-11-28T14:00:00Z', 47.5),
    ...row('pinnacle', '2026-11-28T16:00:00Z', 45.5),
    ...row('fanduel', '2026-11-28T14:00:00Z', 47.5),
    ...row('fanduel', '2026-11-28T18:00:00Z', 45.5),
  ];
  const result = analyze(rows, NOW);
  assert.equal(result.current.length, 0);
  const fanduel = result.follow.find((row) => row.book === 'fanduel' && row.reference === 'pinnacle');
  assert.equal(fanduel.medianHours, 2);
  assert.equal(fanduel.stillOpen, 0);
});

test('a small wiggle is not a move and two books are not a consensus', () => {
  const wiggle = [
    ...row('pinnacle', '2026-11-28T14:00:00Z', 47.5),
    ...row('pinnacle', '2026-11-28T16:00:00Z', 47.25),
    ...row('fanduel', '2026-11-28T17:00:00Z', 47.5),
  ];
  assert.equal(analyze(wiggle, NOW).current.length, 0);
  const soft = [
    ...row('bovada', '2026-11-28T14:00:00Z', 47.5),
    ...row('bovada', '2026-11-28T16:00:00Z', 45.5),
    ...row('betrivers', '2026-11-28T14:00:00Z', 47.5),
    ...row('betrivers', '2026-11-28T16:00:00Z', 45.5),
    ...row('fanduel', '2026-11-28T14:00:00Z', 47.5),
    ...row('fanduel', '2026-11-28T17:00:00Z', 47.5),
  ];
  assert.equal(analyze(soft, NOW).current.length, 0);
});

test('three other books can be the reference when Pinnacle is missing', () => {
  const rows = [];
  for (const book of ['bovada', 'betrivers', 'draftkings']) {
    rows.push(...row(book, '2026-11-28T14:00:00Z', 47.5), ...row(book, '2026-11-28T16:00:00Z', 45.5));
  }
  rows.push(...row('fanduel', '2026-11-28T14:00:00Z', 47.5), ...row('fanduel', '2026-11-28T17:00:00Z', 47.5));
  const result = analyze(rows, NOW);
  assert.equal(result.current[0].reference, 'consensus');
  assert.match(slowBookText(result.current, 'which book has not moved', {clv: {n: 0}}, NOW), /The other books moved to 45\.5/);
});

test('Kalshi is used when a series is saved', () => {
  const rows = [];
  for (const [at, prob] of [['2026-11-28T14:00:00Z', 0.5], ['2026-11-28T16:00:00Z', 0.56]]) {
    rows.push({book: 'kalshi', at, market: 'h2h', outcome: 'KC', decimal: 1 / (prob * 1.045), home: 'KC', away: 'ARI', player: '', kickoff: KICK, line: null});
    rows.push({book: 'kalshi', at, market: 'h2h', outcome: 'ARI', decimal: 1 / ((1 - prob) * 1.045), home: 'KC', away: 'ARI', player: '', kickoff: KICK, line: null});
  }
  for (const at of ['2026-11-28T14:00:00Z', '2026-11-28T17:00:00Z']) {
    rows.push({book: 'fanduel', at, market: 'h2h', outcome: 'KC', decimal: 1 / 0.5225, home: 'KC', away: 'ARI', player: '', kickoff: KICK, line: null});
    rows.push({book: 'fanduel', at, market: 'h2h', outcome: 'ARI', decimal: 1 / 0.5225, home: 'KC', away: 'ARI', player: '', kickoff: KICK, line: null});
  }
  const result = analyze(rows, NOW);
  assert.equal(result.kalshi, 'saved');
  assert.equal(result.current[0].reference, 'kalshi');
  assert.match(slowBookText(result.current, 'Chiefs moneyline', {clv: {n: 0}}, NOW), /Kalshi moved to 56\.0%/);
});

const replay = JSON.parse(readFileSync(new URL('./fixtures/slow-book-flags.json', import.meta.url)));
const [billsSpread, goffYards, lionsTotal] = replay.current;
const slowText = (question, home, away, kickoff, players, flags = replay.current) =>
  slowBookText(flags, question, replay.summary, NOW, home, away, kickoff, players);

test('resolved slow-book notes use the exact home, away and kickoff minute', () => {
  assert.equal(slowText('jefferson over 85.5 rec yds at NE thursday?', 'NE', 'MIN', '2026-12-11T01:15:00Z'), null);
  assert.equal(slowText('Bills spread at NE', 'BUF', 'NE'), null);
  assert.equal(slowText('Bills spread at NE', 'NE', 'BUF', '2026-12-13T21:25:00Z'), null);
  assert.match(slowText('Bills spread at NE', 'NE', 'BUF', '2026-12-06T16:25:59-05:00'), /Hard Rock is still at 9\.5.*moved to 8\.5/);
  assert.match(slowText('Rams spread', 'LA', 'BUF', billsSpread.kickoff, [], [{...billsSpread,home:'LAR'}]), /BUF at LAR/);
  assert.match(slowText('slow books at NE', 'NE', 'MIN'), /unavailable/);
});

test('slow-book flags stay on the requested market or player', () => {
  const text = slowText('Did the total for Lions-Falcons really drop from 49.5 to 47?', 'ATL', 'DET', lionsTotal.kickoff);
  assert.match(text, /49\.5 on the total.*moved to 47\.0/);
  assert.doesNotMatch(text, /Goff/);
  assert.match(slowText('Goff over 245.5', 'ATL', 'DET'), /Jared Goff passing yards/);
  assert.equal(slowText('Gibbs over 49.5', 'ATL', 'DET', lionsTotal.kickoff, ['Jahmyr Gibbs']), null);
  assert.equal(slowText('Falcons +2.5', 'ATL', 'DET'), null);
  assert.equal(slowText('Falcons ML', 'ATL', 'DET'), null);
  assert.match(slowText('which slow books on the Lions total?', 'ATL', 'DET', lionsTotal.kickoff, [], [goffYards]), /unavailable/);
});

test('lowercase words do not match team codes and lowercase nicknames still work', () => {
  const flags = [{...lionsTotal, home:'WAS'}, {...billsSpread,home:'TEN'}];
  assert.equal(slowText('the total was 44', null, null, null, [], flags), null);
  assert.equal(slowText('ten point favorites', null, null, null, [], flags), null);
  assert.match(slowText('WAS total was 44', null, null, null, [], flags), /DET at WAS/);
  for (const [alias, code] of [['pats','NE'], ['niners','SF'], ['bucs','TB'], ['jags','JAX']]) {
    assert.match(slowText(alias + ' spread', null, null, null, [], [{...billsSpread,home:code}]), /Hard Rock/);
  }
});
