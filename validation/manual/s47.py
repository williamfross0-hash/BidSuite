"""T16d Comparing a revised sheet: moved 0.4 in and changed in three places (SAMPLE stack)."""
import io, time
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import DecodedStreamObject, NameObject
E=PPL['two_a']; raw=p.context.request.get(p.url.split('/bids/')[0]+p.evaluate("JSON.parse(document.getElementById('viewer-config').textContent).pdf")).body()
tag=str(int(time.time()))[-5:]; EDIT=b" q 1.2 w 0 0 0 RG 640 300 60 36 re S 250 420 m 330 420 l S 1 1 1 rg 598 552 28 28 re f Q"
def make(edit,move):
    w=PdfWriter(clone_from=PdfReader(io.BytesIO(raw))); g=w.pages[0]
    if edit: g.merge_page(extra(g))
    if move: g.add_transformation(Transformation().translate(*move))
    w.add_metadata({'/Title':'SAMPLE '+tag+str(edit)}); b=io.BytesIO(); w.write(b); return b.getvalue()
def extra(g):
    w=PdfWriter(); x=w.add_blank_page(g.mediabox.width,g.mediabox.height); c=DecodedStreamObject(); c.set_data(EDIT); x[NameObject('/Contents')]=w._add_object(c); b=io.BytesIO(); w.write(b); return PdfReader(io.BytesIO(b.getvalue())).pages[0]
for n,d in ((f'SAMPLE_M-201_{tag}_R0.pdf',make(False,None)),(f'SAMPLE_M-201_{tag}_R1.pdf',make(True,(30,-20)))):
    E.get(U+'files/upload/').submit({'category':[],'attest_unclassified':'yes'},button='Upload',files={'file':[(n,d,'application/pdf')]})
    f=q(f"select file_id from core_bidfile where name='{n}' order by file_id desc limit 1"); r=E.get(U+'takeoff/register/').submit({'file':f},button='Add'); print(r.messages()[:1])
a,b=q(f"select id from takeoff_sheet where bid_id='{B}' and label like 'SAMPLE M-201 {tag}%' order by id").split()
t=time.time(); r=E.get(U+'takeoff/register/').submit({'replaces':a,'revision_tag':'1'},button='Mark as the revision',where=lambda f:dict(f.defaults()).get('sheet')==b); print(r.messages()[:1])
for _ in range(120):
    st=q(f"select status||' '||how||' '||note from takeoff_sheet_comparison where new_sheet_id={b}")
    if not st.startswith('Waiting'): break
    time.sleep(.5)
print('seconds',round(time.time()-t,1)); check('the revision is compared by the worker, and lined up',st.startswith('Done Moved to fit'),st)
print(q(f"select row_no,source,kind,x0,y0,x1,y1,status from sheet_change where new_sheet_id={b} order by 1").replace('\n',' ; '))
L=q(f"select kind from sheet_change where new_sheet_id={b} and source='Lines' order by 1").split(); check('the box and run added and the diffuser removed are listed, and nothing else',L==['Added','Added','Removed'],L)
p=s.go('two_a',U+f'takeoff/sheets/{b}/changes/'); check('the list says how it was compared','moved to fit' in p.inner_text('#comparison'),p.inner_text('#comparison')); s.shot(p,'t16d_list',[])
p.locator('a:text("See it")').first.click(); p.wait_for_load_state('networkidle')
def drawn():
    for _ in range(80):
        if p.evaluate("document.getElementById('overlay').dataset.earlier")=='shown': break
        p.wait_for_timeout(250)
    p.wait_for_timeout(400)
drawn(); check('See it opens the two colours with the changes marked',p.locator('.sheet-change').count()==len(q(f"select id from sheet_change where new_sheet_id={b} and (source='Lines' or kind<>'Removed')").split()),msg()); s.shot(p,'t16d_on',['#show-changes','#line-up'])
OUT="""()=>{const g=n=>{const c=document.getElementById(n);return [c.getContext('2d').getImageData(0,0,c.width,c.height).data,c.width,c.height]};const [a,w,h]=g('sheet'),[o,ow]=g('earlier');let red=0,alone=0;for(let y=2;y<h-2;y++)for(let x=2;x<w-2;x++){const i=4*(y*ow+x);if(o[i]>150&&o[i+1]<100&&o[i+3]>120){red++;let near=0;for(let v=-2;v<=2&&!near;v++)for(let u=-2;u<=2;u++){const k=4*((y+v)*w+x+u);if(a[k]<150){near=1;break}}if(!near)alone++}}return [red,alone]}"""
v=p.evaluate(OUT); check('the red sheet lies on the blue one (under 5 % of it alone)',v[0]>500 and v[1]/v[0]<.05,v)
p.click('#zoom-in'); drawn(); v=p.evaluate(OUT); check('still so after zooming in',v[0]>500 and v[1]/v[0]<.05,v)
p.uncheck('#show-changes'); check('changes can be hidden',p.locator('.sheet-change').count()==0); p.check('#show-changes')
z=lambda:float(p.get_attribute('#overlay','data-zoom')); p.click('#line-up'); check('it says what to click','earlier sheet' in msg(),msg())
H=q(f"select 1") and 792; P=[(90,150),(90,150),(900,650),(900,650)]
for x,y in P: C((x+30,H-(y-20)))
for _ in range(80):
    p.wait_for_timeout(300)
    if 'to decide' in msg() or 'Not ' in msg(): break
check('two points line it up again',q(f"select status||how from takeoff_sheet_comparison where new_sheet_id={b} order by id desc limit 1")=='DoneTwo points',msg())
print(q(f"select source,kind,status,count(*) from sheet_change where new_sheet_id={b} group by 1,2,3 order by 1,2,3").replace('\n',' ; '))
drawn(); v=p.evaluate(OUT); check('and still lies on it',v[1]/v[0]<.05,v)
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
