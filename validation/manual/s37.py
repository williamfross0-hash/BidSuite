"""T13c An older bid gets the company's columns and saved tools from a button (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import json
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/takeoff/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
C=[{"name":"Floor grate","kind":"Number"},{"name":"Panels","kind":"Formula","formula":"Quantity / Floor grate"}]
for t in ('value','bid_column','column'): q(f"delete from takeoff_{t}")
u=q("select id from core_user where username like '%admin%' order by id limit 1"); q(f"insert into takeoff_column(version,columns,reason,created_by_id,created_at,updated_at) values (1,'{json.dumps(C)}','SAMPLE',{u},now(),now())")
print('intake completed:',q(f"select completed_at is not null from takeoff_intake where bid_id='{B}'"))
s=S(1500,900); p=s.go('two_a',U); p.on('pageerror',lambda x:errs.append(str(x)[:200])); check('the Takeoff page says something is missing',p.locator('#lacks').is_visible()); p.click('#lacks a'); p.wait_for_load_state('networkidle')
check('it names them','Floor grate, Panels' in p.inner_text('#get-company'),p.inner_text('#get-company')); s.shot(p,'t13g',[])
p.click('#get-company button'); p.wait_for_load_state('networkidle'); check('added, and the offer is gone','Added to this bid' in p.inner_text('main') and p.locator('#get-company').count()==0,p.locator('[role=status]').first.inner_text())
check('the columns are there','Panels' in p.inner_text('#columns-grid thead'))
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
