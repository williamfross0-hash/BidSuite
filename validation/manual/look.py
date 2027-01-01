"""Takes a picture of every kind of page for several people and bids, and lists what a person would find odd (SAMPLE stack)."""
import json
import re
import sys

sys.path.insert(0,'/tmp/man')
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from lib import *

OUT='/tmp/look'; W=int(sys.argv[1]) if len(sys.argv)>1 else 1440
shape=lambda u: re.sub(r'\d+','N',re.sub(r'(?<=/)[A-Z]{1,6}-[A-Z0-9-]+','ITEM',re.sub(r'[0-9a-f]{8}-[0-9a-f-]{27}','B',u.split('?')[0])))
B={n:q(f"select bid_id from bid where bid_no='{n}'") for n in ('SAMPLE-CLINIC-1','SAMPLE-M2-run-1228e','SAMPLE-M1-run-1228e','SAMPLE-SQ1-run-1228e','SAMPLE-M4-run-1228e')}
def who(path):
    for k in ('two_a','estimator','manager'):
        if k in PPL and PPL[k].h.get(BASE+path,verify=False).status_code==200: return k
runs=[('admin','/administration/','')]
for n,b in B.items():
    for p in (f'/bids/{b}/',f'/service-quotes/{b}/'):
        k=who(p)
        if k: runs.append((k,p,b)); break
    else: print('nobody opens',n)
ODD='''()=>{const out=[];const main=document.querySelector('main')||document.body;
const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>1&&r.height>1&&s.visibility!='hidden'&&s.display!='none'&&e.checkVisibility()};
if(document.documentElement.scrollWidth>document.documentElement.clientWidth+1)out.push('PAGE WIDER '+(document.documentElement.scrollWidth-document.documentElement.clientWidth));
const w=document.createTreeWalker(main,NodeFilter.SHOW_TEXT);let n;while(n=w.nextNode()){const e=n.parentElement;if(!e||/SCRIPT|STYLE|OPTION|TEXTAREA|CODE|PRE/.test(e.tagName)||!vis(e))continue;const t=n.textContent.trim();if(!t)continue;
 if(/\\bNone\\b(?! of)|undefined|NaN|\\{\\{|\\{%|\\[object|&amp;|&lt;|Traceback|TODO|lorem/i.test(t)&&!/^None$/.test(t)||/^None$/.test(t)&&e.tagName!='OPTION')out.push('WORD '+t.slice(0,90));
 if(/\\b[a-z]{2,}_[a-z_]{2,}\\b/.test(t))out.push('CODE '+t.slice(0,90));
 if(/\\d{4}-\\d\\d-\\d\\dT\\d\\d|\\d\\.\\d{5,}|[0-9a-f]{8}-[0-9a-f]{4}-/.test(t))out.push('RAW '+t.slice(0,90));}
const c=[...main.querySelectorAll('button,a,input:not([type=hidden]),select,label,h1,h2,h3,p,td,th,summary')].filter(vis);
for(const e of c){const s=getComputedStyle(e);if((e.tagName=='BUTTON'||e.tagName=='SELECT')&&e.scrollWidth>e.clientWidth+3)out.push('CUT '+e.tagName+' '+(e.textContent||e.name).trim().slice(0,50));if(e.tagName=='INPUT'&&/text|search|^$/.test(e.type)&&e.value&&e.scrollWidth>e.clientWidth+4)out.push('CUT INPUT '+e.name+': '+e.value.slice(0,60));}
const b=[...main.querySelectorAll('button,a,input:not([type=hidden]),select,textarea')].filter(vis).filter(e=>!e.closest('svg,.sr-only')).slice(0,400).map(e=>[e,e.getBoundingClientRect()]);
for(let i=0;i<b.length;i++)for(let j=i+1;j<Math.min(b.length,i+25);j++){const [x,p]=b[i],[y,r]=b[j];if(x.contains(y)||y.contains(x))continue;const a=Math.min(p.right,r.right)-Math.max(p.left,r.left),h=Math.min(p.bottom,r.bottom)-Math.max(p.top,r.top);if(a>4&&h>4)out.push('OVERLAP '+(x.textContent||x.name||'').trim().slice(0,30)+' / '+(y.textContent||y.name||'').trim().slice(0,30));}
for(const i of main.querySelectorAll('img'))if(!i.complete||!i.naturalWidth)out.push('IMG');
for(const e of main.querySelectorAll('input:not([type=hidden]):not([type=submit]),select,textarea'))if(vis(e)&&!e.labels?.length&&!e.getAttribute('aria-label')&&!e.getAttribute('aria-labelledby')&&!e.title)out.push('NO LABEL '+e.name);
return [...new Set(out)].slice(0,25)}'''
seen=set(); log=[]; s=S(W,900); i=0
for k,start,bid in runs:
    e=PPL[k]; queue=[start] if k=='admin' else [start]+(['/','/approvals/','/notifications/','/preferences/','/bids/new/','/help/','/library/','/reports/'] if 'home' not in seen else [])
    seen.add('home') if k!='admin' else None
    while queue:
        u=queue.pop(0)
        sh=shape(u)
        if bid and bid in u and 'SQ' not in start: sh=sh  # one picture of each kind for each bid
        key=(bid if bid and bid in u else '',sh)
        if key in seen: continue
        seen.add(key)
        r=e.h.get(BASE+u,verify=False)
        if 'html' not in r.headers.get('content-type',''): continue
        errs=[]; pg=s.page(k); pg.goto(BASE+u,wait_until='load'); pg.wait_for_timeout(1500 if '/sheets/' in u else 150)
        i+=1; f=f'{i:03d}_{W}.png'
        try: odd=pg.evaluate(ODD)
        except Exception as x: odd=['EVAL '+str(x)[:80]]
        if r.status_code!=200: odd.insert(0,f'STATUS {r.status_code}')
        pg.screenshot(path=f'{OUT}/{f}',full_page=True)
        log.append({'n':i,'who':k,'url':u.replace(bid,'B') if bid else u,'bid':next((n for n,b in B.items() if b==bid),''),'title':pg.title(),'odd':odd,'h':pg.evaluate('document.documentElement.scrollHeight')})
        for a in BeautifulSoup(r.text,'html.parser').find_all('a',href=True):
            x=urlparse(urljoin(BASE+u,a['href'])); p=x.path+('?'+x.query if x.query else '')
            if not BASE.endswith(x.netloc) or re.search(r'logout|export|download|/static/|workbook|raw-data|\.pdf|\.csv|\.xlsx|\.xml',p): continue
            if re.search(r'[0-9a-f]{8}-[0-9a-f-]{27}',p) and (not bid or bid not in p): continue
            if p.startswith('/administration') and k!='admin': continue
            queue.append(p)
    json.dump(log,open(f'{OUT}/log_{W}.json','w'),indent=1); print(k,start,len(log),flush=True)
s.close()
