"""BS-105 to BS-108 in a real browser at 572 px and 1440 px (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
sid=q(f"select id from takeoff_sheet where bid_id='{B}' and replaced_by_id is null order by id limit 1"); V=U+f'takeoff/sheets/{sid}/'
ok=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',g)
for w,h in ((572,966),(1440,900)):
    q("delete from takeoff_viewer_choice returning 1")  # a person with no choices yet (T11 keeps them)
    s=S(w,h); p=s.go('two_a',V); errs=[]; p.on('pageerror',lambda x:errs.append(str(x)[:150])); p.wait_for_timeout(700)
    if w<900:
        p.evaluate("document.getElementById('stage').scrollIntoView({block:'center'})")
        top=lambda: p.evaluate("document.getElementById('stage').getBoundingClientRect().top")
        for t in ('Count','Length','Volume','Note','Ruler','Area'):
            a=top(); p.click(f'[data-tool="{t}"]'); p.wait_for_timeout(150); check(f'{w}: choosing {t} leaves the drawing in place',abs(top()-a)<1.5,f'{a:.0f} to {top():.0f}')
        share=lambda: p.evaluate("(()=>{const r=document.getElementById('overlay').getBoundingClientRect(),s=document.getElementById('stage').getBoundingClientRect();return Math.min(r.width,s.width)*Math.min(r.height,s.height)/innerWidth/innerHeight})()")
        a=share(); p.click('#full-view'); p.wait_for_timeout(1200); b=share(); check(f'{w}: Full view does not shrink the drawing',b>=a*0.98,f'{a:.2f} to {b:.2f}')
        p.screenshot(path='/tmp/man/shots/full572.png'); p.click('#details-toggle'); p.wait_for_timeout(600); check(f'{w}: Show details brings the panel back',p.locator('#panel').is_visible()); p.click('#full-view'); p.wait_for_timeout(600)
        check(f'{w}: page not wider than the window',not p.evaluate("document.documentElement.scrollWidth>innerWidth+1"))
    else: check(f'{w}: Full view opens with the details',p.get_attribute('#overlay','data-full')=='on' and p.locator('#panel').is_visible())
    check(f'{w}: labels cannot be selected',p.evaluate("getComputedStyle(document.getElementById('overlay')).userSelect")=='none')
    check(f'{w}: no script errors',not errs,errs); s.close()
print(sum(ok),'of',len(ok),'passed')
