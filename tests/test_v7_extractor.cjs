'use strict';
const assert=require('node:assert/strict');const E=require('../extension/extract.js');let count=0;
function test(name,f){f();console.log('PASS '+name);count++;}
test('publication from structured cards keeps source label, not fake date',()=>{
 const out=E.structured({videoRenderer:{videoId:'test0000001',title:{simpleText:'La science du ciel'},publishedTimeText:{simpleText:'il y a 2 jours'}}})[0];
 assert.equal(out.metadata.published_label,'il y a 2 jours');assert.ok(out.metadata.published_observed_at);assert.equal(out.metadata.published_at,undefined);
});
test('publication prefers publishDate over uploadDate for public release',()=>{
 const out=E.playerResponse({videoDetails:{videoId:'test0000001',title:'Une histoire',author:'Ego'},microformat:{playerMicroformatRenderer:{publishDate:'2026-09-20',uploadDate:'2026-09-18'}}},'test0000001');
 assert.equal(out.metadata.published_at,'2026-09-20');assert.equal(out.metadata.published_source,'youtube_publish_date');
});
test('upload date fallback is explicitly sourced',()=>{
 const out=E.playerResponse({videoDetails:{videoId:'test0000001',title:'Une histoire',author:'Ego'},microformat:{playerMicroformatRenderer:{uploadDate:'2026-09-18'}}},'test0000001');
 assert.equal(out.metadata.published_at,'2026-09-18');assert.equal(out.metadata.published_source,'youtube_upload_date');
});
test('date-less page keeps no fabricated date',()=>{const m=E.publicationMeta('123 vues');assert.equal(m.published_at,undefined);assert.equal(m.published_label,undefined);});
test('upcoming premieres are flagged',()=>{
 const r=E.playerResponse({videoDetails:{videoId:'test0000001',title:'Demain',author:'Astre',isUpcoming:true}},'test0000001');assert.equal(r.metadata.is_upcoming,true);
});
test('newest filter follows YouTube own URL rather than guessed internal API',()=>{
 const url=E.sortURL({searchFilterRenderer:{label:{simpleText:'Date de mise en ligne'},navigationEndpoint:{commandMetadata:{webCommandMetadata:{url:'/results?search_query=Ego&sp=TEST'}}}}});assert.equal(url,'https://www.youtube.com/results?search_query=Ego&sp=TEST');
});
test('newest filter reads actual page searchEndpoint',()=>{
 const url=E.sortURL({searchFilterRenderer:{label:{simpleText:'Upload date'},navigationEndpoint:{searchEndpoint:{query:'Astre',params:'ACTUAL-PARAM'}}}});assert.equal(new URL(url).searchParams.get('sp'),'ACTUAL-PARAM');
});
test('sort filter cannot redirect collector to another site',()=>{
 assert.equal(E.sortURL({searchFilterRenderer:{label:{simpleText:'Upload date'},navigationEndpoint:{commandMetadata:{webCommandMetadata:{url:'https://evil.example/results'}}}}}), '');
 assert.equal(E.sortURL({searchFilterRenderer:{label:{simpleText:'Relevance'},navigationEndpoint:{searchEndpoint:{query:'test',params:'x'}}}}),'');
});
console.log(count+' V7 extraction tests passed');
