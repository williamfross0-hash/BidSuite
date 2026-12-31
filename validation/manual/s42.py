"""BS-114: the line shown in red is drawn over every other line (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/takeoff/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:180])
s=S(1500,900); p=s.go('two_a',U); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
a=p.locator('#lines td.source a').first; item=a.get_attribute('href').split('line=')[1]; a.click(); p.wait_for_timeout(3500)
order=p.evaluate("[...document.querySelectorAll('#overlay g[data-item]')].map(g=>g.getAttribute('class')+' '+g.dataset.item)")
check('several lines are drawn',len(order)>1,len(order))
check('the red one is drawn last, once',order[-1]==f'lit {item}' and sum(item in o for o in order)==1,order[-3:])
p.keyboard.press('Escape'); check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
