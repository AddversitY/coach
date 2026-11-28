import test from 'node:test';
import assert from 'node:assert/strict';
import {asksForecastContext, forecastContext, forecastNote, windContext} from './wind-context.mjs';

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

test('the sentence is added only on passing, kicking and total questions', () => {
  const observations = [{kind: 'weather', eventId: 'g', value: {context: forecastContext({wind: 16, temp: 40, rain: 0})}}];
  assert.match(forecastNote(observations, 'What is the game total?', 'g'), /16 mph/);
  assert.match(forecastNote(observations, 'Josh Allen passing yards', 'g'), /The chance is not changed/);
  assert.match(forecastNote(observations, 'kicker field goals', 'g'), /40 F/);
  assert.equal(forecastNote(observations, 'Who covers the spread?', 'g'), null);
  assert.equal(forecastNote(observations, 'What is the game total?'), null);
  assert.equal(asksForecastContext('injury report'), false);
});
