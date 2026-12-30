"""T15 Takeoff exports from the Takeoff page, in a real browser (SAMPLE stack)."""
import sys; sys.path.insert(0,'/tmp/man')
from lib import *
from xml.etree import ElementTree as ET
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); ok=[]
def check(n,c,g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL',n,'|',str(g).replace('\n',' ')[:200])
s=S(1360,900); p=s.go('two_a',f'/bids/{B}/takeoff/')
def get(sel,to):
    with p.expect_download() as d: p.click(sel)
    d.value.save_as(to); return d.value.suggested_filename
n=get('#export-xml','/tmp/t15.xml'); r=ET.parse('/tmp/t15.xml').getroot(); live=int(q(f"select count(*) from takeoff_detail_line l where bid_id='{B}' and not exists (select 1 from takeoff_superseded_line s where s.line_id=l.id)"))
check('XML holds every current line',len(r.findall('line'))==live,(n,live))
n=get('#summary-pdf','/tmp/t15.pdf'); check('the PDF downloads',open('/tmp/t15.pdf','rb').read(4)==b'%PDF' and n.endswith('.pdf'),n)
s.close(); print(sum(ok),'of',len(ok),'passed')
