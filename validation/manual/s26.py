"""T7 Type the size, in a real browser at exactly 100 % (SAMPLE stack)."""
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
p.select_option('#package',index=1); p.click('[data-tool="Area"]'); p.fill('#description','SAMPLE T7 typed')
if p.is_checked('#rect'): p.uncheck('#rect')
if not p.locator('#typed').get_attribute('open') is not None: p.click('#typed summary')
check('the box shows for an Area',p.locator('#typed-width').is_visible() and not p.locator('#typed-radius').is_visible())
p.fill('#typed-width','20'); p.fill('#typed-height','10'); p.click('#typed-draw'); p.wait_for_timeout(300); check('no start point: it says to click one','lower left corner' in msg(),msg())
box=lambda:p.evaluate("()=>{const v=document.getElementById('overlay').getBBox();const g=[...document.querySelectorAll('#overlay circle')].map(c=>[+c.getAttribute('cx'),+c.getAttribute('cy')]);return g}")
C((200,400)); p.click('#typed-draw'); p.wait_for_timeout(900); check('a 20 x 10 rectangle is drawn','Drawn at the typed size' in msg(),msg())
C((700,300)); check('a click does not add a point to a typed shape','This size is typed' in msg(),msg())
s.shot(p,'t7a',['#typed-shape','#typed-width','#typed-height','#typed-draw'])
def drag(x,y,dx,dy):
    r=p.locator('#overlay').bounding_box(); z=float(p.get_attribute('#overlay','data-zoom')); a,b=r['x']+x*z,r['y']+y*z
    p.mouse.move(a,b); p.mouse.down(); p.mouse.move(a+dx/2,b+dy/2); p.mouse.move(a+dx,b+dy); p.mouse.up(); p.wait_for_timeout(300)
drag(200,400,30,-20)
p.click('#finish'); p.wait_for_timeout(1300); m=msg(); a=re.search(r'Saved (\S+):',m)[1]; check('it saves 200 SF after being moved',num(m)==200,m)
g=q(f"select geometry->'outline'->0->>0||','||(geometry->'outline'->0->>1) from takeoff_measurement where item_id='{a}' and bid_id='{B}'"); st=q(f"select geometry->'typed'->'start' from takeoff_measurement where item_id='{a}' and bid_id='{B}'"); check('the start moved 30 right and 20 up',abs(float(g.split(',')[0])-230)<1.5,g+' '+st)
check('Method Written Dimension, typed values in Formula',q(f"select method||' '||formula from takeoff_detail_line where item_id='{a}' and bid_id='{B}'").startswith('Written Dimension Typed rectangle 20 x 10'))
p.select_option('#typed-shape','circle'); check('a circle asks for a radius only',p.locator('#typed-radius').is_visible() and not p.locator('#typed-width').is_visible())
C((500,400)); p.fill('#typed-radius','5'); p.keyboard.press('Enter'); p.wait_for_timeout(900); check('Enter draws and does not save','Drawn at the typed size' in msg(),msg())
p.click('#finish'); p.wait_for_timeout(1300); check('radius 5 ft saves 78.5398 SF',num(msg())==78.5398,msg())
p.select_option('#typed-shape','sides'); C((200,600))
for L,A in (("20",'0'),("10",'90'),("20",'180')): p.fill('#typed-length',L); p.fill('#typed-angle',A); p.click('#typed-draw'); p.wait_for_timeout(700)
check('sides are listed',p.inner_text('#typed-list')=='1: 20 at 0°; 2: 10 at 90°; 3: 20 at 180°',p.inner_text('#typed-list'))
s.shot(p,'t7b',['#typed-length','#typed-angle','#typed-draw','#typed-list'])
p.click('#undo'); p.wait_for_timeout(700); check('Undo takes the last side off',p.inner_text('#typed-list')=='1: 20 at 0°; 2: 10 at 90°')
p.fill('#typed-length','20'); p.fill('#typed-angle','180'); p.click('#typed-draw'); p.wait_for_timeout(700)
p.click('#finish'); p.wait_for_timeout(1300); m=msg(); check('three sides close to 200 SF',num(m)==200,m)
p.click('[data-tool="Length"]'); p.select_option('#typed-shape','sides'); C((300,300)); p.fill('#typed-length','12\'-6"'); p.fill('#typed-angle','45'); p.click('#typed-draw'); p.wait_for_timeout(700); p.click('#finish'); p.wait_for_timeout(1300); check("12'-6\" at 45 degrees saves 12.5 LF",num(msg())==12.5,msg())
p.fill('#typed-length','x'); C((300,300)); p.click('#typed-draw'); p.wait_for_timeout(600); check('a wrong value is refused',"Not drawn: enter side 1's length" in msg(),msg())
p.click('#clear'); p.click('[data-tool="Wall"]'); check('a wall has no typed size',not p.locator('#typed').is_visible())
p.click('#lists-link'); p.wait_for_timeout(600); p.click(f'.redo[data-item="{a}"]'); p.wait_for_timeout(1000)
if p.locator('#typed').get_attribute('open') is None: p.click('#typed summary')
p.fill('#typed-width','30'); p.fill('#typed-height','10'); p.click('#typed-draw'); p.wait_for_timeout(900); p.click('#finish'); p.wait_for_timeout(3000); p.wait_for_load_state('networkidle')
check('Measure again with a new width saves 300 SF and supersedes',q(f"select raw_quantity from takeoff_detail_line where bid_id='{B}' order by id desc limit 1")=='300.0000' and q(f"select count(*) from takeoff_superseded_line s join takeoff_detail_line l on l.id=s.line_id where l.bid_id='{B}' and l.item_id='{a}'")=='1')
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
