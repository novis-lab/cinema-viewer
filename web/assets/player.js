/* Only an explicit click/Enter starts playback. Browsing never loads this SDK.
 * Public YouTube IFrame player (no Data API/key). V8 keeps the iframe in the
 * actual localhost document, including the right-edge drawer.
 * https://developers.google.com/youtube/iframe_api_reference
 */
(() => {
  'use strict';
  const sdks = new WeakMap();
  function loadSDK(win = window) {
    if (win.YT?.Player) return Promise.resolve(win.YT);
    if (sdks.has(win)) return sdks.get(win);
    const promise = new Promise((resolve, reject) => {
      const doc = win.document;
      const fail = () => { doc.getElementById('cv-youtube-sdk')?.remove(); sdks.delete(win); reject(new Error('Le lecteur YouTube ne répond pas ou est bloqué.')); };
      const timer = setTimeout(fail, 15000);
      win.onYouTubeIframeAPIReady = () => { clearTimeout(timer); resolve(win.YT); };
      const tag = doc.createElement('script'); tag.id = 'cv-youtube-sdk'; tag.src = 'https://www.youtube.com/iframe_api';
      tag.onerror = () => { clearTimeout(timer); fail(); }; doc.head.appendChild(tag);
    });
    sdks.set(win, promise); return promise;
  }
  function getId(url) {
    try { const u = new URL(url); if (!['www.youtube.com','youtube.com','m.youtube.com','youtu.be'].includes(u.hostname)) return '';
      const id = u.searchParams.get('v') || (u.hostname === 'youtu.be' ? u.pathname.slice(1) : ''); return /^[\w-]{11}$/.test(id || '') ? id : '';
    } catch { return ''; }
  }
  function playable(item) { const url = item?.is_film ? item.trailer_url : item?.url; return { id:getId(url), url:url || '' }; }
  const errors = {2:'Lien vidéo invalide.',5:'Cette vidéo ne peut pas être décodée.',100:'Vidéo supprimée ou privée.',101:'L’auteur n’autorise pas la lecture intégrée.',150:'L’auteur n’autorise pas la lecture intégrée.',153:'YouTube n’a pas reçu l’identification du lecteur intégré. Réessaie ici ou ouvre cette vidéo dans YouTube.'};
  class Player {
    constructor(slot, {preview=false,onStatus=()=>{},onProgress=()=>{}}={}) {
      Object.assign(this,{slot,preview,onStatus,onProgress:preview?()=>{}:onProgress,generation:0,player:null,timers:[],active:false,played:false,elapsed:0,ready:false,playing:false});
    }
    sample() {
      if (!this.player || this.preview) return;
      let position=this.position||0, rate=1;
      try { const n=Number(this.player.getCurrentTime()); if(Number.isFinite(n))position=n; rate=this.player.getPlaybackRate?.()||1; } catch {}
      const clock=performance.now()/1000, dt=clock-this.lastClock, diff=position-this.lastPosition;
      if(this.playing&&diff>0&&diff<dt*Math.max(3,rate+1)+1&&dt<5)this.elapsed+=Math.min(dt,diff/Math.max(.25,rate));
      this.position=position; this.lastPosition=position; this.lastClock=clock;
    }
    flush(final=false) {
      if(this.preview||!this.player)return;this.sample();if(!this.played||this.elapsed<.1)return;
      let duration=0;try{duration=Number(this.player.getDuration())||0;}catch{}
      this.lastReport=performance.now();
      this.onProgress({seconds:this.elapsed,played_seconds:this.elapsed,position_seconds:this.position||0,duration,duration_seconds:duration,ended:!!this.ended,client_at:Date.now(),final});
    }
    snapshot() {
      this.sample();let muted=this.preview,volume=100,rate=1;
      try { muted=!!this.player?.isMuted?.(); volume=this.player?.getVolume?.()??100; rate=this.player?.getPlaybackRate?.()||1; } catch {}
      return {item:this.item,startSeconds:this.position||0,play:this.playing||(!this.ready&&this.requestedPlay),muted,volume,rate,elapsed:this.elapsed,played:this.played,captions:this.captions};
    }
    stop(status='idle') {
      this.flush(true);this.generation++;this.active=false;this.ready=false;this.playing=false;
      for(const t of this.timers){clearTimeout(t);clearInterval(t);}this.timers=[];
      if(this.player){try{this.player.stopVideo();this.player.destroy();}catch{}}
      this.player=null;this.slot.replaceChildren();this.onStatus(status);
    }
    async start(item,{userInitiated=false,startSeconds=0,play=true,muted=false,volume=100,rate=1,elapsed=0,played=false,captions=false}={}) {
      if(!userInitiated)return;
      this.stop();const token=this.generation,media=playable(item);
      if(!media.id){this.onStatus('unavailable');return;}
      if(this.preview){startSeconds=item.is_film?5:(Number(item.duration_seconds)>100?Math.min(30,Math.round(Number(item.duration_seconds)*.1)):0);muted=true;play=true;}
      Object.assign(this,{active:true,item,played,playing:false,ready:false,elapsed,ended:false,captions,requestedPlay:play,
        position:Math.max(0,Number(startSeconds)||0),lastPosition:Math.max(0,Number(startSeconds)||0),lastClock:performance.now()/1000,lastReport:performance.now()});
      this.onStatus('loading');
      // Create the iframe synchronously in the click handler, BEFORE loading the
      // async SDK, to preserve Chrome's direct-play intent as far as possible.
      const doc=this.slot.ownerDocument,win=doc.defaultView,frame=doc.createElement('iframe');
      frame.id='cv-player-'+crypto.randomUUID();frame.title=this.preview?'Extrait muet sur demande':(item.title||'Lecture');
      const params=new URLSearchParams({enablejsapi:'1',origin:location.origin,playsinline:'1',controls:this.preview?'0':'1',
        autoplay:play?'1':'0',mute:muted?'1':'0',start:String(Math.floor(this.position)),rel:'0',hl:'fr',cc_lang_pref:'fr'});
      if(captions)params.set('cc_load_policy','1');if(this.preview)params.set('end',String(Math.floor(this.position)+18));
      frame.src=`https://www.youtube-nocookie.com/embed/${media.id}?${params}`;
      frame.allow='autoplay; encrypted-media; picture-in-picture; fullscreen';frame.allowFullscreen=true;
      frame.referrerPolicy='strict-origin-when-cross-origin';frame.setAttribute('frameborder','0');this.slot.replaceChildren(frame);
      try {
        const YT=await loadSDK(win);if(token!==this.generation)return;
        let previewStarted=false;
        const timeout=setTimeout(()=>{if(token!==this.generation)return;this.stop('unavailable');this.onStatus('error','Le lecteur ne répond pas. La vidéo reste accessible sur YouTube.');},16000);this.timers.push(timeout);
        this.player=new YT.Player(frame,{events:{
          onReady:e=>{
            if(token!==this.generation){try{e.target.destroy();}catch{}return;}
            clearTimeout(timeout);this.ready=true;
            if(muted)e.target.mute();else e.target.unMute();
            try{e.target.setVolume?.(volume);e.target.setPlaybackRate?.(rate);}catch{}
            // URL already names the video and start point: no second cue/reload.
            if(play)e.target.playVideo();else e.target.pauseVideo();
            if(!play)this.onStatus('paused');
            if(this.preview)this.timers.push(setTimeout(()=>{if(token===this.generation&&!previewStarted)this.stop('blocked');},9000));
          },
          onStateChange:e=>{
            if(token!==this.generation)return;
            this.sample();this.playing=e.data===1;
            if(this.playing){this.played=true;this.ended=false;this.onStatus('playing');
              if(this.preview&&!previewStarted){previewStarted=true;this.timers.push(setTimeout(()=>{if(token===this.generation)this.stop('finished');},18000));}
            }else if(e.data===2){this.flush();this.onStatus('paused');}
            else if(e.data===0){if(this.preview)this.stop('finished');else{this.ended=true;this.flush();this.onStatus('ended');}}
          },
          onError:e=>{if(token!==this.generation)return;this.stop('unavailable');this.onStatus('error',errors[e.data]||'Lecture intégrée indisponible.');},
          onAutoplayBlocked:()=>{if(token!==this.generation)return;if(this.preview)this.stop('blocked');else this.onStatus('blocked');}
        }});
        if(!this.preview)this.timers.push(setInterval(()=>{if(token!==this.generation||!this.player)return;this.sample();if(this.playing&&performance.now()-this.lastReport>=5000)this.flush();},500));
      }catch(e){if(token===this.generation){this.stop('unavailable');this.onStatus('error',e.message);}}
    }
    toggle(){if(!this.ready)return false;try{if(this.playing)this.player.pauseVideo();else this.player.playVideo();return true;}catch{return false;}}
    pause(){if(!this.ready)return;try{this.player.pauseVideo();}catch{}this.flush(true);}
    seek(delta){if(!this.ready)return;this.sample();try{const end=this.player.getDuration()||86400;this.player.seekTo(Math.max(0,Math.min(end,(this.position||0)+delta)),true);}catch{}this.sample();this.flush(true);}
    mute(){if(!this.ready)return;try{if(this.player.isMuted())this.player.unMute();else this.player.mute();}catch{}}
    speed(rate){if(!this.ready)return;try{this.player.setPlaybackRate?.(rate);}catch{}}
    transferTo(slot){
      if(!this.active||!this.item)return Promise.resolve();
      const snapshot=this.snapshot();this.stop();this.slot=slot;
      // Intent comes from an existing, user-started playback. Never duplicate it.
      return this.start(snapshot.item,{...snapshot,userInitiated:true});
    }
  }
  window.CVPlayers={Player,playable,getId};
})();
