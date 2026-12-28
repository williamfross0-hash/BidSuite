"""AI traceability, kept apart from the score: one line per task ID found in app/, with the unit tests that name it and their
result in the last full run. Those tests use stand-in providers. The Live column holds only what AI_TESTS.md proves."""
import re, csv, glob, collections
from pathlib import Path
from build_report import suite, REPO, OUT

# Run by hand against live ChatGPT with written answer keys: reports/AI_TESTS.md
LIVE = dict.fromkeys(("CHAT-01", "TKO-01", "TKO-02", "TKO-03", "TKO-04", "TKO-06", "EST-13"), "Pass (2026-12-28, AI_TESTS.md)")
ID = r"(?:CHAT|SVC|TKO|EST|PUR)-\d{2}[a-z]?"
src = collections.defaultdict(set)
for f in glob.glob(str(REPO / "app/**/*.py"), recursive=True):
    if "migrations" not in f:
        for i in re.findall(rf"\b{ID}\b", Path(f).read_text()): src[i].add(str(Path(f).relative_to(REPO)))
tests = {Path(f).stem: Path(f).read_text() for f in glob.glob(str(REPO / "tests/test_*.py"))}
run = suite(OUT / "suite_after.xml")
with open(OUT / "ai_matrix.csv", "w", newline="") as out:
    w = csv.writer(out); w.writerow(["Task ID", "Code", "Unit tests naming it", "Passed", "Not passed", "Simulated", "Live"])
    n = collections.Counter()
    for i in sorted(src):
        named = sorted(k for k, t in tests.items() if i in t or i.lower().replace("-", "") in t.lower().replace("-", "").replace("_", ""))
        got = [v for k, v in run.items() if k.split("::")[0] in named]
        state = "Not Tested" if not got else "Pass" if set(got) <= {"passed", "skipped"} else "Fail"
        n[state] += 1
        w.writerow([i, "; ".join(sorted(src[i])), "; ".join(named), got.count("passed"), len(got) - got.count("passed"), state, LIVE.get(i, "Not Tested")])
print(len(src), "task IDs", dict(n))
