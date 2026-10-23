'use strict';
const $=selector=>document.querySelector(selector),$$=selector=>[...document.querySelectorAll(selector)];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const escapeHTML=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const state={categories:[],moods:[],query:'',newChannelsOnly:false,discoveryRequestId:'',moodLabels:{},pendingDiscovery:null,orderBy:'recommended',publishedWithin:0,recentItems:[],mode:'videos',category:'all',items:[],index:0,settings:{preview_enabled:'0',duration_filter:'any',taste:{}},labels:{},videoFilters:{},filmFilters:{},health:{},profile:{},diagnostics:{},requestSeq:0,search:null,repair:null,ready:false,recentItem:null,shuffleRound:0,hoverTimer:null,keyboardAt:0,trail:[],autoSearchKeys:new Map(),activeWatch:null};
try{const remembered=localStorage.getItem('cv5_mode');if(['videos','films','saved'].includes(remembered))state.mode=remembered;}catch{}
const key=()=>JSON.stringify(roomIntent());
const current=()=>state.items[state.index];
const modalOpen=()=>!!$('dialog[open]:not(.mini-mode)');
async function api(path,body){
  const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),25000);
  try{const r=await fetch(path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,cache:'no-store',signal:ctrl.signal});if(!r.ok){let text='Cinema Viewer ne répond pas.';try{text=(await r.json()).detail||text;}catch{}throw new Error(typeof text==='string'?text:'La demande n’a pas pu être traitée.');}return await r.json();}
  finally{clearTimeout(timer);}
}
let toastTimer;
function toast(message,action,label){clearTimeout(toastTimer);$('#toastText').textContent=message;$('#toast').hidden=false;$('#toastAction').hidden=!action;$('#toastAction').textContent=label||'Voir';$('#toastAction').onclick=action||null;toastTimer=setTimeout(()=>$('#toast').hidden=true,action?14000:6500);}
function guarded(fn){return async(...args)=>{try{return await fn(...args);}catch(e){toast(e.name==='AbortError'?'Le serveur met trop de temps à répondre. Réessaie.':e.message);}};}
function duration(seconds){const n=Number(seconds)||0;if(!n)return '';if(n>=3600){const h=Math.floor(n/3600),m=Math.round((n%3600)/60);return `${h} h${m?' '+m+' min':''}`;}return `${Math.max(1,Math.round(n/60))} min`;}
function shortDuration(seconds){const n=Number(seconds)||0;if(!n)return '';const h=Math.floor(n/3600),m=Math.floor((n%3600)/60),s=Math.floor(n%60);return h?`${h}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`:`${m}:${String(s).padStart(2,'0')}`;}
function playableDuration(item){return item.is_film&&item.classification?.format!=='trailer'?item.metadata?.trailer_duration_seconds:item.duration_seconds;}
function videoId(item){return CVPlayers.getId(item.is_film?(item.trailer_url||''):item.url)||(item.youtube_id||'');}
function imageFor(item,large=false){const id=videoId(item);return id?`https://i.ytimg.com/vi/${encodeURIComponent(id)}/${large?'maxresdefault':'hqdefault'}.jpg`:item.thumbnail||'';}
function bindImage(img,item,large=false){const src=imageFor(item,large);img.dataset.fallback='0';img.onerror=()=>{if(img.dataset.fallback==='0'&&videoId(item)){img.dataset.fallback='1';img.src=imageFor(item,false);}else{img.style.opacity='.15';img.onerror=null;}};img.onload=()=>{if(large&&img.naturalWidth<320&&img.dataset.fallback==='0'){img.dataset.fallback='1';img.src=imageFor(item,false);}};img.style.opacity='';if(src)img.src=src;else img.removeAttribute('src');}
function displayTitle(item){return item?.is_film?(item.film_title||item.title):(item?.title||'');}

