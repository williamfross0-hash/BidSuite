"""BS-111 The deduction's shape does not stay chosen for the next area (SAMPLE stack)."""
import re
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
sel=lambda:p.input_value('#deduction-shape'); near=lambda a,b:abs(a-b)<.1
p.select_option('#package',index=1); p.click('[data-tool="Area"]')
if p.is_checked('#rect'): p.uncheck('#rect')
def outline(): C((120,220),(300,220),(300,310),(120,310))
outline(); p.select_option('#deduction-shape','ellipse'); C((150,240),(195,285)); p.fill('#description','SAMPLE BS-111 a'); p.click('#finish'); p.wait_for_timeout(1500); check('an ellipse is taken out',near(num(msg()),200-3.14159265*6.25),msg()); check('after saving, the shape is back to traced',sel()=='')
outline(); p.fill('#description','SAMPLE BS-111 b'); p.click('#finish'); p.wait_for_timeout(1500); check('the next area is traced at once',near(num(msg()),200),msg())
p.select_option('#deduction-shape','circle'); C((120,220)); check('chosen too early: it says so and keeps the click','outline comes first' in msg() and sel()=='',msg())
C((300,220),(300,310),(120,310)); p.select_option('#deduction-shape','circle'); C((210,265),(237,265)); p.fill('#description','SAMPLE BS-111 c'); p.click('#finish'); p.wait_for_timeout(1500); check('then the circle is taken out',near(num(msg()),200-3.14159265*9),msg())
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
