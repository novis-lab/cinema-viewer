/* V8: publication labels, direct playback feedback, resume shelf and comfort.
 * Defined before app.js; initialised after its DOM/player objects exist.
 */
'use strict';
let floatWatch=null,watchTimer=null,watchDeadline=0,watchFeedbackBusy=false;
const publicationRequests=new Map();let publicationBudget=0;
function comfort(){return state.settings.accessibility||{};}
function reducedMotion(){return comfort().motion==='reduce'||matchMedia('(prefers-reduced-motion: reduce)').matches;}
function applyComfort(){
  const a=comfort(),root=document.documentElement;
  root.dataset.textSize=a.text_size||'normal';root.dataset.contrast=a.high_contrast?'high':'normal';root.dataset.motion=a.motion||'system';
}
function publicationText(item,short=false){
  const p=item?.publication;
  if(p?.date){
    const onlyDay=p.precision==='day',date=new Date(onlyDay?p.date+'T12:00:00Z':p.date);
    if(Number.isFinite(date.getTime())){
      const fmt=new Intl.DateTimeFormat('fr-FR',{day:'numeric',month:'short',year:'numeric',...(onlyDay?{timeZone:'UTC'}:{})});
      return (short?'':item.is_film?'Bande-annonce publiée le ':'Publié le ')+fmt.format(date);
    }
  }
  if(p?.approximate&&p.sort_at){
    const age=Math.max(0,(Date.now()-new Date(p.sort_at).getTime())/1000);
    if(Number.isFinite(age)){
      const [n,unit]=age<3600?[Math.max(1,Math.floor(age/60)),'minute']:age<86400?[Math.floor(age/3600),'heure']:age<2592000?[Math.floor(age/86400),'jour']:age<31536000?[Math.floor(age/2592000),'mois']:[Math.floor(age/31536000),'an'];
      const value=`${n} ${unit}${n>1&&unit!=='mois'?'s':''}`;
      return short?`Il y a ≈ ${value}`:`Publié il y a environ ${value} · estimation YouTube`;
    }
  }
  return short?'Date non disponible':'Date de publication à compléter';
}
async function requestMissingPublication(item){
  if(!item?.url||item.publication?.date||!state.health.extension_connected||!videoId(item))return;
  const last=publicationRequests.get(item.url)||0;if(Date.now()-last<600000||publicationBudget>=16)return;
  publicationRequests.set(item.url,Date.now());publicationBudget++;
  try {
    await api('/api/metadata/request',{urls:[item.url]});
    for(let pass=0;pass<12;pass++){
      await sleep(2000);const result=await api('/api/metadata/video?'+new URLSearchParams({url:item.url}));
      if(!result.item?.publication?.date)continue;
      const pub=result.item.publication;
      for(const v of [...state.items,...state.recentItems])if(v.url===item.url){v.publication=pub;v.metadata={...v.metadata,...result.item.metadata};}
      if(state.activeWatch?.url===item.url){state.activeWatch.publication=pub;$('#watchPublication').textContent=publicationText(state.activeWatch);}
      if(current()?.url===item.url)$('#stagePublication').textContent=publicationText(current());
      // Update the labels only; never reorder a row while it is being browsed.
      $$('#filmstrip .tile').forEach((tile,i)=>{const el=tile.querySelector('.tile-publication');if(el)el.textContent=publicationText(state.items[i],true);});
      break;
    }
  }catch{/* A missing date is explicit; no fake publication date on network errors. */}
}
function renderViewControls(){
  $('#viewSwitch').hidden=state.mode!=='videos';$('#freshnessWrap').hidden=state.mode!=='videos'||state.orderBy!=='newest';
  $('#freshnessFilter').value=String(state.publishedWithin||0);$('#newestNote').hidden=state.mode!=='videos'||state.orderBy!=='newest';
  $$('#viewSwitch button').forEach(b=>{b.classList.toggle('active',b.dataset.order===state.orderBy);b.setAttribute('aria-pressed',String(b.dataset.order===state.orderBy));});
}
async function changeOrder(order){
  if(order===state.orderBy)return;await cancelDiscovery();stopPreview();state.orderBy=order;state.publishedWithin=0;state.items=[];state.trail=[];
  renderViewControls();renderEmpty('Je trie tes propositions…');await loadSession();
}
function renderResumeShelf(){
  const items=state.recentItems.filter(x=>resumeSeconds(x)>0).slice(0,4),host=$('#resumeList');
  $('#resumeShelf').hidden=!items.length;
  if(host.contains(document.activeElement))return; // Do not steal keyboard focus on a progress update.
  host.replaceChildren();
  for(const item of items){
    const wrapper=document.createElement('div');wrapper.className='resume-card';
    const button=document.createElement('button');button.className='resume-open';button.type='button';
    const position=resumeSeconds(item),total=Number(item.progress?.duration_seconds)||0,remaining=total?Math.max(0,total-position):0;
    button.innerHTML=`<span class="resume-card-art"><img alt="" loading="lazy">${total?`<progress value="${position}" max="${total}" aria-label="Position de lecture"></progress>`:''}</span><span><strong>${escapeHTML(displayTitle(item))}</strong><small>▶ ${shortDuration(position)}${remaining?' · reste '+duration(remaining):''}</small></span>`;
    button.setAttribute('aria-label',`Reprendre ${displayTitle(item)} à ${shortDuration(position)}`);bindImage(button.querySelector('img'),item);
    button.onclick=e=>openWatch(e,item);
    const dismiss=document.createElement('button');dismiss.className='resume-dismiss';dismiss.type='button';dismiss.textContent='×';dismiss.title='Retirer de Reprendre, garder dans l’historique';dismiss.setAttribute('aria-label',`Retirer ${displayTitle(item)} de Reprendre, sans effacer l’historique`);
    dismiss.onclick=guarded(async()=>{await api('/api/playback/dismiss',{url:item.url});$('#resumeAllBtn').focus({preventScroll:true});await refreshResume();toast('Retirée de Reprendre. La vidéo et sa position restent dans l’historique.');});
    wrapper.append(button,dismiss);host.appendChild(wrapper);
  }
}
function renderWatchFeedback(){
  const item=state.activeWatch;if(!item)return;
  for(const b of $$('[data-watch-rating]')){
    const active=b.dataset.watchRating===item.rating||(b.dataset.watchRating==='like'&&item.rating==='love');b.setAttribute('aria-pressed',String(active));b.disabled=watchFeedbackBusy;
  }
  $('#watchSeenBtn').setAttribute('aria-pressed',String(!!item.seen));$('#watchSeenBtn').textContent=item.seen?'✓ Déjà vue':'✓ Déjà vu';$('#watchSeenBtn').disabled=watchFeedbackBusy;
  $('#watchSaveBtn').setAttribute('aria-pressed',String(!!item.saved));$('#watchSaveBtn').textContent=item.saved?'✓ Gardé':'＋ À garder';$('#watchSaveBtn').disabled=watchFeedbackBusy;
  floatWatch?.renderFeedback();
}
async function watchFeedback(action){
  const item=state.activeWatch;if(!item||watchFeedbackBusy)return;
  if((action===item.rating)||(action==='like'&&item.rating==='love'))action='neutral';
  watchFeedbackBusy=true;renderWatchFeedback();$('#watchFeedbackStatus').textContent='Enregistrement de ton avis…';
  try {
    await api('/api/feedback',{url:item.url,action});
    const patch=['save','unsave'].includes(action)?{saved:action==='save'}:['seen','unseen'].includes(action)?{seen:action==='seen'}:{rating:action};
    Object.assign(item,patch);
    for(const v of [...state.items,...state.recentItems])if(v.url===item.url)Object.assign(v,patch);
    if(state.activeWatch?.url===item.url){
      Object.assign(state.activeWatch,patch);
      $('#watchFeedbackStatus').textContent=({like:'J’aime · tes prochaines idées en tiendront compte.',meh:'Bof · avis enregistré.',dislike:'Pas pour moi · cette vidéo ne sera plus recommandée.',neutral:'Avis retiré.',save:'Gardée pour une autre soirée.',unsave:'Retirée de tes envies.',seen:'Marquée déjà vue. La lecture continue.',unseen:'La mention Déjà vu est retirée.'})[action]||'Avis enregistré.';
    }
    floatWatch?.feedbackStatus($('#watchFeedbackStatus').textContent);
    if(current()?.url===item.url)updateActions();
    // No stop(), no selection regeneration. Your current video keeps playing.
  }catch(e){$('#watchFeedbackStatus').textContent='Avis non enregistré : '+e.message;floatWatch?.feedbackStatus($('#watchFeedbackStatus').textContent);}
  finally{watchFeedbackBusy=false;renderWatchFeedback();}
}
function updateWatchStatus(status,detail=''){
  const b=$('#watchPauseBtn');if(!b)return;
  b.disabled=['idle','loading','error','unavailable'].includes(status);b.textContent=status==='playing'?'Ⅱ Pause':'▶ Lire';
  b.setAttribute('aria-label',status==='playing'?'Mettre en pause':'Lancer ou reprendre la lecture');
  $('#watchBlockedNotice').hidden=status!=='blocked';
  floatWatch?.status(status,detail);
}
function clearWatchTimer(){clearInterval(watchTimer);watchTimer=null;watchDeadline=0;if($('#sleepSelect'))$('#sleepSelect').value='0';if($('#watchTimerStatus'))$('#watchTimerStatus').textContent='';}
function setWatchTimer(minutes){
  clearWatchTimer();if(!minutes)return;
  $('#sleepSelect').value=String(minutes);watchDeadline=Date.now()+minutes*60000;
  const tick=()=>{
    const remaining=watchDeadline-Date.now();
    if(remaining<=0){watchPlayer.pause();clearWatchTimer();$('#watchTimerStatus').textContent='Minuteur terminé · lecture en pause.';return;}
    $('#watchTimerStatus').textContent=`Pause dans ${Math.ceil(remaining/60000)} min`;
  };tick();watchTimer=setInterval(tick,1000);
}
async function toggleWatchFullscreen(){
  if(!state.activeWatch)return;
  if(document.fullscreenElement){await document.exitFullscreen();return;}
  if(floatWatch.mode==='docked')floatWatch.full();
  await $('#watchRoom').requestFullscreen();
}
function handleFeatureKey(e){
  if(e.defaultPrevented||e.repeat||e.altKey||e.ctrlKey||e.metaKey||e.target.closest?.('input,textarea,select,[contenteditable="true"]'))return false;
  const options=comfort(),key=e.key.toLowerCase();if(options.keyboard_shortcuts===false)return false;
  if(key==='?'){e.preventDefault();stopPreview();if(!$('#helpDialog').open)$('#helpDialog').showModal();return true;}
  const otherModal=e.target.closest?.('dialog[open]:not(#watchDialog):not(.mini-mode)');
  if(state.activeWatch&&!otherModal){
    const inWatch=floatWatch.mode!=='docked'||e.target.closest?.('#watchDialog');
    if(['1','2','3','0'].includes(key)&&inWatch){e.preventDefault();watchFeedback({'1':'like','2':'meh','3':'dislike','0':'neutral'}[key]);return true;}
    if(key==='p'){e.preventDefault();if(floatWatch.mode==='docked')floatWatch.full();else floatWatch.dock();return true;}
    if(inWatch){
      if(key==='escape'){e.preventDefault();closeWatch();return true;}
      // Space on a button activates that button, rather than swallowing native a11y behaviour.
      if(key==='k'||(e.code==='Space'&&!e.target.closest?.('button,a,summary'))){e.preventDefault();watchPlayer.toggle();return true;}
      if(key==='j'||key==='l'){e.preventDefault();watchPlayer.seek(key==='j'?-10:10);return true;}
      if(key==='m'){e.preventDefault();watchPlayer.mute();return true;}
      if(key==='f'){e.preventDefault();guarded(toggleWatchFullscreen)();return true;}
    }
  }
  if(!modalOpen()&&key==='r'&&state.recentItem){e.preventDefault();openWatch(e,state.recentItem);return true;}
  return false;
}
function openComfort(){
  stopPreview();const a=comfort();$('#textSize').value=a.text_size||'normal';$('#motionSetting').value=a.motion||'system';
  for(const [id,key,def] of [['highContrast','high_contrast',false],['captionsSetting','captions',false],['hoverSetting','hover_selection',true],['shortcutsSetting','keyboard_shortcuts',true],['edgeSetting','edge_peek',true],['pipReturnSetting','pip_return',true]])$('#'+id).checked=a[key]??def;
  $('#accessibilityDialog').showModal();
}
function initFeatures(){
  floatWatch=new CinemaFloating({dialog:$('#watchDialog'),player:watchPlayer,getItem:()=>state.activeWatch,getOptions:comfort,notice:toast,onFeedback:watchFeedback,onClose:closeWatch,onKeydown:handleFeatureKey});
  $('#posterPlay').onclick=e=>openWatch(e);
  for(const b of $$('[data-watch-rating]'))b.onclick=()=>watchFeedback(b.dataset.watchRating);
  $('#watchSeenBtn').onclick=()=>watchFeedback(state.activeWatch?.seen?'unseen':'seen');
  $('#watchSaveBtn').onclick=()=>watchFeedback(state.activeWatch?.saved?'unsave':'save');
  $('#watchPauseBtn').onclick=()=>watchPlayer.toggle();$('#watchStartBtn').onclick=()=>watchPlayer.toggle();
  $('#watchBackBtn').onclick=()=>watchPlayer.seek(-10);$('#watchForwardBtn').onclick=()=>watchPlayer.seek(10);
  $('#dockBtn').onclick=()=>floatWatch.dock();$('#expandWatch').onclick=()=>floatWatch.full();
  $('#pinWatch').onclick=()=>$('#pinWatch').setAttribute('aria-pressed',String(floatWatch.pin()));
  $('#returnPipBtn').onclick=()=>floatWatch.returnHome();$('#stopPipBtn').onclick=closeWatch;
  $('#speedSelect').onchange=()=>watchPlayer.speed(Number($('#speedSelect').value));$('#sleepSelect').onchange=()=>setWatchTimer(Number($('#sleepSelect').value));
  $('#copyTimestampBtn').onclick=guarded(async()=>{
    if(!state.activeWatch)return;const s=watchPlayer.snapshot(),url=new URL(CVPlayers.playable(state.activeWatch).url);url.searchParams.set('t',Math.floor(s.startSeconds)+'s');
    try{await navigator.clipboard.writeText(url.href);$('#watchFeedbackStatus').textContent='Lien copié à '+shortDuration(s.startSeconds)+'.';}
    catch{$('#watchFeedbackStatus').textContent='Chrome n’autorise pas le presse-papiers. Le lien est disponible dans « Ouvrir dans YouTube ».';$('#watchExternal').href=url.href;}
  });
  for(const b of $$('#viewSwitch button'))b.onclick=guarded(()=>changeOrder(b.dataset.order));
  $('#freshnessFilter').onchange=guarded(async()=>{state.publishedWithin=Number($('#freshnessFilter').value);state.items=[];state.trail=[];await loadSession();});
  $('#resumeAllBtn').onclick=guarded(async()=>{$('#historyStatus').value='in_progress';await openHistory();});
  $('#repairDatesBtn').onclick=guarded(()=>repairTitles(200,true,'dates'));
  $('#a11yBtn').onclick=openComfort;$('#helpBtn').onclick=()=>$('#helpDialog').showModal();
  $('#accessibilityForm').onsubmit=guarded(async e=>{
    e.preventDefault();const a={text_size:$('#textSize').value,motion:$('#motionSetting').value,
      high_contrast:$('#highContrast').checked,captions:$('#captionsSetting').checked,hover_selection:$('#hoverSetting').checked,keyboard_shortcuts:$('#shortcutsSetting').checked,edge_peek:$('#edgeSetting').checked,pip_return:$('#pipReturnSetting').checked};
    state.settings=await api('/api/settings',{accessibility:a});applyComfort();$('#accessibilityDialog').close();toast('Ton confort est enregistré. Les sous-titres s’appliquent aux prochaines lectures.');
  });
}