let previewState='idle';
const preview=new CVPlayers.Player($('#previewSlot'),{preview:true,onStatus:(status,detail)=>{
  previewState=status;
  const live=status==='playing'||status==='paused';
  $('#previewSlot').hidden=!(live||status==='loading');$('#previewSlot').classList.toggle('is-loading',status==='loading');$('#screen').classList.toggle('has-preview',live);
  $('#previewBtn').dataset.state=status;
  $('#previewLabel').textContent=({idle:'Extrait · sur demande',loading:'Chargement de l’aperçu…',playing:'Extrait muet · arrêter',paused:'Aperçu en pause',finished:'Revoir l’aperçu · 18 s',unavailable:'Aperçu indisponible · réessayer',error:'Aperçu indisponible · réessayer',blocked:'Lancer l’aperçu d’un clic'})[status]||'Extrait · sur demande';
  if(detail)$('#previewBtn').title=detail;
}});
const watchPlayer=new CVPlayers.Player($('#watchSlot'),{onStatus:(status,detail)=>{
  updateWatchStatus(status,detail);
  if(status==='error'||status==='unavailable'){$('#watchError').hidden=false;$('#watchErrorText').textContent=detail||'Essaie la lecture directement sur YouTube.';}
  else if(status==='blocked')toast('Clique sur le bouton Lecture du lecteur YouTube.');
},onProgress:progress=>rememberPlayback(state.activeWatch,progress)});
// Browsing never creates a player, timer or SDK request. Playback needs a real
// click/keypress. This remains true even with old settings in an open V5 tab.
function stopPreview(){clearTimeout(state.hoverTimer);preview.stop();}
function explicitPlayback(event){return !!event?.isTrusted&&!event.repeat;}
function togglePreview(event){
  if(!explicitPlayback(event))return;
  if(preview.active){stopPreview();return;}
  if(!current()||modalOpen()||document.hidden||state.activeWatch)return;
  preview.start(current(),{userInitiated:true});
}
function updateActions(){
  const item=current();if(!item)return;
  const liked=['love','like'].includes(item.rating);
  $('#loveBtn').setAttribute('aria-pressed',String(liked));$('#loveBtn').innerHTML=`<span aria-hidden="true">${liked?'♥':'♡'}</span> J’aime`;
  $('#mehBtn').setAttribute('aria-pressed',String(item.rating==='meh'));
  $('#dislikeBtn').setAttribute('aria-pressed',String(item.rating==='dislike'));
  $('#seenBtn').setAttribute('aria-pressed',String(!!item.seen));
  $('#saveBtn').setAttribute('aria-pressed',String(!!item.saved));$('#saveBtn').textContent=item.saved?'✓ Gardé':'＋ À garder';
}
function select(index,{focus=false,scroll=true}={}){
  if(!state.items.length)return;
  index=Math.max(0,Math.min(state.items.length-1,index));
  const same=index===state.index&&!$('#stageContent').hidden&&$('#screen').dataset.selectedUrl===state.items[index].url;
  if(!same)stopPreview();
  state.index=index;const item=current();$('#screen').dataset.selectedUrl=item.url;
  $('#stageContent').hidden=false;$('#emptyState').hidden=true;$('#selectionSection').hidden=false;$('#screen').setAttribute('aria-busy','false');
  $('#stageTitle').textContent=displayTitle(item);$('#stageTitle').title=item.title;
  if(!same)bindImage($('#stagePoster'),item,true);
  const type=item.is_film?'BANDE-ANNONCE':item.classification?.format==='documentary'?'DOCUMENTAIRE':'VIDÉO YOUTUBE';
  $('#contentKind').textContent=type;
  $('#selectionCounter').textContent=`${String(index+1).padStart(2,'0')} / ${String(state.items.length).padStart(2,'0')}`;
  const time=item.is_film?(playableDuration(item)?`${duration(playableDuration(item))} de bande-annonce`:''):duration(item.duration_seconds);
  const parts=[item.channel,time,item.category_labels?.[0]].filter(Boolean);
  $('#stageMeta').textContent=parts.join(' · ');$('#stagePublication').textContent=publicationText(item);$('#posterPlay').hidden=!CVPlayers.playable(item).id;$('#stageReason').textContent=item.reason||'Une idée pour ta soirée.';
  $('#watchLabel').textContent=resumeSeconds(item)?`Reprendre · ${shortDuration(resumeSeconds(item))}`:item.is_film?'Bande-annonce':'Regarder';
  $('#watchBtn').disabled=!CVPlayers.playable(item).id;$('#previewBtn').disabled=!CVPlayers.playable(item).id;
  if($('#watchBtn').disabled)$('#stageReason').textContent=item.trailer_status==='failed'?'La bande-annonce correspondante n’a pas été trouvée. Aucun autre film ne sera lancé à sa place.':!state.health.extension_connected?'Ouvre le Chrome compagnon pour rechercher la bande-annonce.':'Je cherche la bande-annonce correspondante. Le film ne sera pas lancé à la place.';
  $('#railCounter').textContent=`${index+1} / ${state.items.length}`;
  $('#previousBtn').disabled=index===0;$('#nextBtn').disabled=index===state.items.length-1;
  $$('#filmstrip .tile').forEach((tile,i)=>{tile.setAttribute('aria-selected',String(i===index));tile.tabIndex=i===index?0:-1;});
  const tile=$$('#filmstrip .tile')[index];
  if(tile){
    if(focus)tile.focus({preventScroll:true});
    if(scroll){const rail=$('#filmstrip'),tr=tile.getBoundingClientRect(),rr=rail.getBoundingClientRect();if(tr.left<rr.left+3||tr.right>rr.right-3)rail.scrollTo({left:rail.scrollLeft+tr.left-rr.left-rail.clientWidth/2+tr.width/2,behavior:reducedMotion()?'instant':'smooth'});}
  }
  saveRoomState();updateActions();requestMissingPublication(item);$('#moreMenu').hidden=true;$('#moreBtn').setAttribute('aria-expanded','false');
  $('#announcer').textContent=`Proposition ${index+1} sur ${state.items.length}. ${displayTitle(item)}.`;
}
function renderRail(){
  const rail=$('#filmstrip');rail.replaceChildren();
  state.items.forEach((item,index)=>{
    const tile=document.createElement('button');tile.className='tile';tile.type='button';tile.setAttribute('role','option');tile.setAttribute('aria-selected','false');tile.tabIndex=-1;
    tile.setAttribute('aria-label',`${displayTitle(item)}. ${item.channel||''}. ${duration(playableDuration(item))}. Entrée pour ${item.is_film?'la bande-annonce':'regarder'}.`);
    tile.innerHTML=`<div class="tile-art"><img alt="" loading="lazy" decoding="async"><span class="tile-number">${String(index+1).padStart(2,'0')}</span>${playableDuration(item)?`<span class="tile-duration">${escapeHTML(shortDuration(playableDuration(item)))}</span>`:''}</div><span class="tile-title">${escapeHTML(displayTitle(item))}</span><span class="tile-channel">${escapeHTML(item.channel||'')}</span><span class="tile-publication">${escapeHTML(publicationText(item,true))}</span>`;
    bindImage(tile.querySelector('img'),item);
    tile.addEventListener('pointerenter',e=>{if(e.pointerType==='touch'||comfort().hover_selection===false||Date.now()-state.keyboardAt<850)return;clearTimeout(state.hoverTimer);state.hoverTimer=setTimeout(()=>select(index,{scroll:false}),160);});
    tile.addEventListener('pointerleave',()=>clearTimeout(state.hoverTimer));
    tile.addEventListener('click',e=>{select(index,{scroll:false});openWatch(e,item);});
    tile.addEventListener('focus',()=>{if(state.index!==index)select(index,{});});
    rail.appendChild(tile);
  });
}
function renderEmpty(detail=''){
  stopPreview();$('#posterPlay').hidden=true;$('#stageContent').hidden=true;$('#selectionSection').hidden=true;$('#emptyState').hidden=false;$('#screen').setAttribute('aria-busy','false');
  const saved=state.mode==='saved';const hasHistory=Number(state.profile.history_count)>0;
  $('#emptyTitle').textContent=saved?'Tes envies ont leur place ici.':(state.categories.length||state.query)?'Rien qui corresponde, pour le moment.':hasHistory?'Ton historique est là. Place aux découvertes.':'Ta première soirée commence ici.';
  $('#emptyDetail').textContent=detail||(saved?'Appuie sur « À garder » pour retrouver ici une vidéo ou une bande-annonce.':(state.categories.length||state.query)?'Je ne remplis pas cette catégorie avec des contenus hors sujet. Je peux chercher de vraies propositions correspondantes.':hasHistory?'Choisis « Explorer YouTube » pour chercher dans ton Chrome. Pas besoin de réimporter tes 3 000 vidéos.':'Importe ton historique depuis l’extension, ou indique quelques goûts pour commencer à découvrir.');
  $('#emptySearch').hidden=saved;$('#emptyTastes').hidden=saved;
}
async function loadSession({keep=false,more=false,autoSearch=false}={}){
  const seq=++state.requestSeq,context=key(),keepUrl=keep?current()?.url:null;
  $('#screen').setAttribute('aria-busy','true');
  const result=await api('/api/session/generate',{...roomIntent(),mode:state.mode,category:state.category,request_id:state.discoveryRequestId,exclude:more?state.trail:[],nonce:more?crypto.randomUUID():''});
  if(seq!==state.requestSeq||key()!==context)return result;
  state.profile=result.profile||state.profile;
  if(more&&!result.items.length&&state.items.length){$('#screen').setAttribute('aria-busy','false');return {...result,exhausted:true};}
  stopPreview();state.items=result.items||[];
  renderRail();
  if(state.items.length)select(Math.max(0,state.items.findIndex(x=>x.url===keepUrl)),{scroll:!keep});else renderEmpty(state.orderBy==='newest'?'Aucune nouveauté datée pour ces filtres. Cherche de nouvelles vidéos, ou complète les dates dans Réglages.':'');
  saveRoomState();
  return result;
}
function renderModes(){
  $$('#modes button').forEach(b=>{b.classList.toggle('active',b.dataset.mode===state.mode);b.setAttribute('aria-pressed',String(b.dataset.mode===state.mode));});
  $('#durationWrap').hidden=state.mode!=='videos';$('#categories').hidden=state.mode==='saved';$('#moreIdeasBtn').hidden=state.mode==='saved';$('#discoverBtn').hidden=state.mode==='saved';
  $('#sceneLabel').textContent=state.mode==='films'?'Une bande-annonce. Puis l’envie de voir.':state.mode==='saved'?'Les envies que tu as mises de côté.':'Ce soir, à ton rythme.';
  $('#selectionLabel').textContent=state.mode==='saved'?'À retrouver':'Ta sélection';
}
function renderCategories(){
  renderViewControls();renderIntentSummary();
  const filters=state.mode==='films'?state.filmFilters:state.videoFilters,host=$('#categories');host.replaceChildren();
  for(const [id,label] of Object.entries(filters)){
    const b=document.createElement('button');b.type='button';b.textContent=id==='all'?'Tout':label;b.dataset.category=id;
    const active=id==='all'?!state.categories.length:state.categories.includes(id);b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));b.onclick=guarded(()=>switchCategory(id));host.appendChild(b);
  }
}
async function switchMode(mode){if(mode===state.mode)return;stopPreview();await cancelDiscovery();state.orderBy='recommended';state.publishedWithin=0;state.mode=mode;state.category='all';state.categories=[];state.query='';state.moods=[];state.discoveryRequestId='';state.items=[];state.trail=[];try{localStorage.setItem('cv5_mode',mode);}catch{}renderModes();renderCategories();renderEmpty('Je trie les propositions…');await loadSession();}
async function switchCategory(category){
  stopPreview();await cancelDiscovery();state.category='all';
  if(category==='all')state.categories=[];
  else if(state.categories.includes(category))state.categories=state.categories.filter(c=>c!==category);
  else if(state.categories.length<6)state.categories.push(category);
  else{toast('Six catégories maximum. Retire un thème pour en choisir un autre.');return;}
  state.discoveryRequestId='';state.items=[];state.trail=[];renderCategories();renderEmpty('Je filtre ta réserve…');await loadSession();
}

