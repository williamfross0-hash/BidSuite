"""A person at a browser, without a browser: signs in, opens a page, fills the fields that are really on it and
presses a button that is really there. A missing, disabled or read-only control raises NoControl, so a workflow
that needs an undocumented workaround cannot pass. No BidSuite code is imported."""
from __future__ import annotations
import os, re, time
from dataclasses import dataclass, field
from pathlib import Path
import pyotp, requests
from bs4 import BeautifulSoup

HOME = Path(os.environ.get("BSV_HOME", "/tmp/bsv"))
BASE = f"https://localhost:{os.environ.get('BSV_PORT', '8443')}"
assert re.match(r"https://(localhost|127\.0\.0\.1):", BASE), "the harness only ever talks to this machine"


class NoControl(Exception): ...
class Refused(Exception): ...


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Form:
    node: object
    page: "Page"

    @property
    def action(self): return self.node.get("action") or self.page.url

    def buttons(self):
        b = [x for x in self.node.find_all(["button", "input"]) if (x.name == "button" and x.get("type", "submit") == "submit") or x.get("type") == "submit"]
        fid = self.node.get("id")
        if fid: b += [x for x in self.page.soup.find_all("button", attrs={"form": fid})]
        return b

    def fields(self):
        out = {}
        nodes = self.node.find_all(["input", "select", "textarea"])
        if self.node.get("id"): nodes += self.page.soup.find_all(["input", "select", "textarea"], attrs={"form": self.node["id"]})
        for n in nodes:
            if n.get("name") and n.get("type") != "submit": out.setdefault(n["name"], []).append(n)
        return out

    def defaults(self):
        data = []
        for name, nodes in self.fields().items():
            for n in nodes:
                if n.has_attr("disabled") or n.find_parent("fieldset", disabled=True): continue
                t = n.get("type", "text")
                if n.name == "select":
                    sel = [o for o in n.find_all("option") if o.has_attr("selected")]
                    if not sel and not n.has_attr("multiple"): sel = n.find_all("option")[:1]
                    data += [(name, o.get("value", clean(o.text))) for o in sel]
                elif n.name == "textarea": data.append((name, (n.string or n.text or "").lstrip("\n")))
                elif t in ("checkbox", "radio"):
                    if n.has_attr("checked"): data.append((name, n.get("value", "on")))
                elif t != "file": data.append((name, n.get("value", "")))
        return data

    def label(self, b): return clean(b.text or b.get("value", ""))


