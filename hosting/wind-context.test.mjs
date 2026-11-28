import test from 'node:test';
import assert from 'node:assert/strict';
import {windContext} from './wind-context.mjs';

test('15 mph outdoors is context and does not change the chance', () => {
  const text = windContext(18, 'outdoors');
  assert.match(text, /18 mph/);
  assert.match(text, /not changed for the wind/);
  assert.match(text, /comparison, not a pick/);
  assert.equal(windContext(14, 'outdoors'), null);
  assert.equal(windContext(20, 'dome'), null);
  assert.equal(windContext('18 mph', 'closed'), null);
  assert.match(windContext('18 to 22 mph', 'open'), /18 mph/);
});