function activity(show,text='',progress=0){$('#activity').hidden=!show;$('#cancelSearch').hidden=!state.search;$('#activityText').textContent=text;$('#activityProgress').value=progress;}
async function cancelDiscovery({showResults=false}={}){
  const job=state.search;state.search=null;keepDiscovery(null);activity(false);$('#discoverBtn').disabled=false;
  if(job?.id){await api('/api/jobs/cancel',{request_id:job.id}).catch(()=>{});toast('Recherche arrêtée. Les vidéos déjà collectées sont conservées.');if(showResults){const r=await api('/api/discovery/status/'+job.id);renderSearchStatus(r);$('#cancelSearch').hidden=true;if(r.retained){if(!state.activeWatch)await applyDiscovered(job);else{state.pendingDiscovery=job;job.waiting=true;keepDiscovery(job);$('#applyDiscoveryBtn').hidden=false;}}}}
}
async function discover(){return beginDiscovery();}
async function moreIdeas(){
  if(state.mode==='saved')return;
  stopPreview();const context=key();state.trail=[...new Set([...state.trail,...state.items.map(x=>x.url)])].slice(-1000);state.shuffleRound++;
  $('#moreIdeasBtn').disabled=true;
  try{
    const result=await loadSession({more:true,autoSearch:false});
    if(context!==key())return;
    if(result.exhausted||!result.items?.length){
      $('#shuffleEmpty').hidden=false;saveRoomState(true);
      toast('Ta réserve ne contient plus d’autres vidéos pour ces envies. La sélection n’a pas été réordonnée pour faire semblant.',guarded(()=>beginDiscovery()),'Chercher');
    }else{$('#shuffleEmpty').hidden=true;toast('D’autres vidéos de ta réserve, sans répéter celles déjà parcourues.');}
  }finally{$('#moreIdeasBtn').disabled=false;}
}
let dashboardFeedbackBusy=false;
async function feedback(action){
  const item=current();if(!item||dashboardFeedbackBusy)return;
  dashboardFeedbackBusy=true;
  try{
    await api('/api/feedback',{url:item.url,action});
    const patch=['save','unsave'].includes(action)?{saved:action==='save'}:['seen','unseen'].includes(action)?{seen:action==='seen'}:['like','love','meh','dislike','neutral'].includes(action)?{rating:action}:{};
    Object.assign(item,patch);if(state.activeWatch?.url===item.url){Object.assign(state.activeWatch,patch);renderWatchFeedback();}
    if(['dislike','seen','not_today'].includes(action)){
      stopPreview();const at=state.index;state.items=state.items.filter(x=>x.url!==item.url);renderRail();
      if(state.items.length)select(Math.min(at,state.items.length-1));else await loadSession({autoSearch:false});
      toast(action==='seen'?'Marquée déjà vue, sans inventer une position de lecture.':action==='not_today'?'Mise de côté jusqu’à demain. Tes goûts ne changent pas.':'Cette vidéo ne sera plus recommandée.',action==='not_today'?null:guarded(async()=>{await api('/api/feedback',{url:item.url,action:action==='seen'?'unseen':'neutral'});await loadSession({autoSearch:false});toast('Action annulée.');}),'Annuler');
    }else{
      if(current()?.url===item.url)updateActions();saveRoomState();
      toast(({like:'J’aime · tes prochaines propositions en tiendront compte.',meh:'Bof · avis enregistré.',neutral:'Avis retiré.',save:'Gardée pour une prochaine séance.',unsave:'Retirée de tes envies.',unseen:'La mention Déjà vu est retirée.'})[action]||'Avis enregistré.');
      if(state.mode==='saved'&&action==='unsave')await loadSession({keep:true,autoSearch:false});
    }
  }finally{dashboardFeedbackBusy=false;}
}

