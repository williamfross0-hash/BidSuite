"""T16c Symbol search on M-102: box the CD-1 diffuser, check the matches, save (SAMPLE stack)."""
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
import re, time
q("delete from takeoff_symbol_match"); q("delete from takeoff_symbol_search"); p.reload(); p.wait_for_timeout(2500)
marks=lambda:p.locator('#overlay g.drawing, #overlay circle.drawing').count()
p.locator('#symbol-search').evaluate('d=>d.open=true'); n0=lines()
check('this sheet is chosen to start with',p.evaluate("[...document.getElementById('symbol-sheets').selectedOptions].length")==1)
p.click('#symbol-pick'); check('it says what to do','corners around one symbol' in msg(),msg())
C((600,216),(624,240)); t=time.time()
for _ in range(120):
    p.wait_for_timeout(250)
    if 'marked' in msg() or 'Not searched' in msg(): break
print('seconds',round(time.time()-t,1)); check('the worker answers and matches are marked, not saved','nothing is saved yet' in msg() and lines()==n0,msg())
boxes=p.locator('#overlay .symbol-match').count(); S1=q("select m.x||','||m.y||' '||m.alike||' t'||m.turn from takeoff_symbol_match m order by row_no limit 14"); print(boxes,S1.replace('\n',' ; '))
s.shot(p,'t16c',['#symbol-pick','#symbol-alike','#remove-mark'])
p.evaluate("()=>{const r=document.getElementById('symbol-alike');r.value=60;r.dispatchEvent(new Event('input'))}"); more=p.locator('#overlay .symbol-match').count()
p.evaluate("()=>{const r=document.getElementById('symbol-alike');r.value=80;r.dispatchEvent(new Event('input'))}"); check('How alike finds more or fewer',more>=boxes and p.locator('#overlay .symbol-match').count()==boxes,(more,boxes))
p.select_option('#package',index=1); p.fill('#description','SAMPLE T16c diffuser'); p.fill('#tag','CD-1')
p.check('#remove-mark'); C((612,228)); check('a wrong mark comes off',f'{boxes-1} left' in msg(),msg())
p.click('#finish'); p.wait_for_timeout(1500); check('the count is saved with the rest',lines()==n0+1 and f'{boxes-1}.0000 EA' in msg() or f': {boxes-1} EA' in msg(),msg())
print(q("select decision,count(*) from takeoff_symbol_match group by 1 order by 1").replace('\n',' ; '))
check('the one taken off is kept as left out',q("select decision from takeoff_symbol_match order by abs(x::numeric-612)+abs(y::numeric-564) limit 1")=='Left out')
check('nothing is left to check',p.locator('#symbol-rows li').count()==0); check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
