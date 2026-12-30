"""T14b: the linked total's Description and Unit choices, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:220])
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/estimate/linked-totals/'; q("delete from takeoff_linked_total")
s=S(1400,900); p=s.go('two_a',U); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
check('six choices',[x for x in ('description','package','tag','location','layer','unit') if p.locator(f'#look-form [name={x}]').count()]==['description','package','tag','location','layer','unit'],p.inner_text('#look-form')[:120])
def look(**k):
    p.goto(p.url.split('/bids/')[0]+U); it=p.locator('#look-form [name=item] option').nth(1).get_attribute('value'); p.select_option('[name=item]',it)
    for a,b in k.items(): p.select_option(f'#look-form [name={a}]',b)
    p.click('#look-form button'); p.wait_for_load_state('networkidle')
D=p.locator('#look-form [name=description] option').nth(1).inner_text().strip()
look(description=D); rows=p.locator('#look-rows tbody tr'); n=rows.count()
check('only that description',n>0 and all(D in rows.nth(i).inner_text() for i in range(n)),(D,n)); s.shot(p,'t14j',[])
u=p.locator('#look-form [name=unit] option').nth(1).inner_text().strip(); look(unit=u)
check('the unit alone is refused','more than the unit' in p.inner_text('main'),p.inner_text('main')[:200])
check('nothing sideways',p.evaluate('document.documentElement.scrollWidth<=innerWidth'))
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