function openWatch(event, chosen=null){
  if(!explicitPlayback(event))return;
  const item=chosen||current();if(!item)return;
  const media=CVPlayers.playable(item);if(!media.id){toast('La bande-annonce est encore en recherche.');return;}
  stopPreview();watchPlayer.stop();floatWatch?.reset();clearWatchTimer();state.activeWatch={...item};$('#moreMenu').hidden=true;
  const position=resumeSeconds(item),url=new URL(media.url);if(position)url.searchParams.set('t',Math.floor(position)+'s');
  $('#watchKind').textContent=item.is_film?'BANDE-ANNONCE · PAS LE FILM':'LECTURE';$('#watchTitle').textContent=displayTitle(item)||'Vidéo YouTube';
  $('#watchExternal').href=url.href;$('#watchFallback').href=url.href;$('#watchError').hidden=true;
  $('#watchSaveStatus').textContent=position?`Reprise à ${shortDuration(position)}.`:'La position sera mémorisée pendant la lecture.';
  floatWatch.full();$('#watchPauseBtn').focus({preventScroll:true});
  $('#watchPublication').textContent=publicationText(item);$('#watchFeedbackStatus').textContent='';$('#speedSelect').value='1';renderWatchFeedback();
  saveRoomState(true);watchPlayer.start(item,{userInitiated:true,startSeconds:position,captions:!!comfort().captions});
  requestMissingPublication(item);
}

async function closeWatch(){
  watchPlayer.stop();floatWatch?.reset();clearWatchTimer();state.activeWatch=null;
  if(document.fullscreenElement)await document.exitFullscreen().catch(()=>{});
  $('#watchDialog').close();if(!modalOpen()){$$('#filmstrip .tile')[state.index]?.focus({preventScroll:true});if(current())select(state.index,{scroll:false});}else if($('#historyDialog').open)loadHistory().catch(()=>{});saveRoomState(true);
  refreshResume();
  if(state.pendingUpdate)showUpdate(state.pendingUpdate);
}

function renderConnection(){
  const h=state.health;$('#connectionBtn').classList.toggle('online',!!h.extension_connected);
  $('#connectionText').textContent=h.extension_connected?'Chrome connecté':h.extension_outdated?'Extension à recharger':'Compagnon déconnecté';
  $('#extensionStatus').textContent=h.extension_connected?'Le compagnon Chrome V8 est connecté. Les recherches peuvent se lancer.':h.extension_outdated?'Une ancienne extension est connectée. Recharge-la dans chrome://extensions.':'Ouvre ton Chrome dédié, puis charge ou recharge l’extension Cinema Viewer.';
}
function renderDiagnostics(){const d=state.diagnostics;$('#statsText').textContent=`${Number(d.history||0).toLocaleString('fr-FR')} vidéos dans l’historique · ${d.usable_candidates||0} propositions avec un titre lisible.`;
  $('#repairBtn').disabled=!d.missing_titles||!!state.repair;
  $('#repairBtn').textContent=d.missing_titles?`Réparer ${Number(d.missing_titles).toLocaleString('fr-FR')} titres manquants`:'Aucun titre manquant';
  $('#dataNotice').hidden=!d.missing_titles;
  $('#dataNotice').textContent=d.missing_titles?`${Number(d.missing_titles).toLocaleString('fr-FR')} anciennes fiches attendent leur titre. Elles ne sont pas affichées ici. Réparation dans Réglages.`:'';
}
async function refreshHealth(){
  try{const [h,d]=await Promise.all([api('/api/health'),api('/api/diagnostics')]);state.health=h;state.diagnostics=d;renderConnection();renderDiagnostics();if(!modalOpen()&&current()?.is_film&&!current()?.trailer_url&&current()?.trailer_status!=='failed'){const saved=await api('/api/viewer-state');const updated=saved.items.find(x=>x.url===current().url);if(updated?.trailer_url){state.items[state.index]=updated;select(state.index,{scroll:false});}}}
  catch{$('#connectionText').textContent='Serveur à relancer';$('#connectionBtn').classList.remove('online');}
}
async function repairTitles(limit=3000,retry=true,scope='titles'){
  if(state.repair)return;
  state.health=await api('/api/health');renderConnection();
  if(!state.health.extension_connected){toast('Connecte le compagnon Chrome V8 pour réparer les titres.');return;}
  const job={id:null};state.repair=job;renderDiagnostics();$('#repairState').hidden=false;$('#repairState').textContent='Préparation de la réparation…';$('#cancelRepair').hidden=false;
  try{
    const r=await api('/api/repair/request',{limit,retry,scope});job.id=r.request_id;
    if(!job.id){$('#repairState').textContent='Aucun titre à réparer.';return;}
    if(state.repair!==job){await api('/api/jobs/cancel',{request_id:job.id});return;}
    let count=0;
    while(state.repair===job){
      const status=await api('/api/discovery/status/'+job.id);
      $('#repairState').textContent=`${status.imported} fiches mises à jour · ${status.done+status.failed} / ${status.total} lots terminés. L’historique reste en place.`;
      if(++count%4===0)await refreshHealth();
      if(status.finished){await refreshHealth();if(!modalOpen())await loadSession({keep:true,autoSearch:false});if(status.failed)$('#repairState').textContent+=' Certaines pages nécessitent une nouvelle tentative.';else if(status.imported)toast(`${status.imported} fiches mises à jour.`);break;}
      await sleep(1600);
    }
  }finally{if(state.repair===job){state.repair=null;$('#cancelRepair').hidden=true;renderDiagnostics();}}
}
async function cancelRepair(){const job=state.repair;state.repair=null;if(job?.id)await api('/api/jobs/cancel',{request_id:job.id});$('#cancelRepair').hidden=true;$('#repairState').textContent='Réparation arrêtée. Les titres déjà réparés sont conservés.';await refreshHealth();}

