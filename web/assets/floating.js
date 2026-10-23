/* V8: one local document, one YouTube iframe, no about:blank PiP window.
 * Pointer detection is inside the application viewport, not global macOS input.
 */
(() => {
  'use strict';
  class FloatingPlayer {
    constructor({dialog,player,getItem,getOptions,notice,onFeedback,onClose,onKeydown}){
      Object.assign(this,{dialog,player,getItem,getOptions,notice,onFeedback,onClose,onKeydown,mode:'full',pinned:false,input:'pointer'});
      this.homeSlot=dialog.querySelector('#watchSlot');this.tab=document.querySelector('#edgeTab');this.externalBar=document.querySelector('#externalBar');
      document.addEventListener('pointerdown',()=>{this.input='pointer';},{capture:true,passive:true});
      document.addEventListener('keydown',()=>{this.input='keyboard';},{capture:true});
      this.tab.onclick=()=>this.expand(true);
      this.tab.addEventListener('pointerenter',e=>{if(e.pointerType!=='touch'&&this.getOptions().edge_peek!==false)this.expand();});
      this.tab.addEventListener('pointerleave',()=>this.collapseLater());
      dialog.addEventListener('pointerenter',()=>{clearTimeout(this.hideTimer);this.hideTimer=null;});
      dialog.addEventListener('pointerleave',e=>{if(e.pointerType!=='touch')this.collapseLater();});
      dialog.addEventListener('focusout',()=>this.collapseLater());
      document.addEventListener('pointermove',e=>{
        if(!this.getItem()||e.pointerType==='touch'||this.getOptions().edge_peek===false)return;
        if(document.querySelector('dialog[open]:not(#watchDialog):not(.mini-mode)'))return;
        if(this.mode==='full'&&e.clientX>=innerWidth-12&&!document.fullscreenElement){
          this.dock({peek:true,quiet:true});return;
        }
        if(this.mode!=='docked')return;
        if(e.clientX>=innerWidth-24){this.expand();return;}
        const r=this.dialog.getBoundingClientRect();
        if(e.clientX<r.left-12||e.clientY<r.top-16||e.clientY>r.bottom+16)this.collapseLater();
      },{passive:true});
      window.addEventListener('pagehide',()=>this.player.flush(true));
    }
    full(){
      clearTimeout(this.hideTimer);this.hideTimer=null;this.mode='full';this.pinned=false;this.tab.hidden=true;this.dialog.inert=false;this.dialog.removeAttribute('aria-hidden');
      this.dialog.classList.remove('mini-mode','expanded','pinned');
      if(this.dialog.open)this.dialog.close();this.dialog.showModal();
    }
    dock({peek=false,quiet=false}={}){
      if(!this.getItem())return;
      if(document.fullscreenElement){document.exitFullscreen().then(()=>this.dock({peek,quiet})).catch(()=>{});return;}
      clearTimeout(this.hideTimer);this.hideTimer=null;this.mode='docked';this.pinned=false;this.dialog.querySelector('#pinWatch')?.setAttribute('aria-pressed','false');
      if(this.dialog.open)this.dialog.close();
      this.dialog.classList.add('mini-mode');this.dialog.classList.remove('expanded','pinned');this.dialog.show();this.tab.hidden=false;
      this.tab.textContent='◀ Ma vidéo';this.tab.title='Approche le bord droit pour ouvrir. P pour agrandir.';
      this.tab.focus({preventScroll:true});
      if(peek||this.getOptions().edge_peek===false)this.expand();else this.collapse();
      if(!quiet)this.notice('Ta vidéo continue. Approche le bord droit de Cinema Viewer pour l’afficher ; reviens dans la page pour la replier.');
    }
    expand(focus=false){
      if(this.mode!=='docked')return;
      clearTimeout(this.hideTimer);this.hideTimer=null;this.dialog.classList.add('expanded');this.dialog.inert=false;this.dialog.removeAttribute('aria-hidden');this.tab.setAttribute('aria-expanded','true');
      if(focus)this.dialog.querySelector('#watchPauseBtn')?.focus({preventScroll:true});
    }
    collapse(){
      if(this.mode!=='docked'||this.pinned)return;
      if(this.dialog.contains(document.activeElement))this.tab.focus({preventScroll:true});
      this.dialog.classList.remove('expanded');this.dialog.inert=true;this.dialog.setAttribute('aria-hidden','true');this.tab.setAttribute('aria-expanded','false');
    }
    collapseLater(){
      if(this.mode!=='docked'||this.pinned||this.getOptions().edge_peek===false||this.hideTimer)return;
      this.hideTimer=setTimeout(()=>{
        this.hideTimer=null;
        if(this.mode!=='docked'||this.pinned||this.dialog.matches(':hover')||this.tab.matches(':hover'))return;
        if(this.input==='keyboard'&&this.dialog.contains(document.activeElement))return;
        this.collapse();
      },380);
    }
    pin(){this.pinned=!this.pinned;this.dialog.classList.toggle('pinned',this.pinned);if(this.pinned)this.expand();return this.pinned;}
    // Compatibility calls from the V7 keyboard layer stay inside this document.
    detach(){this.dock();}
    returnHome(){this.full();}
    renderFeedback(){}
    feedbackStatus(){}
    status(status){this.tab.dataset.playing=String(status==='playing');}
    reset(){
      clearTimeout(this.hideTimer);this.hideTimer=null;this.mode='full';this.pinned=false;this.tab.hidden=true;this.externalBar.hidden=true;
      this.dialog.inert=false;this.dialog.removeAttribute('aria-hidden');this.dialog.classList.remove('mini-mode','expanded','pinned');this.player.slot=this.homeSlot;
    }
  }
  window.CinemaFloating=FloatingPlayer;
})();
