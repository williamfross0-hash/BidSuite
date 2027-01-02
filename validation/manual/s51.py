"""CS1: Labor rates by year and Cost Summary scopes, by hand (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:180])
A='/administration/company/'
s=S(1500,900); p=s.go('admin',A+'year-rates/'); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
check('the list opens and says it is not used yet','does not alter a bid already started' in p.inner_text('main'))
p.click('#main-action'); p.fill('[name=year]','2027')
for n,(c,r,o) in enumerate((('SAMPLE foreman','75','26'),('SAMPLE fitter','70','24'),('SAMPLE apprentice','50','')),1):
    p.fill(f'[name=class_{n}]',c); p.fill(f'[name=regular_{n}]',r); p.fill(f'[name=ot_premium_{n}]',o)
p.fill('[name=reason]','SAMPLE agreement'); p.screenshot(path='/tmp/man/cs1_new.png'); p.click('main #main-action'); p.wait_for_load_state()
t=p.inner_text('main'); check('the rates are listed, a blank reads Unknown','2027' in t and 'SAMPLE fitter' in t and 'Unknown' in t); p.screenshot(path='/tmp/man/cs1_list.png',full_page=True)
p.click('text=Start 2028 from these'); check('the next year starts from them',(p.input_value('[name=year]'),p.input_value('[name=regular_2]'))==('2028','70'),p.input_value('[name=year]'))
p.fill('[name=regular_1]','abc'); p.fill('[name=reason]','SAMPLE'); p.click('main #main-action'); p.wait_for_load_state()
check('a wrong rate is refused and the rest is kept','enter dollars' in p.inner_text('#error') and p.input_value('[name=class_2]')=='SAMPLE fitter',p.inner_text('#error'))
p.goto(p.url.split('/administration')[0]+A+'scopes/')
for n in ('SAMPLE HVAC','SAMPLE Plumbing'):
    p.fill('[name=name]',n); p.fill('[name=reason]','SAMPLE'); p.click('main #main-action'); p.wait_for_load_state()
check('scopes are listed in order',[x.strip() for x in p.locator('tbody th').all_inner_texts()]==['SAMPLE HVAC','SAMPLE Plumbing']); p.screenshot(path='/tmp/man/cs1_scopes.png')
p.set_viewport_size({'width':700,'height':900}); w=p.evaluate('document.documentElement.scrollWidth'); check('no sideways scroll on a narrow window',w<=700,w)
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
