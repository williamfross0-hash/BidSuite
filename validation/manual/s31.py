"""T10 Spaces, in a real browser at exactly 100 % (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import re
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and label like '%M-102%' order by id desc limit 1"); V=U+f'takeoff/sheets/{sid}/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
q("delete from takeoff_viewer_choice returning 1"); q(f"update takeoff_space set retired_at=now(),retired_by_id=created_by_id where bid_id='{B}' and retired_at is null"); q(f"delete from takeoff_bid_tool_set where bid_id='{B}'")
s=S(1700,960); p=s.go('two_a',V); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.wait_for_timeout(1000); w=1700
for _ in range(14):
    z=float(p.get_attribute('#overlay','data-zoom'))
    if abs(z-1)<1e-6: break
    w+=round((1-z)*1224); p.set_viewport_size({'width':w,'height':960}); p.wait_for_timeout(150); p.click('#zoom-fit'); p.wait_for_timeout(700)
def C(*pts):
    p.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); p.wait_for_timeout(120)
msg=lambda:p.inner_text('#message'); num=lambda t:float(re.search(r': ([\d.]+) ',t)[1]); lines=lambda:int(p.inner_text('#line-count'))
def panel():
    if p.locator('#spaces').get_attribute('open') is None: p.click('#spaces summary')
rows=lambda:p.locator('#space-rows li').count()
panel(); check('no spaces at first, and nothing to split or fill',p.locator('#no-spaces').is_visible() and not p.locator('#fill-locations').is_visible())
p.click('#space-pick'); check('it says what to do','two opposite corners' in msg(),msg())
C((90,100),(900,640)); p.click('#finish'); p.wait_for_timeout(300); check('a name is asked for','name' in msg() and p.evaluate('document.activeElement.id')=='space-name',msg())
p.fill('#space-name','SAMPLE Level 1'); s.shot(p,'t10a',['#space-name','#space-parent','#space-save']); p.keyboard.press('Enter'); p.wait_for_timeout(700); check('Enter saves the space',rows()==1 and 'is saved' in msg(),msg())
def room(n,*pts):
    C(*pts); p.fill('#space-name',n); p.select_option('#space-parent',label='SAMPLE Level 1'); p.click('#space-save'); p.wait_for_timeout(700)
room('SAMPLE Office 103',(90,100),(540,340)); room('SAMPLE Storage 104',(540,100),(900,100),(900,340),(540,340))
check('three spaces, parents first',p.locator('#space-rows li').all_inner_texts()[1].startswith('SAMPLE Level 1 > SAMPLE Office 103'),p.inner_text('#space-rows'))
check('they are drawn with their names',p.locator('#overlay .space').count()==3)
p.click('[data-tool="Count"]'); p.select_option('#package',index=1); p.fill('#description','SAMPLE T10 diffuser'); p.locator('[data-field=location]').evaluate("e=>{e.value=''}")
C((198,228),(432,228),(612,228),(702,300)); p.click('#finish'); p.wait_for_timeout(1200); m=msg(); a=re.search(r'Saved (\S+):',m)[1]; check('marks in two rooms: the level they share','Location: SAMPLE Level 1' in m and '>' not in m,m)
s.shot(p,'t10b',[])
C((198,228)); p.click('#finish'); p.wait_for_timeout(1200); check('a mark in one room gets its full name','Location: SAMPLE Level 1 > SAMPLE Office 103' in msg(),msg())
p.uncheck('#show-spaces'); p.wait_for_timeout(500); check('spaces can be hidden',p.locator('#overlay .space').count()==0); p.check('#show-spaces')
p.click('#lists-link'); p.wait_for_timeout(500); p.click(f'.split-spaces[data-item="{a}"]'); p.wait_for_timeout(3000); p.wait_for_load_state('networkidle')
got=q(f"select string_agg(location||'='||trim_scale(raw_quantity),'; ' order by l.id) from (select * from takeoff_detail_line where bid_id='{B}' order by id desc limit 2) l"); check('Split by space makes a line for each room',got=='SAMPLE Level 1 > SAMPLE Office 103=2; SAMPLE Level 1 > SAMPLE Storage 104=2',got)
check('the old line is superseded',q(f"select count(*) from takeoff_superseded_line s join takeoff_detail_line l on l.id=s.line_id where l.item_id='{a}' and l.bid_id='{B}'")=='1')
p.click('#lists-link') if p.locator('#lists-link').is_visible() else None; p.wait_for_timeout(400); check('the list shows the Location','SAMPLE Office 103' in p.locator('#line-rows .where').last.inner_text() or 'SAMPLE Storage 104' in p.locator('#line-rows .where').last.inner_text())
bl=int(q(f"select count(*) from takeoff_detail_line l join takeoff_measurement m on m.id=l.measurement_id where l.bid_id='{B}' and m.sheet_id={sid} and l.location='' and not exists(select 1 from takeoff_superseded_line s where s.line_id=l.id)"))
p.evaluate("document.querySelector('#spaces').open=true"); p.click('#fill-locations'); p.wait_for_timeout(3000); p.wait_for_load_state('networkidle')
af=int(q(f"select count(*) from takeoff_detail_line l join takeoff_measurement m on m.id=l.measurement_id where l.bid_id='{B}' and m.sheet_id={sid} and l.location='' and not exists(select 1 from takeoff_superseded_line s where s.line_id=l.id)")); check('Fill empty locations fills blanks',af<bl,(bl,af))
p.evaluate("document.querySelector('#spaces').open=true"); p.click('.retire-space >> nth=0'); p.wait_for_timeout(600); check('a level with rooms is not retired first','spaces inside it' in msg(),msg())
p.click('.retire-space >> nth=2'); p.wait_for_timeout(600); p.click('.retire-space >> nth=1'); p.wait_for_timeout(600); p.click('.retire-space >> nth=0'); p.wait_for_timeout(600); check('rooms, then the level, are retired',rows()==0 and 'keep it' in msg(),msg())
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