async function openSettings(){stopPreview();state.settings=await api('/api/settings');await refreshHealth();$('#autoDiscovery').checked=String(state.settings.auto_discovery)!=='0';renderSchedule();showScheduleStatus().catch(()=>{});if(!$('#settingsDialog').open)$('#settingsDialog').showModal();}
const lines=value=>[...new Set(value.split('\n').map(x=>x.trim()).filter(Boolean))];
async function openTastes(){
  stopPreview();state.settings=await api('/api/settings');state.profile=await api('/api/profile');const taste=state.settings.taste||{};
  $('#tasteTopics').replaceChildren();
  for(const [id,label] of Object.entries(state.labels)){
    const button=document.createElement('button');button.type='button';button.dataset.category=id;button.dataset.state=taste.liked_categories?.includes(id)?'liked':taste.blocked_categories?.includes(id)?'blocked':'neutral';
    const draw=()=>{button.textContent=(button.dataset.state==='liked'?'＋ ':button.dataset.state==='blocked'?'− ':'')+label;button.setAttribute('aria-label',`${label} : ${button.dataset.state==='liked'?'davantage':button.dataset.state==='blocked'?'éviter':'neutre'}`);};draw();
    button.onclick=()=>{button.dataset.state=({neutral:'liked',liked:'blocked',blocked:'neutral'})[button.dataset.state];draw();};$('#tasteTopics').appendChild(button);
  }
  $('#likedChannels').value=(taste.liked_channels||[]).join('\n');$('#blockedChannels').value=(taste.blocked_channels||[]).join('\n');$('#blockedTopics').value=(taste.blocked_topics||[]).join('\n');$('#avoidConspiracy').checked=!!taste.avoid_conspiracy;$('#avoidInterviews').checked=!!taste.avoid_long_interviews;
  $('#historyChannels').replaceChildren();const channels=state.profile.top_channels||[];
  if(channels.length){const p=document.createElement('p');p.textContent='Dans ton historique — clique pour confirmer un goût :';$('#historyChannels').appendChild(p);}
  for(const ch of channels.slice(0,8)){const b=document.createElement('button');b.type='button';b.textContent=ch.name;b.onclick=()=>{$('#likedChannels').value=[...new Set([...lines($('#likedChannels').value),ch.name])].join('\n');};$('#historyChannels').appendChild(b);}
  $('#tasteDialog').showModal();
}
function openCorrection(){
  stopPreview();const item=current();if(!item)return;$('#moreMenu').hidden=true;
  $('#correctType').value=item.is_film?'film':'video';$('#correctFormat').value=['documentary','trailer'].includes(item.classification?.format)?item.classification.format:'video';
  $('#correctTopics').innerHTML=Object.entries(state.labels).map(([id,label])=>`<label><input type="checkbox" value="${id}" ${item.categories?.includes(id)?'checked':''}>${escapeHTML(label)}</label>`).join('');
  $('#correctDialog').dataset.url=item.url;$('#correctDialog').showModal();
}


// ---- Your room, saved exactly where you left it (not a new ranking at boot).
function saveRoomState(immediate=false){
  if(!state.ready)return;
  CVLocal.saveRoom({categories:state.categories,moods:state.moods,query:state.query,new_channels_only:state.newChannelsOnly,request_id:state.discoveryRequestId,mode:state.mode,category:state.category,order_by:state.orderBy,published_within:state.publishedWithin,duration_filter:state.settings.duration_filter||'any',
    urls:state.items.map(x=>x.url).slice(0,1000),selected_url:current()?.url||'',trail:state.trail.slice(-1000),
    shuffle_round:state.shuffleRound||0,client_at:Date.now()},immediate);
}
async function restoreRoom(){
  await CVLocal.flushOutbox();
  const saved=await CVLocal.restoreRoom(api);
  if(!saved.state)return false;
  const v=saved.state;
  state.categories=v.categories||((v.category&&v.category!=='all')?[v.category]:[]);state.moods=v.moods||[];state.query=v.query||'';state.newChannelsOnly=!!v.new_channels_only;state.discoveryRequestId=v.request_id||'';
  state.mode=v.mode;state.category='all';state.orderBy=v.order_by||'recommended';state.publishedWithin=v.published_within||0;state.trail=v.trail||[];state.shuffleRound=v.shuffle_round||0;
  state.settings.duration_filter=v.duration_filter||'any';$('#durationFilter').value=state.settings.duration_filter;
  renderModes();renderCategories();state.items=saved.items||[];renderRail();
  if(state.items.length)select(Math.max(0,state.items.findIndex(x=>x.url===v.selected_url)),{scroll:true});
  else renderEmpty('La dernière sélection est vide. Mélange les idées disponibles ou cherche de nouvelles vidéos.');
  return true;
}
function resumeSeconds(item){const p=item?.progress;return p&&!p.completed?Math.max(0,Number(p.position_seconds)||0):0;}
function renderResume(){
  renderResumeShelf();
  const item=state.recentItem,position=resumeSeconds(item);
  $('#resumeBar').hidden=true; // V7: one compact shelf replaces the old single banner.
  if(!item||!position)return;
  $('#resumeTitle').textContent=displayTitle(item)||'Ta dernière vidéo';
  $('#resumePosition').textContent=`À ${shortDuration(position)}${item.is_film?' · bande-annonce':''} · lecture sur demande`;
  bindImage($('#resumeThumb'),item);$('#resumeBtn').textContent=`▶ Reprendre à ${shortDuration(position)}`;
}
async function refreshResume(){
  try{const r=await api('/api/playback/recent');state.recentItems=r.items||[r.item].filter(Boolean);state.recentItem=state.recentItems[0]||null;renderResume();}catch{}
}
function rememberPlayback(item,progress){
  if(!item||progress.played_seconds<.1)return;
  const p={position_seconds:progress.position_seconds,duration_seconds:progress.duration,
    completed:progress.ended,client_at:progress.client_at,updated_at:new Date(progress.client_at).toISOString()};
  item.progress=p;
  for(const choice of state.items)if(choice.url===item.url)choice.progress=p;
  state.recentItems=state.recentItems.filter(v=>v.url!==item.url);if(!progress.ended)state.recentItems.unshift({...item,progress:p});state.recentItems=state.recentItems.slice(0,8);state.recentItem=state.recentItems[0]||null;renderResume();
  $('#watchSaveStatus').textContent=progress.ended?'Vidéo terminée. Aucune suivante ne sera lancée.':`Position mémorisée : ${shortDuration(progress.position_seconds)} · rien ne se lance au retour.`;
  // Write the outbox synchronously before making the network request.
  CVLocal.playback(item,progress);
  saveRoomState(progress.final);
}

