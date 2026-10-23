'use strict';
const test=require('node:test'), assert=require('node:assert/strict');
const s=require('../extension/schedule.js');
process.env.TZ='Europe/Paris';
test('valid sorted unique time slots',()=>{
  assert.deepEqual(s.slots({search_times:['20:30','08:00','20:30','99:01']}),['08:00','20:30']);
  assert.deepEqual(s.slots({search_times:'["21:05"]'}),['21:05']);
  assert.deepEqual(s.slots({evening_hour:'20',evening_minute:'30'}),['20:30']);
});
test('future alarm to the minute, not reset to an arbitrary default',()=>{
  let d=new Date('2026-09-23T19:48:30+02:00');
  assert.equal(new Date(s.next('20:15',d)).toISOString(),'2026-09-23T18:15:00.000Z');
  assert.equal(new Date(s.next('19:30',d)).toISOString(),'2026-09-24T17:30:00.000Z');
});
test('only the latest missed slot within four hours',()=>{
  let d=new Date('2026-09-23T21:10:00+02:00');
  assert.equal(s.latestDue(['18:00','19:30','20:30'],d).local_slot,'20:30');
  assert.equal(s.latestDue(['12:00'],d),null);
});
test('catch up crosses midnight',()=>{
  let d=new Date('2026-09-24T00:10:00+02:00');
  assert.equal(s.latestDue(['23:30'],d).occurrence,'2026-09-23T21:30:00.000Z');
});
test('new settings do not immediately execute yesterday’s slot',()=>{
  let d=new Date('2026-09-23T21:10:00+02:00');
  assert.equal(s.latestDue(['20:30'],d,14400000,d.getTime()),null);
});
test('disabled catch-up only accepts a short delivery delay',()=>{
  let d=new Date('2026-09-23T21:10:00+02:00');
  assert.equal(s.latestDue(['20:30'],d,300000),null);
});
test('DST changes preserve the local hour',()=>{
  let d=new Date('2026-10-24T21:00:00+02:00');
  let target=new Date(s.next('20:30',d));
  assert.equal(target.getHours(),20);assert.equal(target.getMinutes(),30);
  assert.equal(target.toISOString(),'2026-10-25T19:30:00.000Z');
});
