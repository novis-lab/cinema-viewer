'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const {diverse,key}=require('../extension/discovery.js');
const v=(n,channel='Same')=>({youtube_id:'id'+n,title:'Vidéo '+n,channel});
test('round-robin gives space to other channels before another from same one',()=>{
 const out=diverse([v(1),v(2),v(3),v(4),v(5,'Other'),v(6,'Third')]);
 assert.deepEqual(out.map(x=>x.youtube_id),['id1','id5','id6','id2','id3']);
});
test('same ID counted once even when renderer duplicates it',()=>{assert.equal(diverse([v(1),v(1,'Other')]).length,1);});
test('caps scan and per-channel budget',()=>{
 const items=Array.from({length:100},(_,i)=>v(i,'Chain '+(i%15)));
 const out=diverse(items,{limit:24,perChannel:2});assert.equal(out.length,24);
 const count={};for(const x of out)count[x.channel]=(count[x.channel]||0)+1;assert.ok(Object.values(count).every(x=>x<=2));
});
test('normalizes @ and accents without substring collisions',()=>{
 assert.equal(key('@Égo'),key('Ego'));assert.notEqual(key('Ego'),key('Lego'));
 assert.equal(diverse([v(1,'@Égo'),v(2,'Ego')],{perChannel:1}).length,1);
});
test('missing channel not silently discarded; empty title rejected',()=>{
 assert.equal(diverse([v(1,''),v(2,''),{...v(3),title:''},{}]).length,2);
});
const {structured}=require('../extension/extract.js');
function renderer(id,title){return {videoRenderer:{videoId:id,title:{runs:[{text:title}]},longBylineText:{runs:[{text:'A chain'}]},lengthText:{simpleText:'12:32'}}};}
test('search extraction omits recommendations shelves and ads',()=>{
 const tree={contents:[renderer('test0000001','Jeu vidéo histoire'),{shelfRenderer:{content:renderer('test0000002','Suggestion non demandée')}},{adSlotRenderer:{content:renderer('test0000003','Annonce')}}]};
 const out=structured(tree,{searchOnly:true});assert.deepEqual(out.map(v=>v.youtube_id),['test0000001']);
});
