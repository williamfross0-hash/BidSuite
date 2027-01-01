"""T16e Replace a drawing set by sheet number: 40 sheets, one new, one dropped (SAMPLE stack)."""
import sys, time; sys.path.insert(0,'/tmp/man'); sys.path.insert(0,'/home/claude/bidsuite/tests')
from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'; E=PPL['two_a']
ok=[]; errs=[]; tag=str(int(time.time()))[-5:]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
def pdf(pages):
    kids=" ".join(f"{4+2*n} 0 R" for n in range(len(pages))); o=["<< /Type /Catalog /Pages 2 0 R >>",f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>","<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for n,(num,extra) in enumerate(pages):
        body="1 w 40 40 1140 710 re S 200 200 700 400 re S 500 200 m 500 600 l S "+extra+f" BT /F1 14 Tf 1060 70 Td ({num}) Tj ET BT /F1 9 Tf 300 300 Td (SAMPLE PLAN {num}) Tj ET BT /F1 9 Tf 300 250 Td (SEE X{tag}-20) Tj ET"
        o.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1224 792] /Contents {5+2*n} 0 R /Resources << /Font << /F1 3 0 R >> >> >>"); o.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
    b=b"%PDF-1.4\n"; at=[]
    for n,t in enumerate(o,1): at.append(len(b)); b+=f"{n} 0 obj\n{t}\nendobj\n".encode()
    x=len(b); return b+(f"xref\n0 {len(o)+1}\n0000000000 65535 f \n"+"".join(f"{a:010d} 00000 n \n" for a in at)+f"trailer\n<< /Size {len(o)+1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n").encode()
num=lambda n:f'X{tag}-{n:02}'
def up(name,data):
    E.get(U+'files/upload/').submit({'category':[],'attest_unclassified':'yes'},button='Upload',files={'file':[(name,data,'application/pdf')]}); return q(f"select file_id from core_bidfile where name='{name}'")
f0=up(f'SAMPLE_set_{tag}_R0.pdf',pdf([(num(n),'') for n in range(1,41)]))
f1=up(f'SAMPLE_set_{tag}_R1.pdf',pdf([(num(n),'600 300 80 50 re S' if n%10==0 else '') for n in range(41,1,-1)]))
s=S(1500,900); p=s.go('two_a',U+'takeoff/register/'); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
s.shot(p,'t16e_reg',['text=Add as a revised set'])
p.locator(f'li:has(input[name=file][value="{f0}"]) button:text-is("Add to the Sheet Register")').click(); p.wait_for_load_state('networkidle')
q(f"update takeoff_sheet set sheet_number='X{tag}-'||lpad(page::text,2,'0') where bid_file_id={f0}")
t=time.time(); p.locator(f'li:has(input[name=file][value="{f1}"]) button:text("Add as a revised set")').click(); p.wait_for_load_state('networkidle'); print('add and match seconds',round(time.time()-t,1))
check('39 of 40 are matched, the new one is not','39 of 40' in p.inner_text('#match'),p.inner_text('#match p'))
bad=p.evaluate("()=>[...document.querySelectorAll('#match tbody tr')].filter((r,i)=>{const w='-'+String(41-i).padStart(2,'0');const c=r.querySelector('select').selectedOptions[0].textContent;return i===0?c.indexOf('None')<0:!c.split(' ')[0].endsWith(w)}).length"); check('every match is the right sheet, in reversed page order',bad==0,bad)
check('the new sheet is left to choose, though it names another sheet','mentions' in p.inner_text('#match tbody tr:first-child'),p.inner_text('#match tbody tr:first-child td:nth-child(3)'))
check('the dropped sheet is listed as staying',num(1) in p.inner_text('#left')); s.shot(p,'t16e_match',['[name=revision_tag]','#match select','.to-choose'])
p.fill('[name=revision_tag]','A'); t=time.time(); p.click('#main-action'); p.wait_for_load_state('networkidle'); print('save seconds',round(time.time()-t,1)); check('39 replaced','39 sheet(s) replaced' in p.inner_text('#note'),p.inner_text('#note'))
check('in the database too',q(f"select count(*) from takeoff_sheet o join takeoff_sheet n on n.id=o.replaced_by_id where o.bid_file_id={f0} and n.sheet_number=o.sheet_number and n.revision='A'")=='39')
t=time.time()
while time.time()-t<150 and q(f"select count(*) from takeoff_sheet_comparison c join takeoff_sheet n on n.id=c.new_sheet_id where n.bid_file_id={f1} and c.status='Waiting'")!='0': time.sleep(1)
print('compare seconds',round(time.time()-t,1)); p.reload(); p.wait_for_load_state('networkidle')
C=q(f"select count(*) from sheet_change c join takeoff_sheet n on n.id=c.new_sheet_id where n.bid_file_id={f1}"); check('only the 4 changed sheets have a change',C=='4' and q(f"select string_agg(distinct right(n.sheet_number,2),',') from sheet_change c join takeoff_sheet n on n.id=c.new_sheet_id where n.bid_file_id={f1}")=='10,20,30,40',C)
check('the page lists them',p.locator('#done tbody tr').count()==39); s.shot(p,'t16e_done',[],'#done')
for w in (1000,390):
    p.set_viewport_size({'width':w,'height':850}); p.wait_for_timeout(200); check(f'no sideways page scroll at {w}',not p.evaluate("document.documentElement.scrollWidth>document.documentElement.clientWidth+1"))
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
