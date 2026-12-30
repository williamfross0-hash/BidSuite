"""T8 Copy as, Change to and Offset, in a real browser at exactly 100 % (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import re
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and label like '%M-102%' order by id desc limit 1"); V=U+f'takeoff/sheets/{sid}/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
q("delete from takeoff_viewer_choice returning 1")
s=S(1700,960); p=s.go('two_a',V); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.wait_for_timeout(1000); w=1700
for _ in range(14):
    z=float(p.get_attribute('#overlay','data-zoom'))
    if abs(z-1)<1e-6: break
    w+=round((1-z)*1224); p.set_viewport_size({'width':w,'height':960}); p.wait_for_timeout(150); p.click('#zoom-fit'); p.wait_for_timeout(700)
def C(*pts):
    p.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); p.wait_for_timeout(120)
msg=lambda:p.inner_text('#message'); num=lambda t:float(re.search(r': ([\d.]+) ',t)[1]); lines=lambda:int(p.inner_text('#line-count'))
p.select_option('#package',index=1); p.click('[data-tool="Area"]'); p.fill('#description','SAMPLE T8 room')
if p.is_checked('#rect'): p.uncheck('#rect')
C((120,220),(480,220),(480,436),(120,436)); p.click('#finish'); p.wait_for_timeout(1300); a=re.search(r'Saved (\S+):',msg())[1]; check('a 40 x 24 ft room is 960 SF',num(msg())==960,msg())
n=lines(); p.click('#lists-link'); p.wait_for_timeout(700)
def opn(it): p.click(f'.reuse[data-item="{it}"]'); p.wait_for_timeout(300)
opn(a); check('the box opens for the line',p.locator('#reuse').is_visible() and p.inner_text('#reuse-item')==a)
check('an area offers its four kinds',sorted(p.locator('#reuse-kind option').all_text_contents())==['Perimeter length','The same kind','Volume','Wall area'])
p.select_option('#reuse-kind','wall'); check('a wall area asks for a height only',p.locator('#reuse-height').is_visible() and not p.locator('#reuse-depth').is_visible() and not p.locator('#reuse-distance').is_visible())
p.select_option('#reuse-kind','perimeter'); s.shot(p,'t8a',['#reuse-kind','#reuse-package','#reuse-description','#reuse-save'])
p.click('#reuse-save'); p.wait_for_timeout(1300); check('Copy as perimeter saves 128 LF and keeps the source',num(msg().split('from')[1])==128 and lines()==n+1 and p.locator(f'#line-rows tr[data-item="{a}"]').count()==1,msg())
opn(a); p.check('[name="reuse-action"][value="offset"]'); check('offset asks for a distance and a side',p.locator('#reuse-distance').is_visible() and p.locator('#reuse-side').is_visible() and not p.locator('#reuse-kind').is_visible())
p.fill('#reuse-distance','13'); p.select_option('#reuse-side','inward'); p.click('#reuse-save'); p.wait_for_timeout(900)
check('an offset that collapses is refused in the box','would disappear' in p.inner_text('#reuse-error') and p.locator('#reuse').is_visible(),p.inner_text('#reuse-error'))
p.fill('#reuse-distance','1'); p.select_option('#reuse-side','outward'); s.shot(p,'t8b',['#reuse-distance','#reuse-side']); p.focus('#reuse-save'); p.keyboard.press('Enter'); p.wait_for_timeout(1300)
m=msg(); b=re.search(r'Saved (\S+) from',m)[1]; check('offset 1 ft outward saves 1,092 SF, by the Enter key',num(m.split('from')[1])==1092 and lines()==n+2,m)
check('the new shape is drawn',p.locator(f'#overlay g[data-item="{b}"]').count()==1)
opn(b); p.check('[name="reuse-action"][value="change_to"]'); p.select_option('#reuse-kind','volume'); p.fill('#reuse-depth','0.5'); p.click('#reuse-save'); p.wait_for_timeout(3000); p.wait_for_load_state('networkidle'); p.wait_for_timeout(600)
row=q(f"select l.item_id||' '||l.raw_quantity||' '||l.unit from takeoff_detail_line l where l.bid_id='{B}' and l.item_id<>'{b}' order by l.id desc limit 1"); check('Change to a volume: 1,092 x 0.5 / 27 = 20.2222 CY','20.2222 CY' in row,row)
check('the changed line left the page and is kept as superseded',p.locator(f'#line-rows tr[data-item="{b}"]').count()==0 and q(f"select reason from takeoff_superseded_line s join takeoff_detail_line l on l.id=s.line_id where l.bid_id='{B}' and l.item_id='{b}'").startswith('Changed to'))
if p.get_attribute('#overlay','data-full')=='on': p.click('#lists-link'); p.wait_for_timeout(500)
opn(a); p.click('#reuse-cancel'); check('Cancel closes it',not p.locator('#reuse').is_visible())
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
