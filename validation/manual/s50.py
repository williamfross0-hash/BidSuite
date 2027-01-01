"""T16g Symbol search sorts by tag, on SAMPLE M-111 (the sheet of BS-116; SAMPLE stack)."""
import time
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
raw=open('/tmp/hard/SAMPLE_H2_M-111_Rev1.pdf','rb').read()+b'\n% SAMPLE '+str(time.time()).encode(); n=f'SAMPLE_M-111_{int(time.time())}.pdf'; E=PPL['two_a']
E.get(U+'files/upload/').submit({'category':[],'attest_unclassified':'yes'},button='Upload',files={'file':[(n,raw,'application/pdf')]}); f=q(f"select file_id from core_bidfile where name='{n}'")
E.get(U+'takeoff/register/').submit({'file':f},button='Add'); sh=q(f"select id from takeoff_sheet where bid_file_id={f}")
p=s.go('two_a',U+f'takeoff/sheets/{sh}/'); p.wait_for_timeout(2000); errs.clear()
def C(*pts): p.evaluate("""pts=>{const v=document.getElementById('overlay'),z=+v.dataset.zoom;for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new PointerEvent('click',{bubbles:true,clientX:r.left+x*z,clientY:r.top+y*z}))}}""",[list(a) for a in pts]); p.wait_for_timeout(200)
p.locator('#symbol-search').evaluate('d=>d.open=true'); p.click('#symbol-pick'); C((91,91),(136,109))
for _ in range(160):
    p.wait_for_timeout(250)
    if 'marked' in msg() or 'Not searched' in msg(): break
m=lambda c:p.locator('#overlay .symbol-'+c).count()
check('11 places with the tag VAV-1 are marked, though the tag was in the box',msg().startswith('11 places with the tag VAV-1 are marked') and m('match')==11,msg())
check('the other 10 are outlined, not marked',m('other')==10 and '10 more look alike' in msg()); check('they are listed by tag',all(t in p.inner_text('#symbol-tags') for t in ('VAV-1 (11)','VAV-1A (3)','VAV-10 (4)','In the legend (3)')),p.inner_text('#symbol-tags'))
check('the tag is filled in',p.input_value('#tag')=='VAV-1'); s.shot(p,'t16g',['#symbol-tags'])
p.check('#symbol-tags input[data-group="VAV-1A"]'); p.wait_for_timeout(300); check('ticking a tag marks its places',m('match')==14 and msg().startswith('14 places are marked'),msg()); check('the box keeps the focus',p.evaluate("document.activeElement.dataset.group")=='VAV-1A')
p.uncheck('#symbol-tags input[data-group="VAV-1A"]'); p.evaluate("()=>{const r=document.getElementById('symbol-alike');r.value=95;r.dispatchEvent(new Event('input'))}"); p.wait_for_timeout(300); check('How alike keeps the choice',0<m('match')<=11 and 'with the tag VAV-1 are marked' in msg() and not p.is_checked('#symbol-tags input[data-group="VAV-10"]'),m('match'))
p.evaluate("()=>{const r=document.getElementById('symbol-alike');r.value=80;r.dispatchEvent(new Event('input'))}"); p.select_option('#package',index=1); p.fill('#description','SAMPLE VAV-1'); p.click('#finish'); p.wait_for_timeout(1500); check('the count saves as 11',': 11' in msg(),msg())
check('the others are kept as left out',q(f"select count(*) from takeoff_symbol_match m join takeoff_symbol_search s on s.id=m.search_id where s.sheet_id={sh} and m.decision='Accepted'")=='11')
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
