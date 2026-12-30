"""T12 Quantity table, in a real browser at exactly 100 % (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import re
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and label like '%M-102%' order by id desc limit 1"); V=U+f'takeoff/sheets/{sid}/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
q("delete from takeoff_viewer_choice returning 1"); q(f"delete from takeoff_quantity_table where bid_id='{B}'")
s=S(1700,960); p=s.go('two_a',V); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.wait_for_timeout(1000); w=1700
for _ in range(14):
    z=float(p.get_attribute('#overlay','data-zoom'))
    if abs(z-1)<1e-6: break
    w+=round((1-z)*1224); p.set_viewport_size({'width':w,'height':960}); p.wait_for_timeout(150); p.click('#zoom-fit'); p.wait_for_timeout(700)
def C(*pts):
    p.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); p.wait_for_timeout(120)
msg=lambda:p.inner_text('#message')
def panel():
    if p.locator('#tables').get_attribute('open') is None: p.click('#tables > summary')
T=lambda:p.locator('#overlay [data-table]')
panel(); check('no table at first',T().count()==0); check('sheets are asked only when chosen',not p.locator('#table-sheets-box').is_visible())
s.shot(p,'t12a',[])
p.click('#table-pick'); check('it says what to do','top left corner' in msg(),msg())
C((90,430)); p.wait_for_timeout(900); check('a click places it',T().count()==1 and 'placed' in msg(),msg())
txt=T().first.inner_text() if False else ' '.join(T().first.locator('text').all_text_contents()); check('headings',all(h in txt for h in ('Description','Quantity','Unit','this sheet')),txt)
p.wait_for_timeout(300); s.shot(p,'t12b',[])
old=txt
p.click('[data-tool="Count"]'); p.select_option('#package',index=1); p.fill('#description','SAMPLE T12 grille with a long description that has to wrap onto a second line'); p.select_option('#mark-shape','star'); C((198,228),(432,228),(612,228)); p.click('#finish'); p.wait_for_timeout(1500)
new=' '.join(T().first.locator('text').all_text_contents()); check('a saved line is in the table at once','SAMPLE T12 grille' in new and new!=old,new)
check('its mark is shown',T().first.locator('[data-table] polygon, polygon').count()>=1)
panel(); [p.check(f'#table-columns input[value="{c}"]') for c in ('Package','Location','Tag')]; p.select_option('#table-scope','Whole bid'); p.click('#table-pick'); C((90,120)); p.wait_for_timeout(1000); check('a second one, whole bid, with extra columns',T().count()==2 and 'Location' in ' '.join(T().nth(1).locator('text').all_text_contents()),msg())
s.shot(p,'t12c',[]); 
over=p.evaluate("""()=>[...document.querySelectorAll('#overlay [data-table]')].map(g=>{const r=g.querySelector('rect').getBoundingClientRect();return [...g.querySelectorAll('text')].filter(t=>{const b=t.getBoundingClientRect();return b.right>r.right+1||b.left<r.left-1||b.bottom>r.bottom+2}).length})"""); check('no text runs outside the box',sum(over)==0,over)
clash=p.evaluate("""()=>[...document.querySelectorAll('#overlay [data-table]')].map(g=>{const t=[...g.querySelectorAll('text')].slice(1).map(e=>e.getBoundingClientRect());let n=0;t.forEach((a,i)=>t.slice(i+1).forEach(b=>{if(a.left<b.right-1&&b.left<a.right-1&&a.top<b.bottom-4&&b.top<a.bottom-4)n++}));return n})"""); check('no text lies on other text',sum(clash)==0,clash)
panel(); p.select_option('#table-scope','Chosen sheets'); check('chosen sheets shows the list',p.locator('#table-sheets-box').is_visible() and p.locator('#table-sheets option').count()>=1); p.click('#table-pick'); C((400,400)); p.wait_for_timeout(700); check('none chosen is refused in words','at least one sheet' in msg(),msg())
p.select_option('#table-scope','This sheet'); p.click('[data-tool="Move"]')
p.click('.freeze-table >> nth=0'); p.wait_for_timeout(900); check('Freeze a copy keeps a dated markup','dated copy' in msg() and p.locator('#overlay [data-markup] text',has_text='frozen 20').count()>=1,msg())
fr=q("select geometry::text from takeoff_sheet_markup where kind='Table' order by id desc limit 1")
p.click('.remove-table >> nth=0'); p.wait_for_timeout(900); check('Remove takes the live one off',T().count()==1 and 'No takeoff line changed' in msg(),msg())
p.reload(); p.wait_for_timeout(2500); check('kept after a reload',T().count()==1 and p.locator('#overlay text',has_text='frozen 20').count()>=1)
check('the copy did not change',fr==q("select geometry::text from takeoff_sheet_markup where kind='Table' order by id desc limit 1"))
p.emulate_media(media='print'); p.wait_for_timeout(500); check('it prints with the sheet',T().first.is_visible()); s.shot(p,'t12d',[]); p.emulate_media(media='screen')
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
