/* Bounded diversity before metadata fetches. Never visits channel /videos pages. */
(() => {
  'use strict';
  function key(value){return String(value||'').normalize('NFKD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/^@/,'').trim();}
  function diverse(items,{limit=24,perChannel=3}={}){
    const groups=new Map(),seen=new Set();
    for(const v of items){
      if(!v?.youtube_id||!v.title||seen.has(v.youtube_id))continue;
      seen.add(v.youtube_id);
      const k=key(v.channel)||'unknown:'+v.youtube_id;
      if(!groups.has(k))groups.set(k,[]);
      const g=groups.get(k);if(g.length<perChannel)g.push(v);
    }
    const out=[];for(let round=0;round<perChannel;round++){
      for(const g of groups.values()){if(g[round])out.push(g[round]);if(out.length>=limit)return out;}
    }
    return out;
  }
  const api={diverse,key};globalThis.CVDiscovery=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})();