// ---- One searchable history, not another endless recommendation homepage.
let historyOffset=0,historySeq=0,historyDebounce;
function libraryCard(item){
  const b=document.createElement('button');b.type='button';b.className='library-card';
  const title=displayTitle(item)||'Titre à réparer',position=resumeSeconds(item),p=item.progress;
  let detail;
  if(p)detail=p.completed?'Terminée':`À reprendre à ${shortDuration(position)}`;
  else if(item.watched_at)detail='Déjà regardée';
  else if(item.seen)detail='Marquée déjà vue · position non connue';
  else if(item.source==='history')detail='Import YouTube · date de lecture non disponible';
  else detail='Dans tes découvertes';
  if(p?.updated_at||item.watched_at){const d=new Date(p?.updated_at||item.watched_at);if(Number.isFinite(d.getTime()))detail+=' · '+new Intl.DateTimeFormat('fr-FR',{dateStyle:'medium',timeStyle:'short'}).format(d);}
  const meta=[item.channel,duration(playableDuration(item)),item.is_film?'Bande-annonce':'',publicationText(item)].filter(Boolean).join(' · ');
  b.innerHTML=`<span class="library-art"><img alt="" loading="lazy">${position&&p.duration_seconds?`<progress max="${Number(p.duration_seconds)}" value="${position}" aria-label="Position de lecture"></progress>`:''}</span><span class="library-copy"><strong>${escapeHTML(title)}</strong><span>${escapeHTML(meta)}</span><small>${escapeHTML(detail)}</small></span><span class="library-play" aria-hidden="true">${position?'Reprendre':'▶'}</span>`;
  bindImage(b.querySelector('img'),item);b.disabled=!CVPlayers.playable(item).id;
  b.setAttribute('aria-label',`${position?'Reprendre à '+shortDuration(position):item.is_film?'Voir la bande-annonce de':'Regarder'} ${title}`);
  b.onclick=e=>openWatch(e,item);return b;
}
function emptyLibrary(host,text){const p=document.createElement('p');p.className='library-empty';p.textContent=text;host.appendChild(p);}
async function loadHistory(append=false){
  const seq=++historySeq;if(!append)historyOffset=0;
  const qs=new URLSearchParams({q:$('#historyQuery').value,status:$('#historyStatus').value,offset:String(historyOffset),limit:'30'});
  const result=await api('/api/history?'+qs);if(seq!==historySeq)return;
  const host=$('#historyList');if(!append)host.replaceChildren();
  for(const item of result.items)host.appendChild(libraryCard(item));
  if(!result.total)emptyLibrary(host,'Aucune vidéo pour cette recherche. Les nouvelles lectures apparaîtront ici.');
  historyOffset+=result.items.length;$('#historyMore').hidden=!result.has_more;
  $('#historyCount').textContent=`${result.total.toLocaleString('fr-FR')} vidéo${result.total>1?'s':''}${result.total?' · '+historyOffset+' affichée'+(historyOffset>1?'s':''):''}`;
}
async function openHistory(){stopPreview();$('#historyDialog').showModal();$('#historyQuery').focus();await loadHistory();}

// ---- Explicit topic search: local retrieval or an actual Chrome search job.
let topicSeq=0,topicOffset=0,topicDebounce,topicJob=null;
async function openTopicSearch(){
  stopPreview();$('#topicMode').value=state.mode==='films'?'films':'videos';
  $('#searchDialog').showModal();$('#topicQuery').focus();
  if($('#topicQuery').value.trim()&&!topicJob)await searchTopic();
}
async function searchTopic(append=false){
  const q=$('#topicQuery').value.trim(),seq=++topicSeq;if(!append)topicOffset=0;
  if(!q){$('#topicResults').replaceChildren();$('#topicStatus').textContent='Un sujet, un titre ou une chaîne. Recherche dans ta bibliothèque, ou sur YouTube.';$('#topicMore').hidden=true;return;}
  const mode=$('#topicMode').value;
  const r=await api('/api/catalog/search?'+new URLSearchParams({q,mode,offset:String(topicOffset),limit:'30'}));
  if(seq!==topicSeq||q!==$('#topicQuery').value.trim()||mode!==$('#topicMode').value)return;
  if(!append)$('#topicResults').replaceChildren();for(const item of r.items)$('#topicResults').appendChild(libraryCard(item));
  if(!r.total)emptyLibrary($('#topicResults'),'Rien dans ta bibliothèque pour le moment. « Chercher sur YouTube » peut trouver de nouvelles vidéos.');
  topicOffset+=r.items.length;$('#topicMore').hidden=!r.has_more;
  if(!topicJob)$('#topicStatus').textContent=`${r.total} résultat${r.total>1?'s':''} dans ta bibliothèque pour « ${q} ».`;
}
async function cancelTopicSearch(){
  const job=topicJob;topicJob=null;
  $('#topicCancel').hidden=true;$('#topicDiscover').disabled=false;
  if(job?.id)await api('/api/jobs/cancel',{request_id:job.id}).catch(()=>{});
  $('#topicStatus').textContent='Recherche arrêtée. Les résultats déjà trouvés restent dans ta bibliothèque.';
}
async function discoverTopic(){
  const q=$('#topicQuery').value.trim(),mode=$('#topicMode').value;
  if(!q){$('#topicQuery').focus();return;}
  if(topicJob)await cancelTopicSearch();
  const health=await api('/api/health');state.health=health;renderConnection();
  if(!health.extension_connected){toast('Ouvre le Chrome compagnon avec l’extension V8 rechargée.');return;}
  const job={id:null,q,mode};topicJob=job;++topicSeq;
  $('#topicCancel').hidden=false;$('#topicDiscover').disabled=true;$('#topicMore').hidden=true;
  $('#topicStatus').textContent=`Recherche YouTube : « ${q} »…`;
  try{
    const req=await api('/api/discovery/request',{mode,category:'all',query:q,persist_intent:false});job.id=req.request_id;
    if(topicJob!==job){await api('/api/jobs/cancel',{request_id:job.id});return;}
    let status;
    for(let attempt=0;attempt<240&&topicJob===job;attempt++){
      await sleep(1000);if(topicJob!==job)return;
      status=await api('/api/discovery/status/'+job.id);
      if(q===$('#topicQuery').value.trim()&&mode===$('#topicMode').value)$('#topicStatus').textContent=`YouTube cherche « ${q} » · ${status.done} / ${status.total} recherches terminées.`;
      if(status.finished)break;
    }
    if(topicJob!==job)return;
    const results=await api('/api/discovery/results/'+job.id);
    if(q===$('#topicQuery').value.trim()&&mode===$('#topicMode').value){
      $('#topicResults').replaceChildren();for(const item of results.items)$('#topicResults').appendChild(libraryCard(item));
      if(!results.items.length)emptyLibrary($('#topicResults'),'Aucun résultat utilisable pour cette recherche et tes filtres. Essaie un sujet plus précis ou une autre formulation.');
      $('#topicStatus').textContent=status?.failed?(status.errors?.[0]||'YouTube n’a pas répondu. Réessaie.'):
        status?.finished?`${results.total} résultat${results.total>1?'s':''} YouTube pour « ${q} ». Tes exclusions restent appliquées.`:'Chrome continue la recherche. Les résultats seront aussi dans ta bibliothèque.';
    }
    await refreshHealth();
  }finally{if(topicJob===job){topicJob=null;$('#topicCancel').hidden=true;$('#topicDiscover').disabled=false;}}
}

