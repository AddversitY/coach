import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {marketLinesFor,marketLinesNote} from './market-lines.mjs';

const fixture=JSON.parse(readFileSync(new URL('./fixtures/line-moves.json',import.meta.url)));
const now=Date.parse('2026-12-06T02:40:00Z');

test('saved lines require a fresh document and upcoming kickoff',()=>{
  const rows=marketLinesFor(fixture,'NE','BUF',now);
  assert.equal(rows.find(row=>row.market==='spreads').closeLine,9.5);
  assert.equal(marketLinesFor({...fixture,updatedAt:'2026-12-05T08:39:59Z'},'NE','BUF',now),null);
  assert.equal(marketLinesFor({...fixture,schema:'other'},'NE','BUF',now),null);
  assert.equal(marketLinesFor(fixture,'NE','BUF',Date.parse('2026-12-06T21:25:00Z')),null);
  for(const [stored,asked] of [['LA','LAR'],['LAR','LA']]){
    const rams={...rows[0],home:stored};
    assert.deepEqual(marketLinesFor({...fixture,moves:[rams]},asked,'BUF',now),[rams]);
  }
});

test('saved lines show ET, movement, the away spread and a different Pinnacle line',()=>{
  const min=marketLinesNote(marketLinesFor(fixture,'NE','MIN',now));
  assert.match(min,/Dec 5, 7:52 PM ET/);
  assert.match(min,/Minnesota Vikings -6.5 at New England Patriots, unchanged since Dec 3/);
  assert.match(min,/total 38.5, unchanged/);
  const buf=marketLinesNote(marketLinesFor(fixture,'NE','BUF',now));
  assert.match(buf,/Buffalo Bills -9.5 at New England Patriots, moved from -13.5 since Nov 25, Pinnacle -10/);
  assert.match(buf,/total 44, moved from 44.5/);
  assert.match(buf,/saved prices, not guaranteed current offers.*comparison, not a pick/);
});

test('missing values and moneylines are omitted from the note',()=>{
  const rows=marketLinesFor(fixture,'NE','BUF',now);
  const spread=rows.find(row=>row.market==='spreads');
  const totals=rows.find(row=>row.market==='totals');
  const h2h=rows.find(row=>row.market==='h2h');
  assert.equal(marketLinesNote([h2h,{...totals,closeLine:null}]),null);
  const note=marketLinesNote([{...spread,closeAt:null,openLine:null,pinnacleLine:null},h2h]);
  assert.match(note,/Buffalo Bills -9.5/);
  assert.doesNotMatch(note,/Pinnacle|unchanged|moved from|as of|total|undefined|null|NaN/);
});
