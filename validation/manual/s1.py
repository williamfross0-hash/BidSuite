from lib import *

s = S()
A = "/administration/"
C = A + "company/"


def a(name, u, marks, scroll=None):
    p = s.go("admin", u)
    s.shot(p, name, marks, scroll)


a("s01", A, ["#quick-menu", "text=Every required", "text=All settings"])
a(
    "s02",
    C + "business-units/",
    [
        "[name=code]",
        "[name=name]",
        "[name=location]",
        "[name=item_id_prefix]",
        "[name=reason]",
        "text=Add the unit",
    ],
    "[name=code]",
)
a(
    "s03",
    A + "accounts/",
    ["[name=username]", "[name=name]", "[name=role]", "[name=password]", "text=Add account"],
    "[name=username]",
)
uid = q("select id from core_user where username='bsv-two-approver'") or "12"
p = s.go("admin", A + "accounts/")
hrefs = p.evaluate(
    "[...document.querySelectorAll('main a')].filter(a=>a.textContent.includes('bsv-two-approver')||/accounts\\/\\d+/.test(a.getAttribute('href'))).map(a=>[a.textContent.trim(),a.getAttribute('href')])"
)
print(hrefs[-4:])
u = [h for t, h in hrefs if "two-approver" in t]
if u:
    p = s.go("admin", u[0])
    print(p.inner_text("main")[:900])
    s.shot(p, "s04", [])
a(
    "s05",
    C + "role-defaults/",
    [
        "[name=role]",
        "[name=business_unit]",
        "[name=effective_from]",
        "[name=members]",
        "[name=reason]",
    ],
    "[name=role]",
)
p = s.go("admin", C + "thresholds/")
print(
    p.evaluate(
        "[...document.querySelectorAll('main a')].map(a=>a.textContent.trim()+' '+a.getAttribute('href'))"
    )
)
a(
    "s08",
    C + "markup-bases/",
    ["[name=markup]", "[name=business_unit]", "[name=basis]", "[name=rate]", "[name=reason]"],
    "[name=rate]",
)
a(
    "s09",
    C + "registration/",
    [
        "[name=legal_name]",
        "[name=uei]",
        "[name=cage]",
        "[name=sam_expires]",
        "[name=last_checked]",
        "text=Save registration",
    ],
    "[name=legal_name]",
)
a("s10", C + "defaults/", ["main table thead", "text=Protected setting", "text=Setting"])
a(
    "s11",
    A + "install-settings/",
    [
        "[name=server]",
        "[name=port]",
        "[name=security]",
        "[name=address]",
        "text=Save email settings",
        "text=Send test email",
    ],
    "[name=server]",
)
a(
    "s12",
    A + "ai-connectors/",
    [
        "text=Fill the form",
        "[name=name]",
        "[name=model]",
        "[name=key]",
        "[name=data_location]",
        "[name=monthly_token_budget]",
        "text=Add connector",
    ],
    "[name=name]",
)
a("s13", C + "production-mode/", ["[name=reason]", "text=Switch to production mode"])
p = s.go("admin", C + "rate-cards/labor/")
print(
    p.evaluate(
        "[...document.querySelectorAll('main a')].map(a=>a.textContent.trim()+' '+a.getAttribute('href'))"
    )
)
s.close()