// ---- Daily Chrome alarm slots; the browser's local clock is authoritative.
function addScheduleSlot(value=''){
  if($$('#scheduleSlots .schedule-slot').length>=8){toast('Huit horaires maximum par jour.');return;}
  const row=document.createElement('div');row.className='schedule-slot';
  row.innerHTML='<input type="time" class="schedule-time" aria-label="Heure de recherche"><button type="button" class="text-button" aria-label="Supprimer cet horaire">Retirer</button>';
  row.querySelector('input').value=value;row.querySelector('button').onclick=()=>row.remove();$('#scheduleSlots').appendChild(row);
}
function renderSchedule(){
  $('#scheduleSlots').replaceChildren();for(const t of state.settings.search_times||[])addScheduleSlot(t);
  $('#scheduleCatchUp').checked=String(state.settings.schedule_catch_up??'1')!=='0';
  $('#scheduleZone').textContent=`Heure de ce Chrome · ${Intl.DateTimeFormat().resolvedOptions().timeZone}. Jusqu’à 8 créneaux quotidiens.`;
}
async function showScheduleStatus(){
  const result=await api('/api/schedule/status'),run=result.runs?.[0];
  $('#scheduleLastRun').textContent=run?`Dernier créneau : ${run.local_slot} · ${run.finished?(run.failed?'recherche à vérifier':'terminé'):'en cours ou en attente du compagnon'} · ${run.imported||0} vidéos collectées.`:'Aucune recherche programmée exécutée pour le moment.';
}
$$('#modes button').forEach(b=>b.onclick=guarded(()=>switchMode(b.dataset.mode)));
$('#previousBtn').onclick=()=>{state.keyboardAt=Date.now();select(state.index-1,{});};
$('#nextBtn').onclick=()=>{state.keyboardAt=Date.now();select(state.index+1,{});};
$('#previewBtn').onclick=togglePreview;$('#watchBtn').onclick=e=>openWatch(e);
$('#loveBtn').onclick=guarded(()=>feedback(['love','like'].includes(current()?.rating)?'neutral':'like'));
$('#mehBtn').onclick=guarded(()=>feedback(current()?.rating==='meh'?'neutral':'meh'));
$('#dislikeBtn').onclick=guarded(()=>feedback('dislike'));
$('#seenBtn').onclick=guarded(()=>feedback(current()?.seen?'unseen':'seen'));
$('#saveBtn').onclick=guarded(()=>feedback(current()?.saved?'unsave':'save'));
$('#skipBtn').onclick=guarded(()=>feedback('not_today'));
$('#moreBtn').onclick=()=>{$('#moreMenu').hidden=!$('#moreMenu').hidden;$('#moreBtn').setAttribute('aria-expanded',String(!$('#moreMenu').hidden));};
$$('[data-feedback]').forEach(b=>b.onclick=guarded(()=>feedback(b.dataset.feedback)));
$('#blockChannel').onclick=guarded(async()=>{const name=current()?.channel;if(!name)return;const s=await api('/api/settings');const taste=s.taste||{};taste.blocked_channels=[...new Set([...(taste.blocked_channels||[]),name])];state.settings=await api('/api/settings',{taste});await loadSession();toast(`${name} est masquée. Tu peux la rétablir dans Mes goûts.`);});
$('#correctBtn').onclick=openCorrection;
document.addEventListener('click',e=>{if(!e.target.closest('.more-container')){$('#moreMenu').hidden=true;$('#moreBtn').setAttribute('aria-expanded','false');}});
$('#moreIdeasBtn').onclick=guarded(moreIdeas);$('#discoverBtn').onclick=()=>openIntention();$('#emptySearch').onclick=()=>openIntention();$('#emptyTastes').onclick=guarded(openTastes);
$('#cancelSearch').onclick=guarded(()=>cancelDiscovery({showResults:true}));$('#tasteBtn').onclick=guarded(openTastes);$('#settingsBtn').onclick=guarded(openSettings);$('#connectionBtn').onclick=guarded(openSettings);
$('#repairBtn').onclick=guarded(()=>repairTitles());$('#cancelRepair').onclick=guarded(cancelRepair);
$('#closeWatch').onclick=closeWatch;$('#watchDialog').addEventListener('cancel',e=>{e.preventDefault();closeWatch();});
$('#fullscreenBtn').onclick=guarded(toggleWatchFullscreen);
$$('[data-close]').forEach(b=>b.onclick=()=>$('#'+b.dataset.close).close());
$('#durationFilter').onchange=guarded(async()=>{state.settings=await api('/api/settings',{duration_filter:$('#durationFilter').value});state.items=[];state.trail=[];cancelDiscovery();renderEmpty('Je trie selon la durée…');await loadSession();});
$('#settingsForm').onsubmit=guarded(async e=>{
  e.preventDefault();const search_times=$$('#scheduleSlots input').map(x=>x.value).filter(Boolean);
  if($('#autoDiscovery').checked&&!search_times.length){toast('Ajoute au moins un horaire, ou désactive la programmation.');return;}
  state.settings=await api('/api/settings',{preview_enabled:0,auto_discovery:$('#autoDiscovery').checked?1:0,search_times,schedule_catch_up:$('#scheduleCatchUp').checked?1:0});
  $('#settingsDialog').close();toast('Horaires enregistrés. Les vidéos démarrent uniquement à ta demande.');
});
$('#tasteForm').onsubmit=guarded(async e=>{e.preventDefault();const taste={liked_categories:$$('#tasteTopics button[data-state="liked"]').map(b=>b.dataset.category),blocked_categories:$$('#tasteTopics button[data-state="blocked"]').map(b=>b.dataset.category),liked_channels:lines($('#likedChannels').value),blocked_channels:lines($('#blockedChannels').value),blocked_topics:lines($('#blockedTopics').value),avoid_conspiracy:$('#avoidConspiracy').checked,avoid_long_interviews:$('#avoidInterviews').checked};state.settings=await api('/api/settings',{taste});$('#tasteDialog').close();state.trail=[];await loadSession();toast('Tes goûts sont enregistrés.');});
$('#correctForm').onsubmit=guarded(async e=>{e.preventDefault();await api('/api/videos/correct',{url:$('#correctDialog').dataset.url,categories:$$('#correctTopics input:checked').map(x=>x.value),content_type:$('#correctType').value,format:$('#correctFormat').value});$('#correctDialog').close();await loadSession({keep:true});toast('Catégorie corrigée. Ce choix est prioritaire sur le classement automatique.');});
$('#tastesFromSettings').onclick=guarded(async()=>{$('#settingsDialog').close();await openTastes();});
$('#historyBtn').onclick=guarded(openHistory);$('#searchBtn').onclick=guarded(openTopicSearch);
$('#historyQuery').oninput=()=>{clearTimeout(historyDebounce);historyDebounce=setTimeout(guarded(()=>loadHistory()),240);};
$('#historyStatus').onchange=guarded(()=>loadHistory());$('#historyMore').onclick=guarded(()=>loadHistory(true));
$('#topicForm').onsubmit=guarded(async e=>{e.preventDefault();await searchTopic();});
$('#topicQuery').oninput=()=>{clearTimeout(topicDebounce);topicDebounce=setTimeout(guarded(()=>searchTopic()),280);};
$('#topicMode').onchange=guarded(()=>searchTopic());$('#topicMore').onclick=guarded(()=>searchTopic(true));
$('#topicDiscover').onclick=guarded(discoverTopic);$('#topicCancel').onclick=guarded(cancelTopicSearch);
$('#resumeBtn').onclick=e=>openWatch(e,state.recentItem);
$('#restartBtn').onclick=e=>{if(!explicitPlayback(e)||!state.activeWatch)return;const item={...state.activeWatch,progress:null};openWatch(e,item);};
$('#addScheduleSlot').onclick=()=>addScheduleSlot();
$('#filmstrip').addEventListener('wheel',e=>{const rail=$('#filmstrip');if(Math.abs(e.deltaY)>Math.abs(e.deltaX)&&rail.scrollWidth>rail.clientWidth){const next=Math.max(0,Math.min(rail.scrollWidth-rail.clientWidth,rail.scrollLeft+e.deltaY));if(Math.abs(next-rail.scrollLeft)>0){e.preventDefault();clearTimeout(state.hoverTimer);rail.scrollLeft=next;}}},{passive:false});
document.addEventListener('keydown',e=>{
  if(handleFeatureKey(e))return;
  if(comfort().keyboard_shortcuts===false)return;
  const typing=e.target.closest('input,textarea,select,[contenteditable="true"]');
  if(!modalOpen()&&!typing&&((e.key==='/'&&!e.ctrlKey&&!e.metaKey)||((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'))){e.preventDefault();guarded(openTopicSearch)();return;}
  if(!modalOpen()&&!typing&&!e.ctrlKey&&!e.metaKey&&e.key.toLowerCase()==='s'&&!e.repeat){e.preventDefault();guarded(moreIdeas)();return;}
  if(e.altKey||e.ctrlKey||e.metaKey||modalOpen()||e.target.closest('input,textarea,select,[contenteditable="true"]'))return;
  if(e.key==='Escape'){$('#moreMenu').hidden=true;stopPreview();return;}
  if(e.target.closest('#modes,#categories,.header-actions'))return;
  if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)&&state.items.length){e.preventDefault();state.keyboardAt=Date.now();const index=e.key==='Home'?0:e.key==='End'?state.items.length-1:state.index+(e.key==='ArrowRight'?1:-1);select(index,{focus:true});}
  else if(e.key==='Enter'&&(!e.target.closest('button,a')||e.target.closest('.tile'))){e.preventDefault();openWatch(e);}
  else if(e.code==='Space'&&(!e.target.closest('button,a')||e.target.closest('.tile'))){e.preventDefault();togglePreview(e);}
});
document.addEventListener('visibilitychange',()=>{if(document.hidden){stopPreview();watchPlayer.flush(true);saveRoomState(true);}else{refreshHealth();CVLocal.flushOutbox();checkAvailableDiscoveries();if(!state.activeWatch)refreshResume();swRegistration?.update().catch(()=>{});}});
window.addEventListener('pagehide',()=>{watchPlayer.flush(true);saveRoomState(true);});
window.addEventListener('beforeunload',()=>{watchPlayer.flush(true);saveRoomState(true);});

let installEvent=null,swRegistration=null;
window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installEvent=e;$('#installBtn').hidden=false;$('#installHint').hidden=true;});
$('#installBtn').onclick=guarded(async()=>{if(!installEvent)return;await installEvent.prompt();await installEvent.userChoice;installEvent=null;$('#installBtn').hidden=true;});
function showUpdate(worker){if(state.activeWatch){state.pendingUpdate=worker;return;}toast('Une mise à jour de ta salle est prête.',()=>worker.postMessage({type:'SKIP_WAITING'}),'Actualiser');}
async function setupPWA(){
  if(!('serviceWorker'in navigator))return;
  try{
    swRegistration=await navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'});await swRegistration.update();
    if(swRegistration.waiting)showUpdate(swRegistration.waiting);
    swRegistration.addEventListener('updatefound',()=>{const w=swRegistration.installing;w?.addEventListener('statechange',()=>{if(w.state==='installed'&&navigator.serviceWorker.controller)showUpdate(w);});});
    let reloading=false;navigator.serviceWorker.addEventListener('controllerchange',()=>{if(!reloading){reloading=true;if(state.activeWatch)toast('Interface mise à jour. Ferme puis rouvre la salle après ta vidéo.');else location.reload();}});
  }catch{}
}
async function init(){
  try{
    const boot=await api('/api/bootstrap');state.settings=boot.settings;state.profile=boot.profile;state.labels=boot.labels;state.moodLabels=boot.moods||{};state.videoFilters=boot.video_filters;state.filmFilters=boot.film_filters;state.health=boot.health;state.diagnostics=boot.diagnostics;
    applyComfort();$('#durationFilter').value=state.settings.duration_filter||'any';$('#versionLabel').textContent='V'+boot.health.version;
    renderModes();renderCategories();renderConnection();renderDiagnostics();const restored=await restoreRoom();state.ready=true;if(!restored)await loadSession({autoSearch:false});await refreshResume();renderIntentSummary();await resumeDiscovery();if(!state.search)openIntention({entry:true});
  }catch(e){renderEmpty('Lance Cinema Viewer avec « start.command », puis actualise cette fenêtre. Tes données restent sur ton Mac.');$('#emptyTitle').textContent='La salle n’est pas encore ouverte.';$('#emptySearch').hidden=true;$('#connectionText').textContent='Serveur à relancer';}
  setupPWA();setInterval(()=>{if(!document.hidden){refreshHealth();CVLocal.flushOutbox();checkAvailableDiscoveries();}},15000);
}
initFeatures();
initDiscovery();
init();
