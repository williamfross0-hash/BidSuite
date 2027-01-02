"""CS2d: switching a bid's price to its Cost Summary and back, by hand (SAMPLE stack only)."""
import os, sys
sys.path.insert(0, '/tmp/man')
from lib import *
ok = []; errs = []
def check(n, c, g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL', n, '|', str(g).replace('\n', ' ')[:170])
ids = {n: q(f"select bid_id from bid where bid_no='{n}'") for n in os.environ.get('BSV_BIDS', 'SAMPLE-M4-run-1228e,SAMPLE-M3-run-1228e,SAMPLE-M5-run-1228e').split(',')}
OPEN = q("select b.bid_no||'|'||b.bid_id from bid b join bid_version v on v.bid_id=b.bid_id where v.status in ('HOLD','READY','DRAFT') and exists(select 1 from estimate_line e where e.bid_id=b.bid_id and e.labor_hours is not null) and not b.is_practice order by b.created_at desc limit 6").splitlines()
print(OPEN)
s = S(1500, 950)
for row in OPEN:
    no, b = row.split('|')
    who = next((k for k in ('estimator', 'two_a', 'manager') if k in PPL and PPL[k].h.get(BASE + f'/bids/{b}/cost-summary/', verify=False).status_code == 200), None)
    if who: break
else: print('no open bid with labor'); sys.exit(1)
p = s.page(who); p.on('pageerror', lambda x: errs.append(str(x)[:200])); U = BASE + f'/bids/{b}/cost-summary/'
print('bid', no, who); p.goto(U)
if p.locator('#cs-form').count() == 0:
    p.fill('main [name=year]', '2027'); p.click('#main-action button'); p.wait_for_load_state()
if p.locator('#in-use').count(): print('already on'); sys.exit(1)
p.select_option('[name=foreman_class]', 'SAMPLE foreman'); p.select_option('[name=apprentice_class]', 'SAMPLE apprentice'); p.click('#cs-form [value=save]'); p.wait_for_load_state()
F = {'foreman_per': '5', 'apprentice_per': '5', 'overtime_pct': '10', 'second_shift_pct': '0', 'shop_pct': '0', 'small_tools_pct': '5', 'sales_tax_pct': '7', 'overhead_pct': '20', 'profit_pct': '5', 'sub_markup_pct': '10', 'equipment_markup_pct': '8', 'general_conditions': '15000', 'bond_pct': '1'}
for k, v in F.items(): p.fill(f'[name={k}]', v)
for e in p.locator('#cs-form input[name^=regular_]').all(): e.fill('70')
for e in p.locator('#cs-form input[name^=premium_]').all(): e.fill('20')
p.click('#cs-form [value=save]'); p.wait_for_load_state(); price = p.inner_text('#cs-price strong'); check('the page has a full price', price.startswith('$'), p.inner_text('#cs-result')[:160])
p.click('#cs-switch button'); p.wait_for_load_state(); t = p.inner_text('#cs-switch'); check('before and after are shown first', price in t and 'Now' in t, t); p.locator('#cs-switch').scroll_into_view_if_needed(); p.screenshot(path='/tmp/man/cs2_switch.png')
p.click('text=Yes, use this page for the price'); p.wait_for_load_state(); check('the page says it is the price now', p.locator('#in-use').count() == 1, p.locator('#error').all_inner_texts())
p.screenshot(path='/tmp/man/cs2_inuse.png')
p.goto(BASE + f'/bids/{b}/'); html = p.content(); raw = price.replace('$', '').replace(',', ''); check('the bid page shows the same price', raw in html.replace(',', ''), price)
p.goto(BASE + f'/bids/{b}/grids/markups/'); check('Indirects and markups say they do not count', 'not in the price' in p.inner_text('main')); p.goto(BASE + f'/bids/{b}/grids/estimate/'); check('the Estimate says where its labor cost comes from', 'shared by hours' in p.inner_text('main')); p.screenshot(path='/tmp/man/cs2_est.png')
p.goto(U); p.click('#cs-switch button'); p.wait_for_load_state(); p.click('text=Yes, go back'); p.wait_for_load_state(); check('it goes back', p.locator('#trial').count() == 1)
check('no script errors', not errs, errs); s.close(); print(sum(ok), 'of', len(ok))
