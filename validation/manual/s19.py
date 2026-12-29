from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
ids=q(f"select id from takeoff_sheet where bid_id='{B}' order by id").split()
s=S(1700,960); W='two_a'
V=U+f'takeoff/sheets/{ids[1]}/'
p=s.go(W,V); errs=[]; p.on('pageerror',lambda x:errs.append(str(x)[:200])); p.on('console',lambda m: m.type=='error' and errs.append('console '+m.text[:200]))
w=1700
for _ in range(12):
    z=float(p.get_attribute('#overlay','data-zoom'))
    if abs(z-1)<1e-6: break
    w+=round((1-z)*1224); p.set_viewport_size({'width':w,'height':960}); p.wait_for_timeout(150); p.click('#zoom-fit'); p.wait_for_timeout(700)
print('zoom',z)
F=9; X=lambda x:90+x*F; Y=lambda y:792-(150+y*F)
js="""([pts])=>{const v=document.getElementById('overlay');for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:Math.round(r.left)+x,clientY:Math.round(r.top)+y}))}}"""
def C(*pts):
    z=float(p.get_attribute('#overlay','data-zoom')); p.evaluate(js,[[[X(x)*z,Y(y)*z] for x,y in pts]]); p.wait_for_timeout(80)
tool=lambda t: p.click(f'[data-tool="{t}"]')
msg=lambda: p.inner_text('#message')
def f(k,v): p.fill(f'#{k}',v)
def save(desc,want):
    f('description',desc); p.click('#finish'); p.wait_for_timeout(1500); m=msg(); print(('OK  ' if all(x in m for x in want) else 'BAD ')+m[:260]+' | want '+str(want)); return m
vis=lambda sel: p.evaluate("(s)=>{const n=document.querySelector(s); return !!n && n.getBoundingClientRect().width>0}",sel)
p.select_option('#package','PIPE')
p.on('dialog',lambda d:d.accept())
ro=lambda: p.inner_text('#readout')
n0=q(f"select count(*) from takeoff_measurement where bid_id='{B}'")
tool('Angle'); print('keep shown',vis('#keep-check'),'disabled',p.is_disabled('#keep-check')); C((10,20),(30,20)); print(ro()); C((30,30)); print(ro(),'| keep enabled',not p.is_disabled('#keep-check'))
s.shot(p,'t6a',['[data-tool="Angle"]','[data-tool="Diameter"]','[data-tool="Radius"]','[data-tool="Radius3"]','#keep-check','#readout'])
p.click('#keep-check'); p.wait_for_timeout(1200); print(msg())
tool('Diameter'); C((60,40),(64,40)); print(ro()); f('markup-text','SAMPLE duct'); p.click('#keep-check'); p.wait_for_timeout(1200); print(msg()); f('markup-text','')
tool('Radius'); C((70,25),(72,25)); print(ro()); p.click('#keep-check'); p.wait_for_timeout(1200); print(msg())
tool('Radius3'); C((50,40),(55,45)); print(ro()); C((60,50)); print(ro(),'| keep disabled on a line',p.is_disabled('#keep-check')); C((50,40),(55,45),(60,40)); print(ro()); p.click('#keep-check'); p.wait_for_timeout(1200); print(msg())
print('drawn checks', p.evaluate("[...document.querySelectorAll('#overlay g.check[data-markup]')].filter(g=>g.dataset.markup).map(g=>g.dataset.check)"))
print('measurements unchanged', n0==q(f"select count(*) from takeoff_measurement where bid_id='{B}'"))
print(q(f"select kind||' | '||text||' | '||(geometry->>'check') from takeoff_sheet_markup where bid_id='{B}' and kind='Check' order by id"))
p.reload(); p.wait_for_load_state('networkidle'); print('after reload', p.evaluate("[...document.querySelectorAll('#overlay g.check')].map(g=>g.dataset.check+': '+(g.querySelector('text')?.textContent||''))"))
p.click('#lists-link') if vis('#lists-link') else None; p.wait_for_timeout(500); print('rows', p.evaluate("[...document.querySelectorAll('#markup-rows tr')].filter(r=>r.cells[0].textContent=='Check').map(r=>r.cells[1].textContent)"))
print('errors',errs); s.close()
