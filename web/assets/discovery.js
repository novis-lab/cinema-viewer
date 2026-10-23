/* V8: the entrance, multi-topic discovery and an honest reserve shuffle.
 * Kept separate from playback: a search never creates or restarts a player.
 */
'use strict';
const DISCOVERY_KEY='cv8_discovery_pending';
let intentDraft=null,intentBusy=false;
function readDiscovery(){try{return JSON.parse(localStorage.getItem(DISCOVERY_KEY));}catch{return null;}}
function keepDiscovery(job){try{if(job)localStorage.setItem(DISCOVERY_KEY,JSON.stringify({id:job.id,intent:job.intent,started:job.started,waiting:!!job.waiting}));else localStorage.removeItem(DISCOVERY_KEY);}catch{}}
function roomIntent(){return {mode:state.mode==='films'?'films':'videos',categories:[...state.categories],moods:[...state.moods],query:state.query||'',new_channels_only:!!state.newChannelsOnly,duration_filter:state.settings.duration_filter||'any',order_by:state.orderBy,published_within:state.publishedWithin};}
function setRoomIntent(intent,requestId=''){
  state.mode=intent.mode||'videos';state.categories=intent.categories||[];state.category='all';state.moods=intent.moods||[];state.query=intent.query||'';
  state.newChannelsOnly=!!intent.new_channels_only;state.settings.duration_filter=intent.duration_filter||'any';state.orderBy=intent.order_by||'recommended';state.publishedWithin=intent.published_within||0;
  state.discoveryRequestId=requestId;state.trail=[];state.shuffleRound=0;$('#durationFilter').value=state.settings.duration_filter;
  renderModes();renderCategories();renderIntentSummary();
}
function intentDescription(intent){
  const labels=intent.mode==='films'?state.filmFilters:state.videoFilters;
  const bits=[...(intent.categories||[]).map(c=>labels[c]).filter(Boolean),...(intent.moods||[]).map(m=>state.moodLabels[m]).filter(Boolean)];
  if(intent.query)bits.unshift('« '+intent.query+' »');
  if(intent.new_channels_only)bits.push('Nouvelles chaînes uniquement');
  return bits.join(' · ')||'Découverte variée, plusieurs univers';
}
function renderIntentSummary(){
  const intent=roomIntent();$('#intentSummaryText').textContent=intentDescription(intent);
  $('#intentSummary').hidden=state.mode==='saved';$('#shuffleEmpty').hidden=true;
}
function renderIntentChoices(){
  const cats=intentDraft.mode==='films'?state.filmFilters:state.videoFilters;
  const host=$('#intentCategories');host.replaceChildren();
  for(const [id,label] of Object.entries(cats)){
    if(id==='all')continue;
    const b=document.createElement('button');b.type='button';b.className='intent-chip';b.textContent=label;b.dataset.value=id;b.setAttribute('aria-pressed',String(intentDraft.categories.includes(id)));
    b.onclick=()=>{if(intentDraft.categories.includes(id))intentDraft.categories=intentDraft.categories.filter(c=>c!==id);else if(intentDraft.categories.length<6)intentDraft.categories.push(id);else{$('#intentHint').textContent='Six catégories maximum par séance, pour garder les recherches ciblées.';return;}renderIntentChoices();$('#intentCategories [data-value="'+id+'"]')?.focus({preventScroll:true});};host.appendChild(b);
  }
  const moods=$('#intentMoods');moods.replaceChildren();
  for(const [id,label] of Object.entries(state.moodLabels)){
    const b=document.createElement('button');b.type='button';b.className='intent-chip mood-chip';b.textContent=label;b.dataset.value=id;b.setAttribute('aria-pressed',String(intentDraft.moods.includes(id)));
    b.onclick=()=>{if(intentDraft.moods.includes(id))intentDraft.moods=intentDraft.moods.filter(m=>m!==id);else if(intentDraft.moods.length<3)intentDraft.moods.push(id);else{$('#intentHint').textContent='Jusqu’à trois envies à la fois.';return;}renderIntentChoices();$('#intentMoods [data-value="'+id+'"]')?.focus({preventScroll:true});};moods.appendChild(b);
  }
  $('#intentHint').textContent=intentDraft.categories.length?`${intentDraft.categories.length} catégorie${intentDraft.categories.length>1?'s':''} · les sujets se mélangent, ils ne doivent pas tous être présents dans la même vidéo.`:'Aucune catégorie imposée : je varie les pistes.';
  for(const b of $$('#intentModes button'))b.setAttribute('aria-pressed',String(b.dataset.mode===intentDraft.mode));
}
function openIntention({entry=false}={}){
  stopPreview();if(state.activeWatch&&floatWatch.mode==='full')floatWatch.dock();
  const remembered=state.settings.discovery_intent||{};
  const hasRoom=state.categories.length||state.query||state.moods.length;
  intentDraft={...roomIntent(),...(!hasRoom&&Object.keys(remembered).length?remembered:{})};
  intentDraft.categories=[...(intentDraft.categories||[])];intentDraft.moods=[...(intentDraft.moods||[])];
  $('#intentQuery').value=intentDraft.query||'';$('#intentDuration').value=intentDraft.duration_filter||'any';
  $('#intentFreshness').value=String(intentDraft.published_within||0);$('#intentNewChannels').checked=!!intentDraft.new_channels_only;
  $('#intentIntro').textContent=entry?'Quelques envies, et je m’occupe de chercher. Tu peux aussi entrer directement.':'Change d’envie, recommence une recherche ou explore sans rien choisir.';
  $('#intentSubmit').disabled=false;renderIntentChoices();
  if(!$('#intentDialog').open)$('#intentDialog').showModal();
  // On entry, keep the skip action immediately accessible and don't force typing.
  (entry?$('#intentSkip'):$('#intentQuery')).focus({preventScroll:true});
}
function formIntent(){return {...intentDraft,query:$('#intentQuery').value.trim().slice(0,200),duration_filter:$('#intentDuration').value,
  published_within:Number($('#intentFreshness').value),order_by:$('#intentFreshness').value!=='0'?'newest':'recommended',new_channels_only:$('#intentNewChannels').checked};}
