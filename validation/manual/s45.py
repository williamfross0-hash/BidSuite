"""T16b Fill on a scan: the same sheet, sent to the browser as a picture only (SAMPLE stack)."""
import io
s0=open('/home/claude/bidsuite/validation/manual/s25.py').read(); i=s0.index("p.select_option('#package'"); exec(s0[:i])
import pypdfium2 as pdfium
c=p.evaluate("JSON.parse(document.getElementById('viewer-config').textContent)"); raw=p.context.request.get(p.url.split('/bids/')[0]+c['pdf']).body()
pg=pdfium.PdfDocument(raw)[c['page']-1]; buf=io.BytesIO(); pg.render(scale=150/72).to_pil().convert('L').save(buf,'PDF',resolution=150)
p.route('**'+c['pdf'],lambda r:r.fulfill(body=buf.getvalue(),content_type='application/pdf'))
p.route('**/takeoff/sheets/*/',lambda r:(lambda a:r.fulfill(response=a,body=a.text().replace('"page": %d,'%c['page'],'"page": 1,')))(r.fetch()))
p.reload(); p.wait_for_timeout(2500)
p.select_option('#package',index=1); p.click('[data-tool="Area"]'); p.check('#fill')
def go(x,y):
    C((x,y))
    for _ in range(80):
        p.wait_for_timeout(200)
        if msg()!='Filling…': break
    return p.inner_text('#readout').split('Running total:')[1].strip(),msg()
r=go(560,320); a=float(r[0].split()[0]) if r[0][0].isdigit() else 0
p.uncheck('#fill-islands'); p.fill('#fill-gap','3.2'); r2=go(560,320); b=float(r2[0].split()[0]) if r2[0][0].isdigit() else 0
print(r); check('Storage 104 on a scan, its 3 ft door closed, is within 3 % of 1080 SF',abs(b-1080)<1080*.03,r2); s.shot(p,'t16bs',[])
check('no script errors',not errs,errs); s.close(); print(sum(ok),'of',len(ok),'passed')
