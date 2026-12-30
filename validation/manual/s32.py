"""BS-110 Re-price labor after a bid rate change, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
B=q("select b.bid_id from bid b where b.bid_no='SAMPLE-M1-pt-92541'"); ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:220])
who='estimator'
total=lambda: q(f"select sum(direct_cost) from estimate_line where bid_id='{B}'")
s=S(1360,900); p=s.go(who,f'/bids/{B}/'); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
if 'Bid labor rates' not in p.content(): print('not on the team:',who,p.url)
now=q(f"select base_rate from bid_rate where bid_id='{B}' and key='Pipefitter'"); new='%.2f'%(float(now)+7)
p=s.go(who,f'/bids/{B}/rates/Pipefitter/'); p.fill('[name=base_rate]',new); p.fill('[name=reason]','SAMPLE crew rate'); p.click('button[value=change]'); p.wait_for_load_state('networkidle')
check('the rate page warns',"not use this bid's current labor rates" in p.inner_text('#old-rates'),p.inner_text('#old-rates')); s.shot(p,'rp1',['#old-rates a'])
p=s.go(who,f'/bids/{B}/'); check('the bid page warns',p.locator('#old-rates').is_visible(),p.inner_text('#old-rates')); s.shot(p,'rp2',['#old-rates a'],scroll='#hold-reasons')
t0=total(); p.click('#old-rates a'); p.wait_for_load_state('networkidle'); check('lines and totals are shown, nothing changed yet',p.locator('#lines tbody tr').count()>=1 and total()==t0,p.inner_text('#totals')); s.shot(p,'rp3',['#totals','#main-action button','#lines'])
after=p.locator('#totals tbody td').nth(1).inner_text(); p.click('#main-action button'); p.wait_for_load_state('networkidle'); check('one button re-prices them','re-priced' in p.inner_text('#messages') and p.locator('#none').is_visible(),p.inner_text('#messages'))
check('the saved total is the one shown',after.split(' ')[0].rstrip('0').rstrip('.')==total().rstrip('0').rstrip('.'),(t0,after,total()))
p=s.go(who,f'/bids/{B}/'); check('the warning is gone',p.locator('#old-rates').count()==0)
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
