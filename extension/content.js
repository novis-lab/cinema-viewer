'use strict';
const HISTORY_STATE_KEY='cvHistoryImport', HISTORY_BUFFER_KEY='cvHistoryBuffer', HISTORY_MAX=3000;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function localPost(path,body){const result=await chrome.runtime.sendMessage({type:'CV_API',path,body});if(result?.ok===false)throw new Error(result.error||'Cinema Viewer ne répond pas.');return result;}
let collector={running:false,stop:false,items:[],seen:new Set(),scrolls:0};
async function persist(extra={}){
  const state={running:collector.running,collected:collector.items.length,max:HISTORY_MAX,scrolls:collector.scrolls,updatedAt:new Date().toISOString(),...extra};
  await chrome.storage.local.set({[HISTORY_STATE_KEY]:state});
}
async function buffer(){await chrome.storage.local.set({[HISTORY_BUFFER_KEY]:collector.items});}
async function loadBuffer(){
  const d=await chrome.storage.local.get([HISTORY_BUFFER_KEY,HISTORY_STATE_KEY]);
  collector.items=(Array.isArray(d[HISTORY_BUFFER_KEY])?d[HISTORY_BUFFER_KEY]:[]).slice(0,HISTORY_MAX);
  collector.seen=new Set(collector.items.map(x=>CVExtract.videoId(x.url)).filter(Boolean));
  collector.scrolls=Number(d[HISTORY_STATE_KEY]?.scrolls||0);
}
// A newly opened search tab must NOT cancel a running history import.
if(location.pathname==='/feed/history'){
  chrome.storage.local.get(HISTORY_STATE_KEY).then(async d=>{
    if(d[HISTORY_STATE_KEY]?.running && !collector.running){
      const s=d[HISTORY_STATE_KEY];
      await chrome.storage.local.set({[HISTORY_STATE_KEY]:{...s,running:false,status:'ready',message:'Récupération interrompue. Le tampon enregistré reste importable.'}});
    }
  });
}
async function collect(fresh=false){
  if(collector.running)return;
  if(location.pathname!=='/feed/history')throw new Error('Ouvre l’historique YouTube.');
  collector.running=true;collector.stop=false;
  try{
    if(fresh){collector.items=[];collector.seen.clear();collector.scrolls=0;window.scrollTo(0,0);await buffer();await sleep(500);}
    else await loadBuffer();
    await persist({status:'running',message:'Récupération en cours. Tu peux arrêter quand tu veux.'});
    let stable=0,lastPersisted=collector.items.length;
    for(let n=0;n<5000&&!collector.stop&&collector.items.length<HISTORY_MAX;n++){
      const visible=CVExtract.page({useInitial:false});let added=0;
      for(const v of visible){
        if(collector.items.length>=HISTORY_MAX)break;
        if(collector.seen.has(v.youtube_id))continue;
        collector.seen.add(v.youtube_id);
        collector.items.push({...v,metadata:{...v.metadata,imported_from_history:true,approximate_date:true,history_rank:collector.items.length}});
        added++;
      }
      stable=added?0:stable+1;
      if(collector.items.length-lastPersisted>=25){await buffer();lastPersisted=collector.items.length;}
      await persist({status:'running',message:`${collector.items.length.toLocaleString('fr-FR')} vidéos récupérées`});
      if(stable>=14||collector.stop||collector.items.length>=HISTORY_MAX)break;
      collector.scrolls++;window.scrollTo(0,document.documentElement.scrollHeight);await sleep(650);
    }
    collector.running=false;await buffer();
    await persist({status:'ready',message:collector.items.length>=HISTORY_MAX?'3 000 vidéos prêtes à importer.':`${collector.items.length.toLocaleString('fr-FR')} vidéos prêtes à importer.`});
  }catch(e){collector.running=false;await buffer().catch(()=>{});await persist({status:'error',message:String(e.message||e)});}
}
async function stop(){collector.stop=true;await persist({status:'stopping',message:'Arrêt et sauvegarde du tampon…'});return {ok:true};}
async function scan(){
  const r=await chrome.runtime.sendMessage({type:'SCAN_TAB'});
  if(!r?.ok)throw new Error(r?.error||'Impossible de lire cette page.');
  await localPost('/api/import/candidates',{items:r.items||[]});
  return {ok:true,count:r.items?.length||0};
}
chrome.runtime.onMessage.addListener((msg,_sender,reply)=>{
  (async()=>{try{
    if(msg.type==='START_HISTORY'){collect(Boolean(msg.fresh));return reply({ok:true});}
    if(msg.type==='STOP_HISTORY')return reply(await stop());
    if(msg.type==='HISTORY_STATUS'){const d=await chrome.storage.local.get(HISTORY_STATE_KEY);return reply({ok:true,state:d[HISTORY_STATE_KEY]||null});}
    if(msg.type==='SCAN_PAGE')return reply(await scan());
    reply({ok:false,error:'Action inconnue.'});
  }catch(e){reply({ok:false,error:String(e.message||e)});}})();return true;
});
// Only a real /watch player. Searches, metadata fetches and embeds do not count.
let watch={id:'',elapsed:0,lastPosition:0,lastClock:0,lastSent:0,payload:null};
function watchPayload(){return watch.elapsed>=.1&&watch.payload?{...watch.payload,watched_seconds:watch.elapsed,client_at:Date.now()}:null;}
async function sendWatch(){const payload=watchPayload();if(payload)await localPost('/api/watch',payload).catch(()=>{});}
function watchTick(){
  if(location.pathname!=='/watch'){if(watch.id){sendWatch();watch={id:'',elapsed:0,payload:null};}return;}
  const id=CVExtract.videoId(location.href),v=document.querySelector('video.html5-main-video');
  if(!id||!v)return;
  const clock=performance.now()/1000,ad=document.querySelector('#movie_player')?.classList.contains('ad-showing');
  if(watch.id!==id){if(watch.id)sendWatch();watch={id,elapsed:0,lastPosition:v.currentTime,lastClock:clock,lastSent:0,payload:null};}
  const dt=clock-watch.lastClock,progress=v.currentTime-watch.lastPosition;
  if(!ad&&!v.paused&&!v.seeking&&progress>0&&progress<dt*Math.max(3,v.playbackRate+1)+1&&dt<5)watch.elapsed+=Math.min(dt,progress/Math.max(.25,v.playbackRate));
  watch.lastPosition=v.currentTime;watch.lastClock=clock;
  if(ad)return; // Never save an advertisement's title, duration or position.
  const title=CVExtract.cleanTitle(document.querySelector('h1 yt-formatted-string,h1.ytd-watch-metadata')?.textContent)||CVExtract.cleanTitle(document.title.replace(/ - YouTube$/,''));
  watch.payload={youtube_id:id,url:`https://www.youtube.com/watch?v=${id}`,title,
    channel:document.querySelector('#owner ytd-channel-name a,#upload-info ytd-channel-name a')?.textContent?.trim()||'',
    thumbnail:`https://i.ytimg.com/vi/${id}/hqdefault.jpg`,duration_seconds:Number.isFinite(v.duration)?Math.round(v.duration):null,
    position_seconds:Number.isFinite(v.currentTime)?v.currentTime:0,total_seconds:Number.isFinite(v.duration)?v.duration:0,
    ended:v.ended,metadata:{extractor_version:7,tracked_real_playback:true,...CVExtract.publicationMeta('',document.querySelector('meta[itemprop="datePublished"]')?.content||'','youtube_page')}};
  if(watch.elapsed-watch.lastSent>=5||v.ended&&watch.elapsed>watch.lastSent){watch.lastSent=watch.elapsed;sendWatch();}
}
setInterval(watchTick,1000);
window.addEventListener('yt-navigate-start',()=>sendWatch());
window.addEventListener('pagehide',()=>sendWatch());
document.addEventListener('visibilitychange',()=>{if(document.hidden){watchTick();sendWatch();}});