async function submitIntention(e){
  e.preventDefault();if(intentBusy)return;intentBusy=true;$('#intentSubmit').disabled=true;
  try{await beginDiscovery({intent:formIntent()});$('#intentDialog').close();}
  catch(error){$('#intentHint').textContent=error.message;}
  finally{intentBusy=false;$('#intentSubmit').disabled=false;}
}
async function surpriseDiscovery(){
  const intent={...roomIntent(),mode:'videos',categories:[],moods:['surprise'],query:'',published_within:0,order_by:'recommended'};
  if($('#intentDialog').open)$('#intentDialog').close();
  await beginDiscovery({intent});
}
async function beginDiscovery({intent=roomIntent(),persist=true}={}){
  const signature=JSON.stringify(intent);
  if(state.search&&JSON.stringify(state.search.intent)===signature){toast('Cette recherche est déjà en cours. Tu peux suivre les pistes au-dessus de la sélection.');return;}
  if(state.search)await cancelDiscovery();
  const req=await api('/api/discovery/request',{...intent,category:'all',persist_intent:persist});
  if(!req.request_id){toast('Aucune recherche compatible avec ces exclusions. Ajuste les catégories dans Mes goûts.');return;}
  const job={id:req.request_id,intent:req.intent||intent,started:Date.now(),monitoring:false};
  state.search=job;state.pendingDiscovery=null;if(persist)state.settings.discovery_intent=job.intent;keepDiscovery(job);
  $('#applyDiscoveryBtn').hidden=true;$('#discoverBtn').disabled=false;$('#shuffleEmpty').hidden=true;
  if(!state.activeWatch){
    setRoomIntent(job.intent,job.id);state.items=[];renderRail();renderEmpty('Les résultats apparaîtront ici. Tu peux arrêter la recherche sans perdre les vidéos déjà collectées.');
    $('#emptyTitle').textContent='Je prépare ta séance.';saveRoomState(true);
  }
  $('#activity').classList.remove('is-finished');
  activity(true,state.health.extension_connected?'J’explore plusieurs pistes sur YouTube…':'Recherche enregistrée · en attente du Chrome compagnon.',0);
  renderSearchQueries(req.queries||[]);
  monitorDiscovery(job).catch(e=>{if(state.search===job){activity(true,'Connexion interrompue. Le suivi reprendra à ton retour.',0);toast(e.message);}});
}
function renderSearchQueries(queries){
  const host=$('#discoveryQueries');host.replaceChildren();
  for(const q of queries){const li=document.createElement('li');li.textContent=q.query||'';const span=document.createElement('span');span.textContent=({done:'Terminée',working:'En cours',pending:'À suivre',failed:'À vérifier',cancelled:'Arrêtée'})[q.status]||'';li.appendChild(span);host.appendChild(li);}
}
function renderSearchStatus(r){
  $('#activity').classList.toggle('is-finished',!!r.finished);if(r.finished)$('#activity details').open=false;
  const finished=r.done+r.failed+r.cancelled;
  const count=r.new||0,retained=r.retained||0;
  const text=`${finished} / ${r.total} pistes · ${count} nouvelle${count>1?'s':''} dans la bibliothèque · ${retained} retenue${retained>1?'s':''}${r.channels?' · '+r.channels+' chaînes':''}`;
  activity(true,text,r.total?100*finished/r.total:0);renderSearchQueries(r.queries||[]);
}
async function applyDiscovered(job,{partial=false}={}){
  if(state.activeWatch){state.pendingDiscovery=job;job.waiting=true;keepDiscovery(job);$('#applyDiscoveryBtn').hidden=false;return;}
  setRoomIntent(job.intent,job.id);
  const result=await loadSession({autoSearch:false,keep:partial});
  $('#applyDiscoveryBtn').hidden=true;
  if(!partial){acknowledgeDiscovery(job.id);state.pendingDiscovery=null;keepDiscovery(null);if(!result.items?.length)toast('Aucune vidéo ne passe tous tes filtres. Aucun contenu hors sujet n’a été ajouté pour remplir la salle.');}
  return result;
}
async function monitorDiscovery(job){
  if(job.monitoring)return;job.monitoring=true;let showedPartial=false;
  try{
    for(let n=0;n<300&&state.search===job;n++){
      const r=await api('/api/discovery/status/'+job.id);
      if(state.search!==job)return;
      if(!r.total){keepDiscovery(null);state.search=null;activity(false);toast('Cette recherche n’est plus disponible. Tu peux la relancer.');return;}
      renderSearchStatus(r);
      if(r.retained>0&&!showedPartial&&!state.items.length&&!state.activeWatch&&!modalOpen()){
        showedPartial=true;await applyDiscovered(job,{partial:true});
      }
      if(r.finished){
        state.search=null;job.waiting=true;state.pendingDiscovery=job;keepDiscovery(job);
        $('#cancelSearch').hidden=true;$('#applyDiscoveryBtn').hidden=false;$('#applyDiscoveryBtn').textContent='Voir ma nouvelle sélection';
        if(!state.activeWatch&&!modalOpen())await applyDiscovered(job);
        if(r.failed)toast(r.errors?.[0]||'Certaines pistes n’ont pas répondu. Les autres résultats sont conservés.');
        else if(!r.new&&r.retained)toast('YouTube a renvoyé des vidéos déjà collectées. Elles ne sont pas comptées comme nouvelles.');
        else if(!r.retained)toast('Aucune nouvelle proposition utilisable. Essaie un autre sujet ou une durée plus large.');
        if(!state.activeWatch&&!modalOpen())$('#applyDiscoveryBtn').hidden=true;
        return;
      }
      await sleep(document.hidden?4000:1600);
    }
    if(state.search===job)activity(true,'Chrome poursuit la recherche. Le suivi reprendra quand tu reviendras dans la salle.',0);
  }finally{job.monitoring=false;}
}
async function resumeDiscovery(){
  if(state.search){if(!state.search.monitoring)monitorDiscovery(state.search).catch(()=>{});return;}
  const stored=readDiscovery();if(!stored?.id||!stored.intent){await checkAvailableDiscoveries();return;}
  if(Date.now()-stored.started>86400000){keepDiscovery(null);return;}
  const job={...stored,monitoring:false};
  if(job.waiting){state.pendingDiscovery=job;activity(true,'Une sélection attend ton retour. Ta lecture n’a pas été changée.',100);$('#applyDiscoveryBtn').hidden=false;return;}
  state.search=job;monitorDiscovery(job).catch(()=>{});
}
async function consumePendingDiscovery(){
  const job=state.pendingDiscovery;if(!job)return;
  // Explicitly choosing another selection is allowed during playback; keep the
  // SAME player and item, only replace the proposals behind the drawer.
  setRoomIntent(job.intent,job.id);await loadSession({autoSearch:false});
  acknowledgeDiscovery(job.id);state.pendingDiscovery=null;keepDiscovery(null);$('#applyDiscoveryBtn').hidden=true;
}
function initDiscovery(){
  $('#intentionBtn').onclick=()=>openIntention();$('#intentReopen').onclick=()=>openIntention();
  $('#intentForm').onsubmit=submitIntention;$('#intentSkip').onclick=()=>$('#intentDialog').close();
  $('#intentSurprise').onclick=guarded(surpriseDiscovery);$('#surpriseBtn').onclick=guarded(surpriseDiscovery);
  for(const b of $$('#intentModes button'))b.onclick=()=>{if(intentDraft.mode===b.dataset.mode)return;intentDraft.mode=b.dataset.mode;intentDraft.categories=[];renderIntentChoices();};
  $('#relaunchIntent').onclick=guarded(()=>beginDiscovery());$('#exhaustedSearch').onclick=guarded(()=>beginDiscovery());
  $('#resetExploration').onclick=guarded(async()=>{state.trail=[];await loadSession({autoSearch:false});toast('Tu revois volontairement les propositions déjà parcourues.');});
  $('#applyDiscoveryBtn').onclick=guarded(consumePendingDiscovery);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)resumeDiscovery();});
}

