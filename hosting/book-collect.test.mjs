import assert from 'node:assert/strict';
import test from 'node:test';
import {attachIdentity, collectSlice, dueCohort, kickerKind, mergeObservations, parseBovada, parseFanduelPage, parseKambiEvent, propKind, slotsToCapture} from './book-collect.mjs';

const NOW = Date.parse('2026-11-21T22:00:00Z');

test('kambi keeps every two-sided line and scales milli-odds', () => {
  const rows = parseKambiEvent({
    events: [{id: 7, start: '2026-11-22T18:00:00Z', awayName: 'IND Colts', homeName: 'HOU Texans'}],
    betOffers: [{eventId: 7, criterion: {englishLabel: 'Total Passing Yards by the Player - Including Overtime'}, outcomes: [
      {englishLabel: 'Over', participant: 'C. J. Stroud', odds: 1400, line: 199500, status: 'OPEN'},
      {englishLabel: 'Under', participant: 'C. J. Stroud', odds: 2700, line: 199500, status: 'OPEN'},
      {englishLabel: 'Over', participant: 'C. J. Stroud', odds: 1910, line: 242500, status: 'OPEN'},
      {englishLabel: 'Under', participant: 'C. J. Stroud', odds: 1910, line: 242500, status: 'OPEN'},
    ]}],
  }, NOW);
  assert.equal(rows.length, 4);
  assert.deepEqual([...new Set(rows.map(row => row.line))].sort(), [199.5, 242.5]);
  assert.equal(rows.find(row => row.line === 242.5).decimal, 1.91);
  assert.equal(rows[0].market, 'player_pass_yds');
});

test('bovada and fanduel keep posted props and drop combos', () => {
  const bovada = parseBovada([{events: [{id: '1', type: 'GAMEEVENT', description: 'Indianapolis Colts @ Houston Texans', startTime: 1795370400000, displayGroups: [{markets: [
    {descriptionKey: 'Total Receptions O/U - Nico Collins', status: 'O', period: {description: 'Game'}, outcomes: [
      {description: 'Over', status: 'O', price: {handicap: '5.5', decimal: '1.87'}},
      {description: 'Under', status: 'O', price: {handicap: '5.5', decimal: '1.95'}},
    ]},
    {descriptionKey: 'Total Longest Reception O/U - Nico Collins', status: 'O', period: {description: 'Game'}, outcomes: [
      {description: 'Over', status: 'O', price: {handicap: '22.5', decimal: '1.90'}},
      {description: 'Under', status: 'O', price: {handicap: '22.5', decimal: '1.90'}},
    ]},
  ]}]}]}], NOW);
  assert.equal(bovada.length, 4);
  assert.deepEqual([...new Set(bovada.map(row => row.market))].sort(), ['player_longest_reception', 'player_receptions']);
  assert.equal(bovada[0].player, 'Nico Collins');
  const fanduel = parseFanduelPage({attachments: {events: {9: {name: 'Indianapolis Colts @ Houston Texans', openDate: '2026-11-22T18:00:00Z'}}, markets: {
    1: {eventId: '9', marketName: 'Nico Collins - Alt Receiving Yds', runners: [{runnerName: 'Over', handicap: 80.5, winRunnerOdds: {trueOdds: {decimalOdds: {decimalOdds: 2.4}}}}]},
    2: {eventId: '9', marketName: 'Nico Collins - Receiving Yds', runners: [
      {runnerName: 'Nico Collins Over', handicap: 74.5, winRunnerOdds: {trueOdds: {decimalOdds: {decimalOdds: 1.87}}}},
      {runnerName: 'Nico Collins Under', handicap: 74.5, winRunnerOdds: {trueOdds: {decimalOdds: {decimalOdds: 1.95}}}},
    ]},
    3: {eventId: '9', marketName: 'Anytime Touchdown Scorer', runners: [
      {runnerName: 'Nico Collins', winRunnerOdds: {trueOdds: {decimalOdds: {decimalOdds: 1.8}}}},
      {runnerName: 'Nico Collins or C.J. Stroud', winRunnerOdds: {trueOdds: {decimalOdds: {decimalOdds: 1.4}}}},
      {runnerName: 'Houston Defense', winRunnerOdds: {trueOdds: {decimalOdds: {decimalOdds: 3.2}}}},
    ]},
  }}}, NOW);
  assert.deepEqual(fanduel.map(row => `${row.market}:${row.player}:${row.line}`).sort(), ['player_anytime_td:Nico Collins:0.5', 'player_reception_yds:Nico Collins:74.5', 'player_reception_yds:Nico Collins:74.5']);
});

