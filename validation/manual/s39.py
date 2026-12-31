"""T14c Group by on the takeoff list, and a row that opens its sheet at the line (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/takeoff/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:180])
s=S(1500,900); p=s.go('two_a',U); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
check('not grouped at first',p.locator('#lines tr.group').count()==0)
p.select_option('#find-lines [name=group]','Description'); p.click('#find-lines button'); p.wait_for_load_state('networkidle')
g=p.locator('#lines tr.group'); check('groups with subtotals',g.count()>1 and p.locator('.subtotal').count()>=g.count(),g.first.inner_text()); g.first.scroll_into_view_if_needed(); s.shot(p,'t14d',[])
check('the choice stays shown',p.input_value('#find-lines [name=group]')=='Description')
a=p.locator('#lines td.source a').first; item=a.get_attribute('href').split('line=')[1]; a.click(); p.wait_for_timeout(3500)
check('the row opens its sheet with the line in red',p.locator(f'#overlay g.lit[data-item="{item}"]').count()==1,(item,p.inner_text('#message'))); s.shot(p,'t14e',[])
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
