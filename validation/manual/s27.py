"""T1c Scale presets page, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
A=next(k for k in PPL if 'admin' in k); P='/administration/company/scale-presets/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
s=S(1360,900); p=s.go(A,P); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
n=p.locator('tbody tr').count(); check('the list opens',n>=18,n)
p.fill('[name="text"]','nonsense'); p.fill('[name="reason"]','SAMPLE'); p.click('main form button[type=submit]'); p.wait_for_load_state('networkidle')
check('an unreadable scale is refused and kept in its box','cannot be read' in p.inner_text('#error') and p.input_value('[name="text"]')=='nonsense',p.inner_text('#error'))
new='1" = %d\''%(200+n); p.fill('[name="text"]',new); p.click('main form button[type=submit]'); p.wait_for_load_state('networkidle')
check('a scale is added at the end',p.locator('tbody tr').count()==n+1 and p.locator('tbody tr').last.inner_text().startswith(new))
s.shot(p,'t1e',['tbody input[name^=place_]','tbody input[type=checkbox]','[name="text"]','[name="reason"]'],scroll='h1')
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); sid=q(f"select id from takeoff_sheet where bid_id='{B}' and label like '%M-102%' order by id desc limit 1")
v=s.go('two_a',f'/bids/{B}/takeoff/sheets/{sid}/'); check('the estimator is offered it',new in v.content().replace('&quot;','"').replace('&#x27;',"'"))
p.locator('tbody tr').last.locator('input[type=checkbox]').uncheck(); p.fill('[name="reason"]','SAMPLE hide'); p.click('main form button[type=submit]'); p.wait_for_load_state('networkidle')
v=s.go('two_a',f'/bids/{B}/takeoff/sheets/{sid}/'); check('hidden again',new not in v.content().replace('&quot;','"').replace('&#x27;',"'"))
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
