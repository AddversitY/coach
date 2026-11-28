import test from 'node:test';
import assert from 'node:assert/strict';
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
