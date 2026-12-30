"""T13b The custom columns on the bid's lines, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import json
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/takeoff/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
C=[{"name":"Coverage","kind":"Number"},{"name":"Gallons","kind":"Formula","formula":"Quantity / Coverage"},{"name":"Paint","kind":"Choice","choices":[{"item":"SAMPLE primer","number":"350"},{"item":"SAMPLE enamel"}]},{"name":"Checked","kind":"Checkmark"},{"name":"Due","kind":"Date"},{"name":"Remark","kind":"Text"}]
q("delete from takeoff_value"); q("delete from takeoff_bid_column"); q("delete from takeoff_column"); u=q("select id from core_user where username like '%admin%' order by id limit 1")
q(f"insert into takeoff_column(version,columns,reason,created_by_id,created_at,updated_at) values (1,'{json.dumps(C)}','SAMPLE',{u},now(),now())"); v=q("select id from takeoff_column")
s=S(1500,900); p=s.go('two_a',U+'columns/'); p.on('pageerror',lambda x:errs.append(str(x)[:200])); check('a bid without columns says so',p.locator('#none').is_visible())
q(f"insert into takeoff_bid_column(bid_id,columns,company_version_id,created_by_id,created_at,updated_at) values ('{B}','{json.dumps(C)}',{v},{u},now(),now())")
p.goto(p.url.split('/bids/')[0]+U); p.wait_for_load_state('networkidle'); check('the Takeoff page shows them','Gallons' in p.inner_text('#lines thead')); p.click('#columns-link'); p.wait_for_load_state('networkidle')
r=p.locator('#columns-grid tbody tr').first; cell=lambda n:r.locator(f'td[data-column="{n}"]')
check('a formula starts Unknown','Unknown'==cell('Gallons').inner_text().strip(),cell('Gallons').inner_text())
cell('Coverage').locator('input:not([type=hidden])').fill('4'); cell('Paint').locator('select').select_option('SAMPLE primer'); cell('Checked').locator('input[type=checkbox]').check(); cell('Due').locator('input[type=date]').fill('2026-12-31'); cell('Remark').locator('input:not([type=hidden])').fill('SAMPLE remark')
p.click('#save'); p.wait_for_load_state('networkidle'); check('five values saved','5 values saved' in p.inner_text('main'),p.locator('[role=status]').first.inner_text()); check('the formula is worked out',cell('Gallons').inner_text().strip()[0].isdigit(),r.inner_text()); s.shot(p,'t13c',[])
check('the columns page fits, its table scrolls',p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),p.evaluate('[document.documentElement.scrollWidth,innerWidth]')); cell('Coverage').locator('input:not([type=hidden])').fill('ten'); p.click('#save'); p.wait_for_load_state('networkidle'); check('a wrong number is marked in its cell','not a number' in cell('Coverage').inner_text() and 'Nothing saved' in p.inner_text('#error'),p.inner_text('#error')); s.shot(p,'t13d',[])
p.goto(p.url.split('/bids/')[0]+U); p.wait_for_load_state('networkidle'); s.shot(p,'t13e',[]); check('the Takeoff page fits, its table scrolls',p.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),p.evaluate('[document.documentElement.scrollWidth,innerWidth]')); p.locator('#lines').scroll_into_view_if_needed(); s.shot(p,'t13f',[])
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