test('a name collision uses the team and a 24 hour window is due', () => {
  const players = [{id: '00-0034857', name: 'Josh Allen', team: 'BUF'}, {id: '00-0039000', name: 'Josh Allen', team: 'JAX'}];
  const events = [{id: 'nflverse:2026_12_IND_HOU', awayCode: 'IND', homeCode: 'HOU', startsAt: '2026-11-22T18:00:00Z'}];
  const rows = attachIdentity([{book: 'bovada', eventId: '1', kickoff: '2026-11-22T18:00:00Z', away: 'Indianapolis Colts', home: 'Houston Texans', market: 'player_pass_yds', outcome: 'Over', player: 'Josh Allen', line: 240.5, decimal: 1.91}], players, events);
  assert.equal(rows[0].eventId, 'nflverse:2026_12_IND_HOU');
  assert.equal(rows[0].playerId, undefined);
  const matched = attachIdentity([{...rows[0], player: 'Josh Allen', away: 'Buffalo Bills', home: 'Houston Texans'}], players, [{id: 'nflverse:2026_12_BUF_HOU', awayCode: 'BUF', homeCode: 'HOU', startsAt: '2026-11-22T18:00:00Z'}]);
  assert.equal(matched[0].playerId, '00-0034857');
  assert.deepEqual(slotsToCapture(24 * 60, []), ['T-24h']);
  assert.deepEqual(slotsToCapture(0, []), []);
  const cohort = dueCohort(events, NOW, null);
  assert.equal(cohort.slot, 'T-24h');
  assert.equal(dueCohort(events, NOW, {completed: [cohort.key]}), null);
});

test('a slice makes one polite bovada request and a later price replaces the side', async () => {
  const cohort = {key: 'game|T-24h', slot: 'T-24h', events: [{id: 'nflverse:2026_12_IND_HOU', startsAt: '2026-11-22T18:00:00Z', awayCode: 'IND', homeCode: 'HOU'}]};
  let calls = 0;
  const slice = await collectSlice(null, cohort, [], cohort.events, async () => {
    calls += 1;
    return {status: 200, async text() { return JSON.stringify([{events: [{id: '1', type: 'GAMEEVENT', description: 'Indianapolis Colts @ Houston Texans', startTime: '2026-11-22T18:00:00Z', displayGroups: [{markets: [{descriptionKey: 'Total Receptions O/U - Nico Collins', status: 'O', period: {description: 'Game'}, outcomes: [
      {description: 'Over', status: 'O', price: {handicap: 5.5, decimal: 1.87}},
      {description: 'Under', status: 'O', price: {handicap: 5.5, decimal: 1.95}},
    ]}]}]}]}]); }};
  }, NOW);
  assert.equal(calls, 1);
  assert.equal(slice.fetches, 1);
  assert.equal(slice.cursor.stage, 'betrivers-list');
  assert.equal(slice.rows.length, 2);
  const merged = mergeObservations({observations: [{book: 'bovada', eventId: slice.rows[0].eventId, market: 'player_receptions', player: 'Nico Collins', outcome: 'Over', decimal: 1.5, line: 4.5, at: '2026-11-21T12:00:00Z', kickoff: '2026-11-22T18:00:00Z'}]}, slice.rows, NOW);
  const over = merged.observations.find(row => row.outcome === 'Over');
  assert.equal(over.decimal, 1.87);
  assert.equal(over.line, 5.5);
  assert.equal(merged.observations.some(row => row.line === 4.5), false);
});

