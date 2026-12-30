"""T14b Linked totals, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/estimate/linked-totals/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:220])
q("delete from takeoff_linked_total")
print('status:',q(f"select status from bid_version where bid_id='{B}' order by seq desc limit 1"),'lines:',q(f"select count(*) from estimate_line where bid_id='{B}'"))
s=S(1400,900); p=s.go('two_a',U); p.on('pageerror',lambda x:errs.append(str(x)[:200])); check('the page opens',p.locator('#look-form').is_visible(),p.inner_text('main')[:120]); s.shot(p,'t14f',[])
item=p.locator('#look-form [name=item] option').nth(1).get_attribute('value'); p.select_option('[name=item]',item); p.select_option('[name=package]',index=1); p.click('#look-form button'); p.wait_for_load_state('networkidle')
check('it shows what it would count',p.locator('#look-rows tbody tr').count()>0,p.inner_text('#look h2')); s.shot(p,'t14g',[])
print(q(f"select quantity_source,qty,unit,direct_cost from estimate_line where bid_id='{B}' and item_id='{item}'"))
print(q(f"select count(*) from takeoff_linked_total"))
check('looking saved nothing',q("select count(*) from takeoff_linked_total")=='0')
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
# the whole step, on an open bid
row=q("""select b.bid_id from bid b join lateral (select status from bid_version v where v.bid_id=b.bid_id order by seq desc limit 1) v on true where b.bid_no='SAMPLE-M1-pt-92541'"""); print('open bid',row)
ok.clear(); U=f'/bids/{row}/estimate/linked-totals/'; q(f"delete from takeoff_linked_total where bid_id='{row}'")
L=q(f"select string_agg(l.item_id||':'||l.unit||':'||l.package,' ') from takeoff_detail_line l where bid_id='{row}'"); print(L)
q(f"update takeoff_detail_line set location='SAMPLE Level 2' where bid_id='{row}' and unit='LF'")
s=S(1400,900); p=s.go('estimator',U); n=p.locator('#look-form [name=item] option').count(); print('estimate lines',n-1)
done=False
for i in range(1,n):
    for pk in range(1,p.locator('[name=location] option').count()):
        p.goto(p.url.split('/bids/')[0]+U); it=p.locator('#look-form [name=item] option').nth(i).get_attribute('value'); p.select_option('[name=item]',it); p.select_option('[name=location]',index=pk); p.click('#look-form button'); p.wait_for_load_state('networkidle')
        if p.locator('#look').count() and 'Unknown' not in p.inner_text('#look h2') and p.inner_text('#look h2').endswith('LF'): done=True; break
    if done: break
if done:
    want=p.inner_text('#look h2').split('would take ')[1]; s.shot(p,'t14h',[]); p.click('#use-form button'); p.wait_for_load_state('networkidle'); check('used',want in p.inner_text('#held'),(want,p.inner_text('#held'))); s.shot(p,'t14i',[])
    got=q(f"select qty,unit from estimate_line where bid_id='{row}' and item_id='{it}'"); check('the estimate line holds it',float(got.split('|')[0])==float(want.split()[0].replace(',','')),got)
    p.click('#held button'); p.wait_for_load_state('networkidle'); check('turned off',p.locator('#held').count()==0 and 'linked total off' in p.inner_text('[role=status]'))
else: print('no filter with one unit on this bid')
s.close(); print(sum(ok),'of',len(ok),'passed')
