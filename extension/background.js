'use strict';
importScripts('extract.js','schedule.js','discovery.js');
const API='http://127.0.0.1:18765';
const VERSION='0.8.0';
const ALARM='cinema-viewer-evening', JOB_ALARM='cinema-viewer-jobs', SYNC_ALARM='cinema-viewer-settings-sync';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function api(path,opts={}) {
  const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),25000);
  try{const r=await fetch(API+path,{headers:{'Content-Type':'application/json'},...opts,signal:ctrl.signal});if(!r.ok)throw new Error((await r.text()).slice(0,300));return await r.json();}
  finally{clearTimeout(timer);}
}
const post=(path,body)=>api(path,{method:'POST',body:JSON.stringify(body)});
async function isActive(job){return (await api(`/api/jobs/${job.id}`)).status==='working';}
async function owned(tabId,marker){const d=await chrome.storage.local.get('cvOwnedTabsV6'),tabs=d.cvOwnedTabsV6||{};if(marker)tabs[tabId]=marker;else delete tabs[tabId];await chrome.storage.local.set({cvOwnedTabsV6:tabs});}
async function closeOwned(tabId,marker){
  try{const tab=await chrome.tabs.get(Number(tabId));if(new URL(tab.url).searchParams.get('cv_collect')===marker)await chrome.tabs.remove(Number(tabId));}catch{}
  await owned(tabId,null);
}
async function waitTab(tabId) {
  for(let i=0;i<35;i++){const t=await chrome.tabs.get(tabId);if(t.status==='complete')return;await sleep(500);}
  throw new Error('YouTube met trop de temps à répondre. Réessaie.');
}
async function scanTab(tabId){
  await chrome.scripting.executeScript({target:{tabId},world:'MAIN',files:['extract.js']});
  const [r]=await chrome.scripting.executeScript({target:{tabId},world:'MAIN',func:()=>globalThis.CVExtract.page()});
  return Array.isArray(r?.result)?r.result:[];
}
async function scrapeTab(url,job){
  const tagged=new URL(url),marker=crypto.randomUUID();tagged.searchParams.set('cv_collect',marker);
  const tab=await chrome.tabs.create({url:tagged.href,active:false});
  await owned(tab.id,marker);
  try{
    await chrome.tabs.update(tab.id,{muted:true});
    await waitTab(tab.id);
    if(job?.payload?.order_by==='newest'){
      await chrome.scripting.executeScript({target:{tabId:tab.id},world:'MAIN',files:['extract.js']});
      const [r]=await chrome.scripting.executeScript({target:{tabId:tab.id},world:'MAIN',func:()=>globalThis.CVExtract.sortURL(globalThis.ytInitialData)});
      if(r?.result){
        const sorted=new URL(r.result);sorted.searchParams.set('cv_collect',marker);
        await chrome.tabs.update(tab.id,{url:sorted.href});await sleep(350);await waitTab(tab.id);
      }
      // If YouTube does not expose its date-sort link, never click random UI.
      // The app still orders only collected publication dates, not import dates.
    }
    const current=await chrome.tabs.get(tab.id);
    if(!current.url?.startsWith('https://www.youtube.com/'))throw new Error('Ouvre YouTube dans ce Chrome et valide la connexion ou le consentement.');
    const all=new Map();
    for(let pass=0;pass<4;pass++){
      if(job && !await isActive(job))return [];
      await sleep(pass===0?900:650);
      for(const v of await scanTab(tab.id))if(v.title)all.set(v.youtube_id,v);
      if(all.size>=48)break;
      await chrome.scripting.executeScript({target:{tabId:tab.id},func:()=>window.scrollBy(0,Math.max(innerHeight,800))});
    }
    if(!all.size)throw new Error('Aucun résultat lisible. Ouvre YouTube dans ce Chrome, vérifie le consentement puis réessaie.');
    return [...all.values()].slice(0,80);
  }finally{await closeOwned(tab.id,marker);}
}
async function resolveSearch(job){
  const p=job.payload||{};
  const url=job.kind==='home_scan'?'https://www.youtube.com/':`https://www.youtube.com/results?search_query=${encodeURIComponent(p.query||'documentaire')}`;
  let items=await scrapeTab(url,job);
  if(!await isActive(job))return;
  if(p.diverse_results)items=CVDiscovery.diverse(items,{limit:Number(p.limit)||24,perChannel:Number(p.per_channel_limit)||3});
  // Enrich a bounded subset with page metadata: keywords and YouTube's broad
  // category help distinguish genres/subjects without playing a video or using the Data API.
  const enrichCount=p.order_by==='newest'?12:p.result_kind==='film'?10:8;
  for(let i=0;i<Math.min(items.length,enrichCount);i++){
    if(!await isActive(job))return;
    try{const details=await fetchMetadata(items[i].youtube_id);if(details?.title)items[i]={...items[i],...details,duration_seconds:details.duration_seconds||items[i].duration_seconds,metadata:{...items[i].metadata,...details.metadata}};}
    catch{break;} // Keep useful search results when metadata pages are unavailable.
    await sleep(350);
  }
  // Do NOT infer "film" from the query. Server classifies actual video metadata.
  items=items.slice(0,Math.min(80,Number(p.limit||36))).map(v=>({...v,metadata:{...v.metadata,discovery_query:p.query||'',collected_at:new Date().toISOString()}}));
  await post('/api/jobs/search-result',{job_id:job.id,request_id:p.request_id||'',items});
}
async function fetchMetadata(id){
  if(!/^[\w-]{11}$/.test(id))return null;
  const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),14000);
  try{
    const r=await fetch(`https://www.youtube.com/watch?v=${encodeURIComponent(id)}`,{credentials:'include',signal:ctrl.signal});
    if(!r.ok)throw new Error('YouTube HTTP '+r.status);
    if(!r.url.startsWith('https://www.youtube.com/'))throw new Error('Consentement YouTube nécessaire.');
    return CVExtract.playerHTML(await r.text(),id);
  }finally{clearTimeout(timer);}
}
async function resolveRepair(job){
  const items=[],failed=[];
  for(const id of job.payload.ids||[]){
    if(!await isActive(job))return;
    try{const v=await fetchMetadata(id);if(v?.title)items.push(v);else failed.push(id);}catch(e){
      // A connectivity/consent failure should be retryable, not poison 3,000 rows.
      if(items.length)await post('/api/jobs/metadata-result',{job_id:job.id,items,failed_ids:failed});
      throw e;
    }
    await sleep(400);
  }
  await post('/api/jobs/metadata-result',{job_id:job.id,items,failed_ids:failed});
}
async function resolveTrailer(job){
  const title=job.payload.film_title;
  const items=await scrapeTab(`https://www.youtube.com/results?search_query=${encodeURIComponent(title+' bande annonce officielle')}`,job);
  if(!await isActive(job))return;
  const words=CVExtract.normal(title).split(/\W+/).filter(w=>w.length>2);
  const scored=items.filter(x=>/bande.?annonce|official trailer|trailer officiel/i.test(x.title)).map(x=>({v:x,hits:words.filter(w=>CVExtract.normal(x.title).includes(w)).length})).sort((a,b)=>b.hits-a.hits);
  const best=scored[0];
  if(!best || best.hits<Math.max(1,Math.ceil(words.length*.6)))throw new Error('Bande-annonce correspondante non trouvée. Aucun résultat choisi au hasard.');
  await post('/api/jobs/trailer-result',{job_id:job.id,film_title:title,trailer_url:best.v.url,thumbnail:best.v.thumbnail,metadata:best.v.metadata||{},duration_seconds:best.v.duration_seconds||null});
}
let working=false;
async function workJobs(){
  if(working)return;
  working=true;
  try{
    for(let i=0;i<300;i++){
      let job;
      try{job=(await api('/api/jobs/next?client_version='+VERSION)).job;}catch{return;}
      if(!job)return;
      try{
        if(job.kind==='youtube_search'||job.kind==='home_scan')await resolveSearch(job);
        else if(job.kind==='metadata_repair')await resolveRepair(job);
        else if(job.kind==='trailer_search')await resolveTrailer(job);
        else throw new Error('Type de tâche inconnu.');
      }catch(e){console.warn('Cinema Viewer:',e.message);await post('/api/jobs/fail',{job_id:job.id,error:String(e.message||e).slice(0,400)}).catch(()=>{});}
    }
  }finally{working=false;completeNotifications().catch(()=>{});}
}
let scheduleBusy=false;
const SLOT_PREFIX='cinema-viewer-slot-';
async function syncSchedule(){
  if(scheduleBusy)return;scheduleBusy=true;
  try{
    const settings=await api('/api/settings'),times=CVSchedule.slots(settings),enabled=String(settings.auto_discovery)==='1';
    const signature=JSON.stringify({times,enabled,catchUp:settings.schedule_catch_up});
    const saved=await chrome.storage.local.get(['cvScheduleSignature','cvScheduleConfiguredAt','cvScheduleDone']);
    let configuredAt=Number(saved.cvScheduleConfiguredAt||Date.now());
    if(saved.cvScheduleSignature!==signature){configuredAt=Date.now();await chrome.storage.local.set({cvScheduleSignature:signature,cvScheduleConfiguredAt:configuredAt});}
    const alarms=await chrome.alarms.getAll();
    for(const alarm of alarms){if(alarm.name===ALARM||alarm.name.startsWith(SLOT_PREFIX)&&(!enabled||!times.includes(alarm.name.slice(SLOT_PREFIX.length))))await chrome.alarms.clear(alarm.name);}
    if(!enabled)return;
    const now=new Date(),horizon=String(settings.schedule_catch_up??'1')==='1'?4*3600000:5*60000;
    const due=CVSchedule.latestDue(times,now,horizon,configuredAt),done=saved.cvScheduleDone||{};
    if(due&&!done[due.occurrence]){
      const response=await post('/api/schedule/run',{occurrence:due.occurrence,local_slot:due.local_slot});
      if(response.ok){
        done[due.occurrence]=Date.now();
        await chrome.storage.local.set({cvScheduleDone:Object.fromEntries(Object.entries(done).sort((a,b)=>b[1]-a[1]).slice(0,100))});
        if(response.request_id){
          const stored=await chrome.storage.local.get('cvScheduleNotifications'),pending=stored.cvScheduleNotifications||{};
          pending[response.request_id]=Date.now();await chrome.storage.local.set({cvScheduleNotifications:pending});
          workJobs();
        }
      }
    }
    // Never clear/recreate a still-pending alarm merely because a settings sync ran.
    for(const slot of times){const name=SLOT_PREFIX+slot,alarm=await chrome.alarms.get(name);
      if(!alarm||alarm.scheduledTime<=now.getTime())await chrome.alarms.create(name,{when:CVSchedule.next(slot,now)});
    }
  }catch(e){console.debug('Cinema Viewer: horaires en attente du serveur.',e.message);}
  finally{scheduleBusy=false;}
}
async function completeNotifications(){
  const saved=await chrome.storage.local.get('cvScheduleNotifications'),pending=saved.cvScheduleNotifications||{};
  for(const [rid,created] of Object.entries(pending)){
    try{
      const status=await api('/api/discovery/status/'+rid);
      if(status.finished||Date.now()-created>86400000){
        if(status.done&&status.imported)await chrome.notifications.create('cv-result-'+rid,{type:'basic',iconUrl:'icon-128.png',title:'Cinema Viewer',message:'Ta recherche est prête. Ouvre ta salle puis « Voir ma nouvelle sélection ».'});
        delete pending[rid];
      }
    }catch{}
  }
  await chrome.storage.local.set({cvScheduleNotifications:pending});
}
// Persist external YouTube watch events before delivering them to the local API.
async function queueWatch(body){
  const saved=await chrome.storage.local.get('cvPendingWatches'),pending=saved.cvPendingWatches||{};
  pending[body.url]=body;
  await chrome.storage.local.set({cvPendingWatches:Object.fromEntries(Object.entries(pending).sort((a,b)=>(b[1].client_at||0)-(a[1].client_at||0)).slice(0,60))});
  await flushWatches();return {ok:true};
}
let flushingWatches=false;
async function flushWatches(){
  if(flushingWatches)return;flushingWatches=true;
  try{
    const saved=await chrome.storage.local.get('cvPendingWatches');
    for(const [url,body] of Object.entries(saved.cvPendingWatches||{})){
      try{
        await post('/api/watch',body);
        const fresh=await chrome.storage.local.get('cvPendingWatches'),pending=fresh.cvPendingWatches||{};
        if(pending[url]?.client_at===body.client_at){delete pending[url];await chrome.storage.local.set({cvPendingWatches:pending});}
      }catch{break;}
    }
  }finally{flushingWatches=false;}
}