test('field goals and kicking points are collected when a book posts them', () => {
  assert.equal(kickerKind('Justin Tucker - Kicking Points'), 'player_kicking_points');
  assert.equal(kickerKind('Field Goals Made'), 'player_field_goals');
  assert.equal(kickerKind('Field Goals'), 'player_field_goals');
  assert.equal(kickerKind('Kicking'), 'player_kicking_points');
  assert.equal(kickerKind('Total Successful Field Goals by the Player - Including Overtime'), 'player_field_goals');
  assert.equal(kickerKind('Total Kicking points by the Player - Including Overtime'), 'player_kicking_points');
  assert.equal(kickerKind('Total Successful Field Goals - Including Overtime'), null);
  assert.equal(kickerKind('Longest Field Goal'), null);
  assert.equal(kickerKind('Passing Yards'), null);
});

test('betrivers field-goal game totals are not stored as nameless player props', () => {
  const side = (label, odds, line, participant) => ({englishLabel: label, participant, odds, line, status: 'OPEN'});
  const offer = (label, outcomes) => ({eventId: 1028824942, criterion: {englishLabel: label}, outcomes});
  const rows = parseKambiEvent({
    events: [{id: 1028824942, start: '2026-12-06T18:00:00Z', awayName: 'DET Lions', homeName: 'ATL Falcons'}],
    betOffers: [
      offer('Total Passing Yards by the Player - Including Overtime', [
        side('Over', 1910, 242500, 'Jared Goff'),
        side('Under', 1910, 242500, 'Jared Goff'),
      ]),
      offer('Total Successful Field Goals - Including Overtime', [
        side('Over', 1500, 2500),
        side('Under', 2350, 2500),
      ]),
      offer('Total Successful Field Goals by the Player - Including Overtime', [
        side('Over', 1830, 1500, 'Jake Bates'),
        side('Under', 1910, 1500, 'Jake Bates'),
      ]),
      offer('Total Successful Field Goals by the Player - Including Overtime', [
        side('Over', 2070, 1500, 'Jake Moody'),
      ]),
      offer('Total Successful Field Goals by the Player - Including Overtime', [
        side('Over', 1830, 1500, ''),
        side('Under', 1910, 1500, ''),
      ]),
      offer('Total Kicking points by the Player - Including Overtime', [
        side('Over', 2050, 8500, 'Jake Bates'),
        side('Under', 1760, 8500, 'Jake Bates'),
      ]),
      offer('Total Kicking points by the Player - Including Overtime', [
        side('Over', 1930, 6500),
        side('Under', 1870, 6500),
      ]),
      offer('Total Successful Field Goals by the Player - First Half', [
        side('Over', 1450, 500, 'Jake Moody'),
        side('Under', 2500, 500, 'Jake Moody'),
      ]),
    ],
  }, NOW);
  const kickers = rows.filter(row => row.market === 'player_field_goals' || row.market === 'player_kicking_points');
  assert.equal(kickers.length, 4);
  assert.deepEqual(kickers.map(row => `${row.market}:${row.player}:${row.outcome}:${row.line}`).sort(), [
    'player_field_goals:Jake Bates:Over:1.5',
    'player_field_goals:Jake Bates:Under:1.5',
    'player_kicking_points:Jake Bates:Over:8.5',
    'player_kicking_points:Jake Bates:Under:8.5',
  ]);
  assert.equal(kickers.every(row => row.player.trim()), true);
  assert.equal(rows.some(row => row.market === 'player_field_goals' && row.line === 2.5), false);
  assert.equal(rows.some(row => row.player === ''), false);
  assert.equal(rows.filter(row => row.market === 'player_pass_yds').length, 2);
  assert.equal(rows.find(row => row.market === 'player_pass_yds').player, 'Jared Goff');
});

