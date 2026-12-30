"""T14a The takeoff data feed, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
import requests,csv,io,urllib3; urllib3.disable_warnings()
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/takeoff/'
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:180])
q("delete from takeoff_feed_token"); q("delete from takeoff_feed_setting"); print('categories:',q(f"select string_agg(category,',') from bid_category where bid_id='{B}'"))
s=S(1300,900); p=s.go('two_a',U); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.click('#data-feed'); p.wait_for_load_state('networkidle')
p.fill('#make [name=label]','SAMPLE material list'); p.click('#make button'); p.wait_for_load_state('networkidle'); a=p.input_value('#address'); check('an address is made and shown once','not shown again' in p.inner_text('#made'),a[:60]); s.shot(p,'t14a',[])
r=requests.get(a,verify=False); rows=list(csv.reader(io.StringIO(r.content.decode('utf-8-sig')))); live=int(q(f"select count(*) from takeoff_detail_line l where bid_id='{B}' and not exists (select 1 from takeoff_superseded_line s where s.line_id=l.id)"))
check('it gives every current line without signing in',r.status_code==200 and len(rows)-1==live,(r.status_code,len(rows)-1,live)); check('the bid menu is not in it',b'<' not in r.content[:200] and 'item_id' in rows[0][0],rows[0])
p.goto(p.url.split('/bids/')[0]+U+'feed/'); check('the page shows its last use, not the address','Never' not in p.inner_text('#addresses') and a.split('/')[-2] not in p.content()); s.shot(p,'t14b',[])
p.click('#addresses button'); p.wait_for_load_state('networkidle'); check('revoked',requests.get(a,verify=False).status_code==403 and 'Revoked' in p.inner_text('#addresses'))
p=s.go('admin','/administration/company/takeoff-feed/'); check('the setting starts on','feed is on' in p.inner_text('#now'),p.inner_text('#now')); s.shot(p,'t14c',[])
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
