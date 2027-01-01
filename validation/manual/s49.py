"""T16f Two people on one sheet: each sees the other's saves within seconds (SAMPLE stack)."""
import time
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
b=s.go('two_b',V); b.on('pageerror',lambda x:errs.append('B '+str(x)[:200])); b.wait_for_timeout(1500)
def on(pg,*pts): pg.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); pg.wait_for_timeout(120)
def until(f,t=12):
    a=time.time()
    while time.time()-a<t:
        if f(): return round(time.time()-a,1)
        p.wait_for_timeout(100)
    return None
def count(pg,name,*pts):
    pg.evaluate("document.querySelector('[data-tool=Count]').click()"); pg.select_option('#package',index=1); pg.fill('#description',name); on(pg,*pts); pg.evaluate("document.getElementById('finish').click()"); pg.wait_for_timeout(1500); return re.search(r'Saved (\S+?):',pg.inner_text('#message'))[1]
note=lambda pg:pg.inner_text('#live-note') if pg.is_visible('#live-note') else ''
# A is in the middle of drawing when B saves
p.click('[data-tool=Area]'); C((200,200),(300,200),(300,260)); before=p.locator('#overlay *').count(); n=lines(); tell=msg()
I=count(b,'SAMPLE from B',(700,600),(720,600)); t=until(lambda:p.locator(f'#line-rows tr[data-item="{I}"]').count()==1); check('B\'s line appears on A\'s sheet by itself',t is not None and t<8,f'{t} s')
check('A is told who and what',I in note(p) and 'Two B' in note(p),note(p)); s.shot(p,'t16f_note',['#live-note'])
check('A\'s own drawing and message are left alone',msg()==tell and p.evaluate("document.querySelector('[data-tool=Area]').getAttribute('aria-pressed')")=='true',msg())
C((200,260)); p.select_option('#package',index=1); p.fill('#description','SAMPLE from A'); p.click('#finish'); p.wait_for_timeout(1200); J=re.search(r'Saved (\S+?):',msg()); check('A can finish and save it',J,msg()); J=J[1]
t=until(lambda:b.locator(f'#line-rows tr[data-item="{J}"]').count()==1); check('and B sees A\'s line',t is not None,f'{t} s'); p.wait_for_timeout(5000); check('no line is listed twice, and A is not told of A\'s own',p.locator(f'#line-rows tr[data-item="{J}"]').count()==1 and J not in note(p))
bt=p.locator(f'#line-rows tr[data-item="{I}"] .highlight'); bt.evaluate("n=>n.click()"); p.wait_for_timeout(700); check('the new row\'s buttons work',bt.get_attribute('aria-pressed')=='true')
# both measure the same line again
p.locator(f'#line-rows tr[data-item="{I}"] .redo').evaluate("n=>n.click()"); p.wait_for_timeout(800)
b.locator(f'#line-rows tr[data-item="{I}"] .redo').evaluate("n=>n.click()"); b.wait_for_timeout(800); on(b,(760,600)); b.evaluate("document.getElementById('finish').click()"); b.wait_for_timeout(1500)
t=until(lambda:'already replaced' in note(p)); check('A is warned that B already replaced the line A is measuring again',t is not None,note(p))
n0=int(q(f"select count(*) from takeoff_measurement where sheet_id={sid}")); C((780,600)); p.click('#finish'); p.wait_for_timeout(1000); check('and saving it is refused, so nothing is counted twice',msg().startswith('Not saved') and int(q(f"select count(*) from takeoff_measurement where sheet_id={sid}"))==n0,msg())
p.click('#clear'); check('Clear drops it, so A can go on',note(p)=='' and p.evaluate("document.getElementById('live-note').hidden")); b.wait_for_load_state('networkidle')
b.evaluate("document.querySelector('[data-tool=Cloud]').click()"); on(b,(500,500),(560,540)); t=until(lambda:'cloud' in note(p)); check('a markup arrives too',t is not None,note(p))
# requests: none while out of sight; small when nothing is new
seen=[]; p.on('response',lambda r:seen.append((r.url,r.status)) if '/live/' in r.url else None); p.wait_for_timeout(9000); check('about one small question every 4 seconds',2<=len(seen)<=3,len(seen))
size=p.evaluate("async()=>{const c=JSON.parse(document.getElementById('viewer-config').textContent);const r=await(await fetch(c.live_url)).json();const t=performance.now();const x=await(await fetch(c.live_url+'?version='+r.version)).text();return [x.length,Math.round(performance.now()-t)]}"); check('which is tiny when nothing is new',size[0]<60,f'{size[0]} characters, {size[1]} ms')
p.evaluate("Object.defineProperty(document,'hidden',{get:()=>window.away,configurable:true});window.away=true"); p.wait_for_timeout(4500); seen.clear(); p.wait_for_timeout(6000); k=len(seen); p.evaluate("window.away=false;document.dispatchEvent(new Event('visibilitychange'))"); p.wait_for_timeout(700); check('no questions while the page is out of sight; one at once when it is back',k==0 and len(seen)==1,(k,len(seen)))
# assigning
a=s.go('two_a',U+'takeoff/register/'); a.click('#assign summary'); a.select_option('#assign select',label='SAMPLE Two B'); a.check(f'#assign input[value="{sid}"]'); s.shot(a,'t16f_assign',['#assign select','#assign button'],'#assign'); a.click('#assign button'); a.wait_for_load_state('networkidle'); check('a sheet is assigned','1 sheet(s) assigned to SAMPLE Two B' in a.inner_text('#note'),a.inner_text('#note'))
x=s.go('two_b',U+'takeoff/'); check('B sees it as yours',x.locator('#measure li:has(strong:text("yours"))').count()>=1)
b=s.go('two_b',V); b.wait_for_timeout(1000); b.context.clear_cookies(); t=until(lambda:'signed out' in note(b)); check('a signed-out person is told before they save',t is not None,note(b))
q(f"update takeoff_sheet set assigned_to_id=null where id={sid} returning 1")
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