// Searches started by an alarm or the extension must not vanish behind an older
// request-scoped reserve. Offer them explicitly; never replace active playback.
let discoverySyncAt=0,discoverySyncBusy=false;
function acknowledgeDiscovery(id){try{localStorage.setItem('cv8_discovery_ack',id);}catch{}}
async function checkAvailableDiscoveries(){
  if(state.search||state.pendingDiscovery||discoverySyncBusy||Date.now()-discoverySyncAt<25000)return;
  discoverySyncAt=Date.now();discoverySyncBusy=true;
  try{
    const r=await api('/api/discovery/latest');let ack='';try{ack=localStorage.getItem('cv8_discovery_ack')||'';}catch{}
    if(!r.request_id||!r.finished||!r.retained||r.request_id===ack||r.request_id===state.discoveryRequestId)return;
    const stamp=Date.parse(r.created_at);if(!Number.isFinite(stamp)||Date.now()-stamp>86400000)return;
    const job={id:r.request_id,intent:r.intent,started:stamp,waiting:true};state.pendingDiscovery=job;keepDiscovery(job);
    renderSearchStatus(r);$('#applyDiscoveryBtn').hidden=false;$('#cancelSearch').hidden=true;
    $('#applyDiscoveryBtn').textContent='Voir ma nouvelle sélection';
  }catch{}finally{discoverySyncBusy=false;}
}
