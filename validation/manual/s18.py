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
def C(*pts): p.evaluate(js,[[[X(x),Y(y)] for x,y in pts]]); p.wait_for_timeout(80)
tool=lambda t: p.click(f'[data-tool="{t}"]')
msg=lambda: p.inner_text('#message')
def f(k,v): p.fill(f'#{k}',v)
def save(desc,want):
    f('description',desc); p.click('#finish'); p.wait_for_timeout(1500); m=msg(); print(('OK  ' if all(x in m for x in want) else 'BAD ')+m[:260]+' | want '+str(want)); return m
vis=lambda sel: p.evaluate("(s)=>{const n=document.querySelector(s); return !!n && n.getBoundingClientRect().width>0}",sel)
p.select_option('#package','PIPE')
p.on('dialog',lambda d:d.accept())
# 1 count with a shape and colour, then remove one mark by measure again
p.select_option('#package','DUCT'); tool('Count'); print('mark box shown:',vis('#mark'),'| deduction shape hidden:',not vis('#deduction-shape'))
p.select_option('#mark-shape','star'); p.select_option('#mark-colour','red'); f('tag','T5')
C((70,52),(80,52),(90,52)); print('drawing shapes',p.evaluate("[...document.querySelectorAll('#overlay g.drawing [data-shape]')].map(n=>n.dataset.shape+' '+n.getAttribute('stroke'))"))
s.shot(p,'t5a',['#mark-shape','#mark-colour','#remove-mark'])
m=save('SAMPLE T5 stars',['3.0000 EA']); it=m.split('Saved ')[1].split(':')[0]
print('saved marks drawn', p.evaluate(f"""[...document.querySelectorAll('#overlay g[data-item="{it}"] [data-shape]')].map(n=>n.dataset.shape+' '+n.getAttribute('stroke'))"""))
p.reload(); p.wait_for_load_state('networkidle')
print('button text', p.inner_text(f'.redo[data-item="{it}"]'))
p.evaluate(f"""document.querySelector('.redo[data-item="{it}"]').click()"""); p.wait_for_timeout(1200); print(msg()[:90]); print('loaded', p.input_value('#mark-shape'), p.input_value('#mark-colour'))
p.check('#remove-mark'); C((80,52)); print(msg()[:60]); p.uncheck('#remove-mark'); C((75,48))
f('description','SAMPLE T5 stars'); p.click('#finish'); p.wait_for_timeout(2500); p.wait_for_load_state('networkidle')
print(q(f"select m.item_id||' '||m.quantity||' marks='||jsonb_array_length(m.geometry->'marks')||' '||(m.geometry->'mark')::text||' sup='||(select count(*) from takeoff_superseded_line s join takeoff_detail_line l on l.id=s.line_id where l.item_id=m.item_id and l.bid_id=m.bid_id) from takeoff_measurement m where m.bid_id='{B}' and m.description='SAMPLE T5 stars' order by m.item_id"))
# 2 area with a circle then an ellipse deduction
p.select_option('#package','DUCT'); f('tag',''); tool('Area'); print('deduction shape shown:',vis('#deduction-shape'))
C((60,20),(80,20),(80,30),(60,30)); p.select_option('#deduction-shape','circle'); p.wait_for_timeout(200); print(msg()[:70])
C((70,25),(72,25)); print(p.inner_text('#readout')[-40:])
p.select_option('#deduction-shape','ellipse'); C((61,21),(65,23)); print(p.inner_text('#readout')[-40:], '| drawn', p.evaluate("[...document.querySelectorAll('#overlay [data-opening]')].map(n=>n.dataset.opening)"))
s.shot(p,'t5b',['#deduction-shape','#deduct','#readout'])
m=save('SAMPLE T5 floor',['SF']); a1=m.split('Saved ')[1].split(':')[0]; print('want 200 - 12.5664 - 6.2832 = 181.1504')
# 3 add a cutout on the saved area
p.reload(); p.wait_for_load_state('networkidle')
p.evaluate(f"""document.querySelector('.cutout[data-item="{a1}"]').click()"""); p.wait_for_timeout(1200); print(msg()[:60]); print(p.inner_text('#readout')[-40:])
C((74,26),(78,26),(78,29),(74,29)); print(p.inner_text('#readout')[-40:]); p.click('#finish'); p.wait_for_timeout(2500); p.wait_for_load_state('networkidle'); print('want 181.1504 - 12 = 169.1504')
print(q(f"select m.item_id||' '||m.quantity||' ded='||m.deducted||' n='||jsonb_array_length(m.geometry->'deductions')||' sup='||(select count(*) from takeoff_superseded_line s join takeoff_detail_line l on l.id=s.line_id where l.item_id=m.item_id and l.bid_id=m.bid_id) from takeoff_measurement m where m.bid_id='{B}' and m.description='SAMPLE T5 floor' order by m.item_id"))
p.set_viewport_size({'width':1100,'height':800}); p.wait_for_timeout(400); tool('Count')
print('overflow', p.evaluate("[...document.querySelectorAll('#mark')].map(n=>n.scrollWidth>n.clientWidth+1)"), 'page wider than window', p.evaluate("document.documentElement.scrollWidth>innerWidth+1"))
print('errors',errs); s.close()