@dataclass
class Page:
    s: "Person"
    r: requests.Response
    soup: BeautifulSoup = field(init=False)

    def __post_init__(self):
        self.url = self.r.url; self.status = self.r.status_code
        self.soup = BeautifulSoup(self.r.text if "html" in self.r.headers.get("content-type", "") else "", "lxml")

    @property
    def main(self): return self.soup.find("main") or self.soup.body or self.soup

    @property
    def text(self): return clean(self.main.get_text(" "))

    @property
    def alltext(self): return clean(self.soup.get_text(" "))

    def messages(self):
        sel = ".errorlist,.field-error,.row-msg div,.error,.errors,[role=alert],.messages li,.message,.notice,.warning,.done,[role=status]"
        seen = []
        for n in self.soup.select(sel):
            t = clean(n.get_text(" "))
            if t and t not in seen: seen.append(t)
        return seen

    def forms(self): return [Form(f, self) for f in self.soup.find_all("form") if f.get("method", "get").lower() == "post" and "logout" not in (f.get("action") or "")]

    def describe(self, width=150):
        out = [f"== {self.status} {self.url}", "msgs: " + " | ".join(self.messages())[:900]]
        for i, f in enumerate(self.forms()):
            out.append(f"-- form {i} action={f.node.get('action')} buttons={[(f.label(b), b.get('name'), b.get('value'), 'DISABLED' if b.has_attr('disabled') else '') for b in f.buttons()]}")
            for n, nodes in f.fields().items():
                if n == "csrfmiddlewaretoken": continue
                x = nodes[0]
                opts = ""
                if x.name == "select": opts = [(o.get("value", clean(o.text)), clean(o.text)[:40]) for o in x.find_all("option")][:7]
                elif x.get("type") in ("radio", "checkbox"): opts = [y.get("value") for y in nodes][:7]
                out.append(f"   {n} <{x.name}:{x.get('type','')}> {x.get('value','')!r} {opts}{' DISABLED' if x.has_attr('disabled') else ''}"[:width + 250])
        return "\n".join(out)

    def find_form(self, button=None, has=(), action=None, where=None):
        found = []
        for f in self.forms():
            if action and not re.search(action, f.node.get("action") or self.url): continue
            if has and not all(h in f.fields() for h in has): continue
            if where and not where(f): continue
            if button is None: found.append((f, (f.buttons() or [None])[0])); continue
            for b in f.buttons():
                if re.search(button, f.label(b), re.I): found.append((f, b)); break
        if not found: raise NoControl(f"no form with button={button!r} fields={has} on {self.url} (HTTP {self.status}); messages={self.messages()[:3]}")
        return found[0]

    def submit(self, values=None, button=None, has=(), action=None, files=None, where=None, follow=True):
        values = dict(values or {})
        f, b = self.find_form(button, tuple(has) or tuple(k for k in values), action, where)
        if b is not None and b.has_attr("disabled"): raise NoControl(f"button {f.label(b)!r} is disabled on {self.url}")
        flds = f.fields()
        for k, v in values.items():
            nodes = flds.get(k)
            if not nodes: raise NoControl(f"field {k!r} is not on {self.url}")
            live = [n for n in nodes if not n.has_attr("disabled") and not n.has_attr("readonly")]
            if not live: raise NoControl(f"field {k!r} cannot be edited on {self.url}")
            wanted = v if isinstance(v, (list, tuple)) else [v]
            if live[0].name == "select":
                ok = {o.get("value", clean(o.text)) for o in live[0].find_all("option") if not o.has_attr("disabled")}
                for w in wanted:
                    if str(w) not in ok: raise NoControl(f"{w!r} is not a choice of {k!r} on {self.url}: {sorted(ok)[:12]}")
            elif live[0].get("type") in ("checkbox", "radio"):
                ok = {n.get("value", "on") for n in live}
                for w in wanted:
                    if w is not None and w != "" and str(w) not in ok: raise NoControl(f"{w!r} is not a choice of {k!r} on {self.url}: {sorted(ok)[:12]}")
        data = [(k, v) for k, v in f.defaults() if k not in values]
        for k, v in values.items():
            for w in (v if isinstance(v, (list, tuple)) else [v]):
                if w is not None: data.append((k, str(w)))
        if b is not None and b.get("name"): data.append((b["name"], b.get("value", "")))
        url = requests.compat.urljoin(self.url, (b.get("formaction") if b is not None else None) or f.node.get("action") or self.url)
        fl = None
        if files:
            for k in files:
                if k not in flds: raise NoControl(f"file field {k!r} is not on {self.url}")
            fl = [(k, x) for k, xs in files.items() for x in (xs if isinstance(xs, list) else [xs])]
        return self.s.post(url, data, fl, referer=self.url)


class Person:
    def __init__(self, name, password, secret=""):
        self.name, self.password, self.secret = name, password, secret
        self.h = requests.Session(); self.h.trust_env = False; self.h.verify = str(HOME / "secrets" / "tls.crt"); self.calls = []

    def _done(self, method, url, r, t):
        self.calls.append((method, re.sub(r"[0-9a-f-]{36}", "<id>", url.replace(BASE, "")), r.status_code, time.time() - t))
        return Page(self, r)

    def get(self, path, **kw):
        t = time.time(); url = path if path.startswith("http") else BASE + path
        return self._done("GET", url, self.h.get(url, timeout=300, **kw), t)

    def post(self, url, data, files=None, referer=None):
        t = time.time(); url = url if url.startswith("http") else BASE + url
        return self._done("POST", url, self.h.post(url, data=data, files=files, headers={"Referer": referer or url}, timeout=300), t)

    def sign_in(self, new_password=None):
        p = self.get("/accounts/login/").submit({"login": self.name, "password": self.password}, button="Sign in")
        for _ in range(6):
            if "/2fa/authenticate" in p.url:
                if getattr(self, "_used", None) == int(time.time()) // 30 or time.time() % 30 > 27: time.sleep(30 - time.time() % 30 + 0.5)  # a code works once
                self._used = int(time.time()) // 30
                p = p.submit({"code": pyotp.TOTP(self.secret).now()}, has=("code",))
            elif "/2fa/totp/activate" in p.url or "/2fa/" in p.url and "code" in str(p.soup):
                f = next(f for f in p.forms() if "code" in f.fields())
                sec = p.soup.find("input", id=re.compile("secret")) or None
                self.secret = clean(sec.get("value")) if sec is not None else re.search(r"\b([A-Z2-7]{32})\b", p.alltext).group(1)
                p = p.submit({"code": pyotp.TOTP(self.secret).now()}, has=("code",))
            elif "password" in p.url and new_password:
                old = self.password
                v = {"oldpassword": old, "password1": new_password, "password2": new_password}
                p = p.submit(v); self.password = new_password
            else: break
        return p
