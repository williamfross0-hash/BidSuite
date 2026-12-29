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
