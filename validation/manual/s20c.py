from lib import *
B=q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'"); U=f'/bids/{B}/'
tgt=q("select id from takeoff_sheet order by id desc limit 1"); s=S(1700,960)
p=s.go('two_a',U+f'takeoff/sheets/{tgt}/'); print(p.evaluate("document.querySelector('#scale-check .state').textContent"),'|',p.inner_text('#applied-note'),'| open',p.evaluate("document.getElementById('scale-check').open"))
s.shot(p,'t1b',['#scale-check .state','#applied-note']); s.close()
