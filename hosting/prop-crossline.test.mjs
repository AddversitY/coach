import test from 'node:test';
import assert from 'node:assert/strict';
import {applyCrossText, crosslineFlags, fitNormal, fitPoisson, isotonicAt, normalOver, normCdf, normPpf, poissonOver} from './prop-crossline.mjs';
import {answerPropConsensus, formatConsensus} from './prop-consensus.mjs';

const at = '2026-11-28T18:00:00Z';
const kickoff = '2026-11-29T18:00:00Z';
const eventId = 'nflverse:2026_13_SF_SEA';
const record = {scored: 0, mean: null, low: null, high: null, passes: false};

function pair(chance, vig = 1.045) {
  return [1 / (chance * vig), 1 / ((1 - chance) * vig)];
}
function row(book, outcome, decimal, line, market = 'player_pass_yds') {
  return {book, eventId, market, outcome, player: 'Brock Purdy', decimal, line, at, kickoff};
}
function ladder(book, points, market = 'player_pass_yds') {
  return points.flatMap(([line, chance]) => {
    const [over, under] = pair(chance);
    return [row(book, 'Over', over, line, market), row(book, 'Under', under, line, market)];
  });
}

test('a normal and a poisson fit recover the curve they were drawn from', () => {
  assert.ok(Math.abs(normCdf(0) - 0.5) < 1e-4);
  assert.ok(Math.abs(normPpf(0.5)) < 1e-3);
  const points = [200.5, 240.5, 280.5].map(line => [line, normalOver(line, 240, 40)]);
  const [mu, sigma] = fitNormal(points, 'player_pass_yds');
  assert.ok(Math.abs(mu - 240) < 1);
  assert.ok(Math.abs(sigma - 40) < 1);
  assert.equal(fitNormal(points.slice(0, 1), 'player_pass_yds'), null);
  const receptions = [3.5, 4.5, 5.5].map(line => [line, poissonOver(line, 4.5)]);
  assert.ok(Math.abs(fitPoisson(receptions, 'player_receptions') - 4.5) < 0.08);
  assert.equal(isotonicAt([[220.5, 0.62], [260.5, 0.38]], 300.5), null);
});

test('different yard lines are named when a ladder exists, and the same line is not logged twice', () => {
  const rows = [
    ...ladder('fanduel', [200.5, 240.5, 280.5].map(line => [line, normalOver(line, 240, 40)])),
    ...ladder('bovada', [[230.5, normalOver(230.5, 242, 40)]]),
    row('draftkings', 'Over', 1.7, 250.5),
    row('draftkings', 'Under', 2.3, 250.5),
  ];
  const flags = crosslineFlags(rows);
  assert.ok(flags.some(flag => flag.book === 'draftkings' && flag.outcome === 'Under' && flag.source === 'cross-line' && flag.edge >= 0.03));
  const text = formatConsensus(rows, {player: 'Brock Purdy', record});
  assert.match(text, /Best price vs other books: /);
  assert.match(text, /DraftKings, Brock Purdy Under 250\.5/);
  assert.match(text, /at other lines/);
  assert.match(text, /This is a comparison, not a pick/);
  assert.doesNotMatch(text, /A different line is not treated as the same chance/);
  const same = [
    row('fanduel', 'Over', 1.91), row('fanduel', 'Under', 1.91),
    row('bovada', 'Over', 1.91), row('bovada', 'Under', 1.91),
    row('draftkings', 'Over', 2.2), row('draftkings', 'Under', 1.74),
  ];
  assert.equal(crosslineFlags(same).length, 0);
});

test('yards with no ladder stay unavailable, and a main line can disagree with its other lines', () => {
  const moved = [
    row('fanduel', 'Over', 1.91, 241.5), row('fanduel', 'Under', 1.91, 241.5),
    row('bovada', 'Over', 1.91, 241.5), row('bovada', 'Under', 1.91, 241.5),
    row('draftkings', 'Over', 2.2, 250.5), row('draftkings', 'Under', 1.74, 250.5),
  ];
  assert.match(formatConsensus(moved, {record}), /Fewer than 3 books/);
  const alts = [200.5, 260.5].map(line => [line, normalOver(line, 230, 40)]);
  const ladderRows = [...ladder('draftkings', alts), row('draftkings', 'Over', 2.8, 240.5), row('draftkings', 'Under', 1.45, 240.5)];
  const own = crosslineFlags(ladderRows).filter(flag => flag.source === 'own-ladder');
  assert.ok(own.length);
  assert.match(formatConsensus(ladderRows, {record}), /its other lines say/);
});

test('staggered main lines use one ladder and do not require the same number', () => {
  const event = 'nflverse:2026_13_NO_CIN';
  const mu = 283;
  const sigma = 55;
  const ladderLines = [252.5, 262.5, 272.5, 282.5, 292.5, 302.5, 312.5];
  const bovada = ladder('bovada', ladderLines.map(line => [line, normalOver(line, mu, sigma)]));
  const main = (book, line, chance = 0.5) => ladder(book, [[line, chance]]);
  const rows = [
    ...bovada.map(item => ({...item, player: 'Joe Burrow', eventId: event})),
    ...main('fanduel', 281.5).map(item => ({...item, player: 'Joe Burrow', eventId: event})),
    ...main('draftkings', 283.5).map(item => ({...item, player: 'Joe Burrow', eventId: event})),
    ...main('betmgm', 286.5).map(item => ({...item, player: 'Joe Burrow', eventId: event})),
    ...main('betrivers', 287.5).map(item => ({...item, player: 'Joe Burrow', eventId: event})),
  ];
  const question = 'Which books have the best price on Joe Burrow over 282.5 passing yards?';
  const text = answerPropConsensus(rows, question, [{name: 'Joe Burrow'}], record);
  assert.match(text, /Best price vs other books:/);
  assert.match(text, /no book currently pays meaningfully above the fair price/);
  assert.match(text, /282\.5/);
  assert.match(text, /from 5 books at other lines/);
  assert.match(text, /Saved prices:.*FanDuel Over 281\.5/);
  assert.match(text, /DraftKings Over 283\.5/);
  assert.match(text, /BetMGM Over 286\.5/);
  assert.match(text, /BetRivers Over 287\.5/);
  assert.match(text, /Bovada Over /);
  assert.match(text, /This is a comparison, not a pick/);
  assert.doesNotMatch(text, /A different line is not treated as the same chance/);
  assert.doesNotMatch(text, /unavailable/);
  const rich = rows.map(item => item.book === 'draftkings' && item.outcome === 'Over' ? {...item, decimal: 2.3} : item);
  const named = answerPropConsensus(rich, question, [{name: 'Joe Burrow'}], record);
  assert.match(named, /DraftKings, Joe Burrow Over 283\.5/);
  assert.match(named, /at other lines/);
  assert.doesNotMatch(named, /A different line is not treated as the same chance/);
});

test('the same-line sentence is unchanged when there is no cross-line price', () => {
  const base = 'Best price vs other books: unavailable. Fewer than 3 books. This is a comparison, not a pick. Record.';
  assert.equal(applyCrossText(base, []), base);
  const text = applyCrossText(base, ['DraftKings, Brock Purdy Under 250.5 at +130 (decimal 2.3), fair chance 60.0% from 3 books at other lines, price saved 2026-11-28T18:00:00Z.'], {scored: 0});
  assert.match(text, /^Best price vs other books: DraftKings/);
  assert.match(text, /Prop-crossline closing-line record: 0 scored bets/);
});
