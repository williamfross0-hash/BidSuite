"""The look-over fixes pressed in a browser (BS-119 to BS-126; SAMPLE stack only)."""
import os
import sys

sys.path.insert(0, '/tmp/man')
from lib import *

os.makedirs('/tmp/look3', exist_ok=True)
ok = []
def check(name, good, note=''): ok.append(bool(good)); print('PASS' if good else 'FAIL', name, note)
b = q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'")
s = S(1440, 900); p = s.page('two_a')
go = lambda u: p.goto(BASE + u, wait_until='load')
n = lambda: p.locator('main table tbody tr[data-row]').count()
go(f'/bids/{b}/grids/scope-assignments/'); every = n()
box = p.locator('input[name=f_item_id]:not([type=hidden])'); box.fill('DUCT'); box.press('Enter'); p.wait_for_load_state('load')
check('BS-119 filter by Item ID keeps every duct row', n() == 8 and every == 11, f'{every} then {n()}')
check('BS-119 the other filters still say Any', all(x == 'Any' for x in p.eval_on_selector_all('main select[name^=f_]', 'e=>e.map(x=>x.selectedOptions[0].text)')))
p.select_option('select[name=f_performer]', 'Subcontract'); p.locator('input[name=f_item_id]:not([type=hidden])').press('Enter'); p.wait_for_load_state('load')
check('BS-119 a chosen filter still filters', n() == 0, str(n()))
go('/reports/'); check('BS-122 refused page in words', p.locator('h1', has_text='not open to you').count() == 1)
go(f'/bids/{b}/ai/'); check('BS-121 AI buttons off while closed', p.locator('#tasks button:not([disabled]), #offers button:not([disabled])').count() == 0)
go(f'/bids/{b}/threshold-override/'); e = p.locator('fieldset[disabled] button').first
check('BS-121 a switched-off button has no fill', e.evaluate("x=>getComputedStyle(x).backgroundColor") != 'rgb(31, 78, 121)', e.evaluate("x=>getComputedStyle(x).backgroundColor"))
p.fill('#site-search-q', 'duct'); p.press('#site-search-q', 'Enter'); p.wait_for_load_state('load')
check('BS-124 search keeps the word', p.input_value('#site-search-q') == 'duct')
pages = ['/', f'/bids/{b}/', f'/bids/{b}/grids/scope-assignments/', f'/bids/{b}/threshold-override/', f'/bids/{b}/changes/new/', f'/bids/{b}/packages/', '/service-quotes/new/', f'/bids/{b}/ai/', f'/bids/{b}/takeoff/']
for w in (768, 1440):
    p.set_viewport_size({'width': w, 'height': 1024 if w == 768 else 900})
    for i, u in enumerate(pages):
        go(u)
        if w == 1440: p.evaluate("document.documentElement.dataset.theme='dark'"); p.wait_for_timeout(250)
        wide = p.evaluate('document.documentElement.scrollWidth-document.documentElement.clientWidth')
        if w == 768: check(f'fits a {w} wide window {u[-22:]}', wide <= 1, str(wide))
        p.screenshot(path=f'/tmp/look3/{w}_{i}.png')
s.close(); print(sum(ok), 'of', len(ok)); sys.exit(0 if all(ok) else 1)
