"""T11 layers, hatch, captions and choices kept per person, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import re
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and label like '%M-102%' order by id desc limit 1"); V=U+f'takeoff/sheets/{sid}/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:180])
def openv(s):
    p=s.go('two_a',V); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.wait_for_timeout(1000)
    if not p.locator('#package').is_visible(): p.click('#details-toggle'); p.wait_for_timeout(500)
    return p
q("delete from takeoff_viewer_choice returning 1")  # a person with no choices yet (T11 keeps them)
s=S(1700,960); p=openv(s)
if p.locator('#layers-hidden').is_visible(): p.click('#layers-hidden'); p.wait_for_timeout(500)
def C(*pts):
    p.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); p.wait_for_timeout(120)
def save(d):
    p.fill('#description',d); p.click('#finish'); p.wait_for_timeout(1300); m=p.inner_text('#message'); return re.search(r'Saved (\S+):',m)[1],m
shape=lambda it:p.locator(f'#overlay g[data-item="{it}"]').count()
p.select_option('#package',index=1); pk=p.input_value('#package'); LAYER='SAMPLE Level 2'
p.click('[data-tool="Area"]'); check('hatch shows for an area',p.locator('#hatch').is_visible())
if p.is_checked('#rect'): p.uncheck('#rect')
p.fill('#layer',LAYER); p.select_option('#hatch','diagonal'); C((120,480),(300,480),(300,570),(120,570)); a,_=save('SAMPLE T11 hatched')
check('the area is hatched',p.get_attribute(f'#overlay g[data-item="{a}"] polygon, #overlay g[data-item="{a}"] polyline','fill')=='url(#hatch-diagonal)')
p.fill('#layer',''); p.select_option('#hatch',''); p.click('[data-tool="Length"]'); C((120,600),(300,600)); b,_=save('SAMPLE T11 plain')
check('stored layers',q(f"select string_agg(layer,'|' order by item_id) from takeoff_measurement where bid_id='{B}' and item_id in ('{a}','{b}')")==LAYER+'|')
if p.is_checked('#show-captions'): p.uncheck('#show-captions')
p.check('#show-captions'); p.wait_for_timeout(500); cap=lambda it:p.locator(f'#overlay g[data-item="{it}"] g.caption').all_text_contents()
check('captions give each quantity',re.match(r'\d+\.\d\d SF',(cap(a) or [''])[0]) and re.match(r'\d+\.\d\d LF',(cap(b) or [''])[0]),(cap(a),cap(b)))
p.evaluate("document.getElementById('layers').open=true"); names=p.locator('#layer-rows label').all_text_contents(); check('both layers are listed',any(LAYER in n for n in names) and any(pk in n for n in names),names)
s.shot(p,'t11a',['#show-captions','#layer','#hatch','#layers summary'],scroll='#layers')
n=p.inner_text('#line-count'); p.click(f'.only-layer[data-layer="{LAYER}"]'); p.wait_for_timeout(700)
check('Only this one leaves its shapes alone',shape(a)==1 and shape(b)==0); check('the lines are still listed',p.inner_text('#line-count')==n and p.locator(f'#line-rows tr[data-item="{b}"]').count()==1)
check('it says layers are hidden','hidden: show all' in p.inner_text('#layers-hidden'),p.inner_text('#layers-hidden')); s.shot(p,'t11b',['#layers-hidden','.only-layer'],scroll='#layers')
p.evaluate(f"""document.querySelector('.highlight[data-item="{b}"]').click()"""); p.wait_for_timeout(700); check('a highlighted line shows even when its layer is hidden',shape(b)==1)
p.evaluate(f"""document.querySelector('.highlight[data-item="{b}"]').click()"""); p.wait_for_timeout(400)
s.close(); s2=S(1500,900); p=openv(s2)  # the same person in another browser
check('another browser: captions and hidden layers come back',p.is_checked('#show-captions') and shape(b)==0 and shape(a)==1)
p.select_option('#package',index=1); p.click('[data-tool="Length"]'); C((120,620),(300,620)); c,_=save('SAMPLE T11 onto a hidden layer'); check('saving onto a hidden layer shows it again',shape(c)==1)
if p.locator('#layers-hidden').is_visible(): p.click('#layers-hidden'); p.wait_for_timeout(500)
check('Show all brings everything back',shape(a)==1 and shape(b)==1 and not p.locator('#layers-hidden').is_visible())
p.uncheck('#show-captions'); p.wait_for_timeout(600); check('no script errors',not errs,errs); s2.close(); print(sum(ok),'of',len(ok),'passed')
