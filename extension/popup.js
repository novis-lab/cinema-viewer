'use strict';
const API='http://127.0.0.1:18765';
const $=id=>document.getElementById(id),sleep=ms=>new Promise(r=>setTimeout(r,ms));
let busy=false;
async function call(path,body){const r=await fetch(API+path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});if(!r.ok)throw new Error('Lance Cinema Viewer avant de continuer.');return r.json();}
async function historyTab(create){const tabs=await chrome.tabs.query({url:'https://www.youtube.com/feed/history*'});return tabs[0]||(create?chrome.tabs.create({url:'https://www.youtube.com/feed/history',active:true}):null);}
function message(s){$('status').textContent=s;}
async function render(){
  const d=await chrome.storage.local.get('cvHistoryImport'),s=d.cvHistoryImport;
  if(!s)return;
  const count=Number(s.collected||0),running=s.running||['running','stopping'].includes(s.status);
  $('progress').hidden=false;$('meter').hidden=false;$('meter').value=count;$('progress').textContent=`${count.toLocaleString('fr-FR')} / 3 000 vidéos`;
  $('stop').hidden=!running;$('stop').disabled=s.status==='stopping';
  $('collect').disabled=running||busy||count>=3000;
  $('collect').textContent=count>=3000?'Limite atteinte':count?'Continuer la récupération':'Récupérer mon historique';
  $('import').hidden=running||count===0;$('import').disabled=busy;
  $('import').textContent=`${s.status==='imported'?'Réimporter':'Importer'} ${count.toLocaleString('fr-FR')} vidéos`;
  if(!busy)message(s.message||'');
}
$('openApp').onclick=()=>chrome.tabs.create({url:API});
$('collect').onclick=async()=>{
  try{const t=await historyTab(true);message('Ouverture de l’historique…');let res;
    for(let i=0;i<14;i++){await sleep(i?600:1100);try{res=await chrome.tabs.sendMessage(t.id,{type:'START_HISTORY'});break;}catch{}}
    if(!res?.ok)throw new Error('Recharge la page Historique puis réessaie.');await render();
  }catch(e){message(e.message);}
};
$('stop').onclick=async()=>{try{const t=await historyTab(false);if(t)await chrome.tabs.sendMessage(t.id,{type:'STOP_HISTORY'});else{const d=await chrome.storage.local.get('cvHistoryImport');await chrome.storage.local.set({cvHistoryImport:{...d.cvHistoryImport,running:false,status:'ready',message:'Tampon prêt à importer.'}});}await render();}catch{message('Recharge la page Historique pour arrêter la collecte.');}};
$('import').onclick=async()=>{
  busy=true;await render();message('Import en cours…');
  try{const d=await chrome.storage.local.get(['cvHistoryBuffer','cvHistoryImport']);const items=(d.cvHistoryBuffer||[]).slice(0,3000);const r=await call('/api/import/history/replace',{items});
    await chrome.storage.local.set({cvHistoryImport:{...d.cvHistoryImport,running:false,status:'imported',imported:r.imported,message:`${r.imported.toLocaleString('fr-FR')} vidéos importées. Ouvre ta salle.`}});
  }catch(e){message(e.message);}
  finally{busy=false;await render();}
};
$('discover').onclick=async()=>{try{const r=await chrome.runtime.sendMessage({type:'SMART_DISCOVERY'});message(r?.ok?'Recherche lancée. Suis les résultats dans ta salle.':r?.error);}catch(e){message(e.message);}};
$('repair').onclick=async()=>{try{const r=await chrome.runtime.sendMessage({type:'REPAIR_METADATA'});message(r?.ok?'Réparation lancée. Aucun historique à réimporter.':r?.error);}catch(e){message(e.message);}};
$('scan').onclick=async()=>{try{const[t]=await chrome.tabs.query({active:true,currentWindow:true});if(!t?.url?.startsWith('https://www.youtube.com/'))throw new Error('Ouvre une page YouTube.');const r=await chrome.tabs.sendMessage(t.id,{type:'SCAN_PAGE'});message(r?.ok?`${r.count} vidéos lues.`:r?.error);}catch(e){message(e.message);}};
call('/api/health').then(r=>{$('health').textContent=r.version?.startsWith('0.8.')?'Ta salle est prête.':'Mets aussi l’application à jour en V8.';}).catch(()=>{$('health').textContent='Lance Cinema Viewer sur ton Mac.';});
render();chrome.storage.onChanged.addListener((changes,area)=>{if(area==='local'&&changes.cvHistoryImport)render();});
