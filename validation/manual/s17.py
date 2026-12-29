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
# 1 slope three ways, with the live readout
tool('Length'); print('also hidden on Length:', not vis('#also'), '| slope shown:', vis('#slope'))
p.check('#show-segments'); C((10,20),(30,20),(30,30),(50,30))
outs=[]
for kind,v,run in (('ratio','6','12'),('degrees','26.565',''),('percent','50','')):
    p.select_option('#slope-kind',kind); f('slope-rise',v); 
    if kind=='ratio': f('slope-run',run)
    p.wait_for_timeout(150); outs.append(p.inner_text('#readout')); print(kind,'run box shown',vis('#slope-run-box'),'|',outs[-1][:120])
s.shot(p,'t4a',['#slope-kind','#slope-rise','#show-segments','#readout'])
print('segment labels drawn:', p.evaluate("[...document.querySelectorAll('#overlay text')].map(t=>t.textContent)"))
p.select_option('#slope-kind','ratio'); f('slope-rise',''); f('slope-run','')
m=save('SAMPLE T4 run to split',['50.0000 LF']); it=m.split('Saved ')[1].split(':')[0]
# 2 split
p.reload(); p.wait_for_load_state('networkidle'); p.on('dialog',lambda d:d.accept())
opts=p.evaluate(f"""[...document.querySelectorAll('.split-at[data-item="{it}"] option')].map(o=>o.textContent)"""); print('split choices',opts)
p.click('#lists-link') if vis('#lists-link') else None; p.wait_for_timeout(600)
p.select_option(f'.split-at[data-item="{it}"]','1'); s.shot(p,'t4b',[f'.split-at[data-item="{it}"]',f'.split[data-item="{it}"]'],scroll=f'.split-at[data-item="{it}"]')
p.click(f'.split[data-item="{it}"]'); p.wait_for_timeout(2500); p.wait_for_load_state('networkidle')
print('after split:', q(f"select l.item_id||' '||l.raw_quantity||' '||l.unit||' sup='||(select count(*) from takeoff_superseded_line s where s.line_id=l.id) from takeoff_detail_line l where l.bid_id='{B}' and l.description='SAMPLE T4 run to split' order by l.item_id"))
print('old row gone from page:', p.evaluate(f"""!document.querySelector('#line-rows tr[data-item="{it}"]')"""))
# 3 also save
tool('Area'); print('also shown on Area:', vis('#also'))
C((60,20),(100,20),(100,47),(60,47)); p.check('#also-perimeter'); p.check('#also-wall'); f('also-height','9'); p.check('#also-volume')
s.shot(p,'t4c',['#also-perimeter','#also-wall','#also-height','#also-volume','#also-depth'],scroll='#also')
save('SAMPLE T4 room',['1080.0000 SF','134.0000 LF','1206.0000 SF','Unknown'])
print(q(f"select l.item_id||' | '||l.description||' | '||coalesce(l.raw_quantity::text,l.raw_quantity_m)||' '||l.unit||' | parent='||l.parent_item_id from takeoff_detail_line l where l.bid_id='{B}' and l.description like 'SAMPLE T4 room%' order by l.item_id"))
# narrow window: no overflow of the new controls
p.set_viewport_size({'width':1100,'height':800}); p.wait_for_timeout(400)
print('overflow', p.evaluate("[...document.querySelectorAll('#also,#slope')].map(n=>n.scrollWidth>n.clientWidth+1)"))
print('errors',errs); s.close()