async function ensureAlarms(){
  if(!await chrome.alarms.get(JOB_ALARM))await chrome.alarms.create(JOB_ALARM,{delayInMinutes:1,periodInMinutes:1});
  if(!await chrome.alarms.get(SYNC_ALARM))await chrome.alarms.create(SYNC_ALARM,{delayInMinutes:2,periodInMinutes:60});
}
let ws=null,ping=null,retry=null;
function connectSocket(){
  if(ws && [0,1].includes(ws.readyState))return;
  try{
    ws=new WebSocket('ws://127.0.0.1:18765/ws/extension');
    ws.onopen=()=>{ws.send(JSON.stringify({type:'hello',version:VERSION}));clearInterval(ping);ping=setInterval(()=>{try{ws.send('ping');}catch{}},20000);workJobs();syncSchedule();flushWatches();};
    ws.onmessage=e=>{try{const type=JSON.parse(e.data).type;if(type==='jobs_available')workJobs();else if(type==='settings_changed')syncSchedule();}catch{}};
    ws.onclose=()=>{clearInterval(ping);clearTimeout(retry);retry=setTimeout(connectSocket,5000);};
    ws.onerror=()=>{try{ws.close();}catch{}};
  }catch{clearTimeout(retry);retry=setTimeout(connectSocket,5000);}
}
// Only our content scripts can request these narrowly-scoped local operations.
const RELAY_PATHS=new Set(['/api/import/candidates','/api/import/history/replace','/api/watch']);
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  (async()=>{
    try{
      if(msg?.type==='CV_API' && RELAY_PATHS.has(msg.path))return reply(await (msg.path==='/api/watch'?queueWatch(msg.body):post(msg.path,msg.body)));
      if(msg?.type==='SCAN_TAB')return reply({ok:true,items:await scanTab(sender.tab?.id||msg.tabId)});
      if(msg?.type==='SMART_DISCOVERY'){
        const settings=await api('/api/settings');const result=await post('/api/discovery/request',{...(settings.discovery_intent||{}),category:'all',persist_intent:false});workJobs();return reply({ok:true,result});
      }
      if(msg?.type==='REPAIR_METADATA'){const result=await post('/api/repair/request',{limit:30});workJobs();return reply({ok:true,result});}
      reply({ok:false,error:'Message inconnu.'});
    }catch(e){reply({ok:false,error:String(e.message||e)});}
  })();
  return true;
});
async function start(){
  // Close only tabs previously created by this extension, never the user's tabs.
  const old=await chrome.storage.local.get('cvOwnedTabsV6');
  for(const [id,marker] of Object.entries(old.cvOwnedTabsV6||{}))await closeOwned(id,marker);
  // Legacy IDs without a marker are not safe to close after a Chrome restart.
  await chrome.storage.local.remove('cvOwnedTabs');
  syncSchedule();ensureAlarms();connectSocket();
}
chrome.runtime.onInstalled.addListener(()=>{syncSchedule();ensureAlarms();connectSocket();});
chrome.runtime.onStartup.addListener(()=>{syncSchedule();ensureAlarms();connectSocket();});
chrome.alarms.onAlarm.addListener(a=>{if(a.name.startsWith(SLOT_PREFIX)||a.name===ALARM)syncSchedule();else if(a.name===JOB_ALARM){connectSocket();workJobs();syncSchedule();flushWatches();}else if(a.name===SYNC_ALARM)syncSchedule();});
chrome.notifications.onClicked.addListener(()=>chrome.tabs.create({url:API}));
start();
