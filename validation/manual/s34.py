"""T13a Takeoff columns, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
ok=[]; errs=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
q("delete from takeoff_bid_column"); q("delete from takeoff_column")
U='/administration/company/takeoff-columns/'
s=S(1300,900); p=s.go('admin','/administration/'); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
p.click('main a:has-text("Takeoff columns")'); p.wait_for_load_state(); check('reached from Administration',U in p.url and p.locator('#none').is_visible(),p.url)
def add(name,kind,**f):
    p.fill('#column [name=name]',name); p.select_option('#column [name=kind]',kind)
    for k,v in f.items(): p.set_input_files('#column [name=file]',v) if k=='file' else p.fill(f'#column [name={k}]',v)
    p.fill('#column [name=reason]','SAMPLE reason'); p.click('#column button[type=submit]'); p.wait_for_load_state('networkidle')
add('Coverage','Number'); check('a Number column',p.locator('#columns tbody tr').count()==1)
add('Gallons','Formula',formula='Quantity / Coverage'); check('a Formula column','Quantity / Coverage' in p.inner_text('#columns'))
add('Paint','Choice',choices='SAMPLE primer,,350',file={'name':'SAMPLE.csv','mimeType':'text/csv','buffer':b'Item,Package,Number\nSAMPLE enamel,PIPE,300\n'}); check('typed and imported choices','2 choices' in p.inner_text('#columns'),p.inner_text('#columns'))
s.shot(p,'t13a',[])
add('Unit price','Number'); check('money is refused in words','never holds money' in p.inner_text('#error') and p.input_value('#column [name=name]')=='Unit price',p.inner_text('#error')); s.shot(p,'t13b',[])
p.goto(p.url.split('/administration')[0]+U+'?edit=0'); add('Spread','Number'); check('a rename follows into the formula','Quantity / Spread' in p.inner_text('#columns'),p.inner_text('#columns'))
p.check('#columns input[value="0"]'); p.select_option('#order select','remove'); p.fill('#order [name=reason]','SAMPLE'); p.click('#order button'); p.wait_for_load_state('networkidle'); check('a column in use is not removed','its formula uses' in p.inner_text('#error'),p.inner_text('#error'))
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
