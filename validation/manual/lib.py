import sys
import subprocess
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, "/home/claude/bidsuite/validation/harness")

from company import *
from playwright.sync_api import sync_playwright

q = lambda s: subprocess.run(
    ["psql", "-h", "127.0.0.1", "-p", "5544", "-U", "postgres", "bidsuite", "-tAc", s],
    capture_output=True,
    text=True,
).stdout.strip()
PPL = refresh()


class S:
    def __init__(self, w=1360, h=850):
        self.pw = sync_playwright().start()
        self.br = self.pw.chromium.launch(
            executable_path="/opt/pw-browsers/chromium-1243/chrome-linux64/chrome",
            args=["--no-sandbox"],
        )
        self.w, self.h = w, h
        self.ctx = {}
        self.errs = []

    def page(self, who):
        if who not in self.ctx:
            e = PPL[who]
            e.get("/")
            c = self.br.new_context(
                ignore_https_errors=True, viewport={"width": self.w, "height": self.h}
            )
            c.add_cookies(
                [
                    {
                        "name": k.name,
                        "value": k.value,
                        "domain": "localhost",
                        "path": "/",
                        "secure": True,
                    }
                    for k in e.h.cookies
                ]
            )
            self.ctx[who] = c.new_page()
        return self.ctx[who]

    def go(self, who, u):
        p = self.page(who)
        p.goto(BASE + u)
        p.wait_for_load_state("networkidle")
        return p

    def shot(self, p, name, marks=(), scroll=None, clip=None):
        """marks: css selectors (or (selector, 'label'|'self')) numbered 1.. in order."""
        if scroll:
            p.evaluate(
                "(s)=>{const n=document.querySelector(s); if(n){const y=n.getBoundingClientRect().top+scrollY-120; scrollTo(0,Math.max(0,y))}}",
                scroll,
            )
            p.wait_for_timeout(150)
        else:
            p.evaluate(
                'window.scrollY && !document.body.classList.contains("takeoff-full") && !document.querySelector("#keepscroll") && scrollTo(0,0)'
            )
        miss = p.evaluate(
            """(ms)=>{const miss=[]; const layer=document.createElement('div'); layer.id='mk'; layer.style.cssText='position:fixed;inset:0;z-index:99999;pointer-events:none'; document.body.append(layer);
          let k=0; ms.forEach((m)=>{let n; try{ n = m.startsWith('text=') ? [...document.querySelectorAll('button,a,h1,h2,h3,summary,label,legend,th,td,strong')].filter(e=>e.textContent.trim().replace(/\\s+/g,' ').startsWith(m.slice(5)) && e.getBoundingClientRect().width>0).sort((a,b)=>a.textContent.length-b.textContent.length)[0] : [...document.querySelectorAll(m)].find(e=>e.getBoundingClientRect().width>0);}catch(e){}
            if(!n){miss.push(m);return} let r=n.getBoundingClientRect(); const L=n.closest('label'); if(L&&n.matches('input,select,textarea')&&L.getBoundingClientRect().width<700) r=L.getBoundingClientRect();
            if(r.bottom<0||r.top>innerHeight){miss.push(m+' offscreen');return}
            const b=document.createElement('div'); b.style.cssText=`position:absolute;left:${r.left-4}px;top:${r.top-4}px;width:${r.width+8}px;height:${r.height+8}px;border:3px solid #d1242f;border-radius:7px;box-sizing:border-box`; layer.append(b);
            const d=document.createElement('div'); d.textContent=++k; let x=r.left-30; if(x<2) x=Math.min(r.right-2,innerWidth-30); d.style.cssText=`position:absolute;left:${x}px;top:${Math.max(2,r.top+Math.min(r.height,34)/2-13)}px;width:26px;height:26px;border-radius:50%;background:#d1242f;color:#fff;font:700 15px/26px Arial;text-align:center;box-shadow:0 0 0 2px #fff`; layer.append(d);}); return miss;}""",
            list(marks),
        )
        p.screenshot(path=f"/tmp/man/shots/{name}.png", clip=clip)
        p.evaluate("document.getElementById('mk')?.remove()")
        print(name, "MISSING " + str(miss) if miss else "ok")

    def close(self):
        self.br.close()
        self.pw.stop()
