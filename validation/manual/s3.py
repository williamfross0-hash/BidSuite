from lib import *

s = S()
A = "/administration/"
C = A + "company/"


def a(name, u, marks, scroll=None, pre=None):
    p = s.go("admin", u)
    if pre:
        p.evaluate(pre)
    s.shot(p, name, marks, scroll)
    return p


a("s01", A, ["text=No missing", "text=Instance mode", "text=All settings", "#quick-menu"])
a(
    "s04",
    A + "accounts/12/",
    ["text=Disable account", "text=Reset password", "[name=designation]", "text=Grant designation"],
    "[name=designation]",
)
p = s.go("admin", C + "thresholds/BSV/")
print(p.inner_text("main")[:700])
n = p.evaluate(
    "[...document.querySelectorAll('main input:not([type=hidden]),main select,main textarea')].map(e=>e.name)"
)
print(n[:9], n[-3:])
s.shot(p, "s06", [f'[name="{x}"]' for x in n[:4]] + [f'[name="{n[-1]}"]'], f'[name="{n[0]}"]')
a(
    "s07",
    C + "rate-cards/labor/new/",
    [
        "[name=name]",
        "[name=unit]",
        "[name=effective_from]",
        "[name=key_1]",
        "[name=base_1]",
        "[name=fringe_1]",
        "[name=burden_1]",
    ],
)
p = a("s10b", C + "defaults/Q27/", ["[name=value]", "[name=reason]", "text=Save the change"])
p = s.go("admin", C + "production-rates/")
print(p.inner_text("main")[:900])
h = p.evaluate(
    "[...document.querySelectorAll('#quick-menu a')].map(a=>a.textContent.trim()+'|'+a.getAttribute('href'))"
)
print([x for x in h if "AI" in x or "Help" in x or "upplier" in x])
u = [x.split("|")[1] for x in h if "with AI" in x]
if u:
    p = s.go("admin", u[0])
    print(p.inner_text("main")[:1200])
s.close()
