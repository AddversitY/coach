import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {starUnderAdopted, starUnderText} from './star-unders.mjs';

test('star unders are not shown, even when the saved under won', () => {
  assert.equal(starUnderText(), null);
  assert.equal(starUnderAdopted({adopted: false, shown: false, clv: {n: 400, mean: 0.05, low: 0.02, passes: true}}), false);
  assert.equal(starUnderText({profit: 0.2}), null);
});

test('the committed log has no closing-line value and is not adopted', () => {
  const report = JSON.parse(readFileSync(new URL('../assets/star-unders.json', import.meta.url)));
  assert.equal(report.adopted, false);
  assert.equal(report.shown, false);
  assert.equal(report.clv.n, 0);
  assert.equal(report.clv.passes, false);
  assert.ok(report.savedClosingPrices.stars['2025'].n > 0);
});