test('fanduel asks for the kicking tab', async () => {
  const cohort = {key: 'game|T-24h', slot: 'T-24h', events: [{id: 'nflverse:2026_13_TEN_JAX', startsAt: '2026-11-22T18:00:00Z', awayCode: 'TEN', homeCode: 'JAX'}]};
  const cursor = {key: cohort.key, slot: 'T-24h', stage: 'fanduel', cursor: 0, games: [{id: '9', kickoff: '2026-11-22T18:00:00Z'}], cohort: cohort.events, completed: [], retried: false};
  const urls = [];
  await collectSlice(cursor, cohort, [], cohort.events, async url => {
    urls.push(String(url));
    return {status: 200, async text() { return '{"attachments":{"events":{},"markets":{}}}'; }};
  }, NOW);
  assert.equal(urls.some(url => url.includes('tab=kicking-props')), true);
  assert.equal(urls.some(url => url.includes('tab=passing-props')), true);
});

test('unambiguous labels map to new player-prop keys and period markets stay out', () => {
  assert.equal(propKind('Total Rushing Attempts by the Player - Including Overtime'), 'player_rush_attempts');
  assert.equal(propKind('Total Tackles and Assists by the Player - Including Overtime'), 'player_tackles_assists');
  assert.equal(propKind('Longest Reception by the Player - Including Overtime'), 'player_longest_reception');
  assert.equal(propKind('Longest Rush O/U - Bijan Robinson'), 'player_longest_rush');
  assert.equal(propKind('Anytime Touchdown Scorer'), 'player_anytime_td');
  assert.equal(propKind('Joe Burrow - To Score a TD'), 'player_anytime_td');
  assert.equal(propKind('Pass Attempts O/U'), 'player_pass_attempts');
  assert.equal(propKind('Rushing Attempts O/U'), 'player_rush_attempts');
  assert.equal(propKind('First Touchdown Scorer'), null);
  assert.equal(propKind('To Score 2+ Touchdowns'), null);
  assert.equal(propKind('Player to score a touchdown in the 1st half'), null);
  assert.equal(propKind('Longest Field Goal'), null);
});

test('bovada anytime TD and kambi rush attempts are kept', () => {
  const bovada = parseBovada([{events: [{id: '1', type: 'GAMEEVENT', description: 'Tennessee Titans @ Jacksonville Jaguars', startTime: 1795370400000, displayGroups: [{markets: [
    {descriptionKey: 'Anytime Touchdown Scorer', status: 'O', period: {description: 'Game'}, outcomes: [
      {description: 'Tony Pollard', status: 'O', price: {decimal: '1.80'}},
      {description: 'Tony Pollard or Trevor Lawrence', status: 'O', price: {decimal: '1.40'}},
    ]},
  ]}]}]}], NOW);
  assert.deepEqual(bovada.map(row => `${row.market}:${row.player}:${row.line}:${row.outcome}`), ['player_anytime_td:Tony Pollard:0.5:Yes']);

  const kambi = parseKambiEvent({
    events: [{id: 7, start: '2026-11-22T18:00:00Z', awayName: 'TEN', homeName: 'JAX'}],
    betOffers: [{eventId: 7, criterion: {englishLabel: 'Total Rushing Attempts by the Player - Including Overtime'}, outcomes: [
      {englishLabel: 'Over', participant: 'Tony Pollard', odds: 1910, line: 14500, status: 'OPEN'},
      {englishLabel: 'Under', participant: 'Tony Pollard', odds: 1910, line: 14500, status: 'OPEN'},
    ]}],
  }, NOW);
  assert.equal(kambi.length, 2);
  assert.equal(kambi[0].market, 'player_rush_attempts');
  assert.equal(kambi[0].line, 14.5);

  const fanduel = parseFanduelPage({attachments: {events: {9: {name: 'Tennessee Titans @ Jacksonville Jaguars', openDate: '2026-11-22T18:00:00Z'}}, markets: {
    1: {eventId: '9', marketName: 'Tony Pollard - To Score a TD', runners: [
      {runnerName: 'Yes', winRunnerOdds: {trueOdds: {decimalOdds: {decimalOdds: 1.7}}}},
    ]},
  }}}, NOW);
  assert.deepEqual(fanduel.map(row => `${row.market}:${row.player}:${row.outcome}`), ['player_anytime_td:Tony Pollard:Yes']);
});

