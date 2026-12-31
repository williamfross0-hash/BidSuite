"""T16a Snap to the drawing's own lines, and the 45° lock, at exactly 100 % (SAMPLE stack)."""
import math
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
near=lambda a,b,t=.02:abs(a[0]-b[0])<t and abs(a[1]-b[1])<t
g=p.evaluate("""async()=>{const c=JSON.parse(document.getElementById('viewer-config').textContent),P=await import(c.pdfjs),V=await import(c.vectors);P.GlobalWorkerOptions.workerSrc=c.worker;
const pg=await (await P.getDocument({url:c.pdf,withCredentials:true}).promise).getPage(c.page),t0=performance.now(),l=V.lines(await pg.getOperatorList(),P.OPS),ix=V.index(l.pieces),vp=pg.getViewport({scale:1});
const seen=[];for(const s of l.pieces){if(!s[4])continue;const [x,y]=vp.convertToViewportPoint(s[0],s[1]);if(x<60||y<60||x>vp.width-60||y>vp.height-60)continue;const n=V.nearest(ix,s[0]+3,s[1]+3,10);if(n.kind==='end'&&Math.hypot(n.p[0]-s[0],n.p[1]-s[1])<.001)seen.push([x,y])}
return {n:l.pieces.length,ms:Math.round(performance.now()-t0),seen:seen.slice(0,3)}}""")
check('the drawing has lines and corners',g['n']>10 and g['seen'],g); cx,cy=g['seen'][0]
def pts(): return p.evaluate("()=>{const z=+document.getElementById('overlay').dataset.zoom;return [...document.querySelectorAll('#overlay polyline, #overlay circle')].filter(e=>!e.closest('[data-item],[data-space],#snap-mark')&&!e.closest('[data-markup]')?.dataset.markup).flatMap(e=>e.tagName==='circle'?[[+e.getAttribute('cx')/z,+e.getAttribute('cy')/z]]:e.getAttribute('points').trim().split(/\\s+/).map(a=>a.split(',').map(v=>+v/z)))}")
p.click('[data-tool="Ruler"]')
if p.is_checked('#snap'): p.uncheck('#snap')
C((cx+3,cy-3)); check('without Snap the click stays put',any(near(a,(cx+3,cy-3),1) for a in pts()),pts()[:3]); p.click('#clear')
p.check('#snap'); p.wait_for_timeout(1500); check('Snap says what it does','nearest corner, crossing or line' in msg(),msg())
box=p.locator('#overlay').bounding_box(); p.mouse.move(box['x']+cx+3,box['y']+cy-3); p.wait_for_timeout(300)
check('a mark shows where the click lands',p.locator('#snap-mark').count()==1 and p.get_attribute('#snap-mark','data-kind')=='end'); s.shot(p,'t16a',['#snap','#lock-45'])
C((cx+3,cy-3)); check('the click lands exactly on the corner',any(near(a,(cx,cy)) for a in pts()),(pts()[:3],cx,cy)); p.click('#clear')
p.uncheck('#snap'); p.check('#lock-45'); C((300,300),(400,309)); check('the lock runs straight across',any(near(a,(400,300),1) and abs(a[1]-b[1])<1e-6 for a in pts() for b in pts() if near(b,(300,300),1)),pts()); p.click('#clear')
C((300,300),(380,370)); check('and at 45 degrees',any(near(a,(375,375),1.5) and abs((a[0]-b[0])-(a[1]-b[1]))<1e-6 for a in pts() for b in pts() if near(b,(300,300),1)),pts()); p.click('#clear')
p.click('[data-tool="Count"]'); C((300,300),(400,309)); check('a count mark is not locked',any(near(a,(400,309),1.5) for a in pts()),pts()); p.click('#clear')
p.reload(); p.wait_for_timeout(2500); check('both choices come back',p.is_checked('#lock-45') and not p.is_checked('#snap'))
check('no script errors',not errs,errs); q("delete from takeoff_viewer_choice returning 1"); s.close(); print(sum(ok),'of',len(ok),'passed')
