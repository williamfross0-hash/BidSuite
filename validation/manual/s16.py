from bidlib import *

s.close()
s = S(1360, 900)
p = s.go("two_b", U + "team/")
opts = p.eval_on_selector_all(
    "#add select[name=person] option", "e=>e.map(x=>[x.value,x.textContent])"
)
print(opts[:20])
who = next(v for v, t in opts if "Outsider" in t)


def add(p):
    p.select_option("#add select[name=person]", who)
    p.fill("#add input[name=reason]", "SAMPLE: joins to price controls")


add(p)
s.shot(
    p,
    "b25t",
    [
        "#add select[name=person]",
        "#add select[name=role]",
        "#add input[name=reason]",
        "#add button",
        "#remove select[name=person]",
        "#remove button",
    ],
)
p.click("#add button")
p.wait_for_load_state()
print(p.inner_text("#current")[-250:])
p.select_option("#remove select[name=person]", who)
p.fill("#remove input[name=reason]", "SAMPLE: moved to another job")
p.click("#remove button")
p.wait_for_load_state()
print(p.inner_text("#removed"), [p.evaluate("document.documentElement.scrollWidth-innerWidth")])
q_ = s.go("two_a", U + "team/")
print(q_.locator("fieldset[disabled]").count(), q_.inner_text("#main-action")[-60:])
s.close()
