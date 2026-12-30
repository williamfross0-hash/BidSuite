"""T9b Saved tools in the viewer, in a real browser at exactly 100 % (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import re
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and label like '%M-102%' order by id desc limit 1"); V=U+f'takeoff/sheets/{sid}/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
q("delete from takeoff_viewer_choice returning 1"); q(f"delete from takeoff_bid_tool_set where bid_id='{B}'"); PK=q(f"select prefix from takeoff_quote_package where bid_id='{B}' order by prefix limit 1")
import json
TL=[{"name":"SAMPLE duct","tool":"Length","package":PK,"description":"SAMPLE 10 in duct","tag":"RD-10","waste":"5","confidence":"High","slope":{"percent":"0.01"},"columns":{"size":"10 in"}},{"name":"SAMPLE pad","tool":"Volume","package":PK,"description":"SAMPLE pad"},{"name":"SAMPLE diffuser","tool":"Count","package":"ZZZ","description":"SAMPLE diffuser","shape":"square","colour":"green","mark_size":"2"}]
q("insert into takeoff_bid_tool_set(name,tools,bid_id,created_by_id,created_at,updated_at) select 'SAMPLE set','%s'::jsonb,'%s',created_by_id,now(),now() from takeoff_sheet limit 1 returning 1"%(json.dumps(TL),B))
s=S(1700,960); p=s.go('two_a',V); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.wait_for_timeout(1000); w=1700
for _ in range(14):
    z=float(p.get_attribute('#overlay','data-zoom'))
    if abs(z-1)<1e-6: break
    w+=round((1-z)*1224); p.set_viewport_size({'width':w,'height':960}); p.wait_for_timeout(150); p.click('#zoom-fit'); p.wait_for_timeout(700)
def C(*pts):
    p.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); p.wait_for_timeout(120)
msg=lambda:p.inner_text('#message'); num=lambda t:float(re.search(r': ([\d.]+) ',t)[1]); lines=lambda:int(p.inner_text('#line-count'))
val=lambda i:p.input_value('#'+i)
def use(t): p.select_option('#saved-tool',label=t); p.wait_for_timeout(200)
check('the list names the set and its tools',p.locator('#saved-tool option').all_inner_texts()[1:]==['SAMPLE duct (Length)','SAMPLE pad (Volume)','SAMPLE diffuser (Count)'],p.locator('#saved-tool').inner_text())
use('SAMPLE duct (Length)'); check('a tool fills the panel',(val('package'),val('description'),val('tag'),val('waste'),val('confidence'),p.locator('[data-field=size]').input_value(),val('slope-kind'),val('slope-rise'))==(PK,'SAMPLE 10 in duct','RD-10','5','High','10 in','percent','0.01'),msg())
check('and chooses what it measures',p.get_attribute('[data-tool="Length"]','aria-pressed')=='true')
s.shot(p,'t9b',['#saved-tool'])
C((200,300),(560,300)); p.click('#finish'); p.wait_for_timeout(1300); m=msg(); a=re.search(r'Saved (\S+):',m)[1]; check('40 ft of duct is saved at 1/8 in',abs(num(m)-40)<.01,m)
check('with its 5 % waste and size',q(f"select waste::text||' '||size from takeoff_detail_line where item_id='{a}' and bid_id='{B}'")=='0.0500 10 in',q(f"select waste::text||' '||size from takeoff_detail_line where item_id='{a}' and bid_id='{B}'"))
p.click('[data-tool="Volume"]'); p.fill('#depth','4'); use('SAMPLE pad (Volume)'); check('a blank in the tool empties the box, it is not left over',(val('depth'),val('tag'),val('waste'),p.locator('[data-field=size]').input_value())==('','','',''),msg()); check('it says the depth is blank','saved as Unknown' in msg(),msg())
C((200,400),(560,400),(560,580)); p.click('#finish'); p.wait_for_timeout(1300); check('the volume is Unknown, not zero','Unknown' in msg(),msg())
use('SAMPLE diffuser (Count)'); check('a package the bid does not have is asked for','ZZZ is not a quote package' in msg() and val('package')=='' and p.evaluate("document.activeElement.id")=='package',msg())
p.select_option('#package',PK); C((700,300)); w0=p.locator('#overlay .drawing [data-shape="square"]').last.bounding_box()['width']; check('a 2 ft square mark is about 18 px wide at 1/8 in',16<=w0<=21,w0)
s.shot(p,'t9c',['#mark-size','#mark-shape'])
p.click('#zoom-in'); p.wait_for_timeout(900); w1=p.locator('#overlay .drawing [data-shape="square"]').last.bounding_box()['width']; check('it grows with the drawing',1.15<w1/w0<1.35,(w0,w1)); p.click('#zoom-out'); p.wait_for_timeout(900)
p.click('#finish'); p.wait_for_timeout(1300); check('the count is saved',num(msg())==1,msg())
p.fill('#mark-size',''); p.click('#lists-link'); p.wait_for_timeout(600); p.click(f'.save-tool[data-item="{a}"]'); p.wait_for_timeout(200); check('the box offers the description as a name',val('keep-tool-name')=='SAMPLE 10 in duct')
s.shot(p,'t9d',['#keep-tool-name','#keep-tool-save']); p.keyboard.press('Enter'); p.wait_for_timeout(900); n=lines(); check('Enter saves the tool, not a measurement','saved as a tool of this bid' in msg() and not p.locator('#keep-tool').is_visible(),msg())
check('it is in the list, under This bid',p.locator('#saved-tool optgroup').first.get_attribute('label')=='This bid')
p.click(f'.save-tool[data-item="{a}"]'); p.click('#keep-tool-save'); p.wait_for_timeout(700); check('the same name twice is refused','two tools are named' in p.inner_text('#keep-tool-error'),p.inner_text('#keep-tool-error')); p.click('#keep-tool-cancel')
p.click(f'.redo[data-item="{a}"]'); p.wait_for_timeout(1000); check('Measure again brings the waste back',val('waste')=='5')
p.reload(); p.wait_for_load_state('networkidle'); p.wait_for_timeout(1000); check('the tool is there after a reload',p.locator('#saved-tool option',has_text='SAMPLE 10 in duct (Length)').count()==1)
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
