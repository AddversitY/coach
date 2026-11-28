import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {usageContext} from './usage-redistribution.mjs';

test('an injury question gets context and not a new chance', () => {
  const report = {
    affectsServedNumber: false,
    context: 'Context from past games. This does not change the chance. A comparison, not a pick.',
  };
  assert.match(usageContext(report, 'Is the receiver out?'), /does not change the chance/);
  assert.equal(usageContext(report, 'What is the over on receiving yards?'), null);
  assert.equal(usageContext({...report, affectsServedNumber: true}, 'Is the receiver out?'), null);
});

test('the committed redistribution log does not change the served chance', () => {
  const report = JSON.parse(readFileSync(new URL('../assets/usage-redistribution.json', import.meta.url)));
  assert.equal(report.affectsServedNumber, false);
  assert.equal(report.adopted, false);
  assert.match(usageContext(report, 'Who is inactive?'), /does not change the chance/);
});
