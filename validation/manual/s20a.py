from lib import *
import io
from pypdf import PdfReader, PdfWriter
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'; E=PPL['two_a']
w=PdfWriter(); w.append(PdfReader('/tmp/man/SAMPLE_M-101_Rev1.pdf')); w.add_metadata({'/Title':'SAMPLE M-102 copy for the applied scale check'}); b=io.BytesIO(); w.write(b)
if q(f"select count(*) from core_bidfile where bid_ref='{B}' and name like 'SAMPLE_M-102%'")=='0':
    r=E.get(U+'files/upload/').submit({'category':['Proprietary quotes'],'attest_unclassified':'yes'},button='Upload',files={'file':[('SAMPLE_M-102.pdf',b.getvalue(),'application/pdf')]}); print(r.status,r.messages()[:3])
pg=E.get(U+'takeoff/register/')
for f in pg.soup.find_all('form'):
    print(f.get('action'), [ (i.get('name'),i.get('value')) for i in f.find_all(['input','select','button']) if i.get('name') not in ('csrfmiddlewaretoken',)][:8])
