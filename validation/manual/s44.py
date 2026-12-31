"""T16b Fill, at exactly 100 % on M-102 (1/8 in = 1 ft: 9 points to the foot; SAMPLE stack)."""
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
import re
p.select_option('#package',index=1); p.click('[data-tool="Area"]'); p.fill('#description','SAMPLE T16b room'); p.check('#fill'); p.wait_for_timeout(200)
check('Fill says what to do','click inside a closed-in area' in msg(),msg())
total=lambda:p.inner_text('#readout').split('Running total:')[1].strip()
def go(x,y):
    C((x,y))
    for _ in range(60):
        p.wait_for_timeout(200)
        if msg()!='Filling…': break
    return total(),msg()
r=go(600,250); check('Storage 104: 1080 SF less the 80 SF shaft and two 4 SF diffusers on their duct lines',r[0]=='992.00 SF net' and '3 parts' in r[1],r)
p.fill('#fill-gap','3.2'); r=go(600,250); check('closing gaps up to 3.2 ft gives the same room',r[0]=='992.00 SF net',r); s.shot(p,'t16b',['#fill','#fill-gap','#fill-edge','#fill-islands'])
C((800,165)); p.wait_for_timeout(300); check('a click on the shaft keeps it in',total()=='1072.00 SF net' and 'kept in the area' in msg(),(total(),msg()))
p.fill('#fill-gap','x'); r=go(600,250); check('a gap that is not a number is refused','is a number of feet' in r[1],r[1]); p.fill('#fill-gap','')
p.click('#clear'); p.click('#clear'); p.click('#fill-edge'); C((718,345),(750,345)); check('a boundary line is drawn, not saved',p.locator('.fill-edge').count()==1 and 'never saved' in msg(),msg())
p.uncheck('#fill-islands'); r=go(600,250); check('with it the whole room fills: 1080 SF',r[0]=='1080.00 SF net',r)
n=lines(); p.click('#finish'); p.wait_for_timeout(1500); check('it is saved like any area',lines()==n+1 and '1080.0000 SF' in msg(),msg()); check('the boundary line is gone',p.locator('.fill-edge').count()==0)
item=re.search(r'Saved (\S+):',msg())[1]; print(q(f"select geometry from takeoff_measurement where bid_id='{B}' and item_id='{item}'")[:600])
p.check('#fill-islands'); p.fill('#fill-gap','3.2'); go(600,250); p.uncheck('#fill'); check('turning Fill off keeps the outline, to go on by hand',total()=='992.00 SF net',total())
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
