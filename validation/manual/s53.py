"""CS2b: the Cost Summary page by hand (SAMPLE stack only). BSV_BID picks the bid."""
import os, sys
sys.path.insert(0, '/tmp/man')
from lib import *
ok = []; errs = []
def check(n, c, g=''): ok.append(bool(c)); print('PASS' if c else 'FAIL', n, '|', str(g).replace('\n', ' ')[:160])
no = os.environ.get('BSV_BID', 'SAMPLE-M2-run-1228e')
b = q(f"select bid_id from bid where bid_no='{no}'"); who = 'estimator'
s = S(1500, 950); p = s.page(who); p.on('pageerror', lambda x: errs.append(str(x)[:200])); U = BASE + f'/bids/{b}/cost-summary/'
p.goto(U)
if p.locator('#cs-form').count() == 0:
    p.fill('main [name=year]', '2027'); p.click('#main-action button'); p.wait_for_load_state()
check('the page opens with the hours of the Estimate', p.locator('#cs-estimated strong').count() > 0, p.inner_text('#cs-estimated'))
p.select_option('[name=foreman_class]', 'SAMPLE foreman'); p.select_option('[name=apprentice_class]', 'SAMPLE apprentice')
for k, v in {'foreman_per': '5', 'apprentice_per': '5', 'overtime_pct': '0', 'second_shift_pct': '0', 'shop_pct': '0', 'small_tools_pct': '5', 'sales_tax_pct': '7', 'overhead_pct': '20', 'profit_pct': '5', 'sub_markup_pct': '10', 'equipment_markup_pct': '8', 'general_conditions': '15000', 'bond_pct': '1'}.items(): p.fill(f'[name={k}]', v)
p.click('#cs-form [value=save]'); p.wait_for_load_state()
check('saved', p.locator('#error').count() == 0, p.locator('#error').all_inner_texts())
for e in p.locator('#cs-form input[name^=regular_]').all():
    if not e.input_value(): e.fill('70')
for e in p.locator('#cs-form input[name^=premium_]').all():
    if not e.input_value(): e.fill('20')
p.wait_for_timeout(900); one = p.inner_text('#cs-price strong'); p.fill('[name=overtime_pct]', '30'); p.wait_for_timeout(900); two = p.inner_text('#cs-price strong')
check('the price moves while typing', one != two or one == 'Unknown', f'{one} -> {two}'); check('it says it is not saved', 'Not saved' in p.inner_text('#cs-status'))
p.screenshot(path='/tmp/man/cs2_page.png', full_page=True)
p.fill('[name=overtime_pct]', '130'); p.wait_for_timeout(900); check('a wrong entry says why', 'at most 100' in p.inner_text('#cs-result'), p.inner_text('#cs-result')[:90])
p.fill('[name=overtime_pct]', '30'); p.click('#cs-form [value=save]'); p.wait_for_load_state(); check('the saved price is the one shown before', p.inner_text('#cs-price strong') == two, p.inner_text('#cs-price'))
p.set_viewport_size({'width': 760, 'height': 950}); p.goto(U); w = p.evaluate('document.documentElement.scrollWidth'); check('fits a narrow window', w <= 760, w); p.screenshot(path='/tmp/man/cs2_narrow.png')
check('no script errors', not errs, errs); s.close(); print(sum(ok), 'of', len(ok))
