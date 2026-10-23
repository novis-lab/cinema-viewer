/* Shared, side-effect-free extractor. Injected into MAIN for page-owned data.
 * No evaluation of scraped JavaScript, no private YouTube API endpoints.
 */
(() => {
  'use strict';
  const ID = /^[\w-]{11}$/;
  const normal = value => String(value || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
  function cleanTitle(value) {
    const s = String(value || '').replace(/[\u200b-\u200f\ufeff]/g, '').replace(/\s+/g, ' ').trim();
    if (!s || s.length > 700) return '';
    const n = normal(s);
    const status = /en cours de lecture|now playing|currently playing|lire la video|play video|watch later|a regarder plus tard/gi;
    const time = /\b\d{1,3}:\d{2}(?::\d{2})?\b/g;
    const residue = n.replace(status, '').replace(time, '').replace(/[\s\-:|·•.,]/g, '');
    if (!/[a-z\u0400-\uffff]/i.test(residue)) return '';
    if (/(en cours de lecture|now playing|currently playing)/i.test(n) && /\b\d{1,3}:\d{2}/.test(n)) return '';
    if (['youtube','video','titre indisponible','private video','deleted video','video privee','video supprimee','en direct','live','shorts'].includes(n)) return '';
    return s.slice(0, 500);
  }
  function videoId(url) {
    try {
      const u = new URL(url, 'https://www.youtube.com');
      if (!['www.youtube.com','youtube.com','m.youtube.com','youtu.be'].includes(u.hostname)) return '';
      const v = u.hostname === 'youtu.be' ? u.pathname.slice(1).split('/')[0] : u.searchParams.get('v') || (/^\/(shorts|embed)\//.test(u.pathname) ? u.pathname.split('/')[2] : '');
      return ID.test(v || '') ? v : '';
    } catch { return ''; }
  }
  function duration(value) {
    const matches = String(value || '').match(/\b\d{1,3}:\d{2}(?::\d{2})?\b/g);
    if (!matches?.length) return null;
    const n = matches[0].split(':').reduce((a, p) => a * 60 + Number(p), 0);
    return n > 0 && n <= 86400 ? n : null;
  }
  function text(node) {
    if (!node) return '';
    if (typeof node === 'string') return node;
    return node.simpleText || node.content || (Array.isArray(node.runs) ? node.runs.map(x => x.text || '').join('') : '');
  }
  const thumbnail = id => `https://i.ytimg.com/vi/${id}/hqdefault.jpg`;
  function bestThumb(list, id) {
    const candidates = Array.isArray(list) ? list : [];
    return candidates.filter(x => /(^https:\/\/|^\/\/).*ytimg\.com\//.test(x?.url || '')).sort((a,b) => (b.width || 0) - (a.width || 0))[0]?.url?.replace(/^\/\//, 'https://') || thumbnail(id);
  }
  function base(id, title, more = {}) {
    if (!ID.test(id || '')) return null;
    return {youtube_id: id, url: `https://www.youtube.com/watch?v=${id}`, title: cleanTitle(title), channel:'', thumbnail:thumbnail(id), ...more};
  }
  function publicationMeta(label='', exact='', source='youtube_card', upcoming=false) {
    label=String(label||'').replace(/\s+/g,' ').trim().slice(0,180);
    const looksRelative=/(il y a|\bago\b|^hier$|^yesterday$|^today$|^aujourd’hui$|^aujourd'hui$)/i.test(label);
    const result={};
    if(looksRelative){result.published_label=label;result.published_observed_at=new Date().toISOString();}
    if(/^\d{4}-\d{2}-\d{2}(T[\d:.,+Z-]+)?$/.test(String(exact||'')))result.published_at=String(exact);
    if(result.published_at||result.published_label)result.published_source=source;
    if(upcoming)result.is_upcoming=true;
    return result;
  }
  function sortURL(root) {
    let result='',visits=0;
    function walk(n,depth=0){
      if(!n||typeof n!=='object'||depth>45||++visits>90000||result)return;
      const f=n.searchFilterRenderer;
      if(f&&/^(upload date|date de mise en ligne|date de publication)$/i.test(text(f.label).trim())){
        const ep=f.navigationEndpoint||{};
        const raw=ep.commandMetadata?.webCommandMetadata?.url;
        try{const url=new URL(raw||'', 'https://www.youtube.com');
          if(raw&&url.origin==='https://www.youtube.com'&&url.pathname==='/results')result=url.href;
        }catch{}
        if(!result&&ep.searchEndpoint?.query&&ep.searchEndpoint?.params){
          const u=new URL('https://www.youtube.com/results');u.searchParams.set('search_query',ep.searchEndpoint.query);u.searchParams.set('sp',ep.searchEndpoint.params);result=u.href;
        }
      }
      for(const value of Object.values(n))walk(value,depth+1);
    }
    walk(root);return result;
  }
  function readRenderer(r) {
    const id = r?.videoId;
    if (!ID.test(id || '')) return null;
    return base(id, text(r.title) || text(r.headline), {
      channel: text(r.ownerText) || text(r.shortBylineText) || text(r.longBylineText),
      thumbnail: bestThumb(r.thumbnail?.thumbnails, id),
      duration_seconds: Number(r.lengthSeconds) || duration(text(r.lengthText)),
      metadata: {extractor_version: 7, title_source:'ytInitialData', description:text(r.descriptionSnippet).slice(0,1800), ...publicationMeta(text(r.publishedTimeText),'','youtube_card',!!r.upcomingEventData)}
    });
  }
  function readLockup(r) {
    const id = r?.contentId || r?.onTap?.innertubeCommand?.watchEndpoint?.videoId;
    if (!ID.test(id || '') || (r.contentType && r.contentType !== 'LOCKUP_CONTENT_TYPE_VIDEO')) return null;
    const m = r.metadata?.lockupMetadataViewModel || r.lockupMetadataViewModel || {};
    let channel = '', publishedLabel='';
    for (const row of m.metadata?.contentMetadataViewModel?.metadataRows || []) {
      for (const part of row.metadataParts || []) {
        const t = part.text;
        if(publicationMeta(text(t)).published_label)publishedLabel=text(t);
        const cmds = t?.commandRuns || [];
        const isChannel = cmds.some(c => /\/(?:@|channel\/|c\/|user\/)/.test(c.onTap?.innertubeCommand?.commandMetadata?.webCommandMetadata?.url || '') || c.onTap?.innertubeCommand?.browseEndpoint?.browseId?.startsWith('UC'));
        if (isChannel && !channel) channel = text(t);
      }
    }
    // Only the first metadata part can be a channel fallback; views/date are rejected.
    if (!channel) {
      const first = m.metadata?.contentMetadataViewModel?.metadataRows?.[0]?.metadataParts?.[0];
      const candidate = text(first?.text);
      if (candidate && !/\b(vues?|views?|ago|il y a|abonne|subscribers?)\b/i.test(candidate)) channel = candidate;
    }
    let dur = null;
    const overlays = r.contentImage?.thumbnailViewModel?.overlays || [];
    for (const o of overlays) {
      for (const b of o.thumbnailOverlayBadgeViewModel?.thumbnailBadges || []) {
        dur = dur || duration(b.thumbnailBadgeViewModel?.text);
      }
    }
    return base(id, text(m.title), {channel, duration_seconds:dur, thumbnail:bestThumb(r.contentImage?.thumbnailViewModel?.image?.sources, id), metadata:{extractor_version:7,title_source:'lockupViewModel',...publicationMeta(publishedLabel)}});
  }
  function structured(root, {searchOnly=false}={}) {
    const found = new Map(); let visits = 0;
    function add(v) { if (v && (!found.has(v.youtube_id) || (!found.get(v.youtube_id).title && v.title))) found.set(v.youtube_id, v); }
    function walk(n, depth = 0) {
      if (!n || typeof n !== 'object' || depth > 45 || ++visits > 150000) return;
      if (searchOnly && (n.shelfRenderer || n.reelShelfRenderer || n.horizontalCardListRenderer || n.promotedSparklesWebRenderer || n.adSlotRenderer || n.channelRenderer || n.playlistRenderer)) return;
      if (Array.isArray(n)) { n.forEach(x => walk(x, depth+1)); return; }
      for (const key of ['videoRenderer','gridVideoRenderer','compactVideoRenderer','playlistVideoRenderer']) if (n[key]) add(readRenderer(n[key]));
      if (n.lockupViewModel) add(readLockup(n.lockupViewModel));
      for (const [key, value] of Object.entries(n)) if (!['trackingParams','accessibility','loggingDirectives','adPlacements','adSlots','playerAds'].includes(key)) walk(value, depth+1);
    }
    walk(root);
    return [...found.values()];
  }
  const CARD_SELECTOR = 'ytd-video-renderer,ytd-rich-item-renderer,ytd-grid-video-renderer,ytd-compact-video-renderer,ytd-playlist-video-renderer,yt-lockup-view-model';
  function card(container) {
    // A title heading first; a thumbnail link may provide ONLY the ID, never its text.
    const titleNodes = [
      ...container.querySelectorAll('a#video-title, a#video-title-link, .yt-lockup-metadata-view-model__title a, a.yt-lockup-metadata-view-model__title, h3 a, [role="heading"] a'),
      ...container.querySelectorAll('.yt-lockup-metadata-view-model__title, h3#video-title, h3, [role="heading"]')
    ];
    const idLink = titleNodes.find(n => videoId(n.href || n.getAttribute('href') || '')) || container.querySelector('a[href*="/watch?v="],a[href*="/shorts/"]');
    const id = videoId(idLink?.getAttribute('href'));
    if (!id) return null;
    let title = '';
    for (const el of titleNodes) {
      const linked = el.matches('a[href]') ? videoId(el.getAttribute('href')) : '';
      if (linked && linked !== id) continue;
      title = cleanTitle(el.getAttribute('title')) || cleanTitle(el.textContent);
      if (title) break;
    }
    const chEl = container.querySelector('ytd-channel-name a, #channel-name a, .yt-content-metadata-view-model__metadata-text a[href^="/@"], a[href^="/@"], a[href^="/channel/"]');
    const durEl = container.querySelector('ytd-thumbnail-overlay-time-status-renderer, #time-status, .yt-badge-shape__text, .yt-thumbnail-badge-view-model__badge, .yt-thumbnail-overlay-badge-view-model__badge');
    const publishedLabel=[...container.querySelectorAll('#metadata-line span,.yt-content-metadata-view-model__metadata-text')].map(e=>e.textContent).find(s=>publicationMeta(s).published_label)||'';
    const img = container.querySelector('img[src*="ytimg.com"],img[data-src*="ytimg.com"]');
    return base(id, title, {channel:(chEl?.textContent || '').replace(/\s+/g,' ').trim(), duration_seconds:duration(durEl?.textContent),
      thumbnail:bestThumb([{url:img?.currentSrc || img?.src || img?.getAttribute('data-src'), width:img?.naturalWidth}],id),
      metadata:{extractor_version:7,title_source:title?'heading':'missing',needs_metadata:!title,...publicationMeta(publishedLabel),is_short:(idLink?.getAttribute('href') || '').includes('/shorts/')}});
  }
  function page({useInitial=true}={}) {
    if (typeof document === 'undefined') return [];
    const found = new Map();
    const searchPage=location.pathname==='/results';
    document.querySelectorAll(CARD_SELECTOR).forEach(el => { if(searchPage && el.closest('ytd-shelf-renderer,ytd-reel-shelf-renderer,ytd-ad-slot-renderer,ytd-promoted-sparkles-web-renderer'))return; const v=card(el); if(v && !found.has(v.youtube_id)) found.set(v.youtube_id,v); });
    // MAIN world is essential: in an isolated content script this global is not available.
    if (useInitial && !location.pathname.startsWith('/feed/history')) {
      const root=searchPage?(globalThis.ytInitialData?.contents?.twoColumnSearchResultsRenderer?.primaryContents || globalThis.ytInitialData):globalThis.ytInitialData;
      const items=structured(root,{searchOnly:searchPage});
      for (const v of items) {
        const prev=found.get(v.youtube_id);
        if (!prev) found.set(v.youtube_id,v);
        else if(v.title) found.set(v.youtube_id,{...prev,...v,channel:v.channel||prev.channel,duration_seconds:v.duration_seconds||prev.duration_seconds,metadata:{...prev.metadata,...v.metadata}});
      }
    }
    return [...found.values()];
  }
  function jsonAfter(source, pattern) {
    const match=pattern.exec(source);
    if(!match) return null;
    const start=source.indexOf('{',match.index+match[0].length);
    if(start<0 || start>match.index+match[0].length+8) return null;
    let depth=0, quoted=false, escaped=false;
    for(let i=start;i<source.length && i<start+10000000;i++) {
      const c=source[i];
      if(quoted){if(escaped)escaped=false;else if(c==='\\')escaped=true;else if(c==='"')quoted=false;continue;}
      if(c==='"'){quoted=true;continue;}
      if(c==='{')depth++;
      else if(c==='}' && --depth===0){try{return JSON.parse(source.slice(start,i+1));}catch{return null;}}
    }
    return null;
  }
  function playerResponse(r, expectedId) {
    const v=r?.videoDetails;
    if(!v || !ID.test(v.videoId || '') || (expectedId && v.videoId!==expectedId))return null;
    const title=cleanTitle(v.title);
    if(!title)return null;
    const micro=r.microformat?.playerMicroformatRenderer || {};
    return base(v.videoId,title,{channel:v.author||'',duration_seconds:Number(v.lengthSeconds)||null,thumbnail:bestThumb(v.thumbnail?.thumbnails,v.videoId),
      metadata:{extractor_version:7,title_source:'player_metadata',description:String(v.shortDescription||'').slice(0,1800),keywords:Array.isArray(v.keywords)?v.keywords.slice(0,35):[],youtube_category:micro.category||'',language:micro.defaultAudioLanguage||'',unavailable:r.playabilityStatus?.status==='ERROR',...publicationMeta('',micro.publishDate||micro.uploadDate||'',micro.publishDate?'youtube_publish_date':'youtube_upload_date',v.isUpcoming===true)}});
  }
  function playerHTML(source, id) {
    // Parse page JSON; never eval the JavaScript surrounding it.
    const patterns=[/(?:var\s+)?ytInitialPlayerResponse\s*=/, /window\s*\[\s*["']ytInitialPlayerResponse["']\s*\]\s*=/, /["']ytInitialPlayerResponse["']\s*:/];
    for(const pattern of patterns){const r=playerResponse(jsonAfter(source,pattern),id);if(r)return r;}
    return null;
  }
  const api={publicationMeta,sortURL,normal,cleanTitle,videoId,duration,text,structured,card,page,playerHTML,playerResponse};
  globalThis.CVExtract=Object.freeze(api);
  if(typeof module!=='undefined' && module.exports)module.exports=api;
})();
