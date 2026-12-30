"""T9a Saved tools pages, in a real browser (SAMPLE stack)."""
import sys,json,time; sys.path.insert(0,'/tmp/man')
from lib import *
A=next(k for k in PPL if 'admin' in k); P='/administration/company/tool-sets/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
s=S(1360,900); p=s.go(A,P); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
name='SAMPLE set %d'%(time.time()%1e6)
def send(form): p.click(form+' button[type=submit]'); p.wait_for_load_state('networkidle')
p.fill('#new-set [name=name]',name); p.fill('#new-set [name=reason]','SAMPLE'); send('#new-set'); check('a set is made',name in p.inner_text('h1'),p.inner_text('h1'))
def add(n,k,**f):
    p.fill('#tool [name=name]',n); p.select_option('#tool [name=tool]',k)
    for a,b in f.items(): p.locator(f'#tool [name={a}]').evaluate('(e,v)=>{e.value=v}',b)
    p.fill('#tool [name=reason]','SAMPLE'); send('#tool')
add('SAMPLE round duct','Length',package='DUCT',description='SAMPLE 10 in duct',waste='5',tag='RD-10',column_size='10 in'); add('SAMPLE diffuser','Count',shape='square',colour='green')
check('two tools listed',p.locator('#tools tbody tr').count()==2,p.inner_text('#tools'))
add('SAMPLE wrong','Count',depth='4'); check('a Count with a depth is refused','has no depth' in p.inner_text('#error') and p.input_value('#tool [name=name]')=='SAMPLE wrong',p.inner_text('#error'))
p.click('[aria-label="Change SAMPLE round duct"]'); p.wait_for_load_state('networkidle'); check('Change fills the form',p.input_value('#tool [name=waste]')=='5' and p.input_value('#tool [name=column_size]')=='10 in')
s.shot(p,'t9a',['#tool [name=name]','#tool [name=tool]','#tool [name=package]','#tool [name=waste]'],scroll='h1')
with p.expect_download() as d: p.click('#export')
d.value.save_as('/tmp/t9a.json'); data=json.load(open('/tmp/t9a.json')); check('the export holds both tools',[t['name'] for t in data['tools']]==['SAMPLE round duct','SAMPLE diffuser'],d.value.suggested_filename)
data['name']=name+' copy'; json.dump(data,open('/tmp/t9a2.json','w')); p=s.go(A,P); p.click('summary:has-text("Import")'); p.set_input_files('#import-set [name=file]','/tmp/t9a2.json'); p.fill('#import-set [name=reason]','SAMPLE'); send('#import-set')
check('import makes the copy with its tools',name+' copy' in p.inner_text('h1') and p.locator('#tools tbody tr').count()==2)
for _ in (1,2):  # leave nothing for new bids
    p.fill('#use [name=reason]','SAMPLE'); send('#use'); check('retired','New bids do not get this set' in p.inner_text('#retired'))
    if _==1: p=s.go(A,P); p.click(f'#tool-sets a:text-is("{name}")'); p.wait_for_load_state('networkidle')
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
