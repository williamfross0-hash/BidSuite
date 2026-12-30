"""T2 scale regions in a real browser on the SAMPLE stack: draw a detail's rectangle, check its
scale, and measure inside, outside and across it (AT-T31)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import re
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and label like '%M-102%' order by id desc limit 1"); V=U+f'takeoff/sheets/{sid}/'; NAME='SAMPLE Detail 3'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:190])
q("delete from takeoff_viewer_choice returning 1")  # a person with no choices yet (T11 keeps them)
s=S(1700,960); p=s.go('two_a',V); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.wait_for_timeout(900)
def whole():  # exactly 100 %, so a click lands on a whole PDF point
    w=p.viewport_size['width']
    for _ in range(14):
        z=float(p.get_attribute('#overlay','data-zoom'))
        if abs(z-1)<1e-6: return
        w+=round((1-z)*1224); p.set_viewport_size({'width':w,'height':960}); p.wait_for_timeout(150); p.click('#zoom-fit'); p.wait_for_timeout(700)
    print('zoom is',z)
whole()
def C(*pts):
    p.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); p.wait_for_timeout(150)
tool=lambda t:p.click(f'[data-tool="{t}"]'); msg=lambda:p.inner_text('#message'); ro=lambda:p.inner_text('#readout')
def save(d):
    p.fill('#description',d); p.click('#finish'); p.wait_for_timeout(1300); return msg()
fresh=q(f"select count(*) from takeoff_scale_check where sheet_id={sid} and region_x0 is not null")=='0'
if fresh:
    p.evaluate("document.getElementById('scale-check').open=true"); p.click('#region-pick'); check('it asks for two corners','two opposite corners' in msg(),msg())
    C((955,200),(1185,345)); check('the rectangle is drawn and the next step is said','Rectangle drawn' in msg() and p.locator('#overlay g.region rect').count()==1,msg())
    C((975,317),(1155,317)); p.fill('#stated-scale','1/4" = 1\'-0"'); p.fill('#written-value',"10'-0\""); p.fill('#scale-view','')
    p.click('#scale-save'); p.wait_for_timeout(500); check('without a name it asks for one',"detail's name" in msg(),msg())
    p.fill('#scale-view',NAME); s.shot(p,'t2a',['#region-pick','#stated-scale','#written-value','#scale-view','#scale-save'],scroll='#scale-check')
    p.click('#scale-save'); p.wait_for_timeout(2500); p.wait_for_load_state('networkidle')
p.wait_for_timeout(600); whole()
check('the region is outlined with its scale',NAME in p.evaluate("[...document.querySelectorAll('#overlay g.region')].map(g=>g.textContent).join()"))
p.uncheck('#show-regions'); check('the choice hides the outline',p.locator('#overlay g.region').count()==0); p.check('#show-regions')
tool('Length'); p.select_option('#package',index=1); C((975,292),(1155,292)); check('inside: the readout uses the detail by itself','10.00 LF' in ro() and NAME in ro(),ro())
s.shot(p,'t2b',['#show-regions','#readout']); m=save('SAMPLE T2 inside'); check('inside saves 10 LF','10.0000 LF' in m,m); it=re.search(r'Saved (\S+):',m)[1]
check('the line keeps the detail it was read at',q(f"select geometry->>'scale_view' from takeoff_measurement where bid_id='{B}' and item_id='{it}'")==NAME)
p.check('#show-segments'); p.evaluate(f"""document.querySelector('.highlight[data-item="{it}"]').click()"""); p.wait_for_timeout(900)
lit=p.evaluate("[...document.querySelectorAll('#overlay g.lit text')].map(t=>t.textContent).join()"); check('BS-109: a highlighted detail line is labelled at its own scale','10.00' in lit and '20.00' not in lit,lit)
p.evaluate(f"""document.querySelector('.highlight[data-item="{it}"]').click()"""); p.uncheck('#show-segments'); p.wait_for_timeout(500)
whole(); tool('Length'); C((500,650),(680,650)); check('outside: the sheet scale','20.00 LF' in ro() and NAME not in ro(),ro()); m=save('SAMPLE T2 outside'); check('outside saves 20 LF','20.0000 LF' in m,m)
n=p.inner_text('#line-count'); C((900,292),(1155,292)); check('crossing: the readout says so','crosses two scales' in ro(),ro()); m=save('SAMPLE T2 crossing'); check('crossing is refused','Measure each part on its own' in m and p.inner_text('#line-count')==n,m); p.click('#clear')
tool('Radius'); C((1000,300),(1036,300)); check('a look-only check uses it too','Radius 2.00 LF' in ro(),ro()); p.click('#clear')
tool('Dimension'); k=p.inner_text('#markup-count'); C((900,300),(1100,300)); p.wait_for_timeout(500); check('a crossing Dimension is not kept',p.inner_text('#markup-count')==k,msg())
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
