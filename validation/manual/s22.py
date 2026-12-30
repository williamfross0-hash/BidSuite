"""T1b: lengths in feet and inches, set on the intake page, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man'); sys.path.insert(0,'/home/claude/bidsuite')
from lib import *
import re
from decimal import Decimal
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and replaced_by_id is null order by id limit 1"); ok=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g)[:200])
def ftin(v):
    t=int((Decimal(v)*192).to_integral_value(rounding='ROUND_HALF_UP')); r,o=t%192,t//192; i,p=divmod(r,16); d=16
    while p and p%2==0: p//=2; d//=2
    return f"{o}'-{i}"+(f" {p}/{d}" if p else '')+'"'
q("delete from takeoff_viewer_choice returning 1")  # start with no saved viewer choices
s=S(1500,950); errs=[]
def setting(v):
    p=s.go('two_a',U+'takeoff/intake/'); p.check(f'input[name=length_display][value="{v}"]'); p.locator('#settings button[type=submit]').click(); p.wait_for_load_state('networkidle'); return p
try:
    p=setting('Feet and inches'); check('the setting is saved',p.is_checked('input[name=length_display][value="Feet and inches"]')); s.shot(p,'t1c',['input[name=length_display][value="Feet and inches"]'],scroll='#settings')
    p=s.go('two_a',U+f'takeoff/sheets/{sid}/'); p.on('pageerror',lambda x:errs.append(str(x))); p.wait_for_timeout(800)
    p.check('#show-segments'); p.click('[data-tool="Length"]'); b=p.locator('#overlay').bounding_box()
    for x,y in ((200,300),(431,300),(431,417)): p.mouse.click(b['x']+x,b['y']+y)
    r=p.inner_text('#readout'); check('the readout is in feet and inches',len(re.findall(r"\d+'-\d+( \d+/\d+)?\"",r))==2 and ' LF' not in r,r)
    p.select_option('#package',index=1); p.fill('#description','SAMPLE T1b run'); p.click('#finish'); p.wait_for_timeout(1500)
    m=p.inner_text('#message'); v=re.search(r': ([\d.]+) LF',m).group(1); check('saved in decimals, shown both ways',ftin(v) in m,m); s.shot(p,'t1d',['#readout','#message'])
    it=re.search(r'Saved (\S+):',m).group(1); check('stored quantity is the decimal one',q(f"select raw_quantity from takeoff_detail_line where bid_id='{B}' and item_id='{it}'")==v,v)
    p.reload(); p.wait_for_load_state('networkidle'); row=p.text_content(f'#line-rows tr[data-item="{it}"]'); check('the list shows both after a reload',ftin(v) in row,row[:160])
    check('the browser and the server agree',ftin(v) in m and ftin(v) in row)
    p.click('[data-tool="Area"]'); [p.mouse.click(b['x']+x,b['y']+y) for x,y in ((200,300),(400,300),(400,400))]; r=p.inner_text('#readout').split('total:')[1]; check('an area stays in SF',' SF' in r and "'" not in r,r)
finally: p=setting('Decimals')
p=s.go('two_a',U+f'takeoff/sheets/{sid}/'); p.wait_for_timeout(500); p.click('[data-tool="Ruler"]'); [p.mouse.click(b['x']+x,b['y']+y) for x,y in ((200,300),(400,300))]; r=p.inner_text('#readout'); check('back to decimals',' LF' in r and "'-" not in r,r)
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
