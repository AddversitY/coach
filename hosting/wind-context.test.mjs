import test from 'node:test';
import assert from 'node:assert/strict';
import {asksForecastContext, eventIdFromQuestion, forecastContext, forecastNote, windContext} from './wind-context.mjs';

test('an outdoor forecast names wind, temperature and rain and does not change the chance', () => {
  const text = forecastContext({wind: 18, temp: 48, rain: 1.2, roof: 'outdoors'});
  assert.match(text, /18 mph wind/);
  assert.match(text, /48 F/);
  assert.match(text, /1.2 mm rain/);
  assert.match(text, /Passing, kicking, and the game total/);
  assert.match(text, /The chance is not changed/);
  assert.match(text, /comparison, not a pick/);
  assert.match(forecastContext({wind: 12, temp: 70, rain: 0, roof: 'open'}), /0 mm rain/);
  assert.match(forecastContext({wind: 18}), /temperature unavailable/);
  assert.match(forecastContext({wind: 18}), /rain unavailable/);
  assert.equal(forecastContext({wind: 22, temp: 30, rain: 4, roof: 'dome'}), null);
  assert.equal(windContext('18 mph', 'closed'), null);
});

test('the sentence is added on passing, kicking, total, and plain weather questions', () => {
  const observations = [{kind: 'weather', eventId: 'g', value: {context: forecastContext({wind: 16, temp: 40, rain: 0})}}];
  assert.match(forecastNote(observations, 'What is the game total?', 'g'), /16 mph/);
  assert.match(forecastNote(observations, 'Josh Allen passing yards', 'g'), /The chance is not changed/);
  assert.match(forecastNote(observations, 'kicker field goals', 'g'), /40 F/);
  assert.match(forecastNote(observations, 'What is the wind?', 'g'), /16 mph/);
  assert.match(forecastNote(observations, 'What is the temperature?', 'g'), /40 F/);
  assert.match(forecastNote(observations, 'Will it rain?', 'g'), /0 mm rain/);
  assert.equal(forecastNote(observations, 'Who covers the spread?', 'g'), null);
  assert.equal(forecastNote(observations, 'What is the game total?'), null);
  assert.equal(asksForecastContext('injury report'), false);
  assert.equal(asksForecastContext('What is the weather?'), true);
});

test('a question names the game when no event id is sent, and stored wind is not invented', () => {
  const events = [
    {id: 'nflverse:2026_13_TEN_JAX', away: 'Tennessee Titans', home: 'Jacksonville Jaguars', awayCode: 'TEN', homeCode: 'JAX'},
    {id: 'nflverse:2026_13_NO_CIN', away: 'New Orleans Saints', home: 'Cincinnati Bengals', awayCode: 'NO', homeCode: 'CIN'},
  ];
  const observations = [
    {kind: 'weather', eventId: 'nflverse:2026_13_TEN_JAX', observedAt: '2026-11-28T18:00:00Z', value: {windSpeed: '9 mph', temperature: 65, unit: 'F'}},
    {kind: 'weather', eventId: 'nflverse:2026_13_NO_CIN', observedAt: '2026-11-28T18:00:00Z', value: {windSpeed: '20 mph', temperature: 40}},
  ];
  const text = forecastNote(observations, 'Titans at Jaguars passing yards', null, events);
  assert.match(text, /9 mph wind/);
  assert.match(text, /65 F/);
  assert.match(text, /The chance is not changed/);
  const wind = forecastNote(observations, 'What is the wind for the Titans at Jaguars?', null, events);
  assert.match(wind, /9 mph wind/);
  assert.match(wind, /65 F/);
  assert.doesNotMatch(text, /20 mph/);
  assert.equal(forecastNote([{kind: 'weather', eventId: 'nflverse:2026_13_TEN_JAX', value: {notice: 'none'}}], 'Titans at Jaguars game total', null, events), null);
  assert.equal(forecastNote(observations, 'passing yards', null, events), null);
  assert.equal(eventIdFromQuestion('Titans at Jaguars', events), 'nflverse:2026_13_TEN_JAX');
});
