from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'; E=PPL['two_a']
fid=q(f"select file_id from core_bidfile where bid_ref='{B}' and name like 'SAMPLE_M-102%' order by file_id desc limit 1"); print('file',fid)
if q(f"select count(*) from takeoff_sheet where bid_file_id={fid}")=='0':
    r=E.get(U+'takeoff/register/').submit({},button=None,where=lambda f:dict(f.defaults()).get('file')==fid and dict(f.defaults()).get('action')=='add'); print(r.status,r.messages()[:3])
src=q(f"select id from takeoff_sheet where bid_id='{B}' and replaced_by_id is null and bid_file_id<>{fid} order by id limit 1"); tgt=q(f"select id from takeoff_sheet where bid_file_id={fid}"); print('source',src,'target',tgt)
s=S(1700,960); W='two_a'; errs=[]
p=s.go(W,U+f'takeoff/sheets/{tgt}/'); p.on('pageerror',lambda x:errs.append(str(x)[:200]))
print('target before:', p.evaluate("document.querySelector('#scale-check .state').textContent"), '| Length disabled', p.is_disabled('[data-tool="Length"]'))
print('datalist', p.evaluate("[...document.querySelectorAll('#scale-choices option')].map(o=>o.value)"))
p=s.go(W,U+f'takeoff/sheets/{src}/'); p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.on('dialog',lambda d:d.accept())
p.evaluate("document.getElementById('scale-check').open=true; document.getElementById('apply-scale').open=true"); p.wait_for_timeout(300)
print('offers', p.evaluate("[...document.querySelectorAll('#apply-scale li')].map(l=>l.textContent.trim().replace(/\\s+/g,' '))"))
p.click('#apply-scale-save'); p.wait_for_timeout(400); print(p.inner_text('#message'))
p.check(f'.apply-to[value="{tgt}"]'); s.shot(p,'t1a',['#stated-scale','#apply-scale summary',f'.apply-to[value="{tgt}"]','#apply-scale-save'],scroll='#apply-scale')
p.click('#apply-scale-save'); p.wait_for_timeout(2500); p.wait_for_load_state('networkidle')
print('offers after', p.evaluate("[...document.querySelectorAll('#apply-scale li')].map(l=>l.textContent.trim().replace(/\\s+/g,' '))"))
p=s.go(W,U+f'takeoff/sheets/{tgt}/')
print('target after:', p.evaluate("document.querySelector('#scale-check .state').textContent"), '| Length disabled', p.is_disabled('[data-tool="Length"]'), '|', p.inner_text('#applied-note'))
p.evaluate("document.getElementById('scale-check').open=true"); s.shot(p,'t1b',['#applied-note','#last-check'],scroll='#scale-check')
print(q(f"select c.id||' sheet '||c.sheet_id||' '||c.result||' '||c.stated_scale||' applied_from='||coalesce(c.applied_from_id::text,'-') from takeoff_scale_check c join takeoff_sheet s on s.id=c.sheet_id where s.bid_id='{B}' and c.view='' order by c.id"))
print('errors',errs); s.close()
