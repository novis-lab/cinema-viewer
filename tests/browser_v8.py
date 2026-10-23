"""V8 DOM regression with a real local API/SQLite.
This managed Chromium blocks navigation: DOM is loaded in an about:blank
fixture. Storage, YouTube SDK, remote imagery and result batches are simulated.
"""
import json,os,re,socket,subprocess,sys,tempfile,time
from pathlib import Path
from datetime import datetime, timedelta, timezone
import httpx
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
OUT=Path(os.environ.get('CV_TEST_OUTPUT',tempfile.gettempdir()))/'cinema-viewer-v8-checks'
OUT.mkdir(parents=True,exist_ok=True)
MOCK=r'''window.YT={Player:class{constructor(frame,o){this.frame=typeof frame==='string'?document.getElementById(frame):frame;this.e=o.events;this.frame.srcdoc=window.__testFrameHTML||"<body style=\"background:#091316;color:#ecd2aa\">Lecteur simulé</body>";const q=new URL(this.frame.src).searchParams;this.pos=Number(q.get('start'))||0;this.playing=false;this.muted=q.get('mute')==='1';this.rate=1;this.volume=100;this.clock=setInterval(()=>{if(this.playing)this.pos+=.2*this.rate},200);setTimeout(()=>{if(!this.dead)this.e.onReady({target:this})},40)}getCurrentTime(){return this.pos}getDuration(){return 3600}getPlaybackRate(){return this.rate}setPlaybackRate(v){this.rate=v}getVolume(){return this.volume}setVolume(v){this.volume=v}isMuted(){return this.muted}mute(){this.muted=true}unMute(){this.muted=false}playVideo(){if(!this.dead){this.playing=true;this.e.onStateChange({target:this,data:1})}}pauseVideo(){if(!this.dead){this.playing=false;this.e.onStateChange({target:this,data:2})}}seekTo(v){this.pos=v}stopVideo(){this.playing=false}destroy(){this.dead=true;clearInterval(this.clock);this.frame?.remove()}}};window.onYouTubeIframeAPIReady?.();'''
ART='''<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><defs><linearGradient id="g"><stop stop-color="#182733"/><stop offset=".6" stop-color="#685249"/><stop offset="1" stop-color="#302733"/></linearGradient><radialGradient id="s"><stop stop-color="#f6dbab"/><stop offset="1" stop-color="#ad744b"/></radialGradient></defs><rect width="1280" height="720" fill="url(#g)"/><circle cx="840" cy="238" r="113" fill="url(#s)"/><path d="M0 510L270 305 530 510 865 325 1280 565V720H0Z" fill="#14242a"/><path d="M0 644L334 503 680 669 993 547 1280 680V720H0Z" fill="#0d1a20"/></svg>'''
FRAME='''<html lang="fr"><style>html,body{margin:0;height:100%;background:#091316;color:#ecd2aa;font:18px system-ui}body{display:grid;place-content:center;text-align:center}span{font-size:12px;letter-spacing:3px;opacity:.5}</style><body><span>LECTEUR SIMULÉ POUR LE TEST</span><h1>Une histoire à découvrir</h1><p>Le même lecteur. Tes commandes, toujours là.</p></body></html>'''
checks=[]
def ok(s):checks.append(s);print('PASS',s,flush=True)
def ready(p):p.wait_for_function('watchPlayer.ready && watchPlayer.playing')
def main():
 with tempfile.TemporaryDirectory(prefix='cv8-ui-') as folder:
  sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close();base=f'http://127.0.0.1:{port}'
  code=f"from server.main import app,LOCAL_ORIGINS;LOCAL_ORIGINS.add('{base}');import uvicorn;uvicorn.run(app,host='127.0.0.1',port={port},log_level='warning')"
  log=open(OUT/'server.log','w');server=subprocess.Popen([sys.executable,'-c',code],cwd=ROOT,env={**os.environ,'CINEMA_VIEWER_DATA_DIR':folder},stdout=log,stderr=log)
  browser=None
  try:
   for _ in range(80):
    try:
     if httpx.get(base+'/api/health',timeout=.5).is_success:break
    except httpx.HTTPError:pass
    time.sleep(.1)
   def api(path,body=None):
    r=httpx.get(base+path,timeout=10) if body is None else httpx.post(base+path,json=body,timeout=10)
    assert r.is_success,(path,r.text)
    return r.json()
   titles=['La science d’une aventure impossible','Dans les coulisses d’un défi géant','Une nuit au cœur de l’univers : science','Ce jeu vidéo a tout changé','Voyage en train : une rencontre inattendue','Les forêts et leurs secrets : documentaire nature','Physique : une idée, mille possibilités','Comment la science voit le monde']
   def vid(n):return {'url':f'https://www.youtube.com/watch?v=v8ui{n:07d}','title':titles[(n-1)%8]+(' · '+str(n) if n>8 else ''),'channel':(['Ego','Amixem','Astre'][n%3] if n<4 else f'Atelier découverte {n}'),'duration_seconds':2400,'metadata':{'published_at':(datetime.now(timezone.utc)-timedelta(days=n%20)).date().isoformat(),'published_source':'youtube_microformat'}}
   api('/api/import/candidates',{'items':[vid(n) for n in range(1,34)]})
   api('/api/import/history',{'items':[vid(100),vid(101)]});api('/api/settings',{'auto_discovery':0})
   at=int(time.time()*1000)-20000
   for n in [40,41,42]:api('/api/playback',{'item':vid(n),'position_seconds':n*20,'played_seconds':10,'duration_seconds':2400,'client_at':at+n,'origin':'cinema'})
   with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox'])
    ctx=browser.new_context(viewport={'width':1440,'height':1000},service_workers='block')
    ctx.route('https://i.ytimg.com/**',lambda r:r.fulfill(status=200,content_type='image/svg+xml',body=ART))
    ctx.route('https://www.youtube-nocookie.com/embed/**',lambda r:r.fulfill(status=200,content_type='text/html',body=FRAME))
    ctx.route('https://www.youtube.com/iframe_api',lambda r:r.fulfill(status=200,content_type='application/javascript',body=MOCK))
    ctx.add_init_script('window.__testFrameHTML='+json.dumps(FRAME)+';'+MOCK)
    errors=[]
    def load_app(saved=None):
     pg=ctx.new_page();pg.set_default_timeout(12000);pg.on('pageerror',lambda e:errors.append(str(e)))
     def bridge(path,opts):
      r=httpx.request(opts.get('method','GET'),base+path,content=opts.get('body'),headers={'Content-Type':'application/json'},timeout=20)
      return {'body':r.text,'status':r.status_code}
     pg.expose_function('cvTestAPI',bridge)
     html=(ROOT/'web/index.html').read_text();html=re.sub(r'<link[^>]+>','',html);html=re.sub(r'<script[^>]*src[^>]*></script>','',html)
     pg.set_content(html)
     for name in ['app.css','discovery.css']:pg.add_style_tag(content=(ROOT/'web/assets'/name).read_text())
     setup='window.testStorage='+json.dumps(saved or {})+";Object.defineProperty(window,'localStorage',{value:{getItem:k=>window.testStorage[k]??null,setItem:(k,v)=>{window.testStorage[k]=String(v)},removeItem:k=>{delete window.testStorage[k]}}});window.fetch=async(path,opts={})=>{const r=await window.cvTestAPI(path,opts);return new Response(r.body,{status:r.status,headers:{'Content-Type':'application/json'}});};if(!crypto.randomUUID)crypto.randomUUID=()=>String(Math.random()).slice(2)+'-test';"
     pg.add_script_tag(content=setup+"window.__testFrameHTML="+json.dumps(FRAME)+";"+MOCK)
     for name in ['player.js','storage.js','floating.js','features.js','discovery.js','app.js']:pg.add_script_tag(content=(ROOT/'web/assets'/name).read_text())
     return pg
    page=load_app();expect(page.locator('#intentDialog')).to_be_visible()
    assert page.locator('iframe').count()==0
    page.screenshot(path=str(OUT/'entree.png'),full_page=True)
    page.locator('#intentSkip').click();expect(page.locator('#stageContent')).to_be_visible()
    expect(page.locator('#resumeList .resume-card')).to_have_count(3)
    for selector in ['#loveBtn','#mehBtn','#dislikeBtn','#seenBtn','#saveBtn']:
     expect(page.locator(selector)).to_be_visible()
    assert 'Publié le' in page.locator('#stagePublication').inner_text()
    ok('fixture entry can be skipped, dates/resume and all dashboard opinions visible; no iframe')
    page.locator('#filmstrip .tile').nth(2).hover();page.wait_for_timeout(400);page.keyboard.press('ArrowRight');assert page.locator('iframe').count()==0
    chosen=page.evaluate('current().url');page.keyboard.press('Enter');ready(page)
    assert page.evaluate('state.activeWatch.url')==chosen
    assert 'autoplay=1' in page.locator('#watchSlot iframe').get_attribute('src')
    assert page.evaluate('watchPlayer.player.isMuted()') is False
    ok('hover/arrows stay silent; Enter explicitly starts unmuted video')
    fid=page.locator('#watchSlot iframe').get_attribute('id')
    for rating in ['like','meh','dislike']:
     page.locator(f'[data-watch-rating="{rating}"]').click();expect(page.locator(f'[data-watch-rating="{rating}"]')).to_have_attribute('aria-pressed','true')
     assert page.evaluate('watchPlayer.playing') and page.locator('#watchSlot iframe').get_attribute('id')==fid
    page.locator('[data-watch-rating="dislike"]').click();page.locator('#watchSeenBtn').click();expect(page.locator('#watchSeenBtn')).to_have_attribute('aria-pressed','true')
    page.locator('#watchSeenBtn').click();page.locator('#watchSaveBtn').click();expect(page.locator('#watchSaveBtn')).to_have_attribute('aria-pressed','true')
    ok('all playback feedback including seen/unseen/save keeps the same running player')
    page.evaluate('watchPlayer.player.pos=831');page.wait_for_timeout(1100)
    # Right edge works straight from the full player, without opening any OS window.
    page.mouse.move(1439,450);page.wait_for_timeout(400)
    assert page.evaluate('floatWatch.mode')=='docked'
    expect(page.locator('#watchDialog')).to_have_class(re.compile('expanded'))
    assert page.locator('#watchSlot iframe').get_attribute('id')==fid and page.evaluate('watchPlayer.playing')
    assert len(ctx.pages)==1 and page.locator('#watchSlot iframe').evaluate('(e)=>e.ownerDocument===document')
    page.screenshot(path=str(OUT/'lecteur-lateral.png'))
    page.mouse.move(60,180);page.wait_for_timeout(800)
    assert not page.locator('#watchDialog').evaluate('(e)=>e.classList.contains("expanded")')
    page.mouse.move(1439,450);page.wait_for_timeout(400)
    assert page.locator('#watchSlot iframe').get_attribute('id')==fid
    page.locator('[data-watch-rating="meh"]').focus();page.keyboard.press('Tab');page.mouse.move(60,180);page.wait_for_timeout(650)
    expect(page.locator('#watchDialog')).to_have_class(re.compile('expanded'))
    page.locator('#expandWatch').click();assert page.locator('#watchSlot iframe').get_attribute('id')==fid
    ok('right-edge reveal/collapse and keyboard retention use the SAME iframe/origin, no native window')
    page.locator('#watchPauseBtn').focus();page.keyboard.press('f');page.wait_for_function('document.fullscreenElement?.id==="watchRoom"')
    expect(page.locator('#watchSeenBtn')).to_be_visible();page.keyboard.press('f');page.wait_for_function('!document.fullscreenElement')
    page.locator('#closeWatch').click();page.wait_for_timeout(400)
    assert page.locator('iframe').count()==0
    assert api('/api/playback/recent')['items'][0]['progress']['position_seconds']>=831
    ok('app fullscreen retains feedback; closing preserves a true playback checkpoint')
    previous=page.evaluate('state.items.map(x=>x.url)');selected=page.evaluate('current().url');page.evaluate('saveRoomState(true)');page.wait_for_timeout(500)
    assert page.evaluate('localStorage.getItem("cv6_room_state")')
    saved=page.evaluate('window.testStorage');page.close();page=load_app(saved);expect(page.locator('#intentDialog')).to_be_visible();page.locator('#intentSkip').click()
    assert page.locator('iframe').count()==0 and page.evaluate('current().url')==selected
    assert page.evaluate('state.items.map(x=>x.url)')==previous
    page.locator('#resumeList .resume-open').first.click();ready(page)
    assert page.evaluate('watchPlayer.player.pos')>=831
    page.locator('#closeWatch').click();page.wait_for_timeout(400)
    ok('fixture storage restore across page recreation restores proposals silently; one-click resume restores checkpoint')
    target=page.evaluate('current().url');page.locator('#seenBtn').click();page.wait_for_function('(u)=>current()?.url!==u',arg=target)
    assert any(x['url']==target and x['seen'] for x in api('/api/history')['items'])
    ok('dashboard Already seen removes the suggestion and records honest history')
    page.locator('#intentionBtn').click();page.locator('#intentQuery').fill('Une aventure originale')
    page.locator('#intentCategories [data-value="science"]').click();page.locator('#intentCategories [data-value="gaming"]').click()
    page.locator('#intentMoods [data-value="learn"]').click();page.locator('#intentMoods [data-value="relax"]').click()
    page.locator('#intentSubmit').click();expect(page.locator('#intentDialog')).not_to_be_visible()
    page.wait_for_function('state.search?.id');rid=page.evaluate('state.search.id')
    plan=api('/api/discovery/status/'+rid)
    assert set(plan['intent']['categories'])=={'science','gaming'} and plan['total']<=6
    assert plan['queries'][0]['query']=='Une aventure originale'
    assert all('Une aventure originale' in q['query'] for q in plan['queries'])
    assert page.locator('iframe').count()==0
    page.locator('#discoveryDetails').click() if page.locator('#discoveryDetails').count() else page.locator('#activity summary').click()
    expect(page.locator('#discoveryQueries')).to_be_visible()
    ok('multi-category/mood/free text prepares bounded real queue with visible literal queries; no playback')
    # Simulate extension batches, not YouTube account/content. All API/database paths are real.
    def drain(start):
     emitted=[]
     for round in range(20):
      job=api('/api/jobs/next?client_version=0.8.0')['job']
      if not job:break
      if job['kind']!='youtube_search':
       api('/api/jobs/fail',{'job_id':job['id'],'error':'No metadata fixture required in this test'});continue
      items=[]
      for i in range(6):
       n=start+round*10+i;item=vid(n);item['title']=('Jeu vidéo speedrun aventure' if i%2 else 'Documentaire science aventure')+' '+str(n);items.append(item)
      emitted.extend(x['url'] for x in items)
      api('/api/jobs/search-result',{'job_id':job['id'],'request_id':job['payload']['request_id'],'items':items})
     return emitted
    emitted=drain(200)
    page.wait_for_function('!state.search&&state.items.length>0',timeout=15000)
    assert set(page.evaluate('state.items.map(x=>x.url)'))<=set(emitted)
    assert len(set(page.evaluate('state.items.map(x=>x.channel)')))==len(page.evaluate('state.items'))
    page.screenshot(path=str(OUT/'recherche-terminee.png'),full_page=True)
    ok('live progress consumes queued result batches; new selection scoped to this search, one per chain')
    known=set(page.evaluate('state.items.map(x=>x.url)'))
    page.locator('#moreIdeasBtn').click();page.wait_for_timeout(500)
    assert not known&set(page.evaluate('state.items.map(x=>x.url)'))
    for _ in range(20):
     old=page.evaluate('state.items.map(x=>x.url)')
     page.locator('#moreIdeasBtn').click();page.wait_for_timeout(250)
     if page.locator('#shuffleEmpty').is_visible():
      assert old==page.evaluate('state.items.map(x=>x.url)');break
    else:raise AssertionError('Reserve not exhausted')
    assert api('/api/jobs/next?client_version=0.8.0')['job'] is None
    ok('shuffle discovers another reserve page, then truthfully signals exhaustion without fake rotation/job')
    page.locator('#resetExploration').click();page.wait_for_timeout(350)
    page.locator('#watchBtn').click();ready(page);watchurl=page.evaluate('state.activeWatch.url');fid=page.locator('#watchSlot iframe').get_attribute('id')
    page.locator('#dockBtn').click();page.mouse.move(10,150);page.wait_for_timeout(500)
    page.locator('#relaunchIntent').click();page.wait_for_function('state.search?.id');drain(500)
    page.wait_for_function('!state.search&&!!state.pendingDiscovery',timeout=15000)
    assert page.evaluate('state.activeWatch.url')==watchurl and page.locator('#watchSlot iframe').get_attribute('id')==fid
    page.locator('#applyDiscoveryBtn').click();page.wait_for_timeout(350)
    assert page.evaluate('state.activeWatch.url')==watchurl and page.locator('#watchSlot iframe').get_attribute('id')==fid
    page.locator('#edgeTab').click();page.locator('#closeWatch').click()
    ok('relaunch during playback leaves current player intact; new selection applied only on explicit action')
    # Finished work from an alarm/extension is offered without replacing the room.
    prior=page.evaluate('state.items.map(x=>x.url)')
    api('/api/discovery/request',{'query':'science aventure','persist_intent':False});drain(700)
    page.evaluate('discoverySyncAt=0; checkAvailableDiscoveries()')
    expect(page.locator('#applyDiscoveryBtn')).to_be_visible()
    assert page.evaluate('state.items.map(x=>x.url)')==prior and page.locator('iframe').count()==0
    page.locator('#intentionBtn').click();page.locator('#intentSkip').click();page.wait_for_timeout(150)
    assert page.evaluate('state.items.map(x=>x.url)')==prior
    page.locator('#applyDiscoveryBtn').click();page.wait_for_timeout(500)
    assert page.evaluate('state.items.map(x=>x.url)')!=prior
    ok('background/alarm results reappear as an explicit new-selection action, not an invisible old-scoped reserve')
    page.locator('#intentionBtn').click();page.locator('#intentQuery').fill('')
    # Reset choices using the chips (no private state mutation).
    for b in page.locator('#intentCategories [aria-pressed="true"]').all():b.click()
    page.locator('#intentCategories [data-value="science"]').click();page.locator('#intentSubmit').click()
    page.wait_for_function('state.search?.id');partial_rid=page.evaluate('state.search.id')
    job=api('/api/jobs/next?client_version=0.8.0')['job'];one=vid(800);one['title']='Documentaire science aventure 800'
    api('/api/jobs/search-result',{'job_id':job['id'],'items':[one]})
    page.locator('#cancelSearch').click();page.wait_for_function('!state.search && state.items.some(x=>x.url.endsWith("v8ui0000800"))')
    assert api('/api/discovery/status/'+partial_rid)['finished']
    ok('Stop cancels pending jobs and directly offers the useful partial results already collected')
    # Escape input, explicit skip, mobile and larger text UI.
    page.locator('#intentionBtn').click();page.locator('#intentQuery').fill('<script>alert(1)</script>');page.keyboard.press('Escape')
    assert not page.locator('#intentDialog').is_visible()
    for width,height in [(1440,900),(1024,768),(768,900),(390,844)]:
     page.set_viewport_size({'width':width,'height':height});page.wait_for_timeout(150)
     assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),f'overflow {width}'
     for b in ['#loveBtn','#mehBtn','#dislikeBtn','#seenBtn','#saveBtn']:
      expect(page.locator(b)).to_be_visible()
      box=page.locator(b).bounding_box();assert box['width']>=40 and box['height']>=40,box
     page.locator('#intentionBtn').click();page.screenshot(path=str(OUT/f'entree-{width}.png'))
     assert page.locator('#intentDialog').evaluate('(d)=>d.scrollWidth<=d.clientWidth+1')
     page.locator('#intentSkip').click()
     page.locator('#watchBtn').click();ready(page)
     box=page.locator('#watchSlot').bounding_box();assert box['width']>=200 and box['height']>=200,(width,box)
     for b in ['#watchSeenBtn','[data-watch-rating="like"]','[data-watch-rating="meh"]','[data-watch-rating="dislike"]']:
      box=page.locator(b).bounding_box();assert box['x']>=0 and box['x']+box['width']<=width+1 and box['y']+box['height']<=height+1,(width,box)
     if width==390:page.screenshot(path=str(OUT/'lecture-mobile.png'))
     page.locator('#closeWatch').click()
    page.screenshot(path=str(OUT/'salle-mobile.png'),full_page=True)
    ok('four viewport sizes: visible readable feedback, accessible composer, no overflow; >=200px main embed')
    page.set_viewport_size({'width':1440,'height':1000});page.mouse.move(20,20);page.locator('body').click(position={'x':10,'y':10});page.wait_for_timeout(4000);page.screenshot(path=str(OUT/'salle.png'),full_page=True)
    assert not errors,errors;ok('no uncaught JavaScript errors in DOM fixture journeys')
    report={'passed':len(checks),'checks':checks,'limits':'Real DOM/CSS and FastAPI/SQLite. Chromium navigation is blocked by the managed test environment: pages loaded in an about:blank fixture with simulated Storage and API bridge. YouTube SDK/stream/thumbnails/extension batches mocked. Not tested: real YouTube account, HTTP-origin playback, Chrome extension in production, native Mac PWA installation.'}
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
    page.evaluate('for(let i=1;i<5000;i++){clearInterval(i);clearTimeout(i)}');page.wait_for_timeout(350);ctx.close();browser.close();browser=None
  finally:
   if browser:
    try:browser.close()
    except Exception:pass
   server.terminate()
   try:server.wait(timeout=5)
   except subprocess.TimeoutExpired:server.kill()
   log.close()
if __name__=='__main__':main()
